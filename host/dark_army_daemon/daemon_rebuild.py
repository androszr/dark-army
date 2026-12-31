"""The Chief Agent's Rebuild & restart: the facts, the offer, the press, the
hold on the merge line, the one task and the line after the restart.

`StandingRebuildMixin` is inherited by `BobDaemon`. The pure rules are
`chief_rebuild`; the build, the install and the restart are the menu-bar
app's, asked through two observer calls (`on_standing_build`,
`on_standing_restart`) and answered through `standing_build_done` /
`standing_restart_answer`. Nothing starts a restart nobody decided on: the
press is a Lead's, on the Chief Agent's hand-off (`docs/chief-agent.md`, *He
decides on Rebuild & restart*).

Loop, except `_rebuild_facts_sync` and the record writes (their own one-worker
executor, so two writes never land out of order). The hold is memory only:
a restart always starts with a free line.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import logging
import time

from . import (branch_merges, chief, chief_rebuild, deploys, dispatch, merges,
               paths, rebuild_state, review_run, work_record)

logger = logging.getLogger(__name__)

#: How often the task looks while a press is being carried out.
POLL_SECONDS = 2.0
#: How long the app may take to answer the build (`build.sh` stops at 900 s).
BUILD_ANSWER_SECONDS = 1200.0
#: How long the app may take to answer the install.
INSTALL_ANSWER_SECONDS = 600.0
#: How long the old process may live after saying it restarts.
RESTART_GRACE_SECONDS = 120.0
_LOG_LIMIT = 1024 * 1024

#: The hold's readings under which no merge starts.
HELD = ("building", "restarting", "quiet")


class StandingRebuildMixin:
    """Mixed into `BobDaemon`."""

    chief_rebuilds_enabled: bool = True
    _running_version: str = ""
    _rb_phase: str = ""          # "" / waiting / building / ready / restarting
    _rb_task = None
    _rb_rec = None
    _rb_pressing: bool = False
    _rb_offering: bool = False
    _rb_build_future = None
    _rb_restart_future = None
    _rb_stale_first: float = 0.0
    _rb_stale_last: float = 0.0
    _rb_retry_at: float = 0.0
    _rb_held_since = None
    _rb_next_by: str = ""
    _rb_writer = None
    _rb_root: str = ""
    _rb_starting: int = 0        # merges past their gate, not yet recorded
    _rb_offer: tuple = ()        # (tip, line) told but not yet delivered

    # -- seams ---------------------------------------------------------------

    def _standing_now(self) -> float:
        return time.time()

    async def _standing_sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    # -- the record ----------------------------------------------------------

    def _standing_record(self) -> dict:
        if self._rb_rec is None:
            self._rb_rec = chief_rebuild.record_defaults()
        return self._rb_rec

    def _standing_save(self):
        """Queue the record's write; the returned future is done once it is on
        disk. Writes land in the order they were asked for."""
        if self._rb_writer is None:
            self._rb_writer = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="rebuild-record")
        return asyncio.wrap_future(self._rb_writer.submit(
            chief_rebuild.save, dict(self._standing_record()),
            paths.CHIEF_REBUILD_PATH))

    # -- the facts -----------------------------------------------------------

    def _standing_git(self, root: str, *args) -> tuple:
        ok, out, _why = self._git_blocking(
            work_record._git_read(root) + list(args), root, limit=_LOG_LIMIT)
        return ok, out.decode("utf-8", "replace")

    def _rebuild_facts_sync(self, failed_commit: str = "") -> dict:
        """What git says. **Executor.** `known` is False on any read that
        failed, so a failure is never "nothing new"."""
        from .daemon_board import _find_own_checkout
        facts = {"known": False, "root": "", "running": "", "tip": "",
                 "head": "", "on_main": False, "changes": [], "dirty": [],
                 "failed_same": False}
        root = _find_own_checkout()
        if not root:
            return facts
        root = dispatch.normalise_root(str(root))
        facts["root"] = root

        def commit(ref: str) -> str:
            ok, out = self._standing_git(root, "rev-parse", "--verify", "-q",
                                         f"{ref}^{{commit}}")
            return out.strip() if ok else ""

        ref = chief_rebuild.commit_of(self._running_version)
        facts["running"] = commit(ref) if ref else ""
        trunk = self._merge_trunk_sync(root)
        facts["tip"] = commit(f"refs/heads/{trunk}") if trunk else ""
        facts["head"] = commit("HEAD")
        if not (facts["running"] and facts["tip"] and facts["head"]):
            return facts
        behind, _ = self._standing_git(root, "merge-base", "--is-ancestor",
                                       facts["running"], facts["tip"])
        facts["on_main"] = behind and facts["head"] == facts["tip"]
        fmt = ("--format=%H%x1f%ct%x1f%s%x1f"
               "%(trailers:key=Card,valueonly,separator=%x2C)%x1e")
        ok, out = self._standing_git(
            root, "log", "--first-parent", fmt,
            f"{facts['running']}..{facts['tip']}", "--",
            *chief_rebuild.APP_PATHS)
        if not ok:
            return facts
        for block in out.split("\x1e"):
            parts = block.strip("\n").split("\x1f")
            if len(parts) != 4 or not parts[0]:
                continue
            try:
                at = float(parts[1])
            except ValueError:
                at = 0.0
            facts["changes"].append({
                "sha": parts[0], "at": at, "subject": parts[2],
                "card": parts[3].split(",")[0].strip()})
        failed = commit(failed_commit) if failed_commit else ""
        if failed:
            ok, out = self._standing_git(
                root, "rev-list", "--count", "--first-parent",
                f"{failed}..{facts['tip']}", "--", *chief_rebuild.APP_PATHS)
            if not ok:
                return facts
            facts["failed_same"] = out.strip() == "0"
        ok, out = self._standing_git(
            root, "status", "--porcelain", "-z", "--untracked-files=all",
            "--", *chief_rebuild.APP_PATHS)
        if not ok:
            return facts
        entries = iter(out.split("\0"))
        for entry in entries:
            if len(entry) < 4:
                continue
            facts["dirty"].append(entry[3:])
            if entry[0] in "RC":
                next(entries, None)
        facts["known"] = True
        return facts

    async def _standing_facts(self) -> dict:
        """The git reading plus what only the loop knows."""
        loop = asyncio.get_running_loop()
        record = self._standing_record()
        facts = await loop.run_in_executor(
            None, self._rebuild_facts_sync, record["failed_commit"])
        rebuild = getattr(self, "_rebuild", None) or {}
        facts.update(
            available=bool(rebuild.get("available") and facts["root"]
                           and self._observers_implementing(
                               "on_standing_build")),
            enabled=bool(self.chief_rebuilds_enabled),
            busy=bool(rebuild.get("rebuilding") or rebuild.get("restarting")),
            prompt_open=self._prompt_holds_restart(),
            last_attempt_at=record["last_attempt_at"],
            now=self._standing_now())
        return facts

    async def _standing_titles(self, changes) -> list:
        """Each merge by its card's title, a plain commit by its subject."""
        titles = []
        for change in changes:
            title = ""
            cid = change.get("card")
            if cid and getattr(self, "_board", None) is not None:
                row = await self._board_call("get", cid)
                title = str((row or {}).get("title") or "")
            titles.append(title or str(change.get("subject") or ""))
        return titles

    # -- the offer -----------------------------------------------------------

    def _standing_mark_stale(self) -> None:
        now = self._standing_now()
        if not self._rb_stale_first:
            self._rb_stale_first = now
        self._rb_stale_last = now

    def _standing_merge_landed(self) -> None:
        self._standing_mark_stale()

    async def _standing_offer_tick(self) -> None:
        """From the agents push: once merges have settled, tell the Chief
        Agent, one line per tip of main."""
        if self._quiet_hold():
            return
        self._standing_keep_offer()
        now = self._standing_now()
        if (not self._rb_stale_first or self._rb_offering or self._rb_phase
                or not self.chief_rebuilds_enabled or now < self._rb_retry_at):
            return
        if (now - self._rb_stale_last < chief_rebuild.SETTLE_SECONDS
                and now - self._rb_stale_first
                < chief_rebuild.SETTLE_MAX_SECONDS):
            return
        self._rb_offering = True
        try:
            facts = await self._standing_facts()
            reason, _words = chief_rebuild.verdict(facts)
            record = self._standing_record()
            if reason in chief_rebuild.PASSING:
                self._rb_retry_at = max(
                    now + chief_rebuild.SETTLE_SECONDS,
                    record["last_attempt_at"]
                    + chief_rebuild.MIN_BETWEEN_SECONDS)
                return
            self._rb_stale_first = 0.0
            if reason or facts["tip"] in (record["offered_commit"],
                                          *self._rb_offer[:1]):
                return
            titles = await self._standing_titles(facts["changes"])
            line = chief_rebuild.offer_line(titles, len(facts["changes"]))
            # Recorded as offered only once delivered (`_standing_briefed`).
            self._rb_offer = (facts["tip"], line)
            self._chief_tell(line)
            self._chief_nudge()
        finally:
            self._rb_offering = False

    def _standing_keep_offer(self) -> None:
        """A new or absent Chief Agent session drops the gathered lines: an
        offer not yet delivered is told again."""
        if not self._rb_offer or not self.chief_rebuilds_enabled:
            return
        state = self._chief_state()
        line = self._rb_offer[1]
        gathered = {chief.split_times(x)[0] for x in
                    [*(state.get("held_notes") or []),
                     *(state.get("lines") or [])]}
        if line not in gathered:
            self._chief_tell(line)
            self._chief_nudge()

    def _standing_offer_again(self, at: float) -> None:
        """A passing refusal or a missed gap: offered once more from `at`."""
        self._standing_record()["offered_commit"] = ""
        self._rb_offer = ()
        self._standing_mark_stale()
        self._rb_retry_at = at

    # -- the press -----------------------------------------------------------

    async def request_standing_rebuild(self, session_id: str) -> tuple:
        """The Chief Agent's decision, pressed by a Lead: `(ok, words)`. An
        accepted press is not a done one."""
        if self._rb_pressing or self._rb_phase:
            self._standing_track("refused", "busy", decided_by="chief")
            return False, chief_rebuild.WORDS["busy"]
        self._rb_pressing = True
        try:
            facts = await self._standing_facts()
            reason, words = chief_rebuild.verdict(facts)
            if reason:
                self._standing_track("refused", reason, decided_by="chief",
                                     cards=len(facts["changes"]))
                if reason in chief_rebuild.PASSING and reason != "busy":
                    self._standing_offer_again(max(
                        self._standing_now() + chief_rebuild.SETTLE_SECONDS,
                        self._standing_record()["last_attempt_at"]
                        + chief_rebuild.MIN_BETWEEN_SECONDS))
                return False, words
            titles = await self._standing_titles(facts["changes"])
            # The person may have pressed while the facts were read. From
            # here to the task there is no await: a later press of theirs
            # finds this one waiting and ends it.
            if self._standing_app_rebuilding():
                return False, chief_rebuild.WORDS["busy"]
            now = self._standing_now()
            self._standing_record().update(
                state="waiting", outcome="", decided_by="chief",
                from_commit=facts["running"], to_commit="", titles=titles,
                cards=len(facts["changes"]), asked_at=now,
                oldest_at=min(c["at"] for c in facts["changes"]),
                told=False, line="")
            self._rb_offer = ()
            self._rb_phase = "waiting"
            self._rb_root = facts["root"]
            # Queued before the task's own writes, so it lands first.
            self._standing_save()
            self._rb_task = asyncio.ensure_future(
                self._standing_task(facts["root"]))
        finally:
            self._rb_pressing = False
        return True, chief_rebuild.ACCEPTED

    def _standing_app_rebuilding(self) -> bool:
        """Whether the app reports a rebuild or a restart under way."""
        rebuild = getattr(self, "_rebuild", None) or {}
        return bool(rebuild.get("rebuilding") or rebuild.get("restarting"))

    def _standing_cancel(self) -> None:
        task, self._rb_task = self._rb_task, None
        self._rb_phase = ""
        if task is not None:
            task.cancel()

    def _standing_person_press(self) -> None:
        """The person's own press ends a waiting or a ready one and runs as
        today."""
        self._rb_offer = ()
        if self._rb_phase in ("waiting", "ready"):
            self._standing_cancel()
            self._standing_record()["state"] = ""
            self._standing_hold_sync()

    def _standing_note_rebuild(self, before: dict, facts: dict) -> None:
        """From `set_rebuild_state`: who started the rebuild now reported."""
        ours = bool((facts or {}).get("standing")) or self._rb_phase == "building"
        after = getattr(self, "_rebuild", None) or {}
        was, now_running = (bool(before.get("rebuilding")),
                            bool(after.get("rebuilding")))
        changed = False
        record = self._standing_record()
        if now_running and not was and not ours:
            self._standing_person_press()
            now = self._standing_now()
            record.update(state="", decided_by=self._rb_next_by or "person",
                          pressed_at=now, last_attempt_at=now)
            self._rb_next_by = ""
            changed = True
        elif was and not now_running and not ours:
            if after.get("last_outcome") == "failed":
                self._standing_track(
                    "build_failed", "none",
                    decided_by=record["decided_by"] or "person")
            elif after.get("last_outcome") == "ok":
                record["failed_commit"] = ""
                changed = True
        if changed:
            try:
                self._standing_save()
            except RuntimeError:
                logger.debug("no loop to write the rebuild record on")
        self._standing_hold_sync()

    # -- the hold ------------------------------------------------------------

    def _restart_hold(self) -> str:
        """`""`, `waiting`, `building`, `restarting` or `quiet`
        (`docs/quiet-time.md`). Building and restarting also hold while any
        rebuild runs, the person's included."""
        rebuild = getattr(self, "_rebuild", None) or {}
        if rebuild.get("restarting") or self._rb_phase == "restarting":
            return "restarting"
        if rebuild.get("rebuilding") or self._rb_phase in ("building",
                                                           "ready"):
            return "building"
        if self._quiet_hold():
            return "quiet"
        return "waiting" if self._rb_phase == "waiting" else ""

    def _batch_held_refusal(self) -> str:
        return (merges.QUIET_BATCH_REFUSAL if self._restart_hold() == "quiet"
                else merges.BATCH_HELD_REFUSAL)

    def _standing_hold_sync(self) -> None:
        """Start or stop the hold's clock."""
        if self._restart_hold() in HELD:
            if self._rb_held_since is None:
                self._rb_held_since = self._standing_now()
        else:
            self._standing_hold_release()

    def _standing_hold_release(self) -> None:
        """Give the waiting merges back the time they were held: a waiting
        SHIP's `since` moves on (and its `held_since`, a side-by-side one's
        clock), a waiting press gets a fresh `held_since`.
        A press's `since`, its place in line, never changes. Entries are
        replaced, never mutated."""
        began, self._rb_held_since = self._rb_held_since, None
        if began is None:
            return
        now = self._standing_now()
        held = max(0.0, now - began)
        pending = getattr(self, "_review_merge_pending", None) or {}
        if pending:
            self._review_merge_pending = {
                k: {**v, "since": float(v.get("since") or now) + held,
                    **({"held_since": float(v["held_since"]) + held}
                       if v.get("held_since") else {})}
                for k, v in pending.items()}
        waiting = getattr(self, "_card_press_waiting", None) or {}
        if waiting:
            self._card_press_waiting = {
                k: ({**v, "held_since": now}
                    if "held_since" in v or v.get("why") != "queued" else v)
                for k, v in waiting.items()}

    # -- the task ------------------------------------------------------------

    async def _standing_task(self, root: str) -> None:
        me = asyncio.current_task()
        try:
            if not await self._standing_wait_for_line(root):
                return
            head = await self._standing_build()
            if head:
                await self._standing_restart(head)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("the standing rebuild failed", exc_info=True)
            await self._standing_end("interrupted", "none",
                                     chief_rebuild.INTERRUPTED_LINE)
        finally:
            if self._rb_task is me:
                self._rb_task = None
                self._rb_phase = ""
                self._standing_hold_sync()

    @contextlib.contextmanager
    def _standing_starting(self):
        """A merge past its gate and not yet in `_merging`, `_consults` or a
        run: the line is not free while this is held."""
        self._rb_starting = self._rb_starting + 1
        try:
            yield
        finally:
            self._rb_starting -= 1

    def _standing_line_free(self, root: str) -> bool:
        """Nothing is merging and nothing that would be cut is running. A
        SHIP still waiting for a terminal to close does not block."""
        if self._rb_starting or getattr(self, "_merging", None) \
                or getattr(self, "_merge_batch", None):
            return False
        for entry in (getattr(self, "_consults", None) or {}).values():
            if (entry or {}).get("purpose") == "review_merge":
                return False
        if any((getattr(self, "_merge_all_queue", None) or {}).values()):
            return False
        for mode in (deploys.MODE, branch_merges.MODE):
            run = self._deploy_runs_by_root(mode).get(root) or {}
            if run.get("state") in review_run.LIVE_STATES:
                return False
        return True

    async def _standing_off(self) -> None:
        await self._standing_end("refused", "switched_off", "")

    async def _standing_wait_for_line(self, root: str) -> bool:
        deadline = self._standing_now() + chief_rebuild.LINE_WAIT_SECONDS
        while True:
            if not self.chief_rebuilds_enabled:
                await self._standing_off()
                return False
            if self._standing_line_free(root):
                return True
            if self._standing_now() >= deadline:
                await self._standing_end(
                    "no_gap", "line", chief_rebuild.no_gap_line("line"))
                self._standing_offer_again(
                    self._standing_now() + chief_rebuild.MIN_BETWEEN_SECONDS)
                return False
            await self._standing_sleep(POLL_SECONDS)

    async def _standing_build_answer(self) -> tuple:
        future = asyncio.get_running_loop().create_future()
        self._rb_build_future = future
        self._notify_observers("on_standing_build")
        try:
            return await asyncio.wait_for(future, BUILD_ANSWER_SECONDS)
        except asyncio.TimeoutError:
            return False, "the build did not answer"
        finally:
            self._rb_build_future = None

    def standing_build_done(self, ok: bool, error: str = "") -> None:
        """The app's answer to `on_standing_build`. Loop."""
        future = self._rb_build_future
        if future is not None and not future.done():
            if ok and self._rb_phase == "building":
                # Now, not when the task resumes: the person's own press from
                # here on ends this one instead of passing for its build.
                self._rb_phase = "ready"
            future.set_result((bool(ok), str(error or "")))

    async def _standing_build(self) -> str:
        """The commit that was built, or `""` when the press ended."""
        facts = await self._standing_facts()
        # The hour is ours, and a prompt is waited for after the build.
        facts.update(busy=False, last_attempt_at=0.0, prompt_open=False)
        reason, words = chief_rebuild.verdict(facts)
        if reason:
            await self._standing_end(
                "refused", reason,
                "" if reason == "switched_off"
                else f"\u26a0 No restart: {words}")
            return ""
        titles = await self._standing_titles(facts["changes"])
        record = self._standing_record()
        record.update(
            state="building", to_commit=facts["tip"], titles=titles,
            cards=len(facts["changes"]),
            oldest_at=min(c["at"] for c in facts["changes"]),
            last_attempt_at=self._standing_now())
        self._rb_phase = "building"
        self._standing_hold_sync()
        await self._standing_save()
        ok, error = await self._standing_build_answer()
        if not ok:
            if error == "busy":
                await self._standing_end("refused", "busy", "")
            else:
                await self._standing_end(
                    "build_failed", "none",
                    chief_rebuild.failed_line("rebuild"), failed=True)
            return ""
        return facts["head"]

    def _prompt_holds_restart(self) -> bool:
        """Whether a restart now would lose an open permission prompt. The
        one kind that survives it: a helper's, terminal-only, whose call is
        in the last file written, so it is listed again."""
        rows = getattr(self, "_permission_requests", None) or {}
        saved = getattr(self, "_saved_asks", None) or set()
        now = time.time()
        return any(
            not (row.get("agent_id") and row.get("via") == "hook"
                 and (rid, row.get("call_id")) in saved
                 and not self._ask_answerable(row, now))
            for rid, row in list(rows.items()))

    def _standing_unquiet(self, cards: list) -> str:
        """Why the restart must wait, or `""`. Pure reads of the loop's own
        memory: nothing may be awaited between this and the notify."""
        if self._prompt_holds_restart():
            return "prompt"
        if getattr(self, "_answering", None):
            return "typing"
        if self._launch_inflight(cards) or getattr(
                self, "_worktree_preparing", None):
            return "launch"
        # The line again: a review helper or a merge run may have got past
        # its gate since the build began.
        if not self._standing_line_free(self._rb_root):
            return "line"
        return ""

    async def _standing_cards(self) -> list:
        if getattr(self, "_board", None) is None:
            return []
        return await self._board_call("cards") or []

    def standing_restart_answer(self, answer: str, error: str = "") -> None:
        """The app's answer to `on_standing_restart`: `restarting`, `typing`,
        `busy`, `switched_off` or `install_failed`. Loop."""
        future = self._rb_restart_future
        if future is not None and not future.done():
            future.set_result(str(answer or "install_failed"))

    async def _standing_restart(self, head: str) -> None:
        if not self.chief_rebuilds_enabled:
            await self._standing_off()
            return
        facts = await self._standing_facts()
        if not facts["known"] or facts["head"] != head or facts["dirty"]:
            await self._standing_end("moved", "none",
                                     chief_rebuild.MOVED_LINE)
            self._standing_offer_again(
                self._standing_record()["last_attempt_at"]
                + chief_rebuild.MIN_BETWEEN_SECONDS)
            return
        record = self._standing_record()
        record["state"] = "ready"
        self._rb_phase = "ready"
        await self._standing_save()
        deadline = self._standing_now() + chief_rebuild.QUIET_WAIT_SECONDS
        why = ""
        while True:
            if not self.chief_rebuilds_enabled:
                await self._standing_off()
                return
            blocked = self._standing_unquiet(await self._standing_cards())
            if not blocked:
                # Written before the app is told: the new process reads it.
                record["state"] = "restarting"
                await self._standing_save()
                cards = await self._standing_cards()
                # No await between this look and the notify.
                blocked = self._standing_unquiet(cards)
                if not blocked and self.chief_rebuilds_enabled:
                    self._rb_phase = "restarting"
                    self._standing_hold_sync()
                    future = asyncio.get_running_loop().create_future()
                    self._rb_restart_future = future
                    self._notify_observers("on_standing_restart",
                                           record["to_commit"])
                    try:
                        answer = await asyncio.wait_for(
                            future, INSTALL_ANSWER_SECONDS)
                    except asyncio.TimeoutError:
                        answer = "install_failed"
                    finally:
                        self._rb_restart_future = None
                    if answer == "restarting":
                        end = self._standing_now() + RESTART_GRACE_SECONDS
                        while self._standing_now() < end:
                            await self._standing_sleep(POLL_SECONDS)
                        return
                    if answer == "switched_off":
                        await self._standing_off()
                        return
                    if answer == "busy" and self._standing_app_rebuilding():
                        # The person's own press got there first: the record
                        # is theirs already (`_standing_note_rebuild`).
                        return
                    if answer not in ("typing", "busy"):
                        await self._standing_end(
                            "install_failed", "none",
                            chief_rebuild.failed_line("install"), failed=True)
                        return
                    blocked = "typing" if answer == "typing" else "launch"
                    self._rb_phase = "ready"
                record["state"] = "ready"
                await self._standing_save()
            why = blocked or why
            if self._standing_now() >= deadline:
                await self._standing_end(
                    "no_gap", why or "none", chief_rebuild.no_gap_line(why))
                self._standing_offer_again(
                    record["last_attempt_at"]
                    + chief_rebuild.MIN_BETWEEN_SECONDS)
                return
            await self._standing_sleep(POLL_SECONDS)

    # -- the end, and after --------------------------------------------------

    def _standing_track(self, outcome: str, reason: str, *,
                        decided_by: str = "", cards: int = 0,
                        wait_minutes: float = 0.0,
                        oldest_hours: float = 0.0) -> None:
        try:
            self.track_event("app_rebuild_ended", {
                "decided_by": decided_by or "person", "outcome": outcome,
                "reason": reason or "none", "cards": int(cards),
                "wait_minutes": round(float(wait_minutes), 1),
                "oldest_hours": round(float(oldest_hours), 2)})
        except Exception:
            logger.debug("could not count a rebuild", exc_info=True)

    def _standing_count(self, outcome: str, reason: str = "none") -> None:
        record = self._standing_record()
        now = self._standing_now()
        asked = record["asked_at"] if record["decided_by"] == "chief" else 0
        oldest = record["oldest_at"] if outcome == "restarted" else 0
        self._standing_track(
            outcome, reason, decided_by=record["decided_by"],
            cards=record["cards"] if record["decided_by"] == "chief" else 0,
            wait_minutes=max(0.0, now - asked) / 60 if asked else 0.0,
            oldest_hours=max(0.0, now - oldest) / 3600 if oldest else 0.0)

    async def _standing_end(self, outcome: str, reason: str, line: str,
                            *, failed: bool = False) -> None:
        record = self._standing_record()
        self._standing_count(outcome, reason)
        record.update(state="done", outcome=outcome, line=line, told=False)
        if failed:
            record["failed_commit"] = record["to_commit"]
        if line:
            self._chief_tell(line)
            self._chief_nudge()
        await self._standing_save()

    def _standing_briefed(self, lines) -> None:
        """A briefing was delivered: the line owed to him is told."""
        record = self._standing_record()
        if self._rb_offer and self._rb_offer[1] in lines:
            record["offered_commit"] = self._rb_offer[0]
            self._rb_offer = ()
            self._standing_save()
        if record["line"] and not record["told"] and record["line"] in lines:
            record["told"] = True
            self._standing_save()

    def _standing_diary(self, decided_by: str, cards: int) -> None:
        self._log_event("app_rebuilt", project="", title="", card_id="",
                        session_id="", nickname="",
                        detail={"decided_by": decided_by, "cards": cards})

    def _standing_runs_sync(self, commit: str):
        """Whether this process runs `commit`: True, False, or None when it
        cannot be told. **Executor.** A short id answers without git."""
        ref = chief_rebuild.commit_of(self._running_version)
        if not ref or not commit:
            return None
        if chief_rebuild.is_sha(ref):
            return commit.startswith(ref)
        from .daemon_board import _find_own_checkout
        root = _find_own_checkout()
        if not root:
            return None
        ok, out = self._standing_git(
            dispatch.normalise_root(str(root)), "rev-parse", "--verify", "-q",
            f"{ref}^{{commit}}")
        return out.strip() == commit if ok and out.strip() else None

    async def _standing_start(self) -> None:
        """At start, before the first snapshot: read the record, say what
        became of the last press and mark the facts stale."""
        loop = asyncio.get_running_loop()
        self._rb_rec = await loop.run_in_executor(
            None, chief_rebuild.load, paths.CHIEF_REBUILD_PATH)
        await self._standing_after_restart()
        self._standing_mark_stale()

    async def _standing_after_restart(self) -> None:
        record = self._standing_record()
        state = record["state"]
        now = self._standing_now()
        # A line never delivered is owed again, once.
        owed = record["line"] if not record["told"] else ""
        runs_it = None
        if state == "restarting":
            runs_it = await asyncio.get_running_loop().run_in_executor(
                None, self._standing_runs_sync, record["to_commit"])
            if runs_it is None:
                # Unreadable is no answer: the record stays for the next
                # start to read, and nothing is said.
                return
            if runs_it:
                owed = chief_rebuild.restarted_line(
                    now, record["titles"], record["cards"])
                self._standing_count("restarted")
                record.update(state="done", outcome="restarted",
                              failed_commit="", diaried_at=now)
                self._standing_diary(record["decided_by"] or "chief",
                                     record["cards"])
            else:
                owed = chief_rebuild.OLD_BUILD_LINE
                self._standing_count("old_build")
                # `diaried_at`: the next launch must not read the stamp of
                # this failed restart as the person's own rebuild.
                record.update(state="done", outcome="old_build",
                              failed_commit=record["to_commit"],
                              diaried_at=now)
            record.update(line=owed, told=False)
        elif state in chief_rebuild.CUT_SHORT_STATES:
            owed = chief_rebuild.INTERRUPTED_LINE
            self._standing_count("interrupted")
            record.update(state="done", outcome="interrupted", line=owed,
                          told=False)
        else:
            stamp = await asyncio.get_running_loop().run_in_executor(
                None, rebuild_state.read_stamp)
            try:
                finished = float(stamp.get("finished_at") or 0.0)
                started = float(stamp.get("started_at") or 0.0)
            except (TypeError, ValueError):
                finished = started = 0.0
            if (stamp.get("ok") and record["diaried_at"] < finished
                    and now - finished <= chief_rebuild.FRESH_STAMP_SECONDS):
                by = record["decided_by"]
                if (by not in ("person", "person_word")
                        or record["pressed_at"] < started - 5):
                    by = "person"
                record.update(decided_by=by, diaried_at=now, failed_commit="")
                self._standing_count("restarted")
                self._standing_diary(by, 0)
        if owed:
            self._chief_tell(owed)
        await self._standing_save()

    def _standing_shutdown(self) -> None:
        """Before the Review & merge state is saved: give the held merges
        their time back. The record stays as it is."""
        self._standing_hold_release()
        if self._rb_task is not None:
            self._rb_task.cancel()
