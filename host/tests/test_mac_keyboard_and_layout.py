"""The Mac panel's keyboard and layout pass (UI audit B4, 6 Dec 2026).

`plans/2026-12-06-ui-audit-pass.md`, *Wave C*: a ⌘K command palette over
the verbs the panel already has, each listed with its shortcut; the **?**
button's grouped shortcut sheet (Navigation / Agent / Board / Window,
keycap chips at 12pt) in place of the one-line legend; the fleet rail
dragged between 360 and 640pt with the width kept under a new
`panel-position.json` key that defaults on read; and ⌥⌘0 plus a bar button
hiding the rail. Source pins over `panel/Sources/BobPanel`, and the pure
pieces — the chord table, the sheet's groups, the palette's list, filter
and cursor — *run* under `swiftc` (the `test_panel_keyboard_reach.py`
harness shape). ⌘J is another card's: nothing here may bind it.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
MONITOR = PANEL / "KeyMonitor.swift"
TRIAGE = PANEL / "Triage.swift"
TRIAGE_KEYS = PANEL / "TriageKeys.swift"
TERMINAL_KEYS = PANEL / "TerminalKeys.swift"
VERBS = PANEL / "Verbs.swift"
PALETTE = PANEL / "CommandPalette.swift"
PALETTE_VIEW = PANEL / "CommandPaletteView.swift"
RAIL_LAYOUT = PANEL / "FleetRailLayout.swift"
PLACEMENT = PANEL / "Placement.swift"
PANEL_VIEW = PANEL / "PanelView.swift"
BRAND_BAR = PANEL / "SettingsSection.swift"
MAIN = PANEL / "main.swift"
MAP = PANEL / "FleetMapView.swift"
CONTRACT = ROOT / "docs" / "panel-window-contract.md"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    text = path.read_text()
    assert text.strip(), f"empty file: {path}"
    return text


def _code(text: str) -> str:
    """`text` with its comments removed, so a pin judges code and not prose."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def _block(text: str, start: str) -> str:
    """The braces-balanced block that opens at the first `start`."""
    assert start in text, f"missing block: {start!r}"
    i = text.index(start)
    depth = 0
    for j in range(i, len(text)):
        if text[j] == "{":
            depth += 1
        elif text[j] == "}":
            depth -= 1
            if depth == 0:
                return text[i:j + 1]
    raise AssertionError(f"unbalanced block at {start!r}")


HARNESS = r'''
func show(_ e: [CommandPalette.Entry]) -> String {
    e.map { "\($0.group.rawValue)|\($0.title)|\($0.shortcut)|\($0.action)" }.joined(separator: ";")
}
func chord(_ code: UInt16, _ typed: String, cmd: Bool = false, opt: Bool = false,
           ctl: Bool = false, sh: Bool = false, terminal: Bool = false) -> String {
    WindowCommands.command(keyCode: code, characters: typed, command: cmd, option: opt,
                           control: ctl, shift: sh, terminal: terminal)
        .map { "\($0)" } ?? "none"
}
print("CHORD_K=" + chord(40, "k", cmd: true))
print("CHORD_J=" + chord(38, "j", cmd: true))
print("CHORD_0=" + chord(29, "0", cmd: true, opt: true))
print("CHORD_CMD_0=" + chord(29, "0", cmd: true))
print("CHORD_SIDEBAR=" + chord(1, "s", cmd: true, ctl: true))
print("CHORD_PLAIN_K=" + chord(40, "k"))
let digits: [UInt16] = [18, 19, 20, 21, 23, 22, 26]
print("PLACES=" + digits.enumerated().map { chord($1, "\($0 + 1)", cmd: true) }.joined(separator: ","))
print("PROJECT_1=" + chord(18, "1", ctl: true))
print("TAB=" + chord(48, "\t", ctl: true) + "," + chord(48, "\t", ctl: true, sh: true))
print("TERM_K=" + chord(40, "k", cmd: true, terminal: true))
print("TERM_0=" + chord(29, "0", cmd: true, opt: true, terminal: true))
print("TERM_CTL_1=" + chord(18, "1", ctl: true, terminal: true))
print("TERM_TAB=" + chord(48, "\t", ctl: true, terminal: true))
for g in TriageLegend.groups {
    print("GROUP=" + g.title + "|" + g.keys.map { "\($0.glyph) \($0.word)" }.joined(separator: ","))
}
for row in TriageKeys.table { print("ROW=" + TriageKeys.glyph(for: row.key) + " " + row.word) }
print("LINE=" + TriageLegend.line)
let agents = [CommandPalette.AgentFact(id: "s1", name: "elliot", project: "dark-army", state: "running")]
let cards = [CommandPalette.CardFact(id: "c1", root: "/r", title: "Fix the rail", column: "Backlog", project: "dark-army")]
let projects = [CommandPalette.ProjectFact(name: "dark-army", number: 1),
                CommandPalette.ProjectFact(name: "fit-app", number: nil)]
let settings = [(id: "general", title: "General"), (id: "board", title: "Board")]
let none = CommandPalette.entries(selected: nil, agents: agents, cards: cards, projects: projects, settings: settings)
let some = CommandPalette.entries(selected: "elliot", agents: agents, cards: cards, projects: projects, settings: settings)
print("NONE=" + show(none))
print("SOME=" + show(some))
print("FILTER_STOP=" + show(CommandPalette.filter(some, query: "stop")))
print("FILTER_RAIL=" + show(CommandPalette.filter(some, query: "fix RAIL")))
print("FILTER_EMPTY=\(CommandPalette.filter(some, query: "  ").count == some.count)")
print("FILTER_NONE=\(CommandPalette.filter(some, query: "zzzz").count)")
let keys: [UInt16] = [126, 125, 36, 76, 53, 0, 40]
print("KEYS=" + keys.map { k in CommandPalette.key(for: k).map { "\($0)" } ?? "none" }.joined(separator: ","))
print("MOVED=\(CommandPalette.moved(0, by: -1, count: 4)),\(CommandPalette.moved(3, by: 1, count: 4)),\(CommandPalette.moved(1, by: 1, count: 4)),\(CommandPalette.moved(2, by: 1, count: 0))")
print("IDS_UNIQUE=\(Set(some.map(\.id)).count == some.count)")
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory) -> dict[str, str | list[str]]:
    folder = tmp_path_factory.mktemp("palette")
    intent = _block(_read(TRIAGE), "enum TriageIntent: Equatable {")
    verbs = _block(_read(VERBS), "enum Verbs {")
    keys = _read(TRIAGE_KEYS).replace("import Foundation", "")
    palette = _read(PALETTE).replace("import Foundation", "")
    place = _read(PANEL / "WindowPlace.swift").replace("import Foundation", "")
    commands = "\n".join(_read(PANEL / name).replace("import Foundation", "")
                         for name in ("WindowCommands.swift", "BoardPick.swift", "BoardKeys.swift"))
    source = folder / "PaletteProbe.swift"
    source.write_text("\n".join(["import Foundation", intent, verbs, place, commands, keys,
                                   palette, HARNESS]))
    executable = folder / "PaletteProbe"
    swift_build.build([], name=executable.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=300, missing="skip",
                      into=executable.parent)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    out: dict[str, str | list[str]] = {"GROUP": [], "ROW": []}
    for line in ran.stdout.splitlines():
        key, _, value = line.partition("=")
        if key in ("GROUP", "ROW"):
            out[key].append(value)  # type: ignore[union-attr]
        else:
            out[key] = value
    return out


# --- the window's one key table -------------------------------------------------


def test_each_window_chord_resolves_to_its_command(probe):
    assert probe["CHORD_K"] == "find"
    assert probe["CHORD_J"] == "nextWaiting"
    assert probe["CHORD_0"] == "column"
    assert probe["CHORD_CMD_0"] == "actualSize"
    assert probe["CHORD_SIDEBAR"] == "sidebar"
    assert probe["CHORD_PLAIN_K"] == "none"
    assert probe["PLACES"].count("go(") == 7
    assert probe["PROJECT_1"] == "project(1)"
    assert probe["TAB"] == "nextView,previousView"


def test_a_focused_terminal_hands_the_window_its_command_keys_only(probe):
    assert probe["TERM_K"] == "find"
    assert probe["TERM_0"] == "column"
    assert probe["TERM_CTL_1"] == "none", "⌃ digits stay the terminal's"
    assert probe["TERM_TAB"] == "none"
    code = _code(_read(TERMINAL_KEYS))
    assert "return .type([0x0c])" not in code
    assert code.count("WindowCommands.command(") == 1


def test_the_monitor_reads_the_window_keys_once_below_the_terminal_branch():
    code = _code(_read(MONITOR))
    assert code.count("WindowCommands.command(") == 1
    chord = code.index("WindowCommands.command(")
    assert code.index("TerminalFocus.holdsCaret(") < chord
    assert chord < code.index("if self.keys.controlFocused { return event }")
    assert chord < code.index("RailLayout.escapeRung(")
    assert chord < code.index("guard !self.keys.editing else { return event }")
    # Find steers its own list above the sheet guard.
    palette = code.index("CommandPalette.key(for: event.keyCode)")
    assert palette < code.index("if event.window?.isSheet == true || self.panel?.attachedSheet != nil")
    # A sheet opened over it keeps its own Return, Escape and arrows.
    rung = code[code.index("if CommandPaletteKeys.isOpen"):palette]
    assert "attachedSheet == nil" in rung and "isSheet == true" not in rung


def test_the_view_performs_the_window_commands():
    view = _code(_read(PANEL_VIEW))
    handler = _block(view, "private func handle(_ intent: TriageIntent) {")
    assert "case .window(let command):" in handler and "perform(command)" in handler
    perform = _block(view, "private func perform(_ command: WindowCommand) {")
    # The sender stamped the press; naming a key here would hide the menu.
    assert ".key" not in perform
    assert "case .find:" in perform and "openFind()" in perform
    assert "nav.toggleColumn(overlay: bands.overlayColumn)" in perform
    assert "nav.toggleSidebar()" in perform
    assert ".overlay(alignment: .top) { findPanel }" in view
    assert ".sheet(isPresented: $paletteShown" not in view


# --- the palette is a door onto existing verbs ------------------------------


def test_the_palette_lists_every_kind_with_the_verbs_own_shortcut(probe):
    entries = probe["SOME"].split(";")
    groups = {e.split("|")[0] for e in entries}
    assert groups == {"Selected agent", "Views", "Window", "Projects", "Agents",
                      "Cards", "Settings"}
    stop = next(e for e in entries if e.startswith("Selected agent|Stop|"))
    assert stop.split("|")[2] == "S" and stop.endswith(".stop)")
    assert any(e.startswith("Selected agent|Show summary|⌥⌘1|") for e in entries)
    assert any(e.startswith("Views|Dashboard|⌘1|") for e in entries)
    assert not any(e.startswith(("Views|Inbox|", "Views|Map|")) for e in entries)
    assert any(e.startswith("Views|Terminals|⌘3|") for e in entries)
    assert any(e.startswith("Views|Agents|⌘7|") for e in entries)
    assert any(e.startswith("Window|Chief Agent Column|⌥⌘0|") for e in entries)
    assert any(e.startswith("Window|Keyboard Shortcuts|⌘/|") for e in entries)
    assert any(e.startswith("Projects|Show dark-army|⌃1|") for e in entries)
    assert any(e.startswith("Projects|Show fit-app||") for e in entries)
    assert any(e.startswith("Projects|More projects…|⇧⌘O|") for e in entries)
    assert any(e.startswith("Agents|elliot||agent(") for e in entries)
    assert any(e.startswith("Cards|Fix the rail||card(") for e in entries)
    assert any(e.startswith("Settings|Settings › Board|⌘, ⌘2|") for e in entries)
    # The palette never lists itself.
    assert not any("⌘K" == e.split("|")[2] for e in entries)
    assert probe["IDS_UNIQUE"] == "true"


def test_the_agent_verbs_are_listed_only_while_an_agent_is_selected(probe):
    assert "Selected agent|" not in probe["NONE"]
    assert "Selected agent|" in probe["SOME"]


def test_the_filter_keeps_every_word_and_puts_title_prefixes_first(probe):
    assert probe["FILTER_STOP"].split(";")[0].startswith("Selected agent|Stop|")
    rail = probe["FILTER_RAIL"].split(";")
    assert rail[0].startswith("Cards|Fix the rail|"), rail
    assert probe["FILTER_EMPTY"] == "true"
    assert probe["FILTER_NONE"] == "0"


def test_the_palette_steers_by_four_keys_and_the_cursor_wraps(probe):
    assert probe["KEYS"] == "up,down,choose,choose,close,none,none"
    assert probe["MOVED"] == "3,0,2,0"


def test_the_palette_performs_only_verbs_the_panel_already_has():
    view = _code(_read(PANEL_VIEW))
    run = _block(view, "private func runPalettePending() {")
    for verb in ("handle(intent)", "goPlace(place, via: .palette)", "openTopWaiting()",
                 "openPage(next)", "show(row)", "board.openEditor(card, client: client)",
                 "board.soloProjectFilter(name)", "board.clearProjectFilter()",
                 "ProjectRailRules.requestPicker()", ".panelOpenSettings"):
        assert verb in run, verb
    palette = _code(_read(PALETTE))
    assert "import SwiftUI" not in palette and "import AppKit" not in palette
    # The words come from the key tables, not a second copy.
    assert "TriageKeys.table" in palette and "TriageKeys.detailChords" in palette
    assert "WindowCommands.glyph" in palette and "WindowPlace.views" in palette
    main = _code(_block(_read(MAIN), "private func installSettingsObserver() {"))
    assert "SettingsHomes.landing(word)" in main
    assert "self.settingsWindow?.state.section = section" in main


def test_the_palette_draws_an_empty_state_and_keycaps():
    view = _code(_read(PALETTE_VIEW))
    body = _block(view, "struct CommandPaletteView: View {")
    assert "LookEmptyPage(" in body
    assert "KeyCaps(shortcut: entry.shortcut)" in body
    assert ".quietHover()" in body


# --- the grouped shortcut sheet ----------------------------------------------


def test_the_sheet_has_seven_groups_from_the_one_table(probe):
    groups = probe["GROUP"]
    titles = [g.split("|", 1)[0] for g in groups]
    assert titles == ["Places", "Projects", "Agents", "Going", "Window",
                      "On the chosen card", "On the selected agent"]
    named = [k for g in groups for k in g.split("|", 1)[1].split(",")]
    for row in probe["ROW"]:
        assert named.count(row) == 1, row
    by_title = {g.split("|", 1)[0]: g.split("|", 1)[1] for g in groups}
    assert "⌘1 Dashboard" in by_title["Places"]
    assert "⌃1–⌃9 One project" in by_title["Projects"]
    assert "⌘K Find Anything…" in by_title["Going"]
    assert "⌥⌘0 Chief Agent Column" in by_title["Window"]
    assert "S stop" in by_title["On the selected agent"]
    assert "⌥⌘1 summary" in by_title["On the selected agent"]


def test_the_shortcut_key_opens_a_sheet():
    view = _code(_read(PANEL_VIEW))
    assert "Text(TriageLegend.line)" not in view, "the one-line legend is replaced"
    assert ".sheet(isPresented: $keysLegendShown)" in view
    assert "ShortcutSheet(close: { keysLegendShown = false })" in view
    sheet = _code(_block(_read(PALETTE_VIEW), "struct ShortcutSheet: View {"))
    assert "static let type: CGFloat = 12" in sheet
    assert "ForEach(TriageLegend.matching(query)" in sheet
    assert "KeyCaps(shortcut: key.glyph, size: Self.type)" in sheet
    assert ".keyboardShortcut(.cancelAction)" in sheet


# --- the fleet rail: dragged, kept, hidden -----------------------------------


def test_the_column_is_dragged_between_300_and_560():
    layout = _code(_read(RAIL_LAYOUT))
    for name in ("columnMin", "columnMax", "column"):
        assert f"WindowLayout.{name}" in layout
    places = _code(_read(PANEL / "WindowPlace.swift"))
    for value in ("300", "560", "340"):
        assert value in places
    assert "Swift.min(Swift.max(width.rounded(), min), max)" in layout
    assert "clamped(start - translation)" in layout
    divider = _block(layout, "struct FleetRailDivider: View {")
    assert ".resizableHorizontally()" in divider
    assert "commit(width)" in _block(divider, ".onEnded {")
    view = _code(_read(PANEL_VIEW))
    assert "@State private var railWidth: CGFloat = FleetRailLayout.stored()" in view
    scaffold = _code(_read(PANEL / "WindowScaffold.swift"))
    assert ".frame(width: columnWidth)" in scaffold
    assert "PanelPlacement.saveFleetRailWidth($0)" in scaffold
    assert "@Environment(\\.fleetRailWidth)" in _read(MAP)


def test_the_width_key_is_new_and_defaults_on_read():
    placement = _code(_read(PLACEMENT))
    assert 'static let fleetRailWidthKey = "fleet_rail_width"' in placement
    assert 'static let fleetRailHiddenKey = "fleet_rail_hidden"' in placement
    read = _block(placement, "static func fleetRailWidth() -> CGFloat? {")
    # Absent, a boolean, non-finite or out of bounds reads as nil — the default.
    assert "return nil" in read
    assert "CFBooleanGetTypeID()" in read
    assert "value >= FleetRailLayout.min" in read and "value <= FleetRailLayout.oldMax" in read
    layout = _code(_read(RAIL_LAYOUT))
    assert "PanelPlacement.fleetRailWidth() ?? standard" in layout
    hidden = _block(placement, "static func fleetRailHidden() -> Bool {")
    assert "return false" in hidden
    # Merge writes: the standard width and a shown rail remove their keys.
    save = _block(placement, "static func saveFleetRailWidth(_ width: CGFloat) {")
    assert "var body = readBody()" in save
    assert "body.removeValue(forKey: fleetRailWidthKey)" in save


def test_the_toolbar_button_and_option_command_zero_work_the_column():
    toolbar = _code(_read(PANEL / "WindowToolbar.swift"))
    assert "onColumn" in toolbar
    assert '" — ⌥⌘0"' in _read(RAIL_LAYOUT)
    view = _code(_read(PANEL_VIEW))
    assert "onColumn: { perform(.column) }" in view
    nav = _code(_read(PANEL / "WindowNav.swift"))
    assert "PanelPlacement.saveChiefColumnState(column)" in nav


def test_the_contract_restates_the_pass():
    contract = _read(CONTRACT)
    for phrase in ("⌘K", "⌘J", "⌥⌘0", "fleet_rail_width", "300 and 560"):
        assert phrase in contract, phrase
