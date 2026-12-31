"""`SpeedUpMixin`: the daemon's half of speed up (`docs/speed-up.md`).

The person tells the Chief Agent "speed it up"; he calls `dark_army_speed_up`
with their words quoted. For a bounded while the project's parallel limit is
lifted (`_parallel_limit_for`, through `speed_up.lifted_limit`), its Prep
cards without a plan are planned while others build, and a card started in
it is told it may split its plan's parts among helpers.

* **The record** (`self._speed_up`, `{root: record}`, at most one entry) is
  **replaced, never mutated**: written on the loop, read on the executor by
  the slot gate, the queue's decision, the decoration and `_decide_speed_up`.
  Memory only: a restart ends it silently.
* **Decide on the executor, act on the loop**, goals' shape:
  `_decide_speed_up` runs in the board reconcile and stores
  `_speed_up_decision`; `_flush_speed_up` applies it on the loop and presses
  `refine_card` / `dispatch_card` through their own guards.
* **It never stops anything.** The wind-down returns the limit to the
  project's own; running runs finish and queued cards wait as before.
* **The extra places fail closed**: an extra place (claims at or over the
  project's own limit) starts only while the Mac is under the load ceiling,
  the five-hour window is under the budget's share and the person's usage
  limits are not near; an unknown reading holds.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

from . import board_queue, dispatch, speed_up
from .daemon_board import automatic_start
from .daemon_chief import CHIEF_ONLY_REFUSAL

logger = logging.getLogger("dark-army.speed-up")

#: How long a card the speed-up asked to be planned may sit in Prep with no
#: planning session recorded before the speed-up gives up on it.
REFINE_GRACE_SECONDS = 90.0


class SpeedUpMixin:
    #: `{root: record}`; the class default is never written, an instance
    #: assignment replaces it (`speed_up.py`'s record).
    _speed_up: dict = {}
    _speed_up_decision: Optional[dict] = None
    _speed_up_last_line: str = ""

    # --- reads (any thread) ------------------------------------------------

    def _speed_up_record(self, root) -> Optional[dict]:
        """The live record for `root`, or None. In-memory; never raises."""
        records = self._speed_up
        if not records:
            return None
        key = dispatch.normalise_root(str(root or ""))
        record = records.get(key) if key else None
        return record if speed_up.live(record, time.time()) else None

    def _speed_up_holds(self, root, *_unused) -> str:
        """`""`, or the sentence saying why an extra place may not start now
        (load, budget, usage limits; an unknown reading holds). Reads only
        in-memory readings, so it is safe on the executor and the loop."""
        record = self._speed_up_record(root)
        if record is None:
            return ""
        try:
            now = time.time()
            share = speed_up.share_for(record)
            pct, resets_at = self._goal_window_reading(share=share)
            return speed_up.hold_reason(
                record, load=self.fleet_load_snapshot(),
                ceiling=speed_up.load_ceiling(
                    getattr(self, "board_load_ceiling", 0)),
                pct=pct, resets_at=resets_at,
                usage_near=self._scout_usage_holds({"tool": "claude"}),
                now=now,
                autostart=bool(self.board_autostart_enabled))
        except Exception:
            logger.debug("speed-up hold reading failed", exc_info=True)
            return speed_up.hold_reason(
                record, load=None, ceiling=speed_up.SPEED_UP_LOAD_CEILING,
                pct=None, resets_at=None, usage_near=False, now=time.time(),
                autostart=bool(self.board_autostart_enabled))

    def speed_up_snapshot(self, cards=None) -> list:
        """The live speed-ups as the clients draw them (`speed_up.wire`), a
        list so a later card can widen it. `[]` when none. Executor."""
        records = self._speed_up
        if not records:
            return []
        now = time.time()
        out = []
        try:
            active = self._claiming_session_ids()
            for root, record in list(records.items()):
                if not speed_up.live(record, now):
                    continue
                running = len(self._place_claims(
                    cards or [], str(record.get("project") or ""), active))
                out.append(speed_up.wire(
                    record, running, len(record.get("refining") or ()), now,
                    limit=self._parallel_limit_for(root)))
        except Exception:
            logger.debug("speed-up snapshot failed", exc_info=True)
            return []
        return out

    # --- the verbs (loop) --------------------------------------------------

    async def _speed_up_resolve(self, request: dict) -> tuple:
        """`(root, project, refusal)`: the one enrolled folder the request
        names, by `root` or by a case-blind match of the cards' project label."""
        loop = asyncio.get_running_loop()
        known = {dispatch.normalise_root(r) for r in
                 await loop.run_in_executor(None, self._known_project_roots)}
        known.discard("")
        cards = await self._board_call("cards") or []
        wanted = dispatch.normalise_root(str(request.get("root") or ""))
        label = str(request.get("project") or "").strip().lower()
        roots: set = set()
        names: dict = {}
        for card in cards:
            root = dispatch.normalise_root(str(card.get("root") or ""))
            if not root or root not in known:
                continue
            names.setdefault(root, str(card.get("project") or ""))
            if wanted:
                if root == wanted:
                    roots.add(root)
            elif str(card.get("project") or "").strip().lower() == label:
                roots.add(root)
        if not roots:
            return "", "", "no project of that name is on the board"
        if len(roots) > 1:
            return "", "", ("more than one folder wears that name; name the "
                            "folder")
        root = next(iter(roots))
        return root, names.get(root, ""), ""

    async def speed_up_start(self, session_id: str, args: dict) -> tuple:
        """The Chief Agent speeds a project up. `(record_or_None, detail)`.

        Only his session may; the person's quoted word is required; the
        project must resolve to exactly one enrolled folder, no other
        speed-up may be live and `runs` must exceed the project's own limit.
        The record is installed first (so `start_project`'s presses see the
        lifted limit), then `start_project(root)` is pressed once."""
        if not self._is_chief_session(session_id):
            return None, CHIEF_ONLY_REFUSAL
        request, refusal = speed_up.parse_request(args, "start")
        if refusal:
            return None, refusal
        if not self.board_dispatch_enabled:
            return None, ("Dark Army is not allowed to start sessions "
                          "(turn it on under Settings ▸ Board)")
        if self._board is None:
            return None, "the board is not open"
        # A record whose time ran out but whose end the reconcile has not yet
        # written is over: close it properly before counting.
        for old_root, old in list((self._speed_up or {}).items()):
            if not speed_up.live(old, time.time()):
                await self._speed_up_finish(old_root, "expired", "none")
        if len(self._speed_up or {}) >= speed_up.SPEED_UP_MAX_ACTIVE:
            return None, ("a speed-up is already on; stop it first or wait "
                          "for it to end")
        root, project, refusal = await self._speed_up_resolve(request)
        if refusal:
            return None, refusal
        base = self._base_parallel_limit_for(root)
        if base >= speed_up.SPEED_UP_CEILING:
            return None, (f"that project already runs up to {base} at once, "
                          f"and a speed-up goes no higher than "
                          f"{speed_up.SPEED_UP_CEILING}")
        if int(request["runs"]) <= base:
            return None, (f"that project already runs {base} at once; ask "
                          f"for more than that")
        record = speed_up.new_record(root, project, request, time.time())
        self._speed_up = {root: record}
        ok, detail = await self.start_project(root)
        cards = await self._board_call("cards") or []
        if not ok and not speed_up.plan_candidates(
                cards, root, self._cancelled_card_ids()):
            self._speed_up = {}
            return None, str(detail or "there is nothing in that project to "
                                       "start or plan")
        queued = sum(1 for c in cards
                     if dispatch.normalise_root(str(c.get("root") or "")) == root
                     and str(c.get("queue_state") or "") == "queued"
                     and not board_queue.is_scout(c))
        try:
            self._chief_note(speed_up.chief_start_line(record, base))
        except Exception:
            logger.debug("could not note a speed-up start", exc_info=True)
        self.track_event("speed_up_started", {
            "minutes": int(request["minutes"]),
            "runs": self._parallel_limit_for(root), "base": base,
            "budget": str(request["budget"]), "queued": queued})
        # Only the length of the person's words is ever logged.
        logger.info("speed-up on for %s: %d runs for %d minutes (%d chars of "
                    "the person's words)", project or root,
                    int(request["runs"]), int(request["minutes"]),
                    len(str(request["persons_word"])))
        await self._publish_board()
        return record, str(detail or "")

    async def speed_up_stop(self, root: str, by: str = "person") -> tuple:
        """Stop the speed-up on `root`. `(ok, detail)`, idempotent: a refusal
        in words when none is live. Replaces the record away; never touches a
        session, a queue or a card."""
        key = dispatch.normalise_root(str(root or ""))
        record = (self._speed_up or {}).get(key) if key else None
        if record is None:
            return False, speed_up.NOT_LIVE_REFUSAL
        if not speed_up.live(record, time.time()):
            await self._speed_up_finish(key, "expired", "none")
            return False, speed_up.NOT_LIVE_REFUSAL
        by = by if by in speed_up.STOP_BY else "person"
        await self._speed_up_finish(key, "stopped", by)
        return True, ("Sped up is off; every agent that was working keeps "
                      "working")

    async def _speed_up_finish(self, root: str, why: str, by: str) -> None:
        """The record away, the end told and counted, the board published."""
        records = dict(self._speed_up or {})
        record = records.pop(root, None)
        if record is None:
            return
        self._speed_up = records
        self._speed_up_last_line = ""
        if by != "chief":
            try:
                if self._chief_session_ids():
                    self._chief_note(speed_up.chief_end_line(record, why))
            except Exception:
                logger.debug("could not note a speed-up end", exc_info=True)
        self.track_event("speed_up_ended", {
            "why": why if why in speed_up.END_REASONS else "stopped",
            "by": by if by in speed_up.STOP_BY else "none",
            "minutes_used": round(max(
                0.0, time.time() - float(record.get("started_at") or 0.0))
                / 60.0, 1),
            "extra_runs": int(record.get("extra_runs") or 0),
            "planned": int(record.get("planned") or 0),
            "load_holds": int(record.get("load_holds") or 0)})
        logger.info("speed-up on %s ended (%s)", root, why)
        await self._publish_board()

    async def _handle_speed_up_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") \
            if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        action = str(msg.get("action") or "").strip()
        args = msg.get("args") if isinstance(msg.get("args"), dict) else {}
        if action == "stop":
            if not self._is_chief_session(session_id):
                return {"ok": False, "detail": CHIEF_ONLY_REFUSAL}
            request, _ = speed_up.parse_request(args, "stop")
            roots = list(self._speed_up or {})
            if request.get("project") or request.get("root"):
                root, _project, refusal = await self._speed_up_resolve(request)
                if refusal:
                    return {"ok": False, "detail": refusal}
            elif len(roots) == 1:
                root = roots[0]
            else:
                return {"ok": False, "detail": speed_up.NOT_LIVE_REFUSAL}
            ok, detail = await self.speed_up_stop(root, by="chief")
            return {"ok": ok, "detail": detail}
        if action != "start":
            return {"ok": False, "detail": "action is start or stop"}
        record, detail = await self.speed_up_start(session_id, args)
        if record is None:
            return {"ok": False, "detail": detail}
        return {"ok": True, "detail": detail,
                "project": record.get("project"),
                "runs": int(record.get("runs") or 0),
                "until": speed_up.clock(record.get("ends_at") or 0),
                "budget": speed_up.budget_name(record)}

    # --- the decision (executor) ------------------------------------------

    def _decide_speed_up(self, cards: list, active: Optional[set] = None,
                         snapshot: Optional[dict] = None) -> None:
        """Name what a live speed-up does next: the end, one card to plan,
        the cards it planned that may now start, the pruned bookkeeping and
        the strip's line. Executor; nothing here starts anything. Never
        raises, and a pass that fails costs the speed-up a pass only."""
        self._speed_up_decision = None
        records = self._speed_up
        if not records:
            return
        try:
            root, record = next(iter(records.items()))
            now = time.time()
            if active is None:
                active = self._claiming_session_ids()
            mine = [c for c in cards
                    if dispatch.normalise_root(str(c.get("root") or "")) == root]
            by_id = {str(c.get("id") or ""): c for c in mine}
            project = str(record.get("project") or "")
            claims = len(self._place_claims(cards, project, active))
            share = speed_up.share_for(record)
            pct, resets_at = self._goal_window_reading(
                snapshot=snapshot, share=share)
            usage_near = self._scout_usage_holds({"tool": "claude"})
            budget_over = speed_up.budget_spent(share, pct, resets_at, now)

            # Bookkeeping: who is still being planned, who may now start.
            refining = set(record.get("refining") or ())
            started_at = dict(record.get("refine_at") or {})
            to_start = set(record.get("to_start") or ())
            skipped = set(record.get("skipped") or ())
            for cid in list(refining):
                card = by_id.get(cid)
                if card is None:
                    refining.discard(cid)
                    continue
                column = str(card.get("column_name") or "")
                if column == "backlog" and str(card.get("plan_path") or "").strip():
                    refining.discard(cid)
                    if (not str(card.get("queue_state") or "")
                            and not str(card.get("session_id") or "")):
                        to_start.add(cid)
                elif column != "prep":
                    refining.discard(cid)
                elif (str(card.get("refine_state") or "") == "ended"
                      and not str(card.get("plan_path") or "").strip()):
                    # The planning session ended without attaching a plan:
                    # free its place and never plan this card again here.
                    refining.discard(cid)
                    skipped.add(cid)
                elif (not str(card.get("refine_state") or "")
                      and now - float(started_at.get(cid) or 0.0)
                      > REFINE_GRACE_SECONDS):
                    # The planning session never bound or gave up: leave it
                    # to the person, and never plan it again in this record.
                    refining.discard(cid)
                    skipped.add(cid)
            for cid in list(to_start):
                card = by_id.get(cid)
                if (card is None or str(card.get("queue_state") or "")
                        or str(card.get("session_id") or "")
                        or str(card.get("column_name") or "") != "backlog"):
                    to_start.discard(cid)

            hold = self._speed_up_holds(root)
            queued = [c for c in mine
                      if str(c.get("queue_state") or "") == "queued"
                      and not board_queue.is_scout(c)]
            candidates = speed_up.plan_candidates(
                mine, root,
                refining | skipped | self._cancelled_card_ids())
            work_left = bool(queued or refining or to_start or candidates)
            empty_since = float(record.get("empty_since") or 0.0)
            if work_left:
                empty_since = 0.0
            elif not empty_since:
                empty_since = now
            probe = dict(record, empty_since=empty_since)
            why = speed_up.end_reason(
                probe, now,
                dispatch_enabled=bool(self.board_dispatch_enabled),
                budget_over=budget_over, usage_near=usage_near,
                work_left=work_left)

            refine = ""
            if (not why and not hold and candidates
                    and len(refining) < speed_up.SPEED_UP_MAX_PLANNING
                    and claims + len(refining) < speed_up.SPEED_UP_CEILING
                    and not self._auto_start_hold(root, cards)):
                refine = candidates[0]

            load_holds = int(record.get("load_holds") or 0)
            if (hold and queued
                    and claims >= self._base_parallel_limit_for(root)):
                load_holds += 1
            line = speed_up.wire(
                record, claims, len(refining), now,
                limit=self._parallel_limit_for(root))["line"]
            self._speed_up_decision = {
                "root": root, "started_at": record.get("started_at"),
                "end": why, "refine": refine, "start": sorted(to_start),
                "refining": frozenset(refining), "to_start": frozenset(to_start),
                "skipped": frozenset(skipped), "refine_at": started_at,
                "empty_since": empty_since, "load_holds": load_holds,
                "line": line}
        except Exception:
            logger.debug("speed-up decision failed", exc_info=True)
            self._speed_up_decision = None

    # --- the action (loop) ---------------------------------------------------

    async def _flush_speed_up(self) -> None:
        """Apply `_decide_speed_up`'s decision. Runs on the loop after
        `_flush_goal_starts`. Re-reads nothing it trusts: `refine_card` and
        `dispatch_card` each re-run their own guards under `_dispatch_lock`,
        and nothing here skips the plan gate or replays a queue."""
        if self._quiet_hold():
            return
        decision, self._speed_up_decision = self._speed_up_decision, None
        if not decision:
            return
        root = decision["root"]
        record = (self._speed_up or {}).get(root)
        if record is None or record.get("started_at") != decision["started_at"]:
            return
        if decision["end"]:
            await self._speed_up_finish(root, decision["end"], "none")
            return
        record = dict(
            record, refining=decision["refining"],
            to_start=decision["to_start"], skipped=decision["skipped"],
            refine_at=dict(decision["refine_at"]),
            empty_since=decision["empty_since"],
            load_holds=decision["load_holds"])
        self._speed_up = {root: record}
        publish = decision["line"] != self._speed_up_last_line
        self._speed_up_last_line = decision["line"]

        cid = decision["refine"]
        if cid and self.board_dispatch_enabled:
            ok, detail = await self.refine_card(cid)
            record = (self._speed_up or {}).get(root)
            if (record is None
                    or record.get("started_at") != decision["started_at"]):
                # Stopped, ended or replaced while the planning launched.
                await self._publish_board()
                return
            if ok:
                at = dict(record.get("refine_at") or {})
                at[cid] = time.time()
                record = dict(
                    record,
                    refining=frozenset(set(record.get("refining") or ()) | {cid}),
                    refine_at=at, planned=int(record.get("planned") or 0) + 1,
                    planned_ids=frozenset(
                        set(record.get("planned_ids") or ()) | {cid}))
                publish = True
            else:
                logger.info("speed-up could not plan card %s: %s", cid[:8],
                            str(detail)[:120])
                record = dict(record, skipped=frozenset(
                    set(record.get("skipped") or ()) | {cid}))
            self._speed_up = {root: record}

        for sid in decision["start"]:
            if not self.board_dispatch_enabled or not (
                    self._speed_up or {}).get(root):
                break
            try:
                with automatic_start():
                    ok, detail = await self.dispatch_card(sid)
                logger.info("speed-up start of planned card %s: %s", sid[:8],
                            "started" if ok else str(detail)[:120])
            except Exception:
                logger.info("speed-up could not start card %s", sid[:8],
                            exc_info=True)
            record = (self._speed_up or {}).get(root)
            if record is not None:
                self._speed_up = {root: dict(record, to_start=frozenset(
                    set(record.get("to_start") or ()) - {sid}))}
            publish = True
        if publish:
            await self._publish_board()

    # --- extra runs (loop, inside the dispatch) ------------------------------

    def _speed_up_note_start(self, card: dict, running_before: int) -> None:
        """A start above the project's own limit while sped up: counted and
        tracked. Never raises."""
        try:
            root = dispatch.normalise_root(str(card.get("root") or ""))
            record = self._speed_up_record(root)
            if record is None or running_before < self._base_parallel_limit_for(
                    root):
                return
            cid = str(card.get("id") or "")
            self._speed_up = {root: dict(
                record, extra_runs=int(record.get("extra_runs") or 0) + 1)}
            self.track_event("speed_up_extra_run_started", {
                "planned_ahead": cid in (record.get("planned_ids") or ()),
                "running": int(running_before)})
        except Exception:
            logger.debug("speed-up extra-run note failed", exc_info=True)
