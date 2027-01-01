"""Quiet time in the daemon (`docs/quiet-time.md`).

The record is read at start and kept here; the hook handler reads the same
file and does the pausing. This half holds what Dark Army starts by itself,
remembers who is resting, keeps the person's presses, and carries each paused
agent on once the time is over. Everything here runs on the loop except
`_quiet_hold` and `_quiet_words`, which only read.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from pathlib import Path

from . import (branch_merges, decision_delivery, deploys, devices, dispatch,
               fleet_load, paths, quiet_time, review_run, session_io, steering)

logger = logging.getLogger("dark-army.quiet-time")

#: What the hook message loses when it is a pause: a paused question is not on
#: screen, so nobody is asked anything.
_ASKED = ("question", "questions")

DEPLOY_DROPPED = ("A deploy pressed during quiet time was dropped. Press "
                  "Deploy again.")
DEPLOY_STALE = ("A deploy pressed during quiet time is too old to run. Press "
                "Deploy again.")
DEPLOY_UNPAIRED = ("The phone that asked for this deploy is no longer paired, "
                   "so it was not run.")
KEEP_FAILED = "Dark Army could not keep that press. Press it again afterwards"
WRITE_FAILED = "Dark Army could not save that. Try again"


class QuietTimeMixin:
    _quiet_record = None
    #: Replaced on the instance, never mutated while shared.
    _quiet_woken: tuple = ()
    #: Deploy presses waiting for the end: in memory only, never read back.
    _quiet_deploys: tuple = ()
    _quiet_retry_at = 0.0

    # -- the record ----------------------------------------------------------

    def _quiet_load(self) -> None:
        """Read the record at start. A damaged one is removed, once."""
        path = Path(paths.QUIET_TIME_PATH)
        record = quiet_time.read(path)
        if record is None and path.exists():
            logger.warning("the quiet-time record could not be read; "
                           "removing it")
            self._quiet_remove()
            self.track_event("quiet_time_ended", {
                "why": "damaged", "minutes": 0, "paused": 0})
        self._quiet_record = record
        if record is None:
            return
        held = record.get("held")
        held = [h for h in held if isinstance(h, dict)] \
            if isinstance(held, list) else []
        waiting = record.pop("deploy_waiting", None)
        dropped = [h.get("root") for h in held if h.get("verb") == "deploy"]
        dropped += waiting if isinstance(waiting, list) else []
        record["held"] = [h for h in held if h.get("verb") != "deploy"]
        for root in dropped:
            logger.warning("a deploy kept over quiet time was dropped by a "
                           "restart")
            self._deploy_refused(dispatch.normalise_root(str(root or "")),
                                 DEPLOY_DROPPED)
        if dropped:
            self._quiet_save()

    def _quiet_save(self) -> bool:
        if self._quiet_record is None:
            return True
        try:
            paths.atomic_write_json(Path(paths.QUIET_TIME_PATH),
                                    self._quiet_record)
        except OSError:
            logger.warning("the quiet-time record was not written",
                           exc_info=True)
            return False
        return True

    def _quiet_remove(self) -> None:
        """The record and the hook's notes go together."""
        notes = Path(paths.QUIET_SESSIONS_DIR)
        for path in [Path(paths.QUIET_TIME_PATH),
                     *(notes.glob("*") if notes.is_dir() else ())]:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                logger.warning("a quiet-time file was not removed",
                               exc_info=True)

    # -- what is held --------------------------------------------------------

    def _quiet_hold(self) -> str:
        """`""`, `quiet`, or `easing` while paused agents are still being
        woken, at most `EASING_SECONDS`."""
        record = self._quiet_record
        if record is None:
            return ""
        now = time.time()
        if quiet_time.active(record, now):
            return "quiet"
        if not record.get("ended"):
            # Over on the clock, not yet looked at: nothing slips in ahead of
            # the paused agents.
            return ("easing" if now >= record["until"]
                    and self._quiet_paused_ids() else "")
        since = record.get("easing_since")
        if (since
                and now - since < quiet_time.EASING_SECONDS
                and self._quiet_paused_ids()):
            return "easing"
        return ""

    def _quiet_words(self) -> str:
        held = self._quiet_hold()
        if held == "quiet":
            return quiet_time.until_words(self._quiet_record["until"])
        return "Quiet time is ending" if held else ""

    def _quiet_paused_line(self) -> str:
        """A paused row's line."""
        record = self._quiet_record
        if record is not None and quiet_time.active(record, time.time()):
            return "Paused until " + quiet_time.clock(record["until"])
        return "Paused, about to carry on"

    def _quiet_pass(self) -> dict:
        """For a spawn the person asked for themselves: past the last gate.
        Empty otherwise, so an ordinary spawn is the call it always was."""
        return {"quiet_ok": True} if self._quiet_hold() == "quiet" else {}

    def _quiet_keep(self, verb: str, **press) -> str:
        """Remember a person's press that cannot go now; it goes at the end."""
        record = self._quiet_record
        item = {"verb": verb, **press}
        before = list(record.get("held") or ())
        record["held"] = [*(h for h in before if h != item), item]
        if not self._quiet_save():
            record["held"] = before
            return KEEP_FAILED
        return f"{self._quiet_words()} — Dark Army will do it then"

    def _quiet_keep_deploy(self, root: str, pressed=None) -> str:
        """A Deploy waits in memory alone: a file must not be able to publish.
        The record names the folder only so a restart can say it was lost.
        `pressed` is `start_deploy`'s: the Lead that may answer its question."""
        if quiet_time.REPLAYING.get():
            # A new quiet time began under the replay: an earlier one's
            # Deploy is not revived, nor kept without its phone and age.
            self._deploy_refused(root, DEPLOY_DROPPED)
            return DEPLOY_DROPPED
        self._quiet_deploys = (
            *(d for d in self._quiet_deploys if d["root"] != root),
            {"root": root, "at": time.time(),
             "device": quiet_time.PRESSED_BY.get(), "pressed": pressed})
        self._quiet_record["deploy_waiting"] = [
            d["root"] for d in self._quiet_deploys]
        self._quiet_save()
        return f"{self._quiet_words()} — Dark Army will do it then"

    # -- the verbs -----------------------------------------------------------

    async def quiet_time_set(self, op: str, payload: dict) -> tuple:
        """The person's press: `start`, `end` or `extend`. `(ok, detail)`."""
        now = time.time()
        record = self._quiet_record
        live = record is not None and not record.get("ended")
        if op == "start":
            choice = str(payload.get("length") or "")
            window = quiet_time.until_from(
                choice, now, str(payload.get("from") or ""),
                str(payload.get("to") or ""))
            if window is None:
                return False, "Dark Army does not know that quiet time"
            later = window[0] > now + 1
            if self._quiet_read_notes():
                self._persist_sessions()
            held_by = self._quiet_hold()
            if later and (held_by or self._quiet_paused_ids()):
                # A later window would replace the one resting them.
                return False, (
                    "Quiet time is on. End it before setting a later one"
                    if held_by == "quiet" else
                    "Agents are still being woken. Set it once they are all "
                    "carrying on")
            self._quiet_record = {
                "version": 1,
                # Another length for the one that is on is the same quiet
                # time: who holds a pass for it keeps it.
                "id": (held_by == "quiet" and record.get("id")
                       or secrets.token_hex(8)),
                "start": window[0], "until": window[1], "by": "mac",
                "set_at": now, "finishing": [] if later
                else self._quiet_landing_runs(),
                "begun": not later,
                "held": list((record or {}).get("held") or ())}
            if not self._quiet_save():
                self._quiet_record = record
                return False, WRITE_FAILED
            if held_by != "quiet":
                # An earlier quiet time's deploy is not revived by this one.
                for press in self._quiet_deploys:
                    self._deploy_refused(press["root"], DEPLOY_DROPPED)
                self._quiet_deploys = ()
            self.track_event("quiet_time_started", {
                "length": choice, "by": "mac", "later": later})
        elif op == "end" and not live:
            # Whatever the file says, this press leaves none behind.
            if record is None:
                self._quiet_remove()
                if Path(paths.QUIET_TIME_PATH).exists():
                    return False, WRITE_FAILED
                await self._quiet_publish()
            return True, "Quiet time is over"
        elif not live or op not in ("end", "extend"):
            return False, "Quiet time is not on"
        else:
            before = dict(record)
            if op == "extend":
                record["until"] = min(record["until"] + 3600,
                                      now + quiet_time.MAX_SECONDS)
            else:
                planned = record["start"] > now
                record["until"] = now
                if planned:
                    record["start"] = now
            if not self._quiet_save():
                if op == "end":
                    # A record that cannot be rewritten is removed instead.
                    try:
                        Path(paths.QUIET_TIME_PATH).unlink(missing_ok=True)
                    except OSError:
                        record.update(before)
                        return False, WRITE_FAILED
                else:
                    record.update(before)
                    return False, WRITE_FAILED
        logger.info("quiet time: %s", op)
        if op == "end":
            await self._quiet_tick(now, why="ended_early")
        await self._quiet_publish()
        return True, self._quiet_words() or "Quiet time is over"

    def _quiet_landing_runs(self) -> list:
        """The deploy and branch-merge runs under way: those finish."""
        return [str(r.get("id") or "")
                for r in list(getattr(self, "_review_runs", None) or ())
                if r.get("mode") in (deploys.MODE, branch_merges.MODE)
                and r.get("state") in review_run.LIVE_STATES]

    async def _quiet_publish(self) -> None:
        try:
            await self._publish_board()
            self._schedule_agents_push()
        except Exception:
            logger.debug("quiet time was not published", exc_info=True)

    # -- the paused sessions -------------------------------------------------

    def _quiet_paused_ids(self) -> list:
        return [sid for sid, s in list(self._session_states.items())
                if s.get("quiet_paused_at")]

    def _quiet_resting(self, sid) -> bool:
        """A paused session, while quiet time or its end still holds."""
        entry = (getattr(self, "_session_states", None) or {}).get(sid) or {}
        return bool(entry.get("quiet_paused_at") and self._quiet_hold())

    def _quiet_may_rest(self, session_id, msg: dict) -> bool:
        """Only a session with its own origin stamp rests, never the Chief
        Agent: a message's word alone marks nobody."""
        entry = self._session_states.get(session_id) or {}
        return bool(entry.get("origin") or msg.get("origin")) \
            and not self._is_chief_session(session_id)

    def _quiet_heard(self, msg: dict) -> dict:
        """A hook message before anything reads it: a paused question is no
        question."""
        if msg.get("quiet_paused") is not True or not self._quiet_may_rest(
                msg.get("session_id"), msg):
            return msg
        return dict({k: v for k, v in msg.items() if k not in _ASKED},
                    tool_name="")

    def _quiet_note(self, session_id: str, msg: dict) -> bool:
        """Mark the session paused, or forget the mark once it moves on.
        True when the mark changed."""
        entry = self._session_states.get(session_id)
        if entry is None:
            return False
        if msg.get("quiet_paused") is True \
                and self._quiet_may_rest(session_id, msg):
            # A paused helper counts as ended.
            if msg.get("agent_id"):
                entry.get("subagents", set()).discard(msg["agent_id"])
            self._quiet_forget_note(session_id)
            if msg.get("agent_id") and self._question_open(session_id):
                # Its own thread still asks the person: that stays under
                # Needs you, and its next step after the answer rests.
                return True
            entry["quiet_paused_at"] = time.time()
            entry.pop("quiet_tries", None)
            return True
        moved = (msg.get("event") == "session_start"
                 # A background result or another session's message is not
                 # the work going on: the agent is still owed its carry-on.
                 or (msg.get("hook") == "UserPromptSubmit"
                     and not (msg.get("machine_prompt")
                              or msg.get("peer_prompt")))
                 or (msg.get("event") == "tool_use"
                     and not msg.get("agent_id")))
        if moved and entry.pop("quiet_paused_at", None):
            entry.pop("quiet_tries", None)
            return True
        return False

    def _quiet_forget_note(self, session_id: str) -> None:
        name = quiet_time.note_name(session_id)
        try:
            (Path(paths.QUIET_SESSIONS_DIR) / f"{name}.json").unlink()
        except OSError:
            pass

    def _quiet_read_notes(self) -> bool:
        """The hook's notes for pauses no message reached this daemon about."""
        folder = Path(paths.QUIET_SESSIONS_DIR)
        if not folder.is_dir():
            return False
        found = False
        for path in folder.glob("*.json"):
            try:
                note = json.loads(path.read_text(encoding="utf-8"))
                sid, at = str(note["session_id"]), float(note["at"])
                of = str(note["quiet_id"])
            except (OSError, ValueError, KeyError, TypeError):
                sid, at, of = "", 0.0, ""
            record = self._quiet_record
            if record is None or not of or of != record.get("id"):
                # Another quiet time's note, or no note at all.
                try:
                    path.unlink()
                except OSError:
                    pass
                continue
            entry = self._session_states.get(sid)
            if entry is None or not self._quiet_may_rest(sid, {}):
                continue
            entry["quiet_paused_at"] = at or time.time()
            found = True
            self._quiet_forget_note(sid)
        return found

    # -- the clock -----------------------------------------------------------

    async def _quiet_tick(self, now: float = 0.0, why: str = "time") -> None:
        """Notice the start and the end, and wake what is paused. Asked by the
        agents push and the staleness sweep; reads the clock each time."""
        if self.__dict__.get("_quiet_looking"):
            return    # one look at a time: two would wake twice
        self._quiet_looking = True
        try:
            await self._quiet_look(now or time.time(), why)
        except Exception:
            logger.warning("the quiet-time check failed", exc_info=True)
        finally:
            self._quiet_looking = False

    async def _quiet_look(self, now: float, why: str) -> None:
        await self._quiet_uncount(now)
        # The waiting merges' clock too, also while no window is open.
        self._standing_hold_sync()
        if self._quiet_read_notes():
            self._persist_sessions()
        record = self._quiet_record
        if quiet_time.active(record, now):
            if not record.get("begun"):
                record.update(begun=True,
                              finishing=self._quiet_landing_runs())
                self._quiet_save()
                await self._quiet_publish()
            return
        paused = self._quiet_paused_ids()
        if record is None:
            if not paused:
                return
            record = self._quiet_record = {
                "version": 1, "id": "", "start": now, "until": now}
        elif (not record.get("ended")
              and now < record["start"] < record["until"]
              and record["until"] - now <= quiet_time.MAX_SECONDS):
            return    # planned
        if not record.get("ended"):
            record.update(ended=True, easing_since=now)
            self._quiet_save()
            self.track_event("quiet_time_ended", {
                "why": why, "paused": len(paused),
                "minutes": int(max(0.0, min(now, record["until"])
                                   - record["start"]) // 60)})
            await self._quiet_publish()
        if paused:
            await self._quiet_wake(now, paused)
        if self._quiet_hold():
            return
        # One still paused after the easing (an open prompt, a busy Mac) is
        # tried on, and holds up nobody's kept press.
        paused = self._quiet_paused_ids()
        if not paused and (record.get("woken") or record.get("unreached")):
            self.track_event("quiet_time_resumed", {
                "resumed": int(record.pop("woken", 0) or 0),
                "unreachable": int(record.pop("unreached", 0) or 0),
                "minutes": int(max(0.0, now - record["easing_since"]) // 60)})
            self._quiet_save()
        if record.get("held") or self._quiet_deploys:
            if now < self._quiet_retry_at:
                return
            await self._quiet_replay(record, now)
            if record.get("held") or self._quiet_deploys:
                # Refused for a passing reason: asked again on a later look.
                self._quiet_retry_at = now + dispatch.DISPATCH_COOLDOWN
                return
        if paused or self._quiet_record is not record:
            return    # one to wake yet, or a new quiet time was set meanwhile
        self._quiet_record = None
        self._quiet_remove()
        await self._quiet_publish()

    async def _quiet_replay(self, record: dict, now: float) -> None:
        """Run the kept presses. Each leaves the record only once it has gone
        or been refused for good, so a restart between loses none."""
        if self._board is None:
            return    # not open yet: a press now would be refused for good
        late = now - record["easing_since"] > quiet_time.REPLAY_SECONDS
        for press in list(record.get("held") or ()):
            if self._quiet_record is not record:
                return
            ok, detail = await self._quiet_press(press)
            if not ok and not late and self._quiet_passing(detail):
                continue
            if not ok:
                logger.warning("a press kept over quiet time did not go "
                               "(%s): %s", press.get("verb"), detail)
            record["held"] = [h for h in record["held"] if h != press]
            self._quiet_save()
        for press in self._quiet_deploys:
            if self._quiet_record is not record:
                return
            ok, detail = False, ""
            if now - press["at"] > quiet_time.MAX_SECONDS:
                detail = DEPLOY_STALE
            elif press["device"] and not devices.is_paired(press["device"]):
                detail = DEPLOY_UNPAIRED
            else:
                replaying = quiet_time.REPLAYING.set(True)
                try:
                    ok, detail = await self._quiet_press(
                        {"verb": "deploy", "root": press["root"],
                         "pressed": press.get("pressed")})
                finally:
                    quiet_time.REPLAYING.reset(replaying)
                if not ok and not late and self._quiet_passing(detail):
                    continue
            if not ok:
                logger.warning("a deploy kept over quiet time did not go: %s",
                               detail)
                self._deploy_refused(press["root"], detail)
            self._quiet_deploys = tuple(
                d for d in self._quiet_deploys if d is not press)
            record["deploy_waiting"] = [d["root"] for d in self._quiet_deploys]
            self._quiet_save()

    @staticmethod
    def _quiet_passing(detail) -> bool:
        words = str(detail).split(": ")
        # A batch Refine names the card ahead of the reason.
        return any(dispatch.is_transient(": ".join(words[i:]))
                   for i in range(len(words))) \
            or str(detail) == "a helper is already looking at this card"

    async def _quiet_press(self, press: dict) -> tuple:
        try:
            verb = press.get("verb")
            if verb == "refine":
                return await self.refine_card(press["card"])
            if verb == "refine_cards":
                return await self.refine_cards(press["cards"])
            if verb == "consult":
                return await self.ask_card(press["card"], press["text"])
            if verb == "deploy":
                return await self.start_deploy(
                    press["root"], pressed=press.get("pressed"))
            return False, "Dark Army does not know that press"
        except Exception:
            logger.warning("a press kept over quiet time failed",
                           exc_info=True)
            return False, "it failed"

    async def _quiet_uncount(self, now: float) -> None:
        """Quiet time is nobody's work: move a fast track's and a fix's start
        forward by what has passed of it, so neither limit counts it."""
        record = self._quiet_record
        if record is None:
            return
        start = float(record.get("counted_to") or record["start"])
        end = now if self._quiet_hold() else min(now, record["until"])
        if end - start <= 0 or (end - start < 30 and self._quiet_hold()):
            return    # half a minute at a time while quiet: these are writes
        record["counted_to"] = end
        changed = False

        def moved(began: float) -> float:
            return began + max(0.0, end - max(start, began))

        # A hand-off waiting for a Lead tab ages by none of it either, so a
        # restart or a sleep does not hand it back to the Chief Agent. Moved
        # before anything is awaited: a second caller finds it done.
        state = self._chief_state()
        lined = [e for line in (state.get("queued") or {}).values()
                 for e in line]
        lined += list((state.get("pending_meta") or {}).values())
        lined = [e for e in lined if e.get("at")]
        for entry in lined:
            entry["at"] = moved(float(entry["at"]))
        if lined:
            changed = True
            self._chief_save_lines()
        for rec in list(self._fast_all().values()):
            if rec.get("stage") == "working" and rec.get("working_since"):
                changed = True
                await self._fast_put(dict(
                    rec, working_since=moved(rec["working_since"])))
        for rec in list(self._factory_state()["fixes"].values()):
            if rec["stage"] == "working":
                changed = True
                await self._fix_put(dict(rec, since=moved(rec["since"])))
        if changed:
            self._quiet_save()

    async def _quiet_wake(self, now: float, paused: list) -> None:
        """Two agents each `WAKE_GAP_SECONDS`, in board order, while the Mac
        has room."""
        recent = tuple(t for t in self._quiet_woken
                       if now - t < quiet_time.WAKE_GAP_SECONDS)
        room = quiet_time.WAKE_AT_ONCE - len(recent)
        self._quiet_woken = recent
        if room <= 0:
            return
        ceiling = int(getattr(self, "board_load_ceiling", 0) or 0)
        if ceiling and fleet_load.over_ceiling(
                self.fleet_load_snapshot(), ceiling) and len(paused) < len(
                    self._session_states):
            return
        cards = (await self._board_call("cards") or []) \
            if self._board is not None else []
        order = {str(c.get("session_id") or ""): n
                 for n, c in enumerate(cards) if c.get("session_id")}
        answered = {str(c.get("session_id") or "") for c in cards
                    if decision_delivery.waiting(c)}
        sending = self.__dict__.setdefault("_quiet_sending", set())
        prompts = self._prompts_by_session()
        for sid in sorted(paused, key=lambda s: (
                order.get(s, len(order)),
                self._session_states.get(s, {}).get("quiet_paused_at", 0))):
            if room <= 0:
                return
            entry = self._session_states.get(sid)
            if entry is None or sid in sending or sid in prompts \
                    or self._question_open(sid):
                continue
            if not self._quiet_may_rest(sid, {}):
                entry.pop("quiet_paused_at", None)
                continue
            room -= 1
            self._quiet_woken = (*self._quiet_woken, now)
            if sid in answered:
                # The kept answer carries it on instead of the line.
                self._quiet_woke(sid, True)
                continue
            future = self._steer_nowait(
                "quiet_resume", sid,
                lambda sid=sid: self._quiet_resume_now(sid))
            if future is None:
                self._quiet_woke(sid, False)
                continue
            sending.add(sid)
            future.add_done_callback(
                lambda fut, sid=sid: self._quiet_sent(sid, fut))

    def _quiet_sent(self, sid: str, future) -> None:
        self.__dict__.get("_quiet_sending", set()).discard(sid)
        landed = (not future.cancelled() and future.exception() is None
                  and bool(future.result()[0]))
        self._quiet_woke(sid, landed)

    def _quiet_woke(self, sid: str, landed: bool) -> None:
        entry = self._session_states.get(sid)
        if entry is None:
            return
        record = self._quiet_record
        if not landed:
            entry["quiet_tries"] = int(entry.get("quiet_tries") or 0) + 1
            if entry["quiet_tries"] < quiet_time.WAKE_TRIES:
                return
        entry.pop("quiet_paused_at", None)
        entry.pop("quiet_tries", None)
        if record is not None:
            key = "woken" if landed else "unreached"
            record[key] = int(record.get(key) or 0) + 1
        if not landed:
            self._quiet_ask_person(sid)
        self._persist_sessions()
        asyncio.ensure_future(self._quiet_publish())

    def _quiet_ask_person(self, sid: str) -> None:
        self._session_states[sid]["state"] = "waiting"
        self._raise_card(sid, {"event": "add", "hook": "Notification",
                               "session_id": sid,
                               "message": quiet_time.UNREACHED_LINE})
        if self._observers:
            self._notify_observers("on_notification_change",
                                   self._notification_snapshot())

    async def _quiet_resume_now(self, sid: str) -> tuple:
        """One session's carry-on line, in its steering lane at its turn: the
        `continue` after a usage limit, asked the same questions again."""
        from .daemon import INPUT_LINE_CLEAR, TERMINAL_DRAFT_REFUSAL

        entry = self._session_states.get(sid)
        if entry is None or not entry.get("quiet_paused_at") \
                or not self._quiet_may_rest(sid, {}):
            return True, "it has moved on"
        if self._quiet_hold() == "quiet":
            return False, "quiet again"
        if sid in self._prompts_by_session():
            return False, "a permission prompt owns the input line"
        if self._question_open(sid):
            return False, "a question owns the input line"
        pid = (entry.get("pid") or self._ensure_session_pid(sid, entry)
               or self._roster_pid(sid))
        if not await self._input_line_ready(sid):
            return False, TERMINAL_DRAFT_REFUSAL
        result, intent = None, ""
        if pid:
            intent = await self._journal_intent(
                await self._journal_begin("quiet_resume", sid),
                "quiet_resume", sid, "type", {"session_id": sid})
            self._lead_own_typed(sid)
            with steering.composing():
                result = await session_io.send_text(
                    pid, "", INPUT_LINE_CLEAR + quiet_time.CARRY_ON)
        ok = bool(result and result.get("sent"))
        if not ok:
            self._lead_own_untyped(sid)
        await self._journal_result(intent, "sent" if ok else "not_landed")
        return ok, "" if ok else "did not land"

    # -- the snapshot --------------------------------------------------------

    def quiet_time_view(self, now: float = 0.0) -> dict:
        """`board["quiet_time"]`: the state and every word, composed here."""
        now = now or time.time()
        record = self._quiet_record
        paused = len(self._quiet_paused_ids())
        view = {"state": "off", "line": "", "detail": "", "start": 0.0,
                "until": 0.0, "paused": paused, "finishing": 0}
        if record is None:
            return view
        view.update(start=record["start"], until=record["until"])
        if quiet_time.active(record, now):
            finishing = self._quiet_finishing(record)
            view.update(state="on", finishing=finishing,
                        line=quiet_time.until_words(record["until"]))
            parts = [f"{paused} agent is resting" if paused == 1
                     else f"{paused} agents are resting"]
            if finishing:
                parts.append(f"{finishing} still finishing")
            view["detail"] = " · ".join(parts)
        elif not record.get("ended") and now < record["start"]:
            view.update(state="planned", line="Quiet from {} to {}".format(
                quiet_time.clock(record["start"]),
                quiet_time.clock(record["until"])))
        elif paused:
            view.update(state="easing", line="Quiet time is over",
                        detail=f"Waking {paused} "
                        + ("agent" if paused == 1 else "agents"))
        return view

    def _quiet_finishing(self, record: dict) -> int:
        """Landings and the landing runs under way, and the other assistants'
        turns, which cannot be paused."""
        runs = set(record.get("finishing") or ())
        live = runs & set(self._quiet_landing_runs())
        others = sum(
            1 for book in (getattr(self, "_codex_records", None),
                           getattr(self, "_grok_records", None))
            for rec in list((book or {}).values())
            if getattr(rec, "activity", "") == "working")
        return len(live) + len(getattr(self, "_merging", None) or {}) + others
