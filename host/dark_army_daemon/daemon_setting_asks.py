"""Lead Agents proposing a Settings change, and opening a Settings row.

`SettingAsksMixin` is `BobDaemon`'s half of `dark_army_propose_setting` and
`dark_army_open_setting` (`docs/channel-tools.md`). **A proposal changes
nothing.** It is one line on Needs you; the person's press on Apply, in the
panel, sends the row's own toggle, and then tells the daemon the proposal is
answered (`apply_setting_proposal`). The daemon never writes a setting.

Everything here runs on the daemon loop. Each write replaces its dict whole
(`_start_ask_map`'s rule made strict), so `setting_asks_snapshot()` read while
`state()` is composed never iterates a dict being mutated. Proposals live in
memory for an hour and are dropped on a restart, like a start ask.
"""

from __future__ import annotations

import logging
import secrets
import time
from typing import Optional

from . import inbox_ack, setting_asks

logger = logging.getLogger("dark-army")


class SettingAsksMixin:
    """The proposals, the published inventory and the open request."""

    # -- state -----------------------------------------------------------

    def _setting_proposal_map(self) -> dict:
        return getattr(self, "_setting_proposals", None) or {}

    def _setting_inventory_entries(self) -> list:
        return getattr(self, "_settings_inventory", None) or []

    def _fresh_setting_proposals(self) -> dict:
        """`setting id → proposal`, fresh only. Pure over the map and clock."""
        now = time.time()
        return {sid: p for sid, p in self._setting_proposal_map().items()
                if 0 <= now - float(p.get("asked_at") or 0)
                <= setting_asks.PROPOSAL_TTL_SECONDS}

    def _track_setting_closed(self, proposal: dict, outcome: str) -> None:
        elapsed = time.time() - float(proposal.get("asked_at") or 0)
        self.track_event("setting_proposal_closed", {
            "setting": setting_asks.analytics_setting(proposal.get("setting")),
            "outcome": outcome,
            "duration_seconds": max(0, min(3600, int(elapsed))),
        })

    def _sweep_setting_proposals(self) -> None:
        """Drop the expired, each closing `expired`. Replaces the map whole."""
        current = self._setting_proposal_map()
        fresh = self._fresh_setting_proposals()
        if len(fresh) == len(current):
            return
        for sid, proposal in current.items():
            if sid not in fresh:
                self._track_setting_closed(proposal, "expired")
        self._setting_proposals = fresh

    # -- proposing -------------------------------------------------------

    async def propose_setting(self, session_id: str, setting, on) -> tuple:
        """`(proposal | None, detail, reason)`. Refuses in this order: not
        Lead Agents, not on the list, not a bool, already set."""
        if not self._is_mission_session(session_id):
            return None, setting_asks.NOT_MISSION_REFUSAL, "not_mission"
        item = setting_asks.proposable(setting)
        if item is None:
            asked = str(setting if setting is not None else "")[:64]
            return (None, setting_asks.OUTSIDE_LIST_REFUSAL.format(asked=asked),
                    "outside_list")
        if not isinstance(on, bool):
            return None, setting_asks.BAD_VALUE_REFUSAL, "bad_value"
        row = setting_asks.find_row(self._setting_inventory_entries(),
                                    item.row_id)
        if row is not None and row.get("on") is on:
            title = str(row.get("title") or item.phrase)
            return (None, setting_asks.ALREADY_SET_REFUSAL.format(
                title=title, state="on" if on else "off"), "already_set")
        self._sweep_setting_proposals()
        proposals = dict(self._setting_proposal_map())
        replaced = proposals.get(item.id)
        proposal = {"id": secrets.token_hex(8), "setting": item.id,
                    "on": on, "asked_at": time.time()}
        proposals[item.id] = proposal
        self._setting_proposals = proposals
        await self._wake_surfaces()
        proposal = dict(proposal)
        proposal["replaced"] = replaced is not None
        return proposal, setting_asks.sentence(item, on), "none"

    async def _handle_setting_propose_request(self, msg: dict) -> dict:
        """`dark_army_propose_setting`, through Dark Army's channel. The caller
        is resolved from the port, never taken from the message."""
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port)) or ""
                      ) if port else ""
        if not session_id:
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        setting = msg.get("setting")
        proposal, detail, reason = await self.propose_setting(
            session_id, setting, msg.get("on"))
        if proposal is None:
            self.track_event("setting_proposal_made", {
                "setting": setting_asks.analytics_setting(setting),
                "status": "refused", "reason": reason})
            return {"ok": False, "detail": detail}
        self.track_event("setting_proposal_made", {
            "setting": proposal["setting"],
            "status": "replaced" if proposal.get("replaced") else "proposed",
            "reason": "none"})
        logger.info("Lead Agents proposed a setting change: %s",
                    proposal["setting"])
        return {"ok": True, "detail": detail, "sentence": detail}

    # -- answering -------------------------------------------------------

    async def drop_setting_proposal(self, setting: str, outcome: str) -> bool:
        """Forget a proposal, closing it with `outcome`. True when there was
        one."""
        proposals = dict(self._setting_proposal_map())
        proposal = proposals.pop(str(setting or ""), None)
        if proposal is None:
            return False
        self._setting_proposals = proposals
        self._track_setting_closed(proposal, outcome)
        await self._wake_surfaces()
        return True

    async def apply_setting_proposal(self, setting: str,
                                     proposal_id: str) -> tuple:
        """The panel says the person pressed Apply, and the row's own toggle
        was sent. Drops the proposal only when the id matches the open one
        (a stale screen drops nothing). Writes no preference."""
        proposal = self._setting_proposal_map().get(str(setting or ""))
        if proposal is None or proposal.get("id") != str(proposal_id or ""):
            return False, "that proposal is no longer open"
        await self.drop_setting_proposal(setting, "applied")
        return True, "applied"

    # -- the inventory ---------------------------------------------------

    async def note_settings_inventory(self, entries, digest) -> None:
        """Replace the published Settings list whole, stamp it, then drop any
        proposal whose row already shows the proposed value (`matched`)."""
        self._settings_inventory = list(entries or [])
        self._settings_inventory_digest = str(digest or "")[:64]
        self._settings_inventory_at = time.time()
        matched = []
        for sid, proposal in self._fresh_setting_proposals().items():
            item = setting_asks.proposable(sid)
            if item is None:
                continue
            row = setting_asks.find_row(self._settings_inventory,
                                        item.row_id)
            if row is not None and row.get("on") is proposal.get("on"):
                matched.append(sid)
        for sid in matched:
            await self.drop_setting_proposal(sid, "matched")
        self._sweep_setting_proposals()

    def settings_list_text(self) -> str:
        """The text of `GET /api/settings-list`, or "" before any list."""
        at = getattr(self, "_settings_inventory_at", 0.0)
        if not at:
            return ""
        return setting_asks.render_inventory(
            self._setting_inventory_entries(),
            getattr(self, "_settings_inventory_digest", ""), at, time.time())

    # -- opening a row ---------------------------------------------------

    async def open_setting_row(self, session_id: str, row_id) -> tuple:
        """`(ok, detail, reason, section)`. Refuses: not Lead Agents, no
        list, an unknown row. Not showing on the Mac is an ok that opens
        nothing and says where the row is, in words."""
        if not self._is_mission_session(session_id):
            return False, setting_asks.NOT_MISSION_REFUSAL, "not_mission", \
                "unknown"
        entries = self._setting_inventory_entries()
        if not entries:
            return False, setting_asks.NO_LIST_REFUSAL, "no_list", "unknown"
        row = setting_asks.find_row(entries, str(row_id or "").strip()[:160])
        if row is None:
            return (False, setting_asks.UNKNOWN_ROW_REFUSAL, "unknown_row",
                    "unknown")
        section = str(row.get("section") or "unknown")
        where = (f"{row.get('crumb')} › {row.get('title')}"
                 if row.get("crumb") else str(row.get("title") or ""))
        if session_id not in self._panel_focused_sessions():
            return (True, "The person is not reading you on the Mac, so "
                    f"nothing was opened: tell them it is under {where}.",
                    "not_showing", section)
        now = time.time()
        current = getattr(self, "_settings_open", None) or {}
        # Throttle only a repeat of the same row; a different row replaces
        # the request, or the answer would name a row the panel never opens.
        if (current.get("row_id") == row["id"]
                and now - float(current.get("at") or 0)
                < setting_asks.OPEN_MIN_INTERVAL_SECONDS):
            return True, f"Settings is already opening at {where}.", \
                "opened", section
        self._settings_open = {
            "row_id": row["id"],
            # Seeded from the wall clock so the serial stays monotonic across
            # a daemon restart, while a panel that outlived it still holds the
            # old, lower one.
            "serial": max(int(current.get("serial") or 0) + 1,
                          int(now * 1000)), "at": now}
        await self._wake_surfaces()
        return True, f"Opened Settings at {where}.", "opened", section

    async def _handle_setting_open_request(self, msg: dict) -> dict:
        port = int(msg.get("port") or 0)
        session_id = ((await self._board_request_session_fresh(port)) or ""
                      ) if port else ""
        if not session_id:
            return {"ok": False,
                    "detail": "Dark Army could not tell which session asked"}
        ok, detail, reason, section = await self.open_setting_row(
            session_id, msg.get("row"))
        outcome = reason if reason in (
            "opened", "not_showing", "unknown_row", "no_list",
            "not_mission") else "unknown_row"
        self.track_event("settings_row_opened", {
            "outcome": outcome, "section": section})
        return {"ok": ok, "detail": detail,
                "opened": bool(ok and reason == "opened")}

    # -- the published section ------------------------------------------

    def setting_asks_snapshot(self) -> dict:
        """The `setting_asks` section of `/api/state` (Mac panel only)."""
        proposals = []
        for item in setting_asks.PROPOSABLE:
            proposal = self._fresh_setting_proposals().get(item.id)
            if proposal is None:
                continue
            proposals.append({
                "id": proposal["id"], "setting": item.id,
                "on": bool(proposal.get("on")),
                "sentence": setting_asks.sentence(item, bool(proposal["on"])),
                "row_id": item.row_id, "action": item.action,
                "asked_at": proposal["asked_at"]})
        return {"available": True, "proposals": proposals,
                "open": dict(getattr(self, "_settings_open", None) or {}),
                # A row pressed on a Chief Agent hand-off
                # (`HandoffVerbsMixin._handoff_setting`).
                "press": dict(getattr(self, "_settings_press", None) or {}),
                "inventory_digest": getattr(
                    self, "_settings_inventory_digest", "")}

    # -- Needs you -------------------------------------------------------

    def _setting_inbox_live(self, key: str) -> Optional[tuple]:
        """`(kind, fp)` for a `g:<setting>` subject while it is fresh."""
        proposal = self._fresh_setting_proposals().get(key[2:])
        if proposal is None:
            return None
        return "setting_proposed", inbox_ack.fingerprint(
            "setting_proposed",
            inbox_ack.setting_proposed_material(proposal["id"]))

    def _setting_inbox_keys(self) -> set:
        return {"g:" + sid for sid in self._fresh_setting_proposals()}
