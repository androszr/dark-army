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
import shutil
import subprocess
from pathlib import Path

import pytest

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


def _swiftc() -> str:
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    return swiftc


HARNESS = r'''
func show(_ e: [CommandPalette.Entry]) -> String {
    e.map { "\($0.group.rawValue)|\($0.title)|\($0.shortcut)|\($0.action)" }.joined(separator: ";")
}
func chord(_ code: UInt16, _ cmd: Bool, _ opt: Bool, _ ctl: Bool = false, _ sh: Bool = false) -> String {
    TriageKeys.windowChord(keyCode: code, command: cmd, option: opt, control: ctl, shift: sh)
        .map { "\($0)" } ?? "none"
}
print("CHORD_K=" + chord(40, true, false))
print("CHORD_J=" + chord(38, true, false))
print("CHORD_OPT_K=" + chord(40, true, true))
print("CHORD_0=" + chord(29, true, true))
print("CHORD_CMD_0=" + chord(29, true, false))
print("CHORD_SHIFT_0=" + chord(29, true, true, false, true))
print("CHORD_PLAIN_K=" + chord(40, false, false))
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
    source = folder / "PaletteProbe.swift"
    source.write_text("\n".join(["import Foundation", intent, verbs, keys, palette, HARNESS]))
    executable = folder / "PaletteProbe"
    built = subprocess.run([_swiftc(), str(source), "-o", str(executable)],
                           capture_output=True, text=True, timeout=300)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0, ran.stderr
    out: dict[str, str | list[str]] = {"GROUP": [], "ROW": []}
    for line in ran.stdout.splitlines():
        key, _, value = line.partition("=")
        if key in ("GROUP", "ROW"):
            out[key].append(value)  # type: ignore[union-attr]
        else:
            out[key] = value
    return out


# --- ⌘K, never ⌘J -------------------------------------------------------------


def test_command_k_opens_the_palette_and_command_j_is_bound_to_nothing(probe):
    assert probe["CHORD_K"] == "openPalette"
    assert probe["CHORD_J"] == "none", "⌘J is the jump list's own card"
    assert probe["CHORD_OPT_K"] == "none"
    assert probe["CHORD_PLAIN_K"] == "none"
    keys = _code(_read(TRIAGE_KEYS))
    assert "keyCode: 40, option: false, intent: .openPalette" in keys
    assert "keyCode: 38" not in keys
    # Nothing in the panel binds ⌘J by a SwiftUI shortcut either.
    for path in PANEL.glob("*.swift"):
        code = _code(path.read_text())
        assert not re.search(r'keyboardShortcut\("j"', code), path.name
        assert not re.search(r'keyEquivalent:\s*"j"', code), path.name


def test_option_command_zero_hides_the_rail_and_only_that_chord(probe):
    assert probe["CHORD_0"] == "toggleFleetRail"
    assert probe["CHORD_CMD_0"] == "none", "⌘0 alone is not the rail's"
    assert probe["CHORD_SHIFT_0"] == "none"
    intents = _code(_block(_read(TRIAGE), "enum TriageIntent: Equatable {"))
    assert "case openPalette, toggleFleetRail" in intents


def test_the_monitor_reads_the_window_chords_once_below_the_terminal_branch():
    code = _code(_read(MONITOR))
    assert code.count("TriageKeys.windowChord(") == 1
    chord = code.index("TriageKeys.windowChord(")
    # Below the hosted terminal (which keeps ⌘K as its clear), above the
    # switcher guard and Escape and the caret guards.
    assert code.index("TerminalFocus.holdsCaret(") < chord
    assert chord < code.index("if self.keys.controlFocused { return event }")
    assert chord < code.index("RailLayout.escapeRung(")
    assert chord < code.index("guard !self.keys.editing else { return event }")
    # The palette steers its own list above the sheet guard.
    palette = code.index("CommandPalette.key(for: event.keyCode)")
    assert palette < code.index("if event.window?.isSheet == true || self.panel?.attachedSheet != nil")


def test_a_focused_terminal_keeps_command_k_and_hands_back_option_command_zero():
    code = _code(_read(TERMINAL_KEYS))
    assert 'case "k": return .type([0x0c])' in code
    assert code.count("TriageKeys.windowChord(") == 1
    option_block = code[code.index("if option {"):]
    assert "TriageKeys.windowChord(" in option_block[:option_block.index('if letter == "o"')]


def test_the_view_opens_the_palette_and_toggles_the_rail_on_the_intents():
    view = _code(_read(PANEL_VIEW))
    handler = _block(view, "private func handle(_ intent: TriageIntent) {")
    assert "case .openPalette:" in handler and "paletteShown = true" in handler
    assert "case .toggleFleetRail:" in handler
    assert "setRailHidden(!railHidden)" in handler
    assert ".sheet(isPresented: $paletteShown, onDismiss: runPalettePending)" in view


# --- the palette is a door onto existing verbs ------------------------------


def test_the_palette_lists_every_kind_with_the_verbs_own_shortcut(probe):
    entries = probe["SOME"].split(";")
    groups = {e.split("|")[0] for e in entries}
    assert groups == {"Selected agent", "Views", "Window", "Projects", "Agents",
                      "Cards", "Settings"}
    stop = next(e for e in entries if e.startswith("Selected agent|Stop|"))
    assert stop.split("|")[2] == "S" and stop.endswith(".stop)")
    assert any(e.startswith("Selected agent|Show summary|⌥⌘1|") for e in entries)
    assert any(e.startswith("Views|Inbox|⌃⇥|") for e in entries)
    assert any(e.startswith("Views|Terminals||") for e in entries)
    assert any(e.startswith("Window|Hide or show the fleet rail|⌥⌘0|") for e in entries)
    assert any(e.startswith("Window|Keyboard shortcuts|?|") for e in entries)
    assert any(e.startswith("Projects|Show dark-army|⌘1|") for e in entries)
    assert any(e.startswith("Projects|Show fit-app||") for e in entries)
    assert any(e.startswith("Projects|More projects…|⌘P|") for e in entries)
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
    for verb in ("handle(intent)", "showBoard()", "toggleTerminals()", "openInbox()",
                 "openPage(next)", "show(row)", "board.openEditor(card, client: client)",
                 "board.soloProjectFilter(name)", "board.clearProjectFilter()",
                 "ProjectRailRules.requestPicker()", ".panelOpenSettings"):
        assert verb in run, verb
    palette = _code(_read(PALETTE))
    assert "import SwiftUI" not in palette and "import AppKit" not in palette
    # The words come from the key tables, not a second copy.
    assert "TriageKeys.table" in palette and "TriageKeys.detailChords" in palette
    assert "TriageKeys.windowChords" in palette
    main = _code(_block(_read(MAIN), "private func installSettingsObserver() {"))
    assert "SettingsSectionID.init(rawValue:)" in main
    assert "self.settingsWindow?.state.section = section" in main


def test_the_palette_draws_an_empty_state_and_keycaps():
    view = _code(_read(PALETTE_VIEW))
    body = _block(view, "struct CommandPaletteView: View {")
    assert "Blankslate(mark: .symbol(" in body
    assert "KeyCaps(shortcut: entry.shortcut)" in body
    assert ".quietHover()" in body


# --- the grouped shortcut sheet ----------------------------------------------


def test_the_sheet_has_four_groups_naming_every_table_key_once(probe):
    groups = probe["GROUP"]
    titles = [g.split("|", 1)[0] for g in groups]
    assert titles == ["Navigation", "Agent", "Board", "Window"]
    named = [k for g in groups for k in g.split("|", 1)[1].split(",")]
    for row in probe["ROW"]:
        assert named.count(row) == 1, row
    by_title = {g.split("|", 1)[0]: g.split("|", 1)[1] for g in groups}
    assert "↑↓ select" in by_title["Navigation"] and "/ filter" in by_title["Navigation"]
    assert "S stop" in by_title["Agent"] and "⌥⌘1 summary" in by_title["Agent"]
    assert "⌘P more projects" in by_title["Board"]
    assert "⌘K commands" in by_title["Window"] and "⌥⌘0 fleet rail" in by_title["Window"]
    assert "? keys" in by_title["Window"]


def test_the_question_mark_opens_a_sheet_not_a_line_under_the_bar():
    view = _code(_read(PANEL_VIEW))
    assert "Text(TriageLegend.line)" not in view, "the one-line legend is replaced"
    assert ".sheet(isPresented: $keysLegendShown)" in view
    assert "ShortcutSheet(close: { keysLegendShown = false })" in view
    sheet = _code(_block(_read(PALETTE_VIEW), "struct ShortcutSheet: View {"))
    assert "static let type: CGFloat = 12" in sheet
    assert "ForEach(TriageLegend.groups" in sheet
    assert "KeyCaps(shortcut: key.glyph, size: Self.type)" in sheet
    assert ".keyboardShortcut(.cancelAction)" in sheet


# --- the fleet rail: dragged, kept, hidden -----------------------------------


def test_the_rail_is_dragged_between_360_and_640():
    layout = _code(_read(RAIL_LAYOUT))
    assert "static let min: CGFloat = 360" in layout
    assert "static let max: CGFloat = 640" in layout
    assert "static let standard: CGFloat = PanelMetrics.width" in layout
    assert "Swift.min(Swift.max(width.rounded(), min), max)" in layout
    assert "clamped(start - translation)" in layout
    divider = _block(layout, "struct FleetRailDivider: View {")
    assert ".resizableHorizontally()" in divider
    assert "commit(width)" in _block(divider, ".onEnded {")
    view = _code(_read(PANEL_VIEW))
    assert "@State private var railWidth: CGFloat = FleetRailLayout.stored()" in view
    assert ".frame(width: railWidth)" in view
    assert ".frame(width: PanelMetrics.width)" not in view
    assert "PanelPlacement.saveFleetRailWidth($0)" in view
    assert "@Environment(\\.fleetRailWidth)" in _read(MAP)


def test_the_width_key_is_new_and_defaults_on_read():
    placement = _code(_read(PLACEMENT))
    assert 'static let fleetRailWidthKey = "fleet_rail_width"' in placement
    assert 'static let fleetRailHiddenKey = "fleet_rail_hidden"' in placement
    read = _block(placement, "static func fleetRailWidth() -> CGFloat? {")
    # Absent, a boolean, non-finite or out of bounds reads as nil — the default.
    assert "return nil" in read
    assert "CFBooleanGetTypeID()" in read
    assert "value >= FleetRailLayout.min" in read and "value <= FleetRailLayout.max" in read
    layout = _code(_read(RAIL_LAYOUT))
    assert "PanelPlacement.fleetRailWidth() ?? standard" in layout
    hidden = _block(placement, "static func fleetRailHidden() -> Bool {")
    assert "return false" in hidden
    # Merge writes: the standard width and a shown rail remove their keys.
    save = _block(placement, "static func saveFleetRailWidth(_ width: CGFloat) {")
    assert "var body = readBody()" in save
    assert "body.removeValue(forKey: fleetRailWidthKey)" in save


def test_a_bar_button_and_option_command_zero_hide_the_rail():
    bar = _code(_read(BRAND_BAR))
    assert "var onRail: (() -> Void)? = nil" in bar
    button = bar[bar.index("if let onRail {"):bar.index("if let onKeys {")]
    assert '.help(FleetRailLayout.tooltip(hidden: railHidden))' in button
    assert ".clickable()" in button
    assert '.accessibilityLabel("Fleet rail")' in button
    layout = _read(RAIL_LAYOUT)
    assert '" — ⌥⌘0"' in layout
    view = _code(_read(PANEL_VIEW))
    assert "onRail: { setRailHidden(!railHidden) }" in view
    assert "if !railHidden {" in view
    assert "PanelPlacement.saveFleetRailHidden(hidden)" in view


def test_the_contract_restates_the_pass():
    contract = _read(CONTRACT)
    for phrase in ("⌘K", "⌥⌘0", "fleet_rail_width", "360", "640", "Never ⌘J"):
        assert phrase in contract, phrase
