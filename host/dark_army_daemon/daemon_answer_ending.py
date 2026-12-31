"""What really became of an answer that had to wait (`docs/steering-queue.md`,
*The lane*).

A caller that waited `STEER_REPLY_WAIT_SECONDS` was told "queued". This watches
that entry to its end and, where it is refused, tells whoever sent it, once:
the person (a buzz to the phone that sent it, else the Mac's notification), the
question list (the question goes back), or the Lead Agents or Chief Agent who
answered. Nothing is ever sent again by itself.

Loop-only. `BobDaemon` inherits `AnswerEndingMixin`; nothing here reaches
`daemon` at import time.
"""
from __future__ import annotations

import asyncio
import logging

from . import chief, decision_delivery, route_push, session_io, steering, \
    waiting_numbers

logger = logging.getLogger("dark-army.steering")

#: After a restart a Lead's channel is not back yet: the line is tried again
#: this often, this long, and then given up (the card note is already written).
LEAD_PUSH_RETRY_SECONDS = 5
LEAD_PUSH_GIVE_UP_SECONDS = 60
#: The person's notice about a row the last process left waits for the roster
#: to be read (and, for a phone, the connector to exist) this long at most.
START_POLL_SECONDS = 1.0
START_WAIT_SECONDS = 60.0
#: What a shutdown waits for a telling already under way.
STOP_WAIT_SECONDS = 1.0

#: The start of the reply a Lead gets for an answer that is on the card but did
#: not reach the agent.
_NOT_ARRIVED = decision_delivery.lead_not_arrived("\0").split("\0")[0]

#: The kinds that are a person's answer with no `late` record (a `reply` is one
#: only when it came through a person's door).
_PERSON_KINDS = ("answer", "permission_key")

#: Refusals after which some of the words may already be in the terminal.
_PARTLY = (steering.STEER_INTERRUPTED_REFUSAL, steering.STEER_FAILED_REFUSAL,
           session_io.PTY_BUSY_REFUSAL)
#: The endings of the burst's refusals once a key has landed; the last is
#: `OWN_WORDS_NOT_SENT_REFUSAL`'s (`daemon.py`).
_PARTLY_ENDINGS = (steering.BURST_REST_TAIL, steering.BURST_CONFIRM_TAIL,
                   "finish it in the terminal.")


def may_have_landed(reason: str) -> bool:
    return reason in _PARTLY or reason.endswith(_PARTLY_ENDINGS)


class AnswerEndingMixin:
    # --- watching ------------------------------------------------------------

    def _answer_watch(self, entry: steering.Entry) -> None:
        """Watch an entry somebody was told is queued, once however many
        presses joined it."""
        if entry.watched or entry.future is None:
            return
        entry.watched = True

        def done(future) -> None:
            if future.cancelled() or future.exception() is not None:
                return
            ok, detail = future.result()
            self._answer_task(self._answer_ended_late(
                entry, bool(ok), str(detail or ""), restart=entry.replayed))

        entry.future.add_done_callback(done)

    def _answer_task(self, coro, name: str = "_answer_endings") -> None:
        tasks = self.__dict__.setdefault(name, set())
        task = asyncio.get_running_loop().create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _answer_endings_idle(self, timeout: float) -> None:
        """Wait, at most `timeout`, for the tellings under way."""
        await asyncio.sleep(0)         # a finished entry's callback runs first
        tasks = self.__dict__.get("_answer_endings")
        if tasks:
            await asyncio.wait(list(tasks), timeout=timeout)

    async def _answer_endings_stop(self) -> None:
        await self._answer_endings_idle(STOP_WAIT_SECONDS)
        for task in list(self.__dict__.get("_answer_retries") or ()):
            task.cancel()

    async def _answer_ended_at_start(self, row: dict, why: str) -> None:
        """A row the last process left that will never be typed."""
        await self._answer_ended_late(
            self._steer_entry_of(row), False, why, restart=True)

    # --- who is told -----------------------------------------------------------

    async def _answer_ended_late(self, entry: steering.Entry, ok: bool,
                                 detail: str, restart: bool = False) -> None:
        """The one place that decides who hears the real ending. Never raises,
        and never logs or stores the words."""
        try:
            late = entry.late if isinstance(entry.late, dict) else None
            if detail == steering.STEER_CANCELLED:
                return
            # A Grok Allow or Deny ends when Grok records it, not at the key.
            if ok and entry.confirm is not None:
                ok, detail = await asyncio.shield(entry.confirm)
            # A recorded entry cut by a shutdown is told by the next launch.
            if entry.recorded and (
                    detail == steering.STEER_RESTARTING_NOTE
                    or (detail == steering.STEER_INTERRUPTED_REFUSAL
                        and self._steering_lanes().stopping)):
                return
            # A line held for a draft still waits. One whose sender already
            # heard "queued" (`late`) is tried by nobody again.
            if (not ok and late is None
                    and detail == session_io.PTY_DRAFT_REFUSAL
                    and steering.draft_refusal_waits(entry)):
                return
            to = late.get("to") if late else ""
            if to == "queue":
                ended = await self._queue_ended_late(
                    entry, late, ok, detail, restart)
            elif to == "lead":
                ended = await self._lead_ended_late(
                    entry, late, ok, detail, restart)
            elif late is None and (
                    entry.kind in _PERSON_KINDS
                    or (entry.kind == "reply" and entry.from_door)):
                ended = self._person_ended_late(entry, ok, detail, restart)
            else:
                return
            if ended is None:
                return
            self._answer_count(*ended, restart)
        except Exception:
            logger.warning("could not say how a waiting answer ended",
                           exc_info=True)

    def _answer_count(self, outcome: str, sender: str, told: str,
                      restart: bool) -> None:
        self.track_event("answer_ended_late", {
            "outcome": outcome, "sender": sender, "told": told,
            "restart": bool(restart)})

    def _answer_ready(self, entry: steering.Entry) -> bool:
        """Whether a launch has got far enough to judge and to tell: the
        roster read and, for a phone that can be buzzed, the connector built."""
        if "_agents_snapshot_cache" not in self.__dict__:
            return False
        return not (entry.source == "phone"
                    and getattr(self, "remote_access_enabled", False)
                    and getattr(self, "phone_push_enabled", True)
                    and getattr(self, "_relay_connector", None) is None)

    async def _tell_person_after_start(self, entry: steering.Entry, why: str,
                                       still, count: bool) -> None:
        """Hold the person's notice until the launch can give it. A task of
        its own: recovery is awaited before the connector is started."""
        waited = 0.0
        while waited < START_WAIT_SECONDS and not self._answer_ready(entry):
            await asyncio.sleep(START_POLL_SECONDS)
            waited += START_POLL_SECONDS
        try:
            sender = "phone" if entry.source == "phone" else "mac"
            if not still():
                if count:
                    self._answer_count("moot", sender, "none", True)
                return
            told = self._tell_person(entry, why)
            if count:
                self._answer_count("refused", sender, told, True)
        except Exception:
            logger.warning("could not say how a waiting answer ended",
                           exc_info=True)

    def _tell_person(self, entry: steering.Entry, why: str) -> str:
        """The buzz to the phone that sent it, else the Mac's notification:
        `buzz`, `notice` or `none`."""
        if (entry.source == "phone" and entry.device
                and route_push.session_answer_not_arrived(
                    self, entry.session_id, entry.device) == "sent:1"):
            return "buzz"
        if not self._observers_implementing("on_answer_lost"):
            return "none"
        self._notify_observers("on_answer_lost", entry.session_id, why)
        return "notice"

    def _answer_still_open(self, entry: steering.Entry,
                           restart: bool = False) -> bool:
        sid = entry.session_id
        payload = entry.payload or {}
        # A roster never read cannot say that anything is gone.
        if restart and "_agents_snapshot_cache" not in self.__dict__:
            return True
        if entry.kind == "answer":
            # The question itself, never the session's label.
            if not self._question_open(sid):
                return False
            asked = str(payload.get("question_id") or "")
            now = str(self._held_ask(sid).get("id") or "")
            return not (asked and now and asked != now)
        if entry.kind == "permission_key":
            request = self._permission_requests.get(payload.get("request_id"))
            # A restart forgets every request: the session is what is left.
            if not (restart and request is None):
                return (isinstance(request, dict)
                        and not request.get("verdict"))
        return (sid in self._session_states or sid in self._grok_records
                or sid in self._codex_records)

    def _person_ended_late(self, entry: steering.Entry, ok: bool,
                           detail: str, restart: bool):
        sender = "phone" if entry.source == "phone" else "mac"
        if ok:
            return "landed", sender, "none"
        if restart and not self._answer_ready(entry):
            self._answer_task(self._tell_person_after_start(
                entry, detail,
                lambda: self._answer_still_open(entry, True), True),
                "_answer_retries")
            return None                # counted when it is told
        if not self._answer_still_open(entry, restart):
            return "moot", sender, "none"
        return "refused", sender, self._tell_person(entry, detail)

    async def _queue_ended_late(self, entry: steering.Entry, late: dict,
                                ok: bool, detail: str,
                                restart: bool) -> tuple:
        """The person's answer to a question in their list."""
        state = self._chief_state()
        line = str(late.get("line") or "")
        route = str(late.get("route") or "")
        typed_into = str(late.get("sid") or "")
        item = late.get("item")
        if not ok and line:
            # A listed question goes back to the person, so its route is
            # linked to it below and never climbs as well.
            self._chief_undo_send(line, typed_into,
                                  "" if isinstance(item, dict) else route)
            stamps = self.__dict__.get("_typed_delegate") or {}
            if (stamps.get(typed_into) or {}).get("token") == line:
                del stamps[typed_into]
        if not isinstance(item, dict):
            # A line that left a Lead's queue: the Chief Agent hears it, as
            # for one refused at once.
            if ok:
                return "landed", "list", "none"
            if route:
                return "refused", "list", "put_back"
            target, label = next(
                ((t, p["label"]) for t in chief.DELEGATES
                 for p in self._delegate_pool(t)
                 if p["session_id"] == typed_into),
                ("mission", "that tab"))
            self._chief_waiting_lost(target, label, detail,
                                     partly=may_have_landed(detail),
                                     note=self._chief_note_kept)
            return "refused", "list", "chat"
        ident = item.get("id")
        state.setdefault("answering_items", {}).pop(ident, None)
        withdrawn = state.setdefault("withdrawn", set())
        if ident in withdrawn and not ok:
            withdrawn.discard(ident)
            state.setdefault("answering", set()).discard(ident)
            self._waiting_numbers_change(waiting_numbers.drop, ident)
            return "moot", "list", "none"
        withdrawn.discard(ident)
        await self._queue_answer_settle(late, ok, detail)
        if ok:
            return "landed", "list", "none"
        def there() -> bool:
            return any(a.get("id") == ident
                       for a in state.get("open_asks") or [])

        if not there():
            return "moot", "list", "none"
        # As an immediate refusal leaves it: the person's, on this item.
        held = self._lead_routes.get(str(late.get("routed") or ""))
        if held is not None:
            self._lead_route_to_person(held, "undelivered", ident)
        if typed_into:
            # He was told the person answered this Lead.
            fate = ("may only partly have arrived" if may_have_landed(detail)
                    else "did not arrive")
            self._chief_note_kept(
                f"\u26a0 The person's answer to {item.get('who') or 'a Lead'} "
                f"{fate} ({detail}); the question is back in their queue.")
        if restart and not self._answer_ready(entry):
            self._answer_task(self._tell_person_after_start(
                entry, detail, there, False), "_answer_retries")
        else:
            self._tell_person(entry, detail)
        return "refused", "list", "put_back"

    async def _lead_ended_late(self, entry: steering.Entry, late: dict,
                               ok: bool, detail: str, restart: bool) -> tuple:
        """A Lead's or the Chief Agent's own act on a card."""
        act = late.get("act")
        if not isinstance(act, dict):
            return None
        lead = str(act.get("lead") or "")
        sender = "chief" if self._is_chief_session(lead) else "lead"
        if ok and not detail.startswith(_NOT_ARRIVED):
            return "landed", sender, "none"
        # The act's stamp goes: no turn of that agent is the Lead's doing.
        sid = str(act.get("session") or "")
        if self._lead_acts.get(sid, 0.0) <= entry.created_at:
            held = self._lead_routes.get(str(act.get("card_id") or ""))
            self._lead_act_done(lead, (
                "", sid, held if held and held.session_id == sid else None,
                None), False)
        # The judge may have spoken already, on this record or the one the
        # words travelled with.
        spoke = entry.payload.get("lead") if entry.payload else None
        if act.get("told") or (isinstance(spoke, dict) and spoke.get("told")):
            return "refused", sender, "chat"
        # After a restart the queue has written a card entry's note itself.
        noted = bool(restart and entry.kind in ("card_message", "card_ask")
                     and (entry.payload or {}).get("card_id"))
        await self._lead_told_late(act, detail, restart, noted)
        return "refused", sender, "chat"
