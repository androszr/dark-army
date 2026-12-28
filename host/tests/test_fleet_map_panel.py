"""Source pins for the fleet activity map in the Mac panel (the shape of
`test_process_row_chips.py`): the map's clock stops when it should, a press on
a portrait is a press on the row, the choice is stored in the panel's own
file, and the hook handler knows nothing of the map."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"


def _read(name: str) -> str:
    return (PANEL / name).read_text()


def _code(name: str) -> str:
    """The file without `//` comments, so a comment naming a banned word
    does not trip the pin."""
    return re.sub(r"//.*", "", _read(name))


def test_the_map_files_carry_no_geometry_reader_progress_view_or_bare_animation():
    for name in ("FleetMapView.swift", "FleetMap.swift", "FleetMapModels.swift"):
        code = _code(name)
        assert "GeometryReader" not in code, name
        assert "ProgressView" not in code, name
        assert "withAnimation(" not in code, name
        assert ".animation(" not in code, name


def test_the_only_clock_is_a_timeline_paused_by_visibility_and_reduce_motion():
    code = _code("FleetMapView.swift")
    assert len(re.findall(r"TimelineView\(", code)) == 1
    assert "TimelineView(AnimationTimelineSchedule(minimumInterval:" in code
    assert "paused: paused)" in code
    paused = re.search(r"let paused = ([^\n]+)", code)
    assert paused
    assert "visible" in paused.group(1) and "reduceMotion" in paused.group(1)


def test_a_portrait_press_and_a_row_press_share_one_handler():
    view = _read("PanelView.swift")
    # The Map is the dashboard's centre now (21 Dec 2026): a face leaves the
    # dashboard and opens the row through `show(_:)`, the same aiming the
    # dashboard's own agent presses use; a mission face takes the mission path.
    assert "func tapRow(_ row: SectionRow)" in view
    assert "onSelect: { tapRow(row) }" in view
    pane = view[view.index("private func dashboardMap"):][:1500]
    assert "show(row)" in pane
    assert "isMission(row)" in pane
    assert "trackMapPress(row, where:" in pane
    assert "RailLayout.selectionAfterTap" in view[view.index("func tapRow"):][:900]


def test_the_ring_is_the_shared_fleet_ring():
    assert "FleetRing(state:" in _read("FleetMapView.swift")
    table = _read("ProcessTable.swift")
    assert "static func ctxColor(_ metrics: Metrics) -> Color" in table
    assert "private var ctxColor: Color { Self.ctxColor(agent.metrics) }" in table


def test_the_old_table_map_switch_is_gone():
    placement = _read("Placement.swift")
    assert "fleetRailView" not in placement
    assert "FleetRailSwitch" not in _read("FleetMapView.swift")
    assert "FleetRailView" not in _read("FleetMap.swift")


def test_the_section_is_decoded_and_carried_like_the_others():
    models = _read("Models.swift")
    assert "case fleetActivity" in models
    assert 'fleetActivity = "fleet_activity"' in models
    assert "carried.insert(.fleetActivity)" in models
    assert "case .fleetActivity" in _read("DaemonClient.swift")


def test_the_map_and_the_feed_are_wired_in_the_rail():
    view = _read("PanelView.swift")
    # Wired in the dashboard now, not a rail tab (21 Dec 2026).
    assert "case map = \"Map\"" in view
    assert "} else if tab == .map {" not in view
    assert "mapPane: { expanded in" in view
    assert "dashboardMap(expanded: expanded)" in view
    assert "FleetMapPane(" in view
    dashboard = _read("DashboardView.swift")
    assert "mapPane(mapExpanded)" in dashboard
    assert "FleetMapPane(" not in dashboard
    assert "client.snapshot.fleetActivity" in view


def test_the_hook_handler_knows_nothing_of_the_map():
    hooks = ROOT / "host" / "dark_army_menubar" / "hooks.py"
    # `kind="fleet"` is the channel's word for Dark Army's own line, not the map.
    assert "fleet" not in hooks.read_text().replace('kind="fleet"', "")


def test_the_map_neither_rebuilds_its_views_nor_traps_on_a_duplicate_key():
    code = _code("FleetMapView.swift")
    assert ".id(settle)" not in code
    assert "uniqueKeysWithValues" not in code
    assert "uniquingKeysWith" in code


def test_mission_control_is_drawn_on_every_map():
    view = _read("PanelView.swift")
    rows = view[view.index("private var mapRows"):][:400]
    assert "missionLiveRows" in rows
    mission = view[view.index("private var missionLiveRows"):][:700]
    assert "CommRules.isMissionRow(" in mission


def test_the_map_reads_the_rails_choice():
    view = _read("PanelView.swift")
    for start, end in (("private var mapRows", "/// The Map, embedded"),
                       ("private func dashboardMap", "private func isMission")):
        body = view[view.index(start):]
        body = body[:body.index(end)]
        assert "boardMirror.projectFilter" in body, start
        assert "tabSlices" not in body and "resolvedTab" not in body, start


def test_the_org_chart_is_handed_the_mission_and_the_ring_is_gone():
    view = _read("PanelView.swift")
    pane = view[view.index("private func dashboardMap"):][:900]
    assert "mission: client.snapshot.mission" in pane
    code = _code("FleetMapView.swift") + _code("FleetMap.swift")
    assert "stationPoint(index:" not in code
    assert "portraitCenters(" not in code
    assert "func ties(" not in code
    assert "FleetMap.cardGlide" in _code("FleetMapView.swift")


def test_a_mission_tab_press_opens_that_tab_and_is_counted():
    view = _read("PanelView.swift")
    assert "FleetMapPress.target" in view
    assert "openMissionTab(id)" in view
    assert "fleet_map_portrait_pressed" in view


def test_a_map_press_never_borrows_the_rail_toggle():
    view = _read("PanelView.swift")
    start = view.index("private func pressMissionRow")
    rest = view[start + 10:]
    ends = [i for i in (rest.find("\n    private func "), rest.find("\n    /// "))
            if i >= 0]
    body = view[start:start + 10 + min(ends)]
    assert "FleetMapPress.target" in body
    assert "openMissionTab(" in body
    assert "pressMission()" not in body
    assert "func openMissionTab(_ id: String)" in view


def test_a_press_is_aimed_by_its_target_not_by_the_live_mission_rows():
    """A finished Lead is on the Map but not in `missionLiveRows`, so
    `isMission` asks `FleetMapPress.target`; the "needs you" set and the
    working count keep reading the live rows alone."""
    view = _code("PanelView.swift")
    body = view[view.index("private func isMission("):]
    body = body[:body.index("private func trackMapPress")]
    assert "FleetMapPress.target(" in body
    assert "missionLiveRows" not in body
    # Who waits in the list beside the Chief Agent is the Needs you list's,
    # which reads live rows alone.
    assert "client: client, board: board, needs: needs," in view
    needs = _code("NeedsYou.swift")
    assert "Category.live.flatMap" in needs[needs.index("static func rows("):][:900]
    assert "missions: missionLiveRows," in view
    live = view[view.index("private var missionLiveRows"):][:700]
    assert "Category.live" in live
    assert "finished" not in live
