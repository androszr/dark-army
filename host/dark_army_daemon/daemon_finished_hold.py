"""A finished step that is still open — `BobDaemon` inherits
`FinishedHoldMixin` (`docs/card-worktrees.md`, *A finished assistant still
open*).

`finished_hold.py` is the pure rule; this mixin gathers its facts, closes a
flagged or lost-Stop agent after a last look on the loop, and tells a goal's
step that has waited five minutes. `_goal_merge_open` (`_goal_merge_picks`,
executor), `_goal_start_held` (`_goal_decision`, executor) and
`_goal_merge_held` (loop) are memory only and replaced whole,
never edited in place: each is read from the other thread.

This module must not import `daemon` at import time (`daemon.py` imports it
to build the class).
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from . import board_queue, chief, finished_hold, input_draft, session_stats

logger = logging.getLogger("dark-army.finished-hold")


class FinishedHoldMixin:
    # --- the facts ---------------------------------------------------------

    def _finished_row(self, sid: str) -> tuple:
        """`(bucket, row)` of this session in the cached agents snapshot."""
        snapshot = getattr(self, "_agents_snapshot_cache", None) or {}
        for bucket, group in snapshot.items():
            for row in group if isinstance(group, list) else []:
                if isinstance(row, dict) and row.get("session_id") == sid:
                    return bucket, row
        return "", None

    def _lost_stop(self, sid: str) -> bool:
        """Nothing has been heard from this restored session since the start,
        that is a while ago, and Claude Code itself calls it idle: the Stop
        fired while Dark Army was down."""
        restored = getattr(self, "_restored_at", None)
        state = self._session_states.get(sid) or {}
        return bool(
            restored is not None
            and state.get("state") in ("working", "thinking")
            and state.get("last_event_monotonic") == restored
            and time.monotonic() - restored >= finished_hold.LOST_STOP_SECONDS
            and self._roster_word(sid) == "idle")

    def _own_agent_open_sync(self, card: dict, row: dict, bucket: str) -> str:
        """Why the card's own session may not be closed, `""` when it may
        (`finished_hold.why_open`). Any thread: dict reads only."""
        sid = str(row.get("session_id") or "")
        state = self._session_states.get(sid) or {}
        now = time.monotonic()
        return finished_hold.why_open(
            bucket=bucket,
            prompt=sid in self._prompts_by_session(),
            # A `waiting` hook state is a dialog up in the terminal, even
            # with no prompt row: rows are memory only, and a hold lapses.
            question=self._question_open(sid) or bool(row.get("question"))
            or state.get("state") == "waiting"
            or row.get("waiting_reason") == "question",
            decision=board_queue.decision_pending(card),
            helper=bool(row.get("with_who") or state.get("with_who")
                        or state.get("turn_parked_at")
                        or (state and self._parked_reason(state))),
            lost_stop=self._lost_stop(sid),
            hook_state=bool(state) and not sid.startswith("codex:")
            and self._session_provider(sid) in (None, "", "claude"),
            failed=row.get("waiting_reason") == "failure"
            or state.get("state") == "error",
            asked=self._asked_person(sid)
            or state.get("turn_closing") == "ask"
            or session_stats.asks_person(row.get("last_text")),
            quiet_seconds=now - state.get("last_event_monotonic", now))

    def _finished_why_sync(self, card) -> tuple:
        """`(reason, words)` for the telling only: what holds this Done card's
        folder, `("", "")` when this walk finds nothing. **Executor.**"""
        def told(reason: str) -> tuple:
            return reason, finished_hold.WORDS.get(reason, "")

        card = card if isinstance(card, dict) else {}
        cid = str(card.get("id") or "")
        if str(card.get("link_state") or "") == "dispatching" \
                or cid in (getattr(self, "_spawn_shell_pids", None) or {}) \
                or cid in (getattr(self, "_spawn_pty_pids", None) or {}) \
                or cid in (getattr(self, "_consults", None) or {}):
            return told("starting")
        snapshot = getattr(self, "_agents_snapshot_cache", None) or {}
        live = self._board_live_ids(snapshot)
        own = str(card.get("session_id") or "")
        path = str(card.get("worktree_path") or "")
        base = os.path.realpath(path).rstrip(os.sep) if path else ""
        other = False
        for bucket, group in snapshot.items():
            for row in group if isinstance(group, list) else []:
                if not isinstance(row, dict):
                    continue
                sid = str(row.get("session_id") or "")
                if not sid or sid not in live:
                    continue
                cwd = str(row.get("cwd") or "")
                where = os.path.realpath(cwd) if cwd else ""
                inside = bool(base and where and (
                    where == base or where.startswith(base + os.sep)))
                if sid != own and not inside:
                    continue
                if bucket in finished_hold.QUIET_BUCKETS:
                    continue
                if sid != own:
                    other = True
                    continue
                reason = self._own_agent_open_sync(card, row, bucket)
                if reason:
                    return told(reason)
        return told("other_agent") if other else ("", "")

    # --- the close ---------------------------------------------------------

    async def _close_finished_agent(self, card: dict, sid: str):
        """Close a finished card's assistant: the one way both callers do it.
        A `sleeping` or `finished` row is closed as ever. A flagged or
        lost-Stop one is first looked at again here on the loop, with no
        `await` between that look and the close call, and only in a terminal
        Dark Army can read whose input box is empty. `None` when it no longer
        holds, else the close's `(ok, detail)`. Loop only."""
        cid = str((card or {}).get("id") or "")
        fresh = await self._board_call("get", cid)
        bucket, row = self._finished_row(sid)
        if row is None:
            return None
        if bucket in finished_hold.QUIET_BUCKETS:
            return await self.close_session_terminal(sid)
        if not isinstance(fresh, dict) \
                or str(fresh.get("column_name") or "") != "done" \
                or str(fresh.get("session_id") or "") != sid \
                or str(fresh.get("link_state") or "") == "dispatching" \
                or self._own_agent_open_sync(fresh, row, bucket):
            return None
        lost = self._lost_stop(sid)
        state = self._session_states.get(sid) or {}
        if state.get("state") in ("working", "thinking") and not lost:
            return None
        if self._typing_in(sid):
            return None
        lanes = self.__dict__.get("_steer_lanes")
        if lanes is not None and lanes.pending(self._steer_lane_key(sid)):
            return None
        # No terminal to read, a dialog or an unreadable screen: it may hold
        # a question or half-typed words.
        handle = self._draft_handle(sid)
        if not handle or self._read_input_box(handle).state \
                != input_draft.EMPTY:
            return None
        result = await self.close_session_terminal(sid)
        if result[0]:
            how = "lost_stop" if lost else "flagged"
            self.track_event("finished_agent_closed", {"state": how})
            logger.info("card %s: closed its finished assistant (%s)",
                        cid[:8], how)
        return result

    def _typing_in(self, sid: str) -> bool:
        """The person's words sit in this terminal, or a key was just pressed
        in it. Loop only."""
        if self._input_draft(sid):
            return True
        handle = self._draft_handle(sid)
        pressed = self.__dict__.get("_box_key_at", {}).get(handle)
        return bool(handle and pressed is not None and time.monotonic()
                    - pressed < finished_hold.QUIET_SECONDS)

    # --- the telling -------------------------------------------------------

    async def _note_merge_wait(self, card: dict, now: float) -> None:
        """A goal's press only waited: remember why. Loop."""
        cid = str((card or {}).get("id") or "")
        reason, words = await asyncio.get_running_loop().run_in_executor(
            None, self._finished_why_sync, card)
        if not reason:
            sid = str(card.get("session_id") or "")
            reason = "typing" if sid and self._typing_in(sid) else "other"
            words = finished_hold.WORDS[reason]
        held = dict(self.__dict__.get("_goal_merge_held") or {})
        entry = held.get(cid) or {"since": now, "told": False}
        held[cid] = {**entry, "reason": reason, "words": words}
        self._goal_merge_held = held

    async def _settle_merge_waits(self, now: float) -> None:
        """Drop the steps that moved, add those a project hold stops (a
        finished step's merge, or a goal's ready next step), and tell the
        Chief Agent once of any held `HELD_SECONDS`. Loop."""
        merges_open = self.__dict__.get("_goal_merge_open") or {}
        starts = self.__dict__.get("_goal_start_held") or {}
        open_ = {**merges_open, **starts}
        held = {}
        for cid, entry in (self.__dict__.get("_goal_merge_held") or {}).items():
            if cid not in open_:
                continue
            # A project hold that lifted leaves no reason to say, but the step
            # still waits: its clock and its one telling stay.
            if not open_[cid] and entry.get("reason") == "project_held":
                entry = {**entry, "reason": "", "words": ""}
            held[cid] = entry
        for cid, words in open_.items():
            if words:
                entry = held.get(cid) or {"since": now, "told": False}
                held[cid] = {**entry, "reason": "project_held",
                             "words": finished_hold.hold_words(words)}
        due = [cid for cid, entry in held.items()
               if not entry.get("told") and entry.get("reason")
               and now - entry["since"] >= finished_hold.HELD_SECONDS]
        for cid in due:
            held[cid] = {**held[cid], "told": True}
        self._goal_merge_held = held
        for cid in due:
            entry = held[cid]
            card = await self._board_call("get", cid) or {}
            self._chief_note(chief.merge_held_line(
                card.get("title"), card.get("project"), cid,
                int((now - entry["since"]) // 60), entry["words"],
                start=cid in starts))
            if cid not in starts:       # the event counts finished steps
                self.track_event("goal_merge_held",
                                 {"cause": entry["reason"]})
