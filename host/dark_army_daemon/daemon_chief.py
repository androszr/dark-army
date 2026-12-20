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
  person's). Only Bob may call it, and only on the person's word.
* **`chief_delegate`** — `dark_army_delegate`. Hands one message to Lead
  Agents' main conversation or to Support Agents, as that conversation's
  own person (`reply_to_session`: the same lane the phone's Comm uses), and
  remembers it so the answer travels back to Bob.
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
import time

from . import chief

logger = logging.getLogger("dark-army.chief")

#: Refusals in the person's words.
CHIEF_ONLY_REFUSAL = "only the Chief Agent can do that"
CHIEF_DELEGATE_TARGET_REFUSAL = "delegate to 'mission' or 'support'"
CHIEF_DELEGATE_EMPTY_REFUSAL = "say what the delegate should do"
CHIEF_DELEGATE_TOO_LONG_REFUSAL = (
    f"keep a delegation under {chief.MAX_DELEGATION_CHARS} characters")
CHIEF_NO_MISSION_REFUSAL = (
    "Lead Agents is not running and could not be opened")
CHIEF_NO_SUPPORT_REFUSAL = (
    "Support Agents is not running and could not be opened")
CHIEF_OPENING_NOTE = (
    "{who} was not running, so Dark Army opened it; it is starting now. "
    "Delegate again in a minute.")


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
                     "delegations": {}}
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
            return None, str(detail or "Dark Army refused to start it")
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

    async def chief_review_merge(self, session_id: str, card_id: str) -> tuple:
        """Bob presses Review & merge on a finished card. `(card_or_None,
        detail)`. The press is the ordinary `review_merge_card` — its gate,
        its line, its helper — so Bob gets nothing a person's press would
        not."""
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
        ok, detail = await self.review_merge_card(card_id)
        if not ok:
            return None, str(detail or "Dark Army refused the review")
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
        logger.info("the Chief Agent pressed Review & merge on board card %s",
                    str(card.get("id") or "")[:8])
        return {"ok": True, "detail": detail, "title": card.get("title"),
                "project": card.get("project")}

    # --- dark_army_delegate --------------------------------------------

    def _delegate_session(self, target: str) -> str:
        """The live session `target` names: Lead Agents' main
        conversation, or the first live Support Agents tab."""
        snap = self.mission_snapshot() or {}
        if target == "mission":
            return str(snap.get("session_id") or "") if snap.get("alive") else ""
        tab = next((t for t in snap.get("tabs") or []
                    if t.get("support") and t.get("alive")), {})
        return str(tab.get("session_id") or "")

    async def chief_delegate(self, session_id: str, target: str,
                             message: str) -> tuple:
        """Bob hands one message to Lead Agents or Support Agents.
        `(ok, detail)`. A delegate not running is opened (Bob's standing
        gesture, the same verbs the rail's tiles press) and the call says to
        try again once it is up."""
        if not self._is_chief_session(session_id):
            return False, CHIEF_ONLY_REFUSAL
        target = str(target or "").strip().lower()
        if target not in chief.DELEGATES:
            return False, CHIEF_DELEGATE_TARGET_REFUSAL
        message = str(message or "").strip()
        if not message:
            return False, CHIEF_DELEGATE_EMPTY_REFUSAL
        if len(message) > chief.MAX_DELEGATION_CHARS:
            return False, CHIEF_DELEGATE_TOO_LONG_REFUSAL
        who = "Lead Agents" if target == "mission" else "Support Agents"
        sid = self._delegate_session(target)
        if not sid:
            if target == "mission":
                ok, detail = await self.open_mission()
            else:
                ok, detail = await self.open_mission_tab(support=True)
            if not ok:
                refusal = (CHIEF_NO_MISSION_REFUSAL if target == "mission"
                           else CHIEF_NO_SUPPORT_REFUSAL)
                return False, f"{refusal}: {detail}"
            return False, CHIEF_OPENING_NOTE.format(who=who)
        text = chief.delegation_text(target, message)
        row = self._chief_row(sid)[0] or {}
        ok, detail = await self.reply_to_session(sid, text)
        if not ok:
            return False, f"{who} could not be reached: {detail}"
        self._chief_state()["delegations"][sid] = {
            "target": target, "at": time.time(), "seen_working": False,
            "before": str(row.get("last_text") or "")}
        try:
            self._log_event("chief_delegated", project="", title="",
                            card_id="", session_id=session_id, nickname="",
                            detail={"kind": target})
        except Exception:
            logger.debug("could not log a delegation", exc_info=True)
        return True, f"handed to {who}"

    async def _handle_chief_delegate_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": "Dark Army could not tell which session asked"}
        ok, detail = await self.chief_delegate(
            session_id, str(msg.get("target") or ""), str(msg.get("message") or ""))
        return {"ok": ok, "detail": detail}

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
            if bucket == "running":
                d["seen_working"] = True
                continue
            words = str(row.get("last_text") or row.get("last_summary") or "")
            if d.get("seen_working") or (words and words != d.get("before")):
                state["delegations"].pop(sid, None)
                if words:
                    lines.append(chief.answer_line(d.get("target", "mission"), words))
        return lines

    async def _chief_pass(self, now: float) -> None:
        """One look. Pure bookkeeping until a push is due."""
        state = self._chief_state()
        bob = self._chief_session_id()
        cards = chief.card_marks(
            (getattr(self, "_board_state", None) or {}).get("cards") or [])
        skip = self._mission_session_ids() | ({bob} if bob else set())
        wait = chief.waiting_marks(
            getattr(self, "_agents_snapshot_cache", None) or {}, skip=skip)
        if not bob:
            # Nobody to tell: keep the baseline current, gather nothing.
            state.update(sid="", cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0)
            return
        if state["sid"] != bob or state["cards"] is None:
            state.update(sid=bob, cards=cards, wait=wait, lines=[], urgent=False,
                         first_at=0.0, sent_at=now)
            return
        lines, urgent = chief.diff(state["cards"], cards, state["wait"], wait)
        lines = self._chief_answers(state, now) + lines
        state["cards"], state["wait"] = cards, wait
        if lines:
            if not state["lines"]:
                state["first_at"] = now
            state["lines"].extend(lines)
            state["urgent"] = state["urgent"] or urgent or any(
                line.startswith("\u21a9") for line in lines)
        if not state["lines"]:
            return
        since = now - float(state["sent_at"] or 0)
        due = since >= (chief.URGENT_SECONDS if state["urgent"]
                        else chief.DIGEST_SECONDS)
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

    async def _chief_briefer(self) -> None:
        """The briefing clock. Only in the run path."""
        while True:
            try:
                await self._chief_pass(time.time())
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("chief briefing pass failed; continuing",
                               exc_info=True)
            await asyncio.sleep(chief.TICK_SECONDS)
