"""A Lead Agents tab's permission, card by card: the daemon half
(`docs/chief-agent.md`, *What a hand-off may do*; the rules are
`lead_permission.py`).

Everything runs on the daemon loop. The records live in the Chief Agent's
state (`grants`, `work`) and are saved with his waiting lines in
`chief-lines.json`. Nothing here is published on a snapshot, and no terminal
handle is logged. Nothing here types anywhere: the sweep and the ask only add
briefing lines, and a notice to a Lead uses the existing milestone line.
"""

from __future__ import annotations

import logging
import time

from . import board_queue, chief, lead_permission

logger = logging.getLogger("dark-army.chief")

#: How often a held card missing from the snapshot is looked up in the store.
MISSING_CARD_SECONDS = 60


class LeadPermissionMixin:
    """Mixed into `BobDaemon` beside `ChiefMixin`."""

    # --- the records -------------------------------------------------------

    def _grants(self) -> dict:
        return self._chief_state().setdefault("grants", {})

    def _work(self) -> dict:
        return self._chief_state().setdefault("work", {})

    def _lead_of(self, session_id: str):
        """`(tab, terminal, label)` for a Lead Agents tab on Claude, else
        `None`: the Chief Agent, Support Agents, a local or router model and
        every card session get nothing."""
        if not session_id or self._is_chief_session(session_id):
            return None
        entry = next((p for p in self._delegate_pool("mission")
                      if p["session_id"] == session_id), None)
        if entry is None:
            return None
        return (entry["tab"], self._delegate_tab_handle(entry["tab"]),
                entry["label"])

    def _live_record(self, session_id: str):
        """The hand-off `session_id` is working on now, or `None`."""
        rec = self._chief_state()["delegations"].get(session_id)
        if (not rec or rec.get("target", "mission") != "mission"
                or rec.get("revoked")):
            return None
        # A routed question's turn carries no card right of its own: it
        # answers through `handoff_action`'s narrow scope (`_handoff_scope`).
        if rec.get("route") and not self._coordinates_card(
                session_id, str(rec["route"])):
            return None
        return rec

    @staticmethod
    def _card_finished(card) -> bool:
        """In Done with nothing left to merge."""
        return (str((card or {}).get("column_name") or "") == "done"
                and not board_queue.merge_pending(card))

    def _lead_may(self, session_id: str, card_row) -> tuple:
        """`(may, reason)` for one press (`lead_permission.decide`).
        Synchronous: call it after the last `await` before the press, on the
        row just read, so nothing changes between the check and the verb."""
        lead = self._lead_of(session_id)
        cid = str((card_row or {}).get("id") or "")
        tab, terminal = (lead[0], lead[1]) if lead else ("", "")
        return lead_permission.decide(
            lead=lead is not None,
            switch_on=bool(self.board_dispatch_enabled), card_id=cid,
            grant=self._grants().get(cid), tab=tab, terminal=terminal,
            live=self._live_record(session_id),
            finished=self._card_finished(card_row))

    def _permission_holds(self, tab: str) -> int:
        """How many cards `tab`, on the terminal it has now, holds."""
        terminal = self._delegate_tab_handle(tab)
        if not terminal:
            return 0
        return sum(1 for g in self._grants().values()
                   if g["tab"] == tab and g["terminal"] == terminal
                   and g["state"] == lead_permission.HELD)

    # --- giving and ending -------------------------------------------------

    def _permission_count(self, grant: dict, reason: str) -> None:
        try:
            self.track_event("lead_permission_ended", {
                "reason": reason, "how": grant["how"],
                "hours": round(max(0.0, time.time() - grant["at"]) / 3600, 1)})
        except Exception:
            logger.debug("could not count an ended permission", exc_info=True)

    def _permission_mark_taken(self, tab: str, cid: str) -> None:
        """The turn that `tab` is on cannot press `cid` any more."""
        state = self._chief_state()
        for p in self._delegate_pool("mission"):
            if p["tab"] != tab:
                continue
            rec = state["delegations"].get(p["session_id"])
            if rec is not None:
                taken = rec.setdefault("taken", [])
                if cid not in taken:
                    taken.append(cid)

    def _permission_give(self, cid: str, tab: str, terminal: str, label: str,
                         how: str) -> None:
        """`tab` holds `cid` from now; one holder per card."""
        grants = self._grants()
        old = grants.get(cid)
        if old and old["state"] == lead_permission.HELD:
            if old["tab"] != tab:
                self._permission_count(old, "moved")
                self._permission_mark_taken(old["tab"], cid)
        grants[cid] = {"tab": tab, "terminal": terminal, "label": label,
                       "at": time.time(), "how": how,
                       "state": lead_permission.HELD, "typed": False}
        state = self._chief_state()
        for p in self._delegate_pool("mission"):
            rec = state["delegations"].get(p["session_id"])
            if p["tab"] == tab and rec and cid in (rec.get("taken") or ()):
                rec["taken"].remove(cid)
        # A milestone typed later would let its tab press the card, and a
        # take-back notice would take it from the new holder.
        for t, line in (state.get("queued") or {}).items():
            line[:] = [e for e in line
                       if not (e.get("kind") == "milestone"
                               and e.get("card") == cid
                               and (e.get("cards") == []) == (t == tab))]
        coord = state.setdefault("coordinating", {}).get(cid)
        if coord and coord.get("tab") != tab:
            coord.update(tab=tab, label=label, terminal=terminal)
        self._permission_cap(tab, label)

    def _permission_cap(self, tab: str, label: str) -> None:
        grants = self._grants()
        cards = {str(c.get("id") or ""): c for c in self._board_cards()}
        done = [c for c in grants
                if c in cards and self._card_finished(cards[c])]
        drop = lead_permission.over_cap(grants, tab, done)
        for cid in drop:
            gone = grants.pop(cid)
            if gone["state"] == lead_permission.HELD:
                self._permission_count(gone, "full")
        if drop:
            self._chief_tell(
                f"\u26a0 {chief.who_of('mission', label)} holds as many cards "
                f"as it can; {len(drop)} of the oldest or finished ones were "
                "let go. Hand one over again if it is still needed.")

    def _permission_end(self, cid: str, reason: str) -> None:
        """Forget the record on `cid`: the card is finished or removed."""
        gone = self._grants().pop(cid, None)
        if gone is None:
            return
        if gone["state"] == lead_permission.HELD:
            self._permission_count(gone, reason)
        self._chief_save_lines()

    def _permission_hand(self, sid: str, kind: str, cards) -> None:
        """A line landed in `sid`: open its filing window and, for a
        hand-off, give it the cards it lists."""
        lead = self._lead_of(sid)
        if lead is None or not lead[1] or not self.board_dispatch_enabled:
            return
        tab, terminal, label = lead
        self._work()[tab] = {"terminal": terminal, "at": time.time(),
                             "open": True}
        if kind == "handoff":
            state = self._chief_state()
            state.setdefault("lead_refused", set()).discard(tab)
            state.setdefault("lead_asked", {}).pop(tab, None)
            for cid in list(cards or ()):
                self._permission_give(cid, tab, terminal, label, "listed")
        self._chief_save_lines()

    def _permission_filed(self, session_id: str, card_id: str) -> None:
        """A card `session_id` filed while working on a hand-off is held by
        its tab. The caller has proved the channel."""
        lead = self._lead_of(session_id)
        if lead is None or not card_id or not self.board_dispatch_enabled:
            return
        tab, terminal, label = lead
        work = self._work().get(tab)
        if (not work or not work["open"] or work["terminal"] != terminal
                or time.time() - work["at"] >= chief.DELEGATION_TTL_SECONDS):
            return
        self._permission_give(card_id, tab, terminal, label, "filed")
        self._chief_save_lines()

    def _permission_typed(self, session_id: str) -> None:
        """A prompt reached `session_id`. One beyond the line Dark Army typed
        there is the person's: it closes the filing window, and ends the
        hold a take-back has on a direct Start."""
        state = self.__dict__.get("_chief") or {}
        if not (state.get("work") or state.get("grants")):
            return
        if session_id in (state.get("sending") or ()):
            return
        handed = (state.get("handed") or {}).get(session_id)
        submits = int((self.__dict__.get("_prompt_submits") or {}).get(
            session_id, 0))
        if handed is not None and submits <= int(handed.get("submits", 0)) + 1:
            return
        lead = self._lead_of(session_id)
        if lead is None:
            return
        tab, terminal, _ = lead
        changed = False
        work = self._work().get(tab)
        if work and work["open"]:
            work["open"] = False
            changed = True
        for g in self._grants().values():
            if (g["state"] == lead_permission.TAKEN_BACK and g["tab"] == tab
                    and g["terminal"] == terminal and not g["typed"]):
                g["typed"] = changed = True
        if changed:
            self._chief_save_lines()

    def _permission_stopped_direct(self, session_id: str, cid: str) -> bool:
        """Whether a take-back still holds `session_id`'s direct Start: nothing
        the person typed has reached the tab since."""
        lead = self._lead_of(session_id)
        grant = self._grants().get(cid)
        return bool(lead and grant
                    and grant["state"] == lead_permission.TAKEN_BACK
                    and grant["tab"] == lead[0]
                    and grant["terminal"] == lead[1]
                    and not grant["typed"])

    def _permission_move(self, tab: str, old: str, new: str,
                         sid: str = "") -> None:
        """Dark Army replaced `tab`'s own terminal: what it holds follows."""
        if not old or not new or old == new:
            return
        state = self._chief_state()
        for rec in [*self._grants().values(), self._work().get(tab),
                    *state.setdefault("coordinating", {}).values()]:
            if rec and rec.get("tab", tab) == tab \
                    and rec.get("terminal") == old:
                rec["terminal"] = new
        if sid:
            # The new conversation's opening prompt is Dark Army's own.
            state.setdefault("handed", {}).setdefault(sid, {
                "text": "", "submits": int((self.__dict__.get(
                    "_prompt_submits") or {}).get(sid, 0))})
        self._chief_save_lines()

    # --- taking back -------------------------------------------------------

    def _permission_take_back(self, cid: str, named: str) -> str:
        """Take `cid` back, from its holder and from the turn of the tab
        addressed (`named`). Returns the tab it was taken from, `""` for
        none."""
        state = self._chief_state()
        grants = self._grants()
        grant = grants.get(cid)
        held = bool(grant) and grant["state"] == lead_permission.HELD
        coord = state.setdefault("coordinating", {}).pop(cid, None)
        tab = (grant["tab"] if held
               else str((coord or {}).get("tab") or "") or named)
        if held:
            self._permission_count(grant, "taken_back")
        if tab:
            terminal = (grant["terminal"] if held
                        else self._delegate_tab_handle(tab))
            if terminal:
                grants[cid] = {
                    "tab": tab, "terminal": terminal,
                    "label": (grant or coord or {}).get("label", ""),
                    "at": time.time(),
                    "how": grant["how"] if grant else "pressed",
                    "state": lead_permission.TAKEN_BACK, "typed": False}
        if tab:
            self._permission_mark_taken(tab, cid)
            if named and named != tab:
                self._permission_mark_taken(named, cid)
        else:
            for p in self._delegate_pool("mission"):
                self._permission_mark_taken(p["tab"], cid)
        lists = list(state.get("handing") or ())
        lists += [m.get("cards") for m in
                  (state.get("pending_meta") or {}).values()]
        for line in (state.get("queued") or {}).values():
            lists += [e.get("cards") for e in line]
            line[:] = [e for e in line
                       if not (e.get("kind") == "milestone"
                               and e.get("card") == cid)]
        for got in lists:
            while got and cid in got:
                got.remove(cid)
        self._chief_save_lines()
        return tab if (held or coord) else ""

    async def _permission_takes_back(self, session_id: str, refs, cards,
                                     tab: str, target: str) -> tuple:
        """The `takes_back` of one `dark_army_delegate` call. Returns
        `(refusal, note)`; a refusal means nothing was taken back."""
        pool = self._delegate_pool("mission")
        named = self._delegate_entry(pool, tab) \
            if tab and target == "mission" else None
        named_tab = named["tab"] if named else ""
        every = await self._board_call("cards") or []
        by_id = {str(c.get("id") or ""): c for c in every}
        if not isinstance(refs, (list, tuple)):
            return "takes_back is a list of card ids, or [\"all\"]", ""
        waiting_elsewhere: list = []
        ended = False
        if [str(r).strip().lower() for r in refs] == ["all"]:
            if not named_tab:
                return lead_permission.TAKE_BACK_ALL_NEEDS_TAB, ""
            coord = self._chief_state().setdefault("coordinating", {})
            ids = [c for c, g in self._grants().items()
                   if g["tab"] == named_tab
                   and g["state"] == lead_permission.HELD]
            ids += [c for c, r in coord.items()
                    if r.get("tab") == named_tab and c not in ids]
            # What is still on its way to that tab. One another tab holds is
            # only struck off the way here, never taken from its holder.
            for cid in self._permission_waiting(named_tab):
                if cid in ids:
                    continue
                grant = self._grants().get(cid)
                if (grant and grant["state"] == lead_permission.HELD
                        and grant["tab"] != named_tab):
                    waiting_elsewhere.append(cid)
                else:
                    ids.append(cid)
        else:
            known = list(every) + [{"id": c} for c in self._grants()
                                   if c not in by_id]
            ids, refused = lead_permission.resolve_refs(refs, known)
            if refused:
                return refused, ""
        if isinstance(cards, (list, tuple)):
            handed, _ = lead_permission.resolve_refs(list(cards), every)
            if set(handed) & set(ids):
                return lead_permission.HANDED_AND_TAKEN_REFUSAL, ""
        if [str(r).strip().lower() for r in refs] == ["all"]:
            self._permission_unlist(waiting_elsewhere, named_tab)
            ended = self._permission_end_turns(named_tab, named["session_id"])
        words = []
        for cid in ids:
            holder = self._permission_take_back(cid, named_tab)
            card = by_id.get(cid) or {"id": cid}
            words.append(lead_permission.card_words(card))
            if holder and holder != named_tab:
                self._permission_tell_taken(session_id, holder, card)
        if not words:
            if ended:
                return "", (". Nothing was held; the hand-off it was working "
                            "on was ended")
            return "", ". Nothing was held to take back"
        return "", ". Taken back: " + ", ".join(words)

    def _permission_end_turns(self, tab: str, sid: str) -> bool:
        """Everything taken back from `tab`: a turn with no card list may
        press anything, so end what it is working on, what is being typed to
        it, what waits for it and its filing window. Whether a live hand-off
        ended."""
        state = self._chief_state()
        ended = False
        rec = state["delegations"].get(sid)
        if rec is not None and not rec.get("revoked"):
            rec["revoked"] = ended = True
        for flight in state.get("typing_into") or ():
            if flight["tab"] == tab:
                flight["revoked"] = ended = True
                if flight["cards"]:
                    flight["cards"].clear()
        for entry in (state.get("queued") or {}).get(tab) or ():
            if entry.get("kind") != "milestone" and entry.get("cards") is None:
                entry["cards"] = []
        meta = (state.get("pending_meta") or {}).get(tab)
        if meta is not None and meta.get("cards") is None:
            meta["cards"] = []
        self._permission_stamp_revoked(tab)
        work = self._work().get(tab)
        if work:
            work["open"] = False
        self._chief_save_lines()
        return ended

    def _permission_waiting(self, tab: str) -> list:
        """The cards named by a hand-off or milestone still on its way to
        `tab`."""
        state = self._chief_state()
        items = list((state.get("queued") or {}).get(tab) or ())
        items.append((state.get("pending_meta") or {}).get(tab) or {})
        out: list = []
        for item in items:
            for cid in [*(item.get("cards") or ()), item.get("card")]:
                if cid and cid not in out:
                    out.append(cid)
        return out

    def _permission_unlist(self, ids, tab: str = "", *, skip_tab: str = "",
                           keep=None) -> None:
        """Strike `ids` off every list not yet typed (`tab`: only that tab's
        line and pending delivery; `skip_tab`: every tab's but that one's;
        `keep`: a list left alone). In place: the lists are shared."""
        if not ids:
            return
        state = self._chief_state()
        queued = state.get("queued") or {}
        pending = state.get("pending_meta") or {}
        if tab:
            items = [*(queued.get(tab) or ()), pending.get(tab) or {}]
            lists = []
        else:
            items = [e for t, line in queued.items() if t != skip_tab
                     for e in line]
            items += [m for t, m in pending.items() if t != skip_tab]
            lists = list(state.get("handing") or ())
        lists += [item.get("cards") for item in items]
        kept = [keep] + [e["cards"] for e in state.get("typing_into") or ()
                         if skip_tab and e["tab"] == skip_tab]
        for got in lists:
            if any(got is k for k in kept):
                continue
            for cid in ids:
                while got and cid in got:
                    got.remove(cid)
        self._chief_save_lines()

    def _permission_tell_taken(self, session_id: str, tab: str,
                               card: dict) -> None:
        entry = next((p for p in self._delegate_pool("mission")
                      if p["tab"] == tab), None)
        if entry is None or not entry["session_id"]:
            return
        cid = str(card.get("id") or "")
        ok, detail = self._delegate_queue(
            session_id, "mission", tab,
            chief.coordination_text("taken_back",
                                    str(card.get("title") or ""), cid),
            entry["label"], kind="milestone", card=cid, now=True, cards=[])
        if not ok:
            logger.info("the Lead was not told of a take-back (%s)", detail)
            return
        try:
            self.track_event("lead_coordination_routed",
                             {"kind": "taken_back"})
        except Exception:
            logger.debug("could not count a coordination", exc_info=True)

    def _permission_told(self, ids, cards, message: str,
                         switched_off: bool, before: dict,
                         tab: str) -> str:
        """What a hand-off's answer says about who holds what."""
        by_id = {str(c.get("id") or ""): c for c in cards}
        out = ""
        if switched_off:
            if ids:
                out += (". Dark Army may not start work right now, so no "
                        "card was handed over")
        else:
            held: dict = {}
            waiting = []
            for cid in ids:
                grant = self._grants().get(cid)
                words = lead_permission.card_words(by_id.get(cid))
                if grant and grant["state"] != lead_permission.HELD:
                    grant = None
                # "Holds" only for what this delivery gave, or what the tab
                # addressed already had.
                if grant and (grant is not before.get(cid)
                              or grant["tab"] == tab):
                    held.setdefault(grant["label"] or grant["tab"],
                                    []).append(words)
                    continue
                if grant:
                    words += (f" ({grant['label'] or grant['tab']} holds it "
                              "until then)")
                waiting.append(words)
            for label, words in held.items():
                out += (f". {label} holds: {', '.join(words)}, until each is "
                        "merged, removed or taken back")
            if waiting:
                out += (". Held once the message is typed: "
                        + ", ".join(waiting))
        only = lead_permission.mentioned_only(
            message, cards, ids, self._card_finished)
        if only:
            out += (". Not handed over, only mentioned: "
                    + ", ".join(lead_permission.card_words(c) for c in only))
        return out

    async def board_dispatch_changed(self) -> None:
        """The start switch moved: off ends every permission and every
        hand-off being worked on. On brings nothing back."""
        if not self.board_dispatch_enabled:
            self._permission_end_all("switched_off")
        await self._publish_board()

    def _permission_end_all(self, reason: str) -> None:
        state = self._chief_state()
        grants = self._grants()
        for cid, grant in list(grants.items()):
            if grant["state"] == lead_permission.HELD:
                self._permission_count(grant, reason)
                grants.pop(cid)
        for rec in state["delegations"].values():
            rec["revoked"] = True
        lists = list(state.get("handing") or ())
        lists += [m.get("cards") for m in
                  (state.get("pending_meta") or {}).values()]
        for line in (state.get("queued") or {}).values():
            lists += [e.get("cards") for e in line]
        for got in lists:
            if got:
                got.clear()
        # What has no list yet would carry the turn's rights when it lands,
        # after the switch is back on: it gets the empty one.
        for flight in state.get("typing_into") or ():
            flight["revoked"] = True
        for meta in (state.get("pending_meta") or {}).values():
            if meta.get("cards") is None:
                meta["cards"] = []
        for line in (state.get("queued") or {}).values():
            for entry in line:
                if entry.get("kind") != "milestone" \
                        and entry.get("cards") is None:
                    entry["cards"] = []
        self._permission_stamp_revoked("")
        for work in self._work().values():
            work["open"] = False
        self._chief_save_lines()

    def _permission_stamp(self, tab: str) -> tuple:
        """What has been taken from everyone, and from `tab`, so far. Read
        before a line is taken off to be typed (`_permission_restamp`)."""
        done = self._chief_state().get("revocations") or {}
        return done.get("", 0), done.get(tab, 0)

    def _permission_stamp_revoked(self, tab: str) -> None:
        done = self._chief_state().setdefault("revocations", {})
        done[tab] = done.get(tab, 0) + 1

    def _permission_restamp(self, item: dict, tab: str, stamp: tuple) -> None:
        """A line going back after a failed delivery missed any take-back made
        while it was off the line: one with no card list gets the empty one."""
        if (self._permission_stamp(tab) != stamp
                and item.get("kind") != "milestone"
                and item.get("cards") is None):
            item["cards"] = []

    # --- the sweep ---------------------------------------------------------

    async def _permission_sweep(self, state: dict, now: float) -> None:
        """Clean finished and removed cards, and end what a closed tab held.
        Waits for the board, for the terminals and for the first snapshot: a
        restart ends nothing."""
        grants = self._grants()
        if not grants:
            state.pop("lead_missing", None)
            return
        board_state = getattr(self, "_board_state", None) or {}
        ready = ("cards" in board_state
                 and board_state.get("available") is not False)
        cards = {str(c.get("id") or ""): c
                 for c in board_state.get("cards") or ()
                 if isinstance(c, dict)}
        checked = state.setdefault("lead_checked", {})
        for cid, grant in list(grants.items()):
            card = cards.get(cid)
            if card is None:
                if (not ready or self._board is None
                        or now - checked.get(cid, 0.0) < MISSING_CARD_SECONDS):
                    continue
                checked[cid] = now
                card = await self._board_call("get", cid)
                if grants.get(cid) is not grant:
                    continue
                if card is None:
                    self._permission_end(cid, "removed")
                    continue
            if self._card_finished(card):
                self._permission_end(cid, "finished")
        if not self._pty.connected or not self._agents_snapshot_cache:
            state.pop("lead_missing", None)
            return
        tabs = {p["tab"] for p in self._delegate_pool("mission")}
        missing = state.setdefault("lead_missing", {})
        owners = {(g["tab"], g["terminal"]) for g in grants.values()}
        for key in list(missing):
            if key not in owners:
                missing.pop(key)
        for tab, terminal in owners:
            if tab in tabs and self._delegate_tab_handle(tab) == terminal:
                missing.pop((tab, terminal), None)
                continue
            since = missing.setdefault((tab, terminal), now)
            if now - since < chief.DELIVERY_WAIT_SECONDS:
                continue
            missing.pop((tab, terminal), None)
            label, open_cards = tab, []
            for cid, grant in list(grants.items()):
                if (grant["tab"], grant["terminal"]) != (tab, terminal):
                    continue
                label = grant["label"] or label
                if grant["state"] == lead_permission.HELD:
                    open_cards.append(lead_permission.card_words(
                        cards.get(cid) or {"id": cid}))
                    self._permission_count(grant, "tab_gone")
                grants.pop(cid)
            work = self._work().get(tab)
            if work and work["terminal"] == terminal:
                self._work().pop(tab)
            if open_cards:
                self._chief_tell(
                    f"\u26a0 {chief.who_of('mission', label)}'s tab closed "
                    "while it held cards still open: "
                    + ", ".join(open_cards[:8])
                    + ". Hand them over again if the work still stands.")
            self._chief_save_lines()

    # --- the refusal and the ask -------------------------------------------

    def _permission_ask(self, lead: tuple, action: str, card: dict) -> bool:
        """Tell the Chief Agent a Lead pressed a card it does not hold: once
        per tab and card until a hand-off reaches that tab, and only for a
        tab that has been handed work. Gives nothing. Whether he was asked."""
        tab, terminal, label = lead
        work = self._work().get(tab)
        if not work or work["terminal"] != terminal:
            return False
        state = self._chief_state()
        asked = state.setdefault("lead_asked", {}).setdefault(tab, set())
        cid = str((card or {}).get("id") or "")
        if cid not in asked:
            asked.add(cid)
            self._chief_tell(
                f"\u26a0 {chief.who_of('mission', label)} tried {action} on "
                f"{lead_permission.card_words(card)} without holding it. If "
                "the person asked for that work, hand it over with cards; "
                "else say no.")
            self._chief_nudge()
        return True

    def _permission_refused(self, session_id: str) -> None:
        """Dark Army refused this tab for want of permission."""
        lead = self._lead_of(session_id)
        if lead is not None:
            self._chief_state().setdefault("lead_refused", set()).add(lead[0])

    def _permission_refusal(self, session_id: str, action: str, card: dict,
                            reason: str) -> str:
        """The words for a refused press on a card, asking the Chief Agent
        when that is what is missing."""
        lead = self._lead_of(session_id)
        if reason != "finished":
            self._permission_refused(session_id)
        asked = bool(lead) and reason == "not_handed" \
            and self._permission_ask(lead, action, card)
        return lead_permission.refusal(
            reason, str((card or {}).get("title") or ""),
            str((card or {}).get("id") or ""), asked)
