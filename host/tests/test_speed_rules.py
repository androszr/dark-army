"""The fixes of 26 Dec 2026 that made Dark Army quick again, held in place.

A card cut before them, or planned without knowing them, could bring the old
cost back in a clean merge. These read the merged source, so that merge's
check is red and names the rule (`docs/machine-load.md`, *Rules that keep
Dark Army quick*). A person may change a rule; then this file and that section
change together.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"
RULES = "docs/machine-load.md, *Rules that keep Dark Army quick*"

#: The clocks faster than twice a second, and why each may stay: every one
#: ends by itself or draws only while the person watches that very thing.
FAST_CLOCKS = {
    "FleetMapView.swift": 1,     # the map, paused when nothing on it moves
    "Markdown.swift": 1,         # a reply being typed out, then still
}
CLOCK = re.compile(r"TimelineView\((?:\.animation|AnimationTimelineSchedule\()"
                   r"(?:\(?minimumInterval:\s*([^,)]+))?")

#: The phone files whose `TimelineView` may enclose a `List`, and why.
CLOCKS_AROUND_A_LIST = {
    # The Agents page: its rows hold no clock but the line shown during a
    # pull to refresh, measured without a lock on 30 Dec 2026.
    "FleetView.swift",
}


def _code(path: Path) -> str:
    return re.sub(r"^\s*//.*$", "", path.read_text(encoding="utf-8"), flags=re.M)


def _closing(code: str, at: int) -> int:
    """The index after the bracket that closes the one at `at`."""
    pair = {"(": ")", "{": "}"}[code[at]]
    depth = 0
    for index in range(at, len(code)):
        depth += (code[index] == code[at]) - (code[index] == pair)
        if not depth:
            return index + 1
    return len(code)


def _clock_holds_a_list(code: str) -> bool:
    """Whether a `TimelineView`'s closure, or a function or property of the
    same file that it names, draws a `List`."""
    named: dict[str, list[str]] = {}
    for found in re.finditer(r"\bfunc\s+(\w+)[^({]*\(|\bvar\s+(\w+)\s*:[^={\n]+(?=\{)", code):
        start = _closing(code, found.end() - 1) if found.group(1) else found.end()
        start = code.find("{", start)
        if start >= 0:
            named.setdefault(found.group(1) or found.group(2), []).append(
                code[start:_closing(code, start)])
    todo = []
    for found in re.finditer(r"\bTimelineView\(", code):
        start = code.find("{", _closing(code, found.end() - 1))
        todo.append(code[start:_closing(code, start)])
    seen: set[str] = set()
    while todo:
        body = todo.pop()
        if re.search(r"\bList\s*[({]", body):
            return True
        for name in re.findall(r"(?<![\w.])(?:self\.)?([a-z]\w*)", body):
            if name in named and name not in seen:
                seen.add(name)
                todo.extend(named[name])
    return False


def _code_py(path: Path) -> str:
    return re.sub(r"^\s*#.*$", "", path.read_text(encoding="utf-8"), flags=re.M)


def test_no_endless_swiftui_animation():
    found = [p.name for root in (PANEL, PHONE) for p in sorted(root.glob("**/*.swift"))
             if "repeatForever" in _code(p)]
    assert not found, (f"{found}: an endless SwiftUI animation lays the whole window out on "
                       f"every frame; use LayerLoop ({RULES})")


def test_no_new_fast_clock():
    fast: dict[str, int] = {}
    for path in PANEL.glob("**/*.swift"):
        for found in CLOCK.finditer(_code(path)):
            step = (found.group(1) or "").strip()
            if step.endswith(".tick"):
                continue
            fast[path.name] = fast.get(path.name, 0) + 1
    assert fast == FAST_CLOCKS, (
        f"a clock this fast lays the whole window out on every tick; tick as often as what it "
        f"draws changes, or use LayerLoop ({RULES})")
    support = _code(PANEL / "CommComposerSupport.swift")
    assert "static let tick: TimeInterval = 0.5" in support
    around = {p.name for p in PHONE.glob("*.swift") if _clock_holds_a_list(_code(p))}
    assert around == CLOCKS_AROUND_A_LIST, (
        f"{sorted(around ^ CLOCKS_AROUND_A_LIST)}: a clock around a list locks the phone's "
        f"layout for seconds on every update; stand the clock beside the list ({RULES})")


def test_the_decorations_stay_with_core_animation():
    for name in ("MissionChatPane.swift", "WorkInHandCard.swift", "ChiefBanner.swift"):
        assert "LayerLoop(kind:" in _code(PANEL / name), f"{name} ({RULES})"
    missing = sorted(name for name in {"CommChatView.swift", "WorkInHandCard.swift"}
                     if "LayerLoop(kind:" not in _code(PHONE / name))
    assert not missing, f"phone {missing} ({RULES})"
    fast: dict[str, int] = {}
    for path in PHONE.glob("**/*.swift"):
        for found in CLOCK.finditer(_code(path)):
            if not (found.group(1) or "").strip().endswith(".tick"):
                fast[path.name] = fast.get(path.name, 0) + 1
    # The map, the reply typed out (paused on the phone) and the rain.
    assert fast == {"FleetMapScreen.swift": 1, "Markdown.swift": 1,
                    "CommChatView.swift": 1}, f"phone ({RULES})"


def test_the_board_sleeps_out_of_sight():
    board = _code(PANEL / "BoardView.swift")
    assert "NearbyLines(height:" in board and "BoardVisible.near(" in board, RULES
    assert _code(PANEL / "BoardBeside.swift").count("func explicitAlignment(") == 2, RULES
    # A queued card that did not change is not redrawn, and comparing it works
    # out no column it is not part of.
    queue = _code(PANEL / "BoardQueueRow.swift")
    assert "BoardVisible.near(" in queue, RULES
    assert re.search(r"BoardQueueCell\((?:(?!ForEach).)*?\)\s*\.equatable\(\)", queue, re.S), RULES
    places = _code(PANEL / "BoardCardActions.swift")
    places = places[places.index("func columnPlaces("):].split("{\n", 1)[1]
    assert places.lstrip().startswith("if card.isQueued { return [] }"), RULES


def test_the_maps_clock_draws_only_what_flies():
    view = _code(PANEL / "FleetMapView.swift")
    clock = view[view.index("TimelineView("):]
    clock = clock[:clock.index(".frame(")]
    assert "drawMoving(" in clock and "drawStill" not in clock and "drawStations" not in clock, RULES
    for still in ("drawStill", "drawStations"):
        assert re.search(rf"func {still}\(_ gc: inout GraphicsContext, plan: \w+\)", view), RULES


def test_a_closed_settings_window_is_not_drawn():
    assert "content: SettingsWindowDoor(" in _code(PANEL / "SettingsWindow.swift"), RULES
    door = _code(PANEL / "SettingsView.swift")
    door = door[door.index("struct SettingsWindowDoor"):door.index("struct SettingsWindowRoot")]
    assert "if state.isOpen" in door and "@ObservedObject var client" not in door, RULES


def test_the_panel_suite_stays_split_and_out_of_sight():
    for name in ("tools/suite_lock.py", "tools/deploy_suites.py", "tools/landing_check.py",
                 ".claude/skills/buildidea/gate.sh", "CLAUDE.md"):
        text = (REPO / name).read_text(encoding="utf-8")
        assert "panel_tests.py" in text, f"{name} ({RULES})"
        assert "swift test --skip-build" not in text, f"{name} ({RULES})"
    package = (REPO / "panel/Package.swift").read_text(encoding="utf-8")
    assert 'dependencies: ["BobPanel", "QuietWindows"]' in package, RULES
    quiet = (REPO / "panel/Tests/QuietWindows/QuietWindows.m").read_text(encoding="utf-8")
    # A card cut before this setting must not drop it in a clean merge.
    assert 'setenv("AG_ASYNC_LAYOUTS", "0", 0)' in quiet, RULES


def test_the_daemon_keeps_its_savings():
    daemon = REPO / "host" / "dark_army_daemon"
    board = (daemon / "daemon_board.py").read_text(encoding="utf-8")
    assert "_priority_shop.make_room(" in board, RULES
    assert "_press_held_marks" in board, RULES
    lanes = (daemon / "daemon_merge_lanes.py").read_text(encoding="utf-8")
    assert "git_fingerprint" in lanes and "_lane_tips" in lanes, RULES
    # psutil holds the interpreter lock while macOS lists the programs.
    walks = [p.name for tree in (daemon, REPO / "host" / "dark_army_menubar")
             for p in sorted(tree.glob("**/*.py")) if p.name != "process_table.py"
             and re.search(r"psutil\.(process_iter|pids)\(", _code_py(p))]
    assert not walks, f"{walks}: list programs through process_table ({RULES})"


def test_the_rules_are_written_where_agents_read_them():
    text = (REPO / "docs/machine-load.md").read_text(encoding="utf-8")
    assert "## Rules that keep Dark Army quick" in text
    assert "Rules that keep Dark Army quick" in (REPO / "CLAUDE.md").read_text(encoding="utf-8")
