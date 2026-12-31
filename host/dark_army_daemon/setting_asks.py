"""Lead Agents proposing a Settings change: the pure rules.

No I/O, and no import of `daemon` or `api_server`. `PROPOSABLE` is the closed
list of six harmless on/off switches Lead Agents may *suggest*; the daemon
checks every suggestion against it (the brief and the tool description are
advice, this list is the boundary). A suggestion changes nothing: it becomes
one line on Needs you, and the person's own press on Apply, in the panel,
sends the row's own toggle (`docs/channel-tools.md`).

`PROPOSABLE`'s `(id, action)` pairs are pinned byte for byte against the
panel's twin, `SettingProposalRules.swift`, by `test_setting_asks.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

#: How long a proposal lives, `START_ASK_TTL_SECONDS`' value and reason: a
#: proposal is a moment in a conversation, not a standing request.
PROPOSAL_TTL_SECONDS = 3600
#: The least gap between two openings of Settings for Lead Agents.
OPEN_MIN_INTERVAL_SECONDS = 2
#: The inventory's bounds, re-checked here whatever the panel sends.
MAX_INVENTORY_ENTRIES = 400
MAX_ID_CHARS = 160
MAX_TITLE_CHARS = 160
MAX_CRUMB_CHARS = 200
#: The panel's `SettingsMenuModel` row kinds the inventory may carry.
INVENTORY_KINDS = frozenset({"toggle", "pick", "send", "custom", "submenu"})
#: The eight Settings sections plus the footer, by their ids.
INVENTORY_SECTIONS = frozenset({
    "general", "sessions", "board", "models", "projects", "devices",
    "security", "advanced", "footer"})


@dataclass(frozen=True)
class Proposable:
    """One switch Lead Agents may propose: its preference key, the
    `PANEL_ACTIONS` name the row sends and the words a sentence uses."""
    id: str
    action: str
    phrase: str

    @property
    def row_id(self) -> str:
        return "toggle:" + self.action


PROPOSABLE = (
    Proposable("board_compact", "set_board_compact", "showing the board as lines"),
    Proposable("notification_sound", "set_notification_sound",
               "the notification sound"),
    Proposable("notification_banners", "set_notification_banners",
               "notification banners"),
    Proposable("cyber_cursor", "set_cyber_cursor", "the cyber cursor"),
    Proposable("comm_chat", "set_comm_chat", "Terminals as a chat"),
    Proposable("stuck_turn_enabled", "set_stuck_turn_enabled",
               "marking sessions stuck on the same failure"),
)

#: What is never *proposed*: every action named here is refused as outside
#: the list, and `test_setting_asks.py` proves the list disjoint from
#: `PROPOSABLE`, the phone tuples and the bot's never-list. A hand-off's
#: press of a Settings row has its own guards in `daemon_handoff_verbs.py`.
HANDS_ONLY = frozenset({
    "kill_all", "set_board_dispatch", "set_board_autostart", "set_channel",
    "set_auto_compact", "set_limit_resume", "set_stuck_nudge_enabled",
    "set_tool_suggestions_enabled", "set_board_epics",
    "set_board_close_terminal", "set_lan_access", "set_remote_access",
    "set_relay_ws", "set_phone_push", "set_analytics",
    "set_analytics_enabled", "set_maintenance", "set_start_when_planned",
    "set_autopilot", "set_local_split_mode", "set_local_split_model",
    "set_chief_rebuilds", "set_fast_track", "set_factory_fixes",
    "set_deploy_repairs",
    # Which Mac our tests are sent to (`docs/testing-machines.md`): the
    # person's alone, and no Settings row.
    "test_machine_add", "test_machine_look", "test_machine_trust",
    "test_machine_check", "test_machine_prepare", "test_machine_trial",
    "test_machine_stop", "test_machine_set", "test_machine_remove",
})

#: Lead Agents' analytics label for a setting outside the list.
OUTSIDE = "outside"
ANALYTICS_SETTINGS = tuple(p.id for p in PROPOSABLE) + (OUTSIDE,)

OUTSIDE_LIST_REFUSAL = (
    "'{asked}' is not a setting Lead Agents may propose. The kill "
    "switch, phone access and pairing, the desk key, autopilot and starting "
    "sessions, accounts, analytics and maintenance are never proposed. Lead "
    "Agents may propose only: showing the board as lines, the "
    "notification sound, notification banners, the cyber cursor, Terminals "
    "as a chat, and marking sessions stuck on the same failure. On a Chief "
    "Agent hand-off that quotes the person asking for this change, press its "
    "row with dark_army_handoff_action (action setting). Otherwise tell the "
    "person where it lives, or open the row for them with "
    "dark_army_open_setting.")
ALREADY_SET_REFUSAL = "{title} is already {state}: nothing to propose"
NOT_MISSION_REFUSAL = "only Lead Agents can propose a setting change"
BAD_VALUE_REFUSAL = "say whether to turn it on (true) or off (false)"
NO_LIST_REFUSAL = (
    "Dark Army has not been given the Settings list yet: it arrives when the "
    "panel is open. Say where the setting usually lives, and try again later.")
UNKNOWN_ROW_REFUSAL = (
    "no Settings row has that id: give the id in brackets from "
    "GET /api/settings-list")

LIST_RULE = (
    "On a Chief Agent hand-off that quotes the person asking for the change, "
    "a Lead presses the row (dark_army_handoff_action, action setting). "
    "Otherwise Lead Agents may propose a change only to the rows marked 'may "
    "propose'; for any other row, open it for the person.")


def proposable(setting) -> Optional[Proposable]:
    """The `Proposable` for a preference key, else None."""
    if not isinstance(setting, str):
        return None
    for item in PROPOSABLE:
        if item.id == setting:
            return item
    return None


def sentence(setting: Proposable, on: bool) -> str:
    """`Turn showing the board as lines on?`: the one line the person reads."""
    return f"Turn {setting.phrase} {'on' if on else 'off'}?"


def analytics_setting(setting) -> str:
    """The enum a `setting` property carries: the id, or `outside`."""
    item = proposable(setting)
    return item.id if item is not None else OUTSIDE


def _clip(value, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def clean_inventory(raw) -> list:
    """The panel's flattened Settings list, bounded and tolerant. A bad entry
    is dropped, never fatal. Pure."""
    out = []
    if not isinstance(raw, list):
        return out
    for entry in raw:
        if len(out) >= MAX_INVENTORY_ENTRIES:
            break
        if not isinstance(entry, dict):
            continue
        row_id = _clip(entry.get("id"), MAX_ID_CHARS)
        title = _clip(entry.get("title"), MAX_TITLE_CHARS)
        kind = entry.get("kind")
        section = entry.get("section")
        if not row_id or not title:
            continue
        if kind not in INVENTORY_KINDS or section not in INVENTORY_SECTIONS:
            continue
        clean = {"id": row_id, "title": title,
                 "crumb": _clip(entry.get("crumb"), MAX_CRUMB_CHARS),
                 "section": section, "kind": kind}
        on = entry.get("on")
        if isinstance(on, bool):
            clean["on"] = on
        out.append(clean)
    return out


def find_row(entries, row_id: str) -> Optional[dict]:
    """The inventory entry with this row id, else None."""
    for entry in entries or ():
        if isinstance(entry, dict) and entry.get("id") == row_id:
            return entry
    return None


def render_inventory(entries, digest: str, at: float, now: float) -> str:
    """The plain text Lead Agents reads: one row a line,
    `<crumb> › <title> — on|off [<row id>]`, `[may propose: <id>]` on the six.
    The first line states the list's age and the rule."""
    age = max(0, int(now - at)) if at else 0
    lines = [f"Settings list, {age} seconds old. {LIST_RULE}"]
    by_row = {p.row_id: p for p in PROPOSABLE}
    for entry in entries or ():
        crumb = str(entry.get("crumb") or "")
        title = str(entry.get("title") or "")
        where = f"{crumb} › {title}" if crumb else title
        line = where
        if "on" in entry:
            line += " — " + ("on" if entry["on"] else "off")
        line += f" [{entry.get('id')}]"
        item = by_row.get(entry.get("id"))
        if item is not None:
            line += f" [may propose: {item.id}]"
        lines.append(line)
    return "\n".join(lines) + "\n"
