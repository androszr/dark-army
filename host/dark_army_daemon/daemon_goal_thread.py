"""A goal's thread and the sixth place Dark Army acts on a session —
`BobDaemon` inherits `GoalThreadMixin` (`docs/session-state-contract.md`,
*A goal's thread wakes a card by name*; `docs/channel-tools.md`).

`goal_thread.py` is the pure rule. This mixin is the seam:

- `_handle_goal_post_request` / `_handle_goal_read_request` — the two channel
  verbs. The caller is resolved from the port alone (no card, session or goal
  id crosses the wire), to the **one** goal whose card it is working;
- `_goal_thread_wake` / `_goal_thread_wake_now` — a named card's wake: one
  fixed line Dark Army composes (never the post's text), typed in the target
  session's steering lane, behind the guards a person's message to a card
  runs, re-checked at the lane's turn. `_goal_thread_wake_now` is the typing
  site `steering.TYPING_SITES` lists;
- `_flush_goal_thread_wakes` — a wake held for a card that was busy, each
  reconcile pass, given up after `HELD_WAKE_SECONDS`;
- `_goal_thread_copy_person` — a person's message to a card of a goal,
  copied onto the thread as fyi for the pilot. It wakes nobody.

Held wakes, the per-card wake times and the per-card post times are
**memory-only**: a restart loses them and the post stays on the thread. A
card's posts are rate-limited (`goal_thread.POSTS_PER_HOUR`); a person's copy
and Dark Army's held-wake notes are not, and the thread's own room is a
rolling window (`board.GOAL_THREAD_MAX_ROWS`), so neither is ever refused for
room.

This module must not import `daemon` at import time (`daemon.py` imports it to
build the class); `_D` resolves its module-level names at call time.
"""

from __future__ import annotations

import logging
import time

from . import goal_thread
from . import goals
from . import session_io
from . import steering
from . import worktrees
from .daemon_board import _D

logger = logging.getLogger("dark-army.goal-thread")


def _now() -> float:
    """The clock, one seam for a test."""
    return time.time()


class GoalThreadMixin:
    GOAL_POST_NO_GOAL_REFUSAL = ("this session is not working a card of a "
                                 "goal, so it has no goal thread")
    GOAL_POST_SEVERAL_GOALS_REFUSAL = ("this session works cards of more than "
                                       "one goal, so Dark Army cannot tell "
                                       "which thread to use")
    GOAL_POST_CODEX_REFUSAL = ("a Codex session cannot post on a goal "
                               "thread")
    GOAL_POST_EMPTY_REFUSAL = "a post needs some text"
    GOAL_THREAD_CAP_REFUSAL = "the card hit its wake limit"
    GOAL_THREAD_BUSY_REFUSAL = "the card is mid-turn, not waiting for input"
    GOAL_THREAD_GONE_REFUSAL = ("the card is no longer running on that "
                                "session, or its goal is not running")

    # --- state (memory-only) -------------------------------------------

    def _goal_thread_times(self) -> dict:
        return self.__dict__.setdefault("_goal_thread_wake_times", {})

    def _goal_thread_post_times(self) -> dict:
        return self.__dict__.setdefault("_goal_thread_post_times_map", {})

    def _goal_thread_post_allows(self, card_id: str) -> tuple:
        """Check and record one post for `card_id` in one synchronous step
        (no `await` between, so two concurrent posts cannot both take the last
        slot). Keyed on the card, not the session, so a fresh session on the
        same card shares the budget. A post that later fails to store keeps its
        slot: conservative on purpose."""
        now = _now()
        times = self._goal_thread_post_times().setdefault(str(card_id), [])
        times[:] = [t for t in times
                    if now - t < goal_thread.POST_WINDOW_SECONDS]
        if not goal_thread.post_rate_allows(times, now):
            return False, goal_thread.post_rate_refusal(times, now)
        times.append(now)
        return True, ""

    def _goal_thread_held_map(self) -> dict:
        return self.__dict__.setdefault("_goal_thread_held", {})

    def _goal_thread_record_wake(self, card_id: str) -> None:
        now = _now()
        times = self._goal_thread_times().setdefault(str(card_id), [])
        times[:] = [t for t in times
                    if now - t < goal_thread.WAKE_WINDOW_SECONDS]
        times.append(now)

    def _goal_thread_cap_allows(self, card_id: str) -> bool:
        return goal_thread.cap_allows(
            self._goal_thread_times().get(str(card_id), ()), _now())

    # --- who is asking ---------------------------------------------------

    async def _goal_for_session(self, session_id: str) -> tuple:
        """`(goal, caller_card, "")` for the one goal this session works a
        card of, else `(None, None, refusal)`. A card counts while it is not
        Done or its link is still live; its goal is its own id when it is the
        goal card, else its `goal_id`."""
        cards = await self._board_call("by_session", session_id) or []
        mine = [c for c in cards
                if str(c.get("column_name") or "") != "done"
                or str(c.get("link_state") or "") == "live"]
        goal_ids = {}
        for card in mine:
            gid = (str(card.get("id") or "")
                   if str(card.get("kind") or "") == goals.KIND_GOAL
                   else str(card.get("goal_id") or ""))
            if gid:
                goal_ids.setdefault(gid, card)
        if not goal_ids:
            return None, None, self.GOAL_POST_NO_GOAL_REFUSAL
        if len(goal_ids) > 1:
            return None, None, self.GOAL_POST_SEVERAL_GOALS_REFUSAL
        gid, caller = next(iter(goal_ids.items()))
        goal = await self._board_call("get", gid)
        if not goal or str(goal.get("kind") or "") != goals.KIND_GOAL:
            return None, None, self.GOAL_POST_NO_GOAL_REFUSAL
        return goal, caller, ""

    async def _goal_thread_roster(self, goal: dict) -> tuple:
        cards = await self._board_call("cards") or []
        children = goals.goal_children(str(goal["id"]), cards)
        roster = goal_thread.members(goal, children,
                                     dict(self._nicknames_shown))
        return roster, cards

    # --- the post ----------------------------------------------------------

    async def _handle_goal_post_request(self, msg: dict) -> dict:
        """`dark_army_goal_post`. **The hook socket authenticates nothing**,
        so the request carries no card, session or goal id: the caller is
        resolved fresh from the port (`_board_request_session_fresh`), then
        to the one goal it works a card of. Wakes are typed before the post
        is stored (the reply names them either way); the post's text is
        never typed."""
        port = int(msg.get("port") or 0)
        sid = ((await self._board_request_session_fresh(port) or "")
               if port else "")
        if not sid:
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        if self._board is None:
            return {"ok": False, "detail": "the board is not open"}
        if self._session_provider(sid) == "codex":
            return {"ok": False, "detail": self.GOAL_POST_CODEX_REFUSAL}
        text = str(msg.get("text") or "").strip()[:goal_thread.MAX_POST_CHARS]
        if not text:
            return {"ok": False, "detail": self.GOAL_POST_EMPTY_REFUSAL}
        goal, caller, refusal = await self._goal_for_session(sid)
        if goal is None:
            return {"ok": False, "detail": refusal}
        gid = str(goal["id"])
        caller_id = str((caller or {}).get("id") or "")
        allowed, rate_refusal = self._goal_thread_post_allows(caller_id)
        if not allowed:
            self._log_card_event(
                goal, "goal_thread_refused", session_id=sid,
                poster="pilot" if caller_id == gid else "card")
            return {"ok": False, "detail": rate_refusal}
        roster, _cards = await self._goal_thread_roster(goal)
        me = next((m for m in roster if m.card_id == caller_id), None)
        pilot = caller_id == gid
        poster_name = ("the pilot" if pilot else
                       (self._nicknames_shown.get(sid) or "").strip()
                       or worktrees.short_id(caller_id))
        poster_id8 = worktrees.short_id(caller_id)
        running = goals.goal_running(goal)

        wake_names, told_names = goal_thread.parse(text)
        wake_hits, wake_miss, wake_amb = goal_thread.resolve(
            wake_names, roster, caller_id)
        told_hits, told_miss, told_amb = goal_thread.resolve(
            told_names, roster, caller_id)
        told_ids = {m.card_id for m in told_hits}
        wake_hits = [m for m in wake_hits if m.card_id not in told_ids]
        unmatched = list(dict.fromkeys(wake_miss + told_miss))
        ambiguous = list(dict.fromkeys(wake_amb + told_amb))

        woken, held, told, capped = [], [], [m.label for m in told_hits], []
        for member in wake_hits:
            if member.session_id and member.session_id == sid:
                continue
            outcome = await self._goal_thread_decide(
                member, goal, running, poster_name, poster_id8)
            if outcome == "woken":
                woken.append(member.label)
            elif outcome == "held":
                held.append(member.label)
            elif outcome == "capped":
                capped.append(member.label)
                told.append(member.label)
            else:
                told.append(member.label)
        if capped and not pilot:
            lead = roster[0]
            if lead.label not in told and lead.label not in woken:
                told.append(lead.label)
        told = list(dict.fromkeys(told))

        delivery = goal_thread.delivery_words(
            woken, held, told, unmatched, ambiguous, running, capped)
        reply = goal_thread.reply_words(
            woken, held, told, unmatched, ambiguous, running, capped)
        row, detail = await self._board_call(
            "add_message", gid, sid, text, "post", "goal_thread", delivery)
        if row is None:
            if woken:
                return {"ok": False, "detail": (
                    "Woke " + ", ".join(woken) + ", but the post could not "
                    f"be stored: {detail}. Do not post it again.")}
            return {"ok": False,
                    "detail": f"the post could not be stored: {detail}"}
        await self._publish_board()
        self._log_card_event(
            goal, "goal_thread_post", session_id=sid, woken=len(woken),
            told=len(told), unmatched=len(unmatched) + len(ambiguous),
            capped=len(capped), poster="pilot" if pilot else "card",
            running=bool(running),
            pruned=int((row or {}).get("pruned") or 0))
        return {"ok": True, "detail": reply}

    async def _goal_thread_decide(self, member, goal: dict, running: bool,
                                  poster_name: str, poster_id8: str) -> str:
        """What a post naming `member` does to it: `"woken"` (typed),
        `"held"` (waits for the card to stop), `"capped"` (over its hourly
        limit, told only) or `"told"` (told only: the goal is not running, the
        card is not live, it is Codex, or the typing was refused)."""
        if not running:
            return "told"
        if not member.live or not member.session_id:
            return "told"
        sid = member.session_id
        if self._session_provider(sid) == "codex":
            return "told"
        if not self._goal_thread_cap_allows(member.card_id):
            return "capped"
        if member.card_id in self._goal_thread_held_map():
            self._goal_thread_join_held(member, poster_name)
            return "held"
        if not self._goal_thread_stopped(sid):
            self._goal_thread_hold(member, goal, poster_name, poster_id8)
            return "held"
        line = goal_thread.wake_line(poster_name, poster_id8,
                                     str(goal.get("title") or ""))
        ok, detail = await self._goal_thread_wake(member.card_id, sid, line)
        if ok:
            return "woken"
        if detail == self.GOAL_THREAD_CAP_REFUSAL:
            return "capped"
        if detail in self._goal_thread_holding():
            self._goal_thread_hold(member, goal, poster_name, poster_id8)
            self._goal_thread_held_map()[member.card_id]["draft"] = (
                detail == _D.TERMINAL_DRAFT_REFUSAL)
            return "held"
        logger.info("goal thread: could not wake card %s (%s)",
                    member.id8, detail)
        return "told"

    def _goal_thread_holding(self) -> tuple:
        """The refusals that keep a wake held rather than told or dropped."""
        return (self.GOAL_THREAD_BUSY_REFUSAL, _D.PROMPT_BLOCKED_REFUSAL,
                _D.CARD_MESSAGE_QUESTION_REFUSAL, _D.TERMINAL_DRAFT_REFUSAL)

    def _goal_thread_gate_up(self, sid: str) -> bool:
        return bool(sid in self._prompts_by_session()
                    or self._unheard_shown(sid)
                    or self._questions.get(sid)
                    or self._pending_questions.get(sid))

    def _goal_thread_stopped(self, sid: str) -> bool:
        """`_type_goal_wake`'s reading: stopped is `waiting` / `sleeping` off
        `_reconciled_categories()`, and no dialog owns the input line."""
        return (self._reconciled_categories().get(sid)
                in ("waiting", "sleeping")
                # Its question is with a Lead: not free for a wake.
                and not (self._session_states.get(sid) or {}).get("with_who")
                and not self._goal_thread_gate_up(sid))

    def _goal_thread_hold(self, member, goal: dict, poster_name: str,
                          poster_id8: str) -> None:
        self._goal_thread_held_map()[member.card_id] = {
            "goal_id": str(goal["id"]), "session_id": member.session_id,
            "label": member.label, "title": str(goal.get("title") or ""),
            "poster": poster_name, "poster_id8": poster_id8,
            "posters": [poster_name], "since": _now()}

    def _goal_thread_join_held(self, member, poster_name: str) -> None:
        """A second post naming a held card joins its entry: one wake."""
        entry = self._goal_thread_held_map().get(member.card_id)
        if entry is not None and poster_name not in entry["posters"]:
            entry["posters"].append(poster_name)

    # --- the wake ------------------------------------------------------

    async def _goal_thread_wake(self, card_id: str, sid: str,
                                line: str) -> tuple:
        """Queue one wake in the session's steering lane (`_type_goal_wake`'s
        shape). `(ok, detail)`; never raises."""
        try:
            return await self._steer(
                "goal_thread_wake", sid, {},
                work=lambda: self._goal_thread_wake_now(card_id, sid, line))
        except Exception:
            logger.warning("goal thread wake failed for %s", str(card_id)[:8],
                           exc_info=True)
            return False, "the wake could not be queued"

    async def _goal_thread_wake_now(self, card_id: str, sid: str,
                                    line: str) -> tuple:
        """The lane body, at its turn: the card is still live on the same
        session, its goal still running, the session stopped and no dialog on
        it, not Codex; the pid re-resolved; then the fixed line behind
        `INPUT_LINE_CLEAR`, the Enter held back if a dialog opens in between.
        `(ok, detail)`."""
        if self._board is None:
            return False, "the board is not open"
        card = await self._board_call("get", card_id)
        if (not card or str(card.get("session_id") or "") != sid
                or str(card.get("link_state") or "") != "live"):
            return False, self.GOAL_THREAD_GONE_REFUSAL
        gid = (str(card.get("id")) if str(card.get("kind") or "")
               == goals.KIND_GOAL else str(card.get("goal_id") or ""))
        goal = await self._board_call("get", gid) if gid else None
        if not goal or not goals.goal_running(goal):
            return False, self.GOAL_THREAD_GONE_REFUSAL
        if self._session_provider(sid) == "codex":
            return False, _D.CARD_MESSAGE_CODEX_REFUSAL
        if self._unheard_shown(sid):
            return False, self.GOAL_THREAD_BUSY_REFUSAL     # held, not dropped
        if sid in self._prompts_by_session():
            return False, _D.PROMPT_BLOCKED_REFUSAL
        # Both dialog readings, as `_message_card_now` does and for its
        # reason: an `AskUserQuestion` never reaches `_prompts_by_session()`.
        if self._questions.get(sid) or self._pending_questions.get(sid):
            return False, _D.CARD_MESSAGE_QUESTION_REFUSAL
        if self._reconciled_categories().get(sid) not in ("waiting",
                                                          "sleeping"):
            return False, self.GOAL_THREAD_BUSY_REFUSAL
        pid = None
        st = self._session_states.get(sid)
        if st:
            pid = self._ensure_session_pid(sid, st)
        if pid is None:
            pid = self._roster_pid(sid)
        if not pid:
            return False, _D.CARD_MESSAGE_NO_PID_REFUSAL
        # Never into a person's draft, and before the cap: a refusal spends
        # no wake. Clearing own words takes time, so the dialogs again.
        if not await self._input_line_ready(sid, route="wake"):
            return False, (self.GOAL_THREAD_BUSY_REFUSAL
                           if self._unheard_shown(sid)
                           else _D.TERMINAL_DRAFT_REFUSAL)
        if sid in self._prompts_by_session():
            return False, _D.PROMPT_BLOCKED_REFUSAL
        if self._questions.get(sid) or self._pending_questions.get(sid):
            return False, _D.CARD_MESSAGE_QUESTION_REFUSAL
        # Check and record in one step, here: the lane runs one body per
        # target at a time and nothing is awaited between the two, so two
        # posts naming one card at its last slot cannot both pass.
        if not self._goal_thread_cap_allows(card_id):
            return False, self.GOAL_THREAD_CAP_REFUSAL
        self._goal_thread_record_wake(card_id)
        self._lead_own_typed(sid)
        with steering.composing():
            result = await session_io.send_text(
                pid, "", _D.INPUT_LINE_CLEAR + line,
                still_clear=lambda: not self._goal_thread_gate_up(sid))
        if not (result and result.get("sent")):
            self._lead_own_untyped(sid)
            return False, (_D._typed_nothing_refusal(result)
                           or _D.NO_TYPING_WINDOW_REFUSAL)
        logger.info("goal thread: woke card %s session %s",
                    card_id[:8], sid[:12])
        return True, "sent"

    # --- held wakes -----------------------------------------------------

    async def _goal_thread_note(self, goal_id: str, text: str) -> None:
        # Unrated on purpose: a note is bounded by held wakes, at most one per
        # target and each under `WAKES_PER_HOUR`.
        await self._board_call("add_message", goal_id, "bob", text, "note",
                               "goal_thread")  # `card_messages`' author

    async def _flush_goal_thread_wakes(self) -> None:
        """Each reconcile pass: land, give up or drop every held wake. Never
        raises past one entry."""
        if self._quiet_hold():
            return
        held = self._goal_thread_held_map()
        if not held or self._board is None:
            return
        cards = {str(c["id"]): c for c in (await self._board_call("cards") or [])}
        now = _now()
        changed = False
        for card_id in list(held):
            # Claimed before anything is awaited: a post that arrives during
            # the wake starts a new held entry rather than joining one about
            # to be discarded.
            entry = held.pop(card_id, None)
            if entry is None:
                continue
            try:
                done = await self._goal_thread_settle(card_id, entry,
                                                      cards, now)
            except Exception:
                logger.warning("goal thread held wake failed", exc_info=True)
                done = False
            if done:
                changed = True
            elif card_id in held:
                newer = held[card_id]
                newer["since"] = min(newer["since"], entry["since"])
                newer["posters"] = list(dict.fromkeys(
                    entry["posters"] + newer["posters"]))
            else:
                held[card_id] = entry
        if changed:
            await self._publish_board()

    async def _goal_thread_settle(self, card_id: str, entry: dict,
                                  cards: dict, now: float) -> bool:
        """One held entry. `True` when it is finished with (typed, given up
        or dropped), `False` to keep waiting."""
        gid = entry["goal_id"]
        goal = cards.get(gid)
        card = cards.get(card_id)
        label = entry["label"]
        waited = max(int(now - entry["since"]), 0)

        async def finish(outcome: str, note: str) -> bool:
            await self._goal_thread_note(gid, note)
            self._log_card_event(goal or {"id": gid}, "goal_thread_wake",
                                 outcome=outcome, duration_seconds=waited)
            return True

        if (goal is None or not goals.goal_running(goal) or card is None
                or str(card.get("link_state") or "") != "live"
                or str(card.get("session_id") or "") != entry["session_id"]):
            return await finish(
                "dropped", f"Did not wake {label}: it, or the goal, is no "
                          "longer running")
        sid = entry["session_id"]
        if self._goal_thread_stopped(sid):
            if not self._goal_thread_cap_allows(card_id):
                return await finish(
                    "dropped", f"Did not wake {label}: it hit its wake limit")
            line = goal_thread.wake_line(entry["poster"], entry["poster_id8"],
                                         entry["title"])
            ok, detail = await self._goal_thread_wake(card_id, sid, line)
            entry["draft"] = detail == _D.TERMINAL_DRAFT_REFUSAL
            if ok:
                who = " and ".join(entry["posters"])
                return await finish("typed", f"Woke {label} for {who}'s post")
            if detail == self.GOAL_THREAD_CAP_REFUSAL:
                return await finish(
                    "dropped", f"Did not wake {label}: it hit its wake limit")
            if detail not in self._goal_thread_holding():
                return await finish("dropped",
                                    f"Did not wake {label}: {detail}")
        else:
            entry["draft"] = False
        if now - entry["since"] >= goal_thread.HELD_WAKE_SECONDS:
            why = ("unsent words stayed in its terminal for 30 minutes"
                   if entry.get("draft")
                   else "it never stopped within 30 minutes")
            return await finish("gave_up", f"Did not wake {label}: {why}")
        return False

    # --- the read ---------------------------------------------------------

    async def _handle_goal_read_request(self, msg: dict) -> dict:
        """`dark_army_goal_read`: the last posts and the names a post may use.
        Attributed as the post is; writes nothing."""
        port = int(msg.get("port") or 0)
        sid = ((await self._board_request_session_fresh(port) or "")
               if port else "")
        if not sid:
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        if self._board is None:
            return {"ok": False, "detail": "the board is not open"}
        goal, _caller, refusal = await self._goal_for_session(sid)
        if goal is None:
            return {"ok": False, "detail": refusal}
        roster, _cards = await self._goal_thread_roster(goal)
        rows = [m for m in (await self._board_call("messages",
                                                   str(goal["id"])) or [])
                if str(m.get("via") or "") == "goal_thread"]
        return {"ok": True, "detail": goal_thread.render_read(
            rows[-goal_thread.READ_POSTS:], roster,
            dict(self._nicknames_shown))}

    # --- the person's copy -------------------------------------------------

    async def _goal_thread_copy_person(self, card: dict, text: str) -> None:
        """A person's message typed to a card of a goal, copied onto the goal's
        thread as fyi for the pilot. Wakes nobody. Never raises."""
        try:
            gid = str((card or {}).get("goal_id") or "")
            if (not gid or self._board is None
                    or str(card.get("kind") or "") == goals.KIND_GOAL):
                return
            sid = str(card.get("session_id") or "")
            nick = (self._nicknames_shown.get(sid) or "").strip() if sid else ""
            code = worktrees.short_id(card.get("id"))
            where = f"{code} ({nick})" if nick else code
            # Unrated on purpose: bounded by a person's typing, and the
            # original stays on the card it was typed to.
            row, detail = await self._board_call(
                "add_message", gid, "user", text, "post", "goal_thread",
                f"Typed to {where} by you · Told the pilot")
            if row is None:
                logger.info("goal thread: the person's copy was not stored "
                            "(%s)", detail)
                return
            await self._publish_board()
            goal = await self._board_call("get", gid)
            if goal:
                self._log_card_event(
                    goal, "goal_thread_post", woken=0, told=1, unmatched=0,
                    capped=0, poster="person",
                    running=bool(goals.goal_running(goal)),
                    pruned=int(row.get("pruned") or 0))
        except Exception:
            logger.debug("goal thread: the person's copy failed",
                         exc_info=True)
