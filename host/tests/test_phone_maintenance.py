"""Pins over the phone's Maintenance tile, screen and switches, and the
routes behind them (docs/maintenance-runs.md).

`test_phone_pipeline_controls.py`'s pattern: the Python half asserts the two
tuples and the daemon's hand-over seam; the Swift half is a lint over source,
so nothing here relies on the Swift being compiled (the phone gate builds it).
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import maintenance
from dark_army_daemon.api_server import ApiServer

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
VERBS = ("set_maintenance", "set_maintenance_chore")


def _read(name: str) -> str:
    path = PHONE / name
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


class _StubDaemon:
    def __init__(self, answer=(True, "asked the Mac to change that")):
        self.answer = answer
        self.asked = []

    def request_preference(self, key, value):
        self.asked.append((key, value))
        return self.answer


def _run(daemon, action, payload):
    srv = object.__new__(ApiServer)
    srv._daemon = daemon
    return asyncio.run(srv._lan_run(action, payload))


# --- the tuples and the route ---------------------------------------------


def test_both_verbs_are_on_both_phone_tuples_exactly_once():
    for name in VERBS:
        assert ApiServer.LAN_ACTIONS.count(name) == 1, name
        assert ApiServer.REMOTE_ACTIONS.count(name) == 1, name
    assert set(ApiServer.REMOTE_ACTIONS) <= set(ApiServer.LAN_ACTIONS)


def test_the_hour_stays_at_the_desk():
    for name in ("set_maintenance_hour", "set_board_dispatch"):
        assert name not in ApiServer.LAN_ACTIONS
        assert name not in ApiServer.REMOTE_ACTIONS
    assert "maintenance_hour" not in daemon_mod.PHONE_PREFERENCES
    # The full run is a chore like the others: a phone may switch it, off by
    # default, and nothing else it sends is passed on.
    assert "set_maintenance_chore" in ApiServer.LAN_ACTIONS
    assert "set_maintenance_chore" in ApiServer.REMOTE_ACTIONS
    assert maintenance.chore_by_id("full_tests").default_on is False
    daemon = _StubDaemon()
    status, _, _ = _run(daemon, "set_maintenance_chore", {
        "chore": "full_tests", "enabled": "on", "argv": "--commit x"})
    assert status == 200 and daemon.asked == [
        ("maintenance_chore", {"chore": "full_tests", "enabled": True})]


@pytest.mark.parametrize("payload", [{}, {"enabled": ""}, {"enabled": "yes"}])
def test_set_maintenance_400s_on_anything_but_on_or_off(payload):
    daemon = _StubDaemon()
    status, _, _ = _run(daemon, "set_maintenance", payload)
    assert status == 400 and daemon.asked == []


@pytest.mark.parametrize("wire,want", [("on", True), ("off", False)])
def test_set_maintenance_hands_a_bool_over(wire, want):
    daemon = _StubDaemon()
    status, _, body = _run(daemon, "set_maintenance", {"enabled": wire})
    assert status == 200
    assert daemon.asked == [("maintenance", want)]
    assert json.loads(body)["detail"]


@pytest.mark.parametrize("payload", [
    {"enabled": "on"},                         # no chore
    {"chore": "", "enabled": "on"},
    {"chore": "not-a-chore", "enabled": "on"},  # a chore Dark Army lacks
    {"chore": "docs"},                          # no enabled
    {"chore": "docs", "enabled": "maybe"},
])
def test_set_maintenance_chore_400s_on_a_malformed_payload(payload):
    daemon = _StubDaemon()
    status, _, _ = _run(daemon, "set_maintenance_chore", payload)
    assert status == 400 and daemon.asked == []


@pytest.mark.parametrize("chore", maintenance.chore_ids()[:1])
def test_set_maintenance_chore_hands_a_pair_over(chore):
    daemon = _StubDaemon()
    status, _, _ = _run(daemon, "set_maintenance_chore",
                        {"chore": chore, "enabled": "off"})
    assert status == 200
    assert daemon.asked == [("maintenance_chore",
                             {"chore": chore, "enabled": False})]


def test_a_refused_preference_is_409_in_the_daemons_own_words():
    daemon = _StubDaemon(answer=(False, daemon_mod.PREFERENCE_UNREACHABLE_REFUSAL))
    status, _, body = _run(daemon, "set_maintenance", {"enabled": "on"})
    assert status == 409
    assert json.loads(body)["detail"] == daemon_mod.PREFERENCE_UNREACHABLE_REFUSAL


def test_the_daemon_passes_only_its_two_preferences_to_the_app():
    assert {"maintenance", "maintenance_chore"} <= set(daemon_mod.PHONE_PREFERENCES)
    d = daemon_mod.BobDaemon.__new__(daemon_mod.BobDaemon)
    ok, detail = d.request_preference("maintenance_hour", 4)
    assert not ok and "not a preference the phone may set" in detail


# --- the Swift half ---------------------------------------------------------


def test_the_section_is_appended_and_the_page_is_lit_by_the_marker():
    menu = _read("MenuView.swift")
    enum = re.search(r"enum MenuSection\b.*?\n\}\n", menu, re.S).group(0)
    assert "designSystem, terminals, files, flags" in enum
    assert enum.index("case maintenance") > enum.index("files, flags")
    assert 'case .maintenance: return "Maintenance"' in enum
    page = _read("YourMacView.swift")
    assert "client.snapshot.board.maintenanceSupported" in page
    assert "MaintenanceView(client: client)" in page


def test_the_actions_constants_are_the_wire_names():
    actions = _read("Actions.swift")
    assert 'static let setMaintenance = "set_maintenance"' in actions
    assert 'static let setMaintenanceChore = "set_maintenance_chore"' in actions


def test_the_view_draws_the_daemons_line_verbatim_and_holds_a_press():
    view = _read("MaintenanceView.swift")
    assert 'title: "Night maintenance"' in view
    assert "client.queueMark(for: key) ?? chore.line" in view
    assert "PhoneActions.setMaintenance" in view
    assert "PhoneActions.setMaintenanceChore" in view
    assert "client.settlingPreferences[" in view
    assert "client.beginSettlingPreference(key, want: want)" in view
    # The start hour stays at the desk: no control for it on the phone.
    code = re.sub(r"//[^\n]*", "", view)
    assert "hour" not in code.lower()


def test_the_view_recomputes_nothing_from_a_clock():
    for name in ("MaintenanceView.swift", "MaintenanceRules.swift"):
        text = _read(name)
        assert "Date()" not in text and "Calendar" not in text, name


def test_the_snapshot_decodes_the_markers_and_the_section_tolerantly():
    models = _read("Models.swift")
    assert 'case maintenanceSupported = "maintenance_supported"' in models
    assert 'case maintenanceWritable = "maintenance_writable"' in models
    assert "maintenanceSupported = c.value(.maintenanceSupported, false)" in models
    assert "maintenance = c.value(.maintenance, MaintenanceSection())" in models
    assert "case .maintenance: maintenance = held.maintenance" in models
    assert "FlagLossy<MaintenanceChore>" in models
    assert "static func landed(key: String, want: String," in models


def test_the_receipts_judge_the_two_switches_by_the_snapshot():
    receipts = _read("Receipts.swift")
    assert "case PhoneActions.setMaintenance:" in receipts
    assert "case PhoneActions.setMaintenanceChore:" in receipts
    assert "MaintenanceSection.landed(" in receipts
    assert "MaintenanceSection.landed(" in _read("Client.swift")


def test_the_two_new_files_are_in_the_phone_project():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    for name in ("MaintenanceView.swift", "MaintenanceRules.swift"):
        assert project.count(f"/* {name} in Sources */") == 2, name
        assert f"path = {name};" in project, name
