"""The intake rules for the iPhone app's own usage notes.

The phone keeps short anonymous notes about how its app is used and hands
them to the Mac in a bundle over the paired sealed door (the ``analytics``
kind, ``docs/transport-contract.md``). The Mac checks each note against the
closed lists here and passes it to the one sender
(``BobDaemon.track_event`` → ``Analytics.track``) with source
``phone_home`` / ``phone_away``. The allow-list, not ``clean_props``, is the
boundary: a phone can never pose as the Mac or the desk window, and a
valid-looking string outside an event's set is dropped.

Pure rules: no I/O, no import of ``daemon``. The per-device counters and
the recent batch ids are memory only.
"""
from __future__ import annotations

import collections
import json
import math
import re
import time
from typing import Callable, Optional

from . import cost_breakdown
from .analytics import clean_props
from .refusals import CODES as _REFUSAL_CODES

MAX_BATCH_EVENTS = 50
MAX_BATCH_BYTES = 16_384
MAX_EVENT_AGE_SECONDS = 7 * 86400
MAX_BATCHES_PER_HOUR = 60
MAX_EVENTS_PER_DAY = 3000
SEEN_BATCHES = 32

#: The phone's screens (`PhoneScreen` raw values, byte for byte).
PHONE_SCREENS = (
    "dashboard", "fleet", "board", "chief", "comm", "menu",
    "menu_history",
    "menu_scouting", "menu_checks", "menu_plans", "menu_rebuild",
    "menu_design_system", "menu_terminals", "menu_files", "menu_flags",
    "menu_autopilot", "menu_map", "menu_your_mac", "road_stage", "menu_magpie",
    "usage", "profile", "costs", "needs_you",
    "chief_questions", "composer",
    "sheet_agent", "sheet_card", "sheet_catch_up", "sheet_decision",
    "sheet_work_file", "sheet_notification", "sheet_agent_side", "agent_chat", "agent_details",
    "agent_terminal", "new_terminal", "new_look", "search", "ship",
    "epic", "board_select", "project", "library_reports", "library_notes",
    "quick_decisions", "manual_check", "report_agents", "report_timing",
    "other",
)

#: How the app was opened (`FleetLinks.Entry` raw values).
ENTRIES = ("direct", "widget", "live_activity", "control", "notification", "link")

#: The request kinds a failure may name; anything else is `other`.
REQUEST_KINDS = (
    "state", "usage", "action", "log", "card", "card_sync", "catch_up",
    "outcomes", "work_record", "agent_report", "lifecycle", "terminal",
    "conversation", "done", "knowledge", "access_log", "bearings",
    "scout_reports", "scout_report", "autopilot", "manual_checks", "plans",
    "plan", "image", "history_week", "history_insights", "card_flow", "costs", "card_changes", "review_offer",
    "worktrees", "project_git", "scouting", "other",
)

#: The board filter's facets and values: the panel's set, byte for byte
#: (`panel_analytics.FILTER_FACETS`, `FILTER_VALUES`).
FILTER_FACETS = ("source", "kind", "area", "tool", "needs_you", "clear",
                 "project", "goal")
FILTER_VALUES = (
    "owner", "workflow", "analytics", "papercut", "build", "scout", "goal",
    "backbone", "desk", "pocket", "ledger", "play", "conductor", "gate",
    "universal", "claude", "codex", "grok", "other", "none",
)

# How a spoken ask or answer ended (`VoiceAskRules.Outcome`'s raw values).
VOICE_OUTCOMES = ("answered", "stale", "no_picture", "replied", "sent", "off",
                  "starting", "unreachable", "not_sent", "unconfirmed", "empty", "locked",
                  "unpaired")

#: The kind of refusal (`refusals.CODES`), plus `none` for a non-409.
REFUSAL_CODES = _REFUSAL_CODES + ("none",)

_DOORS = frozenset({"home", "away"})
_STAGES = frozenset({"prep", "backlog", "queue", "active", "done"})
_SCREENS = frozenset(PHONE_SCREENS)
_VIA = frozenset({"tap", "link", "notification", "restore"})
_REASONS = frozenset({"refused", "conflict", "too_large", "rate", "server",
                      "no_answer", "other"})

# A property rule is a frozenset of allowed strings, the type `bool`, or an
# inclusive integer range `(low, high)` the value is clamped into.
PHONE_EVENTS: dict = {
    "phone_app_opened": {"entry": frozenset(ENTRIES), "cold": bool,
                         "ui_look": frozenset({"glass", "classic"})},
    "phone_screen_viewed": {"screen": _SCREENS, "previous": _SCREENS,
                            "via": _VIA, "duration_seconds": (0, 3600)},
    "phone_card_opened": {
        "column": frozenset({"prep", "backlog", "queue", "in_progress", "done",
                             "other"}),
        "via": frozenset({"tap", "swipe", "restore", "notification"})},
    "phone_goal_thread_viewed": {"posts": (0, 200), "more": bool},
    "phone_reopen_box_opened": {
        "from": frozenset({"page", "menu"}),
        "state": frozenset({"idea", "planning", "planned", "nothingToDo",
                            "waitsForCard", "inLine", "starting", "building",
                            "checking", "unattended", "needsAnswer", "check",
                            "stopped", "ready", "reviewing", "merging",
                            "mergeStopped", "fixing", "merged", "live",
                            "reportReady", "notStarted", "done"})},
    "phone_caught_up": {"items": (0, 100000), "loaded_rest": bool},
    "phone_sheet_closed": {
        "kind": frozenset({"agent", "card", "catch_up", "decision",
                           "work_file", "notification"}),
        "acted": bool, "duration_seconds": (0, 3600),
        "open_wait": frozenset({"lt_100", "lt_300", "lt_1000", "gte_1000"}),
        "low_power": bool},
    "phone_composer_closed": {
        "outcome": frozenset({"saved", "planned", "kept_draft", "discarded", "left"}),
        "step": frozenset({"idea", "written", "details"}),
        "prepared": bool, "duration_seconds": (0, 3600)},
    "phone_refreshed": {"screen": _SCREENS},
    "phone_retry_pressed": {"screen": _SCREENS,
                            "refusal": frozenset(REFUSAL_CODES)},
    "phone_presses_discarded": {
        "how": frozenset({"one", "all", "undo"}), "count": (0, 500)},
    "phone_opening_ended": {
        "outcome": frozenset({"connected", "left", "gave_up"}),
        "route": frozenset({"home", "away", "socket", "none"}),
        "cold": bool, "seconds": (0, 600), "attempts": (0, 100),
        "last_step": frozenset({"home", "asking", "waiting", "line", "none"}),
        "trouble": frozenset({"none", "no_network", "relay", "mac_silent",
                              "pass", "foreign_home", "home_refused",
                              "other"}),
        "network_changed": bool, "line_held": bool},
    "phone_connection_lost": {"door": _DOORS},
    "phone_connection_restored": {"door": _DOORS,
                                  "duration_seconds": (0, 86400),
                                  "attempts": (0, 10000)},
    "phone_request_failed": {"kind": frozenset(REQUEST_KINDS), "door": _DOORS,
                             "reason": _REASONS,
                             "refusal": frozenset(REFUSAL_CODES)},
    "phone_card_verb_pressed": {
        "verb": frozenset({"start", "startHere", "refine", "approve", "approveStart",
                       "done", "reviewMerge", "merge", "fix", "passed",
                       "failed", "markChecked", "markRead", "promote", "answer",
                       "reviewRun", "takeOut", "moveUp", "moveDown", "startUnplanned",
                       "startChanged", "remove", "pause", "mergeNext"}),
        "from": frozenset({"bar", "menu", "refused", "plan_page", "decide",
                           "needs_you"}),
        "state": frozenset({"idea", "planning", "planned", "nothingToDo", "waitsForCard",
                       "inLine", "starting", "building", "checking", "unattended",
                       "needsAnswer", "check", "stopped", "ready", "reviewing",
                       "merging", "mergeStopped", "fixing", "merged", "live",
                       "reportReady", "notStarted", "done"})},
    # Undo stopped a held press before it left the phone: the lists' four
    # words, and a card's own verbs.
    "phone_undo_pressed": {
        "action": frozenset({"allow", "deny", "dismiss", "start", "startHere", "refine", "approve", "approveStart",
                       "done", "reviewMerge", "merge", "fix", "passed",
                       "failed", "markChecked", "markRead", "promote", "answer",
                       "reviewRun", "access_alert", "takeOut", "moveUp", "moveDown", "startUnplanned",
                       "startChanged", "remove", "pause", "mergeNext", "follow_up", "plan_ideas",
                       "hide_project", "merge_all", "merge_batch", "caught_up",
                       "start_batch", "plan_batch", "start_epic", "hide",
                       "low_priority", "new_terminal", "other"})},
    # A filter on the Agents list changed. Never a project's name.
    "phone_agents_filter_changed": {
        "kind": frozenset({"project", "terminal", "cleared"}), "on": bool},
    # A walk through Quick decisions closed: how many of each, never which.
    "phone_decisions_closed": {
        "merged": (0, 100), "fixed": (0, 100), "started": (0, 100),
        "skipped": (0, 100), "left": (0, 100), "duration_seconds": (0, 3600)},
    "phone_save_merged": {
        "outcome": frozenset({"merged", "collided", "refused_again"})},
    "phone_board_filter_changed": {"facet": frozenset(FILTER_FACETS),
                                   "value": frozenset(FILTER_VALUES),
                                   "on": bool, "active": (0, 20)},
    # The Board shows one stage at a time: another stage pressed, and a verb
    # pressed behind a card's swipe. Words from closed sets, never a name.
    "phone_board_stage_chosen": {"stage": _STAGES, "previous": _STAGES,
                                 "first": bool},
    "phone_board_card_swiped": {
        "stage": _STAGES, "side": frozenset({"next", "rest"}),
        "verb": frozenset({"refine", "start", "startUnplanned", "done", "answer",
                           "reviewMerge", "fix", "mergeNext", "sooner", "take_out", "remove",
                           "clear"})},
    # A chip tap on the Board or the Dashboard changed the project; `scope`,
    # never a name. `scrolled` is the Board's alone.
    "phone_board_project_chosen": {"scope": frozenset({"one", "all"}),
                                   "scrolled": bool,
                                   "where": frozenset({"board", "dashboard"})},
    # The Costs pages: a row, a range or a way out pressed.
    "phone_costs_pressed": {
        "verb": frozenset({"open", "range", "card", "history"}),
        "level": frozenset({"role", "item"}),
        "role": frozenset(cost_breakdown.ROLES),
        "range": frozenset(cost_breakdown.RANGES)},
    # History's insights (`docs/phone-contract.md`, *History*): a range chip
    # pressed; the one finding button the phone has (Open the board).
    "phone_history_range_changed": {"range": frozenset({"7d", "30d", "90d"})},
    "phone_history_finding_pressed": {"kind": frozenset({"unmerged"})},
    # A folded line of Dark Army's own opened in a phone chat (21 Dec 2026).
    "phone_comm_fold_expanded": {"kind": frozenset({
        "briefing", "handoff", "milestone", "review", "wake", "nudge", "account",
        "opening"})},
    # The button over a chat scrolled up, the phone's side of the Mac's event.
    "comm_newest_pressed": {"surface": frozenset({"phone"}),
                            "kind": frozenset({"plain", "new", "needs_ok"}),
                            "distance": frozenset({"near", "far"})},
    # **Load more** over a chat, the phone's side of the Mac's event.
    "comm_earlier_pressed": {"surface": frozenset({"phone"}), "page": (1, 20)},
    # The message field taken to full height, and a message that did not go.
    "phone_field_full_height": {"surface": frozenset({"chief", "lead", "agent"})},
    # A chat found a keyboard's room kept with nobody typing.
    "phone_chat_room_kept": {
        "surface": frozenset({"chief", "lead", "scout", "delivery"}),
        "after": frozenset({"typed", "opened"}), "seconds": (0, 3600)},
    "phone_message_rescued": {
        "action": frozenset({"retry", "edit", "waited"}),
        "reason": frozenset({"refused", "unreachable", "too_old"})},
    # A press on a chat card in a phone chat.
    "phone_comm_card_action": {
        "kind": frozenset({"briefing", "question", "answer", "handoff",
                           "milestone", "report", "work", "message"}),
        "action": frozenset({"option", "undo", "open_card", "open_name",
                             "copy_hash", "show_all", "raw", "answer", "open_board",
                             "open_agent"})},
    # A picture in a phone chat opened full screen. Never a name or a path.
    "phone_comm_picture_opened": {"from": frozenset({"person", "agent"})},
    "phone_chief_talk_used": {"entry": frozenset({"chat", "control", "widget"}),
                              "mode": frozenset({"hold", "tap", "armed"}),
                              "outcome": frozenset({"sent", "picked", "other", "kept",
                                                    "empty", "refused",
                                                    "cancelled"})},
    "phone_voice_asked": {"kind": frozenset({"needs", "ask"}),
                          "outcome": frozenset(VOICE_OUTCOMES),
                          "duration_seconds": (0, 60)},
}

_BATCH_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _clean_value(rule, value):
    """The value when it satisfies ``rule``, else ``None`` (dropped)."""
    if rule is bool:
        return value if isinstance(value, bool) else None
    if isinstance(rule, tuple):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        low, high = rule
        if value >= high:
            return high
        if value <= low:
            return low
        return max(low, min(high, int(value)))
    if isinstance(value, str) and value in rule:
        return value
    return None


def clean_event(name, props) -> Optional[dict]:
    """The allowed properties of one phone event, or ``None`` when the name
    is not on the list."""
    rules = PHONE_EVENTS.get(name) if isinstance(name, str) else None
    if rules is None:
        return None
    out: dict = {}
    if isinstance(props, dict):
        for key, value in props.items():
            rule = rules.get(key) if isinstance(key, str) else None
            if rule is None:
                continue
            kept = _clean_value(rule, value)
            if kept is not None:
                out[key] = kept
    return clean_props(out)


class Intake:
    """Per-device bookkeeping and the one ``accept`` verb. Memory only."""

    def __init__(self) -> None:
        self._hours: dict = {}
        self._days: dict = {}
        self._seen: dict = {}

    def _count(self, table: dict, device: str, window: float, now: float,
               add: int) -> int:
        start, count = table.get(device, (now, 0))
        if now - start >= window or now < start:
            start, count = now, 0
        count += add
        table[device] = (start, count)
        return count

    def _peek(self, table: dict, device: str, window: float, now: float) -> int:
        start, count = table.get(device, (now, 0))
        if now - start >= window or now < start:
            return 0
        return count

    def accept(self, payload, *, device_id: str, source: str, collecting: bool,
               track: Callable, now: Optional[float] = None) -> tuple:
        """``(status, reply)`` for one bundle. Never raises, never echoes a
        value the phone sent."""
        now = time.time() if now is None else float(now)
        if not collecting:
            return 200, {"ok": True, "accepted": 0, "collecting": False}
        payload = payload if isinstance(payload, dict) else {}
        events = payload.get("events")
        too_large = {"error": "batch too large", "collecting": True}
        if not isinstance(events, list) or len(events) > MAX_BATCH_EVENTS:
            return 413, too_large
        try:
            size = len(json.dumps(payload))
        except (TypeError, ValueError):
            return 413, too_large
        if size > MAX_BATCH_BYTES:
            return 413, too_large
        batch = payload.get("batch")
        batch = batch if isinstance(batch, str) and _BATCH_ID.match(batch) else None
        seen = self._seen.setdefault(device_id, collections.deque(maxlen=SEEN_BATCHES))
        if batch is not None and batch in seen:
            return 200, {"ok": True, "accepted": 0, "duplicate": True,
                         "collecting": True}
        if (self._peek(self._hours, device_id, 3600.0, now) >= MAX_BATCHES_PER_HOUR
                or self._peek(self._days, device_id, 86400.0, now) + len(events)
                > MAX_EVENTS_PER_DAY):
            return 429, {"error": "too many usage reports", "collecting": True}
        self._count(self._hours, device_id, 3600.0, now, 1)
        self._count(self._days, device_id, 86400.0, now, len(events))
        if batch is not None:
            seen.append(batch)
        accepted = dropped = 0
        for item in events:
            if not isinstance(item, dict):
                dropped += 1
                continue
            props = clean_event(item.get("event"), item.get("props"))
            if props is None:
                dropped += 1
                continue
            age = item.get("age_ms")
            if isinstance(age, bool) or not isinstance(age, (int, float)) \
                    or (isinstance(age, float) and not math.isfinite(age)) or age < 0:
                age = 0
            if age > MAX_EVENT_AGE_SECONDS * 1000:
                dropped += 1
                continue
            at = now - float(age) / 1000.0
            try:
                ok = track(item["event"], props, source=source, at=at)
            except Exception:  # noqa: BLE001 - one bad note never fails the bundle
                ok = False
            if ok:
                accepted += 1
            else:
                dropped += 1
        return 200, {"ok": True, "accepted": accepted, "dropped": dropped,
                     "collecting": True}
