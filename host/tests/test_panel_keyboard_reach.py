"""Every Mac verb can be reached by pointer, keyboard and screen reader.

`plans/2026-09-25-usability-accessibility-pass.md`, Phases 1 and 5. Source
pins over `panel/Sources/BobPanel`, plus the two pure pieces *run* under
`swiftc` (the `test_card_action_weight.py` harness shape): the triage table
the key monitor reads, with the legend composed from it, and the inbox row's
spoken sentence. What they cannot see — a focus ring, a key reaching a real
`NSEvent` monitor, what VoiceOver says aloud — is the plan's two manual rows.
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
VERBS = PANEL / "Verbs.swift"
INBOX = PANEL / "Inbox.swift"
INBOX_VIEW = PANEL / "InboxView.swift"
ROW_BARS = PANEL / "RowBars.swift"
PROCESS_TABLE = PANEL / "ProcessTable.swift"
PROJECT_TABS = PANEL / "ProjectTabs.swift"
PANEL_VIEW = PANEL / "PanelView.swift"
BRAND_BAR = PANEL / "SettingsSection.swift"
CARD_VIEW = PANEL / "BoardCardView.swift"

#: Every character the monitor performs by table, and the intent it sends.
KEYS = {" ": "open", "d": "dismiss", "s": "stop", "r": "retire",
        "w": "wrapUp", "/": "focusFilter", "?": "toggleKeys"}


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


def _run_swift(tmp_path: Path, name: str, sources: list[str], args: list[str]) -> str:
    path = tmp_path / f"{name}.swift"
    executable = tmp_path / name
    path.write_text("\n".join(sources))
    built = subprocess.run([_swiftc(), str(path), "-o", str(executable)],
                           capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(executable), *args],
                         capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0, ran.stderr
    return ran.stdout


@pytest.fixture(scope="module")
def triage_probe(tmp_path_factory) -> dict:
    """The table, run: the intent per probe character and the legend line."""
    folder = tmp_path_factory.mktemp("triage-keys")
    intent = _block(_read(TRIAGE), "enum TriageIntent: Equatable {")
    verbs = _block(_read(VERBS), "enum Verbs {")
    keys = _read(TRIAGE_KEYS).replace("import Foundation", "")
    harness = (
        "for c in CommandLine.arguments.dropFirst() {\n"
        "    let key = c == \"SPACE\" ? \" \" : c\n"
        "    if let i = TriageKeys.intent(for: key) { print(\"\\(c)=\\(i)\") }\n"
        "    else { print(\"\\(c)=none\") }\n"
        "}\n"
        "print(\"LEGEND=\" + TriageLegend.line)\n"
        "for row in TriageKeys.table { print(\"WORD=\" + row.word) }\n")
    out = _run_swift(folder, "TriageProbe",
                     ["import Foundation", intent, verbs, keys, harness],
                     ["SPACE", "d", "s", "r", "w", "/", "?", "x", "\t"])
    lines = out.splitlines()
    intents = dict(line.split("=", 1) for line in lines[:9])
    legend = next(line[len("LEGEND="):] for line in lines if line.startswith("LEGEND="))
    words = [line[len("WORD="):] for line in lines if line.startswith("WORD=")]
    return {"intents": intents, "legend": legend, "words": words}


# --- the key monitor reads one table ----------------------------------------


def test_the_monitor_reads_the_intent_table_not_literal_letters():
    code = _code(_read(MONITOR))
    for letter in ("d", "s", "r", "w", " ", "/"):
        assert f'case "{letter}":' not in code, letter
    assert code.count("TriageKeys.intent(") == 1
    # A character the table does not name is handed back to AppKit.
    tail = code[code.index("TriageKeys.intent("):]
    assert "return event" in tail


def test_tab_is_handed_back_and_the_rail_tabs_ride_control_tab():
    code = _code(_read(MONITOR))
    assert code.count("case 48:") == 1
    branch = code[code.index("case 48:"):]
    branch = branch[:branch.index("default: break")]
    assert ".control" in branch
    assert "return event" in branch
    assert ".nextTab" in branch and ".prevTab" in branch
    # The chord sits below the terminal guard, like every triage rung.
    assert code.index("TerminalFocus.holdsCaret(") < code.index("case 48:")
    view = _code(_read(PANEL_VIEW))
    assert "cycleRailTab(1)" in view and "cycleRailTab(-1)" in view
    assert "let all = Tab.allCases" in _block(view, "private func cycleRailTab(")


def test_every_letter_resolves_to_its_intent(triage_probe):
    """`s` is Stop and `r` Delete, by running the table the monitor reads."""
    intents = triage_probe["intents"]
    for key, intent in KEYS.items():
        assert intents["SPACE" if key == " " else key] == intent, key
    assert intents["x"] == "none"
    assert intents["\t"] == "none", "a plain Tab must reach AppKit"


def test_the_legend_names_every_key_the_monitor_performs(triage_probe):
    legend = triage_probe["legend"]
    for word in triage_probe["words"]:
        assert word in legend, word
    for glyph in ("⎵", "D", "S", "R", "W", "/", "?", "↑↓", "⏎", "⌃⇥", "⎋",
                  "⌥⌘1", "⌥⌘2", "⌘K", "⌥⌘0"):
        assert glyph in legend, glyph
    assert "stop" in triage_probe["words"] and "delete" in triage_probe["words"]


def test_the_monitor_reads_the_detail_tab_chord_once_above_escape():
    """⌥⌘1 / ⌥⌘2 sit below the switcher guard and above Escape and the
    caret guards: the chord types nothing, so it works with the caret in a
    reply box. One call, gated on a detail with tabs being on show."""
    code = _code(_read(MONITOR))
    assert code.count("TriageKeys.detailChord(") == 1
    chord = code.index("TriageKeys.detailChord(")
    assert code.index("if self.keys.controlFocused { return event }") < chord
    assert chord < code.index("RailLayout.escapeRung(")
    assert "if self.keys.detailTabsShown {" in code[:chord]
    # The table stays Foundation-only: `triage_probe` compiles it on its own.
    keys = _read(TRIAGE_KEYS)
    assert "import SwiftUI" not in keys and "import AppKit" not in keys


def test_the_legend_is_a_sheet_behind_a_keys_chip_and_the_question_mark():
    """Since the UI audit (B4, 6 Dec 2026) the **?** button and the `?` key
    open a grouped sheet (`ShortcutSheet`, `TriageLegend.groups`) in place
    of the one-line legend under the bar; still a view, never a tooltip
    (`test_mac_keyboard_and_layout.py` pins the groups)."""
    view = _code(_read(PANEL_VIEW))
    assert "@State private var keysLegendShown = false" in view
    assert "Text(TriageLegend.line)" not in view
    assert ".sheet(isPresented: $keysLegendShown)" in view
    assert "ForEach(TriageLegend.groups" in _read(PANEL / "CommandPaletteView.swift")
    assert "onKeys: { keysLegendShown.toggle() }" in view
    handler = view[view.index("case .toggleKeys:"):]
    assert handler.split("\n", 2)[1].strip() == "keysLegendShown.toggle()"
    bar = _code(_read(BRAND_BAR))
    chip = bar[bar.index('Button("?", action: onKeys)'):]
    chip = chip[:chip.index("SettingsButton(")]
    assert ".clickable()" in chip
    assert '.accessibilityLabel("Keyboard shortcuts")' in chip
    assert ".help(" not in chip, "the legend is a view, not a tooltip"
    assert _code(_read(TRIAGE)).count("case toggleKeys") == 1


# --- Stop and Delete are drawn ------------------------------------------------


def test_stopbar_and_deletebar_are_drawn_over_the_same_gate():
    bars = _code(_read(ROW_BARS))
    stop = _block(bars, "struct StopBar: View {")
    delete = _block(bars, "struct DeleteBar: View {")
    assert "actions.armedStop == agent.id" in stop
    assert "actions.stop(agent, client: client)" in stop
    # UI audit B2: the armed label is the strip's question; the inline
    # `[Cancel] [Stop]` pair confirms.
    assert 'Verbs.stop.armedLabel + " " + Self.armedPrompt' in stop
    assert "Button(Verbs.stop.label)" in stop
    assert "cancel: armed ? { actions.disarm() } : nil" in stop
    assert "actions.armedRetire == agent.id" in delete
    assert "actions.retire(agent, client: client)" in delete
    assert 'Verbs.delete.armedLabel + " " + Self.armedPrompt' in delete
    assert "Button(Verbs.delete.label)" in delete
    assert "cancel: armed ? { actions.disarm() } : nil" in delete
    for block in (stop, delete):
        assert "AlarmOutline(color: Theme.alarm" in block
        assert "AlarmOutline(variant: .danger" in block
        assert ".clickable(" in block
        assert ".accessibilityLabel(Verbs." in block
    # The confirming press is never on the arming spot (UI audit B2), and the
    # pair does not jump across the pane: armed, the strip and Close terminal
    # keep the question's line, trailing `[Verb] [Cancel]` after a Spacer, so
    # Cancel takes the arming spot and a double click lands on Cancel.
    # Unarmed, the verb sits trailing after the same Spacer.
    for name in ("struct ArmedVerbStrip<Control: View>: View {",
                 "struct WrapUpBar: View {"):
        strip = _block(bars, name)
        armed_branch, unarmed_branch = strip.split("} else {", 1)
        assert "HStack(alignment: .firstTextBaseline, spacing: 8)" in armed_branch, name
        assert "VStack(alignment: .leading" not in armed_branch, name
        verb = "control()" if "control()" in armed_branch else "closeButton(armed: true"
        assert armed_branch.index("Spacer(minLength: 8)") < armed_branch.index(verb), name
        assert armed_branch.index(verb) < armed_branch.index('Button("Cancel"'), name
        assert "Spacer(minLength: 8)" in unarmed_branch, name
        assert '"Cancel"' not in unarmed_branch, name
    pane = _code(_block(_read(PROCESS_TABLE), "struct StdoutPane: View {"))
    assert pane.count("StopBar(") == 1 and pane.count("DeleteBar(") == 1
    assert "if agent.canStop" in pane
    assert "if category == .abandoned {" in pane
    assert pane.index("StopBar(") < pane.index("LowPriorityBar(")


def test_the_small_chips_and_hide_reach_past_their_drawing():
    table = _code(_read(PROCESS_TABLE))
    chip = table[table.index("private func chip("):]
    chip = chip[:chip.index("Color.clear.frame(width: Self.chipSize")]
    assert ".contentShape(Rectangle().inset(by: -6))" in chip
    hide = table[table.index("if agent.canHide {"):]
    hide = hide[:hide.index(".accessibilityHint(")]
    assert "Text(Verbs.hide.label)" in hide
    assert ".contentShape(Rectangle().inset(by: -6))" in hide


# --- the inbox row is a button ------------------------------------------------


def test_the_inbox_row_is_a_button_with_a_spokenlabel():
    view = _code(_read(INBOX_VIEW))
    assert "onTapGesture { onOpen" not in view
    assert view.count("Inbox.spokenLabel(") == 1
    entry = _block(view, "private func entry(_ item: InboxItem, now: TimeInterval) -> some View {")
    assert "Button(action: { onOpen(item) })" in entry
    assert ".buttonStyle(.plain)" in entry
    # The spoken age rides the same tick as the drawn one, never `Date()`.
    assert "FleetAge.spoken(startedAt: item.since, now: now)" in entry
    assert "sentence: Inbox.sentence(for: item, refusal: refusal(item)," in entry
    # UI audit B2: Dismiss fires at once and leaves a 5-second Undo, held
    # client-side (`holdDismiss`), from the pointer and VoiceOver alike.
    assert "Button(Verbs.dismiss.label) { holdDismiss(item) }" in entry
    row = _block(view, "private func row(_ item: InboxItem) -> some View {")
    assert "TimelineView(Clocks.SecondHand()) { context in" in row
    assert "entry(item, now: context.date.timeIntervalSince1970)" in row


def test_the_spokenlabel_reads_the_drawn_fields_in_order(tmp_path):
    """Run the function itself, beside only the types it reads: the file as
    a whole also needs the fleet's models (`test_phone_inbox.py` stubs them)."""
    inbox = _read(INBOX)
    types = [_block(inbox, start) for start in (
        "enum InboxKind: Int, CaseIterable, Hashable {",
        "enum InboxWireKind: Int, Hashable {",
        "enum InboxTarget: Hashable {",
        "struct InboxItem: Identifiable, Hashable {",
    )]
    spoken = _block(inbox, "static func spokenLabel(")
    main = "import Foundation\n" + "\n".join(types) + "\nenum Inbox {\n" + spoken + "\n}\n" + (
        "let dated = InboxItem(wire: .question, project: \"p\", title: \"Zosia\",\n"
        "    detail: \"May I run the tests?\", target: .session(\"s1\"), cardId: \"\",\n"
        "    sessionId: \"s1\", since: 100)\n"
        "print(Inbox.spokenLabel(for: dated, waited: \"5 minutes\"))\n"
        "let undated = InboxItem(wire: .endedWork, project: \"p\", title: \"Ship it\",\n"
        "    detail: \"\", target: .card(\"c1\"), cardId: \"c1\")\n"
        "print(Inbox.spokenLabel(for: undated, waited: \"\"))\n"
        "print(Inbox.spokenLabel(for: dated, waited: \"1 minute\",\n"
        "    sentence: \"Dark Army cannot reach that terminal.\"))\n")
    out = _run_swift(tmp_path, "SpokenProbe", [main], [])
    assert out.splitlines() == [
        "answer, Zosia, waiting 5 minutes, May I run the tests?",
        "look at, Ship it",
        "answer, Zosia, waiting 1 minute, May I run the tests?, "
        "Dark Army cannot reach that terminal.",
    ]


# --- the tile, the tab and the dim verbs --------------------------------------


def test_a_card_tile_opens_for_a_screen_reader():
    card = _code(_read(CARD_VIEW))
    body = card[card.index(".onTapGesture(count: 2) { openDetail() }"):]
    body = body[:body.index("private var ")]
    assert ".accessibilityAddTraits(.isButton)" in body
    assert '.accessibilityAction(named: "Open card") { openDetail() }' in body
    assert ".accessibilityAction { openDetail() }" in body


def test_a_flagged_project_tab_says_needs_you_and_draws_a_mark():
    tabs = _code(_read(PROJECT_TABS))
    chip = tabs[tabs.index("private func tabChip("):]
    assert '"\\(tab.title), \\(count), needs you"' in chip
    assert 'Text("!")' in chip
    assert chip.index("Circle()") < chip.index('Text("!")')


def test_dim_verbs_carry_a_focus_affordance():
    card = _read(CARD_VIEW)
    weighted = card[card.index("private func weighted<Content: View>("):]
    weighted = weighted[:weighted.index("\n    }\n") + 6]
    assert ".underline(hovered || focused" in weighted
    assert "Theme.dim" in weighted
    assert "Theme.faint" not in weighted
    assert "DimVerbFocus {" in weighted
    focus = _block(_code(card), "private struct DimVerbFocus<Content: View>: View {")
    assert "@FocusState private var focused: Bool" in focus
    assert ".focused($focused)" in focus
    assert ".onHover { hovered = $0 }" in focus
    chip = card[card.index("private func jumpChip("):]
    chip = chip[:chip.index("\n    }\n")]
    assert "jumpHover || jumpFocus == key" in chip
    assert ".focused($jumpFocus, equals: key)" in chip


# --- a focused control takes Return and Space ---------------------------------

KEYBOARD_FOCUS = PANEL / "KeyboardFocus.swift"

#: (key code, characters, a control focused) -> hands the press to it.
HANDS = (
    (36, "\r", True, "true"),     # Return presses the focused control
    (76, "\u0003", True, "true"),  # keypad Enter too
    (49, " ", True, "true"),      # Space
    (1, "s", True, "false"),      # a letter stays triage
    (125, "", True, "false"),     # so do the arrows
    (36, "\r", False, "false"),   # nothing focused: Return is triage
    (49, " ", False, "false"),    # nothing focused: Space is triage
)


def test_the_focused_control_verdict_by_running_it(tmp_path):
    intent = _block(_read(TRIAGE), "enum TriageIntent: Equatable {")
    verbs = _block(_read(VERBS), "enum Verbs {")
    keys = _read(TRIAGE_KEYS).replace("import Foundation", "")
    harness = (
        "let args = Array(CommandLine.arguments.dropFirst())\n"
        "var i = 0\n"
        "while i + 2 < args.count {\n"
        "    let chars = args[i + 1] == \"SPACE\" ? \" \" : args[i + 1]\n"
        "    print(TriageKeys.handsToControl(keyCode: UInt16(args[i])!, characters: chars,\n"
        "                                    controlFocused: args[i + 2] == \"1\"))\n"
        "    i += 3\n"
        "}\n"
        "print(TriageKeys.intent(for: \" \").map { \"\\($0)\" } ?? \"none\")\n")
    args: list[str] = []
    for code, chars, focused, _ in HANDS:
        args += [str(code), "SPACE" if chars == " " else chars, "1" if focused else "0"]
    out = _run_swift(tmp_path, "HandsProbe",
                     ["import Foundation", intent, verbs, keys, harness], args)
    lines = out.splitlines()
    assert lines[:-1] == [expected for *_, expected in HANDS]
    # Space is still Unfold when nothing is focused: the table did not move.
    assert lines[-1] == "open"


def test_the_monitor_performs_the_verdict_below_the_guards():
    code = _code(_read(MONITOR))
    assert code.count("TriageKeys.handsToControl(") == 1
    call = code.index("TriageKeys.handsToControl(")
    assert "controlFocused: FocusedControls.shared.holdsFocus" in code[call:call + 300]
    assert code.index("TerminalFocus.holdsCaret(") < call
    assert code.index("DictationFocus.isEditing(event.window") < call
    assert call < code.index("case 36, 76:") < code.index("TriageKeys.intent(")
    assert "return event" in code[call:code.index("case 126:")]


def test_one_writer_claims_focus_and_every_claim_withdraws():
    """Only `ClaimsKeyboardFocus` notes a claim; it withdraws on disappear,
    ignores covered content and presses only for the control itself."""
    panel_sources = {p.name: _code(_read(p)) for p in sorted(PANEL.glob("*.swift"))}
    writers = [name for name, code in panel_sources.items()
               if "FocusedControls.shared.note(" in code]
    assert writers == ["KeyboardFocus.swift"]
    focus = panel_sources["KeyboardFocus.swift"]
    claims = _block(focus, "struct ClaimsKeyboardFocus: ViewModifier {")
    assert claims.count("FocusedControls.shared.note(") == 2
    assert "onChange(of: focused && !suppressed, initial: true)" in claims
    assert ".onDisappear { FocusedControls.shared.note(id, focused: false) }" in claims
    assert "guard focused, !suppressed, let onPress else { return .ignored }" in claims
    assert "claimed.focusable(false)" in claims
    registry = _block(focus, "final class FocusedControls {")
    assert "var holdsFocus: Bool { !ids.isEmpty }" in registry
    assert "func clear()" in registry
    reporter = _block(focus, "struct ReportsKeyboardFocus: ViewModifier {")
    assert ".focused($focused)" in reporter
    assert ".modifier(ClaimsKeyboardFocus(focused: focused, keys: keys, onPress: onPress))" in reporter
    for path in (INBOX_VIEW, CARD_VIEW, ROW_BARS, PROJECT_TABS, PANEL_VIEW, BRAND_BAR,
                 PROCESS_TABLE):
        assert ".reportsKeyboardFocus(" in panel_sources[path.name], path.name
    card = panel_sources["BoardCardView.swift"]
    dim = _block(card, "private struct DimVerbFocus<Content: View>: View {")
    assert ".modifier(ClaimsKeyboardFocus(focused: focused))" in dim
    assert ".modifier(ClaimsKeyboardFocus(focused: jumpFocus == key))" in card
    # The entry and the tile press on Return only through the claim, which
    # acts for the focused view itself (a child's Return never bubbles up).
    for name in ("InboxView.swift", "BoardCardView.swift"):
        assert ".onKeyPress(" not in panel_sources[name], name


def test_the_remaining_drawn_verbs_report_focus():
    bars = _code(_read(ROW_BARS))
    for name in ("struct WrapUpBar: View {", "struct LowPriorityBar: View {"):
        assert ".reportsKeyboardFocus()" in _block(bars, name), name
    table = _code(_read(PROCESS_TABLE))
    chip = table[table.index("private func chip("):]
    chip = chip[:chip.index("Color.clear.frame(width: Self.chipSize")]
    assert ".reportsKeyboardFocus()" in chip
    hide = table[table.index("if agent.canHide {"):]
    hide = hide[:hide.index(".accessibilityHint(")]
    assert ".reportsKeyboardFocus()" in hide
    tabs = _code(_read(PROJECT_TABS))
    tab_chip = tabs[tabs.index("private func tabChip("):]
    assert ".disabled(!enabled)" in tab_chip[:tab_chip.index(".accessibilityLabel(")]


def test_a_focused_tile_and_inbox_entry_open_on_return():
    card = _code(_read(CARD_VIEW))
    tile = card[card.index(".onTapGesture(count: 2) { openDetail() }"):]
    tile = tile[:tile.index("private var ")]
    assert ".focusable(!keyboardSuppressed, interactions: .activate)" in tile
    assert ".reportsKeyboardFocus(keys: [.return, .space]," in tile
    # A card already being deleted takes no press.
    assert "onPress: isDeleting ? nil : { openDetail() })" in tile
    entry = _block(_code(_read(INBOX_VIEW)),
                   "private func entry(_ item: InboxItem, now: TimeInterval) -> some View {")
    assert ".reportsKeyboardFocus(onPress: { onOpen(item) })" in entry


def test_an_arrow_ends_the_focused_controls_claim(tmp_path):
    """The selection and the focus are never two cursors: the verdict, run."""
    intent = _block(_read(TRIAGE), "enum TriageIntent: Equatable {")
    verbs = _block(_read(VERBS), "enum Verbs {")
    keys = _read(TRIAGE_KEYS).replace("import Foundation", "")
    harness = ("for c in CommandLine.arguments.dropFirst() {\n"
               "    print(TriageKeys.endsControlFocus(keyCode: UInt16(c)!))\n"
               "}\n")
    codes = ["123", "124", "125", "126", "36", "76", "49", "1", "48", "53"]
    out = _run_swift(tmp_path, "EndsProbe",
                     ["import Foundation", intent, verbs, keys, harness], codes)
    assert out.split() == ["true"] * 4 + ["false"] * 6
    code = _code(_read(MONITOR))
    ends = code.index("TriageKeys.endsControlFocus(keyCode: event.keyCode)")
    assert code.index("TriageKeys.handsToControl(") < ends < code.index("case 126:")
    block = code[ends:code.index("case 126:")]
    assert "FocusedControls.shared.clear()" in block
    assert "self.panel?.makeFirstResponder(nil)" in block


def test_a_selection_change_and_a_covered_board_claim_nothing():
    view = _code(_read(PANEL_VIEW))
    watcher = view[view.index(".onChange(of: selected) { _, now in"):]
    watcher = watcher[:watcher.index("syncKeyFlags()")]
    assert "FocusedControls.shared.clear()" in watcher
    cover = view[view.index(".opacity(boardCovered ? 0 : 1)"):]
    cover = cover[:cover.index("if case .history = workspacePane {")]
    assert ".allowsHitTesting(!boardCovered)" in cover
    assert ".environment(\\.keyboardClaimsSuppressed, boardCovered)" in cover


def test_rarely_opened_pages_are_top_bar_chips_not_strip_tabs():
    view = _code(_read(PANEL_VIEW))
    assert "static let primary: [Tab] = [.inbox, .agents, .map]" in view
    assert "static let tucked: [Tab] = [.reports, .history]" in view
    assert "case review" not in view and "case worktrees" not in view
    assert "case comm" not in view, "Comm is a group in the Terminals view, not a rail tab"
    assert "tuckedTabsMenu" not in view, "the strip's ⋯ menu is gone"
    assert "pages: Tab.tucked," in view
    assert "onPage: { openPage($0) }," in view
    opener = view[view.index("private func openPage(_ page: Tab) {"):]
    opener = opener[:opener.index("\n    }\n")]
    # A page is its own state, never the rail's tab: opening one leaves the
    # rail as it was, and a second press closes it.
    assert "self.page = (self.page == page) ? nil : page" in opener
    assert "tab =" not in opener.replace("self.page", "")
    bar = _code(_read(BRAND_BAR))
    chips = bar[bar.index("if let onPage {"):bar.index("private var divider")]
    assert "ForEach(pages, id: \\.self)" in chips
    assert "segment(page.rawValue.lowercased()" in chips
    segment = bar[bar.index("private func segment("):bar.index("struct WindowDragArea")]
    assert ".clickable()" in segment and ".reportsKeyboardFocus()" in segment


def test_a_page_draws_its_controls_in_the_wide_pane_not_the_rail():
    view = _code(_read(PANEL_VIEW))
    rail = view[view.index("private func rail(inbox: [InboxItem]) -> some View {"):]
    rail = rail[:rail.index("\n    private var offersAdhocTerminal")]
    for name in ("HistoryView(", "ScoutReportsRail("):
        assert name not in rail, f"{name} must not take over the rail"
    wide = view[view.index("private var widePane: some View {"):]
    wide = wide[:wide.index("\n    private var terminalEntries")]
    for name in ("HistoryView(", "ScoutReportsRail("):
        assert name in wide, f"{name} belongs in the wide pane's column"
    assert "pageWithColumn {" in wide
    assert "RailLayout.leftPane(tab: shownTab," in view


def test_the_top_bar_path_is_a_label_not_a_project_picker():
    bar = _code(_read(BRAND_BAR))
    assert "ProjectScopeLabel(" in bar
    assert "ProjectScopeButton" not in bar
    picker = _code(_read(PANEL / "ProjectPicker.swift"))
    label = picker[picker.index("struct ProjectScopeLabel"):picker.index("struct ProjectPickerView")]
    assert "Button" not in label and "popover" not in label
    rail = _code(_read(PANEL / "ProjectRail.swift"))
    assert 'keyboardShortcut("p", modifiers: .command)' in rail


def test_the_top_bar_lives_in_the_title_row_with_one_view_switch():
    """Plan B of the top-bar redesign (30 Nov 2026): the bar is drawn in the
    window's hidden title row, its views are one switch with board first, and
    the prompt's path is the view on screen."""
    main = _code(_read(PANEL / "main.swift"))
    assert ".fullSizeContentView" in main
    assert "panel.titlebarAppearsTransparent = true" in main
    assert "panel.titleVisibility = .hidden" in main
    assert 'panel.title = "Dark Army"' in main, "the Dock and Window menu keep the name"
    view = _code(_read(PANEL_VIEW))
    assert ".ignoresSafeArea(.container, edges: .top)" in view
    assert "onBoard: { showBoard() }" in view
    assert "onStatus: { openInbox() }" in view
    bar = _code(_read(BRAND_BAR))
    assert "PromptLine(path: shown.path" in bar
    body = bar[bar.index("var body: some View {"):bar.index("private var statusTally")]
    assert body.index("BrandMark(") < body.index("viewSwitch") \
        < body.index("PromptLine(path: shown.path") < body.index("Spacer("), \
        "the view switch sits on the left: mask, switch, then the prompt"
    assert ".background(WindowDragArea())" in bar
    assert "BrandBarRules.rebuildOnBar(" in bar
    assert "BrandBarRules.trafficLightsInset" in bar
    switch = bar[bar.index("private var viewSwitch: some View {"):bar.index("private var divider")]
    assert switch.index('segment("board"') < switch.index('segment("terminals"') \
        < switch.index("ForEach(pages")


def test_comm_is_the_mission_control_group_in_the_terminals_view():
    """30 Nov 2026: Comm left the rail. The Terminals view carries Mission
    Control as its own group, ahead of the projects, and that group draws the
    composer beside Mission Control's terminal — the only place either is."""
    pane = _code(_read(PANEL / "TerminalsPane.swift"))
    assert "@Binding var missionShown: Bool" in pane
    strip = pane[pane.index("private var projectStrip: some View {"):]
    # 2 Dec 2026: Mission Control's tab left this strip for its own tile at
    # the project rail's foot; the strip shows the projects only while
    # Mission Control is not the group on screen.
    assert "missionTab" not in strip
    assert strip.index("if !missionShown {") < strip.index("ForEach(projectTabs)")
    assert "if missionShown {" in pane and "mission()" in pane
    view = _code(_read(PANEL_VIEW))
    # 30 Nov 2026, later: the composer rail left too — the group is the
    # Mission Control terminal alone, at full width.
    assert "CommRail(" not in view
    assert view.count("MissionTerminalColumn(") == 1
    # 2 Dec 2026: the pane is handed the rail-scoped entries.
    terminals = view[view.index("TerminalsPane(entries: scopedTerminalEntries"):]
    terminals = terminals[:terminals.index("{ sid in")]
    assert "MissionTerminalColumn(" in terminals
    assert "missionShown: $terminalsMission" in terminals


def test_reports_list_walks_by_keyboard_inside_the_page():
    """5 Dec 2026, R4 (`plans/2026-12-05-pages-usability.md`): with the
    Reports list on screen, ↑/↓ move the list's highlight and Return or Space
    opens it; the keys never fall through to the fleet rail behind the page.
    The walk itself (`ScoutReportListNav`) is unit-tested in
    `ScoutReportsTests`."""
    view = _code(_read(PANEL_VIEW))
    assert "if !walkReports(step: -1) { move2D(dx: 0, dy: -1) }" in view
    assert "if !walkReports(step: 1) { move2D(dx: 0, dy: 1) }" in view
    walk = view[view.index("private func walkReports(step: Int) -> Bool {"):]
    walk = walk[:walk.index("\n    }\n")]
    assert "guard page == .reports, openReportPath.isEmpty" in walk
    assert "ScoutReportListNav.next(" in walk
    opener = view[view.index("private func openHighlightedReport() -> Bool {"):]
    opener = opener[:opener.index("\n    }\n")]
    assert "ScoutReportListNav.path(at: reports.highlight, in: shownReports)" in opener
    # On the list the key is always taken, highlight or not.
    assert opener.rstrip().endswith("return true")
    for case in ("case .open:", "case .jump:"):
        arm = view[view.index(case):]
        assert arm.split("\n")[1].strip() == "if openHighlightedReport() { break }"
    # The pane draws what PanelView moves, and a new list drops it.
    # The highlight lives on `ReportsPageState` (observed by the pane alone,
    # panel-redraw-speed item 1); the pane draws it and a new list drops it.
    pane_src = _code(_read(PANEL_VIEW.parent / "ScoutReportsPane.swift"))
    assert "private var highlight: Int? { page.highlight }" in pane_src
    assert "page.highlight = nil" in pane_src
    assert "reports.highlight = nil" in view
    shown = view[view.index("private var shownReports: [ScoutReportRow] {"):]
    assert "reports.shown(sortRaw:" in shown[:300]


def test_reports_column_header_and_open_card_are_wired():
    """R1 and X1: the reader's Open card reaches the card window, and the
    column's freshness line reads the pane's own read state."""
    view = _code(_read(PANEL_VIEW))
    pane = view[view.index("ScoutReportsPane(client: client"):]
    pane = pane[:pane.index("loadKey: reportsLoadKey")]
    assert "page: reports" in pane
    pane = view[view.index("ScoutReportsPane(client: client"):]
    pane = pane[:pane.index(".onChange(of: openReportPath)")]
    assert "board.openEditor(card, client: client)" in pane
    # The read state rides `ReportsPageState`: the pane writes it, the rail
    # draws it, and neither redraws the window.
    pane_src = _read(PANEL_VIEW.parent / "ScoutReportsPane.swift")
    assert "page.listLoading = busy" in pane_src and "page.readAt = at" in pane_src
    rail_src = _read(PANEL_VIEW.parent / "ScoutReportsRail.swift")
    assert "readAt: page.readAt, loading: page.listLoading" in rail_src
    rail = view[view.index("ScoutReportsRail(page: reports"):]
    # Back to the board goes to the dashboard first when it opened the
    # reports, and otherwise leaves them; either way it still ends here.
    rail = rail[:rail.index("leaveReports()")]
    assert "onBoard: {" in rail
    assert "if returnToDashboard() { return }" in rail
    assert "onRefresh: { reportsReload += 1 }" in rail
