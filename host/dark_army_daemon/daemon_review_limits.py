"""A Review & merge that ends, or stops, without a verdict
(`docs/card-worktrees.md`, *Review and merge*).

A reviewer on a spent account stops within a second. The stop is remembered
when it happens, because the limit notification can be dismissed; the settle
step on the agents push then gives the card its old place in the merge line
back, or says on the card that its review stopped. The snapshot executor only
marks a consult `ended` (`_bind_consults`); everything here runs on the loop,
and between popping a consult and requeueing it there is no await, so the
card's place never reads empty. A review never opens on an account with
nothing left (`launch_accounts.choose_unspent`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from typing import Optional

from . import dispatch, goals, launch_accounts, limit_resume, merges

logger = logging.getLogger("dark-army.review-limits")

#: Limit stops remembered, oldest dropped.
MAX_LIMIT_STOPS = 64
#: Repeats after one press; the next limit stop is final.
MAX_LIMIT_REPEATS = 3
#: Repeats after answers of "wait"; the next one in a row is final.
MAX_SLOW_LINE_REPEATS = 2
#: An open, stopped reviewer whose resume is at most this far off is left.
RESUME_WAIT_SECONDS = 20 * 60.0
#: How long after the stop (and after a refused close) before a close.
CLOSE_AFTER_SECONDS = 60.0
#: Refused closes before the card says it stopped.
MAX_REFUSED_CLOSES = 3


class ReviewLimitsMixin:
    """Mixed into `BobDaemon` beside the board verbs."""

    def _init_review_limits(self) -> None:
        #: session -> `{at, until, known, account}` of its usage-limit stop,
        #: with `review` once it is a reviewer's. Replaced, never mutated.
        self._review_limit_stops: dict = {}

    # -- the memory --

    def _track_review_limit_stop(self, event: str, hook: str, sid: str,
                                 msg: dict) -> None:
        """The hook intake: note a failed turn that hit a usage limit; forget
        it once the session is prompted, uses a tool or ends a turn. A
        dismissed notification and the session's end forget nothing."""
        if not sid:
            return
        if event == "add" and limit_resume.is_limit_card(msg):
            self._note_review_limit_stop(sid, msg)
            return
        if msg.get("agent_id"):
            return  # a background helper's own event says nothing of the turn
        if (event in ("tool_use", "tool_done", "tool_failed")
                or (event == "dismiss" and hook == "UserPromptSubmit")
                or (event == "add" and hook == "Stop")):
            if sid in self._review_limit_stops:
                self._review_limit_stops = {
                    k: v for k, v in self._review_limit_stops.items()
                    if k != sid}

    def _note_review_limit_stop(self, sid: str, msg: dict) -> None:
        now = time.time()
        account = self._session_account(sid)
        due, known = limit_resume.resume_at(
            str(msg.get("message") or ""),
            self._account_payloads(account, claude_only=True), now)
        before = self._review_limit_stops.get(sid) or {}
        entry = {"at": now,
                 "until": min(due, now + limit_resume.MAX_WAIT_SECONDS),
                 "known": bool(known), "account": account}
        for key in ("review", "refused"):
            if before.get(key):
                entry[key] = before[key]
        if self._is_review_session(sid):
            entry["review"] = True
        self._keep_review_limit_stop(sid, entry)

    def _keep_review_limit_stop(self, sid: str, entry: dict) -> None:
        stops = {k: v for k, v in self._review_limit_stops.items() if k != sid}
        stops[sid] = entry
        while len(stops) > MAX_LIMIT_STOPS:
            stops.pop(next(iter(stops)))
        self._review_limit_stops = stops

    def _restore_review_limit_stop(self, sid: str, raw) -> None:
        """Put back a stop saved on a consult; anything unreadable is skipped."""
        if not sid or not isinstance(raw, dict):
            return
        try:
            entry = {"at": float(raw["at"]), "until": float(raw["until"]),
                     "known": bool(raw.get("known")),
                     "account": str(raw.get("account") or ""),
                     "review": True}
        except (KeyError, TypeError, ValueError):
            return
        if sid not in self._review_limit_stops:
            self._keep_review_limit_stop(sid, entry)

    def _is_review_session(self, sid: str) -> bool:
        return any(
            (e or {}).get("purpose") == "review_merge"
            and e.get("session_id") == sid
            for e in list((self._consults or {}).values()))

    # -- the account --

    def _review_spent(self, now: float) -> dict:
        """`{account_id: (until, known)}` from reviewers' stops only: a limit
        on one model elsewhere says nothing about a review."""
        out: dict = {}
        for sid, stop in list(self._review_limit_stops.items()):
            if not stop.get("review"):
                if not self._is_review_session(sid):
                    continue
                stop = {**stop, "review": True}
                self._review_limit_stops = {**self._review_limit_stops,
                                            sid: stop}
            account = str(stop.get("account") or "")
            until = float(stop.get("until") or 0.0)
            if until <= now or account in ("", launch_accounts.OTHER_ID):
                continue
            if account not in out or until > out[account][0]:
                out[account] = (until, bool(stop.get("known")))
        return out

    def _review_account(self, now: Optional[float] = None) -> tuple:
        """`(account | None, reason, until | None)` for a review opening now.
        In-memory reads only, safe on the loop."""
        now = time.time() if now is None else now
        readings = self.launch_account_readings(now)
        enabled = bool(self.launch_accounts_enabled)
        spent = self._review_spent(now)
        account, reason, until = launch_accounts.choose_unspent(
            self._launch_accounts_ready(readings) if enabled else [], readings,
            enabled=enabled, choice=self.launch_account_choice,
            ceiling=float(self.launch_account_five_hour_percent),
            seven_day_ceiling=float(self.launch_account_seven_day_percent),
            spent={a: u for a, (u, _known) in spent.items()}, now=now)
        if until is not None and any(
                u == until and not known for u, known in spent.values()):
            until = None  # a blind retry's time is not one to promise
        return account, reason, until

    def _reviewer_account(self, account_id: str) -> Optional[dict]:
        """The account an ended reviewer ran on, when a launch may use it now:
        with room, ready, and not against the person's own choice."""
        now = time.time()
        main = str(launch_accounts.main_account().get("id") or "")
        enabled = bool(self.launch_accounts_enabled)
        if not enabled and account_id != main:
            return None
        if enabled and self.launch_account_choice not in (
                launch_accounts.CHOICE_AUTO, account_id):
            return None
        readings = self.launch_account_readings(now)
        mine = [] if account_id == main else [
            a for a in self._launch_accounts_ready(readings)
            if a.get("id") == account_id]
        if account_id != main and not mine:
            return None
        account, reason, _until = launch_accounts.choose_unspent(
            mine, readings, enabled=bool(mine), choice=account_id,
            ceiling=float(self.launch_account_five_hour_percent),
            seven_day_ceiling=float(self.launch_account_seven_day_percent),
            spent={a: u for a, (u, _known) in self._review_spent(now).items()},
            now=now)
        if account is None or account.get("id") != account_id \
                or (mine and reason != "pinned"):
            return None
        return account

    def _reviewer_transcript_sync(self, sid: str, path: str) -> bool:
        """Whether Claude Code would find this session from `path`: it looks
        under the folder named after the one it is opened in. **Executor.**"""
        found = self._claude_transcript(sid)
        return bool(found) and os.path.basename(os.path.dirname(found)) == \
            re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(path))

    async def _reviewer_to_continue(self, cid: str, path: str) -> tuple:
        """`(session id, account)` of the reviewer whose SHIP this round
        repairs, when it can be opened again in the card's folder, else
        `("", None)`: a new one is opened, as before."""
        was = self._lane_meta(cid).get("reviewer")
        if not isinstance(was, dict) or not path:
            return "", None
        sid = str(was.get("session_id") or "")
        if not sid or sid in self._review_limit_stops \
                or sid in self._session_states \
                or sid in self._board_live_ids(
                    self._agents_snapshot_cache or {}):
            return "", None
        account = self._reviewer_account(str(was.get("account") or ""))
        if account is None:
            return "", None
        try:
            there = await asyncio.get_running_loop().run_in_executor(
                None, self._reviewer_transcript_sync, sid, path)
        except Exception:
            logger.debug("could not look for a reviewer's session",
                         exc_info=True)
            there = False
        return (sid, account) if there else ("", None)

    async def _review_account_wrap(self, argv: list,
                                   account: Optional[dict] = None
                                   ) -> Optional[list]:
        """The review's argv on an account with room, chosen at the launch
        instant; None when there is none. With the accounts switch off, the
        argv is `_account_wrap`'s own. `account` is a continued reviewer's
        own, already judged."""
        reason = "the reviewer's own"
        if account is None:
            account, reason, _until = self._review_account()
        if account is None:
            return None
        if not self.launch_accounts_enabled:
            return self._split_wrap(self._remote_wrap(
                list(argv), launch_accounts.main_account()))
        wrapped, _label = await self._wrap_on_account(argv, account, reason)
        return wrapped

    # -- the settle step --

    async def _settle_ended_reviews(self) -> None:
        """From the agents push, before the pending merges: every Review &
        merge consult marked `ended`, and every open reviewer stopped on a
        usage limit."""
        if self._board is None:
            return
        changed = False
        for cid, entry in list(self._consults.items()):
            if entry.get("purpose") != "review_merge" \
                    or not self._review_entry_current(cid, entry):
                continue
            try:
                if entry.get("ended"):
                    changed |= await self._settle_ended_review(cid, entry)
                elif str(entry.get("session_id") or "") \
                        in self._review_limit_stops:
                    changed |= await self._settle_stopped_review(cid, entry)
            except Exception:
                logger.warning("could not settle the review of card %s",
                               cid[:8], exc_info=True)
        if changed:
            await self._publish_board()

    def _review_entry_current(self, cid: str, entry: dict) -> bool:
        """Still this consult, with no answer under way."""
        return self._consults.get(cid) is entry \
            and not entry.get("answering")

    def _pop_review(self, cid: str) -> None:
        self._consults.pop(cid, None)
        self._drop_hold(cid)
        self._forget_worktree_state(cid)

    @staticmethod
    def _review_card_gone(card) -> bool:
        return card is None or str(card.get("column_name") or "") != "done" \
            or str(card.get("merge_state") or "") == "merged"

    async def _settle_ended_review(self, cid: str, entry: dict) -> bool:
        card = await self._board_call("get", cid)
        if not self._review_entry_current(cid, entry):
            return False
        if entry.get("batch"):
            return await self._batch_review_ended(cid, entry, card)
        if self._review_card_gone(card):
            self._pop_review(cid)
            return True
        sid = str(entry.get("session_id") or "")
        stop = self._review_limit_stops.get(sid) if sid else None
        if stop:
            return await self._repeat_stopped_review(cid, entry, sid, stop)
        if entry.get("continued") and not entry.get("seen") \
                and await self._reopened_is_gone(entry):
            if not self._review_entry_current(cid, entry):
                return False
            # The reopened reviewer never came: the same round again with a
            # new one, once.
            self._pop_review(cid)
            self._lane_meta_set(cid, reviewer=None)
            logger.info("card %s: the reopened reviewer never appeared; "
                        "starting a new one", cid[:8])
            await self._review_merge_next_round(
                cid, int(entry.get("round") or 0), stop_if_refused=True)
            return True
        repeats = int(self._lane_meta(cid).get("limit_stops") or 0)
        note = ("no helper session appeared — check the terminal that opened"
                if entry.get("ended") == "never_appeared"
                else "the helper left without answering")
        if await self._left_to_its_goal(card):
            # The goal's own bounded retries go on: no stopped mark.
            if not self._review_entry_current(cid, entry):
                return False
            self._pop_review(cid)
            await self._note_review_end(cid, note)
            self._track_review_unjudged("other", "left_to_goal", repeats)
            logger.info("card %s: its review ended without a verdict; left "
                        "to its goal", cid[:8])
            return True
        return await self._stop_ended_review(
            cid, entry, merges.REVIEW_UNJUDGED_NOTE, note, "other", repeats)

    async def _reopened_is_gone(self, entry: dict) -> bool:
        """Whether the terminal a reviewer was reopened in is closed now, and
        closing it first where it is not: two reviewers in one folder would
        undo each other's work. False when nobody can tell."""
        pid = int(entry.get("shell_pid") or 0)
        if pid <= 1:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except OSError:
            return False
        ok, detail = await self._close_terminal_by_pid(pid)
        if not ok:
            logger.info("a reopened reviewer's terminal stays open: %s", detail)
        return ok

    async def _left_to_its_goal(self, card: dict) -> bool:
        """Whether this card's running (or finishing) goal decides what
        happens after an end with no verdict."""
        gid = str(card.get("goal_id") or "")
        goal = await self._board_call("get", gid) if gid else None
        return goals.goal_running(goal) or goals.goal_finishing(goal)

    async def _settle_answer_without_verdict(self, cid: str) -> None:
        """A Review & merge answer with no `VERDICT:` line: an end with no
        verdict like any other. The caller has popped the consult. Dark
        Army's own waiting repeat goes; a press a person made stays."""
        held = (self._card_press_waiting or {}).get(cid)
        if held and held.get("repeat"):
            self._drop_card_press_waiting(cid)
        card = await self._board_call("get", cid)
        if self._review_card_gone(card):
            return
        repeats = int(self._lane_meta(cid).get("limit_stops") or 0)
        to_goal = await self._left_to_its_goal(card)
        await self._note_review_end(cid, "the helper answered without a verdict")
        if cid in (self._card_press_waiting or {}) or cid in self._consults:
            # Pressed again already: no stop to say over the new try.
            self._track_review_unjudged("other", "requeued", repeats)
            return
        if to_goal:
            self._track_review_unjudged("other", "left_to_goal", repeats)
        else:
            await self._board_call("record_merge", cid, "blocked",
                                   merges.REVIEW_UNJUDGED_NOTE)
            self._track_review_unjudged("other", "stopped", repeats)
        logger.info("card %s: its review answered without a verdict", cid[:8])

    async def _stop_ended_review(self, cid: str, entry: dict, stored: str,
                                 note: str, cause: str,
                                 repeats: int) -> bool:
        """Record `blocked` while the consult still holds the card, then let
        it go. A group's reviewer stops every card of the group."""
        batch = self._review_batches.get(str(entry.get("batch") or ""))
        if batch is not None:
            self._pop_review(cid)
            await self._batch_stop_all(batch, "blocked", stored)
            self._track_review_unjudged(cause, "stopped", repeats)
            return True
        await self._board_call("record_merge", cid, "blocked", stored)
        if not self._review_entry_current(cid, entry):
            return False  # an answer arrived; it clears the stop
        self._pop_review(cid)
        await self._note_review_end(cid, note)
        self._track_review_unjudged(cause, "stopped", repeats)
        logger.info("card %s: its review stopped without a verdict (%s)",
                    cid[:8], cause)
        return True

    async def _repeat_stopped_review(self, cid: str, entry: dict, sid: str,
                                     stop: dict) -> bool:
        """A reviewer gone on a usage limit: the card's place back, or the
        plain stop past the cap."""
        if not stop.get("review"):
            self._keep_review_limit_stop(sid, {**stop, "review": True})
        repeats = int(self._lane_meta(cid).get("limit_stops") or 0) + 1
        if repeats > MAX_LIMIT_REPEATS:
            self._lane_meta_set(cid, limit_stops=repeats)
            return await self._stop_ended_review(
                cid, entry, merges.REVIEW_LIMIT_STOPPED_NOTE,
                merges.REVIEW_LIMIT_STOPPED_NOTE, "usage_limit", repeats)
        since = entry.get("line_since")
        if since is None:
            since = entry.get("started")
        # No await from here to the line.
        self._pop_review(cid)
        self._lane_meta_set(cid, limit_stops=repeats, resumed=True)
        account, _reason, until = self._review_account()
        self._queue_review_merge(
            cid, merges.REVIEW_LIMIT_REQUEUED_NOTE,
            int(entry.get("round") or 0),
            root=dispatch.normalise_root(str(entry.get("root") or "")),
            since=float(since or 0.0), room=account is None, room_until=until,
            repeat=True)
        await self._note_review_end(cid, merges.REVIEW_LIMIT_REQUEUED_NOTE)
        self._track_review_unjudged("usage_limit", "requeued", repeats)
        logger.info("card %s: its review stopped on a usage limit; back in "
                    "its place in the merge line", cid[:8])
        return True

    async def _settle_waiting_review(self, cid: str, entry: dict) -> None:
        """A reviewer answered `VERDICT: WAIT`: its tests never had their
        turn. The card gets its old place back, or past the cap says the line
        is slow. No verdict is stored. The caller has popped the consult."""
        repeats = int(self._lane_meta(cid).get("slow_line") or 0) + 1
        self._lane_meta_set(cid, slow_line=repeats)
        sid = str(entry.get("session_id") or "")
        if repeats > MAX_SLOW_LINE_REPEATS:
            await self._stop_waiting_review(cid, repeats)
            return
        since = entry.get("line_since")
        if since is None:
            since = entry.get("started")
        # No await from the pop to here: the place never reads empty.
        self._queue_review_merge(
            cid, merges.REVIEW_SLOW_LINE_REQUEUED_NOTE,
            int(entry.get("round") or 0),
            root=dispatch.normalise_root(str(entry.get("root") or "")),
            since=float(since or 0.0), repeat=True)
        card = await self._board_call("get", cid)
        if self._review_card_gone(card):
            self._drop_card_press_waiting(cid)
            return
        if merges.unjudged_cause(card.get("merge_note")):
            await self._board_call("record_merge", cid, "")
        root = dispatch.normalise_root(str(card.get("root") or ""))
        branch = str(card.get("worktree_branch") or "")
        tip = ""
        if root and branch:
            tip = await self._merge_tip(root, f"refs/heads/{branch}")
        self._lane_meta_set(cid, waited_tip=tip)
        await self._note_review_end(cid, merges.REVIEW_SLOW_LINE_REQUEUED_NOTE)
        self._track_review_unjudged("slow_line", "requeued", repeats)
        logger.info("card %s: its review waited for the test line; back in "
                    "its place in the merge line", cid[:8])
        # The next review cannot start while this one is in the folder.
        if sid:
            try:
                await self.close_session_terminal(sid, check_stopped=False)
            except Exception:
                logger.debug("review+merge: closing the reviewer failed",
                             exc_info=True)

    async def _stop_waiting_review(self, cid: str, repeats: int) -> None:
        """Too many waits in a row: a goal's card is its goal's, any other
        says that nothing is wrong with the change."""
        held = (self._card_press_waiting or {}).get(cid)
        if held and held.get("repeat"):
            self._drop_card_press_waiting(cid)
        card = await self._board_call("get", cid)
        if self._review_card_gone(card):
            return
        if await self._left_to_its_goal(card):
            await self._note_review_end(
                cid, "the test line was slow each time, so nothing was tested "
                     "or merged")
            self._track_review_unjudged("slow_line", "left_to_goal", repeats)
            return
        await self._board_call("record_merge", cid, "blocked",
                               merges.REVIEW_SLOW_LINE_NOTE)
        await self._note_review_end(cid, merges.REVIEW_SLOW_LINE_NOTE)
        self._track_review_unjudged("slow_line", "stopped", repeats)
        logger.info("card %s: its review waited for the test line once too "
                    "often", cid[:8])

    async def _settle_stopped_review(self, cid: str, entry: dict) -> bool:
        """An open reviewer with a limit stop: left to the automatic resume
        when that is near, else closed and its card requeued."""
        sid = str(entry.get("session_id") or "")
        if sid not in self._board_live_ids(
                getattr(self, "_agents_snapshot_cache", None) or {}):
            return False
        if not self._review_close_due(sid):
            return False
        card = await self._board_call("get", cid)
        # Read again immediately before the close.
        if not self._review_entry_current(cid, entry) \
                or not self._review_close_due(sid) \
                or self._review_card_gone(card):
            return False
        stop = self._review_limit_stops[sid]
        try:
            ok, detail = await self.close_session_terminal(
                sid, check_stopped=False)
        except Exception as exc:
            ok, detail = False, str(exc)
        if not self._review_entry_current(cid, entry):
            return False
        if ok:
            return await self._repeat_stopped_review(
                cid, entry, sid, self._review_limit_stops.get(sid) or stop)
        stop = self._review_limit_stops.get(sid)
        if stop is None:
            return False
        refused = int(stop.get("refused") or 0) + 1
        self._keep_review_limit_stop(sid, {
            **stop, "review": True, "refused": refused,
            "tried_at": time.time()})
        logger.info("card %s: its stopped review would not close: %s",
                    cid[:8], detail)
        if refused < MAX_REFUSED_CLOSES:
            return False
        return await self._stop_ended_review(
            cid, entry, merges.REVIEW_LIMIT_STOPPED_NOTE,
            merges.REVIEW_LIMIT_STOPPED_NOTE, "usage_limit",
            int(self._lane_meta(cid).get("limit_stops") or 0))

    def _review_close_due(self, sid: str) -> bool:
        stop = self._review_limit_stops.get(sid)
        if stop is None:
            return False
        now = time.time()
        policy = self.__dict__.get("_limit_resume")
        if policy is not None:
            if sid in policy.sending():
                return False
            due = policy.due_at(sid)
            if due is not None and due - now <= RESUME_WAIT_SECONDS:
                return False
        return now - max(float(stop.get("at") or 0.0),
                         float(stop.get("tried_at") or 0.0)) \
            >= CLOSE_AFTER_SECONDS

    # -- saying it --

    async def _note_review_end(self, cid: str, note: str) -> None:
        """`_note_on_card` from the loop: the write goes to the executor. A
        note that cannot be written never undoes the settle step."""
        await asyncio.get_running_loop().run_in_executor(
            None, self._note_on_card, cid, note)

    def _track_review_unjudged(self, cause: str, outcome: str,
                               repeats: int) -> None:
        self.track_event("review_ended_unjudged", {
            "cause": cause, "outcome": outcome, "repeats": int(repeats)})
