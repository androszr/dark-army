"""`LeadRouteMixin`: a card agent's question marked routine, parked on the
card or asked in a pop-up, goes to its Lead first, then the Chief Agent, then
the person (`docs/chief-agent.md`, *A card's question goes to its Lead first*;
the rule itself is `lead_route.py`). Every other question is the person's.

`_lead_may_deliver` is the one rule for every Lead act on a card agent: at the
press, again in the steering lane and once more before the keys.

Everything here runs on the daemon loop and nothing awaits between a reading
and the change made from it. Opening, climbing, closing and raising a route
type nothing: the lines to a Lead and to the Chief Agent leave in the
briefing pass (`_lead_route_pass`). The executor reads only the plain string
`state["with_who"]` and the rebound set `_lead_quiet_cards`. The record is
memory only; `with_who` is saved with the session, and the tick raises
whatever lost its record.
"""

from __future__ import annotations

import asyncio
import logging
import time

from . import (board_queue, chief, decision_delivery, goals, lead_route as lr, limit_resume,
               origin, route_push, session_io, session_stats, steering)
from . import daemon_answer_ending
from .board import MAX_DECISION_CHARS
from .session_stats import closing_words, standing_closing

logger = logging.getLogger(__name__)

#: The row's word for the second step.
CHIEF_WORD = "Chief"

#: Who a note says it is from when the Chief Agent sends it himself.
CHIEF_LABEL = "the Chief Agent"

#: The refusals that mean a question of the person's is behind them.
_QUESTION_REASONS = ("question_open", "asked_earlier", "unmarked",
                     "person_turn", "persons", "security")

#: The stamped origins of a card's review sessions.
_REVIEW_ORIGINS = ("card-review", "card-review-merge")

#: How long after a stop whose words could not be read they are read again,
#: one wait after the other.
STOP_REREAD_SECONDS = (2.0, 10.0, 30.0)
_LIVE_STATES = ("working", "thinking")


#: What one stop's reading sets, kept together so a reread undoes all of it.
_STOP_KEYS = ("open_ask", "asked_since", "open_ask_words", "open_ask_rule",
              "asked_on")


def _recheck_read(path: str):
    """The last closing of the transcript that asks, `Match()` when none ever
    did, `None` when that cannot be told: the last turn's words unreadable
    included."""
    if session_stats.standing_closing(path) is None:
        return None
    closings = session_stats.turn_closings(path)
    if not closings:
        return None
    for words in reversed(closings):
        match = lr.closing_match(words)
        if match.rule:
            return match
    return lr.Match()


class LeadRouteMixin:
    """Mixed into `BobDaemon`."""

    # --- reading ----------------------------------------------------------

    @property
    def _lead_routes(self) -> dict:
        """`{card_id: Route}`."""
        return self.__dict__.setdefault("_lead_route_map", {})

    @property
    def _lead_acts(self) -> dict:
        """`{card session id: when a Lead last acted on it}`."""
        return self.__dict__.setdefault("_lead_act_map", {})

    def _lead_session_routes(self, session_id: str) -> list:
        return [r for r in self._lead_routes.values()
                if r.session_id == session_id]

    def _lead_card_route(self, card_id: str, tab: str = ""):
        """The quiet route on `card_id` (the Lead's own `tab` when named)."""
        r = self._lead_routes.get(card_id)
        if (r is not None and r.stage in lr.QUIET_STAGES
                and (not tab or r.tab == tab)):
            return r
        return None

    def _lead_routes_with(self, tab: str) -> list:
        return [r for r in self._lead_routes.values()
                if r.stage == lr.STAGE_LEAD and r.tab == tab]

    def _lead_route_persons(self) -> set:
        """Sessions whose routed question reached the person."""
        return {r.session_id for r in self._lead_routes.values()
                if r.stage == lr.STAGE_PERSON}

    def _lead_route_linked(self, ask_id: str) -> bool:
        return bool(ask_id) and any(
            r.ask_id == ask_id for r in self._lead_routes.values())

    def _lead_decision_due(self, card: dict) -> bool:
        """`decision_due` as published: false while the decision is quiet."""
        return board_queue.decision_pending(card) and str(
            card.get("id") or "") not in (
                getattr(self, "_lead_quiet_cards", None) or frozenset())

    def _lead_board_card(self, session_id: str, card_id: str = ""):
        """The card this session is planning, or the In progress card it is
        working, or `None`."""
        from .daemon import _ACTIVE_CARD_LINKS
        for card in self._lead_session_cards(session_id):
            if card_id and str(card.get("id")) != card_id:
                continue
            if lr.card_session(card)[1] == lr.RUN_PLAN or (
                    card.get("column_name") == "in_progress"
                    and card.get("link_state") in _ACTIVE_CARD_LINKS
                    and str(card.get("kind") or "") != goals.KIND_GOAL):
                return card
        return None

    @property
    def _lead_dialogs(self) -> dict:
        """`{session id: (dialog id, routine)}` for the pop-up standing."""
        return self.__dict__.setdefault("_lead_dialog_map", {})

    def _lead_session_cards(self, session_id: str) -> list:
        """Every card the published board links to this session."""
        return [c for c in (getattr(self, "_board_state", None) or {}).get(
            "cards") or () if isinstance(c, dict) and session_id
                and lr.card_session(c)[0] == session_id]

    def _lead_unmarked_pending(self, session_id: str, card=None) -> bool:
        """Whether **any** card of this session holds a parked question that
        is not its agent's routine one."""
        cards = self._lead_session_cards(session_id) + ([card] if card else [])
        return any(
            board_queue.decision_pending(c)
            and (not board_queue.decision_marked(c)
                 or lr.screen_decision(str(c.get("decision_question") or ""),
                                       MAX_DECISION_CHARS))
            for c in cards)

    def _lead_dialog_id(self, session_id: str) -> str:
        for held in (getattr(self, "_pending_questions", None),
                     self.__dict__.get("_questions")):
            reading = (held or {}).get(session_id)
            if reading:
                return str(reading.get("id") or "")
        return ""

    def _lead_dialog_reason(self, session_id: str, dialog: str) -> str:
        """Why the pop-up `dialog` is the person's now, `""` when a Lead may
        choose in it."""
        try:
            if (self._session_provider(session_id) in ("grok", "codex")
                    or session_id.startswith("codex:")):
                return "unmarked"
            if session_id in self._prompts_by_session():
                return "permission"
            if not dialog or self._lead_dialog_id(session_id) != dialog:
                return "changed"
            if self._lead_dialogs.get(session_id) != (dialog, True):
                return "unmarked"
            # One pop-up of a session planning several cards covers them all:
            # it is the person's.
            planning = [c for c in self._lead_session_cards(session_id)
                        if lr.card_session(c)[1] == lr.RUN_PLAN]
            if len(planning) > 1 or any(c.get("batch_id") for c in planning):
                return "unmarked"
            return "unmarked" if self._lead_unmarked_pending(session_id) else ""
        except Exception:
            logger.warning("a pop-up could not be screened", exc_info=True)
            return "unreadable"

    def _lead_errored(self, session_id: str) -> bool:
        """The agent is on an error or a usage limit: the person's to see."""
        state = self._session_states.get(session_id) or {}
        note = self._active_notifications.get(session_id)
        return (state.get("state") == "error"
                or limit_resume.is_limit_card(note)
                or (note or {}).get("hook") == "StopFailure")

    def _lead_routes_to_person(self, session_id: str) -> None:
        """Every question of this session still quiet is the person's; a row
        that must rise does so at its next stop."""
        for route in self._lead_session_routes(session_id):
            self._lead_route_to_person(route, "person_only", raise_now=False)

    def _lead_may_route(self, session_id: str, msg: dict) -> bool:
        state = self._session_states.get(session_id)
        if state is None or not lr.routable(state.get("turn_by")):
            return False
        provider = self._session_provider(session_id) or msg.get("provider")
        if provider in ("grok", "codex") or msg.get("provider") in (
                "grok", "codex"):
            return False
        if msg.get("hook") == "StopFailure" or state.get("state") == "error":
            return False
        if session_id in self._prompts_by_session():
            return False
        if limit_resume.is_limit_card(
                self._active_notifications.get(session_id)):
            return False
        bob = self._chief_session_id()
        return bool(bob) and self.__dict__.get("_chief_wake") is not None \
            and session_id != bob \
            and session_id not in self._mission_session_ids()

    # --- whose question it is -----------------------------------------------

    def _lead_decision_reason(self, card: dict) -> str:
        """Why the card's parked question is the person's, `""` when a Lead or
        the Chief Agent may answer it **now**. Only a pending question its
        session marked routine passes, and then only past the word screen. Any
        failure to read it says no."""
        try:
            sid = str((card or {}).get("session_id") or "")
            if not sid or not board_queue.decision_marked(card):
                return "unmarked"
            if (self._session_states.get(sid) or {}).get("turn_by") == "person":
                return "person_turn"
            if (self._session_provider(sid) in ("grok", "codex")
                    or sid.startswith("codex:")):
                return "unmarked"
            if sid in self._prompts_by_session():
                return "permission"
            if self._lead_dialog_open(sid):
                return "question_open"
            return lr.screen_decision(str(card.get("decision_question") or ""),
                                      MAX_DECISION_CHARS)
        except Exception:
            logger.warning("a question could not be screened", exc_info=True)
            return "unreadable"

    def _lead_dialog_open(self, session_id: str) -> bool:
        return bool(
            (getattr(self, "_pending_questions", None) or {}).get(session_id)
            or (self.__dict__.get("_questions") or {}).get(session_id))

    def _lead_row_red(self, session_id: str) -> bool:
        """Whether the person is being asked on this session's row. Read
        without the anti-flap clock, which would hide a fresh wait."""
        if session_id in self._active_notifications:
            return True
        state = self._session_states.get(session_id) or {}
        return session_stats.categorize(
            state.get("state"), len(state.get("subagents") or ()), False,
            with_who=bool(state.get("with_who"))) == "waiting"

    def _lead_at_work(self, session_id: str) -> bool:
        state = (self._session_states.get(session_id) or {}).get("state")
        return state in _LIVE_STATES and not self._turn_parked_over(session_id)

    def _lead_parked(self, session_id: str) -> bool:
        """A live agent whose turn ended only to wait on its own background
        work."""
        state = (self._session_states.get(session_id) or {}).get("state")
        return state in _LIVE_STATES and self._turn_parked_over(session_id)

    def _lead_review_session(self, card_id: str) -> str:
        """The session reviewing or merging this card now, `""` for none:
        the map `review_session_id` is published from, never the board. A
        joined card's reviewer is held under its group's first card."""
        cid = self._batch_head_id(card_id)
        entry = (getattr(self, "_consults", None) or {}).get(cid) or {}
        if (entry.get("purpose") not in ("review", "review_merge")
                or entry.get("ended") or entry.get("answering")):
            return ""
        sid = str(entry.get("session_id") or "")
        return sid if sid in self._session_states else ""

    def _lead_target(self, card: dict, target: str) -> tuple:
        """`(session id, run)` of the card's agent a message is for."""
        if target == lr.RUN_REVIEW:
            return (self._lead_review_session(str((card or {}).get("id")
                                                  or "")), lr.RUN_REVIEW)
        return lr.card_session(card)

    def _lead_act_record(self, lead_sid: str, action: str, card: dict,
                     args: dict) -> dict:
        """What one Lead act is bound to, as read at the press. It travels
        with the words and is saved with them."""
        target = (lr.RUN_REVIEW if action == "message"
                  and str(args.get("target") or "") == lr.RUN_REVIEW
                  else lr.TARGETS[0])
        sid = self._lead_target(card, target)[0]
        state = self._session_states.get(sid) or {}
        lead = self._lead_of(lead_sid)
        label = (str((lead or ("", "", ""))[2] or "")
                 or (CHIEF_LABEL if self._is_chief_session(lead_sid)
                     else "a Lead"))
        quote = str(args.get("persons_word") or "").strip()[:300]
        said = ""
        # A quote naming no question answers nothing: it goes with a note.
        if quote and action == "message" and not str(
                args.get("question") or "").strip():
            said, quote = quote, ""
        if quote:
            row = "word"
        elif action == "message":
            row = ("fact" if self._lead_at_work(sid) or self._lead_parked(sid)
                   else "work")
        else:
            row = action
        return {
            "act": action, "row": row, "lead": lead_sid,
            "target": target, "said": said,
            "label": label,
            "card_id": str((card or {}).get("id") or ""), "session": sid,
            "dialog": self._lead_dialog_id(sid),
            "stamp": board_queue.routine_stamp(
                str((card or {}).get("decision_question") or "")),
            "turn": int(state.get("turn_no") or 0), "quote": quote,
            "question": str(args.get("question")
                            or "")[:lr.MAX_QUOTED_CHARS],
        }

    def _lead_may_deliver(self, act, card=None) -> str:
        """Why a Lead's act is refused **now**, `""` to let it through, else a
        key of `lead_route.REFUSAL_WORDS`; any failure to read is a
        refusal."""
        try:
            why = self._lead_may_deliver_now(act, card)
            if why == "question_open" and self._lead_answer_owed(act, card):
                return "answer_unsent"
            return why
        except Exception:
            logger.warning("a Lead's act could not be judged", exc_info=True)
            return "unreadable"

    def _lead_answer_owed(self, act, card) -> bool:
        """A note to a card whose question the person has answered, the answer
        not yet with its agent, and no pop-up or prompt open."""
        sid = str((act or {}).get("session") or "")
        if not isinstance(act, dict) or act.get("act") != "message" \
                or sid in self._prompts_by_session() \
                or self._lead_dialog_open(sid):
            return False
        if card is None:
            cards = (getattr(self, "_board_state", None) or {}).get("cards")
            card = next((c for c in cards or () if isinstance(c, dict)
                         and str(c.get("id")) == act.get("card_id")), None)
        return bool(card and str(card.get("session_id") or "") == sid
                    and decision_delivery.not_arrived(card)
                    and not decision_delivery.own_words(card))

    def _lead_may_deliver_now(self, act, card) -> str:
        if not isinstance(act, dict) or not act.get("session"):
            return "unreadable"
        row, kind, sid = act["row"], act["act"], str(act["session"])
        cards = (getattr(self, "_board_state", None) or {}).get("cards") or ()
        if card is None:
            card = next((c for c in cards if isinstance(c, dict)
                         and str(c.get("id")) == act["card_id"]), None)
        if card is None:
            return "changed"
        target = act.get("target") or lr.TARGETS[0]
        session, run = self._lead_target(card, target)
        if session != sid:
            return "changed"
        if run == lr.RUN_PLAN and kind != "pick":
            return "unreadable"               # only `pick` reaches a planner
        if (self._session_provider(sid) in ("grok", "codex")
                or sid.startswith("codex:")):
            return "provider"
        if sid in self._prompts_by_session():
            return "permission"
        state = self._session_states.get(sid) or {}
        if row in ("pick", "answer") and state.get("turn_by") == "person":
            return "person_turn"
        if row == "word":
            return self._lead_word_reason(act, card, state)
        if int(state.get("turn_no") or 0) != act["turn"]:
            return "changed"
        if row == "fact" and self._lead_errored(sid):
            return "failed"
        if row in ("pick", "answer", "fact"):
            if self._lead_row_red(sid) or sid in self._lead_route_persons():
                return "question_open"
            if row != "fact" and self._turn_parked_over(sid):
                return "stopped"
        # A card's parked question is the building agent's: its review is
        # judged on its own, unless the review parked it.
        own = card if (target != lr.RUN_REVIEW or str(
            card.get("decision_session_id") or "") == sid) else None
        if self._lead_unmarked_pending(sid, own):
            return "unmarked"
        if row == "pick":
            return self._lead_dialog_reason(sid, str(act["dialog"]))
        if row == "answer":
            if state.get("asked_since") is not False:
                return "question_open"
            if act.get("written"):
                return "question_open" if self._lead_dialog_open(sid) else ""
            if board_queue.routine_stamp(str(
                    card.get("decision_question") or "")) != act["stamp"]:
                return "changed"
            return self._lead_decision_reason(card)
        if row == "fact":
            if self._turn_parked_over(sid):
                return self._lead_question_open(sid, state, own, parked=True)
            if self._lead_dialog_open(sid):
                return "question_open"
            return "" if state.get("state") in _LIVE_STATES else "stopped"
        if row == "work" and kind == "message":
            why = self._lead_question_open(sid, state, own)
            # A review takes a note or the person's answer, never work.
            if not why and target == lr.RUN_REVIEW:
                return "stopped"
            return why
        return "unreadable"

    def _lead_plain_pilot(self, sid: str) -> bool:
        """Whether this is a running goal's pilot with no decision parked on
        the goal or a step: its closing words are read as a report."""
        return (self._goal_pilot_idle(sid)
                and not any(self._lead_steps_pending(sid)))

    def _lead_question_open(self, sid: str, state: dict, card,
                            parked: bool = False) -> str:
        """R4a: why words for a stopped agent, or a parked one, are
        refused."""
        if self._lead_at_work(sid):
            return "changed"
        if state.get("state") == "confused" and state.get("tool_snag"):
            return "changed"                      # the turn goes on
        notification = self._active_notifications.get(sid)
        return lr.question_open(
            standing_closing(str(state.get("transcript_path") or "")), {
                "permission": sid in self._prompts_by_session(),
                "dialog": self._lead_dialog_open(sid),
                "pending": any(board_queue.decision_pending(c)
                               for c in self._lead_session_cards(sid)
                               + ([card] if card else [])),
                "failed": (state.get("state") == "error"
                           or limit_resume.is_limit_card(notification)
                           or (notification or {}).get("hook")
                           == "StopFailure"),
                "open_ask": state.get("open_ask"),
                "answered": self._lead_ask_answered(state),
                "pilot": self._lead_plain_pilot(sid)}, parked=parked)

    def _lead_refusal_match(self, act, why: str, card=None) -> lr.Match:
        """What the refusal `why` found, for the one reading it: the reply of
        a refused press and the line pushed to a Lead. Never raises, and never
        logged, counted or stored."""
        try:
            act = act if isinstance(act, dict) else {}
            sid = str(act.get("session") or "")
            state = self._session_states.get(sid) or {}
            if why == "asked_earlier":
                words = str(state.get("open_ask_words") or "")
                if not words:
                    return lr.Match()
                return lr.Match(str(state.get("open_ask_rule") or ""),
                                lr.clip_match(words))
            if why not in ("question_open", "unmarked"):
                return lr.Match()
            cards = self._lead_session_cards(sid)
            if card is None:
                card = next((c for c in (getattr(
                    self, "_board_state", None) or {}).get("cards") or ()
                    if isinstance(c, dict)
                    and str(c.get("id")) == act.get("card_id")), None)
            cards = cards + ([card] if card else [])
            parked = [c for c in cards if board_queue.decision_pending(c)]
            if why == "unmarked":
                parked = [c for c in parked
                          if not board_queue.decision_marked(c)
                          or lr.screen_decision(
                              str(c.get("decision_question") or ""),
                              MAX_DECISION_CHARS)]
            else:
                for held in (getattr(self, "_pending_questions", None),
                             self.__dict__.get("_questions")):
                    reading = (held or {}).get(sid)
                    if reading:
                        item = (reading.get("questions") or [reading])[0]
                        return lr.Match("asks", lr.clip_match(
                            item.get("text")))
            if parked:
                return lr.Match("asks", lr.clip_match(
                    parked[0].get("decision_question")))
            if why == "unmarked":
                return lr.Match()
            route = next(iter(self._lead_session_routes(sid)), None)
            if route is not None and route.ask:
                return lr.Match("asks", lr.clip_match(route.ask))
            words = standing_closing(str(state.get("transcript_path") or ""))
            if state.get("turn_parked_at"):
                return lr.person_match(words)
            return lr.closing_match(words, self._lead_plain_pilot(sid))
        except Exception:
            logger.debug("a refusal's match could not be read", exc_info=True)
            return lr.Match()

    def _lead_word_reason(self, act: dict, card: dict, state: dict) -> str:
        """R3: the person's quoted answer goes only to the question they
        answered, as the agent is asking it now."""
        sid, question = str(act["session"]), lr.squash(act.get("question"))
        quote = str(act.get("quote") or "")
        if (not quote.strip() or lr.has_control(quote)
                or len(question) < lr.MIN_QUESTION_CHARS):
            return "quote"
        asked: list = []
        if act["act"] == "pick":
            if act["dialog"] and self._lead_dialog_id(sid) == act["dialog"]:
                reading = (self._pending_questions.get(sid)
                           or (self.__dict__.get("_questions") or {}).get(sid)
                           or {})
                asked = [q.get("text") for q in
                         reading.get("questions") or [reading]
                         if isinstance(q, dict)]
                # One quote answers a pop-up only when it names every
                # question in it: the picks cover them all.
                if len(asked) > 1 and not all(
                        lr.squash(t) and lr.squash(t) in question
                        for t in asked):
                    return "quote"
                if len(asked) > 1:
                    return ""
        elif act["act"] == "answer":
            if act.get("written"):
                return ""
            if board_queue.decision_pending(card):
                asked = [card.get("decision_question")]
        elif not self._lead_at_work(sid) and not self._lead_dialog_open(sid):
            asked = [standing_closing(str(state.get("transcript_path") or ""))]
        return "" if any(question in lr.squash(t) for t in asked) else "quote"

    def _lead_act_line(self, act: dict, text: str) -> str:
        """The words Dark Army types for a Lead: its own fixed line first."""
        label = act.get("label") or "a Lead"
        review = (f" {lr.REVIEW_NOTE}"
                  if act.get("target") == lr.RUN_REVIEW else "")
        if act.get("row") == "word":
            return (f"{lr.PERSONS_LINE.format(lead=label)} "
                    f"\u201c{lr.squash(act.get('quote'))}\u201d{review}")
        if act.get("act") == "answer":
            return f"Answer from {label}, not from the person: {text}"
        line = lr.FACT_LINE if act.get("row") == "fact" else lr.WORK_LINE
        said = str(act.get("said") or "")
        said = f" The person said: \u201c{said}\u201d" if said else ""
        return f"{line.format(lead=label)}{review} {text}{said}"

    async def _lead_delivered(self, act: dict, picks: str = "") -> None:
        """A Lead's words reached the agent. The person's own answer, handed
        on, settles what was asked and is written on the card's thread."""
        sid = str(act.get("session") or "")
        state = self._session_states.get(sid)
        if act.get("row") == "word":
            if state is not None:
                state["open_ask"] = False
                state.pop("open_ask_words", None)
                state.pop("open_ask_rule", None)
                state.pop("asked_on", None)
                state["asked_since"] = False
                self._lead_stops.pop(sid, None)    # no reread undoes this
            tail = f" (picks: {picks})" if picks else ""
            note = (f"{act.get('label')} handed on the person's answer: "
                    f"\u201c{lr.squash(act.get('quote'))}\u201d{tail}")
        elif act.get("act") == "pick":
            note = f"{act.get('label')} chose in the pop-up: {picks}"
        else:
            return
        await self._lead_note(str(act.get("card_id")), note)

    async def _lead_words_dropped(self, act, why: str,
                                  left: bool = False) -> None:
        """Words refused at their turn in the lane: dropped for good, never
        held or typed later, and the Lead is told."""
        act = act if isinstance(act, dict) else {}
        # One mark decides who speaks: this, the late teller or recovery.
        act["told"] = True
        kind = str(act.get("act") or "message")
        match = self._lead_refusal_match(act, why)
        self._lead_route_count("lead_words_dropped", {
            "act": kind, "why": why, "rule": match.rule or "none"})
        self._lead_log_refusal(act, why, match.rule)
        fate = "typed but not sent" if left else "not typed"
        sentence = lr.refusal_words(why)
        told = (f"Your {kind} on card {act.get('card_id') or '?'} was "
                f"{fate}. {lr.refusal_words(why, match.words)} It will not be "
                "sent later")
        # A note or work may have had no question behind it at all.
        told += ("; the question stays the person's."
                 if kind in ("pick", "answer") or why in _QUESTION_REASONS
                 else ".")
        try:
            if act.get("lead"):
                await self.push_channel_event(
                    str(act["lead"]), told, {"kind": "fleet"})
            if act.get("card_id") and self._board is not None:
                await self._lead_note(
                    str(act["card_id"]),
                    f"{act.get('label') or 'A Lead'}'s {kind} was {fate}. "
                    f"{sentence}")
        except Exception:
            logger.debug("could not say a Lead's words were dropped",
                         exc_info=True)

    async def _lead_told_late(self, act: dict, reason: str,
                              restart: bool, noted: bool = False) -> None:
        """Words refused after their sender was told they were queued, in the
        daemon's own reason: the card note, and a line to the Lead (the Chief
        Agent's next briefing). After a restart the Lead's channel is not back
        yet, so the line is tried again for a while. `noted` says the card
        already carries the steering queue's own note."""
        act["told"] = True
        kind = str(act.get("act") or "message")
        label = act.get("label") or "A Lead"
        if reason.startswith(daemon_answer_ending._NOT_ARRIVED):
            # The daemon's sentence already says it all.
            told, note = reason, f"{label}: {reason}"
        else:
            fate = ("may only partly have landed"
                    if daemon_answer_ending.may_have_landed(reason)
                    else "was typed but not sent"
                    if reason == session_io.PTY_TYPED_NOT_SENT_REFUSAL
                    else "was not typed")
            told = (f"Your {kind} on card {act.get('card_id') or '?'} {fate}. "
                    f"{reason} It will not be sent later.")
            note = f"{label}'s {kind} {fate}. {reason}"
        try:
            if not noted and act.get("card_id") and self._board is not None:
                await self._lead_note(str(act["card_id"]), note)
            lead = str(act.get("lead") or "")
            if self._is_chief_session(lead):
                self._chief_note_kept(told)
            elif lead and not await self.push_channel_event(
                    lead, told, {"kind": "fleet"}) and restart:
                self._answer_task(self._lead_push_again(lead, told),
                                  "_answer_retries")
        except Exception:
            logger.debug("could not say a Lead's words were lost",
                         exc_info=True)

    async def _lead_push_again(self, lead: str, told: str) -> None:
        every = daemon_answer_ending.LEAD_PUSH_RETRY_SECONDS
        waited = 0.0
        while waited < daemon_answer_ending.LEAD_PUSH_GIVE_UP_SECONDS:
            await asyncio.sleep(every)
            waited += every
            if await self.push_channel_event(lead, told, {"kind": "fleet"}):
                return

    def _lead_log_refusal(self, act: dict, why: str, rule: str = "") -> None:
        """One line a refusal, so the next case can be looked up. Never the
        words."""
        logger.info("Lead words refused: act=%s card=%s target=%s row=%s "
                    "why=%s rule=%s", act.get("act") or "-",
                    str(act.get("card_id") or "")[:8],
                    act.get("target") or lr.TARGETS[0],
                    act.get("row") or "-", why, rule or "none")

    # --- what the agent has asked -------------------------------------------

    def _lead_note_stop(self, session_id: str) -> None:
        """A turn ended. A stop that asks or says something is held leaves a
        question open until the person's own turn (`open_ask`, saved with the
        session, with the sentence in `open_ask_words`); one that asks
        something besides the parked question ends a Lead's right to answer
        that one (`asked_since`)."""
        state = self._session_states.get(session_id)
        if state is None:
            return
        self._lead_own_stopped(session_id)
        cards = self._lead_session_cards(session_id)
        reviewing = origin.parse(str(state.get("origin") or "")).get(
            "by") in _REVIEW_ORIGINS
        if not cards and not reviewing:
            state.pop("open_ask", None)           # unknown counts as open
            state.pop("open_ask_words", None)
            state.pop("open_ask_rule", None)
            state.pop("asked_on", None)
            return
        pending = [str(c.get("decision_question") or "") for c in cards
                   if board_queue.decision_pending(c)]
        steps = self._lead_steps_pending(session_id)
        before = tuple(state.get(key) for key in _STOP_KEYS)
        self._lead_stops[session_id] = (state.get("turn_no"), before, pending,
                                        steps)
        if self._lead_read_stop(state, pending, steps,
                                self._lead_plain_pilot(session_id)):
            return
        state["open_ask"], state["asked_since"] = True, True
        state.pop("open_ask_words", None)     # these words were never read
        state.pop("open_ask_rule", None)
        state.pop("asked_on", None)
        self._lead_reread_later(session_id, state.get("turn_no"), before,
                                pending, steps, 0)

    def _lead_steps_pending(self, session_id: str) -> tuple:
        """`(steps, own)`: the `(card id, title, question)` of each card with
        a pending decision in the goal this session pilots, its steps apart
        from the goal card. Empty for every other session."""
        cards = (getattr(self, "_board_state", None) or {}).get("cards") or ()
        goal_cards = [c for c in self._lead_session_cards(session_id)
                      if str(c.get("kind") or "") == goals.KIND_GOAL]

        def parked(found) -> tuple:
            return tuple((str(c.get("id") or ""), str(c.get("title") or ""),
                          str(c.get("decision_question") or ""))
                         for c in found if board_queue.decision_pending(c))

        children = [c for g in goal_cards
                    for c in goals.goal_children(g.get("id"), cards)]
        return parked(children), parked(goal_cards)

    def _lead_reread_later(self, session_id: str, turn, before: tuple,
                           pending: list, steps: tuple, nth: int) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.call_later(STOP_REREAD_SECONDS[nth], self._lead_reread_stop,
                        session_id, turn, before, pending, steps, nth)

    @property
    def _lead_stops(self) -> dict:
        """`{session id: (turn, what was open before it, parked questions,
        the goal's pending steps)}` for the last stop read. Memory only."""
        return self.__dict__.setdefault("_lead_stop_map", {})

    def _lead_stop_was_parked(self, session_id: str) -> None:
        """The grace re-check found the last stop parked after all: its words
        were read as an ended turn's, so read them again as a parked one's."""
        stop = self._lead_stops.get(session_id)
        if stop is not None:
            self._lead_reread_stop(session_id, *stop)

    def _lead_read_stop(self, state: dict, pending: list,
                        steps: tuple = ((), ()),
                        pilot: bool = False) -> bool:
        words = standing_closing(str(state.get("transcript_path") or ""))
        if words is None:
            return False
        # A turn parked on background work says its progress; only a real
        # question in it leaves one open.
        parked = state.get("turn_parked_at")
        if (lr.asks_person(words) if parked
                else lr.closing_asks(words, pilot)):
            was = state.get("open_ask")
            prior = state.get("asked_on") or {}
            same = prior.get("words") == state.get("open_ask_words")
            state["open_ask"] = True
            match = (lr.person_match(words) if parked
                     else lr.closing_match(words, pilot))
            state["open_ask_words"] = match.words
            state["open_ask_rule"] = match.rule
            # A pilot repeating one step's question ends with that answer,
            # and only when nothing older of its own is still open.
            state.pop("asked_on", None)
            card = lr.step_asked(words, *steps)
            if card is not None:
                stamp = board_queue.routine_stamp(card[2])
                if was is False or (
                        was is True and same and prior.get("card") == card[0]
                        and prior.get("stamp") == stamp):
                    state["asked_on"] = {
                        "card": card[0], "stamp": stamp, "words": match.words,
                        "turn": state.get("turn_no")}
        rest = words
        for question in pending:
            rest = rest.replace(question, "")
        if lr.asks_anything(rest):
            state["asked_since"] = True
        return True

    def _lead_reread_stop(self, session_id: str, turn, before: tuple,
                          pending: list, steps: tuple = ((), ()),
                          nth=None) -> None:
        """The transcript was not written yet at the stop: read it again, for
        the same turn only. `nth` is which of the waits this was, `None` for
        a reading nothing follows."""
        state = self._session_states.get(session_id)
        if state is None or state.get("turn_no") != turn:
            return
        # A later wait writes only over the mark the stop itself left: a
        # handed-on answer or a pop-up since then stands.
        if nth is not None and (
                state.get("open_ask") is not True
                or state.get("asked_since") is not True
                or "open_ask_words" in state):
            return
        fresh = dict(state, **dict(zip(_STOP_KEYS, before)))
        if not self._lead_read_stop(fresh, pending, steps,
                                    self._lead_plain_pilot(session_id)):
            if nth is not None and nth + 1 < len(STOP_REREAD_SECONDS):
                self._lead_reread_later(session_id, turn, before, pending,
                                        steps, nth + 1)
            return
        for key in _STOP_KEYS:
            if fresh.get(key) is None:
                state.pop(key, None)
            else:
                state[key] = fresh[key]
        self._lead_settle_answered()      # the card may have been answered

    # --- a step's question, answered on its card ----------------------------

    def _lead_ask_answered(self, state: dict) -> bool:
        """The question this session's last asking stop repeated has been
        answered on its card."""
        asked = state.get("asked_on") or {}
        return (bool(asked.get("answered"))
                and asked.get("turn") == state.get("turn_no")
                and state.get("open_ask") is False)

    def _lead_settle_answered(self) -> None:
        """End a pilot's open question once the card it repeated is answered.
        Compares dictionaries only, types nothing and never raises: it runs
        inside every board publish."""
        try:
            cards = {str(c.get("id")): c for c in (getattr(
                self, "_board_state", None) or {}).get("cards") or ()
                if isinstance(c, dict)}
            settled = []
            for sid, state in list(self._session_states.items()):
                asked = state.get("asked_on")
                if (not isinstance(asked, dict) or asked.get("answered")
                        or state.get("open_ask") is not True
                        or asked.get("words") != state.get("open_ask_words")):
                    continue
                card = cards.get(asked.get("card"))
                if (card is None or asked.get("stamp")
                        != board_queue.routine_stamp(
                            str(card.get("decision_question") or ""))
                        or not str(card.get("decision_answer") or "").strip()):
                    continue
                state["asked_on"] = dict(asked, answered=True)
                state["open_ask"] = False
                state.pop("open_ask_words", None)
                state.pop("open_ask_rule", None)
                settled.append((sid, card))
            for sid, card in settled:
                note = self._active_notifications.get(sid) or {}
                if note.get("hook") in ("Stop", "Notification"):
                    self._lead_drop(sid, "person")
                self.track_event("answered_ask_settled", {
                    "where": ("goal" if str(card.get("kind") or "")
                              == goals.KIND_GOAL else "step")})
            if settled:
                self._persist_sessions()
                self._schedule_agents_push()
        except Exception:
            logger.warning("an answered question could not be settled",
                           exc_info=True)

    # --- an old mark, rechecked once ----------------------------------------

    def _lead_recheck_due(self, session_id: str, state: dict) -> bool:
        return (state.get("open_ask") is True
                and "open_ask_words" not in state
                and not self._lead_dialog_open(session_id)
                and not any(board_queue.decision_pending(c)
                            for c in self._lead_session_cards(session_id)))

    async def _lead_recheck_open_asks(self) -> None:
        """A mark left without its words (set before they were kept) is
        cleared only when the whole conversation shows nothing was ever asked.
        Read on the executor, decided on the loop, one session at a time."""
        self._lead_settle_answered()
        loop = asyncio.get_running_loop()
        changed = False
        for sid, state in list(self._session_states.items()):
            try:
                if not self._lead_recheck_due(sid, state):
                    continue
                turn = state.get("turn_no")
                found = await loop.run_in_executor(
                    None, _recheck_read,
                    str(state.get("transcript_path") or ""))
                if (self._session_states.get(sid) is not state
                        or state.get("turn_no") != turn
                        or not self._lead_recheck_due(sid, state)):
                    continue
                if found is None:
                    logger.info("open question recheck: %s unreadable",
                                sid[:12])
                    continue
                if found.rule:
                    state["open_ask_words"] = found.words
                    state["open_ask_rule"] = found.rule
                else:
                    state["open_ask"] = False
                changed = True
                logger.info("open question recheck: %s %s", sid[:12],
                            "kept" if found.rule else "cleared")
            except Exception:
                logger.warning("an open question could not be rechecked",
                               exc_info=True)
        if changed:
            self._persist_sessions()

    def _lead_note_started(self, session_id: str, who: str) -> None:
        """A prompt started a turn: the turn stamp moves, and only the
        person's turn or Dark Army's own launch clears an open question."""
        state = self._session_states.get(session_id)
        if state is None:
            return
        state["turn_by"] = who
        state["turn_no"] = int(state.get("turn_no") or 0) + 1
        if who in ("person", "launch") or (
                state.get("asked_on") or {}).get("answered"):
            state.pop("asked_on", None)
        if who in ("person", "launch"):
            state["open_ask"] = False
            state.pop("open_ask_words", None)
            state.pop("open_ask_rule", None)
        if who == "person":
            self._lead_routes_to_person(session_id)

    @property
    def _lead_own_lines(self) -> dict:
        """`{session id: until when}` a line of Dark Army's own went in and
        its prompt hook may still fire."""
        return self.__dict__.setdefault("_lead_own_line_map", {})

    def _lead_own_typed(self, session_id: str) -> None:
        """Said at the typing site, so the turn it starts, however late, is
        not read as the person's."""
        self._lead_own_lines[session_id] = time.time() + lr.OWN_TYPED_SECONDS
        self._fast_wrote(session_id)

    def _lead_own_stopped(self, session_id: str) -> None:
        """The turn ended. A queued line's hook follows at once; one the
        agent took mid-turn never fires, and the next prompt is not it."""
        until = self._lead_own_lines.get(session_id)
        if until is not None:
            self._lead_own_lines[session_id] = min(
                until, time.time() + lr.OWN_AFTER_STOP_SECONDS)

    def _lead_own_untyped(self, session_id: str) -> None:
        self._lead_own_lines.pop(session_id, None)

    def _lead_person_words(self, session_id: str) -> None:
        """The person's own words are on their way in: the turn they start is
        theirs, however lately a Lead or Dark Army typed there."""
        self._lead_acts.pop(session_id, None)
        self._lead_own_untyped(session_id)
        (self.__dict__.get("_fast_pushes") or set()).discard(session_id)
        if not steering.pressing().bot:
            (self.__dict__.get("_fast_bots") or set()).discard(session_id)

    def _lead_person_entered(self, session_id: str, data,
                             handle: str = "") -> None:
        """The person pressed Enter in a terminal Dark Army hosts. Only the
        sessions a Lead or Dark Army lately typed into are looked at."""
        raw = data.encode() if isinstance(data, str) else bytes(data or b"")
        if b"\r" not in raw and b"\n" not in raw:
            return
        for sid in {*self._lead_acts, *self._lead_own_lines,
                    *(self.__dict__.get("_fast_pushes") or ()),
                    *(self.__dict__.get("_fast_bots") or ())}:
            if sid == session_id or (
                    handle and self._pty_handle_for(sid) == handle):
                self._lead_person_words(sid)

    def note_person_reply(self, session_id: str) -> None:
        """The person sent words from Dark Army's reply box."""
        state = self._session_states.get(session_id)
        if state is None:
            return
        self._lead_person_words(session_id)
        self._end_reminder(session_id)
        state["asked_since"] = False
        self._lead_note_started(session_id, "person")
        self._persist_sessions()

    def _lead_route_person_only(self, route) -> str:
        """Why a route's question is the person's as it stands, `""` when it
        may still be quiet. A board not yet republished still holds the older
        card: the route's own copy, marked when it opened, is read instead."""
        if self._lead_errored(route.session_id):
            return "failed"
        if route.kind == "question":
            return self._lead_dialog_reason(route.session_id, route.dialog)
        card = self._lead_board_card(route.session_id, route.card_id) or {}
        if str(card.get("decision_question") or "") != route.ask:
            card = route.card
        if self._lead_unmarked_pending(route.session_id):
            return "unmarked"
        return self._lead_decision_reason(card)

    # --- opening ------------------------------------------------------------

    def _lead_route_open(self, session_id: str, card: dict) -> bool:
        """The only opener, for a question just parked on `card`: True when it
        is with a Lead or the Chief Agent and nothing may be raised. False on
        any doubt, so the person is called."""
        try:
            return self._lead_route_open_now(session_id, card)
        except Exception:
            logger.warning("a question could not be routed", exc_info=True)
            return False

    def _lead_route_open_now(self, session_id: str, card: dict) -> bool:
        card_id = str((card or {}).get("id") or "")
        ask = str((card or {}).get("decision_question") or "")
        state = self._session_states.get(session_id)
        if state is not None:
            state["asked_since"] = False
        # A second ask while a pop-up is on its way: both are the person's.
        dialogs = [r for r in self._lead_session_routes(session_id)
                   if r.kind == "question"]
        if dialogs:
            for route in self._lead_session_routes(session_id):
                self._lead_route_to_person(route, "person_only")
            return False
        old = self._lead_routes.get(card_id)
        if old is not None and old.session_id != session_id:
            self._lead_route_close(old, "ended")
            old = None
        if (self._lead_board_card(session_id, card_id) is None
                or self._lead_decision_reason(card)
                or self._lead_unmarked_pending(session_id, card)
                or not self._lead_may_route(session_id, {})):
            if old is not None and old.stage != lr.STAGE_PERSON:
                self._lead_route_close(old, "moved")
            return False
        if old is not None:
            if old.stage == lr.STAGE_PERSON:
                if ask == old.ask:
                    return False
                self._lead_route_close(old, "moved")
            else:
                old.ask, old.card = ask, dict(card)
                self._lead_quiet(old)
                return True
        self._lead_route_start(lr.Route(
            card_id=card_id, session_id=session_id, ask=ask, card=dict(card)))
        return True

    def _lead_route_start(self, route) -> None:
        """Pick a Lead for a new route and make its row quiet."""
        session_id, now = route.session_id, time.time()
        stamps = self.__dict__.setdefault("_lead_route_rounds", {}) \
            .setdefault(session_id, [])
        stamps[:] = [at for at in stamps
                     if now - at < lr.ROUND_WINDOW_SECONDS]
        rounds = lr.over_rounds(stamps, now)
        stamps.append(now)
        entry, pick = (None, "none") if rounds else self._lead_route_pick(
            route.card_id)
        route.msg = self._composed_stop(session_id,
                                        self._session_states[session_id])
        route.raised_at = route.stage_at = now
        if entry is not None:
            route.tab, route.label = entry["tab"], entry["label"]
            route.lead_sid = entry["session_id"]
        self._lead_routes[route.card_id] = route
        self._lead_route_count("lead_route_opened", {
            "kind": route.kind, "pick": pick, "run": route.run})
        if entry is None:
            self._lead_route_to_chief(route, "rounds" if rounds else "no_lead")
        else:
            self._lead_quiet(route)
        self._chief_nudge()

    def _lead_route_dialog(self, session_id: str, msg: dict) -> None:
        """A pop-up went up. A routine one goes to a Lead before the row can
        turn red; any other is the person's, with whatever this session had
        on its way."""
        try:
            self._lead_route_dialog_now(session_id, msg)
        except Exception:
            logger.warning("a pop-up could not be routed", exc_info=True)
            for route in self._lead_session_routes(session_id):
                self._lead_route_to_person(route, "person_only")

    def _lead_route_dialog_now(self, session_id: str, msg: dict) -> None:
        reading = self._pending_questions.get(session_id) or {}
        dialog = str(reading.get("id") or "")
        state = self._session_states.get(session_id)
        if state is not None:
            state["asked_since"] = True
        self._lead_dialogs[session_id] = (
            dialog, lr.dialog_routine(msg, reading, self._board_titles()))
        for route in self._lead_session_routes(session_id):
            if route.kind != "question":
                continue
            if route.dialog == dialog:
                return                                 # the same pop-up again
            self._lead_route_close(route, "moved")     # a new one replaces it
        if self._lead_route_open_dialog(session_id, dialog, reading):
            return
        for route in self._lead_session_routes(session_id):
            self._lead_route_to_person(route, "person_only")

    def _lead_route_open_dialog(self, session_id: str, dialog: str,
                                reading: dict) -> bool:
        if self._lead_session_routes(session_id):
            return False
        cards = [c for c in self._lead_session_cards(session_id)
                 if self._lead_board_card(session_id, str(c.get("id")))]
        if (len(cards) != 1 or str(cards[0].get("id")) in self._lead_routes
                or self._lead_dialog_reason(session_id, dialog)
                or not self._lead_may_route(session_id, {})):
            return False
        ask = chief.question_words(reading)
        if lr.only_raises(reading, self._board_titles()):
            self._refuse_raise("popup")
            ask = ("no raise is given, the answer is fixed: choose what raises "
                   "no test limit \u2014 " + ask)
        self._lead_route_start(lr.Route(
            card_id=str(cards[0]["id"]), session_id=session_id,
            run=lr.card_session(cards[0])[1],
            kind="question", dialog=dialog, card=dict(cards[0]),
            ask=ask))
        return True

    def _lead_routed_popup(self, session_id: str) -> bool:
        """Whether a pop-up of this session is with a Lead or the Chief
        Agent: the idle reminder over it moves nothing."""
        return any(r.kind == "question" and r.stage in lr.QUIET_STAGES
                   for r in self._lead_session_routes(session_id))

    def _lead_route_state(self, session_id: str) -> None:
        """A pop-up's route follows the pop-up, never a list of hooks: gone
        with the session working again it closes, gone any other way (timed
        out) it is the person's. The companion permission event and a
        helper's tool call take nothing down."""
        state = self._session_states.get(session_id) or {}
        held = (getattr(self, "_pending_questions", None) or {}).get(
            session_id) or {}
        for route in self._lead_session_routes(session_id):
            if (route.kind != "question"
                    or str(held.get("id") or "") == route.dialog):
                continue
            if state.get("state") in _LIVE_STATES:
                self._lead_route_close(
                    route, "answered" if route.acted_at else "moved")
            elif route.stage in lr.QUIET_STAGES:
                self._lead_route_to_person(route, "person_only")

    def _lead_route_stop(self, session_id: str, msg: dict) -> bool:
        """A turn ended. True when it only closed on the routine question
        already on its way, or is the idle reminder over a routed pop-up, so
        nothing is raised. A stop with no such route, or one whose words ask
        something else or trip the screen, is the person's."""
        routes = self._lead_session_routes(session_id)
        if not routes:
            return False
        try:
            route = routes[0]
            if route.kind == "question" and route.stage != lr.STAGE_PERSON:
                if (msg.get("hook") == "Notification"
                        and self._lead_dialog_id(session_id) == route.dialog):
                    self._lead_quiet(route)
                    return True
                # The pop-up timed out: its question was never answered.
                self._lead_route_to_person(route, "person_only",
                                           raise_now=False)
            elif route.stage != lr.STAGE_PERSON:
                state = self._session_states.get(session_id) or {}
                words = closing_words(str(
                    state.get("transcript_path")
                    or msg.get("transcript_path") or ""))
                if (self._lead_may_route(session_id, msg)
                        and not self._lead_route_person_only(route)
                        and not lr.screen_text(words)
                        and not lr.asks_anything(
                            words.replace(route.ask, ""))):
                    self._lead_quiet(route)
                    return True
                self._lead_route_to_person(route, "person_only",
                                           raise_now=False)
        except Exception:
            logger.warning("a stop could not be screened", exc_info=True)
            for route in routes:
                self._lead_route_to_person(route, "person_only",
                                           raise_now=False)
        msg["climbed"] = True
        return False

    def _lead_route_pick(self, card_id: str) -> tuple:
        """`(pool entry or None, how it was picked)`: the card's coordinator,
        else the Lead that last answered it, else a free one, else the
        shortest line."""
        pool = [p for p in self._delegate_pool("mission") if p["session_id"]]
        if not pool:
            return None, "none"
        state = self._chief_state()
        rec = state.setdefault("coordinating", {}).get(card_id)
        if rec:
            for p in pool:
                here = self._delegate_tab_handle(p["tab"])
                if p["tab"] == rec.get("tab") and not (
                        here and rec.get("terminal")
                        and here != rec["terminal"]):
                    return p, "coordinator"
        known = self.__dict__.get("_lead_route_known", {}).get(card_id)
        if known:
            for p in pool:
                if (p["tab"], p["session_id"]) == known:
                    return p, "known"
        free = self._delegate_pick(pool)
        if free is not None:
            return free, "free"
        queued = state.get("queued") or {}
        return min(pool, key=lambda p: (
            len(queued.get(p["tab"]) or ())
            + len(self._lead_routes_with(p["tab"])), pool.index(p))), "line"

    def _lead_quiet(self, route) -> None:
        """Make the row read "with" whoever has it: nothing red, no card."""
        state = self._session_states.get(route.session_id)
        if state is None:
            return
        if self._lead_errored(route.session_id):
            self._lead_route_to_person(route, "person_only", raise_now=False)
            return
        state["with_who"] = (route.label if route.stage == lr.STAGE_LEAD
                             and route.label else CHIEF_WORD)
        if state.get("state") in ("idle", "confused"):
            # A standing pop-up can still be chosen in only while `waiting`.
            state["state"] = ("waiting" if route.kind == "question"
                              and self._lead_dialog_id(route.session_id)
                              == route.dialog else "idle")
            state.pop("tool_snag", None)
        self._lead_publish()

    def _lead_publish(self) -> None:
        """What a route's change makes visible: the quiet cards, the row."""
        quiet = frozenset(
            r.card_id for r in self._lead_routes.values()
            if r.stage in lr.QUIET_STAGES)
        moved = quiet != getattr(self, "_lead_quiet_cards", frozenset())
        self._lead_quiet_cards = quiet
        self._persist_sessions()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        tasks = self.__dict__.setdefault("_lead_route_tasks", set())
        work = [self._wake_surfaces()]
        if moved:
            work.append(self._publish_board())
        for coro in work:
            task = loop.create_task(coro)
            tasks.add(task)
            task.add_done_callback(tasks.discard)

    def _lead_route_count(self, event: str, props: dict) -> None:
        try:
            self.track_event(event, props)
        except Exception:  # pragma: no cover - a count never breaks a route
            logger.debug("could not count %s", event, exc_info=True)

    # --- climbing ------------------------------------------------------------

    def _lead_route_climb(self, route, why: str) -> None:
        """Move a question up one step for `why`."""
        to = lr.climb(route.stage, why)
        if to == lr.STAGE_CHIEF:
            self._lead_route_to_chief(route, why)
        elif to == lr.STAGE_PERSON:
            self._lead_route_to_person(route, why)

    def _lead_route_to_chief(self, route, why: str) -> None:
        if self._lead_route_person_only(route):
            self._lead_route_to_person(route, "person_only")
            return
        self._lead_route_withdraw(route)
        route.stage, route.stage_at, route.why = lr.STAGE_CHIEF, time.time(), why
        route.handed_at, route.acted_at, route.told = 0.0, 0.0, ""
        self._lead_route_count("lead_route_climbed", {
            "to": "chief", "why": why, "kind": route.kind})
        self._lead_quiet(route)
        self._chief_nudge()

    def _lead_route_to_person(self, route, why: str, ask_id: str = "",
                              raise_now: bool = True) -> None:
        """One red row, one buzz: the card rises here, through `_raise_card`
        as ever. A still-working session gets it at its next stop."""
        # A question still held with the Chief Agent is the person's now.
        if ask_id:
            self._queue_release(ask_id, "passed_on", time.time())
        if route.stage == lr.STAGE_PERSON:
            return
        self._lead_route_withdraw(route)
        route.stage, route.stage_at, route.why = lr.STAGE_PERSON, time.time(), why
        route.ask_id = ask_id or route.ask_id
        self._lead_route_count("lead_route_climbed", {
            "to": "person", "why": why, "kind": route.kind})
        self._lead_publish()
        state = self._session_states.get(route.session_id)
        if state is None:
            route_push.send(self, "needs")
        else:
            state.pop("with_who", None)
            note = self._active_notifications.get(route.session_id) or {}
            # An error card already stands: a stop card never replaces it.
            if (raise_now and note.get("hook") != "StopFailure"
                    and state.get("state") not in ("working", "thinking")):
                self._lead_raise(route.session_id, route.msg)
        self._chief_nudge()

    def _lead_raise(self, session_id: str, msg: dict) -> None:
        self._raise_card(session_id, {**msg, "climbed": True})
        if self._observers:
            self._notify_observers("on_notification_change",
                                   self._notification_snapshot())

    def _lead_route_withdraw(self, route) -> None:
        """Take this route's not-yet-typed line out of every tab's line."""
        state = self._chief_state()
        changed = False
        for line in (state.get("queued") or {}).values():
            keep = [e for e in line if e.get("route") != route.card_id
                    or e.get("kind") == "answer"]   # the person's own words
            if len(keep) != len(line):
                line[:] = keep
                changed = True
        if changed:
            self._chief_save_lines()

    def _lead_route_landed(self, card_id: str, sid: str) -> None:
        """The hand-over was typed: the conversation that read it is the one
        that answers, also when a `/clear` replaced the one it waited for."""
        route = self._lead_card_route(card_id)
        if route is not None and route.stage == lr.STAGE_LEAD:
            route.lead_sid = sid

    def _lead_route_undelivered(self, card_id: str) -> None:
        """The hand-over never reached its Lead: up, at once."""
        route = self._lead_card_route(card_id)
        if route is not None and route.stage == lr.STAGE_LEAD:
            self._lead_route_climb(route, "undelivered")

    # --- the Lead's turn, and the Chief Agent's filing -------------------------

    def _lead_route_reported(self, delegation: dict, sid: str, words: str,
                             owner: str, item_id: str) -> None:
        """The turn a routed line started has ended. `owner` and `item_id`
        are the question block's, `words` what the turn closed on (`""` when
        it left nothing)."""
        route = self._lead_card_route(str(delegation.get("route") or ""))
        if (route is None or route.stage != lr.STAGE_LEAD
                or route.lead_sid != sid):
            return
        if words and chief.asks(words):
            if owner == "person" and item_id:
                self._lead_route_to_person(route, "asked", item_id)
                return
            if not owner:
                mine = [a for a in self._chief_state().get("open_asks") or []
                        if a.get("source") == "delegate"
                        and a.get("session_id") == sid
                        and a.get("digest") == chief.ask_digest(words)]
                if mine:
                    mine[-1]["card_id"] = route.card_id
                    self._queue_save()
                    self._lead_route_to_person(route, "asked", mine[-1]["id"])
                    return
            self._lead_route_climb(route, "no_action")
        elif not route.acted_at:
            self._lead_route_climb(route, "no_action")

    def _lead_route_filed(self, card_id: str, ask_id: str) -> None:
        """The Chief Agent filed the card's question: it is the person's."""
        for route in list(self._lead_routes.values()):
            if route.card_id == card_id and route.stage in lr.QUIET_STAGES:
                self._lead_route_to_person(route, "asked", ask_id)
                return

    def _lead_route_returned(self, route, entry: dict) -> None:
        """The person's answer to the queued item went back to the Lead."""
        if self._lead_keeps_red(route):
            return
        now = time.time()
        route.stage, route.stage_at = lr.STAGE_LEAD, now
        route.handed_at, route.acted_at, route.ask_id = now, 0.0, ""
        route.tab, route.label = entry["tab"], entry["label"]
        route.lead_sid = entry["session_id"]
        self._lead_drop(route.session_id, "answered")
        self._lead_quiet(route)

    def _lead_keeps_red(self, route) -> bool:
        """The row is red for something besides the answered question: it
        stays, and nothing goes quiet."""
        if route.why == "person_only":
            return True
        if route.kind == "question":
            # The pop-up is itself what was asked: red for something else
            # only when another one, or none, stands.
            return self._lead_dialog_id(route.session_id) != route.dialog
        state = self._session_states.get(route.session_id) or {}
        return state.get("asked_since") is not False

    def _lead_drop(self, session_id: str, outcome: str) -> None:
        """Take the red card down and tell the surfaces."""
        if session_id not in self._active_notifications:
            return
        self._drop_card(session_id, outcome)
        if self._observers:
            self._notify_observers("on_notification_change",
                                   self._notification_snapshot())
        self._lead_publish()

    def _lead_route_back_to_chief(self, route) -> None:
        """The person's answer went to the Chief Agent."""
        if self._lead_keeps_red(route):
            return
        route.stage, route.stage_at = lr.STAGE_CHIEF, time.time()
        route.handed_at, route.acted_at, route.ask_id = time.time(), 0.0, ""
        route.told = self._chief_session_id()
        self._lead_drop(route.session_id, "answered")
        self._lead_quiet(route)

    def _lead_act(self, session_id: str, card_id: str, target: str = ""):
        """A Lead is about to press on a card: stamp the act on the card's
        session (before the press, so the turn it starts reads as the
        Lead's) and on the route it holds. Returns what `_lead_act_done`
        needs, or `None`."""
        lead = self._lead_of(session_id)
        if not lead and self._is_chief_session(session_id):
            # The Chief Agent's own message: it holds no route.
            lead = ("chief", session_id, CHIEF_LABEL)
        if not lead:
            return None
        route = (self._lead_card_route(card_id, lead[0])
                 if target != lr.RUN_REVIEW else None)
        if route is not None and route.stage != lr.STAGE_LEAD:
            route = None
        card = next(
            (c for c in
             (getattr(self, "_board_state", None) or {}).get("cards") or ()
             if isinstance(c, dict) and str(c.get("id")) == card_id), None)
        card_sid = route.session_id if route else (
            self._lead_target(card or {"id": card_id}, target)[0])
        if not card_sid:
            return None
        before = self._lead_acts.get(card_sid)
        self._lead_acts[card_sid] = time.time()
        if route is not None:
            route.acted_at = time.time()
        return lead[0], card_sid, route, before

    def _lead_act_done(self, session_id: str, act, ok: bool) -> None:
        if act is None:
            return
        tab, card_sid, route, before = act
        if ok:
            if route is not None:
                self.__dict__.setdefault("_lead_route_known", {})[
                    route.card_id] = (tab, session_id)
            return
        if route is not None:
            route.acted_at = 0.0
        if before is None:
            self._lead_acts.pop(card_sid, None)
        else:
            self._lead_acts[card_sid] = before

    def _lead_sent_to(self, session_id: str) -> None:
        """Words Dark Army sent into a card's session: no prompt hook may
        follow, so who started the next turn is stamped here."""
        state = self._session_states.get(session_id)
        if state is None:
            return
        at = self._lead_acts.get(session_id, 0.0)
        lead = bool(at) and time.time() - at <= lr.LEAD_CREDIT_SECONDS
        state["turn_by"] = "lead" if lead else "person"

    def _lead_note_turn(self, session_id: str, machine: bool,
                        own_prompt: bool) -> str:
        """`turn_by` for a `UserPromptSubmit`, read before the step moves
        `prompted`."""
        state = self._session_states.get(session_id) or {}
        card_origin = str(origin.parse(str(state.get("origin") or "")).get(
            "by") or "").startswith("card-")
        until = 0.0 if machine else self._lead_own_lines.pop(session_id, 0.0)
        own_prompt = own_prompt or time.time() <= until
        return lr.turn_by(
            machine=machine,
            first_card_prompt=card_origin and state.get("prompted") is False,
            lead_acted_at=self._lead_acts.get(session_id, 0.0),
            own_prompt=own_prompt, now=time.time())

    # --- closing ------------------------------------------------------------

    def _lead_route_close(self, route, outcome: str) -> None:
        """Pop first, so removing the item and the card cannot call back."""
        if self._lead_routes.get(route.card_id) is not route:
            return
        del self._lead_routes[route.card_id]
        self._lead_route_withdraw(route)
        state = self._session_states.get(route.session_id)
        if state is not None and not any(
                r.stage in lr.QUIET_STAGES
                for r in self._lead_session_routes(route.session_id)):
            state.pop("with_who", None)
        if route.ask_id:
            self._chief_ask_settle(ask_id=route.ask_id)
        self._lead_route_count("lead_route_closed", {
            "stage": route.stage, "outcome": outcome, "kind": route.kind,
            "run": route.run, "minutes": max(0, int((time.time() - route.raised_at) / 60))})
        self._lead_publish()

    def _lead_route_answered_decision(self, card_id: str,
                                      by_lead: bool = False) -> None:
        route = self._lead_routes.get(card_id)
        if route is None or route.kind != "decision":
            return
        raised = route.stage == lr.STAGE_PERSON
        # A Lead's act takes down only a red row raised for this question.
        other = by_lead and (
            route.why == "person_only"
            or (self._session_states.get(route.session_id) or {}).get(
                "asked_since") is not False)
        self._lead_route_close(route, "answered")
        if raised and not other:
            self._lead_drop(route.session_id, "answered")

    def _lead_route_dismissed(self, session_id: str) -> None:
        for route in self._lead_session_routes(session_id):
            self._lead_keep_dismissed(route.card_id)
            self._lead_route_close(route, "dismissed")

    def _lead_keep_dismissed(self, card_id: str) -> None:
        """A dismissed question is not filed again as the card's own item."""
        card = next((c for c in (getattr(self, "_board_state", None) or {}).get(
            "cards") or () if isinstance(c, dict)
            and str(c.get("id")) == card_id), None)
        if card and board_queue.decision_pending(card):
            self._chief_state().setdefault("card_dismissed", set()).add(
                self._queue_card_ident(
                    card_id, str(card.get("decision_question") or "")))

    def _lead_route_item_dismissed(self, ask_id: str) -> None:
        for route in list(self._lead_routes.values()):
            if route.ask_id == ask_id:
                self._lead_keep_dismissed(route.card_id)
                self._lead_route_close(route, "dismissed")
                self._lead_drop(route.session_id, "dismissed")

    def _lead_route_forget(self, session_id: str) -> None:
        """The session is gone. A quiet question still waits on its card, so
        it buzzes once."""
        for route in self._lead_session_routes(session_id):
            if route.stage in lr.QUIET_STAGES:
                route_push.send(self, "needs")
            self._lead_route_close(route, "ended")
        self.__dict__.get("_lead_route_rounds", {}).pop(session_id, None)
        self._lead_dialogs.pop(session_id, None)
        self._lead_acts.pop(session_id, None)
        self._lead_stops.pop(session_id, None)
        self._lead_own_untyped(session_id)

    # --- the briefing's pass ---------------------------------------------------

    def _lead_route_pass(self, state: dict, now: float, bob: str) -> list:
        """Hand new routes to their Leads, move the ones whose clock ran out
        and return the Chief Agent's lines. Runs in `_chief_pass`; the only
        place a route's words leave."""
        self._lead_route_links()
        for sid in {r.session_id for r in self._lead_routes.values()}:
            self._lead_route_state(sid)
        self._lead_route_chief_check(now)
        lines: list = []
        pool = {p["tab"]: p for p in self._delegate_pool("mission")}
        for route in list(self._lead_routes.values()):
            why = lr.due(route.stage, route.stage_at, route.acted_at, now)
            if why:
                self._lead_route_climb(route, why)
            if route.stage == lr.STAGE_LEAD:
                entry = pool.get(route.tab)
                if not route.handed_at:
                    self._lead_route_hand(route, entry, bob)
                elif entry is None or (entry["session_id"] != route.lead_sid
                                       and not self._lead_route_waiting(route)):
                    self._lead_route_climb(route, "undelivered")
            if (route.stage == lr.STAGE_CHIEF and route.told != bob
                    and self._lead_route_person_only(route)):
                self._lead_route_to_person(route, "person_only")
            if route.stage == lr.STAGE_CHIEF and route.told != bob:
                route.told, route.handed_at = bob, now
                card = self._lead_board_card(route.session_id, route.card_id)
                lines.append(chief.route_climb_line(
                    str((card or {}).get("title") or ""), route.card_id,
                    route.ask, route.why))
        return lines

    def _lead_route_waiting(self, route) -> bool:
        return any(e.get("route") == route.card_id for line in
                   (self._chief_state().get("queued") or {}).values()
                   for e in line)

    def _lead_route_hand(self, route, entry, bob: str) -> None:
        if entry is None or not entry["session_id"]:
            self._lead_route_climb(route, "no_lead")
            return
        if self._lead_route_person_only(route):
            self._lead_route_to_person(route, "person_only")
            return
        card = self._lead_board_card(route.session_id, route.card_id) or {}
        state = self._chief_state()
        rec = state.setdefault("coordinating", {}).get(route.card_id) or {}
        text = chief.coordination_text(
            route.kind, str(card.get("title") or ""), route.card_id,
            route.ask, str(rec.get("brief") or ""),
            own=rec.get("tab") == route.tab, routed=True,
            planning=route.run == lr.RUN_PLAN)
        ok, _ = self._delegate_queue(
            bob, "mission", route.tab, text, entry["label"], tied=True,
            kind="milestone", card=route.card_id, route=route.card_id)
        if not ok:
            self._lead_route_climb(route, "undelivered")
            return
        route.handed_at, route.lead_sid = time.time(), entry["session_id"]
        route.label = entry["label"]
        self._lead_quiet(route)

    def _lead_route_links(self) -> None:
        """A card whose link ended closes its route. One still in work, or
        a planning session's pop-up still standing, is the person's first:
        its question was never settled."""
        board = getattr(self, "_board_state", None) or {}
        if "cards" not in board or board.get("available") is False:
            return
        cards = {str(c.get("id")): c for c in board["cards"]
                 if isinstance(c, dict)}
        for route in list(self._lead_routes.values()):
            card = cards.get(route.card_id)
            if self._lead_board_card(route.session_id,
                                     route.card_id) is not None:
                continue
            unsettled = card is not None and (
                self._lead_dialog_id(route.session_id) == route.dialog
                if route.run == lr.RUN_PLAN
                else card.get("column_name") == "in_progress")
            if unsettled and route.stage in lr.QUIET_STAGES:
                self._lead_route_to_person(route, "backstop")
                continue
            self._lead_route_close(route, "ended")

    def _lead_route_chief_check(self, now: float) -> None:
        if self._chief_session_id():
            self.__dict__.pop("_lead_chief_gone_at", None)
            return
        if not any(r.stage in lr.QUIET_STAGES
                   for r in self._lead_routes.values()):
            self.__dict__.pop("_lead_chief_gone_at", None)
            return
        since = self.__dict__.setdefault("_lead_chief_gone_at", now)
        if now - since < lr.CHIEF_GONE_SECONDS:
            return
        for route in list(self._lead_routes.values()):
            self._lead_route_climb(route, "chief_gone")

    def _lead_route_wait_seconds(self, now: float):
        """The next moment the pass has something to do, or `None`."""
        waits = []
        for r in self._lead_routes.values():
            if r.stage not in lr.QUIET_STAGES:
                continue
            due = r.stage_at + lr.limit_for(r.stage) - now
            if r.stage == lr.STAGE_LEAD and r.acted_at:
                due = r.acted_at + lr.UNMOVED_SECONDS - now
            if not r.handed_at:
                due = 2.0
            waits.append(max(1.0, due))
        return min(waits) if waits else None

    # --- the tick: apart from the briefing ------------------------------------

    def _lead_route_tick(self, now: float) -> None:
        """The backstop, on `_snapshot_refresher`'s tick: raise what the
        briefing never handed over or let run past its clock, and whatever
        lost its record to a restart. Types nothing."""
        self._lead_route_links()
        for sid in {r.session_id for r in self._lead_routes.values()}:
            self._lead_route_state(sid)
        self._lead_route_chief_check(now)
        for route in list(self._lead_routes.values()):
            if lr.backstop(route.stage, route.stage_at, route.handed_at, now):
                self._lead_route_to_person(route, "backstop")
        held = {r.session_id for r in self._lead_routes.values()
                if r.stage in lr.QUIET_STAGES}
        for sid, state in list(self._session_states.items()):
            if not state.get("with_who") or sid in held:
                continue
            state.pop("with_who", None)
            if state.get("state") in ("working", "thinking"):
                # Nothing is raised over a working row and the restart lost
                # the route: a decision still waiting buzzes here.
                if any(c.get("decision_due")
                       for c in self._lead_session_cards(sid)):
                    route_push.send(self, "needs")
                self._lead_publish()
                continue
            self._lead_route_count("lead_route_climbed", {
                "to": "person", "why": "restart",
                "kind": ("question" if sid in self._pending_questions
                         else "decision")})
            self._lead_raise(sid, self._composed_stop(sid, state))
            self._lead_publish()
