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
  Review & merge down to Lead Agents by design), only on the person's word;
  Support Agents and every other session are refused. Each step of the
  press reaches Bob as a briefing line (`chief.diff`).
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
  Bob's session as one `kind="fleet"` channel event, at once when a session
  waits on the person or a run turns worrying, else every
  `chief.DIGEST_SECONDS`. Nothing is pushed while Bob is not alive, and the
  first look after he appears is only a baseline.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import threading
import time

from . import board_queue, chief, identity, mission, paths

logger = logging.getLogger("dark-army.chief")

#: Refusals in the person's words.
CHIEF_ONLY_REFUSAL = "only the Chief Agent can do that"
REVIEW_MERGE_ONLY_REFUSAL = (
    "only the Chief Agent or Lead Agents can press Review & merge")
DONE_CARD_HANDOFF_REFUSAL = (
    "only Lead Agents, working on a hand-off from the Chief Agent, can move "
    "a card to Done")
#: The note and the hand check, clamped as `close_note` and `manual_steps`.
MAX_DONE_NOTE_CHARS = 400
MAX_DONE_CHECK_CHARS = 1000
CHIEF_DELEGATE_TARGET_REFUSAL = "delegate to 'mission' or 'support'"
CHIEF_DELEGATE_EMPTY_REFUSAL = "say what the delegate should do"
#: The too-long refusal is `chief.too_long_line`: it names the real limit,
#: the room left beside Dark Army's own lines (`chief.message_room`).
CHIEF_NO_MISSION_REFUSAL = (
    "Lead Agents is not running and could not be opened")
CHIEF_NO_SUPPORT_REFUSAL = (
    "Support Agents is not running and could not be opened")
CHIEF_ALL_BUSY_REFUSAL = (
    "all {n} {who} tabs are busy; hand it over again when one finishes")
CHIEF_NO_TAB_REFUSAL = "there is no {who} tab {tab}"
CHIEF_TAB_LINE_FULL_REFUSAL = (
    "{who} already has {n} hand-offs waiting; hand this over when it "
    "finishes")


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

    def _is_chief_session(self, session_id: str) -> bool:
        """True when `session_id` is Bob's (`_chief_session_ids`)."""
        return bool(session_id) and session_id in self._chief_session_ids()

    def _chief_state(self) -> dict:
        state = self.__dict__.get("_chief")
        if state is None:
            state = {"sid": "", "cards": None, "wait": None, "lines": [],
                     "urgent": False, "first_at": 0.0, "sent_at": 0.0,
                     "delegations": {}, "pending": {}, "asked": {},
                     "open_asks": [], "coordinating": {},
                     # Memory only: when each idle Lead tab and each held run
                     # place was first seen, and whether it was told
                     # (`chief.due_spells`).
                     "idle_leads": {}, "held_slots": {},
                     # `chief-lines.json`: the questions already carried to
                     # Bob (`{session id: digest}`), the ones gathered but
                     # not yet delivered, and whether the next baseline
                     # seeds the first run silently.
                     "delivered": {}, "carrying": {}, "seed_pending": True}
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
        if not ok:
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

    async def _handle_chief_start_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_start_card(
            session_id, str(msg.get("card_id") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        logger.info("the Chief Agent started board card %s",
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}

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
        return not (tab and (tab.get("support") or tab.get("local_model")))

    async def chief_review_merge(self, session_id: str, card_id: str) -> tuple:
        """Bob presses Review & merge on a finished card. `(card_or_None,
        detail)`. The press is the ordinary `review_merge_card` — its gate,
        its line, its helper — so Bob gets nothing a person's press would
        not. Lead Agents may press it too: Bob hands Review & merge down to
        them, so a refusal here left the hand-off with no hands."""
        if not self._may_review_merge(session_id):
            return None, REVIEW_MERGE_ONLY_REFUSAL
        if self._board is None:
            return None, "the board is not open"
        card_id = str(card_id or "").strip()
        if not card_id or len(card_id) > 64:
            return None, "name the card by its id"
        card = await self._board_call("get", card_id)
        if not card:
            return None, "no card has that id"
        ok, detail = await self.review_merge_card(card_id)
        if not ok:
            return None, str(detail or "Dark Army refused the review")
        if self._carries_chief_handoff(session_id):
            self._chief_coordinate(session_id, card_id)
        try:
            self._log_event("chief_card_reviewed",
                            project=str(card.get("project") or ""),
                            title=str(card.get("title") or ""),
                            card_id=card_id, session_id=session_id,
                            nickname="", detail={})
        except Exception:
            logger.debug("could not log a chief review", exc_info=True)
        return card, str(detail or "review started")

    async def _handle_chief_review_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        card, detail = await self.chief_review_merge(
            session_id, str(msg.get("card_id") or ""))
        if card is None:
            return {"ok": False, "detail": detail}
        who = "the Chief Agent" if self._is_chief_session(session_id) else "Lead Agents"
        logger.info("%s pressed Review & merge on board card %s", who,
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}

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
        return bool(handoff) and handoff.get("target", "mission") == "mission"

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
        if not self._carries_chief_handoff(session_id):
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
        if not session_id:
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
            if target == "support":
                if not t.get("support"):
                    continue
            elif (t.get("support") or t.get("local_model")
                  or entry.get("router_model")):
                continue
            sid = str(t.get("session_id") or "")
            pool.append({"tab": tab, "session_id": sid,
                         "label": self._delegate_name(
                             sid, str(t.get("name") or ""), f"tab {tab}")})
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
        if not sid or sid in self._prompts_by_session():
            return False
        if (self.__dict__.get("_questions") or {}).get(sid) or \
                (self.__dict__.get("_pending_questions") or {}).get(sid):
            return False
        if addressed:
            return self._turn_over(sid)
        return self._reconciled_categories().get(sid) in ("waiting", "sleeping")

    def _delegate_free(self, entry: dict, addressed: bool = False,
                       background_ok: bool = False) -> bool:
        """Ready, and not already carrying a hand-off of Bob's. A message
        addressed to the tab (`addressed`) is not held back by the tab's
        looking after a card: that rule keeps untargeted `/clear`s off it.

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
                and (addressed or not self._coordinates(entry["tab"]))
                and not state.setdefault("queued", {}).get(entry["tab"])
                and entry["session_id"] not in state["delegations"]
                and self._delegate_ready(entry["session_id"],
                                         addressed or background_ok))

    def _delegate_parked(self, sid: str) -> bool:
        """Whether `sid`'s turn is over but it still has work running behind
        it (its bucket reads `running`, `_turn_parked_over` says the turn
        ended): a hand-off is typed to it as it is, never after a `/clear`."""
        return (self._reconciled_categories().get(sid)
                not in ("waiting", "sleeping")
                and self._turn_parked_over(sid))

    def _delegate_pick(self, pool: list):
        """The free tab an untargeted hand-off goes to: an idle tab with no
        conversation first, then an idle one that will be `/clear`ed, then
        one whose turn is over and only watches something in the background
        (typed to as it is). `None` when no tab is free."""
        free = [p for p in pool if self._delegate_free(p, background_ok=True)]
        if not free:
            return None

        def rank(p):
            sid = p["session_id"]
            if self._delegate_parked(sid):
                return 2
            return 1 if self._delegate_has_history(sid) else 0
        return min(free, key=lambda p: (rank(p), pool.index(p)))

    async def _delegate_hand_free(self, session_id: str, target: str,
                                  entry: dict, text: str) -> tuple:
        """Hand `text` to the free tab `entry` the untargeted way: typed as it
        is to a fresh tab or one watching in the background, typed after a
        `/clear` to an idle tab holding an earlier conversation.
        `(ok, detail)`. The tab is held (`taking`) until the typing lands, so
        a rebalancing line and Bob's own hand-off never pick it twice."""
        taking = self._chief_state().setdefault("taking", set())
        if entry["tab"] in taking:
            return False, f"{chief.who_of(target, entry['label'])} is busy"
        taking.add(entry["tab"])
        try:
            return await self._delegate_hand_free_now(
                session_id, target, entry, text)
        finally:
            taking.discard(entry["tab"])

    async def _delegate_hand_free_now(self, session_id: str, target: str,
                                      entry: dict, text: str) -> tuple:
        where = chief.who_of(target, entry["label"])
        sid = entry["session_id"]
        if self._delegate_parked(sid):
            ok, detail = await self._delegate_send(
                session_id, sid, target, text, entry["label"])
            if not ok:
                return False, f"{where} could not be reached: {detail}"
            return True, (f"handed to {where}, whose turn is over (what it "
                          "watches in the background keeps running)")
        if not self._delegate_has_history(sid):
            ok, detail = await self._delegate_send(
                session_id, sid, target, text, entry["label"])
            if not ok:
                return False, f"{where} could not be reached: {detail}"
            return True, f"handed to {where}"
        ok, detail = await self.wrap_up_session(sid)
        if not ok:
            return False, f"{where} could not be cleared: {detail}"
        self._delegate_later(session_id, target, entry["tab"], sid, text,
                             fresh=False)
        return True, (f"handed to {where}; its earlier conversation is "
                      "being cleared first")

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
        elif self._delegate_ready(sid):
            words = "free"
        elif self._delegate_parked(sid):
            words = "free (watching in the background)"
        else:
            words = "working"
        if self._coordinates(entry["tab"]):
            words += ", coordinating a card"
        if waiting:
            words += f", {waiting} waiting"
        return words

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
        """One urgent line of Dark Army's own for Bob's next briefing."""
        state = self._chief_state()
        if not state["lines"]:
            state["first_at"] = time.time()
        state["lines"].append(line)
        state["urgent"] = True

    async def _delegate_send(self, session_id: str, sid: str, target: str,
                             text: str, label: str) -> tuple:
        row = self._chief_row(sid)[0] or {}
        ok, detail = await self.reply_to_session(sid, text)
        if not ok:
            return False, detail
        self._chief_ask_settle(sid=sid)
        self._chief_state()["delegations"][sid] = {
            "target": target, "at": time.time(), "seen_working": False,
            "before": str(row.get("last_text") or ""), "label": label,
            "text": text[:chief.COORDINATION_BRIEF_CHARS * 2]}
        try:
            self._log_event("chief_delegated", project="", title="",
                            card_id="", session_id=session_id, nickname="",
                            detail={"kind": target})
        except Exception:
            logger.debug("could not log a delegation", exc_info=True)
        return True, ""

    async def _delegate_when_ready(self, session_id: str, target: str,
                                   tab: str, old_sid: str, text: str,
                                   fresh: bool) -> None:
        """Deliver a hand-off once its tab is ready: after its `/clear`
        (`old_sid` replaced by a successor) or, on a tab just opened
        (`fresh`), after its opening turn. Gives up after
        `chief.DELIVERY_WAIT_SECONDS` and tells Bob."""
        state = self._chief_state()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + chief.DELIVERY_WAIT_SECONDS
        detail = "it did not become ready in time"
        seen_working = False
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), "")
        try:
            while loop.time() < deadline:
                await asyncio.sleep(2.0)
                entry = next((p for p in self._delegate_pool(target)
                              if p["tab"] == tab), None)
                if entry is None:
                    continue
                sid, label = entry["session_id"], entry["label"]
                if not sid or sid == old_sid:
                    continue
                row = self._chief_row(sid)[0] or {}
                if self._reconciled_categories().get(sid) == "running":
                    seen_working = True
                    continue
                if fresh and not (seen_working or row.get("last_text")):
                    continue
                if not self._delegate_ready(sid):
                    continue
                ok, detail = await self._delegate_send(
                    session_id, sid, target, text, label)
                if ok:
                    # What waited behind this clear was meant for the new
                    # chat: it now knows which one that is.
                    held = state.setdefault("queued", {}).get(tab) or []
                    if any(not e.get("conv") for e in held):
                        for e in held:
                            if not e.get("conv"):
                                e["conv"] = sid
                        self._chief_save_lines()
                    return
                break
        except asyncio.CancelledError:
            raise
        except Exception as exc:                    # never a silent loss
            logger.warning("a hand-off could not be delivered", exc_info=True)
            detail = str(exc) or "an error"
        finally:
            state["pending"].pop(tab, None)
        self._chief_note(f"\u26a0 {chief.who_of(target, label)} did not get "
                         f"your hand-off ({detail}); hand it over again.")

    def _delegate_later(self, session_id: str, target: str, tab: str,
                        old_sid: str, text: str, fresh: bool) -> None:
        state = self._chief_state()
        task = asyncio.ensure_future(self._delegate_when_ready(
            session_id, target, tab, old_sid, text, fresh))
        state["pending"][tab] = task

    def _delegate_queue(self, session_id: str, target: str, tab: str,
                        text: str, label: str, tied: bool = True) -> tuple:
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
        if len(line) >= chief.MAX_QUEUED_PER_TAB:
            return False, CHIEF_TAB_LINE_FULL_REFUSAL.format(
                who=where, n=len(line))
        conv = ""
        if tab not in state["pending"]:
            here = next((p for p in self._delegate_pool(target)
                         if p["tab"] == tab), None)
            conv = str((here or {}).get("session_id") or "")
        line.append({"text": text, "at": time.time(), "conv": conv,
                     "target": target, "label": label, "tied": bool(tied)})
        self._chief_save_lines()
        tasks = state.setdefault("queue_tasks", {})
        if tab not in tasks:
            tasks[tab] = asyncio.ensure_future(
                self._delegate_queued(session_id, target, tab))
        ahead = len(line) - 1
        return True, (f"{where} is busy; Dark Army hands this over the moment "
                      "it finishes" + (f" ({ahead} ahead of it)" if ahead
                                       else ""))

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
                                           typed.get(sid) if sid else None)
                    for tab, sid in tabs}
        except Exception:
            logger.debug("could not compose the Leads' lines", exc_info=True)
            return {}

    async def _delegate_rebalance(self, session_id: str, target: str,
                                  tab: str, line: list, label: str) -> bool:
        """Self-balancing lines: while `tab` cannot take its line, a free Lead
        (`_delegate_pick` over the others: nothing of its own waiting, not
        coordinating a card, its turn over) takes the first *untied* hand-off
        from it, and Bob gets one ⇄ line naming both. A tied one — a relay,
        a follow-up to this tab's own work — stays put. Moves at most one per
        pass; True when it moved one."""
        item = next((e for e in line if e.get("tied", True) is False), None)
        if item is None:
            return False
        others = [p for p in self._delegate_pool(target) if p["tab"] != tab]
        taker = self._delegate_pick(others)
        if taker is None:
            return False
        line.remove(item)
        self._chief_save_lines()
        ok, detail = await self._delegate_hand_free(
            session_id, target, taker, item["text"])
        if not ok:
            # Back where it was, at its place in the line.
            line.insert(0, item)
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
                         entries: list) -> None:
        """Waiting hand-offs that are not typed go back to Bob with their
        words, one urgent line, counted anonymously."""
        if not entries:
            return
        self._chief_note(chief.held_back_line(
            target, label, why,
            [chief.held_excerpt(e.get("text", "")) for e in entries]))
        try:
            self.track_event("chief_held_line_returned",
                             {"why": why, "count": len(entries)})
        except Exception:
            logger.debug("could not count a held line", exc_info=True)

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
        deadline = loop.time() + chief.QUEUED_WAIT_SECONDS
        gone_since = None
        label = next((p["label"] for p in self._delegate_pool(target)
                      if p["tab"] == tab), "")
        why = "stayed_busy"
        cancelled = False
        try:
            while line and loop.time() < deadline:
                await asyncio.sleep(2.0)
                if tab in state["pending"]:
                    continue
                late = [e for e in line if time.time() - float(
                    e.get("at") or time.time()) > chief.QUEUED_WAIT_SECONDS]
                if late:
                    line[:] = [e for e in line if e not in late]
                    self._chief_held_back(target, label, "stayed_busy", late)
                    self._chief_save_lines()
                    continue
                entry = next((p for p in self._delegate_pool(target)
                              if p["tab"] == tab), None)
                if entry is None or not entry["session_id"]:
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
                changed = False
                for e in line:
                    if not e.get("conv"):
                        e["conv"] = sid          # behind the Chief's own clear
                        changed = True
                # Only a tied line is stale after a `/clear`: an untied one
                # was never about this conversation.
                stale = [e for e in line
                         if e.get("tied", True) and e["conv"] != sid]
                if stale:
                    line[:] = [e for e in line if e not in stale]
                    self._chief_held_back(target, label, "cleared", stale)
                    changed = True
                if changed:
                    self._chief_save_lines()
                if not line:
                    break
                if sid in state["delegations"] or not self._delegate_ready(
                        sid, addressed=True):
                    await self._delegate_rebalance(session_id, target, tab,
                                                   line, label)
                    continue
                item = line.pop(0)
                self._chief_save_lines()
                ok, reason = await self._delegate_send(
                    session_id, sid, target, item["text"], label)
                if not ok:
                    self._chief_note(
                        f"\u26a0 {chief.who_of(target, label)} did not get a "
                        f"waiting hand-off ({reason}); hand it over again.")
        except asyncio.CancelledError:
            cancelled = True
            raise
        except Exception:                           # never a silent loss
            logger.warning("a waiting hand-off could not be delivered",
                           exc_info=True)
        finally:
            state.setdefault("queue_tasks", {}).pop(tab, None)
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
        return {"queued": {tab: [dict(e) for e in items]
                           for tab, items in
                           (state.get("queued") or {}).items() if items},
                "delivered": dict(state.get("delivered") or {})}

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
        state["seed_pending"] = bool(got["fresh"])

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

    def _chief_mark_delivered(self, state: dict) -> None:
        """The briefing reached Bob: the questions it carried are told."""
        carrying = state.get("carrying") or {}
        if not carrying:
            return
        delivered = state.setdefault("delivered", {})
        for sid, digest in carrying.items():
            delivered.pop(sid, None)
            delivered[sid] = digest
        while len(delivered) > chief.MAX_DELIVERED_ASKS:
            delivered.pop(next(iter(delivered)))
        carrying.clear()
        self._chief_save_lines()

    async def chief_delegate(self, session_id: str, target: str,
                             message: str, tab: str = "") -> tuple:
        """Bob hands one message to a Lead Agents or Support Agents tab.
        `(ok, detail)`.

        With no `tab`: the first free tab takes it, `/clear`ed first when it
        holds an earlier conversation; when none is free, one more is opened
        (Bob's standing gesture, the verb the rail's tiles press) while fewer
        than `chief.MAX_LEAD_AGENTS` Lead Agents (`MAX_SUPPORT_TABS` Support
        Agents) are open, else a refusal. With a `tab` (its id, `main`, or
        its name — Alpha, Bravo, …): that conversation, uncleared, when it is
        free."""
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        target = str(target or "").strip().lower()
        if target not in chief.DELEGATES:
            return False, CHIEF_DELEGATE_TARGET_REFUSAL
        message = str(message or "").strip()
        if not message:
            return False, CHIEF_DELEGATE_EMPTY_REFUSAL
        if len(message) > chief.message_room(target):
            return False, chief.too_long_line(target, len(message))
        who = chief.who_of(target)
        text = chief.delegation_text(target, message)
        if len(text) > self.MAX_REPLY_CHARS:          # never a silent drop
            return False, chief.too_long_line(target, len(message))
        pool = self._delegate_pool(target)
        tab = str(tab or "").strip()
        if tab:
            entry = self._delegate_entry(pool, tab)
            if entry is None:
                return False, CHIEF_NO_TAB_REFUSAL.format(who=who, tab=tab)
            tab = entry["tab"]
            if not self._delegate_free(entry, addressed=True):
                queued = self._delegate_queue(session_id, target, tab, text,
                                              entry["label"])
                if queued[0]:
                    self._chief_ask_settle(sid=entry["session_id"])
                return self._with_states(target, queued)
            ok, detail = await self._delegate_send(
                session_id, entry["session_id"], target, text, entry["label"])
            if not ok:
                return False, f"{who} could not be reached: {detail}"
            return self._with_states(target, (
                True, f"handed to {chief.who_of(target, entry['label'])}"))
        entry = self._delegate_pick(pool)
        if entry is not None:
            return self._with_states(target, await self._delegate_hand_free(
                session_id, target, entry, text))
        # Nothing free: open one more while there is room.
        from .daemon_board import MAX_SUPPORT_TABS
        cap = chief.MAX_LEAD_AGENTS if target == "mission" else MAX_SUPPORT_TABS
        if len(pool) >= cap:
            return self._with_states(target, self._delegate_join_shortest(
                session_id, target, pool, text))
        if target == "mission" and not any(p["tab"] == "main" for p in pool):
            ok, detail = await self.open_mission()
            new_tab = "main"
        elif target == "mission":
            ok, detail = await self.open_mission_tab()
            new_tab = str(detail or "")
        else:
            ok, detail = await self.open_mission_tab(support=True,
                                                     another=bool(pool))
            new_tab = str(detail or "")
        if not ok:
            refusal = (CHIEF_NO_MISSION_REFUSAL if target == "mission"
                       else CHIEF_NO_SUPPORT_REFUSAL)
            return False, f"{refusal}: {detail}"
        self._delegate_later(session_id, target, new_tab, "", text, fresh=True)
        return self._with_states(target, (
            True, (f"every {who} tab was busy, so Dark Army opened a new "
                   "one; the work goes to it as soon as it is up")))

    def _delegate_join_shortest(self, session_id: str, target: str,
                                pool: list, text: str) -> tuple:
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
                                          text, entry["label"], tied=False)
        if not ok:
            return False, detail
        return True, (f"every {chief.who_of(target)} tab is busy, so it joined "
                      f"the shortest line, {entry['label']}'s; whichever Lead "
                      f"is free first takes it ({detail})")

    async def _handle_chief_delegate_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        ok, detail = await self.chief_delegate(
            session_id, str(msg.get("target") or ""), str(msg.get("message") or ""),
            tab=str(msg.get("tab") or "")[:32])
        return {"ok": ok, "detail": detail}

    # --- a card a Lead Agents tab coordinates ------------------------------

    def _coordinates(self, tab: str) -> bool:
        """Whether this Lead Agents tab is coordinating a card: it is kept
        out of Bob's untargeted hand-offs, which would `/clear` the
        conversation that knows the card."""
        return any(r.get("tab") == tab for r in
                   self._chief_state().setdefault("coordinating", {}).values())

    def _chief_coordinate(self, session_id: str, card_id: str) -> None:
        """A Lead Agents tab carrying Bob's hand-off pressed something on
        `card_id`: from now on it coordinates that card, and the card's
        milestones — a question, a parked question, a plan attached, a
        finish — go to that tab (`_coordination_pass`), not to Bob. The
        record starts from the card as it is now, so nothing already past
        is handed over."""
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
        handoff = state["delegations"].get(session_id) or {}
        old = coord.get(card_id) or {}
        coord[card_id] = {
            "tab": entry["tab"], "label": entry["label"], "at": time.time(),
            "brief": str(handoff.get("text") or old.get("brief") or ""),
            "column": str(card.get("column_name") or old.get("column") or ""),
            "unplanned": chief.needs_plan(card) if card else bool(
                old.get("unplanned")),
            "q_sig": old.get("q_sig", ""), "d_sig": old.get(
                "d_sig", str(card.get("decision_question") or "")),
        }
        if len(coord) > chief.MAX_COORDINATED * chief.MAX_LEAD_AGENTS:
            oldest = min(coord, key=lambda k: float(coord[k].get("at") or 0))
            coord.pop(oldest, None)

    def _coordination_pass(self, state: dict, wait: dict, now: float,
                           bob: str) -> tuple:
        """Hand each coordinated card's new milestone to its Lead Agents
        tab. `(lines for Bob, {session_id: wait mark})`: the second is the
        card sessions whose question went to the tab, so Bob's diff does not
        also call them NEEDS YOU. A tab that is gone hands nothing, and the
        question stays Bob's."""
        coord = state.setdefault("coordinating", {})
        if not coord:
            return [], {}
        cards = {str(c.get("id")): c for c in
                 (getattr(self, "_board_state", None) or {}).get("cards") or ()
                 if isinstance(c, dict)}
        pool = {p["tab"]: p for p in self._delegate_pool("mission")}
        lines: list = []
        routed: dict = {}
        for cid, rec in list(coord.items()):
            card = cards.get(cid)
            if (card is None or str(card.get("merge_state") or "") == "merged"
                    or now - float(rec.get("at") or 0)
                    > chief.COORDINATE_TTL_SECONDS):
                coord.pop(cid, None)
                continue
            entry = pool.get(rec.get("tab"))
            if entry is None or not entry["session_id"]:
                continue
            title = str(card.get("title") or "")
            column = str(card.get("column_name") or "")
            sid = str(card.get("session_id") or "")
            kind, ask = "", ""
            q = (self.__dict__.get("_questions") or {}).get(sid) if sid else None
            if sid and sid in wait:
                sig = str((q or {}).get("id") or "") or wait[sid][2]
                if sig != rec.get("q_sig"):
                    rec["q_sig"] = sig
                    routed[sid] = wait[sid]
            dq = str(card.get("decision_question") or "")
            undecided = dq and not str(card.get("decision_answer") or "")
            if sid in routed:
                if q:
                    kind, ask = "question", chief.question_words(q)
                elif undecided:
                    kind, ask = "decision", dq
                else:
                    kind, ask = "waiting", wait[sid][2]
            if not kind and undecided and dq != rec.get("d_sig"):
                kind, ask = "decision", dq
            rec["d_sig"] = dq
            unplanned = chief.needs_plan(card)
            if not kind and rec.get("unplanned") and not unplanned \
                    and column in ("prep", "backlog"):
                kind = "planned"
            rec["unplanned"] = unplanned
            if not kind and column == "done" and rec.get("column") != "done" \
                    and not str(card.get("merge_state") or ""):
                kind = "finished"
            rec["column"] = column
            if not kind:
                continue
            text = chief.coordination_text(kind, title, cid, ask,
                                           rec.get("brief", ""))
            ok, _ = self._delegate_queue(bob, "mission", rec["tab"], text,
                                         entry["label"])
            if not ok:
                routed.pop(sid, None)
                continue
            rec["at"] = now
            lines.append(chief.coordination_line(kind, title, entry["label"]))
            try:
                self.track_event("lead_coordination_routed", {"kind": kind})
            except Exception:
                logger.debug("could not count a coordination", exc_info=True)
        return lines, routed

    # --- the briefing ----------------------------------------------------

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

    def _idle_lead_pass(self, state: dict, wait: dict, now: float) -> list:
        """The `\u23f8 Idle Leads` line, once per idle stretch, when Prep ideas
        wait unplanned. Memory only; never types into a Lead."""
        try:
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
            cards = self._board_cards()
            prep = chief.unplanned_prep(
                cards, skip_ids=state.get("coordinating", {}).keys())
            queued = chief.queued_count(cards)
            line = chief.idle_lead_line(due, prep, queued)
            if not line:
                return []
            for key, _, _ in due:
                spells[key]["told"] = True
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
        live work, else `("", 0.0)`. `idle`: the run's turn is over
        (bucket `sleeping`, not parked). `stalled`: mid-turn with no helper,
        no park and no event for `chief.HELD_STALL_SECONDS`. A session
        waiting on the person, a parked turn and a card with no session row
        (the Grok and Codex registers) are never held."""
        none = ("", 0.0)
        sid = str(card.get("session_id") or "")
        if (str(card.get("column_name") or "") != "in_progress"
                or card.get("work_active") is not True
                or not sid or sid == bob
                or sid in self._mission_session_ids()):
            return none
        row = self._session_states.get(sid)
        if not isinstance(row, dict) or row.get("turn_parked_at"):
            return none
        quiet = self._seconds_since_event(row)
        if quiet is None:
            return none
        bucket = self._reconciled_categories().get(sid)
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

    def _chief_ask_open(self, state: dict, sid: str, target: str,
                        label: str, words: str, now: float) -> None:
        """Queue one delegate's question for the person's Actions tab. The
        same session asking again replaces its older entry; at most
        `chief.MAX_OPEN_ASKS` are kept, oldest dropped. Memory only."""
        parsed = chief.parse_ask(words)
        asks = [a for a in state.setdefault("open_asks", [])
                if a.get("session_id") != sid]
        asks.append({"id": secrets.token_hex(4), "session_id": sid,
                     "target": target, "who": chief.who_of(target, label),
                     "question": parsed["question"],
                     "about": chief.gist(words),
                     "options": parsed["options"], "at": now})
        state["open_asks"] = asks[-chief.MAX_OPEN_ASKS:]
        self._notify_board()

    def _chief_ask_settle(self, sid: str = "", ask_id: str = "") -> bool:
        """Remove the entries for session `sid` or with id `ask_id`. True when
        something went, and state is published."""
        state = self._chief_state()
        before = state.get("open_asks") or []
        keep = [a for a in before
                if not ((sid and a.get("session_id") == sid)
                        or (ask_id and a.get("id") == ask_id))]
        if len(keep) == len(before):
            return False
        state["open_asks"] = keep
        self._notify_board()
        return True

    def _chief_asks_sweep(self, state: dict, now: float) -> None:
        """Settle what the world has answered: the asker running again, its
        row gone, or the entry past `chief.DELEGATION_TTL_SECONDS`."""
        for ask in list(state.get("open_asks") or []):
            sid = ask.get("session_id", "")
            row, bucket = self._chief_row(sid)
            if (row is None
                    or (bucket == "running" and not self._turn_parked_over(sid))
                    or now - float(ask.get("at") or 0)
                    > chief.DELEGATION_TTL_SECONDS):
                self._chief_ask_settle(ask_id=ask.get("id", ""))

    def chief_asks_snapshot(self) -> list:
        """The wire form: `{id, who, question, about, options, at}`, oldest
        first. Never a session id."""
        out = []
        for a in (self._chief_state().get("open_asks") or []):
            out.append({"id": str(a.get("id") or ""),
                        "who": str(a.get("who") or ""),
                        "question": str(a.get("question") or ""),
                        "about": str(a.get("about") or ""),
                        "options": [dict(o) for o in a.get("options") or []],
                        "at": float(a.get("at") or 0.0)})
        return out

    def chief_ask_dismiss(self, ask_id: str) -> tuple:
        """The panel's Dismiss, or an answer it typed itself. `(ok, detail)`."""
        ask_id = str(ask_id or "").strip()
        if not ask_id or len(ask_id) > 64:
            return False, "say which question"
        if not self._chief_ask_settle(ask_id=ask_id):
            return False, "that question is no longer waiting"
        return True, "dismissed"

    def _chief_answers(self, state: dict, now: float) -> list:
        """Lines for delegations whose delegate has finished its turn."""
        lines = []
        for sid, d in list(state["delegations"].items()):
            row, bucket = self._chief_row(sid)
            if now - float(d.get("at") or 0) > chief.DELEGATION_TTL_SECONDS:
                state["delegations"].pop(sid, None)
                continue
            if row is None:
                continue
            words = str(row.get("last_text") or row.get("last_summary") or "")
            if bucket == "running":
                if not self._turn_parked_over(sid):
                    d["seen_working"] = True
                    continue
                # Its turn ended parked on background work (the bucket keeps
                # drawing it as working): the report is in once the words
                # are a new report, not the ones it held before the hand-off.
                if not (words and words != d.get("before")):
                    continue
                d["seen_working"] = True
            if d.get("seen_working") or (words and words != d.get("before")):
                state["delegations"].pop(sid, None)
                state["asked"][sid] = words
                if words:
                    lines.extend(self._delegate_lines(
                        d.get("target", "mission"), words, d.get("label", "")))
                    if chief.asks(words):
                        self._chief_ask_open(
                            state, sid, d.get("target", "mission"),
                            d.get("label", ""), words, now)
                        self._chief_ask_carry(state, sid, words, "delegation")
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

    def _chief_asks(self, state: dict, baseline: bool = False,
                    now: float = 0.0) -> list:
        """A delegate the person spoke to directly ends its turn on a
        question for Bob: carried to him once, as an urgent line. Delegations
        Bob made are `_chief_answers`'s.

        A tab whose turn ended parked on background work counts
        (`_turn_over`). The *baseline* pass, the first look after Bob appears
        or Dark Army restarts, carries a question he has not been told of —
        its digest is not in `state["delivered"]` — and only on a first run
        with no `chief-lines.json` (`seed_pending`) does it record the
        current ones as told and carry nothing."""
        lines = []
        seed = baseline and bool(state.get("seed_pending", True))
        for target in chief.DELEGATES:
            for entry in self._delegate_pool(target):
                sid = entry["session_id"]
                if not sid or sid in state["delegations"]:
                    continue
                row, bucket = self._chief_row(sid)
                if row is None or (bucket == "running"
                                   and not self._turn_parked_over(sid)):
                    continue
                words = str(row.get("last_text") or "")
                if words == state["asked"].get(sid):
                    continue
                state["asked"][sid] = words
                if not chief.asks(words):
                    continue
                digest = chief.ask_digest(words)
                if baseline:
                    if seed:
                        state.setdefault("delivered", {})[sid] = digest
                        continue
                    if state.setdefault("delivered", {}).get(sid) == digest:
                        continue
                    idle = row.get("idle_seconds")
                    if isinstance(idle, (int, float)) and \
                            idle > chief.DELEGATION_TTL_SECONDS:
                        continue
                lines.append(chief.ask_line(target, words, entry["label"]))
                self._chief_ask_open(state, sid, target, entry["label"],
                                     words, now or time.time())
                self._chief_ask_carry(
                    state, sid, words, "after_restart" if baseline else "direct")
        return lines

    async def _chief_pass(self, now: float) -> None:
        """One look. Pure bookkeeping until a push is due."""
        state = self._chief_state()
        bob = self._chief_session_id()
        cards = chief.card_marks(
            (getattr(self, "_board_state", None) or {}).get("cards") or [])
        self._chief_asks_sweep(state, now)
        skip = self._mission_session_ids() | ({bob} if bob else set())
        wait = chief.waiting_marks(
            getattr(self, "_agents_snapshot_cache", None) or {}, skip=skip)
        if not bob:
            # Nobody to tell: keep the baseline current, gather nothing; the
            # questions waiting on the person go with him.
            if state.get("open_asks"):
                state["open_asks"] = []
                self._notify_board()
            # What was gathered and not delivered is not told: the next
            # baseline, with him back, carries it again.
            state.setdefault("carrying", {}).clear()
            state.update(sid="", cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0, idle_leads={}, held_slots={})
            return
        # A waiting hand-off restored from `chief-lines.json` is resumed now
        # that he is alive, and not before.
        self._chief_resume_lines(bob)
        if state["sid"] != bob or state["cards"] is None:
            state.update(sid=bob, cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0, sent_at=now, idle_leads={},
                         held_slots={})
            state.setdefault("carrying", {}).clear()
            carried = self._chief_asks(state, baseline=True, now=now)
            if carried:
                state.update(lines=list(carried), urgent=True, first_at=now)
            if state.get("seed_pending", True):
                state["seed_pending"] = False
                self._chief_save_lines()
            return
        coord_lines, routed = self._coordination_pass(state, wait, now, bob)
        lines, urgent = chief.diff(state["cards"], cards,
                                   {**state["wait"], **routed}, wait)
        # Two lines that only inform him (an idle Lead, a run place held with
        # no work): nothing is typed into any session because of them.
        held_lines = self._held_slot_pass(state, now, bob)
        idle_lines = self._idle_lead_pass(state, wait, now)
        lines = coord_lines + held_lines + idle_lines + lines
        lines = self._chief_answers(state, now) + self._chief_asks(state, now=now) + lines
        state["cards"], state["wait"] = cards, wait
        if lines:
            if not state["lines"]:
                state["first_at"] = now
            state["lines"].extend(lines)
            state["urgent"] = state["urgent"] or urgent or any(
                line.startswith(("\u21a9", "\u2753")) for line in lines)
        if not state["lines"]:
            return
        since = now - float(state["sent_at"] or 0)
        # A delegate's answer or question goes out on the pass that sees it:
        # Bob is waiting on it, and the minute's hold was pure lag.
        due = any(str(line).startswith(chief.AT_ONCE_MARKS)
                  for line in state["lines"]) or since >= (
            chief.URGENT_SECONDS if state["urgent"] else chief.DIGEST_SECONDS)
        if not due:
            return
        text = chief.render(state["lines"])
        delivered = await self._chief_deliver(bob, text)
        if not delivered:
            logger.info("the Chief Agent could not be briefed (%s)", bob[:8])
            return
        try:
            self._log_event("chief_briefing_sent", project="", title="",
                            card_id="", session_id=bob, nickname="",
                            detail={"state": "urgent" if state["urgent"] else "digest",
                                    "count": len(state["lines"])})
        except Exception:
            logger.debug("could not log a briefing", exc_info=True)
        state.update(lines=[], urgent=False, first_at=0.0, sent_at=now)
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
        typed = await self._reply_to_hosted_terminal(bob, text)
        if typed is None:
            return False
        ok, detail = typed
        if not ok:
            logger.info("the Chief Agent's briefing was not typed (%s)", detail)
        return bool(ok)

    def _chief_nudge(self) -> None:
        """A new agents snapshot while a delegation of Bob's is out: look now
        rather than at the next tick, so the delegate's answer reaches him
        seconds after its turn ends, not up to `TICK_SECONDS` later. On the
        loop only (the snapshot push is)."""
        wake = self.__dict__.get("_chief_wake")
        if wake is not None and self._chief_state()["delegations"]:
            wake.set()

    async def _chief_briefer(self) -> None:
        """The briefing clock. Only in the run path. A pass every
        `TICK_SECONDS`, or sooner when `_chief_nudge` wakes it."""
        wake = self.__dict__["_chief_wake"] = asyncio.Event()
        while True:
            try:
                await self._chief_pass(time.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("chief briefing pass failed; continuing",
                               exc_info=True)
            wake.clear()
            try:
                await asyncio.wait_for(wake.wait(), chief.TICK_SECONDS)
                # A burst of snapshots is one look, not one look each.
                await asyncio.sleep(chief.WAKE_SETTLE_SECONDS)
            except asyncio.TimeoutError:
                pass
