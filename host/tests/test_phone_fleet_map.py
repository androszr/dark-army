"""The phone's Menu > Map: the section rides the sealed doors, the rules are
the panel's, and the screen is reachable from the menu (`docs/fleet-map-contract.md`)."""

import re
from pathlib import Path

from dark_army_daemon import api_server as api_mod

ROOT = Path(__file__).resolve().parent.parent.parent
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"


def _code(path: Path) -> list:
    """Source lines with comments and blanks dropped."""
    return [ln.strip() for ln in path.read_text().splitlines()
            if ln.strip() and not ln.strip().startswith("//")]


def test_the_rules_are_the_panels_byte_for_byte_but_comments():
    assert _code(PHONE / "FleetMap.swift") == _code(PANEL / "FleetMap.swift")
    panel = _code(PANEL / "FleetMapModels.swift")[1:]  # drop `import Foundation`
    phone = _code(PHONE / "Models.swift")
    at = phone.index(panel[0])
    assert phone[at:at + len(panel)] == panel


def test_the_section_is_on_the_phones_picture_and_decoded_tolerantly():
    assert "fleet_activity" not in api_mod._LOOPBACK_ONLY_SECTIONS
    assert "fleet_activity" in api_mod._OMITTABLE_SECTIONS
    models = (PHONE / "Models.swift").read_text()
    assert 'case fleetActivity = "fleet_activity"' in models
    assert "c.value(.fleetActivity, FleetActivitySection())" in models
    assert "case fleet_activity" in models  # the delta's carry list


def test_the_menu_has_a_map_tile_that_opens_the_screen():
    menu = (PHONE / "MenuView.swift").read_text()
    assert re.search(r"\bcase comm\b[^\n]*\n(?:\s*//[^\n]*\n)*\s*case map\n", menu)
    assert 'case .map: return "Map"' in menu
    assert "FleetMapScreen(client: client, selected: selected)" in menu
    assert "fleetMap: client.snapshot.fleetActivity.available" in menu


def test_the_screen_draws_with_one_paused_canvas_and_opens_agents():
    screen = (PHONE / "FleetMapScreen.swift").read_text()
    assert screen.count("Canvas {") == 1
    assert "AnimationTimelineSchedule(minimumInterval: 1.0 / 30.0" in screen
    assert "paused: paused" in screen
    assert "!visible || reduceMotion || !anyInFlight" in screen
    assert "sheets.show(.agent(agent, row.category))" in screen
    assert "ProgressView" not in screen


def test_the_open_is_counted_as_a_menu_screen():
    rules = (PHONE / "PhoneAnalyticsRules.swift").read_text()
    assert 'case menuMap = "menu_map"' in rules


def test_both_maps_draw_one_portrait_per_session_and_one_lead_per_tab():
    """A /clear leaves the predecessor's row stamped `mission`; both maps
    route their rows through `FleetMap.mapRows`, which drops it and any
    session listed twice (`FleetMapRulesTests`)."""
    assert "DashboardRules.mapRows(" in (PANEL / "PanelView.swift").read_text()
    for path in (PANEL / "DashboardModels.swift", PHONE / "FleetMapScreen.swift"):
        calls = re.findall(r"FleetMap\.mapRows\(.*?mission: mission\)",
                           path.read_text(), re.S)
        assert calls, path.name
        # The `category:` form: the four-argument one would drop (or keep)
        # finished rows without asking whether their tab is open.
        assert all("category:" in call for call in calls), path.name


def test_the_not_open_words_are_written_once():
    """Both captions come from `FleetMap.emptyTierWords`, which asks the open
    tabs, so neither screen can say "not open" about somebody who is."""
    for path in (PANEL / "FleetMapView.swift", PHONE / "FleetMapScreen.swift"):
        text = path.read_text()
        assert "FleetMap.emptyTierWords(.chief" in text, path.name
        assert "FleetMap.emptyTierWords(.lead" in text, path.name
        for root in (PANEL, PHONE):
            for words in ('"chief agent · not open"', '"lead agents · none open"'):
                holders = [p.name for p in root.glob("*.swift") if words in p.read_text()]
                assert holders == ["FleetMap.swift"], (root.name, words, holders)


def test_the_ring_view_is_byte_equal():
    assert (PHONE / "FleetRing.swift").read_bytes() == (PANEL / "FleetRing.swift").read_bytes()


def test_both_maps_draw_rings_legend_tiles_lanes_and_helpers():
    """Every face wears the shared ring under a legend; a card tile draws
    the daemon's figures and chip; the lanes and helpers use the shared
    rules; the old context ring and rule are gone."""
    present = ("FleetRing(state:", "FleetRingLegend(", "RunFigures.line(",
               "RunHealthLine.chip(", "FleetMap.inProgressNote(",
               "FleetMap.backlogNote(", "FleetMap.helperLabel(",
               "FleetMap.satelliteAngles(", "FleetMap.tileTint(",
               "StateMarkView(mark: AgentStateMark(bucket:")
    absent = ("StateRule(", "ProcessRow.ctxColor", "pct >= 85")
    for path in (PANEL / "FleetMapView.swift", PHONE / "FleetMapScreen.swift"):
        text = path.read_text()
        for needle in present:
            assert needle in text, (path.name, needle)
        for needle in absent:
            assert needle not in text, (path.name, needle)
