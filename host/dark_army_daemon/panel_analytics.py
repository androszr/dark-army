"""The intake rules for the Mac panel's own usage notes.

The panel posts ``track_event`` to the daemon's loopback door with the desk
token (``docs/analytics.md``). Before this module the only filter was
``analytics.clean_props``, which keeps any short enum-like string, so a
project slug or a branch name passed it. Here the **name** and every
**value** must be on a closed list: an unlisted event is dropped and never
queued, an unlisted property or value is dropped, and what is left goes
through ``clean_props`` as a second net.

Pure rules: no I/O and no import of ``daemon`` or ``api_server``. The
vocabulary is shared with ``phone_analytics`` (`reason`, `outcome`) so one
query reads both clients. Every set below is mirrored byte for byte by an
enum in ``panel/Sources/BobPanel/PanelUsageRules.swift``;
``test_panel_analytics.py`` reads that file and compares.
"""
from __future__ import annotations

import math
import re
from typing import Optional

from . import cost_breakdown
from .analytics import clean_props
from .refusals import CODES as _REFUSAL_CODES

#: Where a held event's age is capped: one hour, as the panel's hold is.
MAX_AGE_MS = 3_600_000

PANEL_SCREENS = (
    "dashboard", "board", "detail_summary", "detail_card", "detail_chat", "detail_terminal",
    "terminals", "terminals_git", "comm", "history", "reports", "library_plans",
    "library_knowledge", "library_rules", "library_magpie",
    "autopilot", "autopilot_lessons", "scouting", "agents", "test_machines",
    "costs", "other", "chief_queue",
)
RAILS = ("inbox", "agents", "map", "hidden", "chief_queue")
SCREEN_VIA = ("click", "key", "palette", "dashboard", "inbox", "banner",
              "chip", "back", "return", "launch", "menu")
SCREEN_ENDED = ("screen", "rail", "away")
WINDOW_SHOWN_HOW = ("toggle", "banner", "dock", "board_request", "launch",
                    "strip_menu", "dock_menu", "other")
WINDOW_HIDDEN_HOW = ("escape", "close", "toggle", "jump", "quit", "other")
CARD_VERBS = (
    "start", "start_here", "start_unplanned", "approve", "refine", "done", "reviewed",
    "review_merge", "review_run", "merge", "fix", "promote", "unqueue",
    "queue_sooner", "queue_later", "queue_next", "merge_next",
    "reset", "delete", "move_backlog", "move_in_progress", "undo", "ask",
    "message", "manual_passed", "manual_failed", "manual_clear",
    "start_when_planned", "start_batch", "refine_batch", "start_epic",
    "review_merge_all", "clear_done", "leave_batch", "move_prep", "move_up",
    "move_down", "copy_title", "merge_batch",
)
CARD_VIA = ("tile", "card_window", "menu", "drop", "batch", "row",
            "library",
            "context_menu", "key", "chat")
SESSION_VERBS = (
    "jump", "dismiss", "stop", "delete", "close_terminal", "low_priority",
    "switch_local",
    "reply", "answer", "inbox_dismiss", "inbox_dismiss_all",
)
SESSION_VIA = ("key", "button", "palette", "inbox")
SHORTCUTS = (
    "open", "jump", "dismiss", "stop", "retire", "wrap_up", "focus_filter",
    "clear_filter", "end_editing", "deselect", "back", "next_tab", "prev_tab",
    "toggle_keys", "open_palette", "toggle_fleet_rail", "show_summary",
    "show_card", "show_chat", "show_terminal", "close_history_run", "close_history_day",
    "leave_history", "close_report", "leave_reports", "leave_autopilot",
    "leave_scouting", "close_terminals", "close_list", "other",
    # The window's key table (`WindowCommands`, the panel). The names above
    # an older panel still sends stay accepted.
    "go_dashboard", "go_board", "go_terminals", "go_library", "go_autopilot",
    "go_history", "go_sessions", "go_test_machines", "map", "project", "all_projects",
    "pick_project", "go_chief", "go_delivery", "go_leads", "go_support",
    "go_scout", "forward",
    "next_waiting", "needs_list", "search_view", "chief_column", "sidebar",
    "text_bigger", "text_smaller", "text_actual", "full_screen", "flags",
    "manual_checks",
    "board_stage", "board_order", "board_delete", "board_look",
    "settings", "new_card", "new_terminal", "close_window", "minimise",
    "hide", "quit", "refresh", "main_press",
    # The card window's own keys.
    "card_main_verb", "card_edit", "card_save",
    "expand_field", "attach_file", "newest_message",
)
#: A banner of the window's frame and what was pressed on it
#: (`WindowBanners`).
BANNERS = ("not_answering", "cannot_start", "speed_up", "build", "phone_link",
           "not_enrolled", "notifications_off")
BANNER_VERBS = ("fix", "open_log")
SETTINGS_SECTIONS = (
    "general", "board", "accounts", "models", "projects", "devices",
    "security", "thisMac", "advanced", "search",
)
#: The Settings questions (`SettingsAsk.question`); `delete_flag` is the Flags
#: window's.
SETTINGS_QUESTIONS = (
    "unpair", "end_away", "unenrol", "install_pack", "stop_pack",
    "remove_account", "hand_off", "free_folders", "restore_settings",
    "copy_desk_key", "stop_everything", "delete_flag",
)
SETTINGS_ANSWERS = ("act", "keep")
SETTINGS_VIA = ("open", "sidebar", "key", "search", "palette")
CONTROLS = ("toggle", "pick", "action")
READ_KINDS = ("state", "events", "card", "reports", "plans", "autopilot",
              "history",
              "project_git", "scouting", "knowledge", "hard_rules")
#: The phone's set, byte for byte (``phone_analytics._REASONS``).
REASONS = ("refused", "conflict", "too_large", "rate", "server", "no_answer",
           "other")
#: The kind of refusal (`refusals.CODES`), plus `none` for a non-409.
REFUSAL_CODES = _REFUSAL_CODES + ("none",)
COMM_SURFACES = ("mac", "phone")
#: The Chief Agent's five phrases after Status & next, listed on "/"
#: (`chief.CHIEF_CHIPS`, pinned by `test_comm_rules.py`).
CHIEF_CHIP_KEYS = ("waiting", "go", "fix", "leads", "lineup")

#: The kinds of line Dark Army types itself that a chat folds
#: (`CommChat.FoldKind`, pinned by `test_comm_fold.py`).
COMM_FOLD_KINDS = ("briefing", "handoff", "milestone", "review", "wake", "nudge",
                   "account", "opening")
#: The chat cards and what may be pressed on one (`ChatCardView.swift`).
COMM_CARD_KINDS = ("briefing", "question", "answer", "handoff", "milestone", "report",
                   "work", "message")
COMM_CARD_ACTIONS = ("option", "undo", "open_card", "open_name", "copy_hash",
                     "show_all", "raw", "answer", "open_board", "open_agent",
                     "merge")
COMM_TARGETS = ("mission", "agent", "unknown")
COMM_COMPLETIONS = ("slash", "file")
#: Which Mac document reader a copy came from, in the order of the panel's
#: `DocumentProse.Reader` (plans/2026-12-21-doc-readers-select-across.md).
DOCUMENT_READERS = ("plan", "card_report", "reports_pane", "card_check",
                    "checks_window", "card_reference", "card_work")
#: How a hold of the talk shortcut ended (never the words).
TALK_OUTCOMES = ("sent", "picked", "other", "empty", "refused")
COMM_COPIES = ("reply", "markdown", "code")
CHARS_BUCKETS = ("lt_50", "lt_200", "lt_800", "gte_800")
#: What a held press taken back was for (`UndoAction`).
UNDO_ACTIONS = ("answer", "start", "done", "merge", "follow_up",
                "plan", "plan_ideas", "move", "pause", "other")
COLUMNS = ("prep", "backlog", "queue", "in_progress", "done", "other")
#: Who added a card (`card_source.SOURCES`, plus `unknown` for an older Mac).
CARD_SOURCES = ("owner", "workflow", "analytics", "papercut", "unknown")
#: Where the Hard rules window was opened from.
HARD_RULES_VIA = ("settings", "goal_card", "card_window", "maintenance",
                  "start_when_planned", "composer", "library")
#: The board filter's facets and the values a choice may name
#: (`BoardFacets.eventFacet` / `eventValue`); the phone's set, byte for byte.
FILTER_FACETS = ("source", "kind", "area", "tool", "needs_you", "clear",
                 "project", "goal")
FILTER_VALUES = (
    "owner", "workflow", "analytics", "papercut", "build", "scout", "goal",
    "backbone", "desk", "pocket", "ledger", "play", "conductor", "gate",
    "universal", "claude", "codex", "grok", "other", "none",
)

#: An action or setting name is a code identifier, never a word anybody
#: typed: lowercase, digits and ``_``, at most 48 characters.
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{1,47}$")


def _set(values) -> frozenset:
    return frozenset(values)


_SCREENS = _set(PANEL_SCREENS)
_COLUMN = _set(COLUMNS)

# A property rule is a frozenset of allowed strings, ``bool``, an inclusive
# integer range ``(low, high)`` the value is clamped into, or ``IDENTIFIER``.
PANEL_EVENTS: dict = {
    # The nine events the panel sent before the allow-list.
    # `ui_look`: glass on this launch, or the opaque Classic look (an older
    # macOS, Reduce Transparency or the Classic look switch).
    "panel_opened": {"ui_look": _set(("glass", "classic"))},
    "board_viewed": {"layout": _set(("columns", "stages", "lines"))},
    "composer_opened": {},
    "settings_opened": {},
    "card_window_opened": {"column": _COLUMN, "open_windows": (1, 10)},
    "card_agent_opened": {"door": _set(("chat", "terminal")),
                          "from": _set(("top_bar", "summary", "key")),
                          "column": _COLUMN},
    "terminals_toggled": {"open": bool},
    "panel_banner_pressed": {"banner": _set(BANNERS),
                             "verb": _set(BANNER_VERBS)},
    "project_selected": {"waiting": bool, "working": bool},
    "permission_answer_pressed": {"allow": bool},
    # A held answer from a Needs you card ended (`docs/panel-window-contract.md`,
    # *Answering in place*).
    "ask_answered_in_place": {
        "where": _set(("band", "list", "map", "queue", "agent", "chat", "menu",
                       "goal")),
        "kind": _set(("question", "permission", "choices", "queue",
                      "decision")),
        "via": _set(("key", "click")),
        "outcome": _set(("sent", "refused", "gone"))},
    "account_handoff_switched": {"on": bool},
    # A person picked the local model somewhere (`docs/local-model.md`).
    "local_model_chosen": {"surface": _set(("card", "terminal", "helpers",
                                            "goal_steps",
                                            "mission")),
                           "backend": _set(("ollama", "router"))},
    "autopilot_fix_pressed": {"ok": bool},
    # A page link drawn, its saved copy opened, the accounts' emails copied
    # (`docs/launch-accounts.md`, *A page opens for every account*).
    "page_link_shown": {"place": _set(("plan", "instructions", "chat")),
                        "has_copy": bool},
    "page_copy_opened": {"place": _set(("plan", "instructions", "chat")),
                         "ok": bool},
    "page_emails_copied": {"place": _set(("plan", "instructions", "chat")),
                           "count": (2, 5)},
    # A row of the dashboard's processes box opened to its processes
    # (`process_census.py`): which kind of row, under which sort.
    "machine_processes_expanded": {
        "kind": _set(("session", "dark_army", "app")),
        "sort": _set(("cpu", "ram", "gpu"))},
    # The Hard rules window opened (`docs/goal-readiness.md`); counts only.
    "hard_rules_opened": {"via": _set(HARD_RULES_VIA),
                          "prose_only": (0, 1000)},
    # The twelve usage events.
    "panel_screen_viewed": {
        "screen": _SCREENS, "previous": _SCREENS, "rail": _set(RAILS),
        "via": _set(SCREEN_VIA), "ended": _set(SCREEN_ENDED),
        "duration_seconds": (0, 3600), "arrow_moves": (0, 10000)},
    "panel_window_shown": {"how": _set(WINDOW_SHOWN_HOW), "cold": bool},
    # The strip's right-click menu opened (`docs/menubar-strip-contract.md`).
    "strip_menu_opened": {"count": (0, 20), "answerable": (0, 20)},
    "panel_window_hidden": {"how": _set(WINDOW_HIDDEN_HOW),
                            "duration_seconds": (0, 86400)},
    "card_window_closed": {"column": _COLUMN, "duration_seconds": (0, 3600),
                           "verbs": (0, 100), "tabs_seen": (1, 3),
                           "messages_shown": bool, "unsent_kept": bool},
    "card_verb_pressed": {"verb": _set(CARD_VERBS), "via": _set(CARD_VIA),
                          "column": _COLUMN,
                          "card_source": _set(CARD_SOURCES),
                          # With `verb=done`: the card's `being_worked`.
                          "working": bool},
    "board_filter_changed": {"facet": _set(FILTER_FACETS),
                             "value": _set(FILTER_VALUES), "on": bool,
                             "active": (0, 20)},
    "session_verb_pressed": {"verb": _set(SESSION_VERBS),
                             "via": _set(SESSION_VIA)},
    "panel_shortcut_used": {"shortcut": _set(SHORTCUTS)},
    "panel_composer_closed": {
        "outcome": _set(("saved", "kept_draft", "left")), "prepared": bool,
        "resumed": bool, "failed_saves": (0, 20),
        "duration_seconds": (0, 3600)},
    "settings_section_viewed": {"section": _set(SETTINGS_SECTIONS),
                                "via": _set(SETTINGS_VIA),
                                "duration_seconds": (0, 3600)},
    "pairing_window_closed": {
        "outcome": _set(("paired", "ran_out", "stopped", "closed")),
        "typed": bool, "codes": (0, 20)},
    "setting_changed": {"setting": IDENTIFIER, "control": _set(CONTROLS),
                        "on": bool,
                        "where": _set(("settings", "view_menu", "needs_you")),
                        "choice": _set(("score", "epic", "name", "added",
                                        "project"))},
    "settings_question_answered": {"question": _set(SETTINGS_QUESTIONS),
                                   "answer": _set(SETTINGS_ANSWERS)},
    "panel_request_failed": {"kind": IDENTIFIER, "write": bool,
                             "reason": _set(REASONS),
                             "refusal": _set(REFUSAL_CODES)},
    "panel_undo_pressed": {"action": _set(UNDO_ACTIONS)},
    "panel_retry_pressed": {"kind": IDENTIFIER,
                            "refusal": _set(REFUSAL_CODES)},
    "card_save_merged": {
        "outcome": _set(("merged", "collided", "refused_again"))},
    "comm_message_sent": {"surface": _set(COMM_SURFACES),
                          "target": _set(COMM_TARGETS),
                          "chars_bucket": _set(CHARS_BUCKETS)},
    "comm_message_changed": {"surface": _set(COMM_SURFACES),
                             "outcome": _set(("shown", "resent", "kept")),
                             "chars_bucket": _set(CHARS_BUCKETS)},
    "comm_stop_pressed": {"surface": _set(COMM_SURFACES)},
    # The New terminal window opened from the top bar's "+"
    # (`plans/2026-12-22-new-terminal-plus-in-top-bar.md`).
    "new_terminal_opened": {"place": _set(("top_bar",))},
    # The first hour (`docs/first-run-checklist.md`): the quiet terminal's
    # **Open terminal**, the setup list's **New terminal…**, **Show setup
    # again** and an agent's first **Open** (the one that names `agent`).
    "first_hour_pressed": {
        "what": _set(("quiet_terminal", "setup_terminal", "setup_again",
                      "first_agent")),
        "agent": _set(("chief", "delivery", "support", "scout"))},
    # The button over a chat scrolled up (`plans/2026-12-22-chat-holds-still.md`).
    "comm_newest_pressed": {"surface": _set(("mac",)),
                            "kind": _set(("plain", "new", "needs_ok")),
                            "distance": _set(("near", "far")),
                            "via": _set(("button", "key"))},
    # **Load more** over a chat (`plans/2026-12-31-chief-chat-stays-quick.md`);
    # `page` is which press since the chat was last at its first window.
    "comm_earlier_pressed": {"surface": _set(("mac",)), "page": (1, 20)},
    # The Chief Agent's door pressed open (`plans/2026-12-20-chief-agent.md`).
    "chief_opened": {"surface": _set(("rail", "banner", "column", "palette", "talk"))},
    # The Delivery Agent's row pressed open (`docs/delivery-lead.md`).
    "delivery_opened": {"surface": _set(("rail", "palette"))},
    "agent_side_panel_toggled": {
        "agent": _set(("delivery", "scout")), "open": bool,
        "surface": _set(("mac",))},
    # A portrait on the org chart pressed
    # (`plans/2026-12-20-map-factory-org-chart.md`); `where` tells the
    # dashboard's Map from its expanded one
    # (`plans/2026-12-21-chief-column-dashboard-map.md`).
    "fleet_map_portrait_pressed": {
        "tier": _set(("chief", "lead", "support", "agent")),
        "ring": _set(("working", "waiting", "failing", "asleep")),
        "where": _set(("dashboard", "map_full")),
        "tab": _set(("main", "extra", "none"))},
    # A row, a range or a way out pressed on the Costs page. Words from
    # closed lists only, never an amount or a name.
    "costs_pressed": {
        "verb": _set(("open", "range", "card", "history")),
        "level": _set(("role", "item")),
        "role": _set(cost_breakdown.ROLES),
        "range": _set(cost_breakdown.RANGES)},
    # A press on the dashboard's strip, its ▾ lists or its three lists
    # (`plans/2026-12-21-denser-dashboard.md`); enums only.
    "dashboard_item_pressed": {
        "place": _set(("needs_you_cell", "working_cell", "review_cell",
                       "spend_cell", "machine_cell", "needs_you_row",
                       "under_way_row", "landed_row", "list_row", "machine_hour")),
        "verb": _set(("open", "list", "scroll", "answer", "review_merge",
                      "done", "start", "hover"))},
    # A press on the Dashboard's road (`docs/fleet-map-contract.md`, *The
    # road*); `slow` says the stage was the one its headline named. `flow` is
    # the Flow view chosen and `lane` a lane pressed (`slow`: it was in
    # trouble).
    "work_road_pressed": {
        "stage": _set(("map", "prep", "queue", "building", "tests", "merge", "main")),
        "verb": _set(("open", "close", "work", "team", "board", "card", "row_verb",
                      "review_merge_all", "flow", "lane")),
        "slow": bool},
    # The fleet's tiles in the right column while his conversation is in the
    # middle (`plans/2026-12-22-fleet-tiles-in-chief-column.md`): once each
    # time the slot turns to the tiles, and every press inside it.
    "chief_team_shown": {"middle": _set(("chat", "terminal", "queue")), "waiting": bool,
                         "needs_you": (0, 50), "on_cards": (0, 50),
                         "others": (0, 50), "idle": (0, 50)},
    "chief_team_pressed": {"target": _set((
        "lead_open", "support_open", "agent_open", "finished_open",
        "card_window", "card_restart", "terminal_jump", "band_idle",
        "band_finished", "chat_here", "team_here"))},
    # The Chief Agent's one-press status check-in
    # (`plans/2026-12-20-chief-status-button.md`).
    "chief_status_pressed": {"surface": _set(COMM_SURFACES)},
    "chief_chip_pressed": {"surface": _set(COMM_SURFACES),
                           "chip": _set(CHIEF_CHIP_KEYS)},
    # A question waiting on the person, answered from the Chief Agent's
    # Actions tab (`plans/2026-12-20-chief-asks-queue.md`).
    "chief_ask_answered": {"via": _set(("option", "chat", "dismiss"))},
    "comm_link_lost_shown": {"surface": _set(COMM_SURFACES)},
    "comm_completion_used": {"kind": _set(COMM_COMPLETIONS)},
    # The one message field (`docs/comm-composer.md`).
    "comm_field_expanded": {"surface": _set(("chief", "lead", "agent"))},
    "comm_attach_used": {"how": _set(("file", "picture", "paste", "drop", "draft"))},
    # A picture in a chat opened large, or in Preview. No name, path or count.
    "comm_picture_opened": {"surface": _set(("mac",)),
                            "from": _set(("person", "agent")),
                            "action": _set(("large", "preview"))},
    "comm_copy_pressed": {"surface": _set(COMM_SURFACES),
                          "what": _set(COMM_COPIES)},
    # A folded line of Dark Army's own opened in a chat (21 Dec 2026).
    "comm_fold_expanded": {"surface": _set(("mac",)), "kind": _set(COMM_FOLD_KINDS)},
    "comm_card_action": {"surface": _set(("mac",)), "kind": _set(COMM_CARD_KINDS),
                         "action": _set(COMM_CARD_ACTIONS)},
    # Several whole messages copied from a Mac chat: drag across messages,
    # shift-click or Select All, then Copy
    # (`plans/2026-12-21-chat-select-across-lines.md`).
    "comm_selection_copied": {"surface": _set(("mac",)),
                              "messages": (1, 400),
                              "via": _set(("drag", "shift", "all"))},
    # Text copied from a document: which reader and how many lines, no words.
    "document_text_copied": {"reader": _set(DOCUMENT_READERS),
                             "paragraphs": (1, 500)},
    # An agent banner's monitor opened from the chat, with what the chat knew
    # of its helper: running, done, or unknown where nobody said.
    "comm_banner_opened": {"surface": _set(COMM_SURFACES),
                           "state": _set(("running", "done", "unknown"))},
    # A chart, compare or checklist fence drawn by the Mac: its kind, and whether
    # it drew as a picture or fell back to the ordinary code block.
    "markdown_block_shown": {"kind": _set(("chart", "compare", "checklist")),
                             "drawn": _set(("native", "fallback"))},
    "panel_connection_restored": {"duration_seconds": (0, 86400),
                                  "failed": (0, 10000)},
    # Hold to talk to Lead Agents: one per hold, never the words.
    "talk_used": {"outcome": _set(TALK_OUTCOMES), "opened": bool,
                  "target": _set(("lead", "chief"))},
    # The Chief Agent's question dock: once per question or permission shown
    # (`plans/2026-12-21-chief-voice-chat-push-to-talk.md`).
    "comm_ask_dock_shown": {"surface": _set(("mac",)),
                            "kind": _set(("question", "permission")), "chief": bool,
                            "lead": _set(("text", "thinking", "none"))},
    # One hold of a chat's microphone on the Mac.
    "comm_mic_used": {"outcome": _set(("sent", "picked", "other", "kept", "empty", "refused",
                                       "cancelled")),
                      "target": _set(("chief", "lead", "agent"))},
    # A message that was not sent, acted on above the field.
    "comm_message_rescued": {"action": _set(("retry", "edit", "remove", "sent_when_ready")),
                             "reason": _set(("refused", "unreachable", "starting"))},
    # The dashboard's usage dials and the top bar's rings: which account's
    # details were opened, where, by hover or a pinning click, and how full
    # its rings were.
    "usage_dial_opened": {"provider": _set(("claude", "codex", "grok", "other")),
                          "pinned": bool,
                          "worst": _set(("calm", "tight", "critical", "unknown")),
                          "where": _set(("dashboard", "top_bar"))},
    # A file opened in a Done card's CHANGES list: whether it is a test, its
    # listing index (tests sit lowest) and how many tests the page listed.
    "card_change_opened": {"is_test": bool, "position": (0, 200),
                           "tests": (0, 200)},
    # History's insights page (`docs/context-panel.md`, *History*): opened once
    # per visit when its answer lands, a range chip pressed, a to-do line's
    # button pressed. Closed sets mirror `insights.py`; never a card's words.
    "history_viewed": {"range": _set(("7d", "30d", "90d")), "findings": (0, 20),
                       "headline": _set(("thin", "wait", "rework", "steady"))},
    "history_range_changed": {"range": _set(("7d", "30d", "90d"))},
    "history_finding_pressed": {
        "kind": _set(("unmerged", "backlog", "second_runs", "slow_runs",
                      "compactions", "model_share")),
        "verb": _set(("review_merge_all", "mission_control", "show_cards",
                      "model_router"))},
}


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
    if rule is IDENTIFIER:
        if isinstance(value, str) and IDENTIFIER.match(value):
            return value
        return None
    if isinstance(value, str) and value in rule:
        return value
    return None


# ``setting_changed.setting`` and ``panel_request_failed.kind`` name a code
# identifier; one that fails the pattern reads as ``other`` rather than
# dropping the whole event.
_OTHER_WHEN_BAD = {("setting_changed", "setting"),
                   ("panel_request_failed", "kind")}


def admit(event, props) -> Optional[dict]:
    """The allowed properties of one panel event, or ``None`` when the name
    is not on the list (the event is never queued)."""
    rules = PANEL_EVENTS.get(event) if isinstance(event, str) else None
    if rules is None:
        return None
    out: dict = {}
    if isinstance(props, dict):
        for key, value in props.items():
            rule = rules.get(key) if isinstance(key, str) else None
            if rule is None:
                continue
            kept = _clean_value(rule, value)
            if kept is None and (event, key) in _OTHER_WHEN_BAD \
                    and isinstance(value, str):
                kept = "other"
            if kept is not None:
                out[key] = kept
    return clean_props(out)


def event_time(age_ms, *, now: float) -> Optional[float]:
    """The epoch moment a held event happened, or ``None`` when ``age_ms``
    is absent, not a number or negative. Capped at one hour."""
    if isinstance(age_ms, bool) or not isinstance(age_ms, (int, float)):
        return None
    if not math.isfinite(age_ms) or age_ms < 0:
        return None
    return now - min(age_ms, MAX_AGE_MS) / 1000.0
