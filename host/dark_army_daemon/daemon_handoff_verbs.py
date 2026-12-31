"""Lead Agents' hands on a Chief Agent hand-off (`docs/chief-agent.md`,
*What a hand-off may do*; `plans/2026-12-20-handoff-verbs.md`).

`dark_army_handoff_action` names one action and its target. The daemon
answers a Lead Agents conversation on Claude, and the Chief Agent for
`message` alone (below). A card action asks
whether the tab may press **that card** (`LeadPermissionMixin._lead_may`: the
cards it was handed, until each is finished or taken back); an action naming
no card needs a hand-off being worked on now
(`ChiefMixin._carries_chief_handoff`). Every action is the very
verb the person's own press calls — `dispatch_card`, `refine_card`,
`update_card`, `delete_card`, `run_card_review`, `message_card`,
`answer_card_decision`, `close_session_terminal(by_person=True)`,
`ask_start`, `unqueue_card` (hand-off only, start queue only), `start_deploy`, `request_rebuild`, `enrollment.enroll` /
`unenroll`, `clear_done_cards`, `clear_live` — so each re-runs that press's guards at the moment it fires and
gets nothing the press would not. A Settings row is pressed by the panel
itself (`setting_asks.press`, `SettingsPressWatcher`), through the row's own
code, so its arm-then-confirm verbs still take two presses.

Deploys (push, tag, release, TestFlight upload through the Deploy press;
rebuild, install and restart through Rebuild & restart) and the Settings
rows on the Security, Devices and Advanced pages, Restart, Quit and the kill
switch also need `persons_word`: the person's words, quoted, that asked for
exactly that. It is written to the diary beside the act, never sent anywhere. One press has a second way:
`rebuild` with `standing_decision: true` is the Chief Agent's own decision,
under the person's standing word of 22 Dec 2026
(`daemon_rebuild.request_standing_rebuild`, *He decides on Rebuild &
restart*). The mark is never a quote and opens nothing else.

`order_merges` puts the cards waiting to merge in an order somebody asked for
(`MergeLanesMixin.set_merge_order`); it names no card of its own and starts
nothing.

Two actions clear finished cards for **one** enrolled project, both needing
`root` and `persons_word`: `delete_done` deletes its Done cards for good and
is refused without the true `expected_count` and `expected_token` (the refusal
gives them); `hide_live` only hides its Live rows. There is no every-project
form.

`reopen` puts a finished card that is not merged back in Backlog with
`change`, the person's own words on what to change, and needs `persons_word`
too. It is `reset_card`, the person's Reopen, and it starts nothing. It is
refused once the card is merged or while its merge is under way, judged again
with the permission as the write fires. The words travel in a field of their
own, whole or refused, and are never in the diary, a log or analytics.

`goal_limit` sets how many cards one goal may file (40 to 100, 40 puts it
back), on a handed goal card, and needs `persons_word` too: no session,
least of all the goal's own pilot, can raise it by itself.

The Chief Agent has one card action of his own: `message`, with
`persons_word` and never `question`, to a card's agent or its review. It
needs no hand-off and makes nobody a coordinator; the board's dispatch switch
stops it as it stops a Lead's.

`deploy_stop`, `deploy_note` and `deploy_answer` act on one running Deploy,
named by `root` and `run_id` (`RUN_ACTIONS`): the person's own Stop, a line
marked as no answer, and the answer to a red test's question from the tab that
pressed that Deploy. None needs a quoted word. A stop and a note publish
nothing; `deploy_answer` can allow one repair and push, on the word already
quoted for that Deploy.

Still the person's, and on no action here: answering a permission prompt,
merging by hand and killing the pty broker.

One action reaches past the hand-off (21 Dec 2026, the person's word):
`start` / `start_new_tab` (`DIRECT_ACTIONS`) also answer a Lead Agents tab
on Claude the person types into directly, with no hand-off — the person's
own words in that tab are their word to start the card they asked for. It
is the same `dispatch_card`, `dispatch.guard` under `_dispatch_lock`, so a
refusal (the kill switch, the parallel limit, no plan) is the answer and a
queued card waits in the queue. Such a start makes no coordination, with one
exception: in a turn Dark Army itself woke (nothing the person typed since its
last line into the tab) the start is still followed, as the hand-off's. A
queued start is followed too.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time

from . import (board, board_queue, card_change_request, dispatch, enrollment,
               goals, lead_permission, lead_route, loops, merges, rebuild_state,
               review_run, scout_report, setting_asks, steering)

logger = logging.getLogger(__name__)

#: Every action, by name. The order is the tool's enum order.
CARD_ACTIONS = ("start", "start_new_tab", "refine", "edit", "priority",
                "remove", "attach_plan", "attach_report", "review_only",
                "message", "answer", "pick", "close", "request_start",
                "unqueue", "goal_limit", "reopen")
DEPLOY_ACTIONS = ("deploy", "rebuild")
PROJECT_ACTIONS = ("enroll", "unenroll")
SETTING_ACTIONS = ("setting",)
CLEAR_ACTIONS = ("delete_done", "hide_live")
MERGE_ACTIONS = ("order_merges",)
#: A running Deploy: no card and no quoted word, a live hand-off only.
RUN_ACTIONS = ("deploy_stop", "deploy_note", "deploy_answer")
ACTIONS = (CARD_ACTIONS + DEPLOY_ACTIONS + PROJECT_ACTIONS + SETTING_ACTIONS
           + CLEAR_ACTIONS + MERGE_ACTIONS + RUN_ACTIONS)

#: The card fields `edit` may write: what the card sheet's Save writes.
EDIT_FIELDS = ("title", "summary", "prompt")
#: The columns `remove` may touch: the person's Delete on a waiting card.
REMOVABLE_COLUMNS = ("prep", "backlog")
#: The Settings pages whose rows also need the person's quoted word.
GUARDED_SETTING_SECTIONS = frozenset({"security", "devices", "advanced"})
#: Rows no hand-off presses: the desk key opens every write on this Mac.
PERSON_ONLY_ROWS = frozenset({"custom:copyDeskToken",
                              "toggle:set_chief_rebuilds",
                              "toggle:set_fast_track",
                              "toggle:set_factory_fixes",
                              "toggle:set_deploy_repairs"})
PERSON_ONLY_REFUSAL = "only the person may copy the desk key"
CHIEF_REBUILDS_REFUSAL = (
    "only the person may change whether the Chief Agent rebuilds Dark Army")
FACTORY_FIXES_REFUSAL = (
    "only the person may turn the Delivery Agent's own fixes on or off")
FAST_TRACK_REFUSAL = "only the person may turn fast track on or off"
DEPLOY_REPAIRS_REFUSAL = (
    "only the person may change whether a deploy repairs a red test by itself")
#: The footer's rows (restart, quit, the kill switch) need the person's word
#: too: the panel lists them under `footer`, not on a guarded page.
WORD_ROWS = frozenset({"send:restart", "send:quit_app",
                       "custom:killSwitch"})
#: How long a pressed row waits for the panel, as `OPEN`'s freshness.
PRESS_FRESH_SECONDS = 30
MAX_WORD_CHARS = 300
MAX_TEXT_CHARS = 2000

HANDOFF_REFUSAL = (
    "only Lead Agents working on a Chief Agent hand-off may do that "
    "(start and start_new_tab also answer a Lead Agents tab on Claude)")
UNKNOWN_ACTION_REFUSAL = "no such hand-off action"
WORD_REFUSAL = (
    "this needs the person's word: quote what they said, in persons_word")
REBUILD_WORD_REFUSAL = (
    f"{WORD_REFUSAL}, or, when it is the Chief Agent's own decision, send "
    "standing_decision: true")
NO_CARD_REFUSAL = "no card has that id"
REMOVE_COLUMN_REFUSAL = "only Prep and Backlog cards can be removed"
REPORT_NOT_SCOUT = board.REPORT_NOT_SCOUT_REFUSAL
NO_SESSION_REFUSAL = ("nobody is building or planning that card now, so "
                      "there is no agent to reach")
PLANNING_PICK_ONLY_REFUSAL = (
    "that card is still being planned: only pick reaches its agent, on a "
    "pop-up it marked routine or with the person's quoted answer; any other "
    "question is the person's, so tell them it is waiting")
NO_DIALOG_REFUSAL = "that card's session is not stopped on a question"
NO_REVIEW_REFUSAL = ("nobody is reviewing that card now, so there is no "
                     "review to reach")
REVIEW_AT_WORK = ('; its review is at work, and target "review" reaches it')
CHIEF_NOTE_ONLY_REFUSAL = (
    "the Chief Agent's message answers no question: leave out question, and "
    "quote the person in persons_word")
TARGET_REFUSAL = ('target is for message alone, and is "building" or '
                  '"review"')
LONG_QUOTE_REFUSAL = (
    f"that quote is longer than {MAX_WORD_CHARS} characters; quote less of "
    "what the person said")
PICKS_REFUSAL = ("give picks: one list of 1-based option numbers per "
                 "question, in the dialog's order")
#: The actions a Lead Agents tab on Claude may also take when the person
#: typed the request into it directly, with no Chief Agent hand-off: the
#: Start press, every guard included.
DIRECT_ACTIONS = ("start", "start_new_tab")
#: What a turn holding only a routed question may press, on that card
#: (`lead_route.py`), and the three a Lead answers a card agent with at all:
#: each is checked against whose question it is (`_lead_may_deliver`).
ROUTE_ACTIONS = ("pick", "answer", "message")
ROUTE_ONLY_REFUSAL = (
    "this turn holds one card's question only: pick, answer or message on "
    "that card")
#: The card actions that do not make the tab the card's coordinator.
UNCOORDINATED_ACTIONS = ("remove", "close", "request_start", "unqueue",
                         "goal_limit")
UNQUEUE_NOT_QUEUED_REFUSAL = "that card is not in the start queue"
REOPEN_EMPTY_REFUSAL = (
    "say in change what the person wants changed, in their own words")
REOPEN_NOT_DONE_REFUSAL = "only a finished card in Done can be reopened"
REOPEN_MERGED_REFUSAL = (
    "nothing is left to merge on that card, so file a new card for the change")
REOPEN_MERGING_REFUSAL = "its merge is under way; ask again when it has ended"
LIMIT_NOT_GOAL_REFUSAL = "only a goal card has a card limit"
LIMIT_FINISHED_REFUSAL = "that goal is finished; its card limit stays"
LIMIT_NUMBER_REFUSAL = (
    f"give card_limit as a whole number from {goals.MAX_GOAL_CARDS} to "
    f"{goals.GOAL_CARDS_CEILING}")
LIMIT_CHARTER_REFUSAL = (
    "that goal's charter cannot be read, so its card limit stays")
LIMIT_LOOP_REFUSAL = (
    "a standing loop has its own open-card limit, not a card limit")
NO_ROOT_REFUSAL = "name the project's folder in root"
NOT_PROJECT_REFUSAL = "that folder is not an enrolled project"
NO_DEPLOY_REFUSAL = "no deploy is running in that project"
DONE_UNREAD_REFUSAL = "Dark Army could not read Done; nothing was cleared"
SETTING_KIND_REFUSAL = (
    "that row has no press: it is a heading of other rows")


def needs_word(action: str, section: str = "") -> bool:
    """Whether `action` (on a Settings row in `section`) needs the
    person's quoted word."""
    if action in DEPLOY_ACTIONS or action in CLEAR_ACTIONS \
            or action in ("goal_limit", "reopen"):
        return True
    return action == "setting" and section in GUARDED_SETTING_SECTIONS


def outcome_for(ok: bool) -> str:
    return "done" if ok else "refused"


class HandoffVerbsMixin:
    """Mixed into `BobDaemon`."""

    async def handoff_action(self, session_id: str, action: str,
                             args: dict) -> tuple:
        """`(ok, detail, title)`. See the module docstring."""
        action = str(action or "").strip()
        if action not in ACTIONS:
            return False, UNKNOWN_ACTION_REFUSAL, ""
        # Before the direct actions: a routed turn cannot press Start.
        scope = self._handoff_scope(session_id)
        narrow = scope not in ("", "all")
        if narrow and (action not in ROUTE_ACTIONS or str(
                (args or {}).get("card_id") or "").strip() != scope):
            self._track_handoff(action, "not_held", "none")
            return False, ROUTE_ONLY_REFUSAL, ""
        on_handoff = self._carries_chief_handoff(session_id)
        lead = self._lead_of(session_id)
        # The Chief Agent's one card action: a note, on the person's word.
        by_chief = action == "message" and self._is_chief_session(session_id)
        if action in CARD_ACTIONS:
            if lead is None and not by_chief and not (
                    action in DIRECT_ACTIONS
                    and self._may_start_directly(session_id)):
                return False, HANDOFF_REFUSAL, ""
        elif not on_handoff:
            if lead is None:
                return False, HANDOFF_REFUSAL, ""
            self._permission_refused(session_id)
            self._track_handoff(action, "not_held", "none")
            return False, lead_permission.NO_LIVE_HANDOFF_WORDS, ""
        via = "live"
        args = dict(args or {})
        word = str(args.get("persons_word") or "").strip()[:MAX_WORD_CHARS]
        # Only `rebuild`, only the exact boolean, and the person's own word
        # wins: then it is their press.
        standing = (action == "rebuild" and not word
                    and args.get("standing_decision") is True)
        if by_chief and not word:
            return False, WORD_REFUSAL, ""
        if by_chief and str(args.get("question") or "").strip():
            return False, CHIEF_NOTE_ONLY_REFUSAL, ""
        if action in CARD_ACTIONS:
            # Read before the press: only machine wakes since the last line
            # Dark Army typed here keep this start the hand-off's.
            woken = not on_handoff and self._woken_by_dark_army(session_id)
            # A Lead's answer to a routed question is recorded before the
            # press, so the turn it starts reads as the Lead's.
            act = (self._lead_act(
                session_id, str(args.get("card_id") or "").strip(),
                str(args.get("target") or ""))
                if action in ROUTE_ACTIONS else None)
            ok, detail, title, via, refused = await self._handoff_card(
                action, args, session_id, routed=scope if narrow else "")
            self._lead_act_done(session_id, act, ok)
            if refused:
                self._track_handoff(action, "not_held", "none")
                return False, detail, title
            card_id = str(args.get("card_id") or "").strip()
            held = via in ("handed", "turn", "milestone")
            follow = ((held or (via == "direct" and action in DIRECT_ACTIONS
                                and (on_handoff or woken)))
                      and action not in UNCOORDINATED_ACTIONS)
            # A question's hand-over never makes the tab the coordinator.
            follow = follow and not narrow
            if follow and not ok and action in DIRECT_ACTIONS:
                # A queued start refuses, and is still to be followed.
                follow = await self._start_queued(card_id)
            elif not ok:
                follow = False
            if follow:
                self._chief_coordinate(session_id, card_id)
                if via == "turn":
                    self._permission_pressed(session_id, card_id)
            if action in ("start", "start_new_tab", "refine") and follow:
                note = self._wake_note(session_id, card_id)
                if note:
                    detail = f"{detail} {note}"
        elif standing:
            ok, detail = await self.request_standing_rebuild(session_id)
            title = ""
            if ok:
                self._lead_pressed(session_id)
        elif action in DEPLOY_ACTIONS:
            if not word:
                return False, (REBUILD_WORD_REFUSAL if action == "rebuild"
                               else WORD_REFUSAL), ""
            ok, detail, title = await self._handoff_deploy(
                action, args, session_id)
            if ok:
                self._lead_pressed(session_id)
        elif action in RUN_ACTIONS:
            ok, detail, title = await self._handoff_deploy_run(session_id, action,
                                                        args)
        elif action in MERGE_ACTIONS:
            ok, detail = await self.set_merge_order(args.get("card_ids"),
                                                    args.get("reasons"))
            title = ""
        elif action in PROJECT_ACTIONS:
            ok, detail, title = await self._handoff_project(action, args)
        elif action in CLEAR_ACTIONS:
            if not word:
                return False, WORD_REFUSAL, ""
            ok, detail, title = await self._handoff_clear(action, args)
        else:
            ok, detail, title = await self._handoff_setting(args, word)
        try:
            self._log_event("handoff_action", project="", title=title,
                            card_id=str(args.get("card_id") or "")[:64],
                            session_id=session_id, nickname="",
                            detail={"action": action, "ok": bool(ok),
                                    "handoff": via in (
                                        "handed", "turn", "milestone",
                                        "live"),
                                    "persons_word": word,
                                    "standing_decision": standing,
                                    "by": "chief" if self._is_chief_session(
                                        session_id) else "lead"})
        except Exception:
            logger.debug("could not log a hand-off action", exc_info=True)
        self._track_handoff(action, outcome_for(ok), via)
        return ok, detail, title

    def _track_handoff(self, action: str, outcome: str, via: str) -> None:
        self.track_event("handoff_action_used", {
            "action": action, "outcome": outcome, "via": via})

    def _permission_pressed(self, session_id: str, card_id: str) -> None:
        """A followed press in a hand-off that listed no cards (an older tool
        list): the card is held from now. An answer's or a milestone's turn
        gives nothing."""
        live = self._live_record(session_id)
        lead = self._lead_of(session_id)
        if (not live or live.get("kind", "handoff") != "handoff" or lead is None
                or not lead[1] or not card_id):
            return
        grant = self._grants().get(card_id)
        if grant and grant["state"] == lead_permission.TAKEN_BACK \
                and grant["tab"] == lead[0]:
            return
        self._permission_give(card_id, lead[0], lead[1], lead[2], "pressed")
        self._permission_cap(lead[0], lead[2])
        self._chief_save_lines()

    def _woken_by_dark_army(self, session_id: str) -> bool:
        """Whether nothing the person typed has reached this Lead tab since
        the last line Dark Army typed there (that line's own prompt hook is
        the one step allowed). Gives no right to any action."""
        handed = self._chief_state().setdefault("handed", {}).get(session_id)
        if not handed:
            return False
        submits = int((self.__dict__.get("_prompt_submits") or {}).get(
            session_id, 0))
        return submits <= int(handed.get("submits", 0)) + 1

    async def _start_queued(self, card_id: str) -> bool:
        card = (await self._board_call("get", card_id)
                if card_id and self._board is not None else None)
        return bool(card) and str(card.get("queue_state") or "") == "queued"

    def _may_start_directly(self, session_id: str) -> bool:
        """A Lead Agents conversation on Claude — the main tab or an extra
        one, never the Chief Agent and never a Support Agents tab on the local model —
        which the person speaks to directly: `DIRECT_ACTIONS` only."""
        if not session_id or self._is_chief_session(session_id):
            return False
        return self._may_review_merge(session_id)

    async def _handle_handoff_action_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port)) or ""
                      ) if port else ""
        if not session_id or not self._channel_proved(msg):
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        args = msg.get("args")
        ok, detail, title = await self.handoff_action(
            session_id, str(msg.get("action") or ""),
            args if isinstance(args, dict) else {})
        by_chief = self._is_chief_session(session_id)
        if ok:
            if by_chief:
                logger.info("the Chief Agent sent a card's agent a message")
            else:
                logger.info(
                    "Lead Agents did %s on the Chief Agent's hand-off",
                    str(msg.get("action") or ""))
        return {"ok": bool(ok), "detail": detail, "title": title,
                **({"chief": True} if by_chief else {})}

    # --- cards -------------------------------------------------------------

    async def _handoff_card(self, action: str, args: dict,
                            session_id: str, routed: str = "") -> tuple:
        """`(ok, detail, title, via, refused)`: `refused` when the tab may not
        press this card; `via` says how it may (`lead_permission.decide`, or
        `direct` for the person's own word in the tab)."""
        def plain(ok, detail, title, via="none"):
            return ok, detail, title, via, False

        if self._board is None:
            return plain(False, "the board is not open", "")
        card_id = str(args.get("card_id") or "").strip()
        if not card_id or len(card_id) > 64:
            return plain(False, "name the card by its id", "")
        card = await self._board_call("get", card_id)
        if not card:
            return plain(False, NO_CARD_REFUSAL, "")
        title = str(card.get("title") or "")
        # After the last read before the press: a take-back cannot slip in.
        by_chief = action == "message" and self._is_chief_session(session_id)
        if by_chief and not self.board_dispatch_enabled:
            return (False, lead_permission.refusal("switched_off", title,
                                                   card_id),
                    title, "none", True)
        may, via = ((True, "chief") if by_chief
                    else self._lead_may(session_id, card))
        # A turn holding one card's question answers its builder only: the
        # review takes a Lead that holds the card.
        if (routed and routed == card_id
                and str(args.get("target") or "") != lead_route.RUN_REVIEW):
            may, via = True, "milestone"

        def held_merged(reason: str) -> str:
            """A reopen's own words for a finished card: the tab that holds
            it is told to file a new one, any other that it holds nothing."""
            if action != "reopen" or reason != "finished":
                return ""
            lead = self._lead_of(session_id)
            tab, terminal = (lead[0], lead[1]) if lead else ("", "")
            grant = self._grants().get(card_id) or {}
            if (grant.get("state") == lead_permission.HELD
                    and grant.get("tab") == tab
                    and grant.get("terminal") == terminal):
                return REOPEN_MERGED_REFUSAL
            self._permission_refused(session_id)
            return lead_permission.refusal("not_handed", title, card_id)

        if not may:
            if (action in DIRECT_ACTIONS
                    and self._may_start_directly(session_id)
                    and not self._permission_stopped_direct(session_id,
                                                            card_id)):
                via = "direct"
            else:
                return (False, held_merged(via) or self._permission_refusal(
                    session_id, action, card, via), title, "none", True)

        def still() -> str:
            """The refusal, if the permission ended while the file was read."""
            now_may, reason = self._lead_may(session_id, card)
            return "" if now_may else (
                held_merged(reason) or self._permission_refusal(
                    session_id, action, card, reason))

        text = str(args.get("text") or "").strip()[:MAX_TEXT_CHARS]
        # Checked as it fires, on every path to here: the person's question
        # is never answered by a Lead. The record goes with the words and is
        # judged again where they are typed.
        record = None
        target = str(args.get("target") or "")
        if target and (action != "message"
                       or target not in lead_route.TARGETS):
            return plain(False, TARGET_REFUSAL, title, via)
        target = target or lead_route.TARGETS[0]
        if action == "message" and len(str(args.get("persons_word")
                                           or "").strip()) > MAX_WORD_CHARS:
            return plain(False, LONG_QUOTE_REFUSAL, title, via)
        if action in ROUTE_ACTIONS or action == "close":
            on_card, run = self._lead_target(card, target)
            refusal = ""
            if target == lead_route.RUN_REVIEW:
                refusal = "" if on_card else NO_REVIEW_REFUSAL
            elif not on_card or (action == "message"
                                 and run == lead_route.RUN_BUILD
                                 and card.get("link_state") != "live"):
                refusal = NO_SESSION_REFUSAL
                if (action == "message"
                        and self._lead_review_session(card_id)):
                    refusal += REVIEW_AT_WORK
            if refusal:
                if action == "message":
                    self._lead_message_refused(
                        {"act": action, "card_id": card_id, "target": target},
                        "no_session", by_chief)
                return plain(False, refusal, title, via)
            if run == lead_route.RUN_PLAN and action != "pick":
                return plain(False, PLANNING_PICK_ONLY_REFUSAL, title, via)
        if action in ROUTE_ACTIONS:
            record = self._lead_act_record(session_id, action, card, args)
            why = self._lead_may_deliver(record, card)
            if why:
                match = self._lead_refusal_match(record, why, card)
                if action == "message":
                    self._lead_message_refused(record, why, by_chief,
                                               match.rule)
                else:
                    self._lead_log_refusal(record, why, match.rule)
                no_dialog = (action == "pick" and why == "changed"
                             and not record["dialog"])
                return plain(False, NO_DIALOG_REFUSAL if no_dialog
                             else lead_route.refusal_words(why, match.words),
                             title, via)
        if action in ("start", "start_new_tab"):
            ok, detail = await self.dispatch_card(
                card_id, **({"own_terminal": True}
                            if action == "start_new_tab" else {}))
            # A split is the start taken up, not a refusal.
            ok = ok or dispatch.is_split_reply(detail)
        elif action == "refine":
            ok, detail = await self.refine_card(card_id)
        elif action in ("edit", "priority"):
            fields = self._handoff_fields(action, args)
            if not fields:
                return plain(False, (
                    "name what to change: title, summary or notes"
                    if action == "edit"
                    else "give a priority from 0 to 100"), title, via)
            moved, detail = await self.update_card(card_id, fields)
            ok = moved is not None
        elif action == "remove":
            if str(card.get("column_name") or "") not in REMOVABLE_COLUMNS:
                return plain(False, REMOVE_COLUMN_REFUSAL, title, via)
            ok, detail = await self.delete_card(card_id)
            if ok:
                self._permission_end(card_id, "removed")
        elif action == "attach_plan":
            ok, detail = await self._handoff_attach(
                card, args, report=False, still=still,
                session_id=session_id)
        elif action == "attach_report":
            ok, detail = await self._handoff_attach(
                card, args, report=True, still=still)
        elif action == "review_only":
            ok, detail = await self.run_card_review(card_id)
        elif action in ROUTE_ACTIONS:
            # Refused after a wait, the Lead is told (`daemon_answer_ending`).
            with steering.telling({"to": "lead", "act": record}):
                if action == "message":
                    # A handed-on answer types the person's quote, not the
                    # Lead's words.
                    ok, detail = await self.message_card(
                        card_id,
                        record["quote"] if record["row"] == "word" else text,
                        lead=record)
                elif action == "answer":
                    ok, detail = await self.answer_card_decision(
                        card_id, text,
                        str(card.get("decision_question") or ""), lead=record)
                else:
                    ok, detail = await self._handoff_pick(
                        args.get("picks"), record)
        elif action == "close":
            ok, detail = await self.close_session_terminal(
                str(card.get("session_id") or ""), by_person=True)
        elif action == "unqueue":
            # The board button's own verb, narrowed to the start queue: it
            # also clears a Review & merge wait, which stays the person's.
            if str(card.get("queue_state") or "") != "queued":
                return plain(False, UNQUEUE_NOT_QUEUED_REFUSAL, title, via)
            ok, detail = await self.unqueue_card(card_id)
        elif action == "goal_limit":
            ok, detail = await self._handoff_goal_limit(card, args, still)
        elif action == "reopen":
            ok, detail = await self._handoff_reopen(card, args, still)
        else:  # request_start
            asked, detail = await self.ask_start(
                self._mission_session_for_ask(), card_id)
            ok = asked is not None
        return plain(bool(ok), str(detail or ("done" if ok else "refused")),
                     title, via)

    async def _handoff_goal_limit(self, card: dict, args: dict,
                                  still) -> tuple:
        """Set how many cards one goal may file, on the person's quoted word.
        Touches the number only: not the pilot, its terminal or its column;
        the next board pass reads it. A standing decision never stands in."""
        if not str(args.get("persons_word") or "").strip():
            return False, WORD_REFUSAL
        if str(card.get("kind") or "") != goals.KIND_GOAL:
            return False, LIMIT_NOT_GOAL_REFUSAL
        if str(card.get("column_name") or "") == "done":
            return False, LIMIT_FINISHED_REFUSAL
        limit = args.get("card_limit")
        if (isinstance(limit, bool) or not isinstance(limit, int)
                or not goals.MAX_GOAL_CARDS <= limit
                <= goals.GOAL_CARDS_CEILING):
            return False, LIMIT_NUMBER_REFUSAL
        loop = asyncio.get_running_loop()
        charter = await loop.run_in_executor(
            None, goals.read_charter, str(card.get("plan_path") or ""),
            str(card.get("root") or ""))
        if goals.check_charter(charter):
            return False, LIMIT_CHARTER_REFUSAL
        if loops.is_loop(charter):
            return False, LIMIT_LOOP_REFUSAL
        # The read awaited: the permission may have ended meanwhile.
        ended = still()
        if ended:
            return False, ended
        written, detail = await self._board_call(
            "set_goal_card_limit", card["id"], limit)
        if written is None:
            return False, str(detail or "Dark Army could not set it")
        cards = await self._board_call("cards") or []
        await self._publish_board()
        count = len(goals.goal_children(card["id"], cards))
        return True, f"this goal may now file {limit} cards; it has {count}"

    def _reopen_card_refusal(self, row: dict, fixing: bool = False) -> str:
        """Why this card may not be reopened now, or `""`: finished, a branch
        still to merge, and no merge of it under way. A press that only waits
        in the Review & merge line drops itself once the card leaves Done."""
        cid = str((row or {}).get("id") or "")
        if str((row or {}).get("column_name") or "") != "done":
            return REOPEN_NOT_DONE_REFUSAL
        if (str(row.get("merge_state") or "") == "merged"
                or not board_queue.merge_pending(row)):
            return REOPEN_MERGED_REFUSAL
        # `_merge_hold`: a merge, a batch's turn or a helper just started.
        if (fixing or self._merge_hold(cid)
                or self._review_merge_phase(cid) in ("reviewing", "approved")):
            return REOPEN_MERGING_REFUSAL
        return ""

    async def _handoff_reopen(self, card: dict, args: dict, still) -> tuple:
        """The person's Reopen with their words, on their quoted word. The
        branch and folder stay, and nothing starts."""
        word = str(args.get("persons_word") or "").strip()[:MAX_WORD_CHARS]
        if not word:
            return False, WORD_REFUSAL
        words, refusal = card_change_request.clean(args.get("change"))
        if refusal:
            return False, refusal
        if not words:
            return False, REOPEN_EMPTY_REFUSAL
        # A Fix helper past its bind window is seen only among the sessions
        # in the folder, which blocks: read before the write's lock.
        fixing = False
        if (merges.fix_state(str(card.get("merge_state") or ""),
                             str(card.get("merge_note") or ""))
                in merges.FIXABLE_STATES):
            fixing = (await asyncio.get_running_loop().run_in_executor(
                None, self._merge_fixer, card["id"],
                str(card.get("worktree_path") or "")))[0]
        refusal = self._reopen_card_refusal(card, fixing)
        if refusal:
            return False, refusal
        # Permission and merge are both judged again as the write fires.
        moved, detail = await self.reset_card(
            card["id"], {"column_name": "backlog", "change_request": words},
            check=lambda row: still()
            or self._reopen_card_refusal(row, fixing))
        if moved is None:
            return False, str(detail or "Dark Army could not reopen it")
        await self._chief_card_note(
            card["id"],
            f"Reopened by Lead Agents on the person's word: {word}")
        await self._publish_board()
        return True, ("the card is in Backlog with those words; start is the "
                      "next press")

    def _lead_message_refused(self, record: dict, why: str,
                              by_chief: bool, rule: str = "") -> None:
        """A message refused at the press: logged and counted, never its
        words."""
        self._lead_log_refusal(record, why, rule)
        self.track_event("lead_message_refused", {
            "target": record.get("target") or lead_route.TARGETS[0],
            "by": "chief" if by_chief else "lead", "why": why,
            "rule": rule or "none"})

    async def _handoff_pick(self, picks, record: dict) -> tuple:
        """Pick the options of the question dialog the card's session is
        stopped on: the person's own press on that dialog
        (`answer_questions`, which re-reads the dialog at the instant of the
        act and refuses a pick it does not hold). `picks` is one list of
        1-based option numbers per question, in order; a bare number is a
        question of one pick."""
        sid = str(record.get("session") or "")
        if not sid:
            return False, NO_SESSION_REFUSAL
        if not record.get("dialog"):
            return False, NO_DIALOG_REFUSAL
        if isinstance(picks, (int, str)) and not isinstance(picks, bool):
            picks = [picks]
        if not isinstance(picks, (list, tuple)) or not picks or len(picks) > 4:
            return False, PICKS_REFUSAL
        groups = []
        try:
            for group in picks:
                if isinstance(group, bool):
                    return False, PICKS_REFUSAL
                if isinstance(group, (int, str)):
                    group = [group]
                if not isinstance(group, (list, tuple)) or not group:
                    return False, PICKS_REFUSAL
                groups.append([int(n) - 1 for n in group])
        except (TypeError, ValueError):
            return False, PICKS_REFUSAL
        return await self.answer_questions(sid, record["dialog"], groups,
                                           lead=record)

    def _mission_session_for_ask(self) -> str:
        """`ask_start` is Lead Agents' own verb: the main conversation's
        session answers it, as when Lead Agents asks directly."""
        snap = self.mission_snapshot() or {}
        return str(snap.get("session_id") or "")

    @staticmethod
    def _handoff_fields(action: str, args: dict) -> dict:
        if action == "priority":
            try:
                score = int(args.get("priority"))
            except (TypeError, ValueError):
                return {}
            if not 0 <= score <= 100:
                return {}
            # A string, as both clients send it (`_BOARD_FIELDS`' note).
            return {"priority": str(score)}
        out = {}
        for key in EDIT_FIELDS:
            source = "notes" if key == "prompt" else key
            value = args.get(source, args.get(key))
            if isinstance(value, str) and value.strip():
                out[key] = value.strip()[:4000]
        return out

    async def _handoff_attach(self, card: dict, args: dict, *,
                              report: bool, still,
                              session_id: str = "") -> tuple:
        """Attach a plan or a report to a named card: the session verbs'
        checks (`_plan_path_refusal`, and for a report the scout kind and
        `_report_shape_refusal`) and the same store writes."""
        path = str(args.get("path") or "").strip()[:1024]
        if not path:
            return False, "give the file's path"
        root = str(card.get("root") or "")
        loop = asyncio.get_running_loop()
        resolved, refusal = await loop.run_in_executor(
            None, self._plan_path_refusal, root, path)
        if refusal:
            return False, refusal
        if report:
            if str(card.get("kind") or "") != board.KIND_SCOUT:
                return False, REPORT_NOT_SCOUT
            refusal = await loop.run_in_executor(
                None, self._report_shape_refusal, root, resolved)
            if refusal:
                return False, refusal
            header = await loop.run_in_executor(
                None, scout_report.read_header, resolved)
            ended = still()
            if ended:
                return False, ended
            attached, detail = await self._board_call(
                # The store binds a report to the scout's own session.
                "attach_report", card["id"], resolved,
                str(card.get("session_id") or ""),
                verdict=header.get("verdict", ""),
                recommendation=header.get("recommendation", ""))
            if attached is not None:
                await self._publish_board()
            return attached is not None, str(detail or "report attached")
        ended = still()
        if ended:
            return False, ended
        attached, detail = await self._board_call(
            "attach_plan", card["id"], resolved, "")
        if attached is None:
            return False, str(detail or "Dark Army refused the plan")
        attached = await self._seed_from_plan(attached, resolved)
        await self._publish_board()
        self._log_card_event(attached, "card_plan_attached", session_id="",
                             plan_path=os.path.basename(str(resolved or "")))
        self._schedule_auto_start(attached)
        note = await loop.run_in_executor(None, self._size_note, attached)
        if note:
            self._note_split_asked(attached["id"], session_id)
        return True, f"plan attached. {note}" if note else "plan attached"

    # --- deploys -----------------------------------------------------------

    async def _handoff_deploy(self, action: str, args: dict,
                              session_id: str) -> tuple:
        if action == "rebuild":
            # The diary's *on your word*, noted before the app reports the
            # build it starts.
            self._rb_next_by = "person_word"
            ok, detail = self.request_rebuild()
            # `already` and a replay start no build to put a name to.
            if not ok or detail != rebuild_state.REBUILD_STARTED:
                self._rb_next_by = ""
            return bool(ok), str(detail or ""), ""
        root = str(args.get("root") or "").strip()
        if not root:
            return False, NO_ROOT_REFUSAL, ""
        lead = self._lead_of(session_id)
        pressed = {"tab": lead[0], "terminal": lead[1], "label": lead[2]} \
            if lead else None
        ok, detail = await self.start_deploy(
            root, **({"pressed": pressed} if pressed else {}))
        return bool(ok), str(detail or ""), os.path.basename(root)

    async def _handoff_deploy_run(self, session_id: str, action: str,
                           args: dict) -> tuple:
        """`deploy_stop`, `deploy_note` or `deploy_answer` on `root`'s running
        Deploy. The run is named by `run_id`, so a press never hits a newer
        one."""
        root = str(args.get("root") or "").strip()
        if not root:
            return False, NO_ROOT_REFUSAL, ""
        canonical = dispatch.normalise_root(root)
        title = os.path.basename(canonical.rstrip("/"))
        with self._review_lock:
            live = next((dict(r) for r in reversed(self._review_runs)
                         if r.get("mode") == "deploy"
                         and r.get("root") == canonical
                         and r.get("state") in review_run.LIVE_STATES), None)
        if live is None:
            return False, NO_DEPLOY_REFUSAL, title
        run_id = str(args.get("run_id") or "").strip()
        if run_id != live["id"]:
            version = str(live.get("release_version") or "")
            return False, (
                f"name the running deploy in run_id: {live['id']}"
                + (f" (version {version})" if version else "")), title
        lead = self._lead_of(session_id)
        by = str(lead[2] if lead else "") or "a Lead Agent"
        if action == "deploy_stop":
            ok, detail = await self.stop_deploy_run(run_id, by)
        elif action == "deploy_note":
            ok, detail = await self.note_deploy_run(run_id, by,
                                                    args.get("text"))
        else:
            ok, detail = await self.answer_deploy_run(
                run_id, session_id, str(args.get("text") or "").strip())
        return bool(ok), str(detail or ""), title

    # --- finished cards, one project ---------------------------------------

    async def _handoff_clear(self, action: str, args: dict) -> tuple:
        """`delete_done` (deletes one project's Done cards, on the exact set)
        or `hide_live` (only hides its Live rows)."""
        root = str(args.get("root") or "").strip()
        if not root:
            return False, NO_ROOT_REFUSAL, ""
        loop = asyncio.get_running_loop()

        def resolve():
            try:
                norm = dispatch.normalise_root(root)
            except (OSError, ValueError):
                norm = ""
            return norm, enrollment.enrolled_roots()

        norm, enrolled = await loop.run_in_executor(None, resolve)
        if not norm or norm not in enrolled:
            return False, NOT_PROJECT_REFUSAL, ""
        title = os.path.basename(norm.rstrip("/")) or norm
        if action == "hide_live":
            ok, detail = await self.clear_live(root=norm)
            return bool(ok), str(detail or ""), title
        try:
            reading = await self._done_project_reading(norm)
        except Exception:
            logger.warning("could not read Done for a hand-off clear",
                           exc_info=True)
            return False, DONE_UNREAD_REFUSAL, title
        # The folder too: two projects can share a name.
        named = f"{title} ({norm})"
        if not reading:
            return False, (f"{named} has no finished cards; nothing was "
                           "cleared"), title
        count = args.get("expected_count")
        token = str(args.get("expected_token") or "")
        if (isinstance(count, bool) or not isinstance(count, int)
                or count != reading["count"] or token != reading["token"]):
            return False, (
                f"nothing was cleared. {named} has {reading['count']} "
                f"finished cards, {reading['live']} of them shown under Live. "
                "To delete them for good, send delete_done again with "
                f"expected_count {reading['count']} and expected_token "
                f"{reading['token']}."), title
        ok, deleted, detail = await self.clear_done_cards(
            count, token, root=norm)
        if ok:
            detail = f"deleted {deleted} finished cards of {title}"
        return bool(ok), str(detail or ""), title

    # --- projects ----------------------------------------------------------

    async def _handoff_project(self, action: str, args: dict) -> tuple:
        """Enrol or un-enrol, as Settings' rows do through
        `ApiServer._enrollment`: the module's own checks, then the rail."""
        root = str(args.get("root") or "").strip()
        if not root:
            return False, NO_ROOT_REFUSAL, ""
        loop = asyncio.get_running_loop()
        fn = enrollment.enroll if action == "enroll" else enrollment.unenroll
        ok, detail = await loop.run_in_executor(None, fn, root)
        if ok and action == "enroll":
            try:
                await self.set_board_project_shown(root, True)
            except Exception:
                logger.warning("enrolled %s but could not show it", root,
                               exc_info=True)
        if ok:
            try:
                await self._publish_board()
            except Exception:
                logger.debug("could not republish after %s", action,
                             exc_info=True)
        return bool(ok), str(detail or ""), os.path.basename(root)

    # --- settings ----------------------------------------------------------

    async def _handoff_setting(self, args: dict, word: str) -> tuple:
        """Press one Settings row: the daemon checks the row against the
        list the panel published, then publishes the press; the panel runs
        the row's own code (`SettingsActions.pressRow`)."""
        entries = self._setting_inventory_entries()
        if not entries:
            return False, setting_asks.NO_LIST_REFUSAL, ""
        row = setting_asks.find_row(
            entries, str(args.get("row") or "").strip()[:160])
        if row is None:
            return False, setting_asks.UNKNOWN_ROW_REFUSAL, ""
        if row.get("kind") == "submenu":
            return False, SETTING_KIND_REFUSAL, str(row.get("title") or "")
        if row.get("id") in PERSON_ONLY_ROWS:
            refusal = {
                "toggle:set_chief_rebuilds": CHIEF_REBUILDS_REFUSAL,
                "toggle:set_fast_track": FAST_TRACK_REFUSAL,
                "toggle:set_factory_fixes": FACTORY_FIXES_REFUSAL,
                "toggle:set_deploy_repairs": DEPLOY_REPAIRS_REFUSAL,
            }.get(row.get("id"), PERSON_ONLY_REFUSAL)
            return False, refusal, str(row.get("title") or "")
        section = str(row.get("section") or "")
        if (needs_word("setting", section)
                or row.get("id") in WORD_ROWS) and not word:
            return False, WORD_REFUSAL, str(row.get("title") or "")
        on = args.get("on")
        wanted = ("on" if on is True else "off" if on is False else "")
        now = time.time()
        current = getattr(self, "_settings_press", None) or {}
        self._settings_press = {
            "row_id": row["id"], "wanted": wanted,
            "serial": max(int(current.get("serial") or 0) + 1,
                          int(now * 1000)), "at": now}
        await self._wake_surfaces()
        where = (f"{row.get('crumb')} › {row.get('title')}"
                 if row.get("crumb") else str(row.get("title") or ""))
        return True, (f"Pressed {where} on the Mac's panel. Read "
                      "/api/settings-list in a few seconds to see it took; "
                      "a row that arms first (the kill switch, "
                      "a removal) needs a second press to fire."), \
            str(row.get("title") or "")

    def handoff_press_snapshot(self) -> dict:
        """The pending row press, for `setting_asks.press`."""
        return dict(getattr(self, "_settings_press", None) or {})
