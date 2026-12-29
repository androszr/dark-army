"""The phone's own usage notes (`docs/transport-contract.md`, *The phone's
usage rides a sealed kind*): the intake rules, the sealed `analytics` kind
on both doors, consent, bounds, the snapshot bool, and the parity between
the Swift lists, the Python lists and `analytics/events.md`."""
from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
import uuid
from pathlib import Path

import pytest

from dark_army_daemon import analytics, devices, paths, phone_analytics, refusals, relay
from dark_army_daemon import api_server as api_mod
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon import BobDaemon

ROOT = Path(__file__).resolve().parents[2]
NOW = 1_800_000_000.0


class _Daemon:
    """A stub daemon holding a real `Analytics` with a list-appending sender."""

    def __init__(self, tmp_path: Path, *, key="phc_test", enabled=True):
        cfg = tmp_path / "analytics.json"
        if key is not None:
            cfg.write_text(json.dumps({"project_api_key": key}))
        self.sent: list = []
        self.tracker = analytics.Analytics(
            cfg, tmp_path / "analytics-id", enabled=enabled, version="9.9.9",
            sender=lambda url, payload: self.sent.append(payload))
        self._remote_activity: list = []

    def phone_analytics_collecting(self) -> bool:
        return self.tracker.active()

    def track_event(self, event, props=None, source="daemon", at=None):
        return self.tracker.track(event, props, source=source, at=at)

    def rows(self) -> list:
        self.tracker.flush()
        return [row for payload in self.sent for row in payload["batch"]]


def _send(daemon, events, *, away=False, batch=None, device="phone-1", srv=None):
    srv = srv or ApiServer(daemon)
    actions = srv.REMOTE_ACTIONS if away else srv.LAN_ACTIONS
    payload = {"batch": batch or str(uuid.uuid4()), "events": events}
    status, ctype, body = asyncio.run(srv._sealed_run(
        "analytics", payload, device, actions=actions,
        check_lease=away, record=away))
    return status, json.loads(body), srv


def _note(event="phone_screen_viewed", **props):
    base = {"screen": "board", "previous": "fleet", "via": "tap",
            "duration_seconds": 12}
    return {"event": event, "props": props or base, "age_ms": 0}


def test_a_home_batch_reaches_the_sender_as_ios_phone_home(tmp_path):
    daemon = _Daemon(tmp_path)
    status, reply, _ = _send(daemon, [_note()])
    assert status == 200 and reply["accepted"] == 1 and reply["collecting"] is True
    row = daemon.rows()[0]
    props = row["properties"]
    assert row["event"] == "phone_screen_viewed"
    assert props["platform"] == "ios" and props["source"] == "phone_home"
    assert props["distinct_id"] == daemon.tracker.distinct_id()
    assert props["screen"] == "board" and props["duration_seconds"] == 12


def test_the_same_batch_away_is_phone_away(tmp_path):
    daemon = _Daemon(tmp_path)
    status, reply, _ = _send(daemon, [_note()], away=True)
    assert status == 200 and reply["accepted"] == 1
    assert daemon.rows()[0]["properties"]["source"] == "phone_away"


def test_forged_names_and_free_text_never_reach_the_sender(tmp_path):
    daemon = _Daemon(tmp_path)
    forged = [{"event": name, "props": {"screen": "board"}, "age_ms": 0}
              for name in ("daemon_started", "card_merged", "settings_opened",
                           "phone_action_sent", "made_up_event")]
    forged.append(_note(screen="Fix the login page", previous="fleet", via="tap"))
    status, reply, _ = _send(daemon, forged + [_note()])
    assert status == 200 and reply["dropped"] >= 5
    rows = daemon.rows()
    assert [r["event"] for r in rows if r["event"] != "phone_screen_viewed"] == []
    blob = json.dumps(rows)
    assert "Fix the login" not in blob and "daemon_started" not in blob
    for row in rows:
        assert row["properties"].get("screen") != "Fix the login page"
    assert "Fix" not in json.dumps(reply)


def test_unlisted_properties_bad_values_and_ranges(tmp_path):
    daemon = _Daemon(tmp_path)
    events = [
        {"event": "phone_app_opened", "props": {"entry": "widget", "cold": "yes", "extra": "x"}},
        {"event": "phone_app_opened", "props": {"entry": "rm_rf", "cold": True}},
        {"event": "phone_app_opened", "props": {"entry": "has space", "cold": False}},
        {"event": "phone_screen_viewed",
         "props": {"screen": "board", "duration_seconds": 999999}},
        {"event": "phone_connection_restored",
         "props": {"door": "home", "duration_seconds": -5, "attempts": 3.7}},
    ]
    status, reply, _ = _send(daemon, events)
    assert status == 200 and reply["accepted"] == 5
    rows = [r["properties"] for r in daemon.rows()]
    assert rows[0]["entry"] == "widget" and "cold" not in rows[0] and "extra" not in rows[0]
    assert "entry" not in rows[1] and rows[1]["cold"] is True
    assert "entry" not in rows[2]
    assert rows[3]["duration_seconds"] == 3600
    assert rows[4]["duration_seconds"] == 0 and rows[4]["attempts"] == 3


def test_papercut_is_an_allowed_filter_value(tmp_path):
    daemon = _Daemon(tmp_path)
    events = [
        {"event": "phone_board_filter_changed",
         "props": {"facet": "source", "value": "papercut", "on": True}},
        {"event": "phone_board_filter_changed",
         "props": {"facet": "source", "value": "not-a-source", "on": True}},
    ]
    status, reply, _ = _send(daemon, events)
    assert status == 200 and reply["accepted"] == 2
    rows = [r["properties"] for r in daemon.rows()]
    assert rows[0]["value"] == "papercut"
    assert "value" not in rows[1]


def test_a_board_project_choice_is_counted_without_the_name(tmp_path):
    daemon = _Daemon(tmp_path)
    events = [
        {"event": "phone_board_project_chosen",
         "props": {"scope": "one", "scrolled": True, "where": "dashboard"}},
        {"event": "phone_board_project_chosen",
         "props": {"scope": "dark-army", "scrolled": False, "where": "dark-army"}},
    ]
    status, reply, _ = _send(daemon, events)
    assert status == 200 and reply["accepted"] == 2
    rows = [r["properties"] for r in daemon.rows()]
    assert rows[0]["scope"] == "one" and rows[0]["scrolled"] is True
    assert "scope" not in rows[1] and rows[1]["scrolled"] is False
    assert rows[0]["where"] == "dashboard" and "where" not in rows[1]


@pytest.mark.parametrize("how", ["no_key", "switched_off", "environment"])
def test_collecting_off_answers_ok_and_tracks_nothing(tmp_path, monkeypatch, how):
    daemon = _Daemon(tmp_path, key=None if how == "no_key" else "phc_test",
                     enabled=how != "switched_off")
    if how == "environment":
        monkeypatch.setenv("DARK_ARMY_ANALYTICS", "0")
    status, reply, _ = _send(daemon, [_note()])
    assert status == 200 and reply == {"ok": True, "accepted": 0, "collecting": False}
    assert daemon.rows() == []


def test_too_many_events_or_bytes_is_413(tmp_path):
    daemon = _Daemon(tmp_path)
    status, reply, _ = _send(daemon, [_note()] * 51)
    assert status == 413 and reply["error"] == "batch too large"
    big = [{"event": "phone_refreshed", "props": {"screen": "board"},
            "pad": "x" * 1000}] * 20
    status, _reply, _ = _send(daemon, big)
    assert status == 413
    assert daemon.rows() == []
    status, _reply, _ = _send(daemon, "not a list")
    assert status == 413


def test_the_61st_batch_in_an_hour_is_429(tmp_path):
    daemon = _Daemon(tmp_path)
    srv = ApiServer(daemon)
    for _ in range(phone_analytics.MAX_BATCHES_PER_HOUR):
        status, _reply, _ = _send(daemon, [_note()], srv=srv)
        assert status == 200
    status, reply, _ = _send(daemon, [_note()], srv=srv)
    assert status == 429 and reply["error"] == "too many usage reports"


def test_a_repeated_batch_id_is_counted_once(tmp_path):
    daemon = _Daemon(tmp_path)
    srv = ApiServer(daemon)
    batch = str(uuid.uuid4())
    _send(daemon, [_note()], batch=batch, srv=srv)
    status, reply, _ = _send(daemon, [_note()], batch=batch, srv=srv)
    assert status == 200 and reply["duplicate"] is True and reply["accepted"] == 0
    assert len(daemon.rows()) == 1
    assert batch not in json.dumps(daemon.sent)


def test_age_sets_a_millisecond_timestamp_and_old_events_drop():
    calls: list = []

    def track(event, props, source, at):
        calls.append((event, at))
        return True

    intake = phone_analytics.Intake()
    events = [
        {"event": "phone_refreshed", "props": {"screen": "board"}, "age_ms": 2500},
        {"event": "phone_refreshed", "props": {"screen": "board"}, "age_ms": -40},
        {"event": "phone_refreshed", "props": {"screen": "board"},
         "age_ms": (7 * 86400 + 5) * 1000},
    ]
    status, reply = intake.accept({"events": events}, device_id="d", source="phone_home",
                                  collecting=True, track=track, now=NOW)
    assert status == 200 and reply["accepted"] == 2 and reply["dropped"] == 1
    assert calls == [("phone_refreshed", NOW - 2.5), ("phone_refreshed", NOW)]


def test_non_finite_and_huge_numbers_never_raise_and_never_fail_the_bundle():
    calls: list = []

    def track(event, props, source, at):
        calls.append((event, props))
        return True

    intake = phone_analytics.Intake()
    payload = json.loads(
        '{"events": ['
        '{"event": "phone_screen_viewed", "props": {"screen": "board", "duration_seconds": Infinity}},'
        '{"event": "phone_screen_viewed", "props": {"screen": "board", "duration_seconds": 1e999}},'
        '{"event": "phone_refreshed", "props": {"screen": "board"}, "age_ms": 1' + "0" * 400 + '},'
        '{"event": "phone_refreshed", "props": {"screen": "board"}, "age_ms": Infinity},'
        '{"event": "phone_refreshed", "props": {"screen": "fleet"}, "age_ms": 10}'
        ']}')
    status, reply = intake.accept(payload, device_id="d", source="phone_home",
                                  collecting=True, track=track, now=NOW)
    assert status == 200 and reply["ok"] is True
    assert reply["dropped"] == 1
    assert ("phone_refreshed", {"screen": "fleet"}) in calls
    assert all("duration_seconds" not in p for _, p in calls)


def test_the_sender_row_carries_the_millisecond_stamp(tmp_path):
    daemon = _Daemon(tmp_path)
    at = time.time() - 90
    daemon.track_event("phone_refreshed", {"screen": "board"}, source="phone_home", at=at)
    stamp = daemon.rows()[0]["timestamp"]
    assert re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$", stamp)


def _bot_server(daemon, monkeypatch):
    srv = ApiServer(daemon)
    monkeypatch.setattr(api_mod.devices, "is_bot", lambda d: d == "bot-1")
    monkeypatch.setattr(api_mod.relay, "materialise_bot_grants", lambda d: None)
    monkeypatch.setattr(srv, "_bot_refusal", lambda d, side: "")
    return srv


def test_the_bot_gets_404(tmp_path, monkeypatch):
    daemon = _Daemon(tmp_path)
    srv = _bot_server(daemon, monkeypatch)
    status, _reply, _ = _send(daemon, [_note()], device="bot-1", srv=srv)
    assert status == 404
    assert daemon.rows() == []


def test_the_kind_writes_no_record_no_receipt_and_no_press_count(tmp_path, monkeypatch):
    daemon = _Daemon(tmp_path)
    srv = ApiServer(daemon)
    monkeypatch.setattr(relay, "lease_valid", lambda _d: False)

    def boom(*_a, **_k):
        raise AssertionError("the analytics kind must not count as a press")

    monkeypatch.setattr(srv, "_track_phone_action", boom)
    status, reply, _ = _send(daemon, [_note()], away=True, srv=srv)
    assert status == 200 and reply["accepted"] == 1
    assert daemon._remote_activity == []
    src = inspect.getsource(ApiServer._sealed_run)
    branch = src.split('if kind == "analytics":', 1)[1].split('if kind == "state":', 1)[0]
    branch = "\n".join(l for l in branch.splitlines() if not l.strip().startswith("#"))
    assert "receipt" not in branch and "remote_activity" not in branch
    assert "_track_phone_action" not in branch


def test_the_kind_is_routed_at_home_and_on_no_action_tuple():
    src = inspect.getsource(ApiServer._lan_home)
    assert '"analytics"' in src
    for tup in (ApiServer.LAN_ACTIONS, ApiServer.REMOTE_ACTIONS, api_mod.SESSION_ACTIONS):
        assert "analytics" not in tup
        assert "track_event" not in tup


@pytest.fixture
def _store(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RELAY_PATH", tmp_path / "relay.json")
    monkeypatch.setattr(paths, "DEVICES_PATH", tmp_path / "devices.json")
    monkeypatch.setattr(paths, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(BobDaemon, "_schedule_agents_push", lambda self: None)
    relay.reset()
    devices.reset()
    yield tmp_path
    relay.reset()
    devices.reset()


def test_the_snapshot_bool_follows_active_and_carries_no_key(_store, monkeypatch):
    cfg = _store / "analytics.json"
    cfg.write_text(json.dumps({"project_api_key": "phc_secretkey"}))
    monkeypatch.setattr(paths, "ANALYTICS_PATH", cfg)
    monkeypatch.setattr(paths, "ANALYTICS_ID_PATH", _store / "analytics-id")
    monkeypatch.delenv("DARK_ARMY_ANALYTICS", raising=False)
    daemon = BobDaemon()
    daemon._api = ApiServer(daemon, port=0)
    snap = daemon.devices_snapshot()
    assert snap["phone_analytics"] is True
    assert "phc_" not in json.dumps(snap, default=str)
    daemon.set_analytics_enabled(False)
    snap = daemon.devices_snapshot()
    assert snap["phone_analytics"] is False
    assert "phc_" not in json.dumps(snap, default=str)


# --- parity with the Swift side and the catalogue -------------------------------


def _swift_cases(path: str, enum: str) -> list:
    """The raw values of an enum's leading `case` lines, in order."""
    lines = (ROOT / path).read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if re.match(r"\s*enum %s\b" % enum, line))
    raws: list = []
    for line in lines[start + 1:]:
        text = line.strip()
        if not text or text.startswith("//"):
            continue
        if not text.startswith("case "):
            break
        for part in text[len("case "):].split(","):
            m = re.match(r'^([A-Za-z_]+)(?:\s*=\s*"([a-z_]+)")?$', part.strip())
            assert m, part
            raws.append(m.group(2) or m.group(1))
    return raws


def test_every_grid_menu_section_has_a_screen():
    """A Menu page with no screen name is counted as `other`, and only the
    simulator run used to notice. Off the grid and skipped: `usage`,
    `designSystem`. Off the grid and still checked: `fleet`.
    Exempt: `accounts`, `maintenance`, the same two as
    `testEveryTabMenuSectionAndSheetKindHasAScreen` in
    `ios/BobPhoneTests/PhoneAnalyticsTests.swift`; the two move together.
    """
    def snake(word: str) -> str:
        return re.sub(r"[A-Z]", lambda m: "_" + m.group(0).lower(), word)

    sections = _swift_cases("ios/BobPhone/MenuView.swift", "MenuSection")
    assert {"history", "comm", "fleet"} <= set(sections)
    rules = (ROOT / "ios/BobPhone/PhoneAnalyticsRules.swift").read_text(encoding="utf-8")
    skipped = {"usage", "designSystem", "accounts", "maintenance"}
    unnamed = [
        raw for raw in sections
        if raw not in skipped
        and 'if menu == "%s"' % raw not in rules
        and "menu_" + snake(raw) not in phone_analytics.PHONE_SCREENS
    ]
    assert unnamed == []


def test_swift_screens_equal_the_python_list():
    raws = _swift_cases("ios/BobPhone/PhoneAnalyticsRules.swift", "PhoneScreen")
    assert tuple(raws) == phone_analytics.PHONE_SCREENS


def test_swift_entries_equal_the_python_list():
    raws = _swift_cases("ios/Shared/FleetSummary.swift", "Entry")
    assert tuple(raws) == phone_analytics.ENTRIES


def test_swift_events_equal_the_allow_list_and_the_catalogue():
    literals = set()
    for path in (ROOT / "ios" / "BobPhone").rglob("*.swift"):
        literals |= set(re.findall(r'track\("((?:phone|comm)_[a-z_]+)"', path.read_text(encoding="utf-8")))
    # Retired on the phone, still accepted from one not updated yet.
    retired = {"phone_board_filter_changed"}
    assert literals == set(phone_analytics.PHONE_EVENTS) - retired
    catalogue = (ROOT / "analytics" / "events.md").read_text(encoding="utf-8")
    for name in phone_analytics.PHONE_EVENTS:
        assert re.search(r"^\| `%s` \|" % name, catalogue, re.M), name


def test_refusal_and_the_new_save_event_are_admitted_only_as_listed():
    clean = phone_analytics.clean_event
    for code in refusals.CODES + ("none",):
        out = clean("phone_request_failed",
                    {"kind": "action", "door": "home", "reason": "conflict",
                     "refusal": code})
        assert out["refusal"] == code
    forged = clean("phone_request_failed",
                   {"kind": "action", "door": "home", "reason": "conflict",
                    "refusal": "rm_rf"})
    assert "refusal" not in forged
    assert clean("phone_retry_pressed", {"screen": "board", "refusal": "busy"})[
        "refusal"] == "busy"
    assert "refusal" not in clean("phone_retry_pressed", {"screen": "board"})
    assert clean("phone_save_merged", {"outcome": "merged"}) == {"outcome": "merged"}
    assert "outcome" not in (clean("phone_save_merged", {"outcome": "a title"}) or {})


def test_a_discard_says_how_and_how_many_and_nothing_else():
    clean = phone_analytics.clean_event
    for how in ("one", "all", "undo"):
        assert clean("phone_presses_discarded", {"how": how, "count": 3}) == {
            "how": how, "count": 3}
    forged = clean("phone_presses_discarded", {"how": "a title", "count": 3}) or {}
    assert "how" not in forged


def test_an_undone_press_says_which_kind_and_nothing_else():
    clean = phone_analytics.clean_event
    # A parked question answered from its row is counted as its own place.
    pressed = {"verb": "answer", "from": "needs_you", "state": "needsAnswer"}
    assert clean("phone_card_verb_pressed", dict(pressed)) == pressed
    for action in ("allow", "deny", "answer", "dismiss", "reviewMerge", "other"):
        assert clean("phone_undo_pressed", {"action": action}) == {"action": action}
    forged = clean("phone_undo_pressed", {"action": "rm -rf", "title": "secret"})
    assert not forged


@pytest.mark.parametrize("action", ["answer", "open_board", "open_agent"])
def test_the_phone_counts_the_work_cards_presses(action):
    rules = phone_analytics.PHONE_EVENTS["phone_comm_card_action"]
    assert "work" in rules["kind"] and action in rules["action"]


def test_a_card_opened_from_the_queue_column_is_listed():
    assert "queue" in phone_analytics.PHONE_EVENTS["phone_card_opened"]["column"]
    # How long a sheet took to open, and whether the phone was slowed.
    cleaned = phone_analytics.clean_event("phone_sheet_closed", {
        "kind": "card", "open_wait": "lt_300", "low_power": True})
    assert cleaned["open_wait"] == "lt_300" and cleaned["low_power"] is True
    other = phone_analytics.clean_event("phone_sheet_closed", {
        "kind": "card", "open_wait": "12 ms"})
    assert "open_wait" not in other
    # The change box's event is listed too, by where it was opened.
    clean = phone_analytics.clean_event
    assert clean("phone_reopen_box_opened",
                 {"from": "page", "state": "done"}) == {
        "from": "page", "state": "done"}
    assert clean("phone_reopen_box_opened",
                 {"from": "menu", "state": "merged"}) == {
        "from": "menu", "state": "merged"}
    assert not clean("phone_reopen_box_opened",
                     {"from": "a title", "state": "secret words"})


def test_an_opening_is_admitted_with_only_its_listed_words():
    cleaned = phone_analytics.clean_event("phone_opening_ended", {
        "outcome": "connected", "route": "socket", "cold": True,
        "seconds": 4000, "attempts": 500, "last_step": "line",
        "trouble": "foreign_home", "network_changed": False,
        "line_held": True, "address": "10.0.0.2"})
    assert cleaned["seconds"] == 600 and cleaned["attempts"] == 100
    assert cleaned["outcome"] == "connected" and cleaned["route"] == "socket"
    assert "address" not in cleaned
    other = phone_analytics.clean_event("phone_opening_ended", {
        "outcome": "crashed", "route": "lan", "last_step": "nowhere",
        "trouble": "Home Wi-Fi 5G"})
    assert phone_analytics.clean_event(
        "phone_opening_ended",
        {"trouble": "home_refused"}) == {"trouble": "home_refused"}
    assert other == {} or not {"outcome", "route", "last_step", "trouble"} & set(other)
