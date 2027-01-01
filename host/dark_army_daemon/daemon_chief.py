"""The Chief Agent's daemon half: Bob's three verbs and his briefing feed.

`chief.py` holds the words and the diff; this mixin holds the state and
the acts (`plans/2026-12-20-chief-agent.md`, `docs/chief-agent.md`):

* **`chief_start_card`** — `dark_army_start_card`. Bob's call is the
  person's standing gesture: they opened Bob and delegated to him, so a
  start he makes is `dispatch_card` with every guard it has, under
  `_dispatch_lock`, behind the kill switch. Only Bob may call it.
* **`chief_review_merge`** — `dark_army_review_merge`. Bob's press of a
  finished card's Review & merge: the ordinary `review_merge_card`, which
  starts one Claude helper that reviews the branch, repairs it and merges
  on `VERDICT: SHIP` (a STOP, a conflict or a failed check stays the
  person's). Bob or a Lead Agents tab on Claude may call it (Bob hands
  Review & merge down to Lead Agents by design), and it needs nobody's word:
  whether a finished card merges is the Chief Agent's to decide. Support
  Agents and every other session are refused. Each step of the press reaches
  Bob as a briefing line (`chief.diff`).
* **`chief_done_card`** — `dark_army_done_card`. The person's Done press on
  a named card, with a note (and a check still to do by hand) left on its
  thread. Only a Lead Agents tab on Claude carrying a live hand-off of
  Bob's may call it; Bob, Support Agents and every other session keep the
  old limit (a session closes only its own card, `dark_army_close_card`).
* **`chief_delegate`** — `dark_army_delegate`. Hands one message to a free
  Lead Agents (or Support Agents) tab, as that conversation's own person
  (`reply_to_session`: the same lane the phone's Comm uses), and remembers
  it so the answer travels back to Bob. A busy tab is passed over; a free
  one that holds an earlier conversation is `/clear`ed first; when every
  Lead Agents tab is busy and fewer than `chief.MAX_LEAD_AGENTS` are open,
  one more is opened. Delivery after a clear or an open waits for the tab
  on its own task and tells Bob if it never comes ready. A named `tab`
  continues that conversation, uncleared — how Bob carries the person's
  answer back to a delegate that asked.
* **Questions go through Bob** — a delegate never interviews the person:
  it ends its report on a closing `chief.ASK_MARKER` block, and the briefing carries that
  to Bob as an urgent line, whether Bob or the person started the turn.
* **The briefing** (`_chief_briefer`) — every `chief.TICK_SECONDS` it looks
  at the board and the fleet; what changed is gathered and pushed into
  Bob's session as one `kind="fleet"` channel event, paced by each line's
  mark (`chief.wake_class`, `chief.due_at`): what needs somebody at once, a
  Lead's answer and work that hands him something after a short gap, news
  that asks nothing within ten minutes, progress only along with the next
  briefing. Nothing is pushed while Bob is not alive, and the
  first look after he appears is only a baseline.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import secrets
import subprocess
import threading
import time
from dataclasses import replace
from datetime import datetime
from typing import Optional

from . import alerts as alerting
from . import decision_choices
from . import chief_confirm, daemon_chief_confirm
from . import (background_watch, bearings, board_queue, cast, chat_names, chief, dispatch, identity,
               limit_resume, live_activity, merges, mission, paths, session_io)
from . import (daemon_test_limits, decision_delivery, delivery, factory_fix, input_draft,
               lead_fresh, lead_permission, lead_route, scout_agent)
from . import review_run, steering, typed_line, waiting_numbers
from .board import LIVE_RUN_STATES, MAX_QUEUED_PER_PROJECT
from .daemon_handoff_verbs import MAX_WORD_CHARS
from .work_record import argv_subjects, git_env

logger = logging.getLogger("dark-army.chief")

#: Refusals in the person's words.
CHIEF_ONLY_REFUSAL = "only the Chief Agent can do that"
#: A question the Chief Agent still has (`chief.held`): the person's verbs
#: wait until it is shown to them.
HELD_REFUSAL = ("The Chief Agent has this question. Press Show it to me now "
                "first.")
ANSWERING_REFUSAL = "The Chief Agent is answering this one now."
REVIEW_MERGE_ONLY_REFUSAL = (
    "only the Chief Agent or Lead Agents can press Review & merge")
DONE_CARD_HANDOFF_REFUSAL = (
    "only Lead Agents, working on a hand-off from the Chief Agent, can move "
    "a card to Done")
#: The note and the hand check, clamped as `close_note` and `manual_steps`.
MAX_DONE_NOTE_CHARS = 400
MAX_DONE_CHECK_CHARS = 1000
CHIEF_DELEGATE_TARGET_REFUSAL = (
    "delegate to 'mission', 'support', 'delivery' or 'scout'")
CHIEF_DELEGATE_EMPTY_REFUSAL = "say what the delegate should do"
CARDS_SUPPORT_REFUSAL = ("only a Lead Agents tab holds cards; hand Support "
                         "Agents, the Delivery Agent and the Scout Agent no cards")
#: The too-long refusal is `chief.too_long_line`: it names the real limit,
#: the room left beside Dark Army's own lines (`chief.message_room`).
CHIEF_NO_DELIVERY_REFUSAL = "the Delivery Agent could not be opened"
CHIEF_NO_SCOUT_REFUSAL = "The Scout Agent could not be opened"
CHIEF_NO_MISSION_REFUSAL = (
    "Lead Agents is not running and could not be opened")
CHIEF_NO_SUPPORT_REFUSAL = (
    "Support Agents is not running and could not be opened")
CHIEF_ALL_BUSY_REFUSAL = (
    "all {n} {who} tabs are busy; hand it over again when one finishes")
CHIEF_NO_TAB_REFUSAL = "there is no {who} tab {tab}"
NEW_JOB_REFUSAL = (
    "new_job starts a fresh conversation, so it cannot go with replaces or "
    "answers_question; nothing was sent")
CHIEF_TAB_LINE_FULL_REFUSAL = (
    "{who} already has {n} hand-offs waiting; hand this over when it "
    "finishes")
CHIEF_NO_QUESTION_REFUSAL = (
    "there is no open question that starts with those words; nothing was "
    "sent")
CHIEF_ASKER_ENDED_REFUSAL = (
    "the conversation that asked that question has ended, so nothing was "
    "sent; name a tab to send the answer to it")
GONE_AND_NO_CHIEF_REFUSAL = (
    "the conversation that asked has ended, and the Chief Agent is not open")
READY_PLAN_REFUSAL = (
    "a ready plan needs a card in Prep or Backlog with a plan, not queued or "
    "running")
READY_MERGE_REFUSAL = (
    "a ready merge needs a card in Done with its own branch, not merged and "
    "with no Review & merge under way")
#: Lines for him kept while he is away, newest.
MAX_HELD_NOTES = 10
#: Card names read for the queue's words that are kept in memory.
MAX_CARD_NAMES = 500
#: How long the one read-only `git log` for a page's commit codes may take.
GIT_NAMES_SECONDS = 2.0
#: The most commit codes one `git log` is asked, and the answers kept.
GIT_NAMES_CODES = 100
MAX_COMMIT_NAMES = 500
#: The longest a banner's words grow by when a code becomes a name.
ALERT_WORDS_CHARS = 200
#: The classes of a briefing line, most pressing first, and what the diary
#: calls a briefing each one made due.
_CLASS_ORDER = ("now", "soon", "digest", "news", "ride")
_BRIEFING_KINDS = {"now": "decision", "soon": "answer", "digest": "landed",
                   "news": "news", "ride": "progress"}
#: The milestones whose report may wait while their card moves.
_QUIET_MILESTONES = ("finished", "planned", "cancelled", "taken_back")


class ChiefMixin:
    """Bob's verbs and briefing. Mixed into `BobDaemon`."""

    # --- who Bob is ----------------------------------------------------

    def _chief_session_ids(self) -> set:
        """The ids Bob's live tab answers to: the one its terminal is bound
        to and the one the record says it was started with. Reads only the
        record and the pty table — no snapshot — so the agents snapshot's
        row naming may call it off the loop."""
        out = set()
        for entry in self._mission_extras():
            if not entry.get("chief"):
                continue
            term = self._pty.get(str(entry.get("handle") or ""))
            if term is None or term.exited:
                continue
            out.add(str(getattr(term, "session_id", "") or ""))
            out.add(str(entry.get("session_id") or ""))
        out.discard("")
        return out

    def _chief_session_id(self) -> str:
        """Bob's current session: the terminal's own binding when it has
        one, else the record's. `""` while he is not alive."""
        for entry in self._mission_extras():
            if not entry.get("chief"):
                continue
            term = self._pty.get(str(entry.get("handle") or ""))
            if term is None or term.exited:
                continue
            return str(getattr(term, "session_id", "") or entry.get("session_id") or "")
        return ""

    def _delivery_session_ids(self) -> set:
        return self._standing_session_ids("delivery")

    def _standing_session_ids(self, kind: str) -> set:
        """`_chief_session_ids` for the Delivery Agent or the Scout Agent
        (`kind` is its mark on the record): the record and the pty table
        only, so it may be asked off the loop."""
        out = set()
        for entry in self._mission_extras():
            if not entry.get(kind):
                continue
            term = self._pty.get(str(entry.get("handle") or ""))
            if term is None or term.exited:
                continue
            out.add(str(getattr(term, "session_id", "") or ""))
            out.add(str(entry.get("session_id") or ""))
        out.discard("")
        return out

    def _is_delivery_session(self, session_id: str) -> bool:
        return bool(session_id) and session_id in self._delivery_session_ids()

    def _is_chief_session(self, session_id: str) -> bool:
        """True when `session_id` is Bob's (`_chief_session_ids`)."""
        return bool(session_id) and session_id in self._chief_session_ids()

    def chief_owns(self, session_id: str = "", handle: str = "") -> bool:
        """Whether a terminal handle, or a session, is the Chief Agent's, the
        Delivery Agent's or the Scout Agent's: the paired bot may type into
        none of them. In each, what a person typed counts as their word.
        A session is also placed by its process, the way the typing verbs
        place it (`ptyhost.owns`): one he spawned runs under his terminal,
        and words sent to it land on his input line. A chat being opened to
        replace one, or a replaced one not yet closed (`_rules_spawned`),
        counts too: it is not on the record, and may be his."""
        held = {str(e.get("handle") or "") for e in self._mission_extras()
                if e.get("chief") or e.get("delivery")
                or e.get("scout")} - {""}
        held |= self.__dict__.get("_rules_spawned") or set()
        if handle:
            return handle in held
        if not session_id:
            return False
        if (self._is_chief_session(session_id)
                or self._is_delivery_session(session_id)
                or session_id in self._standing_session_ids("scout")
                or self._pty_handle_for(session_id) in held):
            return True
        state = self._session_states.get(session_id)
        pid = ((self._ensure_session_pid(session_id, state) if state else None)
               or self._roster_pid(session_id))
        return bool(pid) and self._pty.owns(pid) in held

    def standing_tab(self, tab_id) -> bool:
        """Whether an extra tab is the Chief Agent's, the Delivery Agent's or
        the Scout Agent's: the paired bot closes none of them."""
        return any(e.get("chief") or e.get("delivery") or e.get("scout")
                   for e in self._mission_extras()
                   if e.get("id") == str(tab_id or ""))

    def chief_input_target(self, payload: dict) -> bool:
        """Whether a sealed door's action would reach the Chief Agent's
        session: named by session, by its permission request or by a card
        bound to it. The paired bot is refused there: what reaches that
        terminal is read as the person's own words (/waiting)."""
        asked = (getattr(self, "_permission_requests", None) or {}).get(
            str(payload.get("request_id") or "")) or {}
        card_id = str(payload.get("card_id") or "")
        card = next((c for c in self._board_cards()
                     if card_id and c.get("id") == card_id), {})
        return any(self.chief_owns(str(sid or "")) for sid in (
            payload.get("session_id"), asked.get("session_id"),
            card.get("session_id")))

    def _chief_state(self) -> dict:
        state = self.__dict__.get("_chief")
        if state is None:
            state = {"sid": "", "cards": None, "wait": None, "lines": [],
                     "urgent": False, "first_at": 0.0, "sent_at": 0.0,
                     # Memory only: when each class of gathered line was
                     # first gathered (`chief.due_at`), and when the full
                     # rules were last said to his session.
                     "line_at": {}, "ruled": {},
                     # The oldest answer a briefing left (its words), and
                     # the answers left, saved in `chief-lines.json`.
                     "answer_waited": "", "answers_left": [],
                     "delegations": {}, "pending": {}, "asked": {},
                     "open_asks": chief.load_queue(paths.CHIEF_QUEUE_PATH),
                     # The entry waiting for one press (`chief_confirm.py`).
                     "confirm": chief.load_confirm(paths.CHIEF_QUEUE_PATH),
                     # `{item id: epoch}`: what the person put off, kept in
                     # the same file so it survives a restart.
                     "snoozed": chief.load_snoozes(paths.CHIEF_QUEUE_PATH),
                     # The ready keys ever filed, in the same file.
                     "ready_asked": chief.load_ready_asked(
                         paths.CHIEF_QUEUE_PATH),
                     # What he settled while it was held, for the person.
                     "settled": chief.load_settled(paths.CHIEF_QUEUE_PATH),
                     # The card items already pointed out, in the same file:
                     # the items themselves are rebuilt from the board.
                     "reminded_cards": chief.load_reminded_cards(
                         paths.CHIEF_QUEUE_PATH),
                     # Which questions each iPhone group press found, so
                     # its repeat answers those and no other.
                     "group_presses": chief.load_group_presses(
                         paths.CHIEF_QUEUE_PATH, time.time(),
                         steering.STEER_RETENTION_SECONDS),
                     # What the queue ever marked risky (`chief.hold_risky`).
                     "risky_marks": chief.load_risky_marks(
                         paths.CHIEF_QUEUE_PATH),
                     # Memory only: lines waiting for his next briefing, how
                     # many passes an asker's row has been missing, and the
                     # turn last read for a withdrawal.
                     "held_notes": [], "gone_seen": {}, "withdraw_read": {},
                     "coordinating": {}, "cards_baselined": False,
                     # Memory only: the last line Dark Army typed into each
                     # Lead tab (`handed`), when each waiting tab's
                     # transcript was last read and what it was told.
                     "handed": {}, "wait_checked": {}, "nudges": {},
                     # Memory only: when each idle Lead tab and each held run
                     # place was first seen, and whether it was told
                     # (`chief.due_spells`).
                     "idle_leads": {}, "held_slots": {},
                     # Memory only: why each Lead tab's line waits
                     # (`{tab: {why, since}}`), the held lines already said
                     # (`{tab: {oldest, at, n}}`) and each tab's last
                     # wait-loop read.
                     "holds": {}, "held_told": {}, "loop_seen": {},
                     # `chief-lines.json`: cards cancelled at the person's
                     # word, left alone until somebody takes one up
                     # (`daemon_chief_cancel.py`).
                     "cancelled": {},
                     # `chief-lines.json`: the questions already carried to
                     # Bob (`{session id: digest}`), the ones gathered but
                     # not yet delivered, and whether the next baseline
                     # seeds the first run silently.
                     # `told`: every question already carried, per tab
                     # (persisted); `reported`: the replies already sent,
                     # per tab (memory only).
                     "delivered": {}, "carrying": {}, "seed_pending": True,
                     "told": {}, "reported": {},
                     # `chief-lines.json`: each Lead tab's record and the
                     # closed Leads' last reports (`daemon_lead_fresh.py`).
                     "leads": {}, "rested": {},
                     # Memory only: the closes and cleans in flight, and how
                     # long each Lead has had nothing left.
                     "resting": {}, "rest_spells": {}, "rest_look": False}
            # `{key: epoch}`: the questions already announced, kept in the
            # queue file. A question already waiting when Dark Army starts
            # counts as told, so a restart never announces it.
            state["notified"] = chief.load_notified(paths.CHIEF_QUEUE_PATH)
            for item in state["open_asks"]:
                # A held one is announced when it reaches them.
                if chief.queue_notifies(item) and not item.get("held_until"):
                    state["notified"].setdefault(chief.queue_notify_key(
                        item["source"], item.get("session_id", ""),
                        item.get("question", "")), time.time())
            self.__dict__["_chief"] = state
        return state

    # --- dark_army_start_card ------------------------------------------

    async def chief_start_card(self, session_id: str, card_id: str) -> tuple:
        """Bob starts a card. `(card_or_None, detail)`. The start is the
        ordinary `dispatch_card` — every guard, the lock, the kill switch —
        so Bob gets nothing a person's START press would not."""
        if not self._is_chief_session(session_id):
            return None, CHIEF_ONLY_REFUSAL
        if self._board is None:
            return None, "the board is not open"
        card_id = str(card_id or "").strip()
        if not card_id or len(card_id) > 64:
            return None, "name the card by its id"
        card = await self._board_call("get", card_id)
        if not card:
            return None, "no card has that id"
        ok, detail = await self.dispatch_card(card_id)
        # A too-big card is split first: the start was taken up.
        if not ok and not dispatch.is_split_reply(detail):
            refusal = str(detail or "Dark Army refused to start it")
            if chief.needs_plan(card):
                refusal = f"{refusal}. {chief.NO_PLAN_HINT}"
            return None, refusal
        try:
            self._log_event("chief_card_started",
                            project=str(card.get("project") or ""),
                            title=str(card.get("title") or ""),
                            card_id=card_id, session_id=session_id,
                            nickname="", detail={})
        except Exception:
            logger.debug("could not log a chief start", exc_info=True)
        return card, str(detail or "started")

    def _channel_proved(self, msg: dict) -> bool:
        """Whether a delegated verb's request carries the inbound secret of
        the channel that announced its port. A port is a number any session on
        this Mac can list, so it alone never presses the person's buttons."""
        held = self._channels.get(int(msg.get("port") or 0)) or {}
        return bool(held.get("secret")) and hmac.compare_digest(
            str(msg.get("secret") or "").encode("utf-8", "replace"),
            str(held["secret"]).encode("utf-8", "replace"))

    async def _handle_chief_start_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_start_card(
            session_id, str(msg.get("card_id") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        logger.info("the Chief Agent started board card %s",
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project"),
                "split": dispatch.is_split_reply(detail)}

    # --- dark_army_review_merge ----------------------------------------

    def _may_review_merge(self, session_id: str) -> bool:
        """Bob, or a Lead Agents conversation on Claude (the main tab or an
        extra one); never a Support Agents tab on the local model."""
        if self._is_chief_session(session_id):
            return True
        if not self._is_mission_session(session_id):
            return False
        snap = self.mission_snapshot() or {}
        tab = next((t for t in snap.get("tabs") or []
                    if str(t.get("session_id") or "") == session_id), None)
        return not (tab and (tab.get("support") or tab.get("local_model")
                             or tab.get("delivery") or tab.get("scout")))

    def _review_press_detail(self, session_id: str, card: dict) -> dict:
        """Who pressed, and how long the card had been in Done (left out when
        unknown)."""
        detail = {"kind": "chief" if self._is_chief_session(session_id)
                  else "lead"}
        done_at = card.get("done_at")
        if isinstance(done_at, (int, float)) and done_at > 0:
            detail["duration_seconds"] = max(0, int(time.time() - done_at))
        return detail

    async def chief_review_merge(self, session_id: str, card_id: str,
                                 card_ids=None, reason: str = "") -> tuple:
        """Bob presses Review & merge on a finished card. `(card_or_None,
        detail)`. The press is the ordinary `review_merge_card` — its gate,
        its line, its helper — so Bob gets nothing a person's press would
        not. Lead Agents may press it too: Bob hands Review & merge down to
        them, so a refusal here left the hand-off with no hands.

        `card_ids` of one is that ordinary press; two or more are one group
        (`review_merge_batch`), each card followed and logged as a single
        press is, and the first card returned."""
        if not self._may_review_merge(session_id):
            return None, REVIEW_MERGE_ONLY_REFUSAL
        if self._board is None:
            return None, "the board is not open"
        card_id = str(card_id or "").strip()
        ids = [str(i or "").strip() for i in card_ids or ()]
        if ids and card_id:
            return None, "name one card by card_id, or several by card_ids"
        if len(ids) == 1:
            card_id, ids = ids[0], []
        if ids:
            return await self._chief_review_group(session_id, ids, reason)
        if not card_id or len(card_id) > 64:
            return None, "name the card by its id"
        card = await self._board_call("get", card_id)
        if not card:
            return None, "no card has that id"
        held = self._limit_held(card_id) or merges.limits_only(card)
        ok, detail = await self.review_merge_card(card_id)
        if not ok:
            return None, str(detail or "Dark Army refused the review")
        # A press with nothing to merge leaves the card `merged`: there is
        # no later step to wake anybody for.
        after = await self._board_call("get", card_id) or {}
        landed = str(after.get("merge_state") or "") == "merged"
        if not landed and self._lead_may(session_id, after or card)[0]:
            self._chief_coordinate(session_id, card_id, held)
        try:
            self._log_event("chief_card_reviewed",
                            project=str(card.get("project") or ""),
                            title=str(card.get("title") or ""),
                            card_id=card_id, session_id=session_id,
                            nickname="",
                            detail=self._review_press_detail(session_id, card))
        except Exception:
            logger.debug("could not log a chief review", exc_info=True)
        detail = str(detail or "review started")
        note = "" if landed else self._wake_note(session_id, card_id)
        if note:
            detail = f"{detail}. {note}"
        return card, detail

    async def _chief_review_group(self, session_id: str, ids: list,
                                  reason: str) -> tuple:
        by = "chief" if self._is_chief_session(session_id) else "lead"
        held = {cid for cid in ids if self._limit_held(cid)}
        ok, detail = await self.review_merge_batch(ids, reason, by)
        if not ok:
            return None, str(detail or "Dark Army refused the review")
        cards = []
        for cid in ids:
            card = await self._board_call("get", cid)
            if not card:
                continue
            cards.append(card)
            if self._lead_may(session_id, card)[0]:
                self._chief_coordinate(session_id, cid, cid in held)
            try:
                self._log_event(
                    "chief_card_reviewed",
                    project=str(card.get("project") or ""),
                    title=str(card.get("title") or ""), card_id=cid,
                    session_id=session_id, nickname="",
                    detail=self._review_press_detail(session_id, card))
            except Exception:
                logger.debug("could not log a chief review", exc_info=True)
        if not cards:
            return None, "no card has that id"
        detail = str(detail or "review started")
        note = self._wake_note(session_id, ids[0])
        if note:
            detail = f"{detail}. {note}"
        titles = ", ".join(str(c.get("title") or "") for c in cards)
        return dict(cards[0], title=titles), detail

    async def _handle_chief_review_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        raw = msg.get("card_ids")
        card, detail = await self.chief_review_merge(
            session_id, str(msg.get("card_id") or ""),
            [str(i) for i in raw[:8]] if isinstance(raw, list) else None,
            str(msg.get("reason") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        who = "the Chief Agent" if self._is_chief_session(session_id) else "Lead Agents"
        logger.info("%s pressed Review & merge on board card %s", who,
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}

    def _chief_has_delegation(self, session_id: str) -> bool:
        """Whether a hand-off of the Chief Agent's is open on this session."""
        return session_id in self._chief_state()["delegations"]

    # --- dark_army_done_card -------------------------------------------

    def _carries_chief_handoff(self, session_id: str) -> bool:
        """A Lead Agents conversation on Claude that is working on a hand-off
        of Bob's right now (`_chief_state()["delegations"]`, target
        `mission`). Bob himself, Support Agents, a Lead Agents tab the person
        spoke to directly and every other session are not."""
        if not session_id or self._is_chief_session(session_id):
            return False
        if not self._may_review_merge(session_id):
            return False
        handoff = self._chief_state()["delegations"].get(session_id)
        return (bool(handoff) and handoff.get("target", "mission") == "mission"
                and not handoff.get("revoked")
                and self._handoff_scope(session_id) == "all")

    def _handoff_scope(self, session_id: str) -> str:
        """What this tab's live hand-off opens: `""` nothing, `"all"` every
        hand-off verb, or one card's id when it is only that card's question
        (a `route`, to a tab that does not coordinate the card)."""
        rec = self._chief_state()["delegations"].get(session_id)
        if (not rec or rec.get("target", "mission") != "mission"
                or rec.get("revoked")):
            return ""
        card = str(rec.get("route") or "")
        if not card or self._coordinates_card(session_id, card):
            return "all"
        return card

    async def chief_done_card(self, session_id: str, card_id: str, note: str,
                              manual_check: str = "") -> tuple:
        """Lead Agents, carrying Bob's hand-off, moves a named card to Done.
        `(card_or_None, detail)`. The move is the person's own Done press
        (`update_card` with `column_name = done`: the merge-move refusal, the
        diary's `card_done`, the wrap-up that closes a live session and the
        worktree release), so it gets nothing a person's press would not; the
        card carries no agent signature (`closed_by` stays empty, as after a
        person's press). The note, and a check still to do by hand, land on
        the card's thread as Dark Army's notes."""
        if (self._lead_of(session_id) is None
                or self._handoff_scope(session_id) not in ("", "all")):
            return None, DONE_CARD_HANDOFF_REFUSAL
        if self._board is None:
            return None, "the board is not open"
        card_id = str(card_id or "").strip()
        if not card_id or len(card_id) > 64:
            return None, "name the card by its id"
        note = str(note or "").strip()[:MAX_DONE_NOTE_CHARS]
        if not note:
            return None, "say in one sentence why the card is done"
        manual_check = str(manual_check or "").strip()[:MAX_DONE_CHECK_CHARS]
        card = await self._board_call("get", card_id)
        if not card:
            return None, "no card has that id"
        if str(card.get("column_name") or "") == "done":
            return None, "that card is already done"
        # After the last read: a take-back cannot slip between.
        may, reason = self._lead_may(session_id, card)
        if not may:
            return None, self._permission_refusal(
                session_id, "done_card", card, reason)
        moved, detail = await self.update_card(card_id, {"column_name": "done"})
        if moved is None:
            return None, str(detail or "Dark Army refused to move it")
        await self._board_call(
            "add_message", card_id, "bob",  # `card_messages`' author
            f"Moved to Done by Lead Agents on the Chief Agent's hand-off: {note}",
            "note", "")
        if manual_check:
            await self._board_call(
                "add_message", card_id, "bob",
                f"Still to check by hand: {manual_check}", "note", "")
        await self._publish_board()
        try:
            self._log_event("chief_card_done",
                            project=str(card.get("project") or ""),
                            title=str(card.get("title") or ""),
                            card_id=card_id, session_id=session_id,
                            nickname="",
                            detail={"manual_check": bool(manual_check)})
        except Exception:
            logger.debug("could not log a hand-off Done", exc_info=True)
        return moved, "moved to Done"

    async def _handle_chief_done_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_done_card(
            session_id, str(msg.get("card_id") or ""),
            str(msg.get("note") or ""), str(msg.get("manual_check") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        logger.info("Lead Agents moved board card %s to Done on the Chief "
                    "Agent's hand-off", str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}

    async def _chief_card_note(self, card_id: str, text: str) -> None:
        """One note of Dark Army's own on a card's thread."""
        await self._board_call(
            "add_message", card_id, "bob",  # `card_messages`' author
            text, "note", "")

    # --- dark_army_delegate --------------------------------------------

    def _delegate_pool(self, target: str) -> list:
        """Every live conversation `target` names, as `{tab, session_id,
        label}`: for `mission` Lead Agents' main tab and its extra tabs on
        Claude (no local model, no router, never Bob's own), for `support`
        the Support Agents tabs. Oldest first. `label` is the tab's name as
        the person knows it (`_delegate_name`: Alpha, Bravo, …), never its
        id; `tab` is the id the tools address it by."""
        snap = self.mission_snapshot() or {}
        extras = {str(e.get("id") or ""): e for e in self._mission_extras()}
        pool = []
        if target == "mission" and snap.get("alive") and snap.get("session_id"):
            sid = str(snap["session_id"])
            pool.append({"tab": "main", "session_id": sid,
                         "label": self._delegate_name(
                             sid, str(snap.get("main_name") or ""), "main tab")})
        for t in snap.get("tabs") or []:
            tab = str(t.get("id") or "")
            entry = extras.get(tab, {})
            if not tab or t.get("chief") or not t.get("alive", True):
                continue
            if (bool(t.get("delivery")) != (target == "delivery")
                    or bool(t.get("scout")) != (target == "scout")):
                continue
            if target == "support":
                if not t.get("support"):
                    continue
            elif (t.get("support") or t.get("local_model")
                  or entry.get("router_model")):
                continue
            sid = str(t.get("session_id") or "")
            pool.append({"tab": tab, "session_id": sid,
                         "label": delivery.NAME if target == "delivery"
                         else scout_agent.NAME if target == "scout"
                         else self._delegate_name(
                             sid, str(t.get("name") or ""), f"tab {tab}")})
        # No two tabs answer to one name. A face a row is wearing now
        # (`_nicknames_shown`) claims first; a duplicate after it (a stored
        # face on a tab Dark Army cannot see) takes the person's name for
        # the tab, else its id.
        custom = {str(t.get("id") or ""): str(t.get("name") or "").strip()
                  for t in snap.get("tabs") or []}
        custom["main"] = str(snap.get("main_name") or "").strip()
        shown = self.__dict__.get("_nicknames_shown") or {}
        seen: set = set()
        for p in sorted(pool, key=lambda p: not shown.get(p["session_id"])):
            if p["label"].lower() in seen:
                own = custom.get(p["tab"], "")
                p["label"] = (own if own and own.lower() not in seen
                              else "main tab" if p["tab"] == "main"
                              else f"tab {p['tab']}")
            seen.add(p["label"].lower())
        return pool

    def _delegate_name(self, sid: str, custom: str, fallback: str) -> str:
        """The name a person knows a delegate tab by, for every line Bob and
        Dark Army show (21 Dec 2026, the person's word: "give me his name,
        not tab id"): the face its session wears (`identity.LEAD_FACES` —
        Alpha, Bravo, Charlie, Delta — on a Lead Agents tab, a cast name on a
        Support Agents one), else the name the person gave the tab, else
        `fallback` (`main tab`, or `tab <id>` while no face is assigned yet,
        so the line still names something Bob can address)."""
        face = ""
        if sid:
            face = str((self.__dict__.get("_nicknames_shown") or {}).get(sid)
                       or "")
            if not face:
                ids = self.__dict__.get("_identities")
                try:
                    face = str((ids.assigned() if ids is not None else {})
                               .get(sid) or "")
                except Exception:
                    face = ""
        if face == identity.CHIEF_FACE:
            face = ""
        return face or custom.strip() or fallback

    def _delegate_entry(self, pool: list, tab: str):
        """The pool entry `tab` names: its id, `main`, or its name
        (`_delegate_name`, any case), so Bob may address a tab by the name
        the briefing gave him. `None` when nothing matches."""
        want = str(tab or "").strip()
        if not want:
            return None
        hit = next((p for p in pool if p["tab"] == want), None)
        if hit is not None:
            return hit
        low = want.lower()
        if low.startswith("tab ") and len(low) > 4:
            hit = next((p for p in pool if p["tab"] == want[4:].strip()), None)
            if hit is not None:
                return hit
        named = [p for p in pool if str(p.get("label") or "").lower() == low]
        return named[0] if len(named) == 1 else None

    def _delegate_ready(self, sid: str, addressed: bool = False) -> bool:
        """`sid` can take words now: not working, no dialog or question on
        its input line. For a message *addressed* to the tab, a turn that has
        ended counts however it ended (`_turn_over`: a tab parked on a
        background task, or sitting idle after a person-typed turn, is at its
        prompt and takes typing); an untargeted hand-off may `/clear` the
        tab, which would cut that background work off, so it keeps the
        stricter reading."""
        if self._handoff_holds(sid):
            return False
        if (not sid or sid in self._prompts_by_session()
                or self._unheard_shown(sid)):
            return False
        if sid in self.__dict__.get("_rules_reopening", ()):
            # Cleared on old rules: that chat is being replaced.
            return False
        if self._rules_still_opening(sid):
            return False
        if self._delegate_limit_stopped(sid):
            # Stopped on its usage limit: nothing typed there is answered,
            # and a `/clear` never runs (21 Dec 2026, Bravo).
            return False
        if (self.__dict__.get("_questions") or {}).get(sid) or \
                (self.__dict__.get("_pending_questions") or {}).get(sid):
            return False
        if addressed:
            ready = self._turn_over(sid)
        else:
            ready = self._reconciled_categories().get(sid) in ("waiting",
                                                               "sleeping")
        # Asked last: only a tab otherwise ready has its box read.
        return ready and not self._delegate_draft(sid)

    def _delegate_draft(self, sid: str) -> bool:
        """Somebody's unsent words sit in this tab's input box."""
        return bool(sid) and self._input_draft(sid)

    def _delegate_window(self, sid: str) -> bool:
        """A window of Claude Code's covers this tab's input box."""
        handle = self._draft_handle(sid) if sid else ""
        return bool(handle and self._window_over_box(handle))

    def _delegate_whose(self, sid: str) -> tuple:
        """`_unsent_whose` for this tab's session."""
        handle = self._draft_handle(sid) if sid else ""
        if not handle:
            return "unknown", ""
        return self._unsent_whose(handle)

    def _delegate_unsent_words(self, sid: str) -> str:
        """What sits unsent in the tab's box, for a refusal or a wait."""
        whose, sender = self._delegate_whose(sid)
        if whose == "own":
            return (f"a message from {chief.SENDER_WORDS[sender]} that Dark "
                    "Army typed there and has not sent")
        if whose == "person":
            return "a person's unsent words in its input box"
        return ("unsent words in its input box, and Dark Army cannot tell "
                "whose")

    def _delegate_limit_stopped(self, sid: str) -> bool:
        """Whether `sid` holds a usage-limit card (`limit_resume`)."""
        return limit_resume.is_limit_card(
            (self.__dict__.get("_active_notifications") or {}).get(sid))

    def _delegate_free(self, entry: dict, addressed: bool = False,
                       background_ok: bool = False) -> bool:
        """Ready, and not already carrying a hand-off of Bob's. A message
        addressed to the tab (`addressed`) is not held back by a card the tab
        looks after; untargeted work is, only while that card needs it now
        (`_coordination_holds`).

        `background_ok` lets an untargeted hand-off count a tab whose turn
        has ended while something it started still runs in the background (a
        merge watch, an async helper: `_turn_parked_over`) as free. Before
        (21 Dec 2026) such a tab read "busy" for as long as its watch ran, so
        Bob was refused "all 4 busy" and put work in a long line beside an
        idle Lead. The caller must then type to it without `/clear`
        (`_delegate_parked`), which would cut the watch off."""
        state = self._chief_state()
        return (entry["tab"] not in state["pending"]
                and entry["tab"] not in state.setdefault("taking", set())
                and entry["tab"] not in state.setdefault("resting", {})
                and (addressed or not self._coordination_holds(entry["tab"]))
                and not state.setdefault("queued", {}).get(entry["tab"])
                and entry["session_id"] not in state["delegations"]
                and self._delegate_ready(entry["session_id"],
                                         addressed or background_ok))

    def _asker_clearing(self, tab: str) -> bool:
        """Whether Dark Army's own `/clear` of `tab` is in flight: the
        conversation there has ended for an answer, though the pool may still
        show its id, and whatever is typed or queued now reaches the next
        one."""
        state = self._chief_state()
        return (tab in state["pending"]
                or tab in state.setdefault("clearing", set()))

    def _delegate_parked(self, sid: str) -> bool:
        """Whether `sid`'s turn is over but it still has work running behind
        it (its bucket reads `running`, `_turn_parked_over` says the turn
        ended): a hand-off is typed to it as it is, never after a `/clear`."""
        return (self._reconciled_categories().get(sid)
                not in ("waiting", "sleeping")
                and self._turn_parked_over(sid))

    def _is_support_entry(self, entry: dict) -> bool:
        return any(e.get("support") and str(e.get("id") or "") == entry["tab"]
                   for e in self._mission_extras())

    def _delegate_pick(self, pool: list, room: bool = False):
        """The free tab an untargeted hand-off goes to: no conversation yet,
        then an idle one with an earlier conversation, then an idle one whose
        cards are quiet. Only when there is no room for another tab: one with
        its own open question, one watching in the background, the person's
        tab (those three are typed to as they are, never cleared). `None`
        when no tab is free, or only one of those three with `room`."""
        free = [p for p in pool if self._delegate_free(p, background_ok=True)]
        if not free:
            return None
        asks = {a.get("session_id")
                for a in self._chief_state().get("open_asks") or []
                if a.get("source") == "delegate"}

        def rank(p):
            sid = p["session_id"]
            support = self._is_support_entry(p)
            used = self._delegate_has_history(sid)
            if self._delegate_parked(sid):
                return 4
            if not used:
                return 0
            if not support and self._lead_person(p["tab"], sid):
                return 5
            if sid in asks:
                return 3
            if not support and self._lead_cards(p["tab"]):
                return 2
            return 1

        best = min(free, key=lambda p: (rank(p), pool.index(p)))
        if room and rank(best) >= 3 and not self._is_support_entry(best):
            return None
        return best

    async def _delegate_hand_free(self, session_id: str, target: str,
                                  entry: dict, text: str, *,
                                  rerouted: bool = False,
                                  cards=None, why: str = "") -> tuple:
        """Hand `text` to the free tab `entry` the untargeted way: typed as it
        is to a fresh tab, to the person's, or one watching in the background
        or with a question open; through its line to one with quiet cards;
        typed after a `/clear` to an idle tab holding an earlier conversation.
        `(ok, detail)`. The tab is held (`taking`) until the typing lands, so
        a rebalancing line and Bob's own hand-off never pick it twice."""
        taking = self._chief_state().setdefault("taking", set())
        if entry["tab"] in taking:
            return False, f"{chief.who_of(target, entry['label'])} is busy"
        taking.add(entry["tab"])
        try:
            with self._delegate_carrying(
                    cards, entry["tab"] if target == "mission" else "") as mine:
                return await self._delegate_hand_free_now(
                    session_id, target, entry, text, rerouted=rerouted,
                    cards=cards, mine=mine, why=why)
        finally:
            taking.discard(entry["tab"])

    async def _delegate_hand_free_now(self, session_id: str, target: str,
                                      entry: dict, text: str, *,
                                      rerouted: bool = False,
                                      cards=None, mine=None,
                                      why: str = "") -> tuple:
        where = chief.who_of(target, entry["label"])
        sid, tab = entry["session_id"], entry["tab"]
        lead = target == "mission"
        forced = why or ("clear_failed" if rerouted else "")

        def job(how: str, because: str = "none"):
            return (self._lead_job(how, forced or because, False, tab)
                    if lead else None)

        async def as_it_is(suffix: str, because: str, how: str = "kept"):
            stamp = self._permission_stamp(tab)
            ok, detail = await self._delegate_send(
                session_id, sid, target, text, entry["label"],
                kind="handoff", cards=cards, job=job(how, because))
            if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
                return self._delegate_queue(
                    session_id, target, tab, text, entry["label"], tied=False,
                    cards=self._permission_since(cards, tab, stamp))
            if not ok:
                return False, f"{where} could not be reached: {detail}"
            words = chief.handed_words(where, detail)
            return True, words if detail else words + suffix

        if self._delegate_parked(sid):
            return await as_it_is(
                (", whose turn is over (what it watches in the background "
                 "keeps running)"), "watch")
        history = self._delegate_has_history(sid)
        if not history:
            return await as_it_is("", "none", "fresh")
        if lead:
            kept = ("person" if self._lead_person(tab, sid)
                    else "question" if self._lead_asking(sid) else "")
            if kept:
                return await as_it_is(", which keeps its conversation", kept)
            if self._lead_cards(tab):
                ok, detail = self._delegate_queue(
                    session_id, target, tab, text, entry["label"],
                    tied=False, cards=cards, new_job=True)
                if not ok:
                    return False, detail
                return True, (f"queued for {where}; it is typed once a fresh "
                              "conversation is open for it; its cards stay "
                              "with it")
            blocked = self._lead_block(tab, sid)
            if blocked:
                return await as_it_is(", which keeps its conversation",
                                      blocked)
        # Marked while the `/clear` is being typed; `pending` covers the wait
        # after it (`_asker_clearing`).
        clearing = self._chief_state().setdefault("clearing", set())
        clearing.add(tab)
        stamp = self._permission_stamp(tab)
        try:
            # A Support tab gets a `still` too: it marks Dark Army's own
            # clear, which never goes over a draft.
            ok, detail = await self.wrap_up_session(
                sid, still=(lambda: not self._lead_block(tab, sid))
                if lead else (lambda: True))
        finally:
            clearing.discard(tab)
        cards = self._permission_since(cards, tab, stamp)
        if mine and mine["revoked"] and cards is None:
            cards = []
        if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
            return self._delegate_queue(
                session_id, target, tab, text, entry["label"], tied=False,
                cards=cards, new_job=lead)
        if not ok:
            return False, f"{where} could not be cleared: {detail}"
        cleared = job("cleared")
        if lead:
            self._lead_record(tab, sid)["fresh_at"] = time.time()
        self._delegate_later(session_id, target, tab, sid, text,
                             fresh=False, rerouted=rerouted, cards=cards,
                             job=cleared)
        return True, (f"for {where}; its earlier conversation is being "
                      "cleared first, then this is typed")

    def _delegate_state_words(self, entry: dict) -> str:
        """What one Lead is doing, in Bob's words, for `lead_states_line`."""
        state = self._chief_state()
        sid = entry["session_id"]
        waiting = len(state.setdefault("queued", {}).get(entry["tab"]) or [])
        if entry["tab"] in state["pending"]:
            words = "being cleared for a hand-off"
        elif sid in state["delegations"]:
            words = "on your hand-off"
        elif sid and sid in self._prompts_by_session():
            words = "waiting on a permission prompt"
        elif sid and self._unheard_shown(sid):
            words = "may be waiting for you"
        elif sid and self._delegate_limit_stopped(sid):
            words = "stopped on its usage limit"
        elif (sid not in self._session_states
              and sid not in self._reconciled_categories()):
            # No row to read: opening, or open and saying nothing. Never
            # "working", and not free until its row is back.
            opened = self._delegate_opened_at(entry["tab"])
            words = ("starting"
                     if time.time() - opened < chief.DELIVERY_WAIT_SECONDS
                     else "idle, not reporting yet")
        elif self._turn_over(sid) and self._delegate_draft(sid):
            whose, sender = self._delegate_whose(sid)
            if whose == "own":
                words = (f"has a message from {chief.SENDER_WORDS[sender]} "
                         "that Dark Army typed there, not sent yet")
            elif whose == "person":
                words = "has a person's unsent words in its input box"
            else:
                words = ("has unsent words in its input box, and Dark Army "
                         "cannot tell whose")
        elif self._delegate_ready(sid):
            words = "free"
        elif self._delegate_parked(sid):
            words = "free (watching in the background)"
        else:
            words = "working"
        if self._coordinates(entry["tab"]):
            words += ", coordinating a card"
        holds = self._permission_holds(entry["tab"])
        if holds:
            words += f", holding {holds} card{'s' if holds != 1 else ''}"
        if waiting:
            words += f", {waiting} waiting"
            held = self._held_note(entry["tab"])
            if held:
                words += f" (oldest {held[0]} min, {held[1]})"
        return words

    def _delegate_opened_at(self, tab: str) -> float:
        """When tab `tab`'s terminal was opened, off the record; 0 unknown."""
        record = self.__dict__.get("_mission") or {}
        if tab != "main":
            record = next((e for e in self._mission_extras()
                           if str(e.get("id") or "") == tab), {})
        try:
            return float(record.get("opened_at") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    def _delegate_states(self, target: str) -> str:
        """`chief.lead_states_line` for every tab `target` names."""
        try:
            return chief.lead_states_line(
                [(p["label"], self._delegate_state_words(p))
                 for p in self._delegate_pool(target)])
        except Exception:
            logger.debug("could not compose the Leads' states", exc_info=True)
            return ""

    def _with_states(self, target: str, result: tuple) -> tuple:
        """`(ok, detail)` with the Leads' states after it, so the result of a
        hand-off tells Bob where everyone stands."""
        ok, detail = result
        states = self._delegate_states(target)
        return ok, (f"{detail}. {states}" if states else detail)

    def _delegate_has_history(self, sid: str) -> bool:
        """Whether a person (or Bob) already asked this conversation
        anything: its row is named for a request (`mission.row_name`). A row
        Dark Army cannot see counts as used, so it is cleared."""
        row = self._chief_row(sid)[0]
        if row is None:
            return True
        name = str(row.get("name") or "")
        return bool(name) and not (mission.is_ready_name(name)
                                   or name == chief.READY_NAME)

    def _chief_note(self, line: str) -> None:
        """One line of Dark Army's own for Bob's next briefing, paced by its
        mark (`chief.wake_class`)."""
        self._chief_gather(self._chief_state(), [line], time.time())

    def _chief_note_kept(self, line: str) -> None:
        """A note nothing will make again: held, so the first look after a
        launch or a new Chief session does not clear it."""
        self._chief_state().setdefault("held_notes", []).append(line)

    def _chief_note_drop(self, line: str) -> None:
        """Take back a kept note that no longer holds, where he has not read
        it yet."""
        state = self._chief_state()
        for key in ("held_notes", "lines"):
            kept = state.get(key) or []
            if line in kept:
                kept.remove(line)

    def _chief_gather(self, state: dict, lines: list, now: float) -> None:
        """Keep lines for the next briefing and stamp when each class was
        first gathered."""
        if not lines:
            return
        if not state["lines"]:
            state["first_at"] = now
            state["line_at"] = {}
        at = state.setdefault("line_at", {})
        for line in lines:
            cls = chief.wake_class(line)
            at.setdefault(cls, now)
            state["urgent"] = state["urgent"] or cls in ("now", "soon")
        state["lines"].extend(lines)

    @staticmethod
    def _undelivered_answers(state: dict) -> list:
        """The Leads' answers, waiting reports and let-go cards gathered but
        not yet delivered, and the lines said only once
        (`chief.is_said_once`). An answer may
        be held `chief.SOON_SECONDS`, its hand-off is closed and it counts as
        `reported`, so nothing makes it again: it outlives his `/clear` or a
        closed tab. (A question is carried again by the baseline.)"""
        return [line for line in state["lines"]
                if chief.wake_class(line) == "soon"
                or isinstance(line, (chief.Riding, chief.Waiting))
                or chief.is_said_once(line)
                or str(line).startswith(chief.LET_GO_MARK + " ")]

    def _chief_due(self, state: dict, now: float) -> tuple:
        """`(due, kind)`: when what is gathered goes out, and the class that
        makes it due. A `now` line, or one with no stamp, is due at once
        whatever the clock said when it was noted."""
        at = state.setdefault("line_at", {})
        classes = {chief.wake_class(line) for line in state["lines"]}
        held = {cls: at[cls] for cls in classes if cls in at}
        if "now" in classes:
            return now, "now"
        if classes - held.keys():
            return now, min(classes - held.keys(), key=_CLASS_ORDER.index)
        sent_at = float(state["sent_at"] or 0)
        due = chief.due_at(held, sent_at)
        kind = next((c for c in _CLASS_ORDER if c in held
                     and chief.due_at({c: held[c]}, sent_at) <= max(due, now)),
                    "ride")
        return due, kind

    @contextlib.contextmanager
    def _delegate_carrying(self, cards, tab: str = ""):
        """Keep a hand-off's list in `state["handing"]` across an await, so a
        take-back or the start switch strips it wherever the line is. By
        identity: two hand-offs may name the same cards. With `tab`, the Lead
        being typed into, yield its `state["typing_into"]` record, which a
        take-back of everything there marks `revoked`."""
        flight = self._chief_state().setdefault("handing", [])
        typing = self._chief_state().setdefault("typing_into", [])
        mine = {"tab": tab, "cards": cards, "revoked": False}
        if tab:
            typing.append(mine)
        if cards is not None:
            flight.append(cards)
        try:
            yield mine
        finally:
            for i, held in enumerate(typing):
                if held is mine:
                    del typing[i]
                    break
            for i, held in enumerate(flight):
                if held is cards:
                    del flight[i]
                    break

    @staticmethod
    def _answer_telling(kind: str, line: str, sid: str, route: str):
        """An answer's send carries what undoes it if it is refused after a
        wait: added to the question list's own record where there is one,
        else a record of its own (a line leaving a Lead's queue)."""
        if kind != "answer":
            return contextlib.nullcontext()
        extra = {"line": line, "sid": sid, "route": route}
        late = steering.pending_late()
        if late is not None and late.get("to") == "queue":
            late.update(extra)
            return contextlib.nullcontext()
        return steering.telling({"to": "queue", **extra})

    def _chief_waiting_lost(self, target: str, label: str, reason: str,
                            partly: bool = False, note=None) -> None:
        """A line waiting for a tab was refused: the Chief Agent hands it
        over again, after a look where part of it may have landed. An answer
        whose iPhone was removed is asked again, never handed over."""
        who = chief.who_of(target, label)
        if reason == steering.STEER_REMOVED_REFUSAL:
            (note or self._chief_note)(
                f"\u26a0 {who} did not get a waiting answer ({reason}). Do "
                "not hand that answer over; ask the person again.")
            return
        (note or self._chief_note)(
            f"\u26a0 {who} may only partly have received a waiting hand-off "
            f"({reason}); check its terminal before handing it over again."
            if partly else
            f"\u26a0 {who} did not get a waiting hand-off ({reason}); "
            "hand it over again.")

    async def _delegate_send(self, session_id: str, sid: str, target: str,
                             text: str, label: str, *, kind: str,
                             cards=None, card: str = "",
                             midturn: bool = False, job=None,
                             route: str = "") -> tuple:
        """Type one line into a delegate and, only once it landed, record the
        hand-off and give the permission it carries. `kind` is `handoff`,
        `answer` or `milestone`; `cards` is a hand-off's list (`None`: none
        was given, `[]`: no cards), `card` a milestone's own. A milestone
        with `[]` is a take-back notice. It also ends the tab's follow-up
        window (`_chief_follow_up`)."""
        if self._quiet_hold():
            # Typed, it would read as the person's prompt and pass the pause.
            # Answered as an unsent draft is: every caller keeps the line.
            return False, session_io.PTY_DRAFT_REFUSAL
        row = self._chief_row(sid)[0] or {}
        # Read before the message is typed: the reply turn is then the one
        # prompt after it (+1), a Lead's own background check-in a later one.
        submits = int((self.__dict__.get("_prompt_submits") or {}).get(sid, 0))
        peers = self._peers(sid)
        state = self._chief_state()
        sending = state.setdefault("sending", set())
        sending.add(sid)
        routes = self.__dict__.setdefault("_draft_routes", {})
        routes[sid] = "handoff"
        # What the typed line is stamped with (`_line_stamp`), so a line never
        # taken undoes exactly what this send made.
        carried = {"token": secrets.token_hex(8), "kind": kind, "route": route,
                   "text": input_draft.fold(text)}
        stamps = self.__dict__.setdefault("_typed_delegate", {})
        stamps[sid] = carried
        detail = ""
        try:
            # A take-back during the typing strips the card off this list.
            tab = next((p["tab"] for p in self._delegate_pool(target)
                        if p["session_id"] == sid),
                       "") if target == "mission" else ""
            with self._delegate_carrying(cards, tab) as typed:
                with steering.composing(), self._answer_telling(
                        kind, carried["token"], sid, route):
                    ok, detail = await self.reply_to_session(sid, text)
        finally:
            sending.discard(sid)
            routes.pop(sid, None)
            # A line still queued in its lane is stamped when it is typed.
            if detail != steering.STEER_QUEUED_NOTE:
                if stamps.get(sid) is carried:
                    del stamps[sid]
        if not ok:
            return False, detail
        before = str(row.get("last_text") or "")
        # The Chief has answered the question the tab ended on: it is told.
        digest = chief.ask_digest(before)
        if digest:
            self._chief_mark_told(self._chief_state(), sid, digest)
        older = state["delegations"].get(sid)
        record = {
            "target": target, "at": time.time(), "seen_working": False,
            "before": before, "label": label, "submits": submits,
            "text": text[:chief.COORDINATION_BRIEF_CHARS * 2],
            "kind": kind, "cards": None if cards is None else list(cards),
            "card": card}
        if kind == "milestone" and older:
            # A notice typed into a hand-off not yet answered neither widens
            # nor ends what that turn may press.
            record["taken"] = list(older.get("taken") or ())
            if older.get("kind", "handoff") != "milestone":
                for key in ("kind", "cards", "card", "revoked"):
                    if key in older:
                        record[key] = older[key]
                record.setdefault("kind", "handoff")
                record.setdefault("cards", None)
        # A notice that the card was taken back (`cards` is `[]`) or cancelled
        # gives no right to it, whoever holds it by now.
        if kind == "milestone" and (
                cards == [] or card in (state.get("cancelled") or {})):
            record["taken"] = list(record.get("taken") or ()) + [card]
        if typed["revoked"]:          # taken back while it was being typed
            record["revoked"] = True
        # A routed question narrows what this turn may press; it never
        # narrows a wider hand-off still unanswered there.
        if route and not (kind == "milestone" and older
                          and not older.get("route")
                          and older.get("kind", "handoff") != "milestone"):
            record["route"] = route
        record["typed"] = carried["token"]
        if older is not None:
            kept = self.__dict__.setdefault("_typed_older", {})
            kept[carried["token"]] = older
            while len(kept) > chief.MAX_DELIVERED_ASKS:
                kept.pop(next(iter(kept)))
        if route and kind == "milestone":
            self._lead_route_landed(route, sid)
        # A Lead that sent only a parked note still owes the real answer, and
        # what is typed now would take it over: it must not wait.
        follow = state.setdefault("follow_ups", {}).get(sid)
        if ((follow is not None and not follow.get("answered"))
                or (older or {}).get("owed")):
            record["owed"] = True
        # A new hand-off ends the old one's follow-up window.
        state["follow_ups"].pop(sid, None)
        state["delegations"][sid] = record
        if target == delivery.TARGET \
                and not text.startswith(delivery.WAKE_HEAD):
            self._delivery_written()
        if midturn:
            self._chief_state()["delegations"][sid]["midturn"] = True
        # Only when nothing else was still unanswered there: the next words
        # would else be that hand-off's own report, which may not wait.
        if chief.is_merged_milestone(text) and not record.get("owed") and (
                not older or older.get("landed")):
            self._chief_state()["delegations"][sid]["landed"] = True
        milestone = chief.milestone_kind(text) if kind == "milestone" else ""
        if milestone in _QUIET_MILESTONES and not record.get("owed") and (
                not older or older.get("quiet") or older.get("landed")):
            record["quiet"] = milestone
            if older and older.get("quiet"):
                # One report covers both: the older card must move too.
                record["also"] = list(older.get("also") or ()) + [
                    (older["quiet"], older.get("card"))]
        if target == "mission" and not route:
            handed = self._chief_state().setdefault("handed", {})
            brief = text[:chief.COORDINATION_BRIEF_CHARS * 2]
            if text.startswith(("From Dark Army, for the card",
                                chief.DEPLOY_ASK_HEAD)):
                # A milestone is not what the card was taken on.
                brief = (handed.get(sid) or {}).get("text", brief)
            handed.pop(sid, None)
            handed[sid] = {"text": brief, "submits": submits, "peers": peers}
            while len(handed) > chief.MAX_DELIVERED_ASKS:
                handed.pop(next(iter(handed)))
            try:
                if kind == "handoff" and tab:
                    # The Lead has been given another job: what the person
                    # said there before it no longer holds the tab.
                    self._lead_record(tab, sid)["handed_at"] = time.time()
                    self._chief_save_lines()
                if not typed["revoked"]:
                    self._permission_hand(sid, kind, cards)
            except Exception:
                logger.warning("could not record a hand-off's cards",
                               exc_info=True)
        elif target == "mission":
            # A routed question's own prompt is not the person typing
            # (`_permission_typed`), and gives no hand-off: only the count of
            # Dark Army's lines moves.
            handed = self._chief_state().setdefault("handed", {})
            mark = handed.setdefault(
                sid, {"text": "", "submits": submits - 1, "peers": peers})
            if mark.get("submits") is not None:
                mark["submits"] += 1
        try:
            self._log_event("chief_delegated", project="", title="",
                            card_id="", session_id=session_id, nickname="",
                            detail={"kind": target})
        except Exception:
            logger.debug("could not log a delegation", exc_info=True)
        if job and target == "mission":
            self._lead_job_typed(job)
        # The words go on only where the line was not confirmed.
        return True, (detail if detail in (
            typed_line.PENDING_NOTE, typed_line.UNSEEN_NOTE,
            steering.STEER_QUEUED_NOTE) else "")

    def _chief_follow_successor(self, old_sid: str, new_sid: str) -> None:
        """An account hand-off replaced `old_sid` with `new_sid`: what the
        Chief Agent's state keeps by session id follows, so nothing gathered
        or waiting is dropped. The successor's opening prompt is Dark Army's
        own, whether or not its hook has landed, so the prompt counts are
        measured from a session that has none, and nothing is typed into it
        until that opening turn is over (`daemon_rules`,
        `_rules_still_opening`). Loop."""
        if not old_sid or not new_sid or old_sid == new_sid:
            return
        self.__dict__.setdefault("_rules_opening", {})[new_sid] = (
            time.time() + chief.DELIVERY_WAIT_SECONDS)
        state = self._chief_state()
        changed = False
        if state.get("sid") == old_sid:
            state["sid"] = new_sid
            # He opens on the current rules: nothing to reread.
            state["lines"] = [x for x in state["lines"]
                              if x != chief.RULES_LINE]
            changed = True
        handed = state["delegations"].pop(old_sid, None)
        if handed is not None:
            for key in ("still_at", "over_at", "over_words", "midturn"):
                handed.pop(key, None)
            handed.update(submits=0, seen_working=False)
            state["delegations"][new_sid] = handed
            changed = True
        later = state.setdefault("follow_ups", {}).pop(old_sid, None)
        if later is not None:
            later["typed"] = 1          # the opening prompt, and no other
            later["peers"] = 0
            state["follow_ups"][new_sid] = later
            changed = True
        for line in state.setdefault("queued", {}).values():
            for item in line:
                if item.get("conv") == old_sid:
                    item["conv"] = new_sid
                    changed = True
        # Its open questions are still its own: not "asker gone", answered in
        # its new terminal, and not told or filed again if it repeats them.
        for name in ("told", "delivered", "carrying"):
            kept = state.setdefault(name, {}).pop(old_sid, None)
            if kept:
                state[name][new_sid] = kept
                changed = True
        asks = [a for a in state.setdefault("open_asks", [])
                if a.get("source", "delegate") == "delegate"
                and a.get("session_id") == old_sid]
        for ask in asks:
            ask["session_id"] = new_sid
        if asks:
            self._queue_save()
        if changed:
            self._chief_save_lines()

    async def _delegate_when_ready(self, session_id: str, target: str,
                                   tab: str, old_sid: str, text: str,
                                   fresh: bool, rerouted: bool = False,
                                   replaced: tuple = (),
                                   cards=None, handover: str = "",
                                   job=None) -> None:
        """Deliver a hand-off once its tab is ready: after its `/clear`
        (`old_sid` replaced by a successor) or, on a tab just opened
        (`fresh`), after its opening turn. Gives up after
        `chief.DELIVERY_WAIT_SECONDS` and tells Bob.

        A `/clear` has to be **seen**: the tab's session id moving off
        `old_sid` is how a clear shows itself. If it has not within
        `chief.CLEAR_CONFIRM_SECONDS`, nothing is typed into that tab
        (`_delegate_clear_failed`): the hand-off goes elsewhere."""
        state = self._chief_state()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + chief.DELIVERY_WAIT_SECONDS
        clear_by = loop.time() + chief.CLEAR_CONFIRM_SECONDS
        detail = "it did not become ready in time"
        seen_working = False
        handed_over, handover_seen = 0.0, False
        drafted = False
        meta: dict = {}
        cancelled = False
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), "")
        try:
            while loop.time() < deadline:
                await asyncio.sleep(2.0)
                if self._quiet_hold():
                    # Nothing is typed, and no clock of this delivery runs.
                    deadline = loop.time() + chief.DELIVERY_WAIT_SECONDS
                    clear_by = loop.time() + chief.CLEAR_CONFIRM_SECONDS
                    continue
                held = state.setdefault("pending_meta", {}).get(tab)
                if held and held.get("fresh") and not fresh:
                    # The cleared chat was replaced (`daemon_rules`): wait for
                    # the new one's opening turn.
                    fresh, seen_working = True, False
                entry = next((p for p in self._delegate_pool(target)
                              if p["tab"] == tab), None)
                if entry is None:
                    continue
                sid, label = entry["session_id"], entry["label"]
                if old_sid and sid == old_sid and loop.time() > clear_by:
                    held = state.setdefault("pending_meta", {}).get(tab)
                    if held:
                        # A re-route types on another tab: cancelling it
                        # could land between the words and their Enter.
                        held["typing"] = True
                    await self._delegate_clear_failed(
                        session_id, target, tab, old_sid, text,
                        rerouted=rerouted, cards=cards)
                    return
                if not sid or sid == old_sid:
                    continue
                row = self._chief_row(sid)[0] or {}
                if self._reconciled_categories().get(sid) == "running":
                    drafted = False      # whatever was there has been sent
                    seen_working = True
                    handover_seen = bool(handed_over)
                    continue
                if fresh and not (seen_working or row.get("last_text")):
                    continue
                if not self._delegate_ready(sid):
                    drafted = self._delegate_draft(sid)
                    if drafted:
                        self._note_draft_held(sid, route="handoff")
                    continue
                drafted = False
                if handed_over and not handover_seen and (
                        loop.time() - handed_over
                        < chief.HANDOVER_SETTLE_SECONDS):
                    continue
                held = state.setdefault("pending_meta", {}).get(tab)
                if handover and not handed_over:
                    if await self._lead_line(sid, handover):
                        handed_over = loop.time()
                        deadline = handed_over + chief.DELIVERY_WAIT_SECONDS
                        if held:
                            held["handover"] = ""
                            self._chief_save_lines()
                        continue
                    if self._lead_line_held(sid):
                        drafted = True
                        continue             # kept for an empty box
                    handover = ""            # the job is typed anyway
                if held:
                    held["typing"] = True     # too late to swap the words
                    cards = held.get("cards", cards)  # as a take-back left it
                    # Off the file before the words go out: never twice.
                    self._chief_save_lines()
                    await self._chief_saves_done()
                ok, detail = await self._delegate_send(
                    session_id, sid, target, text, label,
                    kind="handoff", cards=cards, job=job)
                if ok:
                    if replaced:
                        self._chief_replaced(replaced[0], "idle", replaced[1])
                    # What waited behind this clear was meant for the new
                    # chat: it now knows which one that is.
                    held = state.setdefault("queued", {}).get(tab) or []
                    if any(not e.get("conv") for e in held):
                        for e in held:
                            if not e.get("conv"):
                                e["conv"] = sid
                        self._chief_save_lines()
                    return
                if detail == session_io.PTY_DRAFT_REFUSAL:
                    drafted = True           # nothing was typed: wait on
                    detail = "it did not become ready in time"
                    if held:
                        held["typing"] = False
                        self._chief_save_lines()
                    continue
                break
        except asyncio.CancelledError:
            # A shutdown leaves the job in the file; a swap has its own entry.
            cancelled = True
            raise
        except Exception as exc:                    # never a silent loss
            logger.warning("a hand-off could not be delivered", exc_info=True)
            detail = str(exc) or "an error"
        finally:
            # A swapped-out delivery leaves its successor's entry alone.
            if not cancelled and state["pending"].get(tab) in (
                    None, asyncio.current_task()):
                state["pending"].pop(tab, None)
                meta = state.setdefault("pending_meta", {}).pop(tab, None) or {}
                self._chief_save_lines()
        if drafted:
            # A draft outlasting the deadline never drops the work: it goes
            # first in the tab's line, hand-over and all, under the line's
            # three-hour hold.
            owed = "" if handed_over else handover
            ok, detail = self._delegate_queue(
                session_id, target, tab, meta.get("text", text), label,
                cards=meta.get("cards", cards), front=True,
                at=meta.get("at"), handover=owed,
                withdrawn=replaced[0] if replaced else 0)
            if ok:
                return
            detail = f"it has {self._delegate_unsent_words(old_sid)}"
        if replaced:
            self._chief_replaced(replaced[0], "returned", replaced[1])
        self._chief_note(f"\u26a0 {chief.who_of(target, label)} did not get "
                         f"your hand-off ({detail}); hand it over again.")

    def _delegate_later(self, session_id: str, target: str, tab: str,
                        old_sid: str, text: str, fresh: bool,
                        rerouted: bool = False,
                        replaced: tuple = (), cards=None,
                        handover: str = "", job=None) -> None:
        state = self._chief_state()
        was = state.setdefault("pending_meta", {}).get(tab) or {}
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), tab)
        state["pending_meta"][tab] = {
            "text": text, "old_sid": old_sid, "fresh": fresh,
            "rerouted": rerouted, "typing": False, "cards": cards,
            "target": target, "label": label,
            "at": was.get("at") or (job or {}).get("since") or time.time(),
            "tied": True, "handover": handover, "job": job}
        task = asyncio.ensure_future(self._delegate_when_ready(
            session_id, target, tab, old_sid, text, fresh, rerouted,
            replaced, cards, handover, job))
        state["pending"][tab] = task
        self._chief_save_lines()

    def _delegate_tab_handle(self, tab: str) -> str:
        """The pty handle the record holds for Lead tab `tab`, `""` for none."""
        if tab == "main":
            return str((getattr(self, "_mission", None) or {}).get("handle")
                       or "")
        for entry in self._mission_extras():
            if str(entry.get("id") or "") == tab:
                return str(entry.get("handle") or "")
        return ""

    async def _delegate_clear_failed(self, session_id: str, target: str,
                                     tab: str, old_sid: str, text: str, *,
                                     rerouted: bool = False,
                                     cards=None) -> None:
        """The `/clear` typed before a hand-off did not take within
        `chief.CLEAR_CONFIRM_SECONDS`. The unsent `/clear` is wiped off the
        tab's input line (Ctrl-U, once, on the tab's own pty under the lock
        every typed line takes, and never over a dialog), then the hand-off
        is re-routed once (`_delegate_reroute`) — never typed into this tab,
        even if its successor turns up later."""
        from .daemon import INPUT_LINE_CLEAR
        # This delivery's own entry, taken before any await.
        meta = (self._chief_state().get("pending_meta") or {}).get(tab)
        wiped = False
        try:
            handle = (self._pty_handle_for(old_sid)
                      or self._delegate_tab_handle(tab))
            if (handle and not self._pty_exited(handle)
                    and self._input_line_still_clear(old_sid)):
                async with session_io._pty_lock(handle):
                    # Asked again under the lock, right before the byte: a
                    # dialog may have opened, or the clear may have landed
                    # late (the tab now wears a successor) while we waited.
                    current = next((p["session_id"]
                                    for p in self._delegate_pool(target)
                                    if p["tab"] == tab), old_sid)
                    # Only its own `/clear`, or a box that cannot be read:
                    # never a person's words.
                    box = self._read_input_box(handle)
                    if (current == old_sid
                            and self._input_line_still_clear(old_sid)
                            and not self._answer_hint_on(handle)
                            and (box.state == input_draft.UNREAD
                                 or (box.state == input_draft.DRAFT
                                     and input_draft.same_words(
                                         box.text, "/clear")))):
                        wiped = bool(self._pty.write(handle,
                                                     INPUT_LINE_CLEAR))
                logger.info("clear before a hand-off did not take on %s; "
                            "%s", tab, "wiped the line" if wiped
                            else "line left as it was")
            else:
                logger.info("clear before a hand-off did not take on %s; "
                            "line left as it was", tab)
        except Exception:
            logger.warning("could not wipe a tab's unsent clear",
                           exc_info=True)
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), tab)
        outcome = "returned"
        try:
            if not rerouted:
                if meta:
                    cards = meta.get("cards", cards)  # as a take-back left it
                with self._delegate_carrying(cards):
                    outcome = await self._delegate_reroute(
                        session_id, target, text, exclude_tab=tab,
                        cards=cards)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("a hand-off could not be re-routed", exc_info=True)
        if outcome != "returned" and ((meta or {}).get("job") or {}).get("named"):
            self._chief_note(
                f"\u21c4 {chief.who_of(target, label)} did not clear, so your "
                "hand-off for it went to another Lead.")
        if outcome == "returned":
            self._chief_note(
                f"\u26a0 {chief.who_of(target, label)} did not clear, so "
                "your hand-off was not typed there and no other Lead could "
                f"take it ({chief.held_excerpt(text)}); hand it over again.")
        try:
            self.track_event("chief_clear_unconfirmed", {
                "outcome": outcome, "wiped": bool(wiped)})
        except Exception:
            logger.debug("could not count an unconfirmed clear",
                         exc_info=True)

    async def _delegate_reroute(self, session_id: str, target: str,
                                text: str, *, exclude_tab: str,
                                cards=None) -> str:
        """Give a hand-off whose tab did not clear to another Lead, once:
        a free tab (its own clear, if any, is not re-routed again), else one
        more tab while there is room, else the shortest other line. The
        outcome: `rerouted`, `opened`, `queued` or `returned` (nothing took
        it; the caller tells Bob). The new tab is another Lead, so a
        replacing hand-off drops the line saying it replaces earlier ones."""
        text = text.replace(chief.REPLACES_LINE, "", 1)
        full = self._delegate_pool(target)
        pool = [p for p in full if p["tab"] != exclude_tab]
        from .daemon_board import MAX_SUPPORT_TABS
        cap = (chief.MAX_LEAD_AGENTS if target == "mission"
               else 1 if target in ("delivery", "scout") else MAX_SUPPORT_TABS)
        # Leads with room first; with none the work still arrives, and what
        # is let go is named (`_permission_cap`).
        if target == "mission":
            pool = self._permission_able(pool, cards) or pool
        entry = self._delegate_pick(pool, len(full) < cap)
        if entry is not None:
            ok, detail = await self._delegate_hand_free(
                session_id, target, entry, text, rerouted=True, cards=cards)
            if ok:
                return "rerouted"
            logger.info("a re-routed hand-off could not go to %s: %s",
                        entry["label"], detail)
        if entry is None and len(full) < cap:
            if target == "mission" and not any(p["tab"] == "main"
                                               for p in full):
                ok, detail = await self.open_mission()
                new_tab = "main"
            elif target == "mission":
                ok, detail = await self.open_mission_tab()
                new_tab = str(detail or "")
            elif target == "delivery":
                ok, detail = await self.open_mission_tab(delivery=True)
                new_tab = str(detail or "")
            elif target == "scout":
                ok, detail = await self.open_mission_tab(scout=True)
                new_tab = str(detail or "")
            else:
                ok, detail = await self.open_mission_tab(
                    support=True, another=bool(full))
                new_tab = str(detail or "")
            if ok:
                self._delegate_later(
                    session_id, target, new_tab, "", text, fresh=True,
                    rerouted=True, cards=cards,
                    job=self._lead_job("opened", "clear_failed", False,
                                       new_tab)
                    if target == "mission" else None)
                return "opened"
            entry = self._delegate_pick(pool)
            if entry is not None:
                ok, _detail = await self._delegate_hand_free(
                    session_id, target, entry, text, rerouted=True,
                    cards=cards)
                if ok:
                    return "rerouted"
        if pool:
            ok, _detail = self._delegate_join_shortest(
                session_id, target, pool, text, cards=cards)
            if ok:
                return "queued"
        return "returned"

    def _delegate_queue(self, session_id: str, target: str, tab: str,
                        text: str, label: str, tied: bool = True, *,
                        kind: str = "handoff", card: str = "",
                        now: bool = False, withdrawn: int = 0,
                        cards=None, new_job: bool = False,
                        route: str = "", front: bool = False,
                        at: Optional[float] = None,
                        handover: str = "") -> tuple:
        """A hand-off to a named tab that is busy waits in that tab's line,
        and Dark Army delivers it when the tab finishes. `(ok, detail)`.

        The busy tab used to refuse ("try again when it finishes"), which
        left the work in Bob's memory: he told the person "queued" and
        nothing was queued anywhere, so it went out only if a later briefing
        happened to prompt him (20 Dec 2026).

        Each waiting line remembers the conversation it was meant for
        (`conv`, the tab's session id now): a `/clear` in between makes it
        stale, and it goes back to Bob with its words instead of being typed
        into the new chat (21 Dec 2026). A line queued while Bob's own clear
        of the tab is in flight has no conversation yet (`""`): it is meant
        for the successor.

        `tied` false marks an untargeted hand-off that joined the shortest
        line because every Lead was busy: whichever Lead is free first takes
        it (`_delegate_queued`), and a `/clear` of this tab does not make it
        stale. A hand-off to a named tab — a relay, a follow-up to its own
        work — stays tied to that tab."""
        state = self._chief_state()
        line = state.setdefault("queued", {}).setdefault(tab, [])
        where = chief.who_of(target, label)
        # A cancel's notice (the one milestone sent `now`) is never refused
        # for a full line: the Lead must not start the card again.
        # `front`: work already accepted, back from a delivery that waited
        # out a draft. It is never refused for a full line.
        if len(line) >= chief.MAX_QUEUED_PER_TAB and not (
                (now and kind == "milestone") or front):
            return False, CHIEF_TAB_LINE_FULL_REFUSAL.format(
                who=where, n=len(line))
        conv = ""
        if (tab not in state["pending"]
                and tab not in state.setdefault("clearing", set())):
            here = next((p for p in self._delegate_pool(target)
                         if p["tab"] == tab), None)
            conv = str((here or {}).get("session_id") or "")
        entry = {"text": text, "at": float(at or time.time()), "conv": conv,
                 "target": target, "label": label, "tied": bool(tied),
                 "kind": kind, "card": card, "now": bool(now),
                 "cards": cards, "new_job": bool(new_job),
                 "withdrawn": int(withdrawn)}
        if route:
            # A routed question (`lead_route.py`): its card. Never saved.
            entry["route"] = route
        if handover:
            # Typed before the words (`_delegate_queued`).
            entry["handover"] = handover
        # A person's answer is dropped once the iPhone that sent it is
        # removed; a hand-off or a milestone is Dark Army's own line.
        device = steering.pressing().device if kind == "answer" else ""
        if device:
            entry["device"] = device
        # A replacing hand-off is first in line: it is read before anything
        # already waiting.
        if now or front:
            line.insert(0, entry)
        else:
            line.append(entry)
        self._chief_save_lines()
        tasks = state.setdefault("queue_tasks", {})
        if tab not in tasks:
            tasks[tab] = asyncio.ensure_future(
                self._delegate_queued(session_id, target, tab))
        ahead = len(line) - 1
        after = f" ({ahead} ahead of it)" if ahead else ""
        sid = next((p["session_id"] for p in self._delegate_pool(target)
                    if p["tab"] == tab), "")
        if conv and sid and (now or self._turn_over(sid)) \
                and self._delegate_draft(sid):
            self._note_draft_held(sid, route="handoff")
            return True, (f"{where} has {self._delegate_unsent_words(sid)}; "
                          f"{chief.HANDS_OVER} they are sent or cleared"
                          + after)
        return True, (f"{where} is busy; {chief.HANDS_OVER} it finishes"
                      + after)

    def _chief_waiting_by_session(self) -> dict:
        """`{session id: [waiting hand-off]}` for each Lead tab with a line,
        from the records alone (`_mission` and `_mission_extras`, never a
        snapshot), for the agent rows (`_enrich_agent_stubs`)."""
        queued = {t: e for t, e in
                  (self._chief_state().get("queued") or {}).items() if e}
        if not queued:
            return {}
        out = {}
        main = str((getattr(self, "_mission", None) or {}).get("session_id")
                   or "")
        if main and queued.get("main"):
            out[main] = queued["main"]
        for entry in self._mission_extras():
            tab = str(entry.get("id") or "")
            if not queued.get(tab):
                continue
            term = self._pty.get(str(entry.get("handle") or ""))
            sid = str(getattr(term, "session_id", "") or
                      entry.get("session_id") or "")
            if sid:
                out[sid] = queued[tab]
        return out

    def _chief_line_details(self, tabs: list) -> dict:
        """`{tab id: message_queue or None}` for `[(tab id, session id)]`:
        `chief.line_detail` over the Chief's waiting line and the session's
        own typing lane. Reads state only (never `_delegate_pool`, which
        reads `mission_snapshot`, which calls this). Never raises: a failure
        leaves every tab's queue empty, never the snapshot."""
        try:
            queued = self._chief_state().setdefault("queued", {})
            typed = {}
            details = getattr(self, "_message_queue_details", None)
            if details is not None:
                stubs = [{"session_id": sid} for _t, sid in tabs if sid]
                typed = details(stubs) if stubs else {}
            return {tab: chief.line_detail(queued.get(tab) or [],
                                           typed.get(sid) if sid else None,
                                           why=self._held_item_why(tab))
                    for tab, sid in tabs}
        except Exception:
            logger.debug("could not compose the Leads' lines", exc_info=True)
            return {}

    # --- why a line is held ------------------------------------------------

    def _chief_note_hold(self, tab: str, why: str) -> None:
        """Record why `tab`'s line waits. `since` moves only when the reason
        changes; `loop` and `turn` are one unended turn, so moving between
        them keeps it."""
        holds = self._chief_state().setdefault("holds", {})
        current = holds.get(tab)
        if not current:
            holds[tab] = {"why": why, "since": time.time()}
        elif current["why"] != why:
            same = {current["why"], why} <= {"loop", "turn"}
            holds[tab] = {"why": why,
                          "since": current["since"] if same else time.time()}

    def _held_note(self, tab: str):
        """`(minutes waiting, short reason)` once `tab`'s oldest message has
        waited `chief.HELD_LINE_SECONDS`, else `None`."""
        state = self._chief_state()
        line = state.get("queued", {}).get(tab)
        hold = state.get("holds", {}).get(tab)
        if not line or not hold:
            return None
        now = time.time()
        age = now - min(float(e.get("at") or now) for e in line)
        if age < chief.HELD_LINE_SECONDS:
            return None
        return int(age // 60), chief.held_short(hold["why"])

    def _held_item_why(self, tab: str) -> str:
        """The words beside a waiting message on the Mac and the phone."""
        held = self._held_note(tab)
        return f"Held {held[0]} min: {held[1]}" if held else ""

    def _held_why_of(self, entries: list) -> str:
        """`_held_item_why` for the tab whose line is `entries` (the agent
        rows carry the list, not the tab id)."""
        for tab, line in (self._chief_state().get("queued") or {}).items():
            if line is entries:
                return self._held_item_why(tab)
        return ""

    async def _delegate_hold_why(self, tab: str, sid: str) -> str:
        """Why the line for `tab` (session `sid`) is not being typed
        (`chief.held_why`'s order). The transcript is read for a wait loop at
        most every `chief.LEAD_WAIT_CHECK_SECONDS`."""
        state = self._chief_state()
        over = self._turn_over(sid)
        prompt = sid in self._prompts_by_session()
        question = bool(
            (self.__dict__.get("_questions") or {}).get(sid)
            or (self.__dict__.get("_pending_questions") or {}).get(sid))
        limit = self._delegate_limit_stopped(sid)
        line = state.get("queued", {}).get(tab) or []
        # The draft is what blocks only once the turn is over, or for a
        # replacing hand-off, which does not wait for it.
        draft = (over or bool(line and line[0].get("now"))) \
            and self._delegate_draft(sid)
        answer = over and sid in state["delegations"]
        loop = False
        if not (prompt or question or limit or over or draft):
            seen = state.setdefault("loop_seen", {})
            now = time.time()
            at, loop = seen.get(sid, (0.0, False))
            if now - at >= chief.LEAD_WAIT_CHECK_SECONDS:
                path = str((self._session_states.get(sid) or {}).get(
                    "transcript_path") or "")
                got = None
                if path:
                    try:
                        got = await asyncio.get_running_loop().run_in_executor(
                            None, background_watch.open_command, path)
                    except Exception:
                        logger.debug("could not read a held Lead's transcript",
                                     exc_info=True)
                loop = bool(got) and chief.is_wait_loop(got[2])
                seen[sid] = (now, loop)
        own = draft and self._delegate_whose(sid)[0] == "own"
        return chief.held_why(prompt=prompt, question=question, draft=draft,
                              own=own, limit=limit, answer=answer, loop=loop)

    def _tab_whose(self, target: str, tab: str, why: str) -> tuple:
        """Whose words hold `tab`'s line, where `why` is about its box."""
        if why not in ("own", "draft"):
            return "", ""
        sid = next((p["session_id"] for p in self._delegate_pool(target)
                    if p["tab"] == tab), "")
        return self._delegate_whose(sid)

    def _held_lines_pass(self, state: dict, now: float) -> list:
        """The `\u29d7 Held` lines: one when a tab's oldest message has waited
        `chief.HELD_LINE_SECONDS`, one more `chief.HELD_LINE_AGAIN_SECONDS`
        later. A delivery starts a new spell. Types nothing."""
        queued = state.get("queued") or {}
        told = state.setdefault("held_told", {})
        for tab in list(told):
            if not queued.get(tab):
                told.pop(tab)
        lines: list = []
        for tab, items in list(queued.items()):
            if not items:
                continue
            oldest = min(items, key=lambda e: float(e.get("at") or now))
            at = float(oldest.get("at") or now)
            rec = told.get(tab)
            if rec and rec["oldest"] != at:
                told.pop(tab)
                rec = None
            if rec:
                due = (rec["n"] < 2
                       and now - rec["at"] >= chief.HELD_LINE_AGAIN_SECONDS)
            else:
                due = now - at >= chief.HELD_LINE_SECONDS
            hold = state.get("holds", {}).get(tab)
            if not due or not hold:
                continue
            why = hold["why"]
            whose, sender = self._tab_whose(
                str(oldest.get("target") or "mission"), tab, why)
            minutes = int((now - at) // 60)
            lines.append(chief.held_line(
                str(oldest.get("target") or "mission"),
                str(oldest.get("label") or tab), why, minutes,
                int((now - float(hold["since"])) // 60), len(items),
                chief.held_excerpt(oldest.get("text", "")),
                sender=sender, whose=whose))
            told[tab] = {"oldest": at, "at": now,
                         "n": (rec["n"] + 1) if rec else 1}
            try:
                self.track_event("chief_held_line_noted", {
                    "why": why, "minutes": minutes, "count": len(items)})
            except Exception:
                logger.debug("could not count a held line", exc_info=True)
        return lines

    # --- the cards cancelled at the person's word --------------------------

    def _cancelled_card_ids(self) -> set:
        """Ids of cards nothing of Dark Army's own starts or plans again.
        Reads the dict only (replaced, never mutated), so the executor may."""
        state = self.__dict__.get("_chief") or {}
        return set(state.get("cancelled") or {})

    def _prune_cancelled(self, state: dict) -> None:
        """Forget a cancelled card somebody has taken up again or deleted."""
        cancelled = state.get("cancelled")
        board = getattr(self, "_board_state", None)
        if (not cancelled or not isinstance(board, dict)
                or "cards" not in board or board.get("available") is False):
            return
        kept = chief.live_cancelled(cancelled, board.get("cards"))
        if kept != cancelled:
            state["cancelled"] = kept
            self._chief_save_lines()

    async def _delegate_rebalance(self, session_id: str, target: str,
                                  tab: str, line: list, label: str) -> bool:
        """Self-balancing lines: while `tab` cannot take its line, a free Lead
        (`_delegate_pick` over the others: nothing of its own waiting, no
        card that needs it now, its turn over) takes the first *untied* hand-off
        from it, and Bob gets one ⇄ line naming both. A tied one — a relay,
        a follow-up to this tab's own work — stays put. Moves at most one per
        pass; True when it moved one."""
        item = next((e for e in line if e.get("tied", True) is False
                     and not e.get("noted_at")), None)
        if item is None:
            return False
        from .daemon_board import MAX_SUPPORT_TABS
        cap = (chief.MAX_LEAD_AGENTS if target == "mission"
               else 1 if target in ("delivery", "scout") else MAX_SUPPORT_TABS)
        pool = self._delegate_pool(target)
        others = [p for p in pool if p["tab"] != tab]
        if target == "mission":
            others = self._permission_able(others, item.get("cards"))
        # While another Lead could open, the job is not typed onto the
        # person's tab, a question tab or a watching one.
        taker = self._delegate_pick(others, len(pool) < cap)
        if taker is None:
            return False
        place = line.index(item)
        line.remove(item)
        self._chief_save_lines()
        stamps = [(t, self._permission_stamp(t)) for t in (tab, taker["tab"])]
        # Off the line and not yet typed: tracked, across the taker's /clear.
        with self._delegate_carrying(item.get("cards")):
            ok, detail = await self._delegate_hand_free(
                session_id, target, taker, item["text"],
                cards=item.get("cards"))
        if not ok:
            # Back where it was, at its place in the line, but never ahead of
            # a replacing hand-off that arrived meanwhile.
            if line and line[0].get("now"):
                place = max(place, 1)
            for t, stamp in stamps:
                self._permission_restamp(item, t, stamp)
            line.insert(place, item)
            self._chief_save_lines()
            logger.info("a waiting hand-off could not move to %s: %s",
                        taker["label"], detail)
            return False
        self._chief_note(chief.balance_line(
            target, taker["label"], label or tab,
            chief.held_excerpt(item.get("text", ""))))
        try:
            self.track_event("chief_line_balanced", {"count": 1})
        except Exception:
            logger.debug("could not count a balanced line", exc_info=True)
        return True

    def _chief_held_back(self, target: str, label: str, why: str,
                         entries: list, *, sender: str = "",
                         whose: str = "") -> None:
        """Waiting hand-offs that are not typed go back to Bob with their
        words, one urgent line, counted anonymously. A routed question climbs
        instead of becoming a note."""
        kept = []
        for e in entries:
            if e.get("route"):
                # The person's own answer is never dropped with its route.
                if e.get("kind") == "answer":
                    kept.append(e)
                self._lead_route_undelivered(e["route"])
            else:
                kept.append(e)
        entries = kept
        if not entries:
            return
        self._chief_note(chief.held_back_line(
            target, label, why,
            [chief.held_excerpt(e.get("text", "")) for e in entries],
            sender=sender, whose=whose))
        try:
            self.track_event("chief_held_line_returned",
                             {"why": why, "count": len(entries)})
        except Exception:
            logger.debug("could not count a held line", exc_info=True)
        for e in entries:
            if e.get("now") and e.get("kind", "handoff") == "handoff":
                self._chief_replaced(e.get("withdrawn", 0), "returned",
                                     e.get("at"))

    # --- a hand-off that replaces the earlier ones ------------------------

    def _chief_replaced(self, withdrawn: int, how: str, since) -> None:
        """A replacing hand-off was typed or handed back: numbers only."""
        try:
            self.track_event("chief_handoff_replaced", {
                "withdrawn": int(withdrawn or 0), "how": how,
                "seconds": int(max(0.0, time.time()
                                   - float(since or time.time())))})
        except Exception:
            logger.debug("could not count a replacing hand-off",
                         exc_info=True)

    def _chief_withdraw(self, tab: str) -> list:
        """Take out every hand-off of Bob's still waiting for this tab. The
        person's answers, card milestones and untied work stay."""
        line = self._chief_state().setdefault("queued", {}).get(tab) or []
        gone = [e for e in line if e.get("kind", "handoff") == "handoff"
                and e.get("tied", True)]
        if gone:
            ids = {id(e) for e in gone}
            line[:] = [e for e in line if id(e) not in ids]
            self._chief_save_lines()
        return gone

    def _chief_rebrief(self, tab: str, message: str) -> None:
        """The cards this tab coordinates quote the change first, and so do
        their milestones still waiting in its line."""
        state = self._chief_state()
        coord = state.setdefault("coordinating", {})
        changed = False
        for rec in coord.values():
            if rec.get("tab") == tab:
                rec["brief"] = chief.replaced_brief(
                    rec.get("brief", ""), message, time.time())
                changed = True
        for entry in state.setdefault("queued", {}).get(tab) or []:
            if (entry.get("kind") != "milestone"
                    or entry.get("card") in (state.get("cancelled") or {})):
                continue
            rec = coord.get(entry.get("card")) or {}
            brief = rec.get("brief", "") if rec.get("tab") == tab else ""
            entry["text"] = chief.rebrief_milestone(
                entry["text"], message, brief, time.time())
            changed = True
        if changed:
            self._chief_save_lines()

    async def _delegate_replace(self, session_id: str, target: str,
                                entry: dict, text: str,
                                message: str, cards=None) -> tuple:
        """A replacing hand-off to a named tab: the waiting ones are taken
        back and quoted to Bob, and this one is typed at once to a free tab,
        else goes first in its line to be typed mid-turn. `(ok, detail)`."""
        tab, sid = entry["tab"], entry["session_id"]
        where = chief.who_of(target, entry["label"])
        started = time.time()
        gone = self._chief_withdraw(tab)
        # One still waiting on the tab's `/clear` or opening is his too.
        state = self._chief_state()
        task = state["pending"].get(tab)
        held = state.setdefault("pending_meta", {}).get(tab)
        swap = bool(task and held and not held["typing"])
        # A new job whose `/clear` is being typed has no delivery task yet.
        clearing = bool(not task and held and held.get("clearing"))
        if swap:
            task.cancel()
            state["pending"].pop(tab, None)
        if swap or clearing:
            gone = gone + [dict(held)]
        taken = ""
        if gone:
            quoted = " ".join(
                f"{i}) \u201c{chief.held_excerpt(e.get('text', ''))}\u201d"
                for i, e in enumerate(gone, 1))
            taken = (f". Taken back, not delivered: {quoted}; send again what "
                     "still applies")
        if task and held and held["typing"]:
            taken += (". Being typed or re-routed right now, so it may still "
                      "reach a Lead; this one follows: "
                      f"\u201c{chief.held_excerpt(held['text'])}\u201d")
        if clearing:
            # `_lead_clear` reads the entry again once the `/clear` is in.
            held.update(text=text, cards=cards,
                        replaced=(len(gone), started))
            self._chief_save_lines()
            self._chief_rebrief(tab, message)
            return True, (f"{where} reads this one as soon as the tab is "
                          f"ready{taken}")
        if swap:
            # The same delivery, carrying the new words: the clear or the
            # opening it waits on is still the one to wait for.
            self._delegate_later(
                session_id, target, tab, held["old_sid"], text,
                held["fresh"], held["rerouted"],
                replaced=(len(gone), started), cards=cards,
                handover=held.get("handover") or "", job=held.get("job"))
            self._chief_rebrief(tab, message)
            return True, (f"{where} reads this one as soon as the tab is "
                          f"ready{taken}")
        if self._delegate_free(entry, addressed=True):
            stamp = self._permission_stamp(tab)
            ok, detail = await self._delegate_send(
                session_id, sid, target, text, entry["label"],
                kind="handoff", cards=cards)
            if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
                ok, detail = self._delegate_queue(
                    session_id, target, tab, text, entry["label"], now=True,
                    withdrawn=len(gone),
                    cards=self._permission_since(cards, tab, stamp))
                if ok:
                    self._chief_rebrief(tab, message)
                return ok, f"{detail}{taken}"
            if not ok:
                return False, f"{where} could not be reached: {detail}{taken}"
            self._chief_replaced(len(gone), "idle", started)
            self._chief_rebrief(tab, message)
            return True, f"{chief.handed_words(where, detail)}{taken}"
        ok, detail = self._delegate_queue(
            session_id, target, tab, text, entry["label"], now=True,
            withdrawn=len(gone), cards=cards)
        if not ok:
            return False, f"{detail}{taken}"
        self._chief_rebrief(tab, message)
        return True, (f"{where} reads this one at its next step (a permission "
                      "prompt or a question it has open is answered "
                      f"first){taken}")

    async def _delegate_mid_turn(self, session_id: str, sid: str, target: str,
                                 label: str, line: list) -> None:
        """Type the replacing hand-off at the head of the line into a tab
        that is working. A refusal that typed nothing puts it back first."""
        if self._handoff_holds(sid) or self._rules_still_opening(sid):
            return                      # stays in the line for the successor
        from .daemon import (PROMPT_BLOCKED_REFUSAL, TERMINAL_DRAFT_REFUSAL,
                             TERMINAL_PROMPT_REFUSAL,
                             TERMINAL_QUESTION_REFUSAL,
                             TERMINAL_WINDOW_REFUSAL)
        item = line.pop(0)
        self._chief_save_lines()
        tab = next((p["tab"] for p in self._delegate_pool(target)
                    if p["session_id"] == sid), "")
        stamp = self._permission_stamp(tab)
        ok, reason = await self._delegate_send(
            session_id, sid, target, item["text"], label, midturn=True,
            kind=item.get("kind", "handoff"), card=item.get("card", ""),
            cards=item.get("cards"))
        if ok:
            # A cancel's milestone is typed this way too, and replaces none.
            if item.get("kind", "handoff") == "handoff":
                self._chief_replaced(item.get("withdrawn", 0), "mid_turn",
                                     item.get("at"))
            return
        where = chief.who_of(target, label)
        if reason in (TERMINAL_PROMPT_REFUSAL, TERMINAL_QUESTION_REFUSAL,
                      PROMPT_BLOCKED_REFUSAL, TERMINAL_DRAFT_REFUSAL,
                      TERMINAL_WINDOW_REFUSAL):
            # Only a newer hand-off replaces a hand-off: a cancel's notice
            # beside one is neither replaced by it nor replaces it.
            if item.get("kind", "handoff") == "handoff" and any(
                    e.get("now") and e.get("kind", "handoff") == "handoff"
                    for e in line):
                self._chief_note(
                    f"\u26a0 {where} did not get an earlier replacing "
                    "hand-off; the newer one replaces it: "
                    f"\u201c{chief.held_excerpt(item['text'])}\u201d.")
            else:
                self._permission_restamp(item, tab, stamp)
                item["window_tried"] = reason == TERMINAL_WINDOW_REFUSAL
                line.insert(0, item)
                self._chief_save_lines()
            return
        self._chief_note(f"\u26a0 {where} did not get a waiting hand-off "
                         f"({reason}); hand it over again.")

    # --- a Lead that waits inside its turn ----------------------------------

    async def _lead_wait_nudge(self, tab: str, sid: str, line: list) -> None:
        """A Lead Agents tab holding a line of Bob's while its own turn runs a
        wait loop gets one fixed line telling it to end the turn: once per
        tool call, at most `chief.MAX_LEAD_NUDGES` per hand-off, only while
        Bob is alive and never over a prompt or a question. Part of the
        seventh place."""
        if (not line or not self._chief_session_id()
                or self._handoff_holds(sid)):
            return
        state = self._chief_state()
        now = time.time()
        checked = state.setdefault("wait_checked", {})
        if now - checked.get(tab, 0.0) < chief.LEAD_WAIT_CHECK_SECONDS:
            return
        checked[tab] = now
        path = str((self._session_states.get(sid) or {}).get(
            "transcript_path") or "")
        if not path:
            return
        got = await asyncio.get_running_loop().run_in_executor(
            None, background_watch.open_command, path)
        if not got:
            return
        tool_id, at, command = got
        if now - at <= chief.LEAD_WAIT_SECONDS \
                or not chief.is_wait_loop(command):
            return
        # Asked again after the read.
        if not line or self._turn_over(sid) \
                or not self._input_line_still_clear(sid) \
                or self._delegate_limit_stopped(sid):
            return
        handoff = state["delegations"].get(sid)
        key = (handoff or {}).get("at", 0.0)
        nudges = state.setdefault("nudges", {})
        rec = nudges.get(sid)
        if not rec or rec["key"] != key:
            rec = nudges[sid] = {"key": key, "calls": []}
        if tool_id in rec["calls"] \
                or len(rec["calls"]) >= chief.MAX_LEAD_NUDGES:
            return
        rec["calls"].append(tool_id)          # before typing: never twice
        held = len(line)
        # Its prompt hook may arrive before the marks below move: it is not
        # the person typing (`_permission_typed`).
        sending = state.setdefault("sending", set())
        sending.add(sid)
        try:
            typed = await self._chief_line(
                "lead_nudge", sid, chief.lead_wait_nudge(held), "other")
            if typed and typed[0]:
                # Dark Army's own prompt: the Lead's report after it is still
                # the answer to the hand-off.
                for mark in (handoff,
                             state.setdefault("handed", {}).get(sid)):
                    if mark and mark.get("submits") is not None:
                        mark["submits"] += 1
        finally:
            sending.discard(sid)
        if not typed or not typed[0]:
            from .daemon import TERMINAL_TYPED_NOT_SENT_REFUSAL
            if not typed or typed[1] != TERMINAL_TYPED_NOT_SENT_REFUSAL:
                rec["calls"].remove(tool_id)
            return
        try:
            self.track_event("lead_wait_nudged", {
                "held": held, "minutes": int((now - at) // 60),
                "nth": len(rec["calls"])})
        except Exception:
            logger.debug("could not count a wait nudge", exc_info=True)

    async def _line_handover(self, sid: str, item: dict) -> bool:
        """`item` carries a hand-over still owed to its tab's fresh chat
        (a delivery that waited out a draft): type it, then give its turn
        time to start. True while the words themselves must wait."""
        if item.get("handover"):
            if await self._lead_line(sid, item["handover"]):
                item.update(handover="", handed_over=time.time())
                self._chief_save_lines()
                return True
            if self._lead_line_held(sid):
                return True
            item["handover"] = ""          # the job is typed anyway
            return False
        return (time.time() - item["handed_over"]
                < chief.HANDOVER_SETTLE_SECONDS)

    # --- Dark Army's own lines, in the session's lane ----------------------

    async def _chief_line_now(self, sid: str, text: str,
                              route: str = "other") -> tuple:
        """`_chief_line`'s body, at its turn. The fast track's one-shot mark
        (`_fast_wrote`: the next prompt is not the person's) is made here,
        after the draft check and right before the typing, so a prompt sent
        ahead in the lane cannot spend it; a line that left nothing on the
        input line takes it back."""
        if not await self._input_line_ready(sid, route=route):
            return False, session_io.PTY_DRAFT_REFUSAL
        # A dialog or an answer in flight refuses it below: no mark then.
        blocked = (sid in self._prompts_by_session()
                   or self._question_open(sid) or sid in self._answering)
        marks = self._fast_marks(sid)
        if not blocked:
            self._fast_wrote(sid)
        with steering.composing():
            answer = await self._reply_to_hosted_terminal(sid, text)
        ok, detail = answer if answer is not None else (False, "")
        if not blocked and not ok and detail not in (
                session_io.PTY_TYPED_NOT_SENT_REFUSAL,
                session_io.PTY_BUSY_REFUSAL):
            self._fast_unwrote(sid, marks)
        return ok, detail

    async def _chief_line(self, kind: str, sid: str, text: str,
                          route: str) -> tuple:
        """One line of Dark Army's own, typed at its turn in the session's
        steering lane, so the person's keys wait behind its Enter. Waits for
        the typing itself: a "queued" answer would call a briefing delivered
        that was not typed. A full lane is a refusal."""
        routes = self.__dict__.setdefault("_draft_routes", {})
        routes[sid] = route
        try:
            future = self._steer_nowait(
                kind, sid, lambda: self._chief_line_now(sid, text, route))
            if future is None:
                return False, steering.STEER_FULL_REFUSAL
            return await asyncio.shield(future)
        finally:
            routes.pop(sid, None)

    async def _delegate_queued(self, session_id: str, target: str,
                               tab: str) -> None:
        """Deliver `tab`'s line, one hand-off at a time: each waits until
        the tab is ready **and** its previous hand-off's answer has been
        taken for Bob's briefing (`_chief_answers` pops it), so no answer is
        overwritten. A line addressed to a conversation that has since been
        cleared is handed back to Bob, not typed; so is one past
        `chief.QUEUED_WAIT_SECONDS`, and all of them once the tab has been
        gone for `chief.DELIVERY_WAIT_SECONDS`.

        A task cancelled at shutdown leaves the line, and the file, exactly
        as they were: Dark Army resumes it from `chief-lines.json` once Bob
        is back (`_chief_resume_lines`)."""
        state = self._chief_state()
        line = state.setdefault("queued", {}).setdefault(tab, [])
        loop = asyncio.get_running_loop()
        gone_since = None
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), "")
        why = "stayed_busy"
        cancelled = False
        try:
            while line:             # each item's own age is its limit
                await asyncio.sleep(2.0)
                if self._quiet_hold():
                    gone_since = None
                    continue
                if tab in state["pending"]:
                    self._chief_note_hold(tab, "clearing")
                    continue
                if tab in state.setdefault("resting", {}):
                    continue
                # Somebody is typing into the tab right now.
                taking = state.setdefault("taking", set())
                if tab in taking:
                    continue
                # What quiet time covered is taken off each wait first.
                await self._quiet_uncount(time.time())
                late = [e for e in line if time.time() - float(
                    e.get("at") or time.time()) > chief.QUEUED_WAIT_SECONDS]
                if late:
                    line[:] = [e for e in line if e not in late]
                    held_by = state.get("holds", {}).get(tab) or {}
                    held_why = held_by.get("why")
                    why_late = (held_why if held_why in ("own", "draft",
                                                         "window")
                                else "stayed_busy")
                    whose, sender = self._tab_whose(target, tab, why_late)
                    self._chief_held_back(target, label, why_late, late,
                                          sender=sender, whose=whose)
                    self._chief_save_lines()
                    continue
                entry = next((p for p in self._delegate_pool(target)
                              if p["tab"] == tab), None)
                if entry is None or not entry["session_id"]:
                    self._chief_note_hold(tab, "gone")
                    await self._delegate_rebalance(session_id, target, tab,
                                                   line, label)
                    if not line:
                        break
                    gone_since = gone_since or loop.time()
                    if loop.time() - gone_since > chief.DELIVERY_WAIT_SECONDS:
                        why = "gone"
                        break
                    continue
                gone_since = None
                sid, label = entry["session_id"], entry["label"]
                if sid in self.__dict__.get("_rules_reopening", ()):
                    # Nothing waiting is tied to the chat being replaced.
                    self._chief_note_hold(tab, "clearing")
                    continue
                changed = False
                for e in line:
                    if not e.get("conv"):
                        e["conv"] = sid          # behind the Chief's own clear
                        changed = True
                # Only a tied line is stale after a `/clear`: an untied one
                # was never about this conversation.
                stale = [e for e in line
                         if e.get("tied", True) and not e.get("new_job")
                         and e["conv"] != sid]
                if stale:
                    line[:] = [e for e in line if e not in stale]
                    self._chief_held_back(target, label, "cleared", stale)
                    changed = True
                if changed:
                    self._chief_save_lines()
                if not line:
                    break
                head = line[0]
                if head.get("window_tried") and self._delegate_window(sid):
                    # Tried once: no more counts or Escs while it stays up.
                    self._chief_note_hold(tab, "window")
                    await self._delegate_rebalance(session_id, target, tab,
                                                   line, label)
                    continue
                if (head.get("new_job") and not head.get("now")
                        and not head.get("noted_at")
                        and time.time() - float(head.get("at") or 0)
                        < chief.FRESH_WAIT_SECONDS):
                    # What belongs to the old conversation goes first.
                    ahead = next((e for e in line[1:]
                                  if e.get("kind") in ("milestone", "answer")),
                                 None)
                    if ahead is not None:
                        line.remove(ahead)
                        line.insert(0, ahead)
                if line[0].get("now") and not self._turn_over(sid):
                    # A replacing hand-off does not wait for the turn to end,
                    # nor behind a running hand-off; never over a dialog.
                    before = len(line)
                    if (self._input_line_still_clear(sid)
                            and not self._delegate_limit_stopped(sid)
                            and not self._delegate_draft(sid)):
                        await self._delegate_mid_turn(
                            session_id, sid, target, label, line)
                    if len(line) < before:              # one was read
                        state.setdefault("holds", {}).pop(tab, None)
                    if line:
                        why_held = await self._delegate_hold_why(tab, sid)
                        if why_held in ("own", "draft"):
                            self._note_draft_held(sid, route="handoff")
                        self._chief_note_hold(tab, why_held)
                    await self._delegate_rebalance(session_id, target, tab,
                                                   line, label)
                    continue
                if sid in state["delegations"] or not self._delegate_ready(
                        sid, addressed=True):
                    why_held = await self._delegate_hold_why(tab, sid)
                    if why_held in ("own", "draft"):
                        self._note_draft_held(sid, route="handoff")
                    elif line and line[0].get("noted_at"):
                        why_held = "note"
                    self._chief_note_hold(tab, why_held)
                    await self._delegate_rebalance(session_id, target, tab,
                                                   line, label)
                    if target == "mission" and not self._turn_over(sid):
                        try:
                            await self._lead_wait_nudge(tab, sid, line)
                        except Exception:     # never at the line's expense
                            logger.warning("could not look for a waiting Lead",
                                           exc_info=True)
                    continue
                if tab in taking:          # taken during the awaits above
                    continue
                if (line[0].get("handover") and not line[0].get("new_job")
                        or line[0].get("handed_over")):
                    head = line[0]
                    if await self._line_handover(sid, head):
                        continue
                    if not line or line[0] is not head:
                        continue             # withdrawn during the await
                if (target == "mission" and line[0].get("new_job")
                        and line[0].get("kind", "handoff") == "handoff"):
                    item = line[0]
                    await self._lead_fresh_step(session_id, tab, sid, line,
                                                item, label)
                    if line and line[0] is item:
                        await self._delegate_rebalance(session_id, target, tab,
                                                       line, label)
                    continue
                stamp = self._permission_stamp(tab)
                item = line.pop(0)
                state.setdefault("holds", {}).pop(tab, None)
                self._chief_save_lines()
                # Held while typing: the line is empty and no delegation is
                # recorded yet, so the tab would otherwise read free.
                taking.add(tab)
                try:
                    routed = ({"route": item["route"]}
                              if item.get("route") else {})
                    # An answer keeps its own iPhone, and no mark: the
                    # item has left the line, and the file, already.
                    sender = (steering.calling(steering.Caller(
                                  "phone", device=item["device"]))
                              if item.get("device")
                              else contextlib.nullcontext())
                    with sender:
                        ok, reason = await self._delegate_send(
                            session_id, sid, target, item["text"], label,
                            kind=item.get("kind", "handoff"),
                            card=item.get("card", ""), cards=item.get("cards"),
                            **routed)
                finally:
                    taking.discard(tab)
                refused_by_window = reason == session_io.PTY_WINDOW_REFUSAL
                if not ok and (refused_by_window
                               or reason == session_io.PTY_DRAFT_REFUSAL):
                    # Typed into nothing: back at its place, behind a
                    # replacing hand-off that arrived meanwhile.
                    self._permission_restamp(item, tab, stamp)
                    place = 1 if (line and line[0].get("now")
                                  and not item.get("now")) else 0
                    item["window_tried"] = refused_by_window
                    line.insert(place, item)
                    self._chief_note_hold(
                        tab, "window" if refused_by_window else "draft")
                    self._chief_save_lines()
                    continue
                if (ok and item.get("now")
                        and item.get("kind", "handoff") == "handoff"):
                    self._chief_replaced(item.get("withdrawn", 0), "idle",
                                         item.get("at"))
                if not ok and item.get("route"):
                    self._lead_route_undelivered(item["route"])
                elif not ok:
                    self._chief_waiting_lost(target, label, reason)
        except asyncio.CancelledError:
            cancelled = True
            raise
        except Exception:                           # never a silent loss
            logger.warning("a waiting hand-off could not be delivered",
                           exc_info=True)
        finally:
            state.setdefault("queue_tasks", {}).pop(tab, None)
            state.setdefault("holds", {}).pop(tab, None)
            if not cancelled:
                left = list(line)
                line.clear()
                state.setdefault("queued", {}).pop(tab, None)
                if left:
                    self._chief_held_back(target, label, why, left)
                self._chief_save_lines()

    # --- the file behind the waiting lines and the delivered questions -----

    def _chief_lines_payload(self) -> dict:
        state = self._chief_state()
        def copied(entry):
            # The list is mutated on the loop while the executor writes.
            got = dict(entry)
            if got.get("cards") is not None:
                got["cards"] = list(got["cards"])
            return got

        # A route's line dies with its record, which a restart does not keep.
        # The person's answer in one is saved as words the Chief is told were
        # not delivered, never as a line to type (that would widen its turn).
        held = state.get("held_notes") or []
        notes = [n for n in state.get("lost_notes") or [] if n in held]
        notes += [chief.undelivered_line(e.get("target"), e.get("label"),
                                         e.get("text"))
                  for items in (state.get("queued") or {}).values()
                  for e in items
                  if e.get("route") and e.get("kind") == "answer"]
        # An answer a briefing left for the next one outlives a restart, and
        # so does a waiting report, both in the briefing's order. Over the
        # limit the waiting reports go first, never an answer.
        lines = [*(state.get("lines") or []), *held]
        left = {chief.split_times(x)[0]: str(x)
                for x in state.get("answers_left") or []}
        reports: list = []
        waiting: list = []
        for line in chief.answer_order(lines):
            base = chief.split_times(line)[0]
            if base not in left and not isinstance(line, chief.Waiting):
                continue
            text = left.get(base, str(line))
            if text not in notes and text not in reports:
                reports.append(text)
                if base not in left:
                    waiting.append(text)
        over = len(notes) + len(reports) - chief.MAX_SAVED_NOTES
        for text in waiting[:max(0, over)]:
            reports.remove(text)
        notes += reports
        queued = {tab: [copied(e) for e in items if not e.get("route")]
                  for tab, items in (state.get("queued") or {}).items()
                  if any(not e.get("route") for e in items)}
        # A job on its way through a clear is first in its tab's line again
        # after a restart.
        for tab, meta in (state.get("pending_meta") or {}).items():
            if meta.get("typing") or not meta.get("target"):
                continue
            queued.setdefault(tab, []).insert(0, copied({
                "text": meta["text"], "at": meta.get("at"), "conv": "",
                "target": meta["target"], "label": meta.get("label", ""),
                "tied": True, "kind": "handoff", "card": "", "now": False,
                "cards": meta.get("cards"), "withdrawn": 0,
                "new_job": True, "handover": meta.get("handover") or ""}))
        return {"notes": notes,
                "leads": {t: dict(r) for t, r in
                          (state.get("leads") or {}).items()},
                "rested": dict(state.get("rested") or {}),
                "grants": {cid: dict(g) for cid, g in
                           (state.get("grants") or {}).items()},
                "work": {t: dict(w) for t, w in
                         (state.get("work") or {}).items()},
                "queued": queued,
                "delivered": dict(state.get("delivered") or {}),
                "stops_told": dict(state.get("stops_told") or {}),
                "ask_rules_told": dict(state.get("ask_rules_told") or {}),
                "told": {sid: list(ds) for sid, ds in
                         (state.get("told") or {}).items() if ds},
                "coordinating": {cid: dict(rec) for cid, rec in
                                 (state.get("coordinating") or {}).items()},
                "cancelled": dict(state.get("cancelled") or {})}

    def _chief_save_lines(self) -> None:
        """Write `chief-lines.json` after a change to the waiting lines or the
        delivered marks. The payload is copied on the loop and written on the
        executor (a write is never awaited inside a snapshot); where no loop
        runs it is written at once. Writes land in order."""
        data = self._chief_lines_payload()
        path = paths.CHIEF_LINES_PATH
        # The lines ride `mission.tabs[].message_queue`: show the change.
        push = getattr(self, "_schedule_agents_push", None)
        if push is not None:
            try:
                push()
            except Exception:
                logger.debug("could not push the Leads' lines", exc_info=True)
        seq = self.__dict__["_chief_save_seq"] = (
            self.__dict__.get("_chief_save_seq", 0) + 1)
        lock = self.__dict__.setdefault("_chief_save_lock", threading.Lock())

        def write() -> None:
            with lock:
                if seq < self.__dict__.get("_chief_saved_seq", 0):
                    return                          # a newer one already landed
                try:
                    chief.save_lines(path, data)
                except OSError:
                    logger.warning("could not save the Chief Agent's waiting "
                                   "lines", exc_info=True)
                    return
                self.__dict__["_chief_saved_seq"] = seq

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            write()
            return
        fut = loop.run_in_executor(None, write)
        saves = self.__dict__.setdefault("_chief_saves", set())
        saves.add(fut)
        fut.add_done_callback(saves.discard)

    async def _chief_saves_done(self) -> None:
        """Wait for the writes in flight (shutdown, and the tests)."""
        saves = list(self.__dict__.get("_chief_saves") or ())
        if saves:
            await asyncio.gather(*saves, return_exceptions=True)

    def _chief_load_lines(self) -> None:
        """Read `chief-lines.json` once, in `run()`, before the briefing
        clock starts: the waiting hand-offs come back (resumed only while Bob
        is alive, `_chief_resume_lines`) and so do the marks of what he has
        already been told. A first run, with no file, seeds the marks from
        what the Leads' last turns already say (`seed_pending`) rather than
        carrying every old question once."""
        got = chief.load_lines(paths.CHIEF_LINES_PATH)
        state = self._chief_state()
        state["queued"] = got["queued"]
        state["delivered"] = got["delivered"]
        state["told"] = got["told"]
        state["stops_told"] = got["stops_told"]
        state["ask_rules_told"] = got["ask_rules_told"]
        state["coordinating"] = got["coordinating"]
        state["cancelled"] = got["cancelled"]
        state["grants"] = got["grants"]
        state["work"] = got["work"]
        state["leads"] = got["leads"]
        state["rested"] = got["rested"]
        state["seed_pending"] = bool(got["fresh"])
        state["lost_notes"] = list(got["notes"])
        state["answers_left"] = [n for n in got["notes"]
                                 if chief.wake_class(n) == "soon"]
        state.setdefault("held_notes", []).extend(got["notes"])

    def _chief_resume_lines(self, bob: str) -> None:
        """Start a delivery task for each restored line with none running.
        Only from `_chief_pass` while Bob is alive: nothing is typed while he
        is away."""
        state = self._chief_state()
        tasks = state.setdefault("queue_tasks", {})
        for tab, items in list((state.get("queued") or {}).items()):
            if not items or tab in tasks:
                continue
            target = str(items[0].get("target") or "mission")
            if target not in chief.DELEGATES:
                target = "mission"
            tasks[tab] = asyncio.ensure_future(
                self._delegate_queued(bob, target, tab))

    def _carry_stops(self, state: dict, cards: dict) -> list:
        """One `⛔` line for each standing stop he was not told of, each
        remembered until the briefing that carries it is delivered."""
        told = state.get("stops_told") or {}
        lines = []
        carrying = state.setdefault("carrying_stops", {})
        for cid, mark in cards.items():
            stop = chief.mark_of(mark)
            if stop and told.get(cid) != stop:
                line = chief.stop_line(mark, chief.card_label(mark))
                carrying.setdefault(line, {})[cid] = stop
                lines.append(line)
        return lines

    def _carry_new_stops(self, state: dict, cards: dict,
                         lines: list) -> list:
        """The diff's lines without a stop already told, the others
        remembered for `_mark_stops_told`."""
        told = state.get("stops_told") or {}
        carrying = state.setdefault("carrying_stops", {})
        drop = []
        for cid, mark in cards.items():
            stop = chief.mark_of(mark)
            if not stop:
                continue
            line = chief.stop_line(mark, chief.card_label(mark))
            if line not in lines:
                continue
            if told.get(cid) == stop:
                drop.append(line)
            else:
                carrying.setdefault(line, {})[cid] = stop
        for line in drop:
            lines.remove(line)
        return lines

    def _mark_stops_told(self, state: dict, delivered: list) -> None:
        """A briefing reached him: the stops its lines carried are told."""
        carrying = state.get("carrying_stops") or {}
        got = {}
        for line in delivered:
            got.update(carrying.pop(line, {}))
        if not got:
            return
        told = dict(state.get("stops_told") or {})
        for cid, stop in got.items():
            told.pop(cid, None)
            told[cid] = stop
        while len(told) > chief.MAX_STOPS_TOLD:
            told.pop(next(iter(told)))
        state["stops_told"] = told
        self._chief_save_lines()

    def _drop_listed_stops(self, state: dict) -> None:
        """With him away, a stop that stands in the person's Needs you leaves
        the told marks: whoever returns is told again."""
        told = state.get("stops_told") or {}
        if not told:
            return
        listed = {str(c.get("id")) for c in
                  (getattr(self, "_board_state", None) or {}).get("cards") or ()
                  if isinstance(c, dict) and c.get("needs_you")}
        kept = {c: m for c, m in told.items() if c not in listed}
        if kept != told:
            state["stops_told"] = kept
            self._chief_save_lines()

    def _chief_mark_delivered(self, state: dict) -> None:
        """The briefing reached Bob: the questions it carried are told."""
        carrying = state.get("carrying") or {}
        if not carrying:
            return
        delivered = state.setdefault("delivered", {})
        for sid, digest in carrying.items():
            delivered.pop(sid, None)
            delivered[sid] = digest
            self._chief_mark_told(state, sid, digest, save=False)
        while len(delivered) > chief.MAX_DELIVERED_ASKS:
            delivered.pop(next(iter(delivered)))
        carrying.clear()
        self._chief_save_lines()

    async def chief_delegate(self, session_id: str, target: str,
                             message: str, tab: str = "",
                             answers_question: str = "",
                             replaces: bool = False, cards=None,
                             takes_back=None, new_job=None) -> tuple:
        """Bob hands one message to a Lead Agents or Support Agents tab.
        `(ok, detail)`.

        With no `tab`: the first free tab takes it, `/clear`ed first when it
        holds an earlier conversation; when none is free, one more is opened
        (Bob's standing gesture, the verb the rail's tiles press) while fewer
        than `chief.MAX_LEAD_AGENTS` Lead Agents (`MAX_SUPPORT_TABS` Support
        Agents) are open, else a refusal. With a `tab` (its id, `main`, or
        its name — Alpha, Bravo, …): that conversation, uncleared, when it is
        free.

        Nothing typed settles a queued question. `answers_question` (the
        question's first words) says this message carries the person's answer:
        that one item leaves, only once the message was accepted; no match
        among this `target`'s questions sends nothing. It goes to the tab
        that asked; when that conversation has ended, only a `tab` the call
        names receives it. Without it, the result says which of the named Lead's
        questions are still open.

        `replaces` (needs a `tab`) takes back his hand-offs still waiting for
        that tab and reaches it mid-turn (`_delegate_replace`).

        `cards` are the cards handed over (`[]`: none; `None`: an older tool
        list, today's rule for that turn). `takes_back` takes cards back,
        at once and whatever becomes of the message.

        `new_job` says a message to a named Lead starts a new job, delivered
        in a fresh conversation (`daemon_lead_fresh.py`); without a `tab`
        every message is one."""
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        target = str(target or "").strip().lower()
        if target not in chief.DELEGATES:
            return False, CHIEF_DELEGATE_TARGET_REFUSAL
        quote = str(answers_question or "").strip()
        named_job = target == "mission" and new_job is True
        if named_job and (replaces or quote):
            return False, NEW_JOB_REFUSAL
        # A tab closing right now is waited for, then handed or reopened.
        resting = list(self._chief_state().get("resting", {}).values())
        if resting:
            await asyncio.wait(resting)
        taken_note = ""
        if takes_back:
            refused, taken_note = await self._permission_takes_back(
                session_id, takes_back, cards, str(tab or "").strip(), target)
            if refused:
                return False, refused

        def no(words):
            return False, f"{words}{taken_note}"

        message = str(message or "").strip()
        if not message:
            return no(CHIEF_DELEGATE_EMPTY_REFUSAL)
        if replaces and not str(tab or "").strip():
            return no(chief.REPLACES_NEEDS_TAB)
        if len(message) > chief.message_room(target, replaces):
            return no(chief.too_long_line(target, len(message), replaces))
        who = chief.who_of(target)
        board_cards: list = []
        ids = None
        if cards is not None:
            board_cards = await self._board_call("cards") or []
            ids, refused = lead_permission.resolve_refs(
                cards, board_cards, self._card_finished)
            if refused:
                return no(refused)
            if ids and target != "mission":
                return no(CARDS_SUPPORT_REFUSAL)
        switched_off = not self.board_dispatch_enabled
        handed = ids
        if handed is not None and switched_off:
            handed = []
        text = (chief.replacing_text(target, message, handed) if replaces
                else chief.delegation_text(target, message, handed))
        if len(text) > self.MAX_REPLY_CHARS:          # never a silent drop
            return no(chief.too_long_line(target, len(message), replaces))
        pool = self._delegate_pool(target)
        tab = str(tab or "").strip()
        if target in ("delivery", "scout"):
            # One tab, never cleared for a new job, and its questions are
            # his: none stands in the person's queue to settle.
            tab, quote = (pool[0]["tab"] if pool else ""), ""
        named = self._delegate_entry(pool, tab) if tab else None
        reopen = ""
        if (tab and named is None and target == "mission"
                and len(pool) < chief.MAX_LEAD_AGENTS):
            reopen = self._lead_face_named(tab)
        if tab and named is None and not reopen:
            return no(CHIEF_NO_TAB_REFUSAL.format(who=who, tab=tab))
        kept_note = ""
        if (named is not None and target == "mission" and not named_job
                and ids and not replaces and not quote):
            held = {c for c, g in self._grants().items()
                    if g["tab"] == named["tab"]}
            held |= set(self._lead_coordinated(named["tab"]))
            if not held.intersection(ids):
                kept_note = (f". {named['label']} kept its conversation; if "
                             "this was a new job, say so with new_job")
        answered = None
        if quote:
            here = {p["session_id"] for p in pool}
            asks = [a for a in self._chief_state().get("open_asks") or []
                    if a.get("source") == "delegate"
                    and str(a.get("target") or "mission") == target]
            shown = self._queue_shown()
            if named is not None:
                # The named tab's own question, else one whose asker is gone.
                own = [a for a in asks
                       if a.get("session_id") == named["session_id"]]
                answered = chief.match_question(own, quote, shown)
                if answered is None:
                    answered = chief.match_question(
                        [a for a in asks if a.get("gone")
                         or a.get("session_id") not in here], quote,
                        shown)
            else:
                answered = chief.match_question(asks, quote, shown)
            if answered is None:
                return no(CHIEF_NO_QUESTION_REFUSAL)
            if not tab:
                # The answer goes back to whoever asked, and to nobody else.
                owner = next((p for p in pool if p["session_id"]
                              == answered.get("session_id")), None)
                if (owner is None or answered.get("gone")
                        or self._asker_clearing(owner["tab"])):
                    return no(CHIEF_ASKER_ENDED_REFUSAL)
                tab = owner["tab"]
            elif (named is not None
                  and answered.get("session_id") == named["session_id"]
                  and self._asker_clearing(named["tab"])):
                return no(CHIEF_ASKER_ENDED_REFUSAL)
        # Room first: a hand-off that would let cards go is refused whole,
        # before anything is given, queued, cleared, opened or typed.
        if handed and target == "mission":
            full = self._permission_full(
                pool, self._delegate_entry(pool, tab) if tab else None,
                handed, board_cards, replaces)
            if full:
                return no(full)
        # One list object all the way down, so a take-back can strip a card
        # off a hand-off that has not been typed yet.
        grants_before = dict(self._grants())
        # While he answers a held question the clock and the person's press
        # wait, so one of them wins.
        answering = (answered or {}).get("id") \
            if chief.held(answered, time.time()) else ""
        if answering:
            self._queue_settling().add(answering)
        try:
            with self._delegate_carrying(handed):
                ok, detail = await self._delegate_hand(
                    session_id, target, text, pool, tab, message, replaces,
                    cards=handed, new_job=named_job, reopen=reopen)
            if not ok:
                return no(detail)
            # An older hand-off still waiting for another tab must not take a card
            # back from the one this gives it to.
            addressed = self._delegate_entry(pool, tab) if tab else None
            self._permission_unlist(
                handed or (), keep=handed,
                skip_tab=addressed["tab"]
                if addressed and target == "mission" else "")
            if ids is not None:
                detail += self._permission_told(
                    ids, board_cards, message, switched_off,
                    grants_before, named["tab"] if named else "")
            detail += kept_note + taken_note
            if answered is not None:
                if self._chief_ask_settle(ask_id=answered.get("id", "")):
                    if answering:
                        self._queue_note_settled(answered, message)
                    else:
                        self._queue_count_withdrawn("chief_answered")
            elif named is not None:
                still = [f"\u201c{chief._clip(a.get('question'), 80)}\u201d"
                         + (" (with you until "
                            f"{chief.clock_words(a['held_until'])}, then the "
                            "person gets it)"
                            if chief.held(a, time.time()) else "")
                         for a in self._chief_state().get("open_asks") or []
                         if a.get("source") == "delegate"
                         and a.get("session_id") == named["session_id"]]
                if still:
                    detail += (". Still open from " + named["label"] + ": "
                               + "; ".join(still))
            return True, detail
        finally:
            if answering:
                self._queue_settling().discard(answering)
                self._queue_holds_check(time.time())

    async def _delegate_hand(self, session_id: str, target: str, text: str,
                             pool: list, tab: str, message: str = "",
                             replaces: bool = False, cards=None,
                             new_job: bool = False,
                             reopen: str = "") -> tuple:
        """`chief_delegate`'s delivery: the named tab, else a free one, else
        one more, else the shortest line. `replaces` takes the named tab's
        waiting hand-offs back first (`_delegate_replace`); `new_job` sends it
        through the tab's line to a fresh conversation; `reopen` is the face
        of a named Lead that closed."""
        if self._quiet_hold() and pool and not reopen and not replaces:
            # Held in the tab's line until the end: no `/clear`, no typing.
            waiting = self._chief_state().setdefault("queued", {})
            entry = (self._delegate_entry(pool, tab) if tab else
                     min(pool, key=lambda p: len(waiting.get(p["tab"]) or [])))
            ok, detail = self._delegate_queue(
                session_id, target, entry["tab"], text, entry["label"],
                tied=bool(tab), cards=cards,
                new_job=target == "mission" and (new_job or not tab))
            if not ok:
                return False, detail
            return self._with_states(target, (
                True, f"{chief.who_of(target, entry['label'])} reads it once "
                      "quiet time is over"))
        who = chief.who_of(target)
        if reopen:
            ok, new_tab = await self._lead_reopen(pool, reopen)
            if not ok:
                return False, f"{CHIEF_NO_MISSION_REFUSAL}: {new_tab}"
            rested = self._chief_state().setdefault("rested", {})
            report = rested.pop(reopen, "")
            self._delegate_later(
                session_id, target, new_tab, "", text, fresh=True,
                cards=cards,
                handover="" if new_job
                else lead_fresh.handover_text([], report),
                job=self._lead_job("opened", "none", True, new_tab)
                if new_job else None)
            return self._with_states(target, (
                True, (f"{reopen} had closed, so Dark Army opened it again; "
                       "the work goes to it as soon as it is up")))
        if tab:
            entry = self._delegate_entry(pool, tab)
            tab = entry["tab"]
            if replaces:
                return self._with_states(target, await self._delegate_replace(
                    session_id, target, entry, text, message, cards=cards))
            if new_job:
                where = chief.who_of(target, entry["label"])
                if not (self._delegate_free(entry, addressed=True)
                        and not self._delegate_has_history(
                            entry["session_id"])):
                    ready = self._delegate_free(entry, addressed=True)
                    ok, detail = self._delegate_queue(
                        session_id, target, tab, text, entry["label"],
                        cards=cards, new_job=True)
                    if not ok:
                        return False, detail
                    return self._with_states(target, (
                        True, (f"{where} starts a fresh conversation for it; "
                               "its cards stay with it"
                               + ("" if ready else
                                  " (once it finishes what it is doing)"))))
                stamp = self._permission_stamp(tab)
                ok, detail = await self._delegate_send(
                    session_id, entry["session_id"], target, text,
                    entry["label"], kind="handoff", cards=cards,
                    job=self._lead_job("fresh", "none", True, tab))
                if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
                    return self._with_states(target, self._delegate_queue(
                        session_id, target, tab, text, entry["label"],
                        cards=self._permission_since(cards, tab, stamp),
                        new_job=True))
                if not ok:
                    return False, f"{who} could not be reached: {detail}"
                return self._with_states(target, (
                    True, chief.handed_words(where, detail)))
            if not self._delegate_free(entry, addressed=True):
                queued = self._delegate_queue(session_id, target, tab, text,
                                              entry["label"], cards=cards)
                return self._with_states(target, queued)
            stamp = self._permission_stamp(tab)
            ok, detail = await self._delegate_send(
                session_id, entry["session_id"], target, text, entry["label"],
                kind="handoff", cards=cards)
            if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
                return self._with_states(target, self._delegate_queue(
                    session_id, target, tab, text, entry["label"],
                    cards=self._permission_since(cards, tab, stamp)))
            if not ok:
                return False, f"{who} could not be reached: {detail}"
            return self._with_states(target, (True, chief.handed_words(
                chief.who_of(target, entry["label"]), detail)))
        from .daemon_board import MAX_SUPPORT_TABS
        cap = (chief.MAX_LEAD_AGENTS if target == "mission"
               else 1 if target in ("delivery", "scout") else MAX_SUPPORT_TABS)
        # Only a Lead with room for the whole list; `len(pool)` still says
        # whether another may be opened.
        able = self._permission_able(pool, cards) \
            if target == "mission" else pool
        entry = self._delegate_pick(able, len(pool) < cap)
        if entry is not None:
            return self._with_states(target, await self._delegate_hand_free(
                session_id, target, entry, text, cards=cards))
        # Nothing free: open one more while there is room.
        if len(pool) >= cap:
            return self._with_states(target, self._delegate_join_shortest(
                session_id, target, able or pool, text, cards=cards))
        if target == "mission" and not any(p["tab"] == "main" for p in pool):
            ok, detail = await self.open_mission()
            new_tab = "main"
        elif target == "mission":
            ok, detail = await self.open_mission_tab()
            new_tab = str(detail or "")
        elif target == "delivery":
            ok, detail = await self.open_mission_tab(delivery=True)
            new_tab = str(detail or "")
        elif target == "scout":
            ok, detail = await self.open_mission_tab(scout=True)
            new_tab = str(detail or "")
        else:
            ok, detail = await self.open_mission_tab(support=True,
                                                     another=bool(pool))
            new_tab = str(detail or "")
        if not ok:
            # No new tab after all: one of those kept for last takes it.
            entry = self._delegate_pick(pool)
            if entry is not None:
                return self._with_states(
                    target, await self._delegate_hand_free(
                        session_id, target, entry, text, cards=cards,
                        why="no_room"))
            refusal = (CHIEF_NO_MISSION_REFUSAL if target == "mission"
                       else CHIEF_NO_SCOUT_REFUSAL if target == "scout"
                       else CHIEF_NO_DELIVERY_REFUSAL if target == "delivery"
                       else CHIEF_NO_SUPPORT_REFUSAL)
            return False, f"{refusal}: {detail}"
        self._delegate_later(
            session_id, target, new_tab, "", text, fresh=True, cards=cards,
            job=self._lead_job("opened", "none", False, new_tab)
            if target == "mission" else None)
        return self._with_states(target, (
            True, (f"every {who} tab was busy, so Dark Army opened a new "
                   "one; the work goes to it as soon as it is up")))

    def _delegate_join_shortest(self, session_id: str, target: str,
                                pool: list, text: str, cards=None) -> tuple:
        """Every tab busy and no room for another: the hand-off joins the
        shortest line, untied, so the first Lead to come free takes it
        (`_delegate_rebalance`). This used to be a refusal ("all 4 busy"),
        which left the work in Bob's memory. The line still has its cap: when
        even the shortest is full, it is refused."""
        state = self._chief_state()
        queued = state.setdefault("queued", {})
        if not pool:
            return False, CHIEF_ALL_BUSY_REFUSAL.format(
                n=0, who=chief.who_of(target))
        entry = min(pool, key=lambda p: (len(queued.get(p["tab"]) or []),
                                         pool.index(p)))
        ok, detail = self._delegate_queue(session_id, target, entry["tab"],
                                          text, entry["label"], tied=False,
                                          cards=cards,
                                          new_job=target == "mission")
        if not ok:
            return False, detail
        return True, (f"every {chief.who_of(target)} tab is busy, so it joined "
                      f"the shortest line, {entry['label']}'s; whichever Lead "
                      f"is free first takes it ({detail})")

    async def _handle_chief_delegate_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        ok, detail = await self.chief_delegate(
            session_id, str(msg.get("target") or ""), str(msg.get("message") or ""),
            tab=str(msg.get("tab") or "")[:32],
            answers_question=str(msg.get("answers_question") or "")[:600],
            replaces=msg.get("replaces") is True,
            # Missing stays missing: `None` is an older tool list, `[]` none.
            # A list of the wrong shape is refused, never read as missing.
            cards=msg.get("cards"), takes_back=msg.get("takes_back"),
            new_job=msg.get("new_job")
            if isinstance(msg.get("new_job"), bool) else None)
        return {"ok": ok, "detail": detail}

    # --- a card a Lead Agents tab coordinates ------------------------------

    def _coordinates(self, tab: str) -> bool:
        """Whether this Lead Agents tab is coordinating a card: it is kept
        out of Bob's untargeted hand-offs, which would `/clear` the
        conversation that knows the card. A question routed to the tab and
        not yet settled counts too."""
        return bool(self._lead_routes_with(tab)) or any(
            r.get("tab") == tab for r in
            self._chief_state().setdefault("coordinating", {}).values())

    def _limit_held(self, card_id: str) -> bool:
        """Whether the card as the board holds it is held by the limit on
        tests alone. Read before a press, which clears a red check."""
        return any(isinstance(c, dict) and str(c.get("id")) == card_id
                   and merges.limits_only(c)
                   for c in (getattr(self, "_board_state", None) or {}
                             ).get("cards") or ())

    def _chief_coordinate(self, session_id: str, card_id: str,
                          held: bool = False) -> None:
        """A Lead Agents tab carrying Bob's hand-off pressed something on
        `card_id`: from now on it coordinates that card, and the card's
        milestones — a question, a parked question, a plan attached, a stop,
        a finish, a merge or a merge turned down — go to that tab
        (`_coordination_pass`), not to Bob. The record starts from the card
        as it is now, so nothing already past is handed over."""
        if not session_id or not card_id:
            return
        entry = next((p for p in self._delegate_pool("mission")
                      if p["session_id"] == session_id), None)
        if entry is None:
            return
        state = self._chief_state()
        coord = state.setdefault("coordinating", {})
        card = next((c for c in (getattr(self, "_board_state", None) or {}
                                 ).get("cards") or ()
                     if isinstance(c, dict) and str(c.get("id")) == card_id), {})
        handoff = (state["delegations"].get(session_id)
                   or state.setdefault("handed", {}).get(session_id) or {})
        old = coord.get(card_id) or {}
        # With no record, this press on a card held by the limit alone is the
        # one resend.
        sent = (old.get("limits_sent", 0) if old
                else int(held or bool(card) and merges.limits_only(card)))
        coord[card_id] = {
            "tab": entry["tab"], "label": entry["label"], "at": time.time(),
            "terminal": self._delegate_tab_handle(entry["tab"]),
            "brief": str(handoff.get("text") or old.get("brief") or ""),
            "column": str(card.get("column_name") or old.get("column") or ""),
            "unplanned": chief.needs_plan(card) if card else bool(
                old.get("unplanned")),
            "d_sig": old.get(
                "d_sig", str(card.get("decision_question") or "")),
            "stop_sig": self._card_stop_sig(card),
            "merge_sig": self._card_merge_sig(card),
            "limits_sent": sent,
        }
        if len(coord) > chief.MAX_COORDINATED * chief.MAX_LEAD_AGENTS:
            oldest = min(coord, key=lambda k: float(coord[k].get("at") or 0))
            coord.pop(oldest, None)
        self._chief_save_lines()

    def _coordinates_card(self, session_id: str, card_id: str) -> bool:
        """Whether this session's tab is the one coordinating `card_id`."""
        rec = self._chief_state().setdefault("coordinating", {}).get(card_id)
        if not rec or not session_id:
            return False
        return any(p["session_id"] == session_id and p["tab"] == rec.get("tab")
                   for p in self._delegate_pool("mission"))

    def _compose_card_leads(self) -> dict:
        """`{card id: name}` for the board's `lead_label`: the name the pool
        gives, today, to the open Lead tab each coordination record points
        at; the record's stored `label` is never used. Loop only."""
        try:
            leads = {}
            for cid, _rec, entry in self._open_coordinations():
                label = str(entry.get("label") or "")[:40]
                if label:
                    leads[cid] = label
            return leads
        except Exception:
            logger.debug("could not compose the cards' Leads", exc_info=True)
            return {}

    def _compose_leads_told(self) -> dict:
        """`{card id: merge_sig}`: what each card's open Lead tab was last
        told of its merge. Loop only."""
        try:
            return {cid: str(rec.get("merge_sig") or "")
                    for cid, rec, _entry in self._open_coordinations()}
        except Exception:
            logger.debug("could not compose what the Leads were told",
                         exc_info=True)
            return {}

    def _open_coordinations(self) -> list:
        """`[(card id, record, pool entry)]` for every coordination record
        whose Lead tab is still open. A record past its 48 hours, for a tab
        that is gone, or whose terminal is no longer the tab's gives nothing,
        and no record is changed (`_coordination_pass` only runs while the
        Chief Agent is alive, so this checks for itself). Loop only: the pool
        reads `mission_snapshot`, which may update the Lead Agents record."""
        records = self._chief_state().get("coordinating") or {}
        if not records:
            return []
        pool = {p["tab"]: p for p in self._delegate_pool("mission")}
        now = time.time()
        out = []
        for cid, rec in records.items():
            if now - float(rec.get("at") or 0) > chief.COORDINATE_TTL_SECONDS:
                continue
            entry = pool.get(rec.get("tab"))
            if entry is None:
                continue
            here = self._delegate_tab_handle(rec["tab"])
            if here and rec.get("terminal") and here != rec["terminal"]:
                continue
            out.append((cid, rec, entry))
        return out

    def _chief_forget_stops(self) -> None:
        """A stop that left its card is forgotten by whoever was told of it,
        so the next one, even alike, is told again. Loop, after a publish,
        whether or not the Chief Agent is alive."""
        board = getattr(self, "_board_state", None)
        if (not isinstance(board, dict) or "cards" not in board
                or board.get("available") is False):
            return
        marks = {str(c.get("id")): str(c.get("merge_stop_mark") or "")
                 for c in board.get("cards") or () if isinstance(c, dict)}
        state = self._chief_state()
        changed = False
        for cid, rec in (state.get("coordinating") or {}).items():
            sig = str(rec.get("merge_sig") or "")
            if board_queue.stop_mark_kind(sig) and marks.get(cid) != sig:
                rec["merge_sig"] = ""
                changed = True
        told = state.get("stops_told") or {}
        kept = {c: m for c, m in told.items() if marks.get(c) == m}
        if kept != told:
            state["stops_told"] = kept
            changed = True
        if changed:
            self._chief_save_lines()

    def _wake_note(self, session_id: str, card_id: str) -> str:
        """`chief.WAKE_NOTE` where Dark Army can keep it: this tab
        coordinates the card and the Chief Agent is alive (the milestones
        travel only then). `""` otherwise."""
        if (self._chief_session_id()
                and self._coordinates_card(session_id, card_id)):
            return chief.WAKE_NOTE
        return ""

    def _chief_review_stopped(self, card_id: str) -> None:
        """A new STOP verdict was recorded. It reads like the last one on the
        card, so the record forgets that one and the tab is told again."""
        rec = self._chief_state().setdefault("coordinating", {}).get(card_id)
        if rec and rec.get("merge_sig") in ("stop", "approved"):
            rec["merge_sig"] = ""
            self._chief_save_lines()

    @staticmethod
    def _card_stop_sig(card: dict) -> str:
        """What says a card's run stopped without finishing, `""` for
        nothing."""
        column = str(card.get("column_name") or "")
        parts = []
        # A card Dark Army will start again by itself has not stopped.
        prep = card.get("worktree_prepare")
        waits = (card.get("queue_state") == "queued"
                 or (isinstance(prep, dict) and prep.get("state") == "running"))
        if (column == "in_progress" and card.get("link_state") == "ended"
                and not waits):
            parts.append("ended")
        error = str(card.get("dispatch_error") or "")
        if error and column != "done":
            parts.append(error[:200])
        return "|".join(parts)

    @staticmethod
    def _card_merge_sig(card: dict) -> str:
        """`merged`, the published mark of a stopped merge, `approved` for a
        STOP on the test limits alone the person said yes to, or `""`. A bare
        stored row carries no `needs_you` and no mark: its merge state or
        `stop` speaks for it."""
        merge = str(card.get("merge_state") or "")
        if merge == "merged":
            return merge
        if card.get("merge_stop_mark"):
            return str(card["merge_stop_mark"])
        if "needs_you" not in card:
            if merge in ("conflict", "checks_failed", "blocked"):
                return merge
            if merges.stopped(card):
                return "stop"
        return ("approved" if card.get("review_verdict") == "stop"
                and not merges.stopped(card) else "")

    def _coordination_pass(self, state: dict, wait: dict, now: float,
                           bob: str) -> tuple:
        """Hand each coordinated card's new milestone to its Lead Agents
        tab. `(lines for Bob, {session_id: wait mark})`: the second is the
        card sessions whose question went to the tab, so Bob's diff does not
        also call them NEEDS YOU. A tab that is gone hands nothing, and the
        question stays Bob's. A record's marks are written only once the
        tab's line took the milestone, so a full line loses nothing."""
        coord = state.setdefault("coordinating", {})
        board_state = getattr(self, "_board_state", None)
        # Before the board has been read, or while it cannot be, no card is
        # "gone".
        if (not coord or not board_state or "cards" not in board_state
                or board_state.get("available") is False):
            return [], {}
        cards = {str(c.get("id")): c for c in board_state.get("cards") or ()
                 if isinstance(c, dict)}
        pool = {p["tab"]: p for p in self._delegate_pool("mission")}
        lines: list = []
        routed: dict = {}

        def kept():
            return {c: {k: v for k, v in r.items() if k != "stop_seen"}
                    for c, r in coord.items()}

        before = kept()
        for cid, rec in list(coord.items()):
            card = cards.get(cid)
            if (card is None or now - float(rec.get("at") or 0)
                    > chief.COORDINATE_TTL_SECONDS):
                coord.pop(cid, None)
                continue
            merge_sig = self._card_merge_sig(card)
            reviewing = bool(card.get("review_running")
                             or card.get("review_merge_running"))
            if (merge_sig in ("", "stop") and reviewing
                    and merges.stopped(card)
                    and rec.get("merge_sig") == "approved"):
                # The next review commits on the branch: no new stop.
                merge_sig = "approved"
            if merge_sig == "merged" and rec.get("merge_sig") == "merged":
                coord.pop(cid, None)
                continue
            entry = pool.get(rec.get("tab"))
            if entry is None or not entry["session_id"]:
                continue
            # A record is its terminal's: a tab closed and opened again
            # inherits nothing.
            here = self._delegate_tab_handle(rec["tab"])
            if here and rec.get("terminal") and here != rec["terminal"]:
                coord.pop(cid, None)
                continue
            title = str(card.get("title") or "")
            column = str(card.get("column_name") or "")
            sid = str(card.get("session_id") or "")
            kind, ask = "", ""
            marks: dict = {}
            # Its question is already on its way (`lead_route.py`).
            routed_card = any(r.card_id == cid
                              for r in self._lead_routes.values())
            if merge_sig == "merged":
                kind = "merged"
                marks["merge_sig"] = merge_sig
            dq = str(card.get("decision_question") or "")
            # Only a parked question its agent marked routine is a Lead's;
            # every other one is the person's, and the Chief Agent's own diff
            # says it waits on them.
            if (not kind and not routed_card and dq != rec.get("d_sig")
                    and not self._lead_decision_reason(card)):
                kind, ask = "decision", dq
                if sid and sid in wait:
                    routed[sid] = wait[sid]
            if not routed_card:
                marks["d_sig"] = dq
            if (not kind and merge_sig not in ("", "approved")
                    and merge_sig != rec.get("merge_sig")):
                if merges.limits_only(card):
                    # No question for the person: sent on once, then it stands.
                    sent = rec.get("limits_sent", 0)
                    kind = "limits_stopped"
                    ask = (chief.LIMITS_LAST_STEP if sent
                           else chief.LIMITS_AGAIN_STEP)
                    marks["limits_sent"] = sent + 1
                else:
                    kind = "merge_stopped"
                    ask = (chief.merge_stop_words(
                               board_queue.stop_mark_kind(merge_sig)
                               or merge_sig,
                               str(card.get("merge_unjudged") or ""))
                           or merges.stop_words(card))
                marks["merge_sig"] = merge_sig
            elif not merge_sig:
                marks["merge_sig"] = ""
            stop_sig = self._card_stop_sig(card)
            if not stop_sig or stop_sig == rec.get("stop_sig"):
                rec.pop("stop_seen", None)
                marks["stop_sig"] = stop_sig
            else:
                seen = rec.get("stop_seen")
                if not seen or seen[0] != stop_sig:
                    rec["stop_seen"] = (stop_sig, now)
                elif not kind and now - seen[1] >= chief.STOP_SETTLE_SECONDS:
                    kind = "stopped"
                    marks["stop_sig"] = stop_sig
            unplanned = chief.needs_plan(card)
            planned = (rec.get("unplanned") and not unplanned
                       and column in ("prep", "backlog"))
            if not kind and planned:
                kind = "planned"
            if not planned or kind == "planned":
                marks["unplanned"] = unplanned
            # A STOPped card is never "press now", then or later, except one
            # stopped on the test limits alone once the person approved them:
            # its Lead is told once, though the card was in Done before. A running
            # goal's finished card is Dark Army's own to merge, and one with a
            # hand check open waits for the person: its column stays unmarked
            # for when the goal lets go of it or the check is settled.
            stop = merges.stopped(card)
            lifted = (merge_sig == "approved" and not reviewing
                      and rec.get("merge_sig") != "approved")
            not_yet = (column == "done" and not stop
                       and bool(card.get("goal_merging")
                                or str(card.get("manual_steps") or "").strip()))
            finished = (column == "done"
                        and (rec.get("column") != "done" or lifted)
                        and not str(card.get("merge_state") or "")
                        and not stop and not not_yet)
            if not kind and finished:
                kind = "finished"
            # The person's Do next holds only while the card still waits for
            # its press.
            if rec.get("merge_first") and (
                    column != "done" or stop or card.get("merge_state")
                    or card.get("review_merge_running")
                    or self._merge_pressed(cid)):
                marks["merge_first"] = ""
            if (not kind and rec.get("merge_first") and not not_yet
                    and "merge_first" not in marks
                    and not self._merge_under_way(cid)):
                # The person's Do next, handed on once.
                kind = "merge_first"
                why = (getattr(self, "_merge_hold_reasons", None) or {}).get(cid)
                ask = (f"it was held because it {why}" if why
                       else "no reason was given")
                marks["merge_first"] = ""
            if (not finished or kind == "finished") and not not_yet:
                marks["column"] = column
            if lifted and kind == "finished":
                marks["merge_sig"] = merge_sig
            if not kind:
                rec.update(marks)
                continue
            text = chief.coordination_text(kind, title, cid, ask,
                                           rec.get("brief", ""))
            ok, _ = self._delegate_queue(bob, "mission", rec["tab"], text,
                                         entry["label"], kind="milestone",
                                         card=cid)
            if not ok:
                routed.pop(sid, None)
                continue
            rec.update(marks)
            if kind == "stopped":
                rec.pop("stop_seen", None)
            rec["at"] = now
            if kind not in chief.SILENT_COORDINATION_KINDS:
                lines.append(chief.coordination_line(kind, title,
                                                     entry["label"]))
            if kind == "merged":
                coord.pop(cid, None)
            try:
                self.track_event("lead_coordination_routed", {"kind": kind})
            except Exception:
                logger.debug("could not count a coordination", exc_info=True)
        if kept() != before:
            self._chief_save_lines()
        return lines, routed

    def _deploy_ask_pass(self, state: dict, now: float, bob: str) -> None:
        """Hand a Deploy's waiting question to the Lead Agents tab that
        pressed it, once per question. A tab that is gone, or is on another
        terminal, gets nothing: the question stays the person's."""
        with self._review_lock:
            runs = [dict(r) for r in self._review_runs
                    if r.get("pressed_by") == "lead" and review_run.asking(r)]
        if not runs:
            return
        pool = {p["tab"]: p for p in self._delegate_pool("mission")}
        for rec in runs:
            words = str(review_run.ci_line(rec).get("words") or "")
            digest = hashlib.sha256(words.encode("utf-8")).hexdigest()[:16]
            tab = str(rec.get("pressed_tab") or "")
            entry = pool.get(tab)
            terminal = str(rec.get("pressed_terminal") or "")
            if (rec.get("told_lead") == digest or entry is None
                    or not entry["session_id"] or not terminal
                    or self._delegate_tab_handle(tab) != terminal):
                continue
            text = chief.deploy_ask_text(
                str(rec.get("project") or ""), str(rec.get("root") or ""),
                str(rec.get("id") or ""), words)
            ok, _ = self._delegate_queue(bob, "mission", tab, text,
                                         entry["label"], kind="milestone")
            if ok and self._review_set(rec["id"], told_lead=digest):
                asyncio.get_running_loop().run_in_executor(
                    None, self._review_save)

    # --- the briefing ----------------------------------------------------

    def _chief_mark_told(self, state: dict, sid: str, digest: str,
                         save: bool = True) -> None:
        """A question is told to the Chief Agent for good (per tab, per
        question): appended, the tab moved to the newest place, clipped per
        tab and across tabs."""
        if not sid or not digest:
            return
        told = state.setdefault("told", {})
        seen = [d for d in told.pop(sid, []) if d != digest]
        seen.append(digest)
        told[sid] = seen[-chief.MAX_TOLD_PER_TAB:]
        while len(told) > chief.MAX_DELIVERED_ASKS:
            told.pop(next(iter(told)))
        if save:
            self._chief_save_lines()

    @staticmethod
    def _chief_is_told(state: dict, sid: str, digest: str) -> bool:
        """The Chief Agent already has this question from this tab, or it is
        gathered for his next briefing."""
        return bool(digest) and (
            digest in (state.get("told") or {}).get(sid, ())
            or (state.get("delivered") or {}).get(sid) == digest
            or (state.get("carrying") or {}).get(sid) == digest)

    def _chief_repeat_dropped(self, kind: str) -> None:
        """Count one question, answer or background check-in held out of a
        briefing (`kind`: question / answer / tick)."""
        try:
            self.track_event("chief_repeat_dropped", {"kind": kind})
        except Exception:
            logger.debug("could not count a held-back repeat", exc_info=True)

    def _chief_row(self, sid: str) -> tuple:
        """`(row, bucket)` for `sid` on the agents snapshot."""
        snap = getattr(self, "_agents_snapshot_cache", None) or {}
        for bucket in ("running", "waiting", "sleeping", "finished", "abandoned"):
            for row in snap.get(bucket) or ():
                if isinstance(row, dict) and row.get("session_id") == sid:
                    return row, bucket
        return None, ""

    def _mission_session_ids(self) -> set:
        snap = self.mission_snapshot() or {}
        out = {str(snap.get("session_id") or "")}
        out.update(str(t.get("session_id") or "") for t in snap.get("tabs") or [])
        out.discard("")
        return out

    # --- sessions that sit idle while work waits (21 Dec 2026) -------------
    #
    # Two briefing lines inside the seventh place, not an eighth: they type
    # into no session, start, move, close and free nothing, and deliver only
    # through `_chief_deliver` (`docs/chief-agent.md`, *Idle Leads*, *Held
    # run places*).

    def _board_cards(self) -> list:
        return [c for c in (getattr(self, "_board_state", None) or {}
                            ).get("cards") or () if isinstance(c, dict)]

    def _lead_idle(self, entry: dict, wait: dict) -> bool:
        """A Lead Agents tab whose turn is over with nothing waiting for it:
        no question, no pending clear, no queued message, no hand-off of
        Bob's, and no card it looks after whose session waits on a person."""
        sid = str(entry.get("session_id") or "")
        tab = str(entry.get("tab") or "")
        if not sid or not self._delegate_ready(sid, addressed=True):
            return False
        state = self._chief_state()
        if (tab in state["pending"]
                or tab in state.setdefault("taking", set())
                or state.setdefault("queued", {}).get(tab)
                or sid in state["delegations"]):
            return False
        cards = {str(c.get("id")): c for c in self._board_cards()}
        for card_id, rec in state.setdefault("coordinating", {}).items():
            if rec.get("tab") != tab:
                continue
            if str((cards.get(card_id) or {}).get("session_id") or "") in wait:
                return False
        return True

    @staticmethod
    def _forget_idle_offer(state: dict) -> None:
        """Take back an undelivered `\u23f8` line and re-arm the tabs it
        named; no other line is touched."""
        offer = state.pop("idle_offer", None) or {}
        state["lines"] = [
            line for line in state["lines"]
            if not str(line).startswith(chief.IDLE_LEAD_MARK)]
        for tab in offer.get("tabs") or ():
            spell = (state.get("idle_leads") or {}).get(tab)
            if spell:
                spell["told"] = False

    def _idle_lead_pass(self, state: dict, wait: dict, now: float) -> list:
        """The `\u23f8 Idle Leads` line, once per idle stretch, when Prep ideas
        wait unplanned in an open project and no open project's queue is
        full; an undelivered line that no longer holds is taken back. Memory
        only; never types into a Lead."""
        try:
            board_cards = self._board_cards()
            # The published list: composing it here would block the loop.
            projects = (getattr(self, "_board_state", None) or {}
                        ).get("projects") or []
            cards = chief.in_open_projects(board_cards, projects)
            full = chief.queue_full(board_cards, projects,
                                    MAX_QUEUED_PER_PROJECT)
            skip = (set(state.get("coordinating", {}))
                    | self._cancelled_card_ids())
            waiting = any(str(line).startswith(chief.IDLE_LEAD_MARK)
                          for line in state["lines"])
            if not waiting:
                # Delivered or dropped: nothing left to take back.
                state.pop("idle_offer", None)
            elif state.get("idle_offer"):
                still = {row[0] for row in chief.unplanned_prep(
                    cards, skip_ids=skip, limit=len(cards))}
                if full or not still.issuperset(state["idle_offer"]["cards"]):
                    self._forget_idle_offer(state)
            now_map = {}
            for entry in self._delegate_pool("mission"):
                if not self._lead_idle(entry, wait):
                    continue
                row = self._session_states.get(entry["session_id"]) or {}
                quiet = self._seconds_since_event(row)
                hint = now - quiet if quiet and quiet > 0 else 0.0
                now_map[entry["tab"]] = (entry["label"], hint)
            spells, due = chief.due_spells(
                state.get("idle_leads") or {}, now_map, now,
                chief.IDLE_LEAD_SECONDS)
            state["idle_leads"] = spells
            # A full queue: no suggestion, and no stretch is used up.
            if full:
                return []
            prep = chief.unplanned_prep(cards, skip_ids=skip)
            queued = chief.queued_count(cards)
            line = chief.idle_lead_line(due, prep, queued)
            if not line:
                return []
            for key, _, _ in due:
                spells[key]["told"] = True
            offer = state.setdefault("idle_offer", {"tabs": [], "cards": []})
            offer["tabs"] += [key for key, _, _ in due]
            offer["cards"] += [row[0] for row in prep]
            try:
                self.track_event("lead_idle_noted", {
                    "leads": len(due), "cards": len(prep),
                    "queue_full": queued > 0})
            except Exception:
                logger.debug("could not count an idle-Lead line", exc_info=True)
            return [line]
        except Exception:
            logger.debug("the idle-Lead pass failed", exc_info=True)
            return []

    def _held_slot_reason(self, card: dict, bob: str) -> tuple:
        """`(reason, seconds quiet)` when `card` holds a run place with no
        live work, else `("", 0.0)`. `question`: a question is open and the
        row is not under Needs you, timed from the ask. `idle`: the run's turn is over
        (bucket `sleeping`, not parked). `stalled`: mid-turn with no helper,
        no park and no event for `chief.HELD_STALL_SECONDS`. A session
        waiting on the person, a parked turn, an answer not yet arrived
        (kept, or under Needs you) and a card with no session row
        (the Grok and Codex registers) are never held."""
        none = ("", 0.0)
        sid = str(card.get("session_id") or "")
        if (str(card.get("column_name") or "") != "in_progress"
                or card.get("work_active") is not True
                or decision_delivery.waiting(card)
                or card.get("answer_unsent")
                or not sid or sid == bob
                or sid in self._mission_session_ids()):
            return none
        row = self._session_states.get(sid)
        if (not isinstance(row, dict) or row.get("turn_parked_at")
                or row.get("with_who")):
            return none
        quiet = self._seconds_since_event(row)
        if quiet is None:
            return none
        bucket = self._reconciled_categories().get(sid)
        if bucket != "waiting" and self._question_open(sid):
            asked_at = row.get("ask_at")
            return "question", (max(0.0, time.time() - asked_at)
                                if asked_at else quiet)
        if bucket == "sleeping":
            return "idle", quiet
        if (bucket != "waiting"
                and row.get("state") in board_queue.MID_TURN_STATES
                and not row.get("subagents")
                and not row.get("async_park_at")
                and quiet >= chief.HELD_STALL_SECONDS):
            return "stalled", quiet
        return none

    def _held_slot_pass(self, state: dict, now: float, bob: str) -> list:
        """The `\u23cf Run places held` line, once per card and session
        stretch. Memory only; frees, moves and closes nothing."""
        try:
            cards = self._board_cards()
            now_map: dict = {}
            info: dict = {}
            for card in cards:
                reason, quiet = self._held_slot_reason(card, bob)
                if not reason:
                    continue
                key = f"{card.get('id')}:{card.get('session_id')}"
                now_map[key] = (str(card.get("id") or ""), now - quiet)
                info[key] = (card, reason)
            spells, due = chief.due_spells(
                state.get("held_slots") or {}, now_map, now,
                chief.HELD_SLOT_SECONDS)
            state["held_slots"] = spells
            if not due:
                return []
            pool = {}
            try:
                pool = {p["tab"]: p["label"]
                        for p in self._delegate_pool("mission")}
            except Exception:
                logger.debug("no Lead pool for a held line", exc_info=True)
            details: dict = {}
            for key, _, _ in due:
                card, reason = info[key]
                rec = state.get("coordinating", {}).get(str(card.get("id")))
                lead = ""
                if rec:
                    lead = str(pool.get(rec.get("tab")) or rec.get("label") or "")
                details[key] = {
                    "title": card.get("title"), "project": card.get("project"),
                    "card_id": str(card.get("id") or ""),
                    "who": self._identities.peek(str(card.get("session_id"))),
                    "reason": reason,
                    "queued": chief.queued_count(cards, card.get("project")),
                    "limit": card.get("parallel_limit"), "lead": lead}
            line = chief.held_slot_line(due, details)
            if not line:
                return []
            for key, _, minutes in due[:chief.HELD_SLOT_CARDS]:
                spells[key]["told"] = True
                d = details[key]
                try:
                    self.track_event("run_slot_held_noted", {
                        "reason": d["reason"],
                        "minutes": 5 * (int(minutes) // 5),
                        "queued": d["queued"], "coordinated": bool(d["lead"])})
                except Exception:
                    logger.debug("could not count a held-place line",
                                 exc_info=True)
            return [line]
        except Exception:
            logger.debug("the held-place pass failed", exc_info=True)
            return []

    # --- the questions waiting on the person ---------------------------------

    def _queue_hold_risky(self) -> bool:
        """Apply and record the queue's risky marks on the open items
        (`chief.hold_risky`). The one place a mark is kept: on every save,
        on every card sweep and before the chat is served."""
        state = self._chief_state()
        return chief.hold_risky(state.get("open_asks") or [],
                                state.setdefault("risky_marks", []))

    def _queue_prune_notified(self, state: dict) -> dict:
        """Drop the keys of questions that left the queue too long ago
        (`chief.prune_notified`); returns the map kept."""
        state["notified"] = chief.prune_notified(
            state.get("notified") or {},
            {chief.queue_notify_key(a.get("source"), a.get("session_id"),
                                    a.get("question"))
             for a in state.get("open_asks") or []
             if a.get("source") in ("chief", "delegate")},
            time.time())
        return state["notified"]

    def _queue_save(self) -> None:
        """Write `chief-queue.json` after a change to the queue. The payload
        is copied on the loop and written on the executor (a write is never
        awaited inside a snapshot); where no loop runs it is written at once.
        Writes land in order; only `chief` and `delegate` items are written
        (`chief.queue_payload`)."""
        self._queue_hold_risky()
        marks = list(self._chief_state().get("risky_marks") or [])
        items = [dict(a) for a in
                 (self._chief_state().get("open_asks") or [])
                 if a.get("source") in ("chief", "delegate")]
        snoozed = dict(self._chief_state().get("snoozed") or {})
        ready_asked = list(self._chief_state().get("ready_asked") or [])
        reminded = sorted(self._chief_state().get("reminded_cards") or ())
        notified = dict(self._queue_prune_notified(self._chief_state()))
        settled = chief.today_settled(self._chief_state().get("settled"),
                                      time.time())
        pressed = chief.clean_group_presses(
            self._chief_state().get("group_presses"), time.time(),
            steering.STEER_RETENTION_SECONDS)
        path = paths.CHIEF_QUEUE_PATH
        confirm = self._chief_state().get("confirm")
        seq = self.__dict__["_queue_save_seq"] = (
            self.__dict__.get("_queue_save_seq", 0) + 1)
        lock = self.__dict__.setdefault("_queue_save_lock", threading.Lock())

        def write() -> None:
            with lock:
                if seq < self.__dict__.get("_queue_saved_seq", 0):
                    return                          # a newer one already landed
                try:
                    chief.save_queue(path, items, snoozed, ready_asked,
                                     reminded, marks, notified, settled,
                                     pressed, confirm)
                except OSError:
                    logger.warning("could not save the question queue",
                                   exc_info=True)
                    return
                self.__dict__["_queue_saved_seq"] = seq

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            write()
            self._queue_live_nudge()
            return
        fut = loop.run_in_executor(None, write)
        saves = self.__dict__.setdefault("_chief_saves", set())
        saves.add(fut)
        fut.add_done_callback(saves.discard)
        self._queue_live_nudge()

    def _queue_live_nudge(self) -> None:
        """Tell the phone's Lock Screen card when the queue's closed summary
        (`live_activity.queue_fields`) changed. A queue change calls
        `_notify_board`, never an agents push, so the card would otherwise
        wait for an unrelated session event. Push on a change, no timer.
        Loop only; never raises. With no agents snapshot yet it schedules
        the push that builds one."""
        try:
            fields = live_activity.queue_fields(self.chief_asks_snapshot())
            if fields == self.__dict__.get("_queue_live_last"):
                return
            self.__dict__["_queue_live_last"] = fields
            snapshot = getattr(self, "_agents_snapshot_cache", None)
            if snapshot is None:
                self._schedule_agents_push()
            else:
                self._push_live_activity(snapshot)
        except Exception:
            logger.debug("could not nudge the live card", exc_info=True)

    def _queue_add(self, state: dict, item: dict) -> None:
        """Put one item in the queue and count it. Only the same session
        asking the same question replaces its entry, which keeps its id and
        age. Past `chief.MAX_OPEN_ASKS` filed items the oldest leaves with a
        line for him and a count; card items are capped apart
        (`chief.MAX_QUEUE_CARDS`)."""
        # Before the item is in: once it is open its key is kept at any age,
        # and a question asked again days later would never be announced.
        self._queue_prune_notified(state)

        def key(a):
            return a.get("digest") or a.get("question")

        asks, replaced = [], False
        for a in state.setdefault("open_asks", []):
            if (item["source"] == "delegate" and a.get("source") == "delegate"
                    and a.get("session_id") == item["session_id"]
                    and key(a) == key(item)
                    and not (self._lead_route_linked(a.get("id", ""))
                             and a.get("card_id") != item.get("card_id"))):
                # A repeat neither extends nor restarts a hold.
                for name in ("id", "at", "reminded", "woke_at",
                             "held_until", "held_by"):
                    if name in a:
                        item[name] = a[name]
                replaced = True
                continue
            asks.append(a)
        asks.append(item)
        state["open_asks"] = asks
        self._queue_bound(state)
        self._queue_save()
        self._notify_board()
        self._queue_names_due()
        # A held one enters the person's queue at its release.
        if replaced or item.get("held_until"):
            return
        self._queue_count_filed(item)

    def _queue_bound(self, state: dict, spare: str = "") -> None:
        """Drop what is over the queue's bounds. A held item is neither
        counted nor dropped; `spare` (one just released) is the newest here,
        so it is never the one that leaves."""
        now = time.time()
        asks = state.get("open_asks") or []

        def linked(a):
            # An item a routed question is on stays until that route ends.
            return self._lead_route_linked(a.get("id", ""))

        filed = [a for a in asks
                 if a.get("source") != "card" and not linked(a)
                 and not self._queue_with_him(a, now)]
        filed.sort(key=lambda a: bool(spare) and a.get("id") == spare)
        cards = [a for a in asks if a.get("source") == "card"]
        keep = {id(a) for a in filed[-chief.MAX_OPEN_ASKS:]}
        keep.update(id(a) for a in cards[-chief.MAX_QUEUE_CARDS:])
        keep.update(id(a) for a in asks
                    if linked(a) or self._queue_with_him(a, now))
        state["open_asks"] = [a for a in asks if id(a) in keep]
        for a in filed[:-chief.MAX_OPEN_ASKS]:
            state.setdefault("snoozed", {}).pop(a.get("id"), None)
            self._queue_forget(state, a)
            self._chief_tell(chief.overflow_line(a.get("who", ""),
                                                 a.get("question", "")))
            self._queue_count_withdrawn("overflow")

    def _queue_count_filed(self, item: dict) -> None:
        try:
            self.track_event("queue_item_filed", {
                "source": item["source"], "lane": item["lane"],
                "parts": len(item.get("questions") or []) or 1,
                "ready": item.get("ready") or "none"})
        except Exception:
            logger.debug("could not count a queued item", exc_info=True)

    def _chief_tell(self, line: str) -> None:
        """A line about the queue for his next briefing, kept while he is
        away (`_chief_pass` gathers it)."""
        notes = self._chief_state().setdefault("held_notes", [])
        notes.append(line)
        notes[:] = chief.fold_equal(notes)
        del notes[:-MAX_HELD_NOTES]

    def _queue_count_withdrawn(self, reason: str) -> None:
        try:
            self.track_event("queue_item_withdrawn", {"reason": reason})
        except Exception:
            logger.debug("could not count a withdrawn item", exc_info=True)

    def _queue_forget(self, state: dict, item: dict) -> None:
        """A question that left unanswered may be asked again: its digest
        leaves `told`, `delivered` and `carrying`."""
        sid = item.get("session_id", "")
        digest = item.get("digest", "")
        if not sid or not digest:
            return
        told = state.setdefault("told", {})
        if sid in told:
            told[sid] = [d for d in told[sid] if d != digest]
        for name in ("delivered", "carrying"):
            if state.setdefault(name, {}).get(sid) == digest:
                state[name].pop(sid, None)
        self._chief_save_lines()

    def _chief_ask_open(self, state: dict, sid: str, target: str,
                        label: str, words: str, now: float, *,
                        lane: str = "", source: str = "delegate",
                        card_id: str = "", route_card: str = "",
                        hold_until: float = 0.0) -> str:
        """Queue one delegate's question for the person (`_queue_add`).
        `route_card` is the card the hand-off was routed for, which silences
        the alert while its route lives and never links the item. The
        lane is the daemon's reading (`chief.lane_for`): `risky` when the
        question names spending, deleting or publishing, else `blocking`.
        Kept in `chief-queue.json`. With `hold_until` it waits with the Chief
        Agent first and calls nobody until `_queue_release`."""
        parsed = chief.parse_ask(words)
        who = chief.who_of(target, label)
        item = {
            "id": secrets.token_hex(4), "session_id": sid, "target": target,
            "who": who, "question": parsed["question"],
            "about": chief.gist(words), "options": parsed["options"],
            "at": now, "lane": chief.lane_for(
                source, parsed["question"], lane, self._board_titles()),
            "source": source, "group": who, "group_label": who,
            "expires_at": 0.0, "card_id": card_id, "reminded": False,
            "digest": chief.ask_digest(words),
            "turn": chief.report_digest(words),
            "held_until": hold_until,
            "held_by": self._chief_session_id() if hold_until else ""}
        self._queue_add(state, item)
        if item["held_until"]:
            self._queue_holds_arm(now)
        else:
            self._queue_notify(state, item, now, route_card)
        return item["id"]

    # --- held with him first (`docs/chief-agent.md`) ------------------------

    def _queue_settling(self) -> set:
        """The held items he is answering right now. Memory only."""
        return self.__dict__.setdefault("_queue_settling_ids", set())

    def _queue_with_him(self, item, now: float) -> bool:
        """Whether the person neither sees nor may act on the item: its hold
        runs, or he is typing its answer (a deadline may pass meanwhile)."""
        return (chief.held(item, now)
                or (item or {}).get("id") in self._queue_settling())

    def _queue_refusal(self, item) -> str:
        """Why the person's verb on an item with him is refused."""
        return (ANSWERING_REFUSAL if item.get("id") in self._queue_settling()
                else HELD_REFUSAL)

    def _queue_ask_line(self, sid: str, target: str, words: str,
                        label: str, until: float) -> str:
        """`chief.ask_line`, remembering a held one so its release can take
        it back while it still waits to be sent. Memory only: a restart
        gathers nothing but what the baseline asks again."""
        line = chief.ask_line(target, words, label, until=until)
        if until:
            self.__dict__.setdefault("_queue_held_lines", {})[
                (sid, chief.ask_digest(words))] = line
        return line

    def _queue_drop_line(self, state: dict, item: dict) -> None:
        line = self.__dict__.get("_queue_held_lines", {}).pop(
            (item.get("session_id", ""), item.get("digest", "")), None)
        if line:
            state["lines"] = [x for x in state.get("lines") or []
                              if chief.split_times(x)[0] != line]

    def _queue_item(self, ident: str):
        return next((a for a in self._chief_state().get("open_asks") or []
                     if a.get("id") == ident), None)

    def _queue_hold_until(self, sid: str, target: str, words: str,
                          now: float, route: str = "") -> float:
        """The deadline a Lead's question waits with the Chief Agent until,
        or 0.0: the person's (never Scout's, whose own are theirs for the
        risk), one `chief.holds_question` allows, not from a hand-off made
        for a card's own question, and only while he is alive. A question
        already open keeps its own."""
        digest = chief.ask_digest(words)
        for item in self._chief_state().get("open_asks") or []:
            if (item.get("source") == "delegate"
                    and item.get("session_id") == sid
                    and item.get("digest") == digest):
                return (float(item.get("held_until") or 0.0)
                        if chief.held(item, now) else 0.0)
        # Words the queue once marked risky are theirs at once, as the queue
        # would draw them (`chief.hold_risky`).
        marks = self._chief_state().get("risky_marks") or ()
        asked = {"source": "delegate", "session_id": sid,
                 "question": chief.parse_ask(words)["question"]}
        if (route or not self._chief_session_id()
                or any(key in marks for key in chief.risk_keys(asked))
                or self._is_scout_session(sid)
                or self._question_owner(sid, words) != "person"
                or not chief.holds_question(
                    words, self._board_titles(),
                    self._merge_card_stopped(sid, words))):
            return 0.0
        return now + chief.HOLD_SECONDS

    def _queue_count_held(self, item_until: float, how: str,
                          now: float) -> None:
        try:
            self.track_event("queue_hold_ended", {
                "how": how, "seconds": chief.hold_band(
                    now - (item_until - chief.HOLD_SECONDS))})
        except Exception:
            logger.debug("could not count an ended hold", exc_info=True)

    def _queue_release(self, ident: str, how: str, now: float) -> bool:
        """The one way out of a hold: the item enters the person's queue,
        keeping its id and age, and is announced once. Looked up again at
        this moment; False when it has gone, is already out, or he is
        answering it."""
        state = self._chief_state()
        item = self._queue_item(ident)
        if (item is None or not item.get("held_until")
                or ident in self._queue_settling()):
            return False
        until = float(item["held_until"])
        item["held_until"], item["held_by"] = 0.0, ""
        self._queue_drop_line(state, item)
        self._queue_bound(state, spare=ident)
        self._queue_save()
        self._notify_board()
        self._queue_names_due()
        self._queue_count_filed(item)
        self._queue_count_held(until, how, now)
        self._queue_notify(state, item, now)
        if how != "passed_on":
            self._chief_tell(chief.now_with_person_line(
                str(item.get("who") or ""), str(item.get("question") or "")))
            self._chief_nudge()
        return True

    def _queue_hold_ends(self, state: dict, item: dict, now: float,
                         bob: str) -> str:
        """Why this hold is over, or `""`."""
        until = float(item["held_until"])
        if not chief.held(item, now):
            return "timeout"
        sid, digest = item.get("session_id", ""), item.get("digest", "")
        # Gathered for him (`carrying`) is not handed to him.
        if (now - (until - chief.HOLD_SECONDS) >= chief.HOLD_HANDED_SECONDS
                and digest not in (state.get("told") or {}).get(sid, ())
                and (state.get("delivered") or {}).get(sid) != digest):
            return "undelivered"
        if bob:
            return "chief_gone" if bob != item.get("held_by") else ""
        since = self.__dict__.setdefault("_queue_chief_gone_at", now)
        return ("chief_gone"
                if now - since >= lead_route.CHIEF_GONE_SECONDS else "")

    def _queue_holds_check(self, now: float) -> None:
        """Release every hold that is over, then wait for the next."""
        state = self._chief_state()
        flagged = [a for a in state.get("open_asks") or []
                   if a.get("held_until")]
        bob = self._chief_session_id()
        if bob or not flagged:
            self.__dict__.pop("_queue_chief_gone_at", None)
        for item in flagged:
            how = self._queue_hold_ends(state, item, now, bob)
            if how:
                self._queue_release(item.get("id", ""), how, now)
        self._queue_holds_arm(now)

    def _queue_holds_arm(self, now: float) -> None:
        """A clock of the holds' own, so a briefing pass stuck in an await
        never keeps a question. Loop; without one there is nothing to arm."""
        timer = self.__dict__.pop("_queue_hold_timer", None)
        if timer is not None:
            timer.cancel()
        due: list = []
        state = self._chief_state()
        for item in state.get("open_asks") or []:
            if (not item.get("held_until")
                    or item.get("id") in self._queue_settling()):
                continue
            until = float(item["held_until"])
            handed = until - chief.HOLD_SECONDS + chief.HOLD_HANDED_SECONDS
            # His absence sends no event: look again within its grace.
            gone = self.__dict__.get("_queue_chief_gone_at", now)
            due += [until, gone + lead_route.CHIEF_GONE_SECONDS]
            if handed > now:
                due.append(handed)
        if not due:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self.__dict__["_queue_hold_timer"] = loop.call_later(
            max(1.0, min(due) - now), self._queue_holds_fire)

    def _queue_holds_fire(self) -> None:
        try:
            self._queue_holds_check(time.time())
        except Exception:
            logger.warning("could not check the held questions",
                           exc_info=True)

    def _queue_note_settled(self, item: dict, message: str) -> None:
        """He answered a held question: counted, and listed for today."""
        now = time.time()
        state = self._chief_state()
        named = self._queue_named(item, self._card_finder())
        answer = next((ln.strip() for ln in message.splitlines()
                       if ln.strip()), "")
        state["settled"] = chief.today_settled([
            {"who": str(named.get("who") or ""),
             "question": str(named.get("question") or ""),
             "answer": answer[:200], "at": now},
            *(state.get("settled") or [])], now)
        self._queue_count_held(float(item["held_until"]), "settled", now)
        self._queue_save()
        self._notify_board()

    def chief_queue_pass_on(self, session_id: str, quote: str) -> tuple:
        """The Chief Agent passes a held question to the person, named by its
        first words. `(ok, detail)`."""
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        waiting = [a for a in self._chief_state().get("open_asks") or []
                   if a.get("held_until")]
        hit = chief.match_question(waiting, quote, self._queue_shown())
        if hit is None:
            if not waiting:
                return False, "no question is waiting with you"
            return False, ("say which by its first words; you have: " + "; "
                           .join(f"\u201c{chief._clip(a.get('question'), 80)}"
                                 "\u201d" for a in waiting))
        if not self._queue_release(hit.get("id", ""), "passed_on",
                                   time.time()):
            return False, ANSWERING_REFUSAL
        return True, "passed on"

    def chief_held_snapshot(self) -> dict:
        """What waits with him and what he settled today, for the quiet line
        (`mission.chief_held`). No session id; fixed times only."""
        state = self._chief_state()
        now = time.time()
        find = self._card_finder()
        waiting = []
        for stored in sorted((a for a in state.get("open_asks") or []
                              if self._queue_with_him(a, now)),
                             key=lambda a: float(a.get("at") or 0.0)):
            a = self._queue_named(stored, find)
            waiting.append({"id": str(a.get("id") or ""),
                            "who": str(a.get("who") or ""),
                            "question": str(a.get("question") or ""),
                            "about": str(a.get("about") or ""),
                            "at": float(a.get("at") or 0.0),
                            "until": float(a.get("held_until") or 0.0)})
        return {"waiting": waiting,
                "settled": chief.today_settled(state.get("settled"), now)}

    def _queue_notify(self, state: dict, item: dict, now: float,
                      route_card: str = "") -> str:
        """Announce one Blocking item, once per question: the Mac banner and
        the phone buzz (`alerts.queue_alert`). Returns `raised`, `muted`,
        `quiet`, `repeat` or `skipped`. The key is recorded and the write
        handed to the executor before anything is sent; the write is not
        awaited, so a crash in that moment can lose the key, and a question
        still in the file then counts as told at the next start."""
        if not chief.queue_notifies(item):
            return "skipped"
        card_id = item.get("card_id") or route_card
        # Any live route, a climbed one included: a closed one is popped.
        if card_id and (card_id in self._lead_routes
                        or (self._queue_board_card(card_id) or {}).get(
                            "decision_due")):
            return "skipped"        # the card's own path buzzes it
        sid = str(item.get("session_id") or "")
        key = chief.queue_notify_key(item.get("source"), sid,
                                     item.get("question"))
        notified = state.setdefault("notified", {})
        if key in notified:
            outcome = "repeat"
        else:
            notified[key] = now
            item["notify_key"] = key
            self._queue_save()
            # Quiet first: `is_muted` covers a quiet project too. No policy
            # yet means nobody has muted anything.
            policy = self.__dict__.get("_alert_policy")
            if sid in self._quiet_session_ids([sid]):
                outcome = "quiet"
            elif policy is not None and policy.is_muted(sid):
                outcome = "muted"
            else:
                outcome = "raised"
                try:
                    self._queue_raise(item, sid, now)
                except Exception:
                    logger.warning("could not announce a queued question",
                                   exc_info=True)
        try:
            self.track_event("queue_item_notified",
                             {"source": item["source"], "outcome": outcome})
        except Exception:
            logger.debug("could not count a queue alert", exc_info=True)
        return outcome

    def _queue_raise(self, item: dict, sid: str, now: float) -> None:
        """Deliver the item's one alert row, outside the queued agent
        alerts (`_raise_access_alert`'s shape)."""
        snapshot = getattr(self, "_agents_snapshot_cache", None) or {}
        row = next((r for rows in snapshot.values() if isinstance(rows, list)
                    for r in rows
                    if isinstance(r, dict) and r.get("session_id") == sid),
                   None)
        character = cast.character_for(
            str(row.get("nickname") or ""), sid) if row else ""
        alert = alerting.queue_alert(
            item, nickname=str(item.get("who") or ""), character=character,
            now=now, need=chief.QUEUE_NOTIFY_NEED)
        self._alerts = (getattr(self, "_alerts", []) + [alert])[-32:]
        self._deliver_batch([alert])

    def _board_titles(self) -> list:
        """The board's card titles as the snapshot holds them, for
        `chief.lane_for`."""
        return [str(c.get("title") or "") for c in self._board_cards()]

    def _chief_ask_settle(self, ask_id: str = "") -> bool:
        """Remove the entry with id `ask_id`. True when it went, and state is
        published. Only the person's answer or Dismiss, the asker's own
        withdrawal, `answers_question` or a ready item's board fact reach
        here."""
        state = self._chief_state()
        # Its answer is on the way: one taken back meanwhile is neither put
        # back nor told.
        if ask_id and ask_id in (state.get("answering") or ()):
            state.setdefault("withdrawn", set()).add(ask_id)
        before = state.get("open_asks") or []
        keep = [a for a in before if not (ask_id and a.get("id") == ask_id)]
        if len(keep) == len(before):
            return False
        for a in before:
            if a not in keep:
                state.setdefault("snoozed", {}).pop(a.get("id"), None)
                # A held one's line he has not been sent asks nothing now.
                self._queue_drop_line(state, a)
            if a not in keep and a.get("source") == "card":
                state.setdefault("card_dismissed", set()).add(a.get("id"))
        state["open_asks"] = keep
        self._waiting_numbers_change(waiting_numbers.drop, ask_id)
        self._confirm_prune(save=False)
        self._queue_save()
        self._notify_board()
        return True

    def _queue_expire(self, ask: dict, reason: str) -> None:
        """A legacy Next is retired: nothing is done."""
        if self._chief_ask_settle(ask_id=ask.get("id", "")):
            try:
                self.track_event("queue_item_expired", {"reason": reason})
            except Exception:
                logger.debug("could not count a retired Next", exc_info=True)

    def _chief_asks_sweep(self, state: dict, now: float, bob: str = "") -> None:
        """Retire a legacy Next (a `chief` item in the `next` lane) and mark a
        question whose asker's row is still missing on a second pass `gone`,
        telling him once. It stays in the queue: a question never leaves
        because its asker moved on, closed or grew old. A missing row counts
        only once the agents snapshot has been published, so a restart never
        reads an unread roster as closed tabs."""
        published = getattr(self, "_agents_snapshot_cache", None) is not None
        seen = state.setdefault("gone_seen", {})
        here = {a.get("id") for a in state.get("open_asks") or []}
        for ident in [i for i in seen if i not in here]:
            del seen[ident]
        for ask in list(state.get("open_asks") or []):
            source = ask.get("source", "delegate")
            if source == "chief":
                if ask.get("lane") == "next":
                    self._queue_expire(ask, "retired")
                continue
            if (source != "delegate" or not published
                    or chief.held(ask, now)):
                continue
            ident = ask.get("id", "")
            if self._chief_row(ask.get("session_id", ""))[0] is not None:
                seen.pop(ident, None)
                if ask.get("gone"):
                    ask["gone"] = False
                    self._queue_save()
                continue
            if ask.get("gone"):
                continue
            # A second look a tick later, so a roster still filling after a
            # restart is not read as closed tabs.
            if now - seen.setdefault(ident, now) < chief.TICK_SECONDS:
                continue
            seen.pop(ident, None)
            ask["gone"] = True
            self._chief_tell(chief.asker_gone_line(ask.get("who", ""),
                                                   ask.get("question", "")))
            self._queue_save()

    def _queue_withdrawals(self, state: dict) -> None:
        """Take back what an asker says it takes back (`chief.withdrawal`),
        read once per finished turn, whatever happens to its report. The turn
        that raised a question never withdraws it (`turn`). No reason, or no
        single match, withdraws nothing and he hears one line."""
        by_sid: dict = {}
        # One whose answer is still going out can be taken back too.
        flying = [item for ident, item
                  in (state.get("answering_items") or {}).items()
                  if ident in (state.get("answering") or ())]
        for a in [*(state.get("open_asks") or []), *flying]:
            if a.get("source") == "delegate":
                by_sid.setdefault(a.get("session_id", ""), []).append(a)
        read = state.setdefault("withdraw_read", {})
        for sid, items in by_sid.items():
            row, bucket = self._chief_row(sid)
            if row is None or self._turn_snagged(sid) or (
                    bucket == "running"
                    and not self._turn_parked_over(sid)):
                continue
            if sid in self._prompts_by_session() or (
                    self.__dict__.get("_questions") or {}).get(sid) \
                    or self._unheard_shown(sid):
                continue
            words = str(row.get("last_text") or "")
            turn = chief.report_digest(words)
            if not turn or read.get(sid) == turn:
                continue
            read[sid] = turn
            said = chief.withdrawal(words)
            live = [a for a in items if a.get("turn") != turn]
            if not said or not live:
                continue
            who = live[0].get("who", "")
            shown = self._queue_shown()
            for quote, why in said:
                if not why:
                    self._chief_tell(chief.not_withdrawn_line(
                        who, "it gave no reason"))
                    continue
                hit = chief.match_question(live, quote, shown)
                if hit is None:
                    self._chief_tell(chief.not_withdrawn_line(
                        who, "several are open and it did not say which"
                        if len(live) > 1 and not quote
                        else "no open question starts with those words"))
                    continue
                live.remove(hit)
                until = (float(hit["held_until"])
                         if chief.held(hit, time.time()) else 0.0)
                # An answer in flight is not listed: it is marked, not removed.
                if (self._chief_ask_settle(ask_id=hit.get("id", ""))
                        or hit.get("id") in (state.get("answering") or ())):
                    self._queue_forget(state, hit)
                    self._chief_tell(chief.withdrawn_line(
                        who, hit.get("question", ""), why))
                    if until:
                        self._queue_count_held(until, "withdrawn",
                                               time.time())
                    else:
                        self._queue_count_withdrawn("lead")
            for a in live:
                a["turn"] = turn
            self._queue_save()

    def _queue_merge_underway(self, card: dict) -> bool:
        cid = str(card.get("id") or "")
        return bool(
            bearings._merge_underway(card) or card.get("review_merge_place")
            or cid in (getattr(self, "_merging", None) or {})
            or cid in ((getattr(self, "_merge_batch", None) or {})
                       .get("queue") or [])
            or self._review_merge_phase(cid) or self._review_merge_place(card))

    def _queue_ready_refusal(self, ready: str, card: dict) -> str:
        """Why `card` is not ready for the person's pick as a `ready` item, or
        `""`."""
        column = str(card.get("column_name") or "")
        if ready == "plan":
            if (column not in ("prep", "backlog")
                    or not str(card.get("plan_path") or "").strip()
                    or str(card.get("queue_state") or "") == "queued"
                    or str(card.get("link_state") or "") in LIVE_RUN_STATES):
                return READY_PLAN_REFUSAL
        elif ready == "merge":
            if (column != "done"
                    or not str(card.get("worktree_branch") or "")
                    or str(card.get("merge_state") or "") == "merged"
                    or self._queue_merge_underway(card)):
                return READY_MERGE_REFUSAL
        return ""

    def _queue_card_ids(self) -> list:
        """The cards open filed items name: the board frame keeps the finished
        ones, so both clients can open them. Read from the executor, so a copy
        of the list; before the queue is loaded, from its file."""
        state = self.__dict__.get("_chief")
        items = (list(state.get("open_asks") or []) if state
                 else chief.load_queue(paths.CHIEF_QUEUE_PATH))
        return [str(a["card_id"]) for a in items
                if a.get("card_id") and a.get("source") != "card"]

    def _queue_board_card(self, card_id: str) -> dict:
        return next((c for c in self._board_cards()
                     if str(c.get("id")) == card_id), None)

    async def _queue_ready_sweep(self, state: dict) -> None:
        """A `plan` item leaves once its card is queued, started or gone, a
        `merge` item once a merge is under way or done or the card leaves
        Done. It waits for the first board snapshot, and while the board
        cannot be read nothing leaves; a card trimmed from the snapshot is
        read from the store."""
        board = getattr(self, "_board_state", None)
        if (not isinstance(board, dict) or "cards" not in board
                or board.get("available") is False):
            return
        for ask in list(state.get("open_asks") or []):
            ready = ask.get("ready")
            if ready not in ("plan", "merge"):
                continue
            cid = str(ask.get("card_id") or "")
            card = self._queue_board_card(cid)
            if self._board is not None:
                try:
                    row = await self._board_call("get", cid)
                except Exception:         # never at the briefing's expense
                    logger.warning("could not read a ready item's card",
                                   exc_info=True)
                    continue
                if row:
                    card = {**row, **(self._queue_board_card(cid) or {})}
            elif card is None:
                continue                          # cannot tell
            if card is not None:
                if ready == "plan":
                    done = not (
                        str(card.get("column_name") or "") in ("prep", "backlog")
                        and str(card.get("queue_state") or "") != "queued"
                        and str(card.get("link_state") or "")
                        not in LIVE_RUN_STATES)
                else:
                    done = (str(card.get("column_name") or "") != "done"
                            or str(card.get("merge_state") or "") == "merged"
                            or self._queue_merge_underway(card))
                if not done:
                    continue
            if self._chief_ask_settle(ask_id=ask.get("id", "")):
                self._queue_count_withdrawn("settled")

    def _queue_drop_ready(self, card_id: str) -> None:
        """A cancelled card's ready items leave the queue: the person has
        just said they do not want it."""
        for ask in list(self._chief_state().get("open_asks") or []):
            if (ask.get("ready") and ask.get("card_id") == card_id
                    and self._chief_ask_settle(ask_id=ask.get("id", ""))):
                self._queue_count_withdrawn("settled")

    def _queue_due_at(self, item: dict) -> float:
        """When an item's hour is up: counted from when it was filed, or from
        when its snooze ended."""
        return (max(float(item.get("at") or 0),
                    float(item.get("woke_at") or 0))
                + chief.QUEUE_REMIND_SECONDS)

    def _queue_unreminded(self, state: dict) -> list:
        snoozed = state.get("snoozed") or {}
        now = time.time()
        return [a for a in state.get("open_asks") or []
                if a.get("lane") in ("blocking", "risky")
                and a.get("id") not in snoozed and not a.get("reminded")
                and not self._queue_with_him(a, now)]

    def _queue_remind(self, state: dict, now: float) -> None:
        """Every awake Blocking or Risky item past `chief.QUEUE_REMIND_SECONDS`
        is named to him once, in one line. Only while he is alive."""
        due = [a for a in self._queue_unreminded(state)
               if now > self._queue_due_at(a)]
        if not due:
            return
        for ask in due:
            ask["reminded"] = True
            if ask.get("source") == "card":
                state.setdefault("reminded_cards", set()).add(ask.get("id"))
        self._chief_gather(
            state, [chief.queue_remind_line(chief.queue_order(due))], now)
        self._queue_save()
        try:
            self.track_event("queue_item_reminded", {"count": len(due)})
        except Exception:
            logger.debug("could not count a reminder", exc_info=True)

    @staticmethod
    def _queue_card_ident(card_id: str, question: str) -> str:
        """The queue's id for a card's own waiting question."""
        return "c" + hashlib.sha256(
            f"{card_id}\n{question}".encode("utf-8", "replace")).hexdigest()[:7]

    def _queue_cards_sweep(self, state: dict, now: float) -> None:
        """Keep one `blocking` item for each card waiting on a decision that no
        Lead Agents tab coordinates (that tab is answering it,
        `_coordination_pass`), and drop the ones that no longer qualify. The
        items are derived from the board, never written to the file (only the
        ids already pointed out are, `reminded_cards`). A new
        one is counted; the first look after a start is not."""
        board = getattr(self, "_board_state", None)
        if not isinstance(board, dict) or "cards" not in board:
            return
        coord = state.setdefault("coordinating", {})
        dismissed = state.setdefault("card_dismissed", set())
        want: dict = {}
        for card in board.get("cards") or ():
            if not isinstance(card, dict):
                continue
            question = str(card.get("decision_question") or "")
            cid = str(card.get("id") or "")
            if (not question.strip() or str(card.get("decision_answer") or "").strip()
                    or str(card.get("column_name") or "") == "done"
                    or not cid
                    or cid in (state.get("cancelled") or {})):
                continue
            ident = self._queue_card_ident(cid, question)
            want[ident] = (card, question)
        # A dismissal holds for as long as its card still asks the question.
        dismissed.intersection_update(want)
        # So does "already pointed out", kept across a restart. A board that
        # could not be read prunes nothing.
        reminded = state.setdefault("reminded_cards", set())
        if board.get("available") is not False and reminded - set(want):
            reminded.intersection_update(want)
            self._queue_save()
        for ident in dismissed:
            want.pop(ident)
        asks = state.setdefault("open_asks", [])
        have = {a.get("id"): a for a in asks if a.get("source") == "card"}
        changed = False
        for ident in list(have):
            if ident not in want:
                asks.remove(have.pop(ident))
                state.setdefault("snoozed", {}).pop(ident, None)
                changed = True
        # A decision still with a Lead or the Chief Agent, or one whose
        # linked item is open, is not a second question. A coordinated card
        # with no route is the Lead's only for the Lead's clock: after it,
        # the question is the person's too.
        open_ids = {a.get("id") for a in asks}
        routes = self._lead_routes
        stamps = state.setdefault("card_seen_at", {})
        held = set()
        for ident, (card, _question) in want.items():
            cid = str(card.get("id") or "")
            route = routes.get(cid)
            seen_at = stamps.setdefault(ident, now)
            if route is not None:
                if (route.stage != lead_route.STAGE_PERSON
                        or route.ask_id in open_ids):
                    held.add(ident)
            elif (cid in coord and now - seen_at < chief.LEAD_ANSWER_SECONDS
                    and not self._lead_decision_reason(card)):
                held.add(ident)
        for ident in held:
            if ident in have:
                asks.remove(have.pop(ident))
                changed = True
        baselined = bool(state.get("cards_baselined"))
        for ident, (card, question) in list(want.items())[:chief.MAX_QUEUE_CARDS]:
            if ident in held:
                continue
            if ident in have or ident in (state.get("answering") or ()):
                continue
            title = chief._clip(card.get("title"), 80) or "A card"
            # Stable across passes: the first pass that saw it, so the
            # Lock Screen's stamp never moves on a Chief tick.
            seen_at = state.setdefault("card_seen_at", {}).setdefault(
                ident, now)
            # Choices are listed beside the words before them, so the list is
            # not printed twice; a risky question keeps its whole text and a
            # typed answer.
            read = decision_choices.read(question)
            if read and decision_choices.risky(question):
                read = {}
            asks.append({
                "id": ident, "session_id": "", "target": "", "who": title,
                "question": chief._clip(question, chief.QUOTE_CHARS),
                "full_question": question, "about": "",
                "options": [dict(o) for o in read.get("options") or []],
                "asked": chief._clip(read.get("lead"), chief.QUOTE_CHARS),
                "at": seen_at, "lane": "blocking", "source": "card",
                "group": "card:" + str(card.get("id") or ""),
                "group_label": title, "expires_at": 0.0,
                "card_id": str(card.get("id") or ""),
                "reminded": ident in reminded})
            changed = True
            if baselined:
                try:
                    self.track_event("queue_item_filed",
                                     {"source": "card", "lane": "blocking",
                                      "parts": 1, "ready": "none"})
                except Exception:
                    logger.debug("could not count a queued card",
                                 exc_info=True)
        state["cards_baselined"] = True
        # A card's mark goes only when a board that was read says it no
        # longer asks and no open risky item names it. Coordinated or not
        # listed for a while, it still asks.
        pruned = False
        if board.get("available") is not False:
            marks = state.setdefault("risky_marks", [])
            live = {f"card:{c.get('id')}" for c in board.get("cards") or ()
                    if isinstance(c, dict)
                    and str(c.get("decision_question") or "").strip()
                    and not str(c.get("decision_answer") or "").strip()
                    and str(c.get("column_name") or "") != "done"}
            live |= {f"card:{a.get('card_id')}" for a in asks
                     if a.get("lane") == "risky"}
            kept = [m for m in marks
                    if not m.startswith("card:") or m in live]
            pruned = len(kept) != len(marks)
            marks[:] = kept
            # A `/waiting` number lasts while its question does, held or not.
            self._waiting_numbers_change(
                waiting_numbers.keep,
                {a.get("id") for a in asks} | set(want)
                | set(state.get("answering") or ()))
        held_risky = self._queue_hold_risky()
        # A card marked risky, now or before, is typed and never picked.
        marks = state.get("risky_marks") or ()
        for a in asks:
            if a.get("asked") and (a.get("lane") == "risky"
                                   or f"card:{a.get('card_id')}" in marks):
                a["options"], a["asked"] = [], ""
                changed = True
        if held_risky or pruned:
            changed = True
            self._queue_save()
        seen = state.get("card_seen_at")
        if isinstance(seen, dict):
            for ident in [i for i in seen if i not in want]:
                del seen[ident]
        if changed:
            self._notify_board()
        self._queue_live_nudge()

    def _queue_item_awake(self, item: dict, reason: str) -> None:
        """A snoozed item joins the waiting ones again (`reason`: `time` or
        `pressed`). A no-op on purpose: a woken item is not announced again
        (`_queue_notify`; `docs/chief-agent.md`)."""

    def _queue_snooze_sweep(self, state: dict, now: float) -> None:
        """Bring back each snoozed item whose time has passed, on every look
        at the queue, the first after a restart included: the wake compares a
        stored epoch with `now`, never a duration. Entries whose item has
        left are pruned, but only once the agents snapshot has been published
        and the cards baselined, so a restart never drops a snooze before the
        roster and the board have been read."""
        snoozed = state.setdefault("snoozed", {})
        if not snoozed:
            return
        items = {a.get("id"): a for a in state.get("open_asks") or []}
        changed = False
        for ident, until in list(snoozed.items()):
            item = items.get(ident)
            if item is not None and float(until) <= now:
                snoozed.pop(ident, None)
                item["woke_at"] = float(until)
                changed = True
                self._queue_item_awake(item, "time")
                self._queue_woke("time")
        ready = (getattr(self, "_agents_snapshot_cache", None) is not None
                 and bool(state.get("cards_baselined")))
        if ready:
            for ident in list(snoozed):
                if ident not in items:
                    snoozed.pop(ident, None)
                    changed = True
        if changed:
            self._queue_save()
            self._notify_board()

    def _queue_woke(self, reason: str) -> None:
        try:
            self.track_event("queue_item_woke", {"reason": reason})
        except Exception:
            logger.debug("could not count a woken item", exc_info=True)

    def chief_queue_snooze(self, ask_id: str = "", choice: str = "",
                           surface: str = "mac") -> tuple:
        """The person puts a Blocking or Risky question off (`hour`,
        `morning`) or brings it back (`wake`). `(ok, detail)`; the detail is
        the local return time, or `back`. A legacy Next is refused: the sweep
        retires it. The item is looked up again at the moment of the press, so a
        press aimed at a snapshot that has moved on is refused. The words
        never reach analytics. Snoozing a snoozed item resets its time."""
        ask_id = str(ask_id or "").strip()
        choice = str(choice or "").strip()
        if not ask_id or len(ask_id) > 64:
            return False, "say which question"
        if chief_confirm.is_confirm(ask_id):
            return False, daemon_chief_confirm.PRESS_REFUSAL
        if choice not in ("hour", "morning", "wake"):
            return False, "pick for an hour, until tomorrow morning or now"
        state = self._chief_state()
        item = next((a for a in state.get("open_asks") or []
                     if a.get("id") == ask_id), None)
        if item is None:
            return False, "that question is no longer waiting"
        if item.get("id") in self._queue_settling():
            return False, ANSWERING_REFUSAL
        if chief.held(item, time.time()):
            if choice != "wake":
                return False, HELD_REFUSAL
            if not self._queue_release(ask_id, "shown", time.time()):
                return False, ANSWERING_REFUSAL
            return True, "back"
        snoozed = state.setdefault("snoozed", {})
        if choice == "wake":
            if ask_id not in snoozed:
                return False, "that question is not snoozed"
            snoozed.pop(ask_id, None)
            item["woke_at"] = time.time()
            self._queue_save()
            self._notify_board()
            self._queue_item_awake(item, "pressed")
            self._queue_woke("pressed")
            return True, "back"
        if item.get("lane") not in chief.SNOOZE_LANES:
            return False, "a suggestion lapses on its own"
        until = chief.snooze_until(choice, time.time())
        snoozed[ask_id] = until
        self._queue_save()
        self._notify_board()
        try:
            self.track_event("queue_item_snoozed", {
                "lane": str(item.get("lane") or ""),
                "source": str(item.get("source") or ""), "choice": choice})
        except Exception:
            logger.debug("could not count a snooze", exc_info=True)
        if self._chief_session_id():
            self._chief_note(chief.snooze_line(
                str(item.get("who") or ""), str(item.get("question") or ""),
                until))
        return True, datetime.fromtimestamp(until).astimezone().isoformat(
            timespec="minutes")

    # --- card names in the queue's words (`chat_names`) --------------------

    def _card_names_read_map(self) -> dict:
        """`{code: card | False (two share it) | None (no card)}`, the cards
        read from the store. Read with `get` from the loop and the executor;
        written only by `_card_names_keep`."""
        return self.__dict__.setdefault("_card_names_read", {})

    def _card_names_keep(self, wanted: list, found) -> None:
        """Remember one store read. Either thread."""
        found = found if isinstance(found, dict) else {}
        with self.__dict__.setdefault("_card_names_lock", threading.Lock()):
            read = self._card_names_read_map()
            for code in wanted:
                read[code] = (found[code] or False) if code in found else None
            while len(read) > MAX_CARD_NAMES:
                del read[next(iter(read))]

    def _card_finder(self):
        """`code -> {"id", "title", "summary"}`, `False` for a code two cards
        share or None for an unknown one, from memory only: the published
        board, then the cards read earlier. Built on the loop (the
        board is copied), so the chat's shape may call it on the executor."""
        board, starts, _plans = self._card_index()
        read = self._card_names_read_map()

        def find(code):
            known = read.get(code)
            if known is False:                  # two cards share it
                return False
            if code in board:
                return board[code]
            hits = starts.get(code) if len(code) == 8 else None
            if hits:
                return hits[0] if len(hits) == 1 else False
            return known

        return find

    def _card_index(self) -> tuple:
        """`(by id, by id8, by plan file)` over the published board, built
        once per board change: a chat page is asked about once a second."""
        cards = (getattr(self, "_board_state", None) or {}).get("cards")
        stamp = (cards, len(cards or ()))
        held = self.__dict__.get("_card_index_held")
        if held is not None and held[0][0] is stamp[0] and held[0][1] == stamp[1]:
            return held[1]
        board = {str(c.get("id") or ""): c for c in self._board_cards()}
        starts: dict = {}
        plans: dict = {}
        for cid, card in board.items():
            starts.setdefault(cid[:8], []).append(card)
            path = str(card.get("plan_path") or "")
            if path:
                plans.setdefault(path.rsplit("/", 1)[-1], card)
        index = (board, starts, plans)
        self.__dict__["_card_index_held"] = (stamp, index)
        return index

    def _card_titles(self, find=None):
        """`code -> title` or None, the lookup `chat_names` takes. The first
        title shown for a card is its name for this run: the apps read a chat
        turn once and keep its words, and find its buttons by comparing them
        with the queue's, so a rename must not move one of the two. A code
        known to be shared is never named, whatever it showed before."""
        find = find or self._card_finder()
        shown = self.__dict__.setdefault("_card_titles_shown", {})

        def title_of(code):
            card = find(code)
            if card is False:
                return None
            held = shown.get(code)
            if held:
                return held
            card = card or {}
            title = chat_names.plain_title(card.get("title"))
            if not title:
                return None
            title = shown.setdefault(str(card.get("id") or code), title)
            return shown.setdefault(code, title)

        return title_of

    def _chat_card_names(self, fresh: list):
        """The chat shape's lookup, built on the loop and **called on the
        executor**: a code not yet read is read from the store before it is
        answered, so the first words a chat hands out are final. Each card
        found is appended to `fresh`, for the board to be published."""
        title_of = self._card_titles()
        store = self._board
        read = self._card_names_read_map()

        def chat_title(code):
            if store is not None and code not in read:
                try:
                    found = store.cards_by_codes([code])
                except Exception:
                    logger.warning("could not read a chat's card name",
                                   exc_info=True)
                else:
                    self._card_names_keep([code], found)
                    if code in found:       # a name, or that two share it
                        fresh.append(code)
            return title_of(code)

        return chat_title

    def _chat_cards_of(self, fresh: list):
        """`code -> card`, False for a shared code or None, read from the
        store once per code. Built on the loop, **called on the executor**."""
        find = self._card_finder()
        store = self._board
        read = self._card_names_read_map()

        def card_of(code):
            if store is not None and code not in read:
                try:
                    found = store.cards_by_codes([code])
                except Exception:
                    logger.warning("could not read a chat's card",
                                   exc_info=True)
                    return False        # unsure: never "gone", never a name
                else:
                    self._card_names_keep([code], found)
                    if code in found:
                        fresh.append(code)
            return find(code)

        return card_of

    def _chat_tab_names(self) -> dict:
        """`{code: agent's name}` for a Lead's or the Chief's tab id or the
        first eight characters of its session, and "New session" for any
        other session nothing has named. Read on the loop."""
        out: dict = {}
        try:
            for rows in (getattr(self, "_agents_snapshot_cache", None)
                         or {}).values():
                for row in rows if isinstance(rows, list) else ():
                    sid = str((row or {}).get("session_id") or "")
                    if len(sid) >= 8 and str(row.get("name") or "") \
                            in ("", sid[:8], "New session"):
                        out[sid[:8]] = "New session"
            for target in chief.DELEGATES:
                for entry in self._delegate_pool(target):
                    label = str(entry.get("label") or "")
                    if not label or label == "main tab" \
                            or label.startswith("tab "):
                        label = chief.who_of(target)
                    for code in (str(entry.get("tab") or ""),
                                 str(entry.get("session_id") or "")[:8]):
                        if len(code) >= 8:
                            out[code] = label
            for code in self._chief_session_ids():
                if len(code) >= 8:
                    out[code[:8]] = "the Chief Agent"
            for entry in self._mission_extras():
                if entry.get("chief"):
                    out[str(entry.get("id") or "")] = "the Chief Agent"
        except Exception:
            logger.debug("could not list the agents' tabs", exc_info=True)
        return out

    def _commit_names(self) -> dict:
        """`{(root, code): first line or None}`. Executor only."""
        return self.__dict__.setdefault("_commit_names_read", {})

    def _read_commit_names(self, root: str, codes: list) -> None:
        """One read-only `git log` for the codes not yet asked about. A code
        git does not know has no name from then on; a missing, slow or failing
        git is not remembered, so the next page asks again."""
        held = self._commit_names()
        wanted = [c for c in codes if (root, c) not in held][:GIT_NAMES_CODES]
        if not wanted or not root:
            return
        found: dict = {}
        try:
            done = subprocess.run(
                argv_subjects(root, wanted),
                env=git_env(), capture_output=True,
                stdin=subprocess.DEVNULL, timeout=GIT_NAMES_SECONDS,
                check=True)
            lines = done.stdout.decode("utf-8", "replace").splitlines()
        except Exception:
            logger.debug("could not read commit names", exc_info=True)
            return
        for line in lines:
            full, _, subject = line.partition("\x1f")
            for code in wanted:
                if full.startswith(code):
                    found[code] = subject
        for code in wanted:
            held[(root, code)] = found.get(code)
        while len(held) > MAX_COMMIT_NAMES:
            del held[next(iter(held))]

    def _chat_namer(self, sid: str, fresh: list):
        """What puts `names` beside a chat page's turns (`chat_names`), built
        on the loop and **called on the executor**; None if it cannot be."""
        try:
            row, _ = self._inbox_session_entry(sid)
            root = str((row or {}).get("cwd") or "")
            tabs = self._chat_tab_names()
            card_of = self._chat_cards_of(fresh)
            board_plans = self._card_index()[2]
        except Exception:
            logger.debug("could not build the chat's names", exc_info=True)
            return None
        return _ChatNamer(self, root, tabs, card_of, board_plans)

    def _named_alerts(self, pending: list) -> list:
        """The alerts with card codes as names, copies, from memory alone: a
        banner and a buzz read like the chat. Unknown codes stay. A tool
        approval's (`kind == "permission"`) `body` and `need` are the preview
        of what is being approved, so they stay byte for byte; a relayed
        question, raised by the same rule, is named."""
        try:
            title_of = self._card_titles()
            out = []
            for alert in pending:
                alert = dict(alert or {})
                keys = ("title", "subtitle")
                if str(alert.get("kind") or "") != "permission":
                    keys += ("body", "need")
                for key in keys:
                    words = str(alert.get(key) or "")
                    if not words:
                        continue
                    named = chat_names.card_names(words, title_of)
                    if named != words:
                        limit = max(len(words), ALERT_WORDS_CHARS)
                        if len(named) > limit:
                            named = named[:limit - 1].rstrip() + "\u2026"
                        alert[key] = named
                out.append(alert)
            return out
        except Exception:
            logger.warning("could not name an alert's cards", exc_info=True)
            return pending

    def _queue_shown(self):
        """A stored question's words as they read on screen."""
        title_of = self._card_titles()
        return lambda words: chat_names.card_names(words, title_of)

    @staticmethod
    def _queue_item_texts(item: dict) -> tuple:
        """`(question words, option words, other words)` of one item."""
        parts = item.get("questions") or []
        asked = [item.get("question")] + [p.get("question") for p in parts]
        options = [o.get(k) for p in [item, *parts]
                   for o in p.get("options") or [] for k in ("label", "detail")]
        return asked, options, [item.get("about")] + [
            p.get("header") for p in parts]

    def _queue_codes_unread(self) -> list:
        read = self.__dict__.get("_card_names_read") or {}
        wanted: dict = {}
        for item in self._chief_state().get("open_asks") or []:
            asked, options, other = self._queue_item_texts(item)
            codes = chat_names.codes_in(*asked, *options, *other)
            if item.get("card_id"):
                codes.append(str(item["card_id"]))
            # A card on the board names its code already; the store is still
            # asked, for it alone knows of a second card off the board.
            wanted.update((c, True) for c in codes if c not in read)
        return list(wanted)

    def _queue_names_due(self) -> None:
        """Read the cards a new item names, off the loop. Without a loop the
        Chief Agent's next pass does it."""
        if self._board is None or not self._queue_codes_unread():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._queue_names_read())
        tasks = self.__dict__.setdefault("_queue_name_tasks", set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _queue_names_read(self) -> None:
        """Each code once, from the store on the executor; a name the board
        did not have publishes the board again."""
        if self._board is None:
            return
        wanted = self._queue_codes_unread()
        if not wanted:
            return
        find = self._card_finder()
        before = {c: (find(c) or {}).get("title") for c in wanted}
        try:
            found = await self._board_call("cards_by_codes", wanted)
        except Exception:
            logger.warning("could not read the queue's card names",
                           exc_info=True)
            return
        self._card_names_keep(wanted, found)
        find = self._card_finder()
        if any((find(c) or {}).get("title") != before[c] for c in wanted):
            try:
                await self._publish_board()
            except Exception:
                # The Chief Agent's pass goes on; the name rides the next
                # board publish.
                logger.warning("could not publish the queue's card names",
                               exc_info=True)

    def _queue_named(self, item: dict, find) -> dict:
        """A copy of `item` as it reads on screen: card codes as names, and
        `about` as the card's name and what it is about. The stored item is
        never changed."""
        title_of = self._card_titles(find)

        def said(words):
            return chat_names.card_names(words, title_of)

        def choices(options):
            return [{**o, **{k: said(o[k]) for k in ("label", "detail")
                             if k in o}} for o in options or []]

        asked, options, other = self._queue_item_texts(item)
        codes = chat_names.codes_in(*asked, *options, *other)
        if item.get("card_id"):
            codes.insert(0, str(item["card_id"]))
        about = said(item.get("about"))
        for code in codes:
            title = title_of(code)
            if not title:
                continue
            card = find(code) or {}
            summary = chat_names.plain_title(
                str(card.get("summary") or "")
                .replace("**", "").replace("`", ""))
            sentence = chief._SENTENCE_END_RE.split(summary, 1)[0]
            about = f"{title}: {said(sentence)}" if sentence else title
            break
        return {**item, "question": said(item.get("question")),
                "asked": said(item.get("asked") or ""),
                "about": about, "options": choices(item.get("options")),
                "questions": [
                    {**p, "question": said(p.get("question")),
                     "header": said(p.get("header")),
                     "options": choices(p.get("options"))}
                    for p in item.get("questions") or []]}

    def chief_asks_snapshot(self) -> list:
        """The wire form, in the order they are drawn (`chief.queue_order`):
        `{id, who, question, about, options, at, lane, source, group,
        group_label, group_bulk, expires_at, card_id, snoozed_until,
        questions, link, ready}`. Never a session id. The awake items come first, in
        `chief.queue_order`; the snoozed ones follow, soonest return first
        (`snoozed_until` is `0.0` for an awake item); `group_bulk` reads the
        awake items only."""
        state = self._chief_state()
        snoozed = state.get("snoozed") or {}
        now = time.time()
        every = [a for a in state.get("open_asks") or []
                 if not self._queue_with_him(a, now)]
        awake = chief.queue_order(
            [a for a in every if a.get("id") not in snoozed])
        bulk = chief.group_bulk_ids(awake)
        asleep = sorted((a for a in every if a.get("id") in snoozed),
                        key=lambda a: (float(snoozed[a.get("id")]),
                                       float(a.get("at") or 0.0)))
        out = []
        find = self._card_finder()
        for stored in awake + asleep:
            a = self._queue_named(stored, find)
            out.append({"id": str(a.get("id") or ""),
                        "who": str(a.get("who") or ""),
                        "question": str(a.get("asked")
                                        or a.get("question") or ""),
                        "about": str(a.get("about") or ""),
                        "options": [dict(o) for o in a.get("options") or []],
                        "at": float(a.get("at") or 0.0),
                        "lane": str(a.get("lane") or "blocking"),
                        "source": str(a.get("source") or "delegate"),
                        "group": str(a.get("group") or ""),
                        "group_label": str(a.get("group_label") or ""),
                        "group_bulk": str(a.get("id") or "") in bulk,
                        "expires_at": float(a.get("expires_at") or 0.0),
                        "card_id": str(a.get("card_id") or ""),
                        "snoozed_until": float(
                            snoozed.get(a.get("id")) or 0.0),
                        "questions": [
                            {"question": p["question"], "header": p["header"],
                             "options": [dict(o) for o in p["options"]]}
                            for p in a.get("questions") or []],
                        "link": str(a.get("link") or ""),
                        "ready": str(a.get("ready") or "")})
        # The person's one press stands first, and is no queue item.
        rows = self._confirm_rows()
        if rows:
            out.insert(0, chief_confirm.wire(state["confirm"], rows))
        return out

    def chief_queue_awake(self) -> list:
        """The waiting items that are not snoozed, in the drawn order, for the
        Bearings digest."""
        state = self._chief_state()
        snoozed = state.get("snoozed") or {}
        find = self._card_finder()
        now = time.time()
        return chief.queue_order(
            [self._queue_named(a, find) for a in state.get("open_asks") or []
             if a.get("id") not in snoozed
             and not self._queue_with_him(a, now)])

    def chief_ask_dismiss(self, ask_id: str) -> tuple:
        """The panel's Dismiss, or an answer it typed itself. `(ok, detail)`."""
        ask_id = str(ask_id or "").strip()
        if not ask_id or len(ask_id) > 64:
            return False, "say which question"
        if chief_confirm.is_confirm(ask_id):
            return self._confirm_dismiss(ask_id)
        item = self._queue_item(ask_id)
        if item is not None and self._queue_with_him(item, time.time()):
            return False, self._queue_refusal(item)
        if not self._chief_ask_settle(ask_id=ask_id):
            return False, "that question is no longer waiting"
        self._lead_route_item_dismissed(ask_id)
        self._limits_dismissed(ask_id)
        return True, "dismissed"

    # --- filing a decision: dark_army_queue_ask ---------------------------------

    @staticmethod
    def _queue_already_open(state: dict, question: str, parts: list,
                            card_id: str, link: str) -> list:
        """The open items that ask these folded words. Two items that each
        name a different card, or a different link, are two decisions."""
        def words(item_question, item_parts):
            return ([chief._fold(p.get("question")) for p in item_parts or []]
                    or [chief._fold(item_question)])

        wanted = words(question, parts)
        found = []
        for item in state.get("open_asks") or []:
            if words(item.get("question"), item.get("questions")) != wanted:
                continue
            if any(new and item.get(key) and item.get(key) != new
                   for key, new in (("card_id", card_id), ("link", link))):
                continue
            found.append(item)
        return found

    def chief_queue_file(self, session_id: str, question: str, options=None,
                         lane: str = "", about: str = "",
                         questions=None, ready: str = "", link: str = "",
                         card_id: str = "", tip: str = "",
                         card=None, persons_word: str = "") -> tuple:
        """The Chief Agent files one question in the person's queue.
        `(ok, id_or_refusal)`. Only he may. A `next` filing is refused
        (`chief.NEXT_REFUSAL`); a decision takes `blocking` or `risky`.
        Nothing opens over the person's work. `questions` files one item of
        up to `chief.MAX_PARTS` related questions (`chief.parse_parts`),
        answered together. Part 1 is mirrored into `question` / `options`,
        so an older client still shows something. `ready`
        (`chief.READY_KINDS`) files something finished that waits on the
        person's pick, checked against the card as it is now and accepted
        once. Whether to merge is his own call: a question about it is refused
        (`chief.MERGE_ASK_REFUSAL`), and a ready merge needs the person's
        words for having asked to see that card first (`persons_word`,
        checked for being there and never kept)."""
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        # Too long is refused by number before anything is cut.
        asked = [p.get("options") for p in (
            questions if isinstance(questions, (list, tuple)) else [])
            if isinstance(p, dict)]
        for group in asked or [options]:
            refusal = chief.option_refusal(group)
            if refusal:
                return False, refusal
        parts: list = []
        if questions:
            parts = chief.parse_parts(questions)
            if not parts:
                return False, (
                    f"give 1 to {chief.MAX_PARTS} questions, each with a "
                    f"question and 2 to {chief.MAX_ASK_OPTIONS} options")
            question, options = parts[0]["question"], parts[0]["options"]
            heads = [p["header"] for p in parts if p["header"]]
            if heads:
                about = " \u00b7 ".join(heads)
        titles = self._board_titles()
        if any(chief.raise_question(q, o, titles) for q, o in (
                [(p["question"], p["options"]) for p in parts]
                or [(question, options
                     if isinstance(options, (list, tuple)) else ())])):
            return False, self._refuse_raise("queue")
        if not str(ready or "").strip():
            titles = self._board_titles()
            asked_now = ([(p["question"], p["options"]) for p in parts]
                         or [(question, options
                              if isinstance(options, (list, tuple)) else ())])
            # A STOP, a conflict or a failed check stays the person's, so a
            # question about such a card is his to file.
            named = card or self._queue_board_card(str(card_id or "").strip())
            stopped = (self._merge_stopped(named) if named else
                       self._merge_card_stopped(session_id, " ".join(
                           [str(question or ""), str(about or "")]
                           + [q for q, _ in asked_now])))
            if not stopped and any(chief.merge_question(q, o, titles)
                                   for q, o in asked_now):
                self._count_merge_refused("question")
                return False, chief.MERGE_ASK_REFUSAL
        question = chief._clip(question, chief.QUOTE_CHARS)
        if not question:
            return False, "say the question"
        if str(lane or "").strip().lower() == "next":
            return False, chief.NEXT_REFUSAL
        lane = chief.lane_for("chief", question,
                              str(lane or "").strip().lower(),
                              self._board_titles())
        if parts and lane not in chief.SNOOZE_LANES:
            return False, ("several questions go in the blocking or risky "
                           "lane")
        ready = str(ready or "").strip().lower()
        if ready and ready not in chief.READY_KINDS:
            return False, "ready is 'design', 'plan' or 'merge'"
        link = chief.clean_link(link)
        if link is None:
            return False, ("a link is https, with a host, no user part and at "
                           f"most {chief.MAX_LINK_CHARS} characters")
        card_id = str(card_id or "").strip()
        if len(card_id) > 64:
            return False, "no card has that id"
        if card_id:
            card = card or self._queue_board_card(card_id)
            if not card:
                return False, "no card has that id"
        if ready == "design" and not link:
            return False, "a ready design needs a link"
        if ready in ("plan", "merge"):
            if not card_id:
                return False, "name the card by its id"
            refusal = self._queue_ready_refusal(ready, card)
            if refusal:
                return False, refusal
        if ready == "merge" and not str(persons_word or "").strip():
            self._count_merge_refused("ready")
            return False, chief.READY_MERGE_WORD_REFUSAL
        state = self._chief_state()
        # One question waits once, so the number of decisions is the number
        # of distinct ones. Checked before a ready key is used up.
        same = self._queue_already_open(state, question, parts, card_id, link)
        if same:
            # A second filing in the risky lane must not be lost with the
            # duplicate: the open one takes the mark.
            if lane == "risky":
                unmarked = [a for a in same if a.get("lane") != "risky"]
                for item in unmarked:
                    item["lane"] = "risky"
                if unmarked:
                    self._queue_save()
                    self._notify_board()
            # One still held goes to the person now: filing its words passes
            # it on.
            waiting = [a for a in same if a.get("held_until")]
            for item in waiting:
                if not self._queue_release(item.get("id", ""), "passed_on",
                                           time.time()):
                    return False, ANSWERING_REFUSAL
            # A routed question already in the queue is the person's now.
            if card_id and not ready:
                if self._lead_card_route(card_id) and not same[0].get(
                        "card_id"):
                    same[0]["card_id"] = card_id
                    self._queue_save()
                self._lead_route_filed(card_id, same[0]["id"])
            if waiting:
                return True, waiting[0]["id"]
            return False, chief.ALREADY_OPEN_REFUSAL
        key = ""
        if ready:
            tip = str(tip or (card or {}).get("review_tip") or "")
            key = chief.ready_key(ready, card_id, link, tip)
            asked = state.setdefault("ready_asked", [])
            if key in asked or any(a.get("ready_key") == key
                                   for a in state.get("open_asks") or []):
                return False, chief.ALREADY_ASKED_REFUSAL
            asked.append(key)
            del asked[:-chief.MAX_READY_ASKED]
        clean: list = []
        for o in (options if isinstance(options, (list, tuple)) else []):
            if isinstance(o, str):
                o = {"label": o}
            if not isinstance(o, dict):
                continue
            label, detail = chief.clean_option(o.get("label"),
                                               o.get("detail"))
            if not label or label.lower() == chief.STAND_BY.lower():
                continue
            clean.append({"label": label, "detail": detail})
        now = time.time()
        clean = clean[:chief.MAX_ASK_OPTIONS]
        item = {"id": secrets.token_hex(4), "session_id": session_id,
                "target": "", "who": chief.NAME, "question": question,
                "about": chief._clip(about, chief.GIST_CHARS),
                "options": clean, "at": now, "lane": lane, "source": "chief",
                "group": "chief", "group_label": chief.NAME,
                "expires_at": 0.0, "card_id": card_id, "reminded": False,
                "questions": parts, "ready": ready, "link": link,
                "ready_key": key}
        self._queue_add(state, item)
        # Before the route ends: a quiet route is what says the card's own
        # path will buzz this question.
        self._queue_notify(state, item, now)
        if card_id and not ready:
            self._lead_route_filed(card_id, item["id"])
        return True, item["id"]

    def _count_merge_refused(self, how: str) -> None:
        try:
            self.track_event("chief_merge_ask_refused", {"how": how})
        except Exception:
            logger.debug("could not count a refused merge ask", exc_info=True)

    async def _handle_chief_queue_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        quote = str(msg.get("pass_on") or "").strip()
        if quote:
            if not self._channel_proved(msg):
                return {"ok": False, "detail":
                        "Dark Army could not tell which session asked"}
            ok, detail = self.chief_queue_pass_on(session_id,
                                                  quote[:chief.QUOTE_CHARS])
            return {"ok": ok, "detail": detail}
        # A ready item or a link needs the channel's secret: a port alone is
        # a number any session can list. A plain question does not, so an
        # older channel still running keeps filing.
        if (any(str(msg.get(k) or "").strip()
                for k in ("ready", "link", "card_id"))
                and not self._channel_proved(msg)):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        raw = msg.get("options")
        card_id = str(msg.get("card_id") or "").strip()[:65]
        if factory_fix.is_fix(card_id):
            # The Delivery Agent's fix, not a card: the two answers and the
            # lane are Dark Army's, and the first answer is the recorded yes.
            ok, detail = self._fix_file_question(
                session_id, card_id, str(msg.get("question") or ""))
            return {"ok": ok, "detail": detail}
        if card_id == daemon_test_limits.CARD_ID:
            ok, detail = await self._limits_file(
                session_id, str(msg.get("question") or ""),
                str(msg.get("persons_word") or "")[:MAX_WORD_CHARS])
            return {"ok": ok, "detail": detail}
        card = None
        if card_id and len(card_id) <= 64 and self._is_chief_session(session_id):
            # The stored row (a Done card may be off the snapshot, and only
            # the row holds the branch tip), under what the snapshot adds.
            row = await self._board_call("get", card_id)
            if row:
                card = {**row, **(self._queue_board_card(card_id) or {})}
                card["review_tip"] = row.get("review_tip") or ""
        ok, detail = self.chief_queue_file(
            session_id, str(msg.get("question") or ""),
            raw if isinstance(raw, list) else [],
            lane=str(msg.get("lane") or "")[:16],
            about=str(msg.get("about") or ""),
            questions=(msg.get("questions")
                       if isinstance(msg.get("questions"), list) else None),
            ready=str(msg.get("ready") or "")[:16],
            link=str(msg.get("link") or "")[:chief.MAX_LINK_CHARS + 1],
            card_id=card_id, card=card,
            persons_word=str(msg.get("persons_word")
                             or "")[:MAX_WORD_CHARS])
        if ok and card_id:
            # A Done card off the board frame joins it, so Open has a card.
            await self._publish_board()
        return {"ok": ok, "detail": detail}

    # --- answering: the one routing point ----------------------------------

    async def chief_queue_answer(self, ask_id: str = "", option=0,
                                 text: str = "", group: str = "",
                                 surface: str = "mac", parts=None,
                                 heard=None) -> tuple:
        """The person answers a queued question, on the Mac, the phone or in
        the Chief Agent's chat (`daemon_chief_waiting.py`).
        `(ok, detail)`. Exactly one of `option` (1-based) or `text` for an
        `ask_id`; or a `group`, which answers each of its bulk-answerable
        items with option 1. The item is taken out and saved **before** it is
        routed, so a crash cannot deliver twice, and put back if the route
        refuses (`_queue_route`). An item of several questions takes `parts`,
        one `(option, text)` per part, and nothing less; a plain `option` or
        `text` on it is refused. The words never reach analytics, the diary
        or a log line."""
        surface = surface if surface in ("phone", "chat") else "mac"
        ask_id = str(ask_id or "").strip()
        group = str(group or "").strip()
        text = str(text or "").strip()
        try:
            option = int(option or 0)
        except (TypeError, ValueError):
            return False, "pick one of the options"
        state = self._chief_state()
        if chief_confirm.is_confirm(ask_id):
            return await self._confirm_press(
                ask_id, option, surface,
                bool(text or group or parts is not None))
        if group:
            if ask_id or option or text:
                return False, "answer one question or one group, not both"
            snoozed = state.get("snoozed") or {}
            asks = chief.queue_order([a for a in state.get("open_asks") or []
                                      if a.get("id") not in snoozed
                                      and not self._queue_with_him(
                                          a, time.time())])
            # An iPhone's press carries a mark. A repeat of it answers what
            # is left of the questions it first found, even a lone one; the
            # iPhone's own check does not see a lone newcomer.
            press = steering.pressing()
            key = steering.entry_mark(press.dedupe, "group", group, {})
            seen = state.setdefault("group_presses", {}).get(key)
            if seen is None:
                bulk = chief.group_bulk_ids(asks)
                members = [a for a in asks if a.get("id") in bulk
                           and chief._group_of(a) == group]
            else:
                members = chief.group_repeat_members(asks, group, seen["ids"])
            if not members:
                return False, "nothing in that group can be answered together"
            if key and seen is None:
                # Saved with the first member's removal, before it is routed.
                state["group_presses"][key] = {
                    "at": time.time(),
                    "ids": [str(a.get("id") or "") for a in members]}
            typed, waiting, refused, last = 0, 0, 0, ""
            for item in members:
                # Two members may be answered in the same words: each gets a
                # mark of its own, or the second reads as the first again.
                mine = contextlib.nullcontext()
                if press.dedupe:
                    mine = steering.calling(replace(
                        press, dedupe=steering.entry_mark(
                            press.dedupe, "member",
                            str(item.get("id") or ""), {})))
                with mine:
                    ok, detail = await self._queue_answer_item(
                        item, 1, "", surface, bulk=True)
                if not ok:
                    refused += 1
                    last = detail
                elif (detail == steering.STEER_QUEUED_NOTE
                        or chief.HANDS_OVER in str(detail or "")):
                    waiting += 1          # in a lane, or in a Lead's line
                else:
                    typed += 1
            try:
                self.track_event("queue_group_answered", {
                    "surface": "phone" if surface == "phone" else "mac",
                    "members": len(members), "typed": typed,
                    "waiting": waiting, "refused": refused})
            except Exception:
                logger.debug("could not count a group answer", exc_info=True)
            if refused == len(members):
                return False, last
            return True, chief.group_answered(typed, waiting, last)
        if not ask_id or len(ask_id) > 64:
            return False, "say which question"
        if parts is not None:
            if option or text:
                return False, "answer every part, not one answer"
            item = next((a for a in state.get("open_asks") or []
                         if a.get("id") == ask_id), None)
            if item is None:
                return False, "that question is no longer waiting"
            if self._queue_with_him(item, time.time()):
                return False, self._queue_refusal(item)
            picks = self._queue_picks(item, parts)
            if isinstance(picks, str):
                return False, picks
            return await self._queue_answer_item(
                item, 0, "", surface, picks=picks, heard=heard)
        if bool(option) == bool(text):
            return False, "pick one of the options or type an answer, not both"
        if text:
            if len(text) > chief.MAX_ANSWER_CHARS:
                return False, (f"keep the answer under "
                               f"{chief.MAX_ANSWER_CHARS} characters")
            if any(ord(c) < 32 or ord(c) == 127 for c in text):
                return False, "the answer must be one line"
        item = next((a for a in state.get("open_asks") or []
                     if a.get("id") == ask_id), None)
        if item is None:
            return False, "that question is no longer waiting"
        if self._queue_with_him(item, time.time()):
            return False, self._queue_refusal(item)
        return await self._queue_answer_item(item, option, text, surface,
                                             heard=heard)

    @staticmethod
    def _queue_picks(item: dict, parts):
        """The per-part picks of a several-part answer as a list of
        `(option, text)`, or the refusal's words. Every part needs exactly
        one of an option within it or a one-line text."""
        questions = item.get("questions") or []
        if not questions:
            return "that question has one part; pick one of its options"
        every = "answer every part"
        if (not isinstance(parts, (list, tuple))
                or len(parts) != len(questions)):
            return every
        picks = []
        for part, pick in zip(questions, parts):
            try:
                option, text = pick
                option = int(option or 0)
                text = str(text or "").strip()
            except (TypeError, ValueError):
                return every
            if bool(option) == bool(text):
                return every
            if option and not 1 <= option <= len(part["options"]):
                return every
            if text:
                if len(text) > chief.MAX_ANSWER_CHARS:
                    return (f"keep each answer under "
                            f"{chief.MAX_ANSWER_CHARS} characters")
                if any(ord(c) < 32 or ord(c) == 127 for c in text):
                    return "each answer must be one line"
            picks.append((option, text))
        return picks

    async def _queue_answer_item(self, item: dict, option: int, text: str,
                                 surface: str, bulk: bool = False,
                                 picks=None, heard=None) -> tuple:
        state = self._chief_state()
        questions = item.get("questions") or []
        if questions and picks is None:
            if not bulk:
                return False, ("This question has several parts. Answer it "
                               "on the Mac or update the phone.")
            picks = [(1, "")] * len(questions)
        if picks is not None:
            answer = chief.multi_answer_text(questions, picks)
        else:
            answer = chief.answer_words(item, option, text)
        if not answer:
            return False, "that is not one of its options"
        if picks is not None and len(
                chief.multi_reply_text(len(questions), answer)
        ) > self.MAX_REPLY_CHARS:
            return False, "keep the answers shorter: they must fit one reply"
        # Read on the live item as the answer is applied, with no await
        # before it leaves the queue: every chat answer passes here.
        if surface == "chat" and self._queue_hold_risky():
            self._queue_save()
            self._notify_board()
        # The person's own proved line is the one exception, and it is spent in
        # the same step the question leaves the queue.
        if (surface == "chat" and chief.chat_risky(item)
                and not self._chief_waiting_spend(item, option, picks, text,
                                                  heard)):
            return False, chief.CHAT_RISKY_REFUSAL
        asks = state.get("open_asks") or []
        if item not in asks:
            return False, "that question is no longer waiting"
        position = asks.index(item)
        stand_by = (picks is None and not text
                    and 1 <= option <= len(item.get("options") or [])
                    and item["options"][option - 1].get("label") == chief.STAND_BY)
        asks.remove(item)
        ident = item.get("id")
        was_snoozed = ident in (state.get("snoozed") or {})
        until = state.setdefault("snoozed", {}).pop(ident, None)
        answering = state.setdefault("answering", set())
        answering.add(ident)           # the cards sweep must not re-derive it
        state.setdefault("withdrawn", set()).discard(ident)
        self._queue_save()
        self._notify_board()
        record = {
            "to": "queue", "item": item, "position": position,
            "until": until, "surface": surface,
            "pick": {
                "option": option, "typed": bool(text), "bulk": bool(bulk),
                "recommended": (all(o == 1 for o, _t in picks)
                                if picks is not None
                                else bool(not text and option == 1)),
                "other": (any(bool(t) for _o, t in picks)
                          if picks is not None else bool(text)),
                "parts": len(questions) or 1, "was_snoozed": was_snoozed}}
        routed = next((r for r in self._lead_routes.values()
                       if r.ask_id == ident), None) if ident else None
        if routed is not None:
            record["routed"] = routed.card_id
        queued = False
        try:
            # A card's answer keeps its own mark and Send again.
            with (contextlib.nullcontext() if item.get("source") == "card"
                  else steering.telling(record)):
                ok, detail = await self._queue_route(item, answer, stand_by)
            queued = (ok and detail == steering.STEER_QUEUED_NOTE
                      and bool(record.get("attached")))
        except Exception:
            logger.warning("a queued answer could not be delivered",
                           exc_info=True)
            ok, detail = False, "Dark Army could not deliver that answer"
        finally:
            if not queued:
                answering.discard(ident)
        if queued:
            state.setdefault("answering_items", {})[ident] = item
            return True, detail        # settled at its real ending
        return await self._queue_answer_settle(record, ok, detail)

    async def _queue_answer_settle(self, record: dict, ok: bool,
                                   detail: str) -> tuple:
        """The ending of an answer to a listed question: the question goes back
        with its number, or it is counted as answered. Called at once, or when
        an answer that waited has its real ending."""
        state = self._chief_state()
        item = record["item"]
        ident = item.get("id")
        pick = record.get("pick") or {}
        until = record.get("until")
        state.setdefault("answering", set()).discard(ident)
        if not ok:
            asks = state.setdefault("open_asks", [])
            if not any(a.get("id") == ident for a in asks):
                asks.insert(min(int(record.get("position") or 0), len(asks)),
                            item)
            if until is not None:
                state.setdefault("snoozed", {})[ident] = until
            self._queue_save()
            self._notify_board()
            return False, detail
        option = int(pick.get("option") or 0)
        typed = bool(pick.get("typed"))
        bulk = bool(pick.get("bulk"))
        self._waiting_numbers_change(waiting_numbers.drop, ident)
        self._confirm_prune()
        self._fix_answered(str(ident or ""), option=option, typed=typed,
                           bulk=bulk)
        await self._limits_answered(str(ident or ""), option=option,
                                    typed=typed, bulk=bulk)
        try:
            self.track_event("queue_item_answered", {
                "surface": str(record.get("surface") or "mac"),
                "lane": str(item.get("lane") or ""),
                "source": str(item.get("source") or ""),
                "recommended": bool(pick.get("recommended")),
                "other": bool(pick.get("other")),
                "bulk": bulk,
                "parts": int(pick.get("parts") or 1),
                "was_snoozed": bool(pick.get("was_snoozed")),
                "age_minutes": max(0, int((time.time()
                                           - float(item.get("at") or 0)) / 60))})
        except Exception:
            logger.debug("could not count a queued answer", exc_info=True)
        return True, detail or "answered"

    async def _queue_route(self, item: dict, answer: str,
                           stand_by: bool = False) -> tuple:
        """**The one routing point.** Where an answer goes, by who asked:
        a card's decision through its own answer box, the Chief Agent's decision
        typed into his chat, a Lead's question straight to that Lead
        (`chief.DELEGATE_ANSWER_ROUTE == "direct"`) or through him (`"chief"`).
        Every branch reuses a verb that runs on a person's press
        (`answer_card_decision`, `reply_to_session`, `_delegate_send`,
        `_delegate_queue`); none types on its own. `(ok, detail)`; a refusal
        puts the item back. A Lead whose tab has closed (or holds a new
        conversation) is answered through him, never in that tab."""
        source = item.get("source")
        bob = self._chief_session_id()
        question = str(item.get("question") or "")
        who = str(item.get("who") or "")
        if source == "card":
            ok, detail = await self.answer_card_decision(
                str(item.get("card_id") or ""), answer,
                str(item.get("full_question") or question))
            if ok and bob:
                self._chief_note(chief.queue_answer_line(who, question, answer))
            return ok, detail
        ident = str(item.get("id") or "")
        routed = next((r for r in self._lead_routes.values()
                       if r.ask_id == ident), None) if ident else None
        # A person-only route never goes back, and its hand-over is still
        # bound to the one card (`again`).
        give_back = (routed is not None
                     and not self._lead_route_person_only(routed))
        if source == "chief":
            if stand_by:
                return True, "standing by"
            if not bob and self._fix_question_answer(ident, answer):
                return True, "recorded"
            if not bob:
                return False, "the Chief Agent is not open"
            if item.get("questions"):
                with steering.composing():
                    ok, detail = await self.reply_to_session(
                        bob, chief.multi_reply_text(len(item["questions"]),
                                                    answer))
            else:
                with steering.composing():
                    ok, detail = await self.reply_to_session(
                        bob, chief.next_answer_text(question, answer))
            if ok and give_back:
                self._lead_route_back_to_chief(routed)
            return ok, detail
        target = str(item.get("target") or "mission")
        if chief.DELEGATE_ANSWER_ROUTE == "chief":
            if not bob:
                return False, "the Chief Agent is not open"
            with steering.composing():
                ok, detail = await self.reply_to_session(
                    bob, chief.relay_answer_text(who, question, answer))
            if ok and give_back:
                self._lead_route_back_to_chief(routed)
            return ok, detail
        sid = str(item.get("session_id") or "")
        entry = next((p for p in self._delegate_pool(target)
                      if p["session_id"] == sid), None)
        if (entry is None or item.get("gone")
                or self._asker_clearing(entry["tab"])):
            if not bob:
                return False, GONE_AND_NO_CHIEF_REFUSAL
            with steering.composing():
                ok, detail = await self.reply_to_session(
                    bob, chief.relay_answer_text(who, question, answer))
            if ok and give_back:
                self._lead_route_back_to_chief(routed)
            return ok, detail
        # The Lead gets the question back, as narrowly as the first time.
        again = {"route": routed.card_id} if routed is not None else {}
        text = chief.queue_answer_text(target, question, answer)
        if len(text) > self.MAX_REPLY_CHARS:
            return False, "that answer is too long to send"
        if self._delegate_free(entry, addressed=True):
            # Held until the typing lands, so a second answer to this Lead
            # joins its line instead of reading it free. Nothing is awaited
            # between the check and the add.
            taking = self._chief_state().setdefault("taking", set())
            taking.add(entry["tab"])
            stamp = self._permission_stamp(entry["tab"])
            try:
                ok, detail = await self._delegate_send(
                    bob, sid, target, text, entry["label"], kind="answer",
                    **again)
            finally:
                taking.discard(entry["tab"])
            if not ok and detail == session_io.PTY_DRAFT_REFUSAL:
                ok, detail = self._delegate_queue(
                    bob, target, entry["tab"], text, entry["label"],
                    kind="answer",
                    cards=self._permission_since(None, entry["tab"], stamp),
                    **again)
        else:
            ok, detail = self._delegate_queue(
                bob, target, entry["tab"], text, entry["label"],
                kind="answer", **again)
        if ok and give_back:
            self._lead_route_returned(routed, entry)
        if ok and bob:
            self._chief_note(chief.queue_answer_line(who, question, answer))
        return ok, detail

    def _chief_follow_up(self, state: dict, sid: str, now: float):
        """The live record of a hand-off whose first report is in, or `None`.
        A spent one is dropped: past the TTL, a prompt typed into the tab
        since, `chief.MAX_LATER_REPORTS` carried, or its row gone."""
        records = state.setdefault("follow_ups", {})
        rec = records.get(sid)
        # Held, not spent, while another session's message runs the turn.
        if rec is None or sid in self.__dict__.get("_peer_turn", ()):
            return None
        typed = self._unpeered(sid, int(
            (self.__dict__.get("_prompt_submits") or {}).get(sid, 0)), rec)
        if (now - rec["at"] > chief.DELEGATION_TTL_SECONDS
                or typed > rec["typed"]
                or rec["count"] >= chief.MAX_LATER_REPORTS
                or self._chief_row(sid)[0] is None):
            del records[sid]
            return None
        return rec

    def _turn_snagged(self, sid: str) -> bool:
        """A command of `sid`'s just failed and its turn goes on: the bucket
        reads `sleeping`, but nothing it has written yet is its report. A
        turn that ended parked is over, whatever failed in it."""
        state = self._session_states.get(sid) or {}
        return (state.get("state") == "confused"
                and bool(state.get("tool_snag"))
                and not state.get("turn_parked_at"))

    @staticmethod
    def _report_cards(record: dict) -> list:
        ids = [*(record.get("cards") or ()), record.get("card"),
               *(card for _, card in record.get("also") or ())]
        return [str(c) for c in ids if c]

    def _report_waits(self, record: dict, sid: str, row: dict,
                      words: str) -> bool:
        """Whether a Lead's report asks nothing and may wait for company.
        Recorded facts only, the first answer wins, any doubt is no. Loop."""
        if chief.asks(words) or record.get("route"):
            return False
        board = {str(c.get("id")): c for c in self._board_cards()}
        for cid in self._report_cards(record):
            card = board.get(cid)
            if card is None:
                continue
            health = card.get("run_health")
            if (self._merge_stopped(card) or self._card_stop_sig(card)
                    or board_queue.decision_pending(card)
                    or (isinstance(health, dict)
                        and health.get("class") == "worrying")):
                return False
        helpers = row.get("subagents")
        if (type(helpers) is int and helpers > 0
                and self._turn_parked_over(sid)):
            return True
        quiet = record.get("quiet")
        if quiet and all(
                self._card_moving(kind, board.get(str(cid or "")))
                for kind, cid in [(quiet, record.get("card")),
                                  *(record.get("also") or ())]):
            return True
        return bool(record.get("answered"))

    def _card_moving(self, kind: str, card: Optional[dict]) -> bool:
        """Whether the card a quiet milestone was about is going where the
        milestone sent it."""
        if card is None:
            return False
        if kind == "finished":
            return (self._queue_merge_underway(card)
                    or card.get("merge_state") == "merged"
                    or str(card.get("id") or "") in self._batch_holds())
        if kind == "planned":
            return (card.get("column_name") == "in_progress"
                    or card.get("queue_state") == "queued")
        return True

    def _chief_save_waiting(self, state: dict) -> None:
        """Save the lines when the waiting reports among them change."""
        held = tuple(str(x) for x in [*state["lines"],
                                      *(state.get("held_notes") or ())]
                     if isinstance(x, chief.Waiting))
        if held != state.get("waiting_saved", ()):
            state["waiting_saved"] = held
            self._chief_save_lines()

    def _chief_report_count(self, turn: str, waits: bool) -> None:
        """Count one delegate's report that went into Bob's briefing."""
        try:
            self.track_event("chief_report_carried",
                             {"turn": turn, "waits": waits})
        except Exception:
            logger.debug("could not count a carried report", exc_info=True)

    def _chief_answers(self, state: dict, now: float,
                       only: str = "") -> list:
        """Lines for delegations whose delegate has finished its turn. A
        report that is taken opens the tab's follow-up window."""
        lines = []
        for sid, d in list(state["delegations"].items()):
            if only and sid != only:
                continue
            row, bucket = self._chief_row(sid)
            if now - float(d.get("at") or 0) > chief.DELEGATION_TTL_SECONDS:
                state["delegations"].pop(sid, None)
                if d.get("route"):
                    self._lead_route_reported(d, sid, "", "", "")
                continue
            if row is None:
                continue
            if (sid in self._prompts_by_session() or self._questions.get(sid)
                    or self._unheard_shown(sid)):
                # Stopped mid-turn on a prompt or a dialog: what it has written
                # so far is not its report.
                d["seen_working"] = True
                d.pop("still_at", None)
                d.pop("over_at", None)
                continue
            if self._turn_snagged(sid):
                d["seen_working"] = True
                d.pop("still_at", None)
                d.pop("over_at", None)
                continue
            words = str(row.get("last_text") or row.get("last_summary") or "")
            if (self._handoff_policy().owns(sid)
                    and self._handoff_is_brief(sid, words)):
                # A move's brief, not the report owed. Once the move has
                # given up it is taken, or the tab stays held for hours.
                continue
            if d.get("midturn"):
                # Typed into a running turn: one that was just ending reads it
                # in the next, so its words count only once the turn has
                # stayed over.
                if bucket == "running" and not self._turn_parked_over(sid):
                    d["seen_working"] = True
                    d.pop("still_at", None)
                    d.pop("over_at", None)
                    continue
                if "over_at" not in d or d.get("over_words") != words:
                    d["over_at"], d["over_words"] = now, words
                if now - d["over_at"] < chief.ANSWER_SETTLE_SECONDS:
                    continue
            if bucket == "running":
                if not self._turn_parked_over(sid):
                    d["seen_working"] = True
                    d.pop("still_at", None)
                    continue
                # Its turn ended parked on background work (the bucket keeps
                # drawing it as working): the report is in once the words
                # are a new report, not the ones it held before the hand-off.
                if not (words and words != d.get("before")):
                    continue
                d["seen_working"] = True
            if not (words and words != d.get("before")):
                # The turn ended on the words it held before: no report. Give
                # the transcript a moment, then close the hand-off silently.
                if d.get("seen_working") and bucket != "running":
                    still = d.setdefault("still_at", now)
                    if now - float(still) >= chief.ANSWER_SETTLE_SECONDS:
                        state["delegations"].pop(sid, None)
                        self._chief_repeat_dropped("answer")
                        if d.get("route"):
                            self._lead_route_reported(d, sid, "", "", "")
                continue
            state["delegations"].pop(sid, None)
            submits = d.get("submits")
            if submits is not None and int(
                    (self.__dict__.get("_prompt_submits") or {}).get(sid, 0)
            ) > int(submits) + 1:
                # A later turn (the Lead's own check-in, or the person typing
                # to it) has replaced the reply to the Chief's message.
                logger.info("a Lead's later turn superseded its reply to "
                            "the Chief Agent (%s)", sid[:8])
                self._chief_repeat_dropped("tick")
                if d.get("route"):
                    self._lead_route_reported(d, sid, "", "", "")
                continue
            state["asked"][sid] = words
            state.setdefault("follow_ups", {})[sid] = {
                "target": d.get("target", "mission"), "at": now, "count": 0,
                "route": str(d.get("route") or ""),
                "cards": self._report_cards(d),
                # A parked turn's note is not the answer yet.
                "answered": not self._turn_parked_over(sid),
                "typed": int((self.__dict__.get("_prompt_submits")
                              or {}).get(sid, 0)),
                "peers": int(self.__dict__.get("_peer_submits", {})
                             .get(sid, 0))}
            holds: dict = {}
            made, owner = self._chief_report_lines(
                state, sid, d.get("target", "mission"), words,
                d.get("label", ""), str(d.get("route") or ""), now, holds)
            wrap = None
            if d.get("landed") and not chief.asks(words):
                # The merge was told already: the landing needs no turn of
                # its own.
                wrap = chief.Riding
            elif self._report_waits(d, sid, row, words):
                wrap = chief.Waiting
            if any(line.startswith("\u21a9") for line in made):
                self._chief_report_count("first", wrap is not None)
            if wrap is not None:
                made = [wrap(line) if line.startswith("\u21a9") else line
                        for line in made]
            lines.extend(made)
            item_id = ""
            if owner:
                if owner == "person":
                    route = self._lead_card_route(str(d.get("route") or ""))
                    item_id = self._chief_ask_open(
                        state, sid, d.get("target", "mission"),
                        d.get("label", ""), words, now,
                        card_id=route.card_id if route else "",
                        route_card=str(d.get("route") or ""),
                        hold_until=holds.get(sid, 0.0))
                self._chief_ask_carry(state, sid, words, "delegation")
            if d.get("route"):
                self._lead_route_reported(d, sid, words, owner, item_id)
        return lines

    def _chief_ask_carry(self, state: dict, sid: str, words: str,
                         via: str) -> None:
        """A closing question went into Bob's briefing: it is `carrying`
        until the briefing is delivered (`_chief_mark_delivered`), and
        counted anonymously."""
        digest = chief.ask_digest(words)
        if digest:
            state.setdefault("carrying", {})[sid] = digest
        try:
            self.track_event("chief_ask_carried", {"via": via})
        except Exception:
            logger.debug("could not count a carried question", exc_info=True)

    @staticmethod
    def _delegate_lines(target: str, words: str, label: str) -> list:
        """The report, and its question for Bob on its own line."""
        b = chief.ask_block(words)
        if b is None:
            return [chief.answer_line(target, words, label)]
        lines = []
        if words[:b.report_end].strip():
            lines.append(chief.answer_line(target, words[:b.report_end],
                                           label))
        lines.append(chief.ask_line(target, words, label))
        return lines

    def _question_owner(self, sid: str, words: str) -> str:
        """`chief.question_owner` with what Dark Army itself knows: whether it
        refused this tab for want of permission since its last hand-off.
        What the Scout Agent and the Delivery Agent ask is the Chief Agent's: he settles
        it or asks the person himself. The Scout Agent's words can be a stranger's, so
        his spending, deleting and publishing are the person's."""
        if self._is_scout_session(sid):
            return "person" if chief.names_risk(words) else "chief"
        if self._is_delivery_session(sid):
            return "chief"
        lead = self._lead_of(sid)
        refused = bool(lead) and lead[0] in (
            self._chief_state().get("lead_refused") or ())
        return chief.question_owner(words, refused, self._board_titles(),
                                    self._merge_card_stopped(sid, words))

    @staticmethod
    def _merge_stopped(card: dict) -> bool:
        """Whether a card has a STOP, a conflict or a failed check."""
        return (merges.stopped(card)
                or str(card.get("merge_state") or "")
                in chief._MERGE_STOP_WORDS)

    def _merge_card_stopped(self, sid: str, words: str) -> bool:
        """Whether the card a Lead asks about has a STOP, a conflict or a
        failed check: the cards its words name by title, else those it
        follows."""
        cards = self._board_cards()
        said = " ".join(str(words or "").split()).casefold()
        named = [c for c in cards
                 if len(str(c.get("title") or "")) >= chief.TITLE_PREFIX_CHARS
                 and " ".join(str(c.get("title")).split()).casefold() in said]
        if not named:
            lead = self._lead_of(sid)
            records = self._chief_state().get("coordinating") or {}
            followed = {cid for cid, rec in records.items()
                        if lead and rec.get("tab") == lead[0]}
            named = [c for c in cards if str(c.get("id") or "") in followed]
        return any(self._merge_stopped(c) for c in named)

    def _settle_line(self, target: str, words: str, label: str) -> str:
        """The line for a block the Chief Agent settles, counted."""
        titles = self._board_titles()
        if chief.asks_raise(words, titles):
            self._refuse_raise("report")
            return chief.settle_line(target, words, label, titles)
        b = chief.ask_block(words)
        marked = bool(b) and chief.SETTLE_MARKER.lower() in words[
            b.start:b.after].lower()
        why = ("merge" if chief.merge_owned(words, titles)
               else "marked" if marked else "permission")
        try:
            self.track_event("lead_question_settled", {"why": why})
        except Exception:
            logger.debug("could not count a settled question", exc_info=True)
        return chief.settle_line(target, words, label, titles)

    def _chief_report_lines(self, state: dict, sid: str, target: str,
                            words: str, label: str, route: str = "",
                            now: float = 0.0, holds: Optional[dict] = None
                            ) -> tuple:
        """`(lines, owner)`: the report and its question for Bob each on
        a line of its own. A reply Bob already has (`reported`) and a
        question already told for this tab (`told`) are held back. `owner`
        is `""` for no new question, else whose it is (`_question_owner`). A
        person's question that waits with him first puts its deadline in
        `holds[sid]` (`_queue_hold_until`)."""
        b = chief.ask_block(words)
        report = words if b is None else words[:b.report_end]
        lines = []
        if report.strip():
            digest = chief.report_digest(report)
            seen = state.setdefault("reported", {}).setdefault(sid, [])
            if digest in seen:
                self._chief_repeat_dropped("answer")
            else:
                lines.append(chief.answer_line(target, report, label))
                seen.append(digest)
                del seen[:-chief.MAX_REPORTED_PER_TAB]
        if b is None:
            return lines, ""
        if self._chief_is_told(state, sid, chief.ask_digest(words)):
            self._chief_repeat_dropped("question")
            return lines, ""
        owner = self._question_owner(sid, words)
        until = (self._queue_hold_until(sid, target, words,
                                        now or time.time(), route)
                 if owner == "person" else 0.0)
        if holds is not None:
            holds[sid] = until
        lines.append(self._settle_line(target, words, label)
                     if owner == "chief"
                     else self._queue_ask_line(sid, target, words, label, until))
        return lines, owner

    def _chief_asks(self, state: dict, baseline: bool = False,
                    now: float = 0.0,
                    only: str = "") -> list:
        """A delegate the person spoke to directly ends its turn on a
        question for Bob: carried to him once, as an urgent line. Delegations
        Bob made are `_chief_answers`'s.

        A tab whose turn ended parked on background work counts
        (`_turn_over`). The *baseline* pass, the first look after Bob appears
        or Dark Army restarts, carries a question he has not been told of —
        its digest is not in `state["delivered"]` — and only on a first run
        with no `chief-lines.json` (`seed_pending`) does it record the
        current ones as told and carry nothing.

        A later turn on a hand-off whose first report is in
        (`_chief_follow_up`) carries its report too, question or not; never
        on a baseline pass."""
        lines = []
        seed = baseline and bool(state.get("seed_pending", True))
        for target in chief.DELEGATES:
            for entry in self._delegate_pool(target):
                sid = entry["session_id"]
                if (not sid or sid in state["delegations"]
                        or (only and sid != only)):
                    continue
                row, bucket = self._chief_row(sid)
                if row is None or self._turn_snagged(sid) or (
                        bucket == "running"
                        and not self._turn_parked_over(sid)) \
                        or self._unheard_shown(sid):
                    continue
                words = str(row.get("last_text") or "")
                if words == state["asked"].get(sid):
                    continue
                if self._handoff_is_brief(sid, words):
                    state["asked"][sid] = words     # looked at once
                    continue
                rec = None if baseline else self._chief_follow_up(
                    state, sid, now or time.time())
                if rec is not None and (sid in self._prompts_by_session()
                                        or self._questions.get(sid)):
                    # Stopped mid-turn: what it wrote so far is not a report.
                    continue
                state["asked"][sid] = words
                if rec is not None and words:
                    holds: dict = {}
                    made, owner = self._chief_report_lines(
                        state, sid, target, words, entry["label"],
                        str(rec.get("route") or ""), now, holds)
                    if any(line.startswith("\u21a9") for line in made):
                        waits = self._report_waits(rec, sid, row, words)
                        if waits:
                            made = [chief.Waiting(line)
                                    if line.startswith("\u21a9") else line
                                    for line in made]
                        if not self._turn_parked_over(sid):
                            rec["answered"] = True
                        rec["count"] += 1
                        self._chief_report_count("later", waits)
                    lines.extend(made)
                    if owner == "person":
                        self._chief_ask_open(
                            state, sid, target, entry["label"], words,
                            now or time.time(),
                            route_card=rec.get("route", ""),
                            hold_until=holds.get(sid, 0.0))
                    if owner:
                        self._chief_ask_carry(state, sid, words, "follow_up")
                    continue
                if not chief.asks(words):
                    continue
                digest = chief.ask_digest(words)
                # One question reaches him once per tab, whatever the report
                # above it says today (a Lead's check-in rewrites the report
                # and repeats the question).
                if self._chief_is_told(state, sid, digest):
                    if not baseline:
                        self._chief_repeat_dropped("question")
                    continue
                if baseline:
                    if seed:
                        state.setdefault("delivered", {})[sid] = digest
                        self._chief_mark_told(state, sid, digest, save=False)
                        continue
                    idle = row.get("idle_seconds")
                    if isinstance(idle, (int, float)) and \
                            idle > chief.DELEGATION_TTL_SECONDS:
                        continue
                if self._question_owner(sid, words) == "chief":
                    lines.append(self._settle_line(
                        target, words, entry["label"]))
                else:
                    at = now or time.time()
                    until = self._queue_hold_until(sid, target, words, at)
                    lines.append(self._queue_ask_line(
                        sid, target, words, entry["label"], until))
                    self._chief_ask_open(state, sid, target, entry["label"],
                                         words, at, hold_until=until)
                self._chief_ask_carry(
                    state, sid, words, "after_restart" if baseline else "direct")
        return lines

    def _chief_collect_before_move(self, sid: str) -> None:
        """Before a move's ask is typed into `sid`: take the report or the
        question its finished turn left on the row. The ask's turn and the
        brief replace those words, and the next pass may only come then.
        Nothing while he is not alive or not yet baselined: the lines would
        be dropped. Loop."""
        bob = self._chief_session_id()
        state = self._chief_state()
        if not bob or state["sid"] != bob or state["cards"] is None:
            return
        now = time.time()
        lines = self._chief_answers(state, now, only=sid)
        lines += self._chief_asks(state, now=now, only=sid)
        if lines:
            self._chief_gather(state, lines, now)
            self._chief_save_waiting(state)
            self._chief_nudge()

    def _chief_allow_own_prompt(self, sid: str) -> None:
        """A move's ask landed in `sid`: Dark Army's own prompt, so a report
        still owed there is not superseded by it (as `_lead_wait_nudge`)."""
        state = self._chief_state()
        for mark, key in ((state["delegations"].get(sid), "submits"),
                          (state.setdefault("follow_ups", {}).get(sid),
                           "typed")):
            if mark and mark.get(key) is not None:
                mark[key] += 1

    async def _chief_pass(self, now: float) -> None:
        """One look. Pure bookkeeping until a push is due."""
        if self._quiet_hold():
            return
        try:
            # First, and whether or not he is here.
            self._queue_holds_check(now)
        except Exception:
            logger.warning("could not check the held questions",
                           exc_info=True)
        state = self._chief_state()
        bob = self._chief_session_id()
        first = state["sid"] != bob or state["cards"] is None
        cards = chief.latch_pressable(
            None if first else state["cards"], chief.card_marks(
                (getattr(self, "_board_state", None) or {}).get("cards") or []))
        self._chief_asks_sweep(state, now, bob)
        self._prune_cancelled(state)
        # Before this turn's new question is added.
        self._queue_withdrawals(state)
        self._queue_cards_sweep(state, now)
        await self._queue_ready_sweep(state)
        self._queue_snooze_sweep(state, now)
        self._confirm_prune()
        await self._queue_names_read()
        try:
            await self._permission_sweep(state, now)
        except Exception:
            logger.warning("could not sweep the Leads' cards", exc_info=True)
        skip = self._mission_session_ids() | ({bob} if bob else set())
        agents = getattr(self, "_agents_snapshot_cache", None) or {}
        asks = chief.asks_by_session(self._permission_snapshot())
        wait = chief.waiting_marks(agents, skip=skip, asks=asks)
        # What each is stopped on: a new ask in a wait he was told of is
        # told, the same one is not. Memory only.
        asks_before = state.get("wait_asks")
        state["wait_asks"] = chief.ask_ids(agents, asks)
        if not bob:
            # Nobody to tell: keep the baseline current, gather nothing. The
            # questions waiting on the person stay (a legacy Next is retired in the
            # sweep above).
            # What was gathered and not delivered is not told: the next
            # baseline, with him back, carries it again.
            held = chief.fold_equal(
                (state.get("held_notes") or [])
                + self._undelivered_answers(state))
            # Over the limit, a line said once goes before any answer.
            for line in [x for x in held if chief.is_said_once(x)][
                    :max(0, len(held) - MAX_HELD_NOTES)]:
                held.remove(line)
            state["held_notes"] = held[-MAX_HELD_NOTES:]
            state.setdefault("carrying", {}).clear()
            state.pop("carrying_stops", None)
            self._drop_listed_stops(state)
            self._lead_route_chief_check(now)
            state.update(sid="", cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0, line_at={}, idle_leads={},
                         held_slots={}, rest_spells={}, rest_look=False)
            self._chief_save_waiting(state)
            return
        # A waiting hand-off restored from `chief-lines.json` is resumed now
        # that he is alive, and not before.
        self._chief_resume_lines(bob)
        reread = await self._rules_line_due(state, bob, now)
        if state["sid"] != bob or state["cards"] is None:
            answers = self._undelivered_answers(state)
            state.update(sid=bob, cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0, line_at={}, sent_at=now, idle_leads={},
                         held_slots={}, held_told={}, rest_spells={})
            state.setdefault("carrying", {}).clear()
            carried = self._chief_asks(state, baseline=True, now=now)
            carried += state.pop("held_notes", []) + answers + reread
            state["held_notes"] = []
            # What stopped while he was away is in no later diff.
            state.pop("carrying_stops", None)
            carried += self._carry_stops(state, cards)
            self._chief_gather(state, carried, now)
            self._chief_save_waiting(state)
            if state.get("seed_pending", True):
                state["seed_pending"] = False
                self._chief_save_lines()
            return
        self._queue_remind(state, now)
        # A routed question that reached the person is not told the Chief
        # Agent a second time.
        wait = {sid: mark for sid, mark in wait.items()
                if sid not in self._lead_route_persons()}
        coord_lines, routed = self._coordination_pass(state, wait, now, bob)
        try:
            self._deploy_ask_pass(state, now, bob)
        except Exception:
            logger.warning("could not hand on a deploy's question",
                           exc_info=True)
        # An old Done card on the frame only for a queue item's Open button
        # is not a new card.
        before = dict(state["cards"])
        for card in (getattr(self, "_board_state", None) or {}).get("cards") or ():
            cid = str(card.get("id") or "")
            if card.get("queue_kept") and cid in cards:
                before.setdefault(cid, cards[cid])
        # A reminder he was told of is, to him, still the same wait.
        reminders = self.__dict__.get("_reminders") or {}
        quiet = {sid: mark for sid, mark in wait.items()
                 if (reminders.get(sid) or {}).get("told") == bob
                 and self._wait_cause(sid) == "asked"}
        lines, _ = chief.diff(before, cards,
                              {**state["wait"], **routed, **quiet}, wait,
                              followed=self._compose_card_leads(),
                              asks_before=asks_before,
                              asks_now=state["wait_asks"])
        lines = self._carry_new_stops(state, cards, lines)
        # Two lines that only inform him (an idle Lead, a run place held with
        # no work): nothing is typed into any session because of them.
        held_lines = self._held_slot_pass(state, now, bob)
        self._lead_rest_pass(state, wait, now)
        idle_lines = self._idle_lead_pass(state, wait, now)
        waiting_lines = self._held_lines_pass(state, now)
        lines = coord_lines + waiting_lines + held_lines + idle_lines + lines
        answered = self._chief_answers(state, now)
        lines = answered + self._chief_asks(state, now=now) + lines
        # After the answers: a turn that just ended is judged before a clock.
        lines += self._lead_route_pass(state, now, bob)
        notes, state["held_notes"] = state.get("held_notes") or [], []
        lines += notes + reread
        # The waits this look found, for the log line once he is told.
        fresh = [
            sid for sid in wait
            if (sid not in state["wait"] and sid not in quiet)
            or ((asks_before or {}).get(sid) and state["wait_asks"].get(sid)
                and asks_before[sid] != state["wait_asks"][sid])]
        state.setdefault("told_wait", set()).update(fresh)
        for sid in fresh:
            if sid in reminders and self._wait_cause(sid) == "asked":
                reminders[sid]["pending"] = True
        state["cards"], state["wait"] = cards, wait
        self._chief_gather(state, lines, now)
        self._chief_save_waiting(state)
        if (not state["lines"]
                or bob in self.__dict__.get("_rules_reopening", ())
                or self._rules_still_opening(bob)):
            return
        due, made_due = self._chief_due(state, now)
        if due > now or self._handoff_holds(bob):
            return                      # the lines stay gathered
        batch = list(state["lines"])
        ruled = state.setdefault("ruled", {}).get(bob)
        rules = ruled is None or now - ruled >= chief.RULE_REPEAT_SECONDS
        text, left = chief.compose(
            batch, rules=rules, waited=state.get("answer_waited") or "",
            waiting=chief.waiting_line(self.chief_queue_awake(),
                                       *self.open_asks_for_person(),
                                       press=bool(self._confirm_rows())))
        delivered = await self._chief_deliver(bob, text)
        if not delivered:
            logger.info("the Chief Agent could not be briefed (%s)", bob[:8])
            return
        for sid in sorted(state.pop("told_wait", ())):
            if (reminders.get(sid) or {}).pop("pending", False):
                reminders[sid]["told"] = bob
            if sid in wait:
                # `tools/needs_you_audit.py` counts these.
                logger.info("Needs-you told for %s", sid[:12])
        # `compose` folds equal lines, so a line left over is told by its
        # words without the count.
        kept = {chief.split_times(x)[0] for x in left}
        told = [base for base in (chief.split_times(x)[0] for x in batch)
                if base not in kept]
        self._standing_briefed(told)
        self._mark_stops_told(state, told)
        if chief.RULES_LINE in told:
            state["rules_told"] = True
        # The short head may have stood in for the rules (`chief.compose`).
        if chief.ASK_RULE in text.split("\n", 1)[0]:
            state["ruled"] = {bob: now}
        answers_left = [x for x in left if chief.wake_class(x) == "soon"]
        oldest = next((chief.split_times(x)[0] for x in
                       chief.answer_order(chief.fold_equal(batch))), "")
        state["answer_waited"] = oldest if oldest in kept else ""
        try:
            self._log_event(
                "chief_briefing_sent", project="", title="", card_id="",
                session_id=bob, nickname="",
                detail={"state": "urgent" if any(
                            chief.wake_class(x) in ("now", "soon")
                            for x in batch) else "digest",
                        "kind": _BRIEFING_KINDS[made_due],
                        "count": len(told), "kept": len(answers_left)})
        except Exception:
            logger.debug("could not log a briefing", exc_info=True)
        # What had no room, and a line noted while the briefing was being
        # typed, stay for the next one.
        # By count, not place: a released hold takes its line out meanwhile.
        unsent, late = list(batch), []
        for line in state["lines"]:
            if line in unsent:
                unsent.remove(line)
            else:
                late.append(line)
        # `left` may hold that line too.
        left = [x for x in left if x not in unsent]
        state.update(lines=[], urgent=False, first_at=0.0, line_at={},
                     sent_at=now)
        self._chief_gather(state, left + late, now)
        if any(chief.wake_class(x) == "news" for x in left):
            # It had no room: soon, not another ten minutes.
            state["line_at"]["news"] = (now - chief.NEWS_SECONDS
                                        + chief.SOON_SECONDS)
        # Saved when an answer starts to wait and when the last one is sent.
        had_left = state.get("answers_left")
        state["answers_left"] = answers_left
        if answers_left or had_left:
            self._chief_save_lines()
        self._chief_save_waiting(state)
        # A question left for the next briefing is not told yet.
        if not any(str(line).startswith("\u2753") for line in left):
            self._chief_mark_delivered(state)

    async def _chief_deliver(self, bob: str, text: str) -> bool:
        """Put one briefing in front of Bob: the channel when his session has
        one, else typed into the terminal Dark Army hosts for him, the line
        Comm types into. His tab is never started with the channel flag, so
        the channel alone dropped every briefing — a delegate's question
        included — and nothing reached him (20 Dec 2026). A typed line that
        is refused (a permission prompt or a question open) is tried again
        on the next tick: the lines stay gathered."""
        if await self.push_channel_event(bob, text, {"kind": "fleet"}):
            return True
        ok, detail = await self._chief_line(
            "chief_briefing", bob, text, "briefing")
        if not ok:
            logger.info("the Chief Agent's briefing was not typed (%s)", detail)
        return bool(ok)

    def _chief_nudge(self) -> None:
        """Something happened (a new agents snapshot, a board publish): look
        now. On the loop only (both pushes are)."""
        wake = self.__dict__.get("_chief_wake")
        if wake is not None:
            wake.set()

    def _chief_wait_seconds(self, now: float):
        """How long the briefer may sleep without an event: `None` (until
        one) while nothing waits; else until gathered lines are due (a
        refused typing retried every `TICK_SECONDS`) or a hand-off whose turn
        ended on old words is to be closed."""
        state = self._chief_state()
        waits = []
        if state["lines"]:
            due, _ = self._chief_due(state, now)
            waits.append(max(chief.TICK_SECONDS, due - now))
        if state.get("sid"):
            told = state.get("held_told") or {}
            for tab, items in (state.get("queued") or {}).items():
                rec = told.get(tab)
                if not items or (rec and rec["n"] >= 2):
                    continue
                if rec:
                    left = rec["at"] + chief.HELD_LINE_AGAIN_SECONDS - now
                else:
                    left = (min(float(e.get("at") or now) for e in items)
                            + chief.HELD_LINE_SECONDS - now)
                waits.append(max(1.0, left) if left > 0
                             else chief.TICK_SECONDS)
        # The hour and a closed tab's second look need no event to come.
        unreminded = self._queue_unreminded(state)
        if unreminded and self._chief_session_id():
            due = min(self._queue_due_at(a) for a in unreminded)
            waits.append(max(chief.TICK_SECONDS, due - now + 1))
        if state.get("sid"):
            # Nothing marks the end of a Lead's ten quiet minutes.
            for spell in (state.get("rest_spells") or {}).values():
                if not spell["told"]:
                    waits.append(max(1.0, spell["since"]
                                     + chief.IDLE_LEAD_SECONDS - now))
            if state.get("rest_look"):
                waits.append(chief.TICK_SECONDS)
        if state.get("gone_seen") or state.get("lead_missing"):
            waits.append(chief.TICK_SECONDS)
        if state.get("sid"):
            route_wait = self._lead_route_wait_seconds(now)
            if route_wait is not None:
                waits.append(route_wait)
            coord = state.get("coordinating") or {}
            seen_at = state.get("card_seen_at") or {}
            queued_ids = {a.get("id") for a in state.get("open_asks") or []}
            waits.extend(
                max(1.0, at + chief.LEAD_ANSWER_SECONDS - now)
                for ident, at in seen_at.items()
                if coord and ident not in queued_ids
                and at + chief.LEAD_ANSWER_SECONDS > now)
        for rec in (state.get("coordinating") or {}).values():
            seen = rec.get("stop_seen")
            if seen and state.get("sid"):
                left = float(seen[1]) + chief.STOP_SETTLE_SECONDS - now
                # Overdue means the tab could not take it: look again later.
                waits.append(max(1.0, left) if left > 0
                             else chief.TICK_SECONDS)
        for d in state["delegations"].values():
            if d.get("over_at"):
                left = float(d["over_at"]) + chief.ANSWER_SETTLE_SECONDS - now
                waits.append(max(1.0, left) if left > 0
                             else chief.TICK_SECONDS)
            if d.get("still_at"):
                waits.append(max(1.0, float(d["still_at"])
                                 + chief.ANSWER_SETTLE_SECONDS - now))
        return min(waits) if waits else None

    async def _chief_briefer(self) -> None:
        """The briefing's look. Only in the run path. A pass when something
        happens (`_chief_nudge`: the agents snapshot, the board publish);
        a clock runs only while lines wait to go out or to be retried."""
        wake = self.__dict__["_chief_wake"] = asyncio.Event()
        try:
            self._queue_holds_arm(time.time())
        except Exception:
            logger.warning("could not arm the held questions",
                           exc_info=True)
        while True:
            # Cleared before the pass: a wake raised while it runs is kept.
            wake.clear()
            try:
                await self._chief_pass(time.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("chief briefing pass failed; continuing",
                               exc_info=True)
            wait = self._chief_wait_seconds(time.time())
            try:
                if wait is None:
                    await wake.wait()
                else:
                    await asyncio.wait_for(wake.wait(), wait)
                # A burst of events is one look, not one look each.
                await asyncio.sleep(chief.WAKE_SETTLE_SECONDS)
            except asyncio.TimeoutError:
                pass


class _ChatNamer:
    """One page's namer: `prepare` asks git once for the page's commit codes,
    then the call answers one turn's `names`."""

    def __init__(self, daemon, root: str, tabs: dict, card_of,
                 board_plans: dict) -> None:
        self._daemon = daemon
        self._root = root
        self._tabs = tabs
        self._card_of = card_of
        self._board_plans = board_plans
        self._plans = None

    def prepare(self, values: list) -> None:
        """One git read for every commit code in `values`: words, and card
        shapes whose strings are read too."""
        try:
            texts: list = []
            _strings(values, texts)
            wanted = [
                code for code in chat_names.commit_codes(*texts)
                if not (len(code) in (8, 32) and self._card_of(code))
                and code not in self._tabs]
            self._daemon._read_commit_names(self._root, wanted)
        except Exception:
            logger.debug("could not read a page's commits", exc_info=True)

    def _plan(self, name: str):
        card = self._board_plans.get(name)
        if card is not None:
            return card
        if self._plans is None:
            self._plans = {}
            store = self._daemon._board
            if store is not None:
                for row in store.plans_index_rows():
                    path = str(row.get("plan_path") or "")
                    self._plans.setdefault(path.rsplit("/", 1)[-1], row)
        return self._plans.get(name)

    def _commit(self, code: str):
        # What `prepare` read, never another git: one process per page.
        return self._daemon._commit_names().get((self._root, code))

    def __call__(self, turn: dict) -> list:
        try:
            texts = [turn.get("text"), turn.get("brief")]
            _strings(turn.get("shape"), texts)
            return chat_names.names_in(texts, chat_names.Lookup(
                card=self._card_of, plan=self._plan, commit=self._commit,
                tabs=self._tabs))
        except Exception:
            logger.debug("could not name a turn's codes", exc_info=True)
            return []


def _strings(value, out: list) -> None:
    """Every string a shape holds: a card draws more than the turn's words."""
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            _strings(item, out)
    elif isinstance(value, list):
        for item in value:
            _strings(item, out)
