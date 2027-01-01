"""The Mac panel's own usage notes (`docs/analytics.md`, *How Dark Army
sends*): the daemon's allow-list (`panel_analytics.PANEL_EVENTS`), the route,
the hold's `age_ms`, the vocabulary shared with the phone, and the parity
between the Swift enums, the Python sets and `analytics/events.md`."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import analytics, panel_analytics, phone_analytics, refusals
from dark_army_daemon import api_server as api_mod
from dark_army_daemon.api_server import ApiServer, _Request

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
NOW = 1_800_000_000.0

USAGE_EVENTS = (
    "panel_screen_viewed", "panel_window_shown", "panel_window_hidden",
    "strip_menu_opened",
    "card_window_closed", "card_verb_pressed", "session_verb_pressed",
    "panel_shortcut_used", "panel_composer_closed", "settings_section_viewed",
    "pairing_window_closed",
    "setting_changed", "panel_request_failed", "panel_connection_restored",
    "panel_retry_pressed", "card_save_merged",
    "comm_message_sent", "comm_stop_pressed", "comm_link_lost_shown",
    "comm_message_changed",
    "comm_newest_pressed", "new_terminal_opened", "comm_earlier_pressed",
    "comm_completion_used", "comm_field_expanded", "comm_attach_used",
    "comm_copy_pressed", "comm_selection_copied",
    "comm_picture_opened", "panel_banner_pressed",
    "comm_banner_opened",
    "markdown_block_shown",
    "board_filter_changed",
    "talk_used", "card_change_opened", "project_selected",
    "local_model_chosen", "usage_dial_opened",
    "history_viewed", "history_range_changed", "history_finding_pressed",
    "machine_processes_expanded", "chief_opened", "delivery_opened",
    "agent_side_panel_toggled",
    "chief_status_pressed",
    "chief_ask_answered", "fleet_map_portrait_pressed",
    "dashboard_item_pressed", "costs_pressed", "work_road_pressed",
    "comm_ask_dock_shown", "comm_mic_used", "comm_message_rescued", "comm_fold_expanded",
    "comm_card_action",
    "chief_team_shown", "chief_team_pressed", "chief_chip_pressed",
    "page_link_shown", "page_copy_opened", "page_emails_copied",
    "panel_undo_pressed",
    "document_text_copied",
    "settings_question_answered",
    "first_hour_pressed",
)
EXISTING_EVENTS = (
    "panel_opened", "board_viewed", "composer_opened", "settings_opened",
    "card_window_opened", "card_agent_opened", "terminals_toggled",
    "permission_answer_pressed",
    "ask_answered_in_place",
    "account_handoff_switched", "autopilot_fix_pressed",
    "hard_rules_opened",
)

#: One valid property set per event.
VALID = {
    "panel_opened": {"ui_look": "glass"}, "board_viewed": {}, "composer_opened": {},
    "settings_opened": {}, "card_window_opened": {"column": "backlog"},
    "card_agent_opened": {"door": "chat", "from": "top_bar", "column": "in_progress"},
    "terminals_toggled": {"open": True},
    "project_selected": {"waiting": True, "working": False},
    "permission_answer_pressed": {"allow": False},
    "ask_answered_in_place": {"where": "band", "kind": "question",
                              "via": "key", "outcome": "sent"},
    "account_handoff_switched": {"on": True},
    "autopilot_fix_pressed": {"ok": True},
    "machine_processes_expanded": {"kind": "app", "sort": "ram"},
    "hard_rules_opened": {"via": "goal_card", "prose_only": 3},
    "local_model_chosen": {"surface": "terminal"},
    "panel_screen_viewed": {
        "screen": "board", "previous": "detail_terminal", "rail": "agents",
        "via": "key", "ended": "screen", "duration_seconds": 30,
        "arrow_moves": 4},
    "strip_menu_opened": {"count": 3, "answerable": 2},
    "panel_window_shown": {"how": "toggle", "cold": True},
    "panel_window_hidden": {"how": "escape", "duration_seconds": 600},
    "card_window_closed": {"column": "done", "duration_seconds": 12, "verbs": 2},
    "card_verb_pressed": {"verb": "start", "via": "tile", "column": "backlog",
                          "card_source": "analytics"},
    "board_filter_changed": {"facet": "source", "value": "analytics",
                             "on": True, "active": 2},
    "session_verb_pressed": {"verb": "stop", "via": "button"},
    "panel_shortcut_used": {"shortcut": "open_palette"},
    "panel_composer_closed": {
        "outcome": "kept_draft", "prepared": True, "resumed": False,
        "failed_saves": 1, "duration_seconds": 40},
    "settings_question_answered": {"question": "unpair", "answer": "keep"},
    "settings_section_viewed": {"section": "models", "via": "sidebar",
                                "duration_seconds": 9},
    "pairing_window_closed": {"outcome": "ran_out", "typed": True, "codes": 2},
    "setting_changed": {"setting": "set_board_sort", "control": "pick",
                        "on": False, "where": "view_menu", "choice": "name"},
    "panel_request_failed": {"kind": "board_start", "write": True,
                             "reason": "conflict", "refusal": "busy"},
    "panel_retry_pressed": {"kind": "board_dispatch", "refusal": "stale"},
    "card_save_merged": {"outcome": "merged"},
    "panel_connection_restored": {"duration_seconds": 60, "failed": 2},
    "comm_message_sent": {"surface": "mac", "target": "agent", "chars_bucket": "lt_200"},
    "comm_stop_pressed": {"surface": "mac"},
    "comm_newest_pressed": {"surface": "mac", "kind": "new",
                            "distance": "far", "via": "key"},
    "comm_earlier_pressed": {"surface": "mac", "page": 2},
    "chief_status_pressed": {"surface": "mac"},
    "chief_chip_pressed": {"surface": "mac", "chip": "go"},
    "comm_link_lost_shown": {"surface": "mac"},
    "comm_message_changed": {"surface": "mac", "outcome": "shown",
                             "chars_bucket": "lt_800"},
    "comm_completion_used": {"kind": "slash"},
    "comm_field_expanded": {"surface": "agent"}, "comm_attach_used": {"how": "file"},
    "comm_copy_pressed": {"surface": "mac", "what": "markdown"},
    "comm_picture_opened": {"surface": "mac", "from": "person", "action": "large"},
    "comm_fold_expanded": {"surface": "mac", "kind": "briefing"},
    "comm_card_action": {"surface": "mac", "kind": "work", "action": "open_board"},
    "comm_selection_copied": {"surface": "mac", "messages": 3, "via": "drag"},
    "comm_banner_opened": {"surface": "mac", "state": "running"},
    "markdown_block_shown": {"kind": "chart", "drawn": "native"},
    "talk_used": {"outcome": "picked", "opened": True, "target": "chief"},
    "comm_ask_dock_shown": {"surface": "mac", "kind": "question", "chief": True},
    "comm_mic_used": {"outcome": "kept", "target": "lead"},
    "comm_message_rescued": {"action": "retry", "reason": "refused"},
    "card_change_opened": {"is_test": True, "position": 0, "tests": 3},
    "usage_dial_opened": {"provider": "codex", "pinned": True, "worst": "tight",
                          "where": "top_bar"},
    "history_viewed": {"range": "30d", "findings": 4, "headline": "wait"},
    "history_range_changed": {"range": "7d"},
    "history_finding_pressed": {"kind": "unmerged", "verb": "review_merge_all"},
    "chief_opened": {"surface": "rail"},
    "delivery_opened": {"surface": "rail"},
    "agent_side_panel_toggled": {"agent": "scout", "open": True, "surface": "mac"},
    "chief_ask_answered": {"via": "option"},
    "fleet_map_portrait_pressed": {"tier": "chief", "ring": "working",
                                   "tab": "main"},
    "chief_team_shown": {"middle": "chat", "waiting": True, "needs_you": 1,
                         "on_cards": 3, "others": 1, "idle": 2},
    "chief_team_pressed": {"target": "card_restart"},
    "dashboard_item_pressed": {"place": "review_cell", "verb": "review_merge"},
    "costs_pressed": {"verb": "open", "level": "role", "role": "checks",
                      "range": "today"},
    "work_road_pressed": {"stage": "merge", "verb": "open", "slow": True},
    "page_link_shown": {"place": "plan", "has_copy": True},
    "page_copy_opened": {"place": "chat", "ok": True},
    "page_emails_copied": {"place": "instructions", "count": 3},
    "panel_undo_pressed": {"action": "answer"},
    "document_text_copied": {"reader": "plan", "paragraphs": 4},
    "new_terminal_opened": {"place": "top_bar"},
    "first_hour_pressed": {"what": "first_agent", "agent": "scout"},
    "panel_banner_pressed": {"banner": "not_answering", "verb": "fix"},
}

FORGED = {"project": "dark-army", "title": "fix login", "root": "/Users/x/repo"}


class _Daemon:
    """A stub daemon holding a real `Analytics` with a list-appending sender."""

    def __init__(self, tmp_path: Path):
        cfg = tmp_path / "analytics.json"
        cfg.write_text(json.dumps({"project_api_key": "phc_test"}))
        self.sent: list = []
        self.calls: list = []
        self.tracker = analytics.Analytics(
            cfg, tmp_path / "analytics-id", enabled=True, version="9.9.9",
            sender=lambda url, payload: self.sent.append(payload))

    def track_event(self, event, props=None, source="daemon", at=None):
        self.calls.append((event, props, source, at))
        return self.tracker.track(event, props, source=source, at=at)

    def rows(self) -> list:
        self.tracker.flush()
        return [row for payload in self.sent for row in payload["batch"]]


def _post(token, body):
    headers = {"content-type": "application/json", "x-bob-token": token}
    return _Request("POST", "/api/action", {}, headers, json.dumps(body).encode())


def _server(daemon):
    server = ApiServer(daemon)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def _send(server, event, props=None, **extra):
    body = {"action": "track_event", "event": event, **extra}
    if props is not None:
        body["props"] = props
    status, _ctype, raw = server._route(_post("desk-secret", body))
    assert status == 200
    return json.loads(raw)


def test_a_day_of_panel_events_reaches_the_sender_as_panel_with_nothing_typed(tmp_path):
    daemon = _Daemon(tmp_path)
    server = _server(daemon)
    for event in USAGE_EVENTS:
        assert _send(server, event, {**VALID[event], **FORGED})["queued"] is True
    rows = daemon.rows()
    assert [row["event"] for row in rows] == list(USAGE_EVENTS)
    for row in rows:
        props = row["properties"]
        assert props["source"] == "panel" and props["platform"] == "macos"
        listed = set(panel_analytics.PANEL_EVENTS[row["event"]]) | {
            "app", "app_version", "platform", "source", "build",
            "$process_person_profile", "distinct_id"}
        assert set(props) <= listed
        own = {k: v for k, v in props.items()
               if k in panel_analytics.PANEL_EVENTS[row["event"]]}
        assert own == VALID[row["event"]]
        for key in FORGED:
            assert key not in props


# The usage events are checked with the same properties, through the server, in
# `test_a_day_of_panel_events_reaches_the_sender_as_panel_with_nothing_typed`.
@pytest.mark.parametrize("event", EXISTING_EVENTS)
def test_each_listed_event_is_admitted_with_its_listed_props(event):
    assert panel_analytics.admit(event, VALID[event]) == VALID[event]
    assert set(panel_analytics.PANEL_EVENTS) == set(EXISTING_EVENTS) | set(USAGE_EVENTS)


@pytest.mark.parametrize("event", ["daemon_started", "phone_screen_viewed",
                                   "nonsense_event", "", None])
def test_an_unlisted_event_is_never_queued_or_passed_to_the_daemon(tmp_path, event):
    daemon = _Daemon(tmp_path)
    server = _server(daemon)
    body = {"action": "track_event", "event": event, "props": {"a": 1}}
    status, _ctype, raw = server._route(_post("desk-secret", body))
    assert status == 200 and json.loads(raw) == {"ok": True, "queued": False}
    assert daemon.calls == []


def test_values_outside_the_lists_are_dropped_and_ranges_clamped():
    admit = panel_analytics.admit
    assert admit("ask_answered_in_place", {"kind": "decision"}) == {"kind": "decision"}
    assert admit("panel_screen_viewed", {"screen": "settings"}) == {}
    assert admit("panel_screen_viewed", {"screen": "dark army"}) == {}
    assert admit("panel_window_shown", {"how": "toggle", "cold": "yes"}) == {"how": "toggle"}
    assert admit("panel_window_hidden", {"duration_seconds": "9"}) == {}
    assert admit("panel_window_hidden", {"duration_seconds": True}) == {}
    assert admit("panel_window_hidden", {"duration_seconds": float("nan")}) == {}
    assert admit("panel_screen_viewed", {"duration_seconds": 999999}) == {"duration_seconds": 3600}
    assert admit("panel_screen_viewed", {"duration_seconds": -5}) == {"duration_seconds": 0}
    assert admit("panel_screen_viewed", {"duration_seconds": 12.9}) == {"duration_seconds": 12}
    assert admit("panel_composer_closed", {"failed_saves": 99}) == {"failed_saves": 20}
    # An identifier with a separator is not a code identifier: read as `other`.
    assert admit("setting_changed", {"setting": "submenu:project:/x"}) == {"setting": "other"}
    assert admit("setting_changed", {"setting": "Board"}) == {"setting": "other"}
    assert admit("panel_request_failed", {"kind": "/Users/x/repo"}) == {"kind": "other"}
    assert admit("setting_changed", {"setting": 7}) == {}
    assert admit("setting_changed", {"setting": "a" * 49}) == {"setting": "other"}
    assert admit("setting_changed", "not a dict") == {}


def test_card_change_opened_takes_three_props_and_drops_the_rest():
    admit = panel_analytics.admit
    assert admit("card_change_opened", {"is_test": False, "position": 4, "tests": 2,
                                        "path": "a/b.py"}) == {
        "is_test": False, "position": 4, "tests": 2}
    assert admit("card_change_opened", {"position": 9999, "tests": -3}) == {
        "position": 200, "tests": 0}
    assert admit("card_change_opened", {"is_test": "yes"}) == {}


def test_papercut_is_an_allowed_filter_value_and_card_source():
    admit = panel_analytics.admit
    assert admit("board_filter_changed", {"facet": "source", "value": "papercut"}) \
        == {"facet": "source", "value": "papercut"}
    assert admit("card_verb_pressed", {"card_source": "papercut"}) \
        == {"card_source": "papercut"}
    assert admit("board_filter_changed", {"facet": "source", "value": "papercuts!"}) \
        == {"facet": "source"}
    assert admit("card_verb_pressed", {"card_source": "bogus"}) == {}


def test_a_project_slug_that_clean_props_would_keep_is_dropped_here():
    assert analytics.clean_props({"column": "dark-army"}) == {"column": "dark-army"}
    assert panel_analytics.admit("card_window_opened", {"column": "dark-army"}) == {}


def test_age_ms_dates_a_held_event_and_is_capped_at_an_hour(tmp_path, monkeypatch):
    assert panel_analytics.event_time(2500, now=NOW) == NOW - 2.5
    assert panel_analytics.event_time(9_999_999_999, now=NOW) == NOW - 3600
    assert panel_analytics.event_time(0, now=NOW) == NOW
    for bad in (None, -1, "5", True, float("nan"), float("inf")):
        assert panel_analytics.event_time(bad, now=NOW) is None
    monkeypatch.setattr(api_mod.time, "time", lambda: NOW)
    daemon = _Daemon(tmp_path)
    server = _server(daemon)
    _send(server, "panel_opened", None, age_ms=4000)
    _send(server, "panel_opened", None, age_ms=-7)
    _send(server, "panel_opened", None)
    assert daemon.calls[0][3] == NOW - 4.0
    assert daemon.calls[1][3] is None and daemon.calls[2][3] is None


def test_the_session_token_is_refused_and_the_verb_is_on_no_other_door():
    daemon = _Daemon(Path("/nonexistent")) if False else None
    server = _server(object())
    body = {"action": "track_event", "event": "panel_opened"}
    status, _ctype, _raw = server._route(_post("session-secret", body))
    assert status == 403
    assert daemon is None
    assert "track_event" not in ApiServer.LAN_ACTIONS
    assert "track_event" not in ApiServer.REMOTE_ACTIONS
    assert "track_event" not in api_mod.SESSION_ACTIONS


def test_the_vocabulary_is_the_phones():
    panel = panel_analytics.PANEL_EVENTS
    phone = phone_analytics.PHONE_EVENTS
    assert panel["panel_request_failed"]["reason"] == phone["phone_request_failed"]["reason"]
    assert panel["panel_composer_closed"]["outcome"] <= phone["phone_composer_closed"]["outcome"]
    assert panel["card_window_opened"]["column"] == phone["phone_card_opened"]["column"]


def _tracked_literals() -> set:
    found = set()
    for path in PANEL.glob("*.swift"):
        found |= set(re.findall(r'\btrack\(\s*"([a-z_]+)"', path.read_text()))
    return found


def test_every_panel_track_literal_has_a_schema_row():
    literals = _tracked_literals()
    keys = set(panel_analytics.PANEL_EVENTS)
    assert literals == keys, (
        "a track(\"…\") literal under panel/Sources/BobPanel needs its row in "
        "host/dark_army_daemon/panel_analytics.PANEL_EVENTS (the daemon drops "
        f"an event it does not list): missing {sorted(literals - keys)}, "
        f"unsent {sorted(keys - literals)}")


def _swift_enum(name: str) -> set:
    text = (PANEL / "PanelUsageRules.swift").read_text()
    body = re.search(r"enum %s: String \{\n(.*?)\n\}" % name, text, re.S)
    assert body, name
    return set(re.findall(r'case\s+`?\w+`?\s*=\s*"([a-z_]+)"', body.group(1)))


@pytest.mark.parametrize("enum,python", [
    ("PanelScreen", "PANEL_SCREENS"), ("PanelRail", "RAILS"),
    ("PanelVia", "SCREEN_VIA"), ("WindowShownHow", "WINDOW_SHOWN_HOW"),
    ("WindowHiddenHow", "WINDOW_HIDDEN_HOW"), ("CardVerbEvent", "CARD_VERBS"),
    ("CardVia", "CARD_VIA"), ("SessionVerb", "SESSION_VERBS"),
    ("SessionVia", "SESSION_VIA"), ("SettingsVia", "SETTINGS_VIA"),
    ("SettingControl", "CONTROLS"), ("PanelReadKind", "READ_KINDS"),
    ("RequestReason", "REASONS"), ("UndoAction", "UNDO_ACTIONS"),
])
def test_the_swift_enums_equal_the_python_sets(enum, python):
    assert _swift_enum(enum) == set(getattr(panel_analytics, python)), enum
    assert len(getattr(panel_analytics, python)) == len(set(getattr(panel_analytics, python)))


def test_the_settings_sections_are_the_swift_ids_plus_search():
    text = (PANEL / "SettingsSections.swift").read_text()
    line = re.search(r"case ((?:\w+, )+\w+)\n", text).group(1)
    ids = {part.strip() for part in line.split(",")}
    assert ids | {"search"} == set(panel_analytics.SETTINGS_SECTIONS)


def test_the_screens_in_the_event_rules_are_the_enum():
    rules = panel_analytics.PANEL_EVENTS["panel_screen_viewed"]
    assert rules["screen"] == frozenset(panel_analytics.PANEL_SCREENS)
    assert rules["previous"] == frozenset(panel_analytics.PANEL_SCREENS)
    assert (panel_analytics.PANEL_EVENTS["setting_changed"]["where"]
            == _swift_enum("SettingPlace"))


def test_every_panel_event_has_a_catalogue_row():
    catalogue = (ROOT / "analytics" / "events.md").read_text()
    for event in panel_analytics.PANEL_EVENTS:
        assert re.search(r"^\| `%s` \|" % event, catalogue, re.M), event


def test_the_import_sits_inside_the_track_event_branch_only():
    source = (ROOT / "host" / "dark_army_daemon" / "api_server.py").read_text()
    assert source.count("from . import panel_analytics") == 1
    head = source[:source.index("class ApiServer")]
    assert "panel_analytics" not in head
    branch = source[source.index('if action == "track_event":'):]
    assert branch.index("from . import panel_analytics") < branch.index('if action == "dismiss"')


def test_the_usage_class_sends_only_through_panel_analytics():
    source = (PANEL / "PanelUsage.swift").read_text()
    assert "URLSession" not in source and "postAny" not in source


def test_every_static_settings_action_is_a_code_identifier():
    source = (PANEL / "SettingsMenuModel.swift").read_text()
    actions = set(re.findall(r'action:\s*"([^"]+)"', source))
    assert actions
    for action in actions:
        assert panel_analytics.IDENTIFIER.match(action), action


def test_refusal_is_admitted_for_every_code_and_dropped_for_a_forged_one():
    for code in refusals.CODES + ("none",):
        assert panel_analytics.admit("panel_request_failed",
                     {"kind": "board_start", "write": True, "reason": "conflict",
                      "refusal": code})["refusal"] == code
    forged = panel_analytics.admit("panel_request_failed",
                   {"kind": "board_start", "write": True, "refusal": "rm_rf"})
    assert "refusal" not in forged
    assert panel_analytics.admit("panel_retry_pressed", {"kind": "board_dispatch", "refusal": "busy"}) == {
        "kind": "board_dispatch", "refusal": "busy"}
    assert panel_analytics.admit("card_save_merged", {"outcome": "collided"}) == {"outcome": "collided"}
    assert panel_analytics.admit("card_save_merged", {"outcome": "typed words"}) == {}


def test_the_chief_team_events_take_closed_values_only():
    admit = panel_analytics.admit
    for target in ("lead_open", "support_open", "agent_open", "finished_open",
                   "card_window", "card_restart", "terminal_jump", "band_idle",
                   "band_finished", "chat_here", "team_here"):
        assert admit("chief_team_pressed", {"target": target}) == {"target": target}
    for target in ("lead_preview", "card_open", "Delta's design"):
        assert admit("chief_team_pressed", {"target": target}) == {}
    assert admit("chief_team_shown", {
        "middle": "terminal", "waiting": False, "needs_you": 999,
        "on_cards": 999, "others": 999, "idle": 999}) == {
        "middle": "terminal", "waiting": False, "needs_you": 50,
        "on_cards": 50, "others": 50, "idle": 50}
    assert admit("chief_team_shown", {"under_way": 3}) == {}
    assert admit("chief_team_shown", {"middle": "elsewhere"}) == {}


def test_a_chief_chip_press_outside_the_list_is_dropped(tmp_path):
    daemon = _Daemon(tmp_path)
    server = _server(daemon)
    _send(server, "chief_chip_pressed", {"surface": "mac", "chip": "tidy"})
    _send(server, "chief_chip_pressed", {"surface": "mac", "chip": "waiting"})
    rows = [r for r in daemon.rows() if r["event"] == "chief_chip_pressed"]
    assert any(r["properties"].get("chip") == "waiting" for r in rows)
    assert all(r["properties"].get("chip") != "tidy" for r in rows)


@pytest.mark.parametrize("action", ["answer", "open_board", "open_agent"])
def test_the_work_card_presses_are_allowed(action):
    assert "work" in panel_analytics.COMM_CARD_KINDS
    assert action in panel_analytics.COMM_CARD_ACTIONS


def test_the_queue_moves_are_card_verbs_from_the_queue_column():
    for verb in ("queue_sooner", "queue_later", "queue_next"):
        props = {"verb": verb, "via": "drop", "column": "queue",
                 "card_source": "owner"}
        assert panel_analytics.admit("card_verb_pressed", props) == props


def test_a_new_terminal_open_names_only_where_it_was_pressed():
    admit = panel_analytics.admit
    assert admit("new_terminal_opened", {"place": "top_bar"}) == {"place": "top_bar"}
    assert admit("new_terminal_opened",
                 {"place": "dark-army", "project": "dark-army"}) == {}
