"""The daemon half of the steering queue (`docs/steering-queue.md`).

`BobDaemon` inherits `SteeringMixin` as it inherits `RecoveryMixin`. Every
verb that types into a session hands its work to `_steer`, which gives the
session's *lane* the entry in arrival order, writes the words down before
they are typed (the table is `board_steering_store.py`'s, the lanes are
`steering.py`'s) and answers with what the verb's own body answered.

**Replay is never a launcher.** `recover_steering` types again only what
never started and is still fresh; it opens no terminal, starts no session and
never reaches `dispatch` or a consult.

Nothing here reaches `daemon` at import time (`daemon.py` imports this module
to build the class).
"""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import deque
from typing import NamedTuple, Optional

from . import devices, lead_route, quiet_time, session_io, steering

logger = logging.getLogger("dark-army.steering")

#: kind -> the `_now` body `_steer_run` calls for a durable entry. A kind not
#: here is memory-only and carries its own `work`. `answer_many` is the
#: batch verb's body, chosen by the payload's shape.
STEER_BODIES = {
    "reply": "_reply_to_session_now",
    "wrap_up": "_wrap_up_session_now",
    "low_priority": "_low_priority_session_now",
    "answer": "_answer_question_now",
    "answer_many": "_answer_questions_now",
    "card_message": "_message_card_now",
    "card_ask": "_ask_card_push_now",
    "terminal_line": "_terminal_line_now",
}

#: kind -> the action the verb journals itself (`journal == "own"`).
OWN_ACTIONS = {"answer": "answer_burst", "autocompact": "autocompact",
               "limit_resume": "limit_resume",
               "quiet_resume": "quiet_resume",
               "account_handoff": "account_handoff"}

_CARD_KINDS = ("card_message", "card_ask")


class Undelivered(NamedTuple):
    """One message that was not typed, remembered in memory only. `payload`
    holds the full words only where `item["can_resend"]`, else `None`."""
    at: float
    item: dict
    handle: str
    kind: str
    payload: Optional[dict]


class SteeringMixin:
    # --- the lanes ---------------------------------------------------------

    def _steering_lanes(self) -> steering.Lanes:
        """Lazy, because tests build `BobDaemon(headless=True)` and some build
        one with `__new__`."""
        lanes = self.__dict__.get("_steer_lanes")
        if lanes is None:
            lanes = self.__dict__.setdefault(
                "_steer_lanes", steering.Lanes(
                    self._steer_execute,
                    on_change=self._message_queue_changed))
        return lanes

    def _steer_lane_key(self, session_id: str) -> str:
        """`pty:<handle>` when the session runs in a terminal Dark Army hosts
        (the input line is the real resource, so a `/clear`'d session's new
        id shares the lane), else `sid:<session id>`."""
        try:
            handle = self._pty_handle_for(session_id) if session_id else None
        except Exception:
            handle = None
        return ("pty:" + str(handle)) if handle else "sid:" + str(session_id)

    # --- one entry point ---------------------------------------------------

    async def _steer(self, kind: str, session_id: str, payload: dict, *,
                     work=None, key: Optional[str] = None, twin: bool = True,
                     placed: Optional[list] = None,
                     on_removed=None) -> tuple:
        """Type `kind` into `session_id`, after anything already waiting for
        it. `(ok, detail)`: the body's own answer, or
        `STEER_QUEUED_NOTE` when the wait passes
        `STEER_REPLY_WAIT_SECONDS` (the entry is still typed).

        `work` is a memory-only coroutine function run in place of the
        kind's body; `key` names a lane that is not the session's. `twin`
        False never joins a replayed entry saying the same words (a resend);
        `placed` receives the entry once it is in the lane to stay.
        `on_removed` is awaited if the entry is refused at its turn because
        its device was removed."""
        from_door = steering.take_from_door()
        late = steering.take_late()
        lanes = self._steering_lanes()
        key = key or self._steer_lane_key(session_id)
        if lanes.running_key() == key:
            # Already inside this lane's entry: waiting for the lane would
            # wait for ourselves.
            if not from_door and kind in steering.MESSAGE_KINDS:
                self._fast_wrote(session_id)
            return await self._steer_inline(kind, session_id, payload, work)
        kd = steering.KINDS[kind]
        caller = steering.pressing()
        now = time.time()
        # The press's mark, narrowed to these words and this recipient.
        mark = steering.entry_mark(caller.dedupe, kind, session_id, payload)
        durable = (kd.durable and work is None
                   and getattr(self, "_board", None) is not None)
        if durable and mark:
            since = now - steering.STEER_RETENTION_SECONDS
            live = lanes.find_dedupe(mark, since)
            if live is not None:
                return await self._steer_wait(live)
            seen = await self._steer_seen(lanes, mark, now)
            if seen is not None:
                return seen
            # Checked again with nothing awaited between here and `reserve`:
            # a twin press may have taken its place while the store answered.
            live = lanes.find_dedupe(mark, since)
            if live is not None:
                return await self._steer_wait(live)
        same = (lanes.find_replay_twin(key, kind, payload, caller.source, now)
                if twin else None)
        if same is not None and same.future is not None:
            return await self._steer_wait(same)
        entry = steering.Entry(
            kind=kind, session_id=session_id, payload=dict(payload or {}),
            source=caller.source, dedupe=mark, created_at=now,
            work=work, from_door=from_door, device=caller.device,
            resent=caller.resent,
            on_removed=on_removed, late=late,
            composed=steering.COMPOSED.get())
        if late is not None:
            late["attached"] = True
        # The place in the lane is taken now, before any store write, so
        # arrival order is the order of the calls.
        future = lanes.reserve(key, entry)
        if future is None:
            return False, steering.STEER_FULL_REFUSAL
        try:
            if durable:
                await self._steer_write_down(entry, kd)
        except BaseException:
            lanes.withdraw(entry)
            raise
        lanes.release(entry)
        if placed is not None:
            placed.append(entry)
        return await self._steer_wait(entry)

    def _steer_nowait(self, kind: str, session_id: str, work, *,
                      key: Optional[str] = None):
        """Queue a memory-only entry and do not wait for it: the future, or
        `None` when the lane is full."""
        # Quiet time: Dark Army types nothing of its own (`docs/quiet-time.md`).
        # `None` is the full-lane answer every sender already survives.
        if (quiet_time.STARTERS.get(f"steer:{kind}") == "held"
                and self._quiet_hold() == "quiet"):
            return None
        lanes = self._steering_lanes()
        key = key or self._steer_lane_key(session_id)
        entry = steering.Entry(kind=kind, session_id=session_id, work=work,
                               created_at=time.time(),
                               composed=steering.COMPOSED.get())
        return lanes.submit(key, entry)

    def _steer_raw(self, key: str, write, session_id: str = "") -> tuple:
        """Raw keys: written at once on an idle lane, in order behind
        anything else. A device's keys that wait are refused at their turn
        once that device is removed."""
        caller = steering.pressing()
        device = caller.device
        if not device:
            return self._steering_lanes().offer_raw(key, write)

        def checked() -> tuple:
            if not devices.is_paired(device):
                return False, steering.STEER_REMOVED_REFUSAL
            if caller.bot:
                self._fast_bot_keys(key.removeprefix("pty:"), session_id)
            return write()

        return self._steering_lanes().offer_raw(key, checked)

    async def _steer_wait(self, entry) -> tuple:
        """Await an entry without owning it: a caller that gives up (the
        client hung up, or the wait ran out) leaves the typing running. One
        told "queued" is watched, so a later refusal is said."""
        try:
            return await asyncio.wait_for(
                asyncio.shield(entry.future),
                steering.STEER_REPLY_WAIT_SECONDS)
        except asyncio.TimeoutError:
            # Attached with nothing awaited since the wait ran out: a done
            # callback on a finished future still fires.
            self._answer_watch(entry)
            return True, steering.STEER_QUEUED_NOTE

    async def _steer_inline(self, kind, session_id, payload, work) -> tuple:
        if work is not None:
            return await work()
        return await self._steer_body(kind, session_id, payload or {})

    async def _steer_seen(self, lanes, dedupe: str, now: float):
        """A phone press whose one-time mark this queue has already recorded:
        its answer, or `None` when it is new."""
        try:
            row = await self._board_call(
                "steer_by_dedupe", dedupe,
                now - steering.STEER_RETENTION_SECONDS)
        except Exception:
            logger.warning("steering: could not look up a phone mark",
                           exc_info=True)
            return None
        if not row:
            return None
        state = str(row.get("state") or "")
        if state == "queued":
            live = lanes.entry(str(row.get("id") or ""))
            if live is not None and live.future is not None:
                return await self._steer_wait(live)
            return True, steering.STEER_QUEUED_NOTE
        if state == "interrupted":
            return False, steering.STEER_INTERRUPTED_REFUSAL
        return bool(row.get("ok")), str(row.get("detail") or "")

    async def _steer_write_down(self, entry: steering.Entry, kd) -> None:
        """Write the entry in the queue's table before anything is typed. A
        store that cannot be written is logged once per process and the entry
        runs memory-only: typing is never refused because the record could
        not be made."""
        try:
            if kd.journal == "steer":
                entry.action_id = await self._journal_begin(
                    "steer", entry.session_id)
            stored = entry.payload
            if entry.from_door:
                # So a replay after a restart is still a person's own words.
                # No body reads it, and an older build ignores it.
                stored = {**stored, "from_door": True}
            if entry.device:
                # So a replay after a restart is still refused once that
                # device is removed.
                stored = {**stored, "device": entry.device}
            if entry.late:
                # So a restart can still tell whoever sent it. An older build
                # ignores it, and `steer_resolve` blanks it with the words.
                stored = {**stored, "late": entry.late}
            row = await self._board_call("steer_enqueue", {
                "session_id": entry.session_id, "kind": entry.kind,
                "source": entry.source, "dedupe": entry.dedupe,
                "payload": stored, "action_id": entry.action_id,
                "created_at": entry.created_at})
        except Exception:
            if not self.__dict__.get("_steer_warned"):
                self.__dict__["_steer_warned"] = True
                logger.warning("steering: could not write an entry down; "
                               "typing it unrecorded", exc_info=True)
            return
        if row:
            entry.id = str(row.get("id") or "")
            entry.recorded = bool(entry.id)

    # --- the lane's worker -------------------------------------------------

    async def _steer_body(self, kind: str, session_id: str, payload: dict):
        """Run the kind's `_now` body with its recorded arguments."""
        p = payload or {}
        # A Lead's words carry what they were allowed for; a saved record that
        # cannot be read is judged as unreadable and dropped.
        lead = {}
        if "lead" in p:
            lead = {"lead": p["lead"] if isinstance(p["lead"], dict) else {}}
        if kind == "reply":
            return await self._reply_to_session_now(session_id, p.get("text"))
        if kind == "wrap_up":
            return await self._wrap_up_session_now(session_id)
        if kind == "low_priority":
            return await self._low_priority_session_now(session_id)
        if kind == "answer":
            if "option_indexes" in p:
                return await self._answer_questions_now(
                    session_id, p.get("question_id"), p.get("option_indexes"),
                    **lead)
            if p.get("other_text"):
                return await self._answer_question_now(
                    session_id, p.get("question_id"), p.get("option_index"),
                    p.get("other_text"))
            return await self._answer_question_now(
                session_id, p.get("question_id"), p.get("option_index"))
        if kind == "card_message":
            return await self._message_card_now(
                p.get("card_id"), p.get("text"), **lead)
        if kind == "card_ask":
            return await self._ask_card_push_now(
                p.get("card_id"), p.get("text"))
        if kind == "terminal_line":
            return await self._terminal_line_now(
                session_id, p.get("text"), bool(p.get("from_phone")))
        return False, steering.STEER_FAILED_REFUSAL

    async def _steer_run(self, entry: steering.Entry) -> tuple:
        if entry.work is not None:
            return await entry.work()
        return await self._steer_body(
            entry.kind, entry.session_id, entry.payload)

    async def _steer_execute(self, entry: steering.Entry) -> tuple:
        """One entry at its turn, on the loop, inside its lane's worker."""
        kd = steering.KINDS.get(entry.kind)
        if entry.replayed and not steering.is_fresh(entry.created_at,
                                                    time.time()):
            # Freshness is judged at the moment of typing: a replay that
            # waited out the settle pause past two minutes is dropped.
            self._steer_note_entry(entry, "not_delivered",
                                   steering.RESTART_WHY)
            await self._steer_settle(entry, "not_delivered", False,
                                     steering.STEER_NOT_DELIVERED_WHY)
            await self._steer_surface_entry(entry, "not_delivered", "")
            return False, steering.STEER_NOT_DELIVERED_WHY
        if entry.device and not devices.is_paired(entry.device):
            why = steering.STEER_REMOVED_REFUSAL
            self._steer_note_entry(entry, "refused", why)
            await self._steer_settle(entry, "refused", False, why)
            if entry.replayed:
                await self._steer_surface_entry(entry, "not_delivered", why)
            if entry.on_removed is not None:
                try:
                    await entry.on_removed()
                except Exception:
                    logger.warning("steering: could not tell the sender of a "
                                   "%s entry", entry.kind, exc_info=True)
            return False, why
        intent = ""
        if entry.recorded and kd is not None and kd.journal == "steer":
            # The words are never in the journal payload.
            intent = await self._journal_intent(
                entry.action_id, "steer", entry.session_id, "type",
                {"entry_id": entry.id, "kind": entry.kind,
                 "source": entry.source})
        state = "typed"
        marks = self._fast_marks(entry.session_id)
        self._steer_persons_words(entry)
        try:
            # Said per entry: the lane's worker carries another's context.
            with steering.composing(entry.composed):
                ok, detail = await self._steer_run(entry)
        except asyncio.CancelledError:
            # Shutdown: the intent stays open and the next launch calls it
            # interrupted; the row stays queued.
            raise
        except Exception:
            logger.warning("steering: a %s entry raised", entry.kind,
                           exc_info=True)
            ok, detail, state = False, steering.STEER_FAILED_REFUSAL, "failed"
        else:
            ok = bool(ok)
            detail = str(detail or "")
            state = "typed" if ok else "refused"
            if ok:
                self._steer_persons_words(entry, arrived=True)
        if (not ok and detail == session_io.PTY_DRAFT_REFUSAL
                and not entry.from_door
                and entry.kind in steering.MESSAGE_KINDS):
            self._fast_unwrote(entry.session_id, marks)
        if not ok:
            self._chief_waiting_unheard(entry)
        await self._journal_result(
            intent, "typed" if ok else "refused", detail)
        if not ok and not (detail == session_io.PTY_DRAFT_REFUSAL
                           and steering.draft_refusal_waits(entry)):
            # Before the resolve blanks the words (`steer_resolve`). Dark
            # Army's own line held for a draft is still waiting, so it is not
            # listed as undelivered.
            self._steer_note_entry(entry, state, detail)
        await self._steer_settle(entry, state, ok, detail)
        if entry.replayed:
            if ok:
                self._steer_log_replayed(entry)
            else:
                await self._steer_surface_entry(entry, "not_delivered", detail)
        return ok, detail

    def _steer_persons_words(self, entry: steering.Entry,
                             arrived: bool = False) -> None:
        """The person's own words, noted at their turn in the lane
        (`daemon_lead_route.py`), so one sent again or typed after a restart
        counts and one cancelled while it waited does not. Words no person's
        door sent are Dark Army's own, marked before they are typed so a fast
        track does not take them for the person's. Never raises."""
        if not entry.from_door:
            if not arrived and entry.kind in steering.MESSAGE_KINDS:
                self._fast_wrote(entry.session_id)
            return
        try:
            if not arrived:
                self._chief_waiting_heard(entry)
                self._lead_person_words(entry.session_id)
            else:
                if entry.kind == "reply":
                    self.note_person_reply(entry.session_id)
                self._standing_message_count(entry)
        except Exception:
            logger.warning("steering: could not note the person's words",
                           exc_info=True)

    def _standing_message_count(self, entry: steering.Entry) -> None:
        """Count a person's message to the Delivery or the Scout Agent, never
        its words or their length."""
        if entry.kind not in steering.MESSAGE_KINDS:
            return
        for kind in ("delivery", "scout"):
            if entry.session_id in self._standing_session_ids(kind):
                self.track_event("standing_agent_messaged", {
                    "agent": kind,
                    "surface": "phone" if entry.source == "phone" else "mac"})

    async def _steer_settle(self, entry: steering.Entry, state: str, ok: bool,
                            detail: str) -> None:
        """Resolve the entry's row, which blanks the words with it."""
        if not entry.recorded:
            return
        try:
            await self._board_call("steer_resolve", entry.id, state, ok,
                                   detail)
        except Exception:
            logger.warning("steering: could not resolve an entry",
                           exc_info=True)

    # --- taking a message back, and sending it again -------------------------

    async def cancel_waiting_message(self, session_id: str,
                                     message_id: str) -> tuple:
        """A person's press: take a waiting message out of its lane.
        `(ok, detail)`. One being typed cannot be cancelled."""
        lanes = self._steering_lanes()
        if lanes.stopping:
            return False, steering.STEER_CANCEL_RESTARTING
        found = lanes.find_handle(message_id)
        if found is None:
            return False, steering.STEER_GONE
        key, entry = found
        if (not session_id
                or entry.kind not in steering.MESSAGE_KINDS
                or not entry.from_door
                or (entry.session_id != session_id
                    and key != self._steer_lane_key(session_id))):
            return False, steering.STEER_GONE
        # Found and removed with nothing awaited in between.
        verdict = lanes.cancel(message_id)
        if verdict == "typing":
            return False, steering.STEER_CANCEL_TYPING
        if verdict != "cancelled":
            return False, steering.STEER_GONE
        # The row is closed before the answer is yes: a row left `queued`
        # would be typed by a restart. One still being written has no id yet.
        if entry.written is not None:
            await entry.written.wait()
        if entry.recorded:
            try:
                landed = await self._board_call(
                    "steer_resolve", entry.id, "cancelled", False,
                    steering.STEER_CANCELLED)
            except Exception:
                logger.warning("steering: could not record a cancel",
                               exc_info=True)
                landed = False
            if not landed:
                return False, steering.STEER_CANCEL_UNRECORDED
        self._steer_log_act("steer_cancelled", entry.session_id, entry.kind,
                            entry.source, entry.created_at)
        return True, steering.STEER_CANCEL_DONE

    async def resend_waiting_message(self, session_id: str,
                                     message_id: str) -> tuple:
        """A person's press: send an undelivered message again, once. The
        answer is `_steer`'s own. It never starts anything: a card question
        goes to the card's live session or is refused."""
        if self._steering_lanes().stopping:
            return False, steering.STEER_SHUTDOWN_REFUSAL
        self._steer_prune_undelivered(time.time())
        # Taken out with nothing awaited, so a second press finds nothing.
        record = self._steer_take_undelivered(session_id, message_id)
        if record is None:
            return False, steering.STEER_GONE
        payload = dict(record.payload or {})
        placed: list = []
        try:
            if record.kind in _CARD_KINDS:
                card = await self._board_call(
                    "get", str(payload.get("card_id") or ""))
                lead = payload.get("lead")
                if (card and isinstance(lead, dict)
                        and lead.get("target") == lead_route.RUN_REVIEW):
                    # A Lead's note to the review is that session's still.
                    now = self._lead_review_session(str(card.get("id") or ""))
                else:
                    now = str((card or {}).get("session_id") or "")
                if not card or now != session_id:
                    return False, steering.STEER_RESEND_MOVED
            with steering.calling(steering.Caller("mac", "", from_door=True,
                                                  resent=True)):
                ok, detail = await self._steer(
                    record.kind, session_id, payload, twin=False,
                    placed=placed)
            if record.kind == "reply" and (ok or detail in (
                    session_io.PTY_BUSY_REFUSAL,
                    session_io.PTY_TYPED_NOT_SENT_REFUSAL)):
                # The reply door's own mark (`ApiServer._reply`): a Lead tab
                # the person wrote to is theirs. A card's doors never mark.
                note = getattr(self, "note_person_typed", None)
                if note is not None:
                    note(session_id, f"{payload.get('text')}\r")
            return ok, detail
        finally:
            if placed:
                entry = placed[0]
                self._steer_log_act("steer_resent", session_id, record.kind,
                                    entry.source, record.at)
            else:
                # No place was taken: the offer stays, with its own time.
                self._steer_put_back(session_id, record)

    def _steer_take_undelivered(self, session_id: str,
                                message_id: str) -> Optional[Undelivered]:
        memory = self.__dict__.get("_steer_undelivered") or {}
        for record in list(memory.get(session_id, ())):
            if (message_id and record.handle == message_id
                    and record.payload is not None):
                memory[session_id].remove(record)
                if not memory[session_id]:
                    del memory[session_id]
                self._message_queue_changed()
                return record
        return None

    def _steer_put_back(self, session_id: str, record: Undelivered) -> None:
        memory = self.__dict__.setdefault("_steer_undelivered", {})
        records = sorted([*memory.get(session_id, ()), record],
                         key=lambda r: r.at)
        memory[session_id] = deque(
            records, maxlen=steering.UNDELIVERED_PER_SESSION)
        self._steer_bound_sessions(memory)
        self._message_queue_changed()

    def _steer_bound_sessions(self, memory: dict) -> None:
        while len(memory) > steering.UNDELIVERED_MAX_SESSIONS:
            del memory[min(memory, key=lambda k: memory[k][-1].at)]

    def _steer_log_act(self, what: str, session_id: str, kind: str,
                       source: str, created_at) -> None:
        """The diary line for a cancel or a resend: kind, source and age,
        never the words or the mark."""
        self._log_event(
            what, session_id=session_id,
            nickname=self._steer_nickname(session_id),
            detail=self._steer_detail(kind, source, created_at, ""))

    # --- the diary and the card's thread -------------------------------------

    def _steer_nickname(self, session_id: str) -> str:
        try:
            return str(self._nicknames_shown.get(session_id, "") or "")
        except Exception:
            return ""

    def _steer_detail(self, kind: str, source: str, created_at, why: str):
        try:
            age = max(0, int(time.time() - float(created_at)))
        except (TypeError, ValueError):
            age = 0
        return {"kind": str(kind), "source": str(source), "age_s": str(age),
                "why": str(why or "")}

    def _steer_log_replayed(self, entry: steering.Entry) -> None:
        self._log_event(
            "steer_replayed", session_id=entry.session_id,
            nickname=self._steer_nickname(entry.session_id),
            detail=self._steer_detail(entry.kind, entry.source,
                                      entry.created_at, ""))

    async def _steer_surface_entry(self, entry: steering.Entry, state: str,
                                   why: str) -> None:
        """A replayed entry that was not typed: the diary line, and for a
        card kind a note on the card's thread."""
        row = {"kind": entry.kind, "session_id": entry.session_id,
               "source": entry.source, "created_at": entry.created_at,
               "payload": entry.payload}
        await self._steer_surface(row, state, why)

    async def _steer_surface(self, row: dict, state: str, why: str = "") -> None:
        """Say that a message was not delivered (`not_delivered`, in the
        diary and on the card) or may have only partly landed (`interrupted`,
        on the card alone: `recover_actions` already wrote its diary line).
        Words reach the card's thread only, as an 80-character excerpt."""
        kind = str(row.get("kind") or "")
        sid = str(row.get("session_id") or "")
        payload = row.get("payload") or {}
        try:
            if state == "not_delivered":
                self._log_event(
                    "steer_not_delivered", session_id=sid,
                    nickname=self._steer_nickname(sid),
                    detail=self._steer_detail(
                        kind, row.get("source") or "mac",
                        row.get("created_at"), why))
            if kind in _CARD_KINDS and payload.get("card_id"):
                note = (steering.STEER_CARD_INTERRUPTED_NOTE
                        if state == "interrupted"
                        else steering.STEER_CARD_NOT_DELIVERED_NOTE.format(
                            excerpt=str(payload.get("text") or "")[:80]))
                await self._board_call(
                    "add_message", str(payload["card_id"]), "bob", note,
                    "note", "")
        except Exception:
            logger.warning("steering: could not say a message was not "
                           "delivered", exc_info=True)

    # --- the agent detail ----------------------------------------------------
    #
    # What waits and what was not delivered rides each agent row as
    # `message_queue` (`docs/steering-queue.md`, *What the agent detail
    # shows*). Everything here runs on the loop.

    def _steer_note_entry(self, entry: steering.Entry, state: str,
                          why: str) -> None:
        self._steer_note_undelivered(
            session_id=entry.session_id, kind=entry.kind,
            source=entry.source, created_at=entry.created_at, state=state,
            text=(entry.payload or {}).get("text"), why=why,
            from_door=entry.from_door, touched=entry.touched,
            payload=entry.payload)

    def _steer_note_row(self, row: dict, state: str, why: str) -> None:
        self._steer_note_undelivered(
            session_id=str(row.get("session_id") or ""),
            kind=str(row.get("kind") or ""),
            source=str(row.get("source") or "mac"),
            created_at=row.get("created_at"), state=state,
            text=(row.get("payload") or {}).get("text"), why=why,
            from_door=bool((row.get("payload") or {}).get("from_door")),
            payload=row.get("payload"))

    def _steer_note_undelivered(self, *, session_id, kind, source, created_at,
                                state, text, why, now=None, from_door=False,
                                touched=False, payload=None) -> None:
        """Remember, in memory only, a message that was not typed. The full
        words are kept only where the message may be sent again: a person's
        own, of a kind whose excerpt is shown, with no write ever begun.
        Call it before `steer_resolve` blanks the stored words."""
        if kind in steering.DETAIL_HIDDEN_KINDS or not session_id:
            return
        try:
            can_resend = bool(
                kind in steering.EXCERPT_KINDS and from_door and not touched
                and state != "interrupted" and payload)
            handle = secrets.token_hex(8)
            item = steering.detail_item(
                kind=kind, source=source, created_at=created_at,
                group="undelivered", state=state, text=text, why=why,
                handle=handle, can_resend=can_resend)
            kept = None
            if can_resend:
                # `device` too: a later Send again is the desk's own press.
                kept = {k: v for k, v in payload.items()
                        if k not in ("from_door", "device", "late")}
            stamp = time.time() if now is None else float(now)
            memory = self.__dict__.setdefault("_steer_undelivered", {})
            memory.setdefault(
                session_id,
                deque(maxlen=steering.UNDELIVERED_PER_SESSION)
            ).append(Undelivered(stamp, item, handle, kind, kept))
            self._steer_bound_sessions(memory)
        except Exception:
            logger.debug("steering: could not note an undelivered entry",
                         exc_info=True)
            return
        self._message_queue_changed()

    def _steer_prune_undelivered(self, now: float) -> None:
        memory = self.__dict__.get("_steer_undelivered")
        if not memory:
            return
        for sid in list(memory):
            kept = deque(r for r in memory[sid]
                         if now - r.at <= steering.UNDELIVERED_SECONDS)
            if kept:
                memory[sid] = deque(kept, maxlen=steering.UNDELIVERED_PER_SESSION)
            else:
                del memory[sid]

    def _steer_waiting_by_lane(self) -> dict:
        """lane key -> the list entries worth showing (`steering.listable`)."""
        lanes = self.__dict__.get("_steer_lanes")
        if lanes is None:
            return {}
        out = {}
        for key in lanes.keys():
            shown = steering.listable(lanes.views(key), lanes.held(key))
            if shown:
                out[key] = shown
        return out

    def _message_queue_details(self, stubs, now=None) -> dict:
        """session id -> the composed `message_queue` for rows with
        something to show. Loop only; the result is fresh plain dicts."""
        stamp = time.time() if now is None else float(now)
        self._steer_prune_undelivered(stamp)
        waiting = self._steer_waiting_by_lane()
        memory = self.__dict__.get("_steer_undelivered") or {}
        if not waiting and not memory:
            return {}
        by_session = {}
        pty_lanes = [k for k in waiting if k.startswith("pty:")]
        for key, views in waiting.items():
            if key.startswith("sid:"):
                by_session.setdefault(key[4:], []).extend(views)
        if pty_lanes:
            for stub in stubs:
                sid = stub.get("session_id")
                if not sid:
                    continue
                key = self._steer_lane_key(sid)
                if key in waiting and key.startswith("pty:"):
                    by_session.setdefault(sid, []).extend(waiting[key])
        details = {}
        for sid in {*by_session, *memory}:
            items = [
                steering.detail_item(
                    kind=v.kind, source=v.source, created_at=v.created_at,
                    group="waiting",
                    state="typing" if v.running else "waiting", text=v.text,
                    handle=v.handle, can_cancel=v.can_cancel)
                for v in by_session.get(sid, ())]
            gone = [r.item for r in sorted(
                memory.get(sid, ()), key=lambda r: r.at, reverse=True)]
            composed = steering.compose_detail(items, gone)
            if composed is not None:
                details[sid] = composed
        return details

    def _message_queue_changed(self) -> None:
        """Lanes and the undelivered memory moved: buy one snapshot push when
        what the page would show moved. Never raises, never awaits."""
        try:
            waiting = self._steer_waiting_by_lane()
            memory = self.__dict__.get("_steer_undelivered") or {}
            sig = (
                tuple(sorted(
                    (k, tuple((v.kind, v.created_at, v.running)
                              for v in views))
                    for k, views in waiting.items())),
                tuple(sorted((sid, tuple(r.handle for r in q))
                             for sid, q in memory.items() if q)))
            if sig == self.__dict__.get("_message_queue_sig", ((), ())):
                return
            self.__dict__["_message_queue_sig"] = sig
            self._schedule_agents_push()
        except Exception:
            logger.debug("steering: message queue change failed",
                         exc_info=True)

    # --- restart -------------------------------------------------------------

    async def _steer_journal_state(self, row: dict) -> str:
        """`none`, `open`, `interrupted` or `finished:<outcome>` for a row the
        queue journals itself; `none` or `own` for one the verb does."""
        kd = steering.KINDS.get(str(row.get("kind") or ""))
        sid = str(row.get("session_id") or "")
        created = float(row.get("created_at") or 0.0)
        if kd is not None and kd.journal == "own":
            action = OWN_ACTIONS.get(str(row["kind"]), "answer_burst")
            recent = await self._board_call(
                "journal_recent", action, sid, created) or []
            return "own" if recent else "none"
        actions = await self._board_call(
            "journal_recent", "steer", sid, created - 1.0) or []
        for action in actions:
            if action.get("action_id") != row.get("action_id"):
                continue
            for step in action.get("steps") or []:
                if step.get("step") != "type":
                    continue
                result = step.get("result")
                if result is None:
                    return "open"
                outcome = str(result.get("outcome") or "")
                return ("interrupted" if outcome == "interrupted"
                        else "finished:" + outcome)
        return "none"

    async def recover_steering(self) -> dict:
        """Settle every row the last process left `queued`, after
        `recover_actions` has closed its journal. Loop; idempotent (a second
        call finds every row resolved or already in a lane). Returns
        `{"replayed", "dropped", "interrupted", "finished"}`.

        **Never a launcher**: nothing here reaches `dispatch`, a consult or a
        start. A replayed entry re-runs its verb's own guards at its turn."""
        rep = {"replayed": 0, "dropped": 0, "interrupted": 0, "finished": 0}
        if getattr(self, "_board", None) is None:
            return rep
        lanes = self._steering_lanes()
        rows = await self._board_call("steer_queued") or []
        now = time.time()
        replays = []
        answering = self._chief_state().setdefault("answering", set())
        for row in rows:
            if lanes.has(str(row.get("id") or "")):
                continue
            state = await self._steer_journal_state(row)
            verdict = steering.replay_verdict(row, state, now)
            ident = str(row["id"])
            if verdict == "finished":
                outcome = state.split(":", 1)[1] if ":" in state else ""
                ok = outcome == "typed"
                await self._board_call(
                    "steer_resolve", ident, "typed" if ok else "refused", ok,
                    "")
                rep["finished"] += 1
            elif verdict == "interrupted":
                self._steer_note_row(row, "interrupted", "")
                await self._steer_surface(row, "interrupted")
                await self._answer_ended_at_start(
                    row, steering.STEER_INTERRUPTED_REFUSAL)
                await self._board_call(
                    "steer_resolve", ident, "interrupted", False,
                    steering.STEER_INTERRUPTED_REFUSAL)
                rep["interrupted"] += 1
            elif verdict == "own":
                # An answer whose keys had begun: listed, and its sender told.
                self._steer_note_row(row, "interrupted", "")
                await self._answer_ended_at_start(
                    row, steering.STEER_INTERRUPTED_REFUSAL)
                await self._board_call(
                    "steer_resolve", ident, "interrupted", False,
                    steering.STEER_INTERRUPTED_REFUSAL)
                rep["interrupted"] += 1
            elif verdict == "not_delivered":
                self._steer_note_row(row, "not_delivered",
                                     steering.RESTART_WHY)
                await self._steer_surface(row, "not_delivered")
                await self._answer_ended_at_start(
                    row, steering.STEER_NOT_DELIVERED_WHY)
                await self._board_call(
                    "steer_resolve", ident, "not_delivered", False,
                    steering.STEER_NOT_DELIVERED_WHY)
                rep["dropped"] += 1
            else:
                replays.append(row)
                # Before the list's first pass: a question whose answer is
                # still going out keeps its number.
                late = (row.get("payload") or {}).get("late")
                if isinstance(late, dict) and late.get("to") == "queue":
                    item = late.get("item")
                    if isinstance(item, dict) and item.get("id"):
                        answering.add(item["id"])
                        self._chief_state().setdefault(
                            "answering_items", {})[item["id"]] = item
        by_lane: dict = {}
        for row in sorted(replays, key=lambda r: float(r["created_at"])):
            by_lane.setdefault(
                self._steer_lane_key(str(row["session_id"])), []).append(row)
        for key, group in by_lane.items():
            lanes.hold_until(
                key, time.monotonic() + steering.STEER_REPLAY_SETTLE_SECONDS)
            for row in group:
                entry = self._steer_entry_of(row)
                entry.replayed = True
                if lanes.submit(key, entry, force=True) is not None:
                    self._answer_watch(entry)
                rep["replayed"] += 1
        logger.info("steering: %d replayed, %d not delivered, %d interrupted, "
                    "%d finished", rep["replayed"], rep["dropped"],
                    rep["interrupted"], rep["finished"])
        return rep

    @staticmethod
    def _steer_entry_of(row: dict) -> steering.Entry:
        """A stored row as the entry it was."""
        payload = dict(row.get("payload") or {})
        late = payload.get("late")
        return steering.Entry(
            kind=str(row["kind"]), session_id=str(row["session_id"]),
            payload=payload, source=str(row.get("source") or "mac"),
            dedupe=str(row.get("dedupe") or ""),
            created_at=float(row["created_at"]),
            id=str(row["id"]), action_id=str(row.get("action_id") or ""),
            recorded=True, from_door=bool(payload.get("from_door")),
            device=str(payload.get("device") or ""),
            late=late if isinstance(late, dict) else None)

    async def _stop_steering(self) -> None:
        """Shutdown: the entry typing now gets a short grace to finish, then
        is cancelled (the next launch calls it interrupted); everything
        queued stays on disk for the next launch's freshness rule."""
        lanes = self.__dict__.get("_steer_lanes")
        if lanes is None:
            return
        try:
            await lanes.stop(steering.STEER_SHUTDOWN_GRACE_SECONDS)
        except Exception:
            logger.warning("steering: stopping the lanes failed", exc_info=True)
        # A Lead's act is memory only: told before the process ends.
        await self._answer_endings_stop()
