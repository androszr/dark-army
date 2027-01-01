"""A new job starts a Lead in a fresh conversation, and a Lead with nothing
left closes: the daemon half (`docs/chief-agent.md`, *A new job starts
afresh*; the rules are `lead_fresh.py`).

Part of the seventh acting place, not an eighth: it runs inside the Chief
Agent's hand-offs and his briefing pass, on the daemon loop. The records live
in his state (`leads`, `rested`) and are saved with his waiting lines in
`chief-lines.json`. The `/clear` and the close are the ordinary
`wrap_up_session` and `close_mission_tab`, each asked again through `still`
at the moment it fires.
"""

from __future__ import annotations

import asyncio
import logging
import time

from . import chief, identity, lead_fresh, lead_permission, session_io, steering
from .board import LIVE_RUN_STATES

logger = logging.getLogger("dark-army.chief")

#: The tools by which a session sets itself a timer.
TIMER_TOOLS = ("CronCreate", "ScheduleWakeup")
#: How long a pressed rebuild or deploy may count as this tab's.
PRESS_SECONDS = 3600
#: Sessions whose last look is remembered.
MAX_LOOKED = 64


class LeadFreshMixin:
    """Mixed into `BobDaemon` beside `ChiefMixin`."""

    # --- the records -------------------------------------------------------

    def _lead_record(self, tab: str, sid: str = "") -> dict:
        """`tab`'s record, started over for another terminal, and its times
        reset when it wears another conversation (`sid`). What was typed
        after Dark Army's own `/clear` stays."""
        state = self._chief_state()
        leads = state.setdefault("leads", {})
        handle = self._delegate_tab_handle(tab)
        rec = leads.get(tab)
        if (rec and handle and rec["terminal"]
                and rec["terminal"] != handle):
            rec = None
        if rec is None:
            rec = leads[tab] = lead_fresh.new_record(handle)
            # The first run after an update: a tab that already looks after a
            # card was handed it.
            taken = [float(r.get("at") or 0) for r in
                     state.setdefault("coordinating", {}).values()
                     if r.get("tab") == tab
                     and (not handle or not r.get("terminal")
                          or r["terminal"] == handle)]
            if taken:
                rec["handed_at"] = max(taken)
        if sid and rec["conv"] != sid:
            if rec["conv"]:
                keep = (rec["typed_at"]
                        if rec["typed_at"] > rec["fresh_at"] else 0.0)
                rec.update(handed_at=0.0, typed_at=keep, timer_at=0.0,
                           note="", note_conv="", pressed_at=0.0,
                           fresh_at=time.time())
            rec["conv"] = sid
        return rec

    def _lead_tab_by(self, session_id: str = "", handle: str = "") -> tuple:
        """`(tab, session_id)` of the open Lead tab on Claude this session or
        terminal is, else `("", "")`. Reads the records only: it runs per
        keystroke."""
        for tab, entry, _term, sid in self._open_lead_tabs():
            if (entry.get("chief") or entry.get("support")
                    or entry.get("delivery") or entry.get("scout")
                    or entry.get("local_model") or entry.get("router_model")):
                continue
            if ((handle and str(entry.get("handle") or "") == handle)
                    or (session_id and sid == session_id)):
                return tab, sid
        return "", ""

    def note_person_typed(self, session_id: str = "", data="",
                          handle: str = "") -> None:
        """The person's own keys or message reached a Lead tab: the tab is
        theirs until the Lead is handed another job. Never raises."""
        try:
            self._delivery_keys(session_id, data, handle)
            if not lead_fresh.is_person_typing(data):
                return
            self._note_typed(session_id, handle)
            self._lead_person_entered(session_id, data, handle)
            tab, sid = self._lead_tab_by(session_id, handle)
            if not tab:
                return
            rec = self._lead_record(tab, sid)
            turned = not rec["typed_at"] > rec["handed_at"]
            rec["typed_at"] = time.time()
            if turned:
                self._chief_save_lines()
        except Exception:
            logger.debug("could not note the person's words", exc_info=True)

    def _lead_timer_set(self, session_id: str) -> None:
        tab, sid = self._lead_tab_by(session_id)
        if tab:
            self._lead_record(tab, sid)["timer_at"] = time.time()
            self._chief_save_lines()

    def _lead_pressed(self, session_id: str) -> None:
        """A Lead pressed a rebuild or a deploy."""
        tab, sid = self._lead_tab_by(session_id)
        if tab:
            self._lead_record(tab, sid)["pressed_at"] = time.time()
            self._chief_save_lines()

    def _lead_note_look(self, session_id: str) -> None:
        looked = self.__dict__.setdefault("_looked", {})
        looked[session_id] = time.time()
        while len(looked) > MAX_LOOKED:
            looked.pop(min(looked, key=looked.get), None)

    def lead_watch(self, handle: str, by: int) -> None:
        """A live stream from the phone attached (`by` 1) or gone (-1): while one
        is held, somebody is looking at that tab."""
        watched = self.__dict__.setdefault("_watched", {})
        left = watched.get(handle, 0) + by
        if left > 0:
            watched[handle] = left
            return
        watched.pop(handle, None)
        _tab, sid = self._lead_tab_by(handle=handle)
        if sid:
            self._lead_note_look(sid)          # the last look was just now

    # --- the facts ---------------------------------------------------------

    def _lead_person(self, tab: str, sid: str) -> bool:
        """The person's tab: they spoke there since its last job, or Dark
        Army never handed it any."""
        rec = self._lead_record(tab, sid)
        return not rec["handed_at"] or rec["typed_at"] > rec["handed_at"]

    def _lead_asking(self, sid: str) -> bool:
        """It has an open question of its own, or may have a dialog up."""
        if (self._unheard_shown(sid)
                or (self.__dict__.get("_questions") or {}).get(sid)
                or (self.__dict__.get("_pending_questions") or {}).get(sid)):
            return True
        return any(a.get("session_id") == sid and a.get("source") == "delegate"
                   for a in self._chief_state().get("open_asks") or [])

    def _lead_coordinated(self, tab: str) -> dict:
        """`{card id: record}` this tab, on the terminal it has now, looks
        after."""
        handle = self._delegate_tab_handle(tab)
        return {cid: r for cid, r in
                self._chief_state().setdefault("coordinating", {}).items()
                if r.get("tab") == tab
                and (not handle or not r.get("terminal")
                     or r["terminal"] == handle)}

    def _coordination_holds(self, tab: str) -> bool:
        """Whether a card this tab looks after needs it right now: unknown to
        the board, an unanswered question, or its session waiting on a person
        or on a dialog. Every other card is quiet. A question routed to the
        tab (`lead_route.py`) needs it too, whoever looks after the card."""
        if self._lead_routes_with(tab):
            return True
        cards = {str(c.get("id")): c for c in self._board_cards()}
        waiting = None
        for cid, rec in self._lead_coordinated(tab).items():
            card = cards.get(cid)
            if card is None:
                return True
            if (str(card.get("decision_question") or "")
                    and not str(card.get("decision_answer") or "")):
                return True
            sid = str(card.get("session_id") or "")
            if not sid:
                continue
            if waiting is None:
                waiting = chief.waiting_marks(
                    getattr(self, "_agents_snapshot_cache", None) or {})
            if (sid in waiting or sid in self._prompts_by_session()
                    or (self.__dict__.get("_questions") or {}).get(sid)
                    or (self.__dict__.get("_pending_questions") or {}).get(sid)):
                return True
        return False

    def _lead_cards(self, tab: str) -> list:
        """`[(title, short id, where it stands)]` for the cards this tab holds
        or looks after. One that is finished, and whose finish it has been
        told, is not among them."""
        cards = {str(c.get("id")): c for c in self._board_cards()}
        coord = self._lead_coordinated(tab)
        handle = self._delegate_tab_handle(tab)
        ids = list(coord)
        ids += [cid for cid, g in self._grants().items()
                if g["tab"] == tab and g["terminal"] == handle
                and g["state"] == lead_permission.HELD and cid not in coord]
        out = []
        for cid in ids:
            card = cards.get(cid)
            if (card is not None and self._card_finished(card)
                    and coord.get(cid, {}).get("column", "done") == "done"):
                continue
            card = card or {}
            column = str(card.get("column_name") or "")
            where = chief._COLUMN_WORDS.get(column, column or "not on the board")
            if (str(card.get("decision_question") or "")
                    and not str(card.get("decision_answer") or "")):
                where += ", waiting on an answer"
            elif str(card.get("queue_state") or "") == "queued":
                where += ", queued"
            elif str(card.get("link_state") or "") in LIVE_RUN_STATES:
                where += ", running"
            out.append((str(card.get("title") or "a card"), cid[:8], where))
        return out

    def _lead_restarting(self, rec: dict, now: float) -> bool:
        """A rebuild or deploy this tab pressed is still under way."""
        pressed = float(rec.get("pressed_at") or 0)
        if not pressed or now - pressed > PRESS_SECONDS:
            return False
        rebuild = self.rebuild_snapshot()
        if rebuild.get("rebuilding") or rebuild.get("restarting"):
            return True
        from .review_run import LIVE_STATES
        return any(run.get("state") in LIVE_STATES
                   and float(run.get("started_at") or 0) >= pressed - 5
                   for run in self._deploy_runs_by_root().values())

    def _lead_moving(self, sid: str) -> bool:
        policy = self.__dict__.get("_account_handoff")
        return bool(policy is not None and policy.owns(sid))

    def _lead_facts(self, tab: str, sid: str) -> dict:
        """What `lead_fresh.block` reads."""
        rec = self._lead_record(tab, sid)
        return {
            "person": self._lead_person(tab, sid),
            "question": self._lead_asking(sid),
            "card": self._coordination_holds(tab),
            "watch": self._delegate_parked(sid),
            "restart": self._lead_restarting(rec, time.time()),
            "moving": self._lead_moving(sid),
        }

    def _lead_block(self, tab: str, sid: str) -> str:
        return lead_fresh.block(self._lead_facts(tab, sid))

    # --- typing a line of Dark Army's own ----------------------------------

    async def _lead_line(self, sid: str, text: str) -> bool:
        """One fixed line into a Lead tab, which is not the person typing."""
        if self._quiet_hold():
            # As a draft refuses it, so the caller keeps the line.
            self.__dict__.setdefault("_lead_line_refused", {})[sid] = \
                session_io.PTY_DRAFT_REFUSAL
            return False
        state = self._chief_state()
        submits = int((self.__dict__.get("_prompt_submits") or {}).get(sid, 0))
        handed = state.setdefault("handed", {})
        # A mark made here already allows this line's own prompt; one that
        # was there has spent that allowance on the hand-off.
        had = sid in handed
        handed.setdefault(sid, {"text": "", "submits": submits,
                                "peers": self._peers(sid)})
        sending = state.setdefault("sending", set())
        sending.add(sid)
        refused = self.__dict__.setdefault("_lead_line_refused", {})
        refused.pop(sid, None)
        try:
            with steering.composing():
                ok, detail = await self.reply_to_session(sid, text)
            if not ok:
                refused[sid] = detail
            if ok:
                mark = handed.get(sid)
                if had and mark and mark.get("submits") is not None:
                    mark["submits"] += 1
            else:
                logger.info("a Lead line was not typed (%s)", detail)
        finally:
            sending.discard(sid)
        return bool(ok)

    def _lead_line_held(self, sid: str) -> bool:
        """The last `_lead_line` there was refused for a person's draft: its
        own answer, not a second look at a box that may have emptied since."""
        return (self.__dict__.get("_lead_line_refused", {}).get(sid)
                == session_io.PTY_DRAFT_REFUSAL)

    # --- the fresh start ---------------------------------------------------

    def _lead_job(self, how: str, why: str, named: bool, tab: str,
                  since: float = 0.0) -> dict:
        """What `lead_job_started` is told about one job."""
        return {"how": how, "why": why, "named": bool(named),
                "cards": len(self._lead_cards(tab)),
                "since": since or time.time()}

    def _lead_job_typed(self, job: dict) -> None:
        try:
            self.track_event("lead_job_started", {
                "how": job["how"], "why": job["why"], "named": job["named"],
                "cards": job["cards"], "waited_minutes": int(
                    max(0.0, time.time() - job["since"]) // 60)})
        except Exception:
            logger.debug("could not count a Lead job", exc_info=True)

    async def _lead_job_send(self, session_id: str, tab: str, sid: str,
                             line: list, item: dict, label: str,
                             job: dict) -> None:
        """Type a waiting job into the conversation the tab has now."""
        state = self._chief_state()
        stamp = self._permission_stamp(tab)
        line.remove(item)
        state.setdefault("holds", {}).pop(tab, None)
        self._chief_save_lines()
        taking = state.setdefault("taking", set())
        taking.add(tab)
        try:
            ok, reason = await self._delegate_send(
                session_id, sid, "mission", item["text"], label,
                kind="handoff", cards=item.get("cards"), job=job)
        finally:
            taking.discard(tab)
        where = chief.who_of("mission", label)
        refused_by_window = reason == session_io.PTY_WINDOW_REFUSAL
        if not ok and (refused_by_window
                       or reason == session_io.PTY_DRAFT_REFUSAL):
            # Nothing was typed: the job goes back to the front of the line,
            # behind a replacing hand-off that arrived meanwhile.
            self._permission_restamp(item, tab, stamp)
            item["window_tried"] = refused_by_window
            line.insert(1 if line and line[0].get("now") else 0, item)
            self._chief_note_hold(
                tab, "window" if refused_by_window else "draft")
            self._chief_save_lines()
            return
        if job["how"] == "kept":
            # The conversation goes on, so a note about it is already old.
            self._lead_record(tab, sid).update(note="", note_conv="")
        if not ok:
            self._chief_note(f"\u26a0 {where} did not get a waiting hand-off "
                             f"({reason}); hand it over again.")
        elif job["why"] in lead_fresh.WHY_WORDS:
            self._chief_note(
                f"\u21c4 {where} took your new job into its old conversation, "
                f"because {lead_fresh.WHY_WORDS[job['why']]}.")

    async def _lead_fresh_step(self, session_id: str, tab: str, sid: str,
                               line: list, item: dict, label: str) -> None:
        """The head of `tab`'s line is a new job and the tab can take words:
        wait, keep the old conversation, or note, clear, hand over and type.
        Returns with `item` still at the head while it waits."""
        now = time.time()
        since = float(item.get("at") or now)
        named = item.get("tied", True)

        async def send(how: str, why: str) -> None:
            await self._lead_job_send(
                session_id, tab, sid, line, item, label,
                self._lead_job(how, why, named, tab, since))

        if not self._delegate_has_history(sid):
            if item.get("handover"):
                # A restart fell between the `/clear` and the hand-over.
                line.remove(item)
                self._chief_state().setdefault("holds", {}).pop(tab, None)
                self._delegate_later(
                    session_id, "mission", tab, "", item["text"], fresh=False,
                    cards=item.get("cards"), handover=item["handover"],
                    job=self._lead_job("fresh", "none", named, tab, since))
                return
            await send("fresh", "none")
            return
        item.setdefault("ready_at", now)
        why = self._lead_block(tab, sid)
        if why in lead_fresh.STANDING:
            await send("kept", why)
            return
        if why:
            if now - item["ready_at"] < chief.FRESH_WAIT_SECONDS:
                self._chief_note_hold(tab, "fresh")
                return
            await send("kept", why)
            return
        cards = self._lead_cards(tab)
        row = self._chief_row(sid)[0] or {}
        words = str(row.get("last_text") or "")
        note = words
        rec = self._lead_record(tab, sid)
        answered = False
        if cards:
            if rec["note_conv"] == sid and rec["note"]:
                note = rec["note"]
            elif not item.get("noted_at"):
                item.update(noted_at=now, note_before=words)
                self._chief_note_hold(tab, "note")
                if await self._lead_line(sid, lead_fresh.NOTE_ASK):
                    return
                if self._lead_line_held(sid):
                    item.pop("noted_at", None)
                    item.pop("note_before", None)
                    return                    # asked again once it is empty
                if not line or line[0] is not item:
                    return                    # taken back meanwhile
                note = words
            elif words and words != item.get("note_before"):
                answered = True
            elif now - item["noted_at"] >= chief.NOTE_WAIT_SECONDS:
                note = str(item.get("note_before") or "")
            else:
                self._chief_note_hold(tab, "note")
                return
            if chief.asks(note):
                # Asked of the whole answer: the question is at its end.
                await send("kept", "question")
                return
            if answered:
                note = note[:lead_fresh.NOTE_CHARS]
                rec.update(note=note, note_conv=sid)
                self._chief_save_lines()
        await self._lead_clear(session_id, tab, sid, line, item, label,
                               lead_fresh.handover_text(cards, note),
                               bool(cards), since)

    async def _lead_clear(self, session_id: str, tab: str, sid: str,
                          line: list, item: dict, label: str, handover: str,
                          noted: bool, since: float) -> None:
        state = self._chief_state()
        named = item.get("tied", True)
        why = self._lead_block(tab, sid)          # asked again, right before
        if why:
            return                                # the next tick decides
        job = self._lead_job("noted" if noted else "cleared", "none", named,
                             tab, since)
        taking = state.setdefault("taking", set())
        clearing = state.setdefault("clearing", set())
        taking.add(tab)
        clearing.add(tab)
        try:
            for other in line:
                if other is not item:
                    other["conv"] = ""             # it follows the successor
            line.remove(item)
            state.setdefault("holds", {}).pop(tab, None)
            # No delivery task yet: `clearing` marks it as one a replacing
            # hand-off swaps in place.
            state.setdefault("pending_meta", {})[tab] = {
                "text": item["text"], "old_sid": sid, "fresh": False,
                "rerouted": False, "typing": False, "clearing": True,
                "cards": item.get("cards"), "target": "mission",
                "label": label, "at": since, "tied": named,
                "handover": handover}
            self._chief_save_lines()
            try:
                ok, detail = await self.wrap_up_session(
                    sid, still=lambda: not self._lead_block(tab, sid))
            except Exception:
                # Never an entry with no delivery behind it: the job goes
                # back to the front of the line.
                held = state["pending_meta"].pop(tab, None) or {}
                item.update(text=held.get("text", item["text"]),
                            cards=held.get("cards", item.get("cards")))
                for other in line:
                    other["conv"] = other.get("conv") or sid
                line.insert(0, item)
                self._chief_save_lines()
                raise
            # Read again: a take-back, the switch or a replacing hand-off may
            # have landed while the `/clear` was typed.
            held = state["pending_meta"].get(tab) or {}
            item["text"] = held.get("text", item["text"])
            item["cards"] = held.get("cards", item.get("cards"))
            handover = held.get("handover", handover)
            replaced = held.get("replaced") or ()
            if ok:
                rec = self._lead_record(tab, sid)
                rec.update(fresh_at=time.time(), note="", note_conv="")
                self._delegate_later(
                    session_id, "mission", tab, sid, item["text"],
                    fresh=False, cards=item.get("cards"), handover=handover,
                    job=job, replaced=replaced)
                return
            logger.info("a Lead could not be cleared (%s)", detail)
            state["pending_meta"].pop(tab, None)
            if replaced:
                self._chief_replaced(replaced[0], "idle", replaced[1])
            for other in line:
                other["conv"] = other.get("conv") or sid
            line.insert(0, item)
            if detail == session_io.PTY_DRAFT_REFUSAL or (
                    self._lead_block(tab, sid) in lead_fresh.PASSING
                    and time.time() - item.get("ready_at", 0.0)
                    < chief.FRESH_WAIT_SECONDS):
                self._chief_save_lines()
                return                        # it passes: the next tick asks
        finally:
            taking.discard(tab)
            clearing.discard(tab)
        await self._lead_job_send(
            session_id, tab, sid, line, item, label,
            self._lead_job("kept", self._lead_block(tab, sid)
                           or "clear_failed", named, tab, since))

    # --- a Lead with nothing left ------------------------------------------

    def _lead_rest_why(self, entry: dict, wait: dict, now: float) -> str:
        """Why `entry` must not be closed or cleaned now, `""` for none."""
        tab, sid = entry["tab"], entry["session_id"]
        state = self._chief_state()
        if tab == "main" and not self._delegate_has_history(sid):
            return "empty"
        line = bool(state.setdefault("queued", {}).get(tab)
                    or tab in state["pending"]
                    or tab in state.setdefault("taking", set()))
        report = sid in state["delegations"]
        if not self._lead_idle(entry, wait) and not (line or report):
            return "busy"
        rec = self._lead_record(tab, sid)
        looked = (self.__dict__.get("_looked") or {}).get(sid, 0.0)
        if (sid in self._panel_focused_sessions()
                or (self.__dict__.get("_watched") or {}).get(
                    self._delegate_tab_handle(tab))):
            self._lead_note_look(sid)
            looked = now
        facts = self._lead_facts(tab, sid)
        facts.update(
            cards=bool(self._lead_cards(tab) or self._lead_routes_with(tab)),
            permission=self._permission_holds(tab),
            line=line, report=report,
            timer=bool(rec["timer_at"])
            and now - rec["timer_at"] < chief.LEAD_TIMER_SECONDS,
            looking=bool(looked) and now - looked < chief.LOOKING_SECONDS)
        # A card that needs it is one of its cards.
        facts["card"] = False
        return lead_fresh.rest_block(facts)

    def _lead_rest_pass(self, state: dict, wait: dict, now: float) -> None:
        """Close an extra Lead tab, or clean the main one, after ten quiet
        minutes with nothing left. Memory only, so a restart starts the ten
        minutes again; the act runs on its own task, never awaited here."""
        state["rest_look"] = False
        try:
            pool = {p["tab"]: p for p in self._delegate_pool("mission")}
            resting = state.setdefault("resting", {})
            now_map = {}
            for tab, entry in pool.items():
                if tab in resting or not entry["session_id"]:
                    continue
                why = self._lead_rest_why(entry, wait, now)
                if why == "looking":
                    state["rest_look"] = True
                if not why:
                    now_map[tab] = (entry["label"], 0.0)
            spells, due = chief.due_spells(
                state.get("rest_spells") or {}, now_map, now,
                chief.IDLE_LEAD_SECONDS)
            state["rest_spells"] = spells
            for tab, _label, _minutes in due:
                spells[tab]["told"] = True
                resting[tab] = asyncio.ensure_future(
                    self._lead_rest(pool[tab], now))
        except Exception:
            logger.warning("the resting-Lead pass failed", exc_info=True)

    async def _lead_rest(self, entry: dict, now: float) -> None:
        tab, sid, label = entry["tab"], entry["session_id"], entry["label"]
        state = self._chief_state()

        def still() -> bool:
            here = next((p for p in self._delegate_pool("mission")
                         if p["tab"] == tab), None)
            if here is None or here["session_id"] != sid:
                return False
            wait = chief.waiting_marks(
                getattr(self, "_agents_snapshot_cache", None) or {})
            wait.pop(sid, None)
            return not self._lead_rest_why(here, wait, time.time())

        try:
            rec = self._lead_record(tab, sid)
            born = max(rec["fresh_at"], self._delegate_opened_at(tab))
            hours = round(max(0.0, time.time() - born) / 3600, 1) if born else 0.0
            if tab == "main":
                ok, detail = await self.wrap_up_session(sid, still=still)
                act = "refreshed"
                if ok:
                    rec.update(fresh_at=time.time())
            else:
                rested = state.setdefault("rested", {})
                face = label if label in identity.LEAD_FACES else ""
                before = rested.get(face)
                if face:
                    row = self._chief_row(sid)[0] or {}
                    rested.pop(face, None)
                    rested[face] = str(row.get("last_text") or "")[
                        :lead_fresh.REPORT_CHARS]
                    while len(rested) > lead_fresh.MAX_RESTED:
                        rested.pop(next(iter(rested)))
                ok, detail = await self.close_mission_tab(tab, still=still)
                act = "closed"
                if ok:
                    state.setdefault("leads", {}).pop(tab, None)
                elif face:
                    rested.pop(face, None)
                    if before is not None:
                        rested[face] = before
            if not ok:
                logger.info("a quiet Lead was left as it is (%s)", detail)
                return
            self._chief_save_lines()
            try:
                self.track_event("lead_rested", {"act": act, "hours": hours})
            except Exception:
                logger.debug("could not count a rested Lead", exc_info=True)
        except Exception:
            logger.warning("could not rest a Lead", exc_info=True)
        finally:
            state.setdefault("resting", {}).pop(tab, None)

    # --- a closed Lead by name ----------------------------------------------

    @staticmethod
    def _lead_face_named(tab: str) -> str:
        """The Lead face `tab` names (`Bravo`, `tab bravo`), else `""`."""
        want = str(tab or "").strip().lower()
        if want.startswith("tab "):
            want = want[4:].strip()
        return next((f for f in identity.LEAD_FACES if f.lower() == want), "")

    async def _lead_reopen(self, pool: list, face: str) -> tuple:
        """Open a Lead tab wearing `face`. `(ok, tab id or refusal)`."""
        if not any(p["tab"] == "main" for p in pool):
            ok, detail = await self.open_mission()
            tab = "main"
            sid = str((self._mission or {}).get("session_id") or "")
        else:
            ok, detail = await self.open_mission_tab()
            tab = str(detail or "")
            sid = next((str(e.get("session_id") or "")
                        for e in self._mission_extras()
                        if str(e.get("id") or "") == tab), "")
        if not ok:
            return False, str(detail or "")
        if self._identities.claim_face(sid, face,
                                       [p["label"] for p in pool]):
            self._identities.save()
        return True, tab
