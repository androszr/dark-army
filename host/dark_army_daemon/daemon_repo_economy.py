"""The repo-economy features' daemon half — `BobDaemon` inherits
`RepoEconomyMixin`: learned command facts, the stuck-turn watch, unused-tool
suggestions and the stuck-turn nudge (`docs/session-state-contract.md`,
*Stuck turns and the nudge*).

What it does, and where:

* **Reads** a Claude session's own transcript (`tool_trail.py`) on the
  default executor, at most one read in flight per session, and applies the
  result **on the loop**. `_session_states` is never read from the executor.
* **Learns** command facts (`repo_facts.py`) from a failed-then-working shell
  command in one turn, and rewrites the hook script's hint file.
* **Counts** the same failing call inside one turn (`stuck_turn.py`) onto the
  session state's `stuck_repeats`, which the existing run-health counter
  loops copy and publish.
* **Folds** a finished session into the per-project tool usage
  (`tool_usage.py`) and files at most one Prep card a day per project for an
  MCP server that fell out of use. It never writes a settings file.
* **Nudges** (opt-in): the fifth place the daemon acts on a session. Decided
  on the snapshot executor, performed on the loop in the session's steering
  lane, once per turn, through the channel alone, with fixed words.

This module must not import `daemon` at import time (`daemon_board.py`'s
rule). State it expects on the instance is set lazily, so a daemon built
with `__new__` still works.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import tempfile
import threading
import time
from typing import Optional

from . import agents_poll
from . import analytics_review as ar
from . import card_source
from . import enrollment
from . import paths as paths_mod
from . import repo_facts
from . import stuck_turn
from . import subprocess_env
from . import tool_trail
from . import tool_usage

logger = logging.getLogger("dark-army.repo-economy")

#: Store saves are debounced to one per this many seconds per store.
SAVE_DEBOUNCE_SECONDS = 5.0
#: The author a suggestion card is filed under (not a session id: it reads as
#: `workflow` in `card_source.source_of`).
CARD_AUTHOR = card_source.AUTHOR_DARK_ARMY


class _Econ:
    """One session's economy bookkeeping. Loop-only."""

    __slots__ = ("root", "path", "offset", "inflight", "dirty", "pending",
                 "last_fail", "used", "calls", "last_error", "stuck_noted",
                 "nudged", "stop_pending", "dead", "offered")

    def __init__(self):
        self.root = ""
        self.path = ""
        self.offset: Optional[int] = None
        self.inflight = False
        self.dirty = False
        self.pending: dict = {}
        self.last_fail: Optional[tuple] = None
        self.used: set = set()
        self.calls = 0
        self.last_error = False
        self.stuck_noted = False
        self.nudged = False
        self.stop_pending = False
        self.dead = False
        self.offered = False


class RepoEconomyMixin:
    #: Settings ▸ *Learn working commands per project*.
    _repo_facts_enabled = True
    #: Settings ▸ *Mark sessions stuck on the same failure*.
    _stuck_turn_enabled = True
    #: Settings ▸ *Suggest turning off unused tool servers*.
    _tool_suggestions_enabled = True
    #: Settings ▸ *Nudge a stuck session*. Off until a person turns it on.
    _stuck_nudge_enabled = False

    # --- the four switches -------------------------------------------------

    def set_repo_facts_enabled(self, enabled: bool) -> None:
        """A plain bool, read at the moment of use; never blocks. The hint
        file follows the switch at the next write, so it is queued."""
        self._repo_facts_enabled = bool(enabled)
        self._economy_poke(self._economy_schedule_hint)

    def set_stuck_turn_enabled(self, enabled: bool) -> None:
        self._stuck_turn_enabled = bool(enabled)
        if not enabled:
            self._economy_poke(self._economy_clear_stuck)

    def set_tool_suggestions_enabled(self, enabled: bool) -> None:
        self._tool_suggestions_enabled = bool(enabled)

    def set_stuck_nudge_enabled(self, enabled: bool) -> None:
        self._stuck_nudge_enabled = bool(enabled)

    def _economy_poke(self, fn) -> None:
        """Run `fn` on the loop from whatever thread a setter runs on."""
        loop = self.__dict__.get("_loop")
        if loop is None or not loop.is_running():
            return
        try:
            loop.call_soon_threadsafe(fn)
        except RuntimeError:
            pass

    def _economy_clear_stuck(self) -> None:
        """The stuck switch went off: nothing is counted and the key is held
        at 0 (loop)."""
        for sid, state in list(self._session_states.items()):
            if state.get("stuck_repeats"):
                state["stuck_repeats"] = 0
            self._stuck_counter().reset_counts(sid)
        self._economy_published().clear()
        self._schedule_agents_push()

    # --- lazily made state ------------------------------------------------

    def _economy_recs(self) -> dict:
        return self.__dict__.setdefault("_econ_recs", {})

    def _economy_published(self) -> dict:
        """`{sid: (turn, sample)}` — the loop's copy of what the nudge's
        executor-side decision reads, replaced whole per session so the
        executor never sees a half-written entry."""
        return self.__dict__.setdefault("_stuck_published", {})

    def _stuck_counter(self) -> "stuck_turn.TurnCounter":
        return self.__dict__.setdefault("_stuck_counter_obj",
                                        stuck_turn.TurnCounter())

    def _nudge_policy(self) -> "stuck_turn.NudgePolicy":
        return self.__dict__.setdefault("_stuck_policy_obj",
                                        stuck_turn.NudgePolicy())

    def _economy_tasks(self) -> set:
        return self.__dict__.setdefault("_econ_tasks", set())

    def _economy_spawn(self, coro) -> Optional["asyncio.Task"]:
        try:
            task = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return None
        tasks = self._economy_tasks()
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    def _facts_store(self) -> "repo_facts.Store":
        store = self.__dict__.get("_facts_store_obj")
        if store is None:
            store = repo_facts.Store.load(paths_mod.REPO_FACTS_PATH)
            self._facts_store_obj = store
        return store

    def _usage_store(self) -> "tool_usage.Store":
        store = self.__dict__.get("_usage_store_obj")
        if store is None:
            store = tool_usage.Store.load(paths_mod.TOOL_USAGE_PATH)
            self._usage_store_obj = store
        return store

    # --- start-up ---------------------------------------------------------

    def _start_repo_economy(self) -> None:
        """Once, from `run()` on the loop: age the facts and write the hint
        file for what is confirmed (empty while the switch is off)."""
        try:
            for reason in self._facts_store().age_out(time.time()):
                self.analytics().track("repo_fact_dropped", {"reason": reason})
        except Exception:
            logger.debug("repo facts could not be aged", exc_info=True)
        # Enrol, unenrol and re-key all end in `enrollment.save`: the hint
        # file is keyed by enrolment digest, so it follows each of them.
        enrollment.add_listener(
            lambda: self._economy_poke(self._economy_schedule_hint))
        self._economy_schedule_hint()

    # --- saving -----------------------------------------------------------

    def _economy_schedule_save(self, which: str) -> None:
        """Debounced to one write per `SAVE_DEBOUNCE_SECONDS` per store. The
        data is copied on the loop and written on the executor."""
        pending = self.__dict__.setdefault("_econ_save_pending", set())
        if which in pending:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        pending.add(which)
        loop.call_later(SAVE_DEBOUNCE_SECONDS, self._economy_save_now, which)

    def _economy_save_now(self, which: str) -> None:
        self.__dict__.setdefault("_econ_save_pending", set()).discard(which)
        if which == "facts":
            store, path = self._facts_store(), paths_mod.REPO_FACTS_PATH
        else:
            store, path = self._usage_store(), paths_mod.TOOL_USAGE_PATH
        payload = copy.deepcopy(store.data)
        self._economy_spawn(self._economy_write(path, payload))

    async def _economy_write(self, path, payload) -> None:
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(
                None, paths_mod.atomic_write_json, path, payload)
        except OSError:
            logger.warning("Could not write %s", path)

    def _economy_schedule_hint(self) -> None:
        """Rewrite the hook script's hint file: single-flight, with a dirty
        flag so a change landing mid-write is written next."""
        self._econ_hint_dirty = True
        task = self.__dict__.get("_econ_hint_task")
        if task is not None and not task.done():
            return
        self._econ_hint_task = self._economy_spawn(self._economy_hint_loop())

    async def _economy_hint_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self.__dict__.get("_econ_hint_dirty"):
            self._econ_hint_dirty = False
            try:
                payload = self._facts_store().hint_file(
                    enrollment.projects(), bool(self._repo_facts_enabled))
                await loop.run_in_executor(
                    None, paths_mod.atomic_write_json,
                    paths_mod.REPO_FACTS_HINT_PATH, payload)
            except Exception:
                logger.warning("Could not write the repo facts hint",
                               exc_info=True)

    # --- hook events ------------------------------------------------------

    def _economy_on_event(self, sid: str, msg: dict, root: str) -> None:
        """Called from `_route_lifecycle` after the state update, on the
        loop. Only bookkeeping and scheduling; never raises."""
        try:
            self._economy_on_event_inner(sid, msg, root)
        except Exception:
            logger.debug("repo economy event failed", exc_info=True)

    def _economy_on_event_inner(self, sid: str, msg: dict, root: str) -> None:
        if not sid or not root:
            return
        if msg.get("provider") in ("grok", "codex") or sid.startswith("codex:"):
            return
        event = msg.get("event")
        hook = msg.get("hook", "")
        recs = self._economy_recs()
        rec = recs.get(sid)
        if rec is None:
            if event not in ("session_start", "tool_use", "tool_failed",
                             "tool_done", "add", "dismiss"):
                return
            rec = recs[sid] = _Econ()
        rec.root = root
        state = self._session_states.get(sid)

        if event == "dismiss" and hook == "UserPromptSubmit":
            self._economy_new_turn(sid, rec, state)
        elif event == "tool_use":
            name = str(msg.get("tool_name") or "")
            rec.calls += 1
            server = tool_usage.server_of(name)
            if server:
                rec.used.add(server)

        if not self._stuck_turn_enabled and state is not None \
                and state.get("stuck_repeats"):
            state["stuck_repeats"] = 0

        if event == "session_start" and not rec.offered:
            rec.offered = True
            if self._repo_facts_enabled:
                count = self._facts_store().count(root)
                if count:
                    self.analytics().track("repo_facts_offered", {"count": count})

        if event == "add" and hook == "Stop" and rec.stuck_noted:
            rec.stop_pending = True

        if event in ("session_start", "tool_use", "tool_failed", "tool_done",
                     "add", "dismiss") and (
                self._repo_facts_enabled or self._stuck_turn_enabled):
            path = str(msg.get("transcript_path")
                       or (state or {}).get("transcript_path") or "")
            self._economy_schedule_read(sid, rec, path)
        elif rec.stop_pending:
            self._economy_finish_turn(sid, rec)

    def _economy_new_turn(self, sid: str, rec: _Econ,
                          state: Optional[dict]) -> None:
        if rec.stuck_noted:
            self._economy_finish_turn(sid, rec)
        self._stuck_counter().new_turn(sid)
        rec.last_fail = None
        rec.last_error = False
        rec.stuck_noted = False
        rec.nudged = False
        rec.stop_pending = False
        self._economy_published().pop(sid, None)
        if state is not None and state.get("stuck_repeats"):
            state["stuck_repeats"] = 0
            self._schedule_agents_push()

    def _economy_clear_row(self, sid: str) -> None:
        """Take the stuck mark off a session now (the loop)."""
        self._stuck_counter().reset_counts(sid)
        self._economy_published().pop(sid, None)
        state = self._session_states.get(sid)
        if state is not None and state.get("stuck_repeats"):
            state["stuck_repeats"] = 0
            self._schedule_agents_push()

    def _economy_finish_turn(self, sid: str, rec: _Econ) -> None:
        """A stuck turn ended (a Stop or the next prompt): once. A turn that
        ended on a result that worked is not stuck any more."""
        if not rec.last_error:
            self._economy_clear_row(sid)
        if not rec.stuck_noted:
            rec.stop_pending = False
            return
        rec.stuck_noted = False
        rec.stop_pending = False
        self.analytics().track("stuck_turn_ended", {
            "recovered": not rec.last_error, "nudged": bool(rec.nudged)})

    # --- the transcript reads ----------------------------------------------

    def _economy_schedule_read(self, sid: str, rec: _Econ, path: str) -> None:
        if not path or not path.startswith("/") or not path.endswith(".jsonl"):
            return
        if path != rec.path:
            # The first path anchors at the file's end; a later one inside
            # the same session starts at 0 (`read_since` still skips to the
            # end of anything over its cap).
            rec.offset = None if not rec.path else 0
            rec.path = path
            rec.pending.clear()
        if rec.inflight:
            rec.dirty = True
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        rec.inflight = True
        turn = self._stuck_counter().turn(sid)
        offset = rec.offset
        future = loop.run_in_executor(None, tool_trail.read_since, path, offset)
        self._economy_spawn(
            self._economy_read_done(sid, rec, path, offset, turn, future))

    async def _economy_read_done(self, sid, rec, path, offset, turn,
                                 future) -> None:
        try:
            calls, results, new_offset = await future
        except Exception:
            logger.debug("transcript read failed", exc_info=True)
            rec.inflight = False
            return
        rec.inflight = False
        if rec.dead or self._economy_recs().get(sid) is not rec:
            return
        if path == rec.path:
            rec.offset = new_offset
        skipped = (offset is not None and not calls and not results
                   and new_offset - offset > tool_trail.MAX_READ_BYTES)
        if skipped:
            # More had been written than one read takes: blind rather than
            # wrong, so this turn's counts start again.
            self._stuck_counter().reset_counts(sid)
            rec.last_fail = None
        pairs = tool_trail.pair(calls, results, rec.pending)
        if pairs and turn == self._stuck_counter().turn(sid):
            try:
                self._economy_apply(sid, rec, pairs)
            except Exception:
                logger.debug("repo economy apply failed", exc_info=True)
        if rec.dirty:
            rec.dirty = False
            self._economy_schedule_read(sid, rec, rec.path)
        elif rec.stop_pending:
            self._economy_finish_turn(sid, rec)

    def _economy_apply(self, sid: str, rec: _Econ, pairs: list) -> None:
        counter = self._stuck_counter()
        state = self._session_states.get(sid)
        for call, result in pairs:
            name, given = call["name"], call["input"]
            failed = bool(result["is_error"])
            text = result["text"]
            rec.last_error = failed
            cls = tool_trail.failure_class(text) if failed else ""
            if self._stuck_turn_enabled:
                if failed:
                    sig = tool_trail.signature(name, given, cls, text)
                    sample = {"tool": name,
                              "command": tool_trail.command_text(name, given),
                              "error": tool_trail.error_head(text)}
                    counter.note_failure(sid, sig, sample,
                                         tool_trail.call_key(name, given))
                elif name in tool_trail.EDIT_TOOLS:
                    # Work landed: whatever failed before is a new situation.
                    counter.reset_counts(sid)
                else:
                    # The same call worked this time (a red-green loop, a
                    # poll that came good): its failures no longer count.
                    counter.clear_call(sid, tool_trail.call_key(name, given))
            if name == "Bash" and self._repo_facts_enabled:
                self._economy_learn(sid, rec, given, failed, cls)
        if state is None or not self._stuck_turn_enabled:
            return
        best = counter.best(sid)
        if best >= stuck_turn.STUCK_REPEATS:
            if state.get("stuck_repeats") != best:
                state["stuck_repeats"] = best
                self._schedule_agents_push()
            self._economy_published()[sid] = (
                counter.turn(sid), counter.sample(sid) or {})
            if not rec.stuck_noted:
                rec.stuck_noted = True
                self.analytics().track("stuck_turn_detected", {
                    "repeats": best, "tool": tool_trail.tool_kind(
                        (counter.sample(sid) or {}).get("tool"))})
        elif state.get("stuck_repeats"):
            self._economy_clear_row(sid)

    def _economy_learn(self, sid: str, rec: _Econ, given: dict, failed: bool,
                       cls: str) -> None:
        command = given.get("command") if isinstance(given, dict) else None
        cleaned = repo_facts.clean_command(command)
        if not cleaned:
            return
        store = self._facts_store()
        now = time.time()
        if failed:
            if cls in (tool_trail.NOT_FOUND, tool_trail.MODULE_MISSING):
                rec.last_fail = (cleaned, cls)
            return
        changed = False
        rewrite = False
        for reason in store.ran_ok(rec.root, cleaned, now):
            self.analytics().track("repo_fact_dropped", {"reason": reason})
            rewrite = True
        if rec.last_fail and repo_facts.is_variant(rec.last_fail[0], cleaned):
            failing, kind = rec.last_fail
            rec.last_fail = None
            out = store.observe(rec.root, failing, cleaned, kind, sid, now)
            changed = True
            for reason in out["dropped"]:
                self.analytics().track("repo_fact_dropped", {"reason": reason})
                rewrite = True
            if out["confirmed"]:
                self.analytics().track("repo_fact_confirmed", {
                    "kind": kind, "count": store.count(rec.root)})
                rewrite = True
        if changed or rewrite:
            self._economy_schedule_save("facts")
        if rewrite:
            self._economy_schedule_hint()

    # --- eviction -----------------------------------------------------------

    def _economy_forget(self, sid: str, reason: str = "") -> None:
        """The one eviction funnel's share (`_forget_session`): clears the
        counter, the policy, the trail offset and the used set, folding the
        session into the project's tool usage first. Never raises."""
        try:
            self._economy_forget_inner(sid)
        except Exception:
            logger.debug("repo economy forget failed", exc_info=True)

    def _economy_forget_inner(self, sid: str) -> None:
        self._stuck_counter().forget(sid)
        self._nudge_policy().forget(sid)
        self.__dict__.get("_stuck_published", {}).pop(sid, None)
        rec = self.__dict__.get("_econ_recs", {}).pop(sid, None)
        if rec is None:
            return
        rec.dead = True
        rec.pending.clear()
        if not rec.root or not self._tool_suggestions_enabled:
            return
        store = self._usage_store()
        now = time.time()
        if store.fold(rec.root, sid, rec.used, rec.calls, now):
            self._economy_schedule_save("usage")
        today = ar.local_day(now)
        server, why = store.due_detail(rec.root, today)
        if server:
            self._economy_spawn(self._file_tool_suggestion(rec.root, server))
        elif why:
            noted = self.__dict__.setdefault("_econ_capped_noted", set())
            if (rec.root, today) not in noted:
                noted.add((rec.root, today))
                self.analytics().track("tool_suggestion_skipped",
                                    {"reason": why})

    # --- the tool suggestion ------------------------------------------------

    def _economy_skipped(self, root: str, server: str, reason: str) -> None:
        """`tool_suggestion_skipped`, once per project, server and reason."""
        noted = self.__dict__.setdefault("_econ_skip_noted", set())
        if (root, server, reason) in noted:
            return
        noted.add((root, server, reason))
        self.analytics().track("tool_suggestion_skipped", {"reason": reason})

    async def _file_tool_suggestion(self, root: str, server: str) -> None:
        """One Prep card suggesting `server` be turned off in this project,
        the `propose_analytics_card` shape: under `_board_write_lock`, switch
        and due re-checked, deduped, through `create_card`. **Writes no
        settings file** — this is a suggestion and nothing else."""
        if self._board is None:
            self._economy_skipped(root, server, "board_closed")
            return
        loop = asyncio.get_running_loop()
        try:
            labels = await loop.run_in_executor(None, self._board_projects)
        except Exception:
            logger.debug("tool suggestion: projects unreadable", exc_info=True)
            return
        by_root = {p["root"]: p["name"] for p in labels if p.get("root")}
        store = self._usage_store()
        async with self._board_write_lock:
            if not self._tool_suggestions_enabled:
                return
            today = ar.local_day(time.time())
            if store.due(root, today) != server:
                return
            sessions = store.unused(root, server)
            fields = tool_usage.card_fields(
                root, by_root.get(root, ""), server, sessions)
            cards = await self._board_call("cards") or []
            if any(str(c.get("root") or "") == root
                   and c.get("title") == fields["title"]
                   and c.get("column_name") != "done" for c in cards):
                store.mark_suggested(root, server)
                self._economy_schedule_save("usage")
                self._economy_skipped(root, server, "already_suggested")
                return
            card, detail = await self.create_card({
                **fields,
                "project": by_root.get(root, ""),
                "root": root,
                "column_name": "prep",
                "author": CARD_AUTHOR,
            })
            if card is None:
                logger.info("tool suggestion refused: %s", detail)
                # Never retried: `due()` would otherwise name it again on
                # every session that ends.
                store.mark_suggested(root, server)
                self._economy_schedule_save("usage")
                self._economy_skipped(root, server, "refused")
                return
            store.record_filed(root, server, today)
            self._economy_schedule_save("usage")
            self.analytics().track("tool_suggestion_filed",
                                {"sessions": sessions})

    # --- the nudge (the fifth place) -------------------------------------------

    def _has_open_prompt(self, sid: str) -> bool:
        try:
            if sid in self._pending_questions:
                return True
            return any((row.get("session_id") or "") == sid
                       and not row.get("verdict")
                       for row in list(self._permission_requests.values()))
        except RuntimeError:
            return True

    def _decide_stuck_nudges(self, snapshot: dict) -> None:
        """Which stuck sessions get a judge call this tick. Runs on the
        snapshot executor beside `_decide_auto_compacts`: it decides and
        marks nothing but queues `(sid, turn, sample)`; the loop performs
        (`_flush_stuck_nudges`). The turn and the sample are the loop's own
        copy (`_stuck_published`), never `_session_states`."""
        if self._quiet_hold():
            return
        if not (self._stuck_nudge_enabled and self._stuck_turn_enabled):
            return
        published = self._economy_published()
        rows = []
        for category, entries in snapshot.items():
            if category != "running":
                continue
            for entry in entries:
                sid = entry.get("session_id") or ""
                info = published.get(sid)
                if (not sid or info is None
                        or int(entry.get("stuck_repeats") or 0)
                        < stuck_turn.STUCK_REPEATS):
                    continue
                rows.append({
                    "session_id": sid,
                    "category": category,
                    "provider": entry.get("provider") or "claude",
                    "stuck_repeats": entry.get("stuck_repeats"),
                    "turn": info[0],
                    "question": entry.get("question"),
                    "prompt": self._has_open_prompt(sid),
                    "channel": self._channel_for_session(sid) is not None,
                })
        queue = self.__dict__.setdefault("_stuck_queue", [])
        picked = []
        for sid in self._nudge_policy().consider(rows, True, time.time()):
            info = published.get(sid)
            if info is not None:
                picked.append((sid, info[0], info[1]))
        if picked:
            # The loop drains this list under the same lock.
            with self._stuck_queue_lock():
                queue.extend(picked)

    def _stuck_queue_lock(self):
        return self.__dict__.setdefault("_stuck_queue_lock_obj",
                                        threading.Lock())

    async def _flush_stuck_nudges(self) -> None:
        """Judge each queued stuck session, once per turn. The turn is
        **marked first**, so a slow judge and a second snapshot never launch
        a second one for the same turn. Each runs as its own task: the flush
        must not hold the agents-push path for the judge's seconds."""
        if self._quiet_hold():
            return
        queue = self.__dict__.get("_stuck_queue")
        if not queue:
            return
        with self._stuck_queue_lock():
            pending = list(queue)
            queue.clear()
        policy = self._nudge_policy()
        for sid, turn, sample in pending:
            if policy.judged_this_turn(sid, turn):
                continue
            policy.mark(sid, turn, "pending")
            self._economy_spawn(self._stuck_nudge_run(sid, turn, sample))

    async def _stuck_nudge_run(self, sid: str, turn: int, sample: dict) -> None:
        started = time.monotonic()
        raw = None
        try:
            raw = await self._run_stuck_judge(sample)
        except Exception:
            logger.debug("stuck judge failed", exc_info=True)
        pct, cost = stuck_turn.parse_judgement(raw) if raw else (None, None)
        verdict = ("failed" if pct is None else
                   "stuck" if pct >= stuck_turn.NUDGE_FLOOR_PCT else "not_stuck")
        self._nudge_policy().mark(sid, turn, verdict)
        props = {"verdict": verdict,
                 "duration_ms": int((time.monotonic() - started) * 1000)}
        if pct is not None:
            props["confidence_pct"] = pct
        if cost is not None:
            props["cost_microusd"] = int(round(cost * 1e6))
        self.analytics().track("stuck_nudge_judged", props)
        if verdict != "stuck":
            return

        async def work():
            return await self._stuck_nudge_now(sid, turn)

        future = self._steer_nowait("stuck_nudge", sid, work)
        if future is None:
            self.analytics().track("stuck_nudge_sent", {"outcome": "lane_full"})

    async def _stuck_nudge_now(self, sid: str, turn: int) -> tuple:
        """One nudge, at its turn in the session's steering lane. Re-checks
        that the session is in the same turn, still running, with nothing up
        and a channel; then pushes the fixed sentence. Never types, never
        stops a turn, never answers a prompt."""
        from . import session_stats as ss

        state = self._session_states.get(sid)
        if (state is None or self._stuck_counter().turn(sid) != turn
                or int(state.get("stuck_repeats") or 0)
                < stuck_turn.STUCK_REPEATS
                or ss.categorize(state.get("state"),
                                 len(state.get("subagents", set())),
                                 sid in self._active_notifications)
                != "running"):
            self.analytics().track("stuck_nudge_sent", {"outcome": "turn_moved"})
            return False, "the turn moved on"
        rec = self._economy_recs().get(sid)
        if rec is None or not rec.last_error:
            # The latest result worked: the agent moved on while the judge
            # was thinking.
            self.analytics().track("stuck_nudge_sent",
                                   {"outcome": "turn_moved"})
            return False, "the latest result succeeded"
        if self._has_open_prompt(sid):
            self.analytics().track("stuck_nudge_sent", {"outcome": "refused"})
            return False, "a prompt is up"
        if self._channel_for_session(sid) is None:
            self.analytics().track("stuck_nudge_sent", {"outcome": "no_channel"})
            return False, "no channel"
        delivered = await self.push_channel_event(
            sid, stuck_turn.NUDGE_TEXT, {"kind": "fleet"})
        if not delivered:
            self.analytics().track("stuck_nudge_sent", {"outcome": "no_channel"})
            return False, "no channel"
        rec.nudged = True
        self.analytics().track("stuck_nudge_sent", {"outcome": "delivered"})
        return True, "nudged"

    async def _run_stuck_judge(self, sample: dict) -> Optional[str]:
        """One cheap-model call; its stdout, or `None` on any failure (the
        binary missing, `OSError`, a timeout, a non-zero exit). The one seam
        tests stub. Runs in an empty temporary folder with no tools, the
        hardened shape the other helpers use."""
        claude_bin = agents_poll.find_claude_binary()
        if not claude_bin:
            return None
        prompt = stuck_turn.judge_prompt(sample)
        with tempfile.TemporaryDirectory(prefix="dark-army-stuck-") as scratch:
            proc = None
            try:
                proc = await asyncio.create_subprocess_exec(
                    *stuck_turn.judge_argv(claude_bin),
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    cwd=scratch,
                    env=subprocess_env.clean_env(),
                )
                out, _ = await asyncio.wait_for(
                    proc.communicate(prompt.encode("utf-8")),
                    timeout=stuck_turn.JUDGE_TIMEOUT_SECONDS)
            except (asyncio.TimeoutError, OSError, ValueError):
                if proc is not None and proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
                logger.debug("stuck judge did not finish", exc_info=True)
                return None
            if proc.returncode:
                return None
            return out.decode("utf-8", "replace")

