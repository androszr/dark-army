"""Product analytics (`docs/analytics.md`): safe properties, the diary
mapping, the key gate, the switch, and the loopback-only door."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from dark_army_daemon import analytics, paths
from dark_army_daemon import api_server as api_mod
from dark_army_daemon.api_server import ApiServer, _Request
from dark_army_menubar import preferences


def _tracker(tmp_path: Path, key: str | None = "phc_test", enabled: bool = True):
    cfg = tmp_path / "analytics.json"
    if key is not None:
        cfg.write_text(json.dumps({"project_api_key": key, "host": "https://eu.i.posthog.com"}))
    sent: list = []
    tracker = analytics.Analytics(cfg, tmp_path / "analytics-id", enabled=enabled,
                                  sender=lambda url, payload: sent.append((url, payload)),
                                  version="9.9.9")
    return tracker, sent


def test_only_enums_numbers_and_bools_survive():
    out = analytics.clean_props({
        "tool": "claude", "title": "Fix the login page", "path": "/Users/me/x",
        "count": 3, "ratio": 0.12345, "ok": True, "nested": {"a": 1},
        "Bad Key": "x", "long": "a" * 65, "nan": float("nan"),
    })
    assert out == {"tool": "claude", "count": 3, "ratio": 0.123, "ok": True}


def test_diary_lines_map_to_named_events_with_named_details_only():
    event, props = analytics.event_from_diary("session_end", {
        "project": "secret-project", "title": "My task", "session_id": "abc",
        "detail": {"end_reason": "stop", "duration_seconds": 61.7, "cost": 1.23,
                   "provider": "claude"}})
    assert event == "session_ended"
    assert props == {"end_reason": "stop", "duration_seconds": 61, "provider": "claude"}
    assert analytics.event_from_diary("not_a_kind", {}) is None
    event, props = analytics.event_from_diary("card_dispatch_failed", {
        "detail": {"error": "another card in this project is already starting"}})
    assert event == "card_start_failed" and props == {"reason": "project_busy"}


def test_the_cleanup_card_kinds_map_and_pass_only_their_enums():
    event, props = analytics.event_from_diary("card_cleanup_filed", {
        "detail": {"mode": "merged", "door": "two-way", "title": "x y"}})
    assert (event, props) == ("cleanup_card_filed",
                              {"mode": "merged", "door": "two-way"})
    event, props = analytics.event_from_diary("card_cleanup_skipped", {
        "detail": {"reason": "run_filed", "title": "x y"}})
    assert (event, props) == ("cleanup_card_skipped", {"reason": "run_filed"})
    _event, props = analytics.event_from_diary("card_cleanup_skipped", {
        "detail": {"reason": "a sentence about /Users/x"}})
    assert props == {}
    event, props = analytics.event_from_diary("card_cleanup_failed", {
        "detail": {"reason": "refused"}})
    assert (event, props) == ("cleanup_card_failed", {"reason": "refused"})
    _event, props = analytics.event_from_diary("card_cleanup_failed", {
        "detail": {"reason": "some long sentence"}})
    assert props == {"reason": "error"}


def test_the_scrubbed_merge_text_sends_only_a_count_and_a_kind():
    event, props = analytics.event_from_diary("merge_body_scrubbed", {
        "detail": {"count": 3, "kind": "mixed", "text": "a@example.com"}})
    assert (event, props) == ("merge_text_scrubbed",
                              {"count": 3, "kind": "mixed"})


def test_the_taste_canvas_signals_pass_the_property_rules():
    event, props = analytics.event_from_diary("card_taste_canvas", {
        "detail": {"status": "new", "count": 1, "path": "taste/acme/index.html"}})
    assert event == "taste_canvas_made"
    assert props == {"status": "new", "count": 1}
    event, props = analytics.event_from_diary("card_dispatched", {
        "detail": {"tool": "claude", "taste": True}})
    assert event == "card_started" and props["taste"] is True


def test_every_diary_kind_maps_to_a_well_formed_event():
    from dark_army_daemon import event_log
    for kind in event_log.KINDS:
        name = analytics.DIARY_EVENTS.get(kind)
        assert name is not None, f"diary kind {kind} has no analytics event"
        assert analytics.EVENT_NAME.match(name)


@pytest.mark.parametrize("kind, name", [
    ("steer_cancelled", "waiting_message_cancelled"),
    ("steer_resent", "waiting_message_resent")])
def test_a_message_taken_back_or_sent_again_carries_no_property(kind, name):
    assert analytics.event_from_diary(kind, {"detail": {
        "kind": "reply", "source": "mac", "age_s": "3"}}) == (name, {})


def test_nothing_is_queued_without_a_key(tmp_path):
    tracker, sent = _tracker(tmp_path, key=None)
    assert tracker.track("card_started") is False
    assert tracker.flush() == 0 and sent == []
    assert not (tmp_path / "analytics-id").exists()


def test_a_key_sends_one_batch_with_super_properties(tmp_path):
    tracker, sent = _tracker(tmp_path)
    assert tracker.track("card_started", {"tool": "codex", "title": "words here"})
    assert tracker.track("Not An Event") is False
    assert tracker.flush() == 1
    url, payload = sent[0]
    assert url == "https://eu.i.posthog.com/batch/"
    assert payload["api_key"] == "phc_test"
    props = payload["batch"][0]["properties"]
    assert props["tool"] == "codex" and "title" not in props
    assert props["app"] == "dark-army" and props["app_version"] == "9.9.9"
    assert props["source"] == "daemon" and props["platform"] == "macos"
    distinct = props["distinct_id"]
    assert (tmp_path / "analytics-id").read_text().strip() == distinct
    assert oct((tmp_path / "analytics-id").stat().st_mode & 0o777) == "0o600"


def test_switching_off_drops_the_queue_and_stops_tracking(tmp_path):
    tracker, sent = _tracker(tmp_path)
    tracker.track("card_started")
    tracker.set_enabled(False)
    assert tracker.track("card_started") is False
    assert tracker.flush() == 0 and sent == []


def test_the_environment_kill_switch(tmp_path, monkeypatch):
    tracker, _sent = _tracker(tmp_path)
    monkeypatch.setenv("DARK_ARMY_ANALYTICS", "0")
    assert tracker.track("card_started") is False


def test_a_plain_http_host_is_refused(tmp_path):
    tracker, sent = _tracker(tmp_path)
    (tmp_path / "analytics.json").write_text(json.dumps(
        {"project_api_key": "phc_x", "host": "http://evil.example"}))
    tracker.reload()
    tracker.track("card_started")
    assert tracker.flush() == 0 and sent == []


def test_a_failing_send_never_raises(tmp_path):
    cfg = tmp_path / "analytics.json"
    cfg.write_text(json.dumps({"project_api_key": "phc_test"}))

    def boom(url, payload):
        raise OSError("offline")

    tracker = analytics.Analytics(cfg, tmp_path / "id", sender=boom)
    tracker.track("card_started")
    assert tracker.flush() == 0


def test_the_worker_starts_and_stops(tmp_path):
    tracker, sent = _tracker(tmp_path)
    tracker.start()
    tracker.track("daemon_started")
    tracker.stop(flush=True)
    assert sent and sent[-1][1]["batch"][0]["event"] == "daemon_started"


def test_the_files_are_private_and_the_preference_has_a_default():
    assert paths.ANALYTICS_NAME in paths._PRIVATE_FILES
    assert paths.ANALYTICS_ID_NAME in paths._PRIVATE_FILES
    assert preferences.DEFAULTS["analytics_enabled"] is True


class _Daemon:
    def __init__(self):
        self.calls: list = []

    def track_event(self, event, props=None, source="daemon", at=None):
        self.calls.append((event, props, source))
        return True


def _post(token, body):
    headers = {"content-type": "application/json"}
    if token:
        headers["x-bob-token"] = token
    return _Request("POST", "/api/action", {}, headers, json.dumps(body).encode())


def _server(daemon):
    server = ApiServer(daemon)
    server.token = "desk-secret"
    server.session_token = "session-secret"
    return server


def test_the_panel_posts_with_the_desk_token_only():
    daemon = _Daemon()
    server = _server(daemon)
    body = {"action": "track_event", "event": "settings_opened", "props": {"open": True}}  # `open` is not listed
    status, _ctype, raw = server._route(_post("desk-secret", body))
    assert status == 200 and json.loads(raw)["queued"] is True
    # The panel's allow-list drops `open`: settings_opened takes no properties.
    assert daemon.calls == [("settings_opened", {}, "panel")]
    status, _ctype, _raw = server._route(_post("session-secret", body))
    assert status == 403
    assert len(daemon.calls) == 1


def test_track_event_is_on_no_phone_or_session_door():
    assert "track_event" not in ApiServer.LAN_ACTIONS
    assert "track_event" not in ApiServer.REMOTE_ACTIONS
    assert "track_event" not in api_mod.SESSION_ACTIONS


def test_a_phone_press_is_counted_by_name_and_door():
    daemon = _Daemon()
    server = _server(daemon)
    server._track_phone_action("board_dispatch", 200, ApiServer.LAN_ACTIONS)
    server._track_phone_action("board_dispatch", 409, ApiServer.REMOTE_ACTIONS)
    assert daemon.calls == [
        ("phone_action_sent", {"action": "board_dispatch", "ok": True, "status": 200}, "phone_home"),
        ("phone_action_sent", {"action": "board_dispatch", "ok": False, "status": 409,
                              "refusal_code": "none"}, "phone_away"),
    ]


def test_at_stamps_a_millisecond_timestamp_and_none_keeps_the_old_format(tmp_path):
    tracker, _sent = _tracker(tmp_path)
    tracker.track("card_started")
    tracker.track("phone_refreshed", {"screen": "board"}, source="phone_home", at=1_800_000_000.25)
    tracker.flush()
    rows = _sent[0][1]["batch"]
    import re
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", rows[0]["timestamp"])
    assert rows[1]["timestamp"] == "2027-01-15T08:00:00.250Z"


def test_a_phone_chat_press_is_counted_without_its_words():
    import base64
    daemon = _Daemon()
    daemon.mission_snapshot = lambda: {"session_id": "mc"}
    server = _server(daemon)
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "mc", "text": "hello there"})
    server._track_phone_action("terminal_input", 200, ApiServer.REMOTE_ACTIONS,
                               {"session_id": "x", "bytes": base64.b64encode(b"\x1b").decode()})
    server._track_phone_action("terminal_input", 409, ApiServer.LAN_ACTIONS,
                               {"session_id": "x", "text": "refused"})
    names = [(c[0], c[1], c[2]) for c in daemon.calls if c[0].startswith("comm_")]
    assert names == [
        ("comm_message_sent", {"surface": "phone", "target": "mission", "chars_bucket": "lt_50"}, "phone_home"),
        ("comm_stop_pressed", {"surface": "phone"}, "phone_away"),
    ]


def test_the_partner_diary_kinds_map_and_keep_only_enums_and_numbers():
    event, props = analytics.event_from_diary("card_partner_switched", {
        "detail": {"state": "on", "tool": "claude", "title": "secret"}})
    assert event == "card_partner_switched"
    assert props == {"state": "on", "tool": "claude"}
    event, props = analytics.event_from_diary("card_partner_handoffs", {
        "detail": {"count": 3, "done": 2, "stuck": 1, "budget": 0, "failed": 0,
                   "refused": 0, "turns": 84, "cost_bucket": "under_0_50",
                   "opted_in": True, "report": "words", "cost_usd": 0.41}})
    assert event == "card_partner_handoffs_recorded"
    assert props == {"count": 3, "done": 2, "stuck": 1, "budget": 0, "failed": 0,
                     "refused": 0, "turns": 84, "cost_bucket": "under_0_50",
                     "opted_in": True}


def test_a_partner_cost_amount_is_never_a_property_key():
    assert "cost_usd" not in analytics.DIARY_DETAIL_KEYS
    _event, props = analytics.event_from_diary("card_partner_handoffs", {
        "detail": {"count": 1, "cost_bucket": "a spaced sentence of words"}})
    assert "cost_bucket" not in props


def test_handoff_tries_and_step_are_sent():
    event, props = analytics.event_from_diary("session_handoff_failed", {
        "detail": {"reason": "person_typed", "tries": 2, "step": "spawn",
                   "title": "x y"}})
    assert event == "session_handoff_failed"
    assert props["tries"] == 2 and props["step"] == "spawn"
    assert props["reason"] == "person_typed" and "title" not in props
    _event, props = analytics.event_from_diary("session_handed_off", {
        "detail": {"kind": "card", "mode": "five_hour", "tries": 3,
                   "duration_seconds": 12.7}})
    assert props["tries"] == 3 and props["duration_seconds"] == 12


def test_the_loop_kinds_map_and_an_unknown_refusal_reason_sends_other():
    from dark_army_daemon import loops
    assert analytics.DIARY_EVENTS["loop_renewed"] == "loop_renewed"
    assert analytics.DIARY_EVENTS["loop_lapsed"] == "loop_lapsed"
    assert analytics.DIARY_EVENTS["loop_reading"] == "loop_reading_taken"
    assert analytics.DIARY_EVENTS["loop_card_refused"] == "loop_card_refused"
    for reason in loops.REFUSAL_REASONS:
        event, props = analytics.event_from_diary(
            "loop_card_refused", {"detail": {"reason": reason}})
        assert event == "loop_card_refused" and props == {"reason": reason}
    event, props = analytics.event_from_diary(
        "loop_card_refused", {"detail": {"reason": "Back in line — x is 2"}})
    assert props == {"reason": "other"}
    event, props = analytics.event_from_diary(
        "loop_reading", {"detail": {"kind": "silent_events", "count": 4,
                                    "reason": "words", "path": "/p"}})
    assert event == "loop_reading_taken"
    assert props == {"kind": "silent_events", "count": 4}
    event, props = analytics.event_from_diary(
        "loop_renewed", {"detail": {"status": "lapsed"}})
    assert (event, props) == ("loop_renewed", {"status": "lapsed"})
    event, props = analytics.event_from_diary(
        "loop_lapsed", {"detail": {"count": 2}})
    assert (event, props) == ("loop_lapsed", {"count": 2})


def test_the_chief_status_press_is_counted_at_the_sealed_door():
    from dark_army_daemon import chief
    daemon = _Daemon()
    daemon.mission_snapshot = lambda: {"session_id": "mc"}
    server = _server(daemon)
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "bob", "text": chief.STATUS_LINE})
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "bob", "text": "Status and next steps"})
    pressed = [(c[0], c[1]) for c in daemon.calls if c[0] == "chief_status_pressed"]
    assert pressed == [("chief_status_pressed", {"surface": "phone"})]


def test_the_procedure_pair_survives_the_diary_mapping_as_enums():
    event, props = analytics.event_from_diary("card_work_recorded", {
        "detail": {"files": 3, "procedure": "some_missed",
                   "procedure_missed": "impact_before_edit"}})
    assert event == "card_work_recorded"
    assert props["procedure"] == "some_missed"
    assert props["procedure_missed"] == "impact_before_edit"
    _event, props = analytics.event_from_diary("card_work_recorded", {
        "detail": {"procedure": "a spaced sentence of words"}})
    assert "procedure" not in props
    proven = {"tests_new": 7, "tests_proven": 6, "tests_weak": 1,
              "mistakes": 5, "caught": 4}
    _event, props = analytics.event_from_diary("card_work_recorded",
                                               {"detail": proven})
    assert {k: props[k] for k in proven} == proven


def test_each_chief_chip_is_counted_at_the_sealed_door():
    from dark_army_daemon import chief
    daemon = _Daemon()
    daemon.mission_snapshot = lambda: {"session_id": "mc"}
    server = _server(daemon)
    for key, _label, line in chief.CHIEF_CHIPS:
        server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                                   {"session_id": "bob", "text": line})
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "bob", "text": chief.STATUS_LINE})
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "bob", "text": "Go"})
    server._track_phone_action("terminal_input", 200, ApiServer.LAN_ACTIONS,
                               {"session_id": "bob",
                                "text": chief.CHIEF_CHIPS[0][2] + " please"})
    chips = [(c[0], c[1]) for c in daemon.calls if c[0] == "chief_chip_pressed"]
    assert chips == [("chief_chip_pressed", {"surface": "phone", "chip": key})
                     for key, _l, _q in chief.CHIEF_CHIPS]
    status = [c for c in daemon.calls if c[0] == "chief_status_pressed"]
    assert len(status) == 1


def test_handoff_busy_retries_is_sent():
    for kind in ("session_handoff_failed", "session_handed_off"):
        _event, props = analytics.event_from_diary(kind, {
            "detail": {"reason": "launch_refused", "tries": 3,
                       "busy_retries": 2, "step": "spawn"}})
        assert props["busy_retries"] == 2


def test_a_start_refused_for_an_occupied_folder_has_its_own_reason():
    from dark_army_daemon import dispatch
    assert analytics.refusal_reason(
        dispatch.FOLDER_OCCUPIED_REFUSAL) == "folder_occupied"


@pytest.mark.parametrize("reason,sent", [
    ("force_quit", "force_quit"), ("idle", "idle"),
    ("At 00:24 Google Chrome was force-quit", "unknown"), (None, "unknown"),
])
def test_a_terminal_keeper_stop_sends_its_cause_and_nothing_private(reason, sent):
    event, props = analytics.event_from_diary("terminal_host_stopped", {
        "detail": {"reason": reason, "count": 10, "via": "live", "signal": 9,
                   "exit_code": None, "app_name": "Google Chrome",
                   "when": "00:24"}})
    assert event == "terminal_host_stopped"
    assert props == {"reason": sent, "count": 10, "via": "live"}


def test_a_merge_check_says_how_much_it_did_not_repeat():
    assert {"rerun_tests", "carried_suites"} <= analytics.DIARY_DETAIL_KEYS


def test_session_moved_early_is_mapped():
    detail = {"kind": "chief", "outcome": "failed", "window": "five_hour",
              "margin": 41, "tries": 2, "reason": "turn_running"}
    event, props = analytics.event_from_diary("session_moved_early",
                                              {"detail": detail})
    assert event == "session_moved_early" and props == detail
    _event, props = analytics.event_from_diary(
        "session_moved_early", {"detail": {**detail, "reason": "surprise"}})
    assert props["reason"] == "other"
    _event, props = analytics.event_from_diary(
        "session_moved_early", {"detail": {"outcome": "moved"}})
    assert props == {"outcome": "moved"}
