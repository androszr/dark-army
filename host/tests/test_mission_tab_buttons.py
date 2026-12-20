"""The Comm column's tab verbs on the Mac: + sits on the right beside Close,
in Close's outline, and neither may be pressed again while either is in
flight — until the snapshot shows the tab arrived or left."""

from pathlib import Path

RAIL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel" / "CommRail.swift"


def _strip() -> str:
    code = RAIL.read_text()
    start = code.index("private var tabStrip: some View")
    return code[start:code.index("private func addTab()", start)]


def test_plus_sits_right_of_the_spacer_in_an_outline():
    strip = _strip()
    spacer = strip.index("Spacer(minLength: 4)")
    plus = strip.index("MissionTabRules.addLabel")
    assert spacer < plus, "+ is on the right"
    plus_block = strip[plus:]
    assert "AlarmOutline(" in plus_block, "+ wears the outline"
    assert ".buttonStyle(.plain)" not in plus_block


def test_no_strip_level_close_under_the_panes_way_back():
    """13 Dec 2026: the strip's own "Close" sat under the pane's "close"
    (back to the board) and read as the same verb twice. Each extra tab
    closes from its own × or right-click; the pane's way back reads
    "‹ board"; the tab being closed says so itself."""
    strip = _strip()
    assert '"Close"' not in strip and '"closing…" : "Close"' not in strip
    code = RAIL.read_text()
    assert 'if !id.isEmpty, closing == id { return "closing…" }' in code
    pane = (RAIL.parent / "TerminalsPane.swift").read_text()
    assert 'Button("close", action: onClose)' not in pane
    assert 'Button("\\u{2039} board", action: onClose)' in pane


def test_chat_and_terminal_is_a_switch_with_both_sides_drawn():
    """13 Dec 2026: one button naming the *other* view hid which was on —
    the terminals | git lesson. Both sides are drawn, the shown one lit."""
    code = RAIL.read_text()
    assert 'Button(showsChat ? "terminal" : "chat")' not in code
    assert 'viewSegment("chat", on: showsChat' in code
    assert 'viewSegment("terminal", on: !showsChat' in code
    assert ".accessibilityAddTraits(on ? .isSelected : [])" in code


def test_both_verbs_stay_disabled_until_the_snapshot_agrees():
    code = RAIL.read_text()
    assert "private var busy: Bool { adding || closing != nil }" in code
    # +, each extra tab's × and its right-click Close terminal.
    assert _strip().count(".disabled(busy)") == 3
    add = code[code.index("private func addTab()"):code.index("private func closeTab()")]
    assert "await settle { mission.tabs.contains" in add
    assert add.index("await settle") < add.index("adding = false"), \
        "adding clears only after the tab is on the snapshot"
    at = code.index("private func closeTab()")
    close = code[at:code.index("var body: some View", at)]
    assert "guard !busy" in close
    assert "await settle { !mission.tabs.contains" in close
    assert close.index("await settle") < close.index("closing = nil")


def test_mission_tabs_are_drawn_like_the_agents_terminal_tabs():
    """30 Nov 2026: Mission Control's terminals wore a smaller strip under
    an extra header line. They now match an agent's terminal tab in the
    Terminals view: state mark, name over state word, outlined card, 40pt."""
    strip = _strip()
    assert "TerminalsPane<EmptyView, EmptyView>.colour(state)" in strip
    # The name is drawn by `tabName` (it also carries the LOCAL mark).
    assert "tabName(id, on: on)" in strip
    code = RAIL.read_text()
    at = code.index("private func tabName(_ id: String, on: Bool)")
    name = code[at:code.index("\n    }\n", at)]
    assert "Theme.mono(11, weight: on ? .semibold : .regular)" in name
    assert ".frame(height: 40)" in strip
    assert "PanelMetrics.terminalHeader" not in strip
    body = RAIL.read_text()
    body = body[body.index("struct MissionTerminalColumn"):]
    assert '"# mission control · ' not in body


def test_end_and_close_confirm_with_an_inline_pair_away_from_the_arming_spot():
    """UI audit B2 (6 Dec 2026): End and an extra tab's Close cannot be
    undone, so each arms on its press and the confirm is `[Cancel] [Verb]`
    on its own leading line (`ArmedVerbStrip`, `StopBar`'s strip) — never a
    second press on the same button ("Really end?", "close? yes"). The
    tab's × and right-click arm it (`armClose`)."""
    code = RAIL.read_text()
    assert "Really end?" not in code and "close? yes" not in code
    assert '"close"' not in code
    strip = _strip()
    assert "closeTab()" not in strip
    confirm = code[code.index("private var closeConfirm: some View {"):
                   code.index("private func closeTab()")]
    assert "ArmedVerbStrip(prompt: MissionTabRules.closeQuestion, armed: true" in confirm
    assert "cancel: { closeArmed = false }" in confirm
    assert 'Button("Close") { closeTab() }' in confirm
    assert "AlarmOutline(variant: .danger, size: 10)" in confirm
    close = code[code.index("private func closeTab()"):]
    assert "guard !busy, closeArmed, let extra else { return }" in close
    body = code[code.index("struct MissionTerminalColumn"):]
    assert body.index("tabStrip\n") < body.index("closeConfirm\n") < body.index(
        "Rectangle().fill(Theme.hair).frame(height: 1)", body.index("closeConfirm\n"))
    # End: the trailing button arms, the pair below confirms.
    rail = code[code.index("struct CommRail: View"):code.index("struct MissionTerminalColumn")]
    controls = rail[rail.index("private var controls: some View"):rail.index("private var endConfirm")]
    assert "Button(CommRules.endVerb) { endArmed = true }" in controls
    assert ".disabled(working || endArmed)" in controls
    assert "end()" not in controls
    confirm = rail[rail.index("private var endConfirm: some View {"):]
    confirm = confirm[:confirm.index("\n    }\n")]
    assert "ArmedVerbStrip(prompt: CommRules.endQuestion, armed: true" in confirm
    assert "cancel: { endArmed = false }" in confirm
    assert "Button(CommRules.endVerb) { end() }" in confirm
    assert "AlarmOutline(variant: .danger, size: 10)" in confirm
    assert rail.index("controls\n") < rail.index("endConfirm\n")
    end = rail[rail.index("private func end() {"):]
    assert "guard !working, endArmed else { return }" in end[:end.index("\n    }\n")]
    bars = (RAIL.parent / "RowBars.swift").read_text()
    assert "\nstruct ArmedVerbStrip<Control: View>: View {" in bars


def test_every_extra_tab_closes_from_the_tab_itself():
    """6 Dec 2026: Close showed only on the chosen extra tab, so with main
    chosen nothing on screen closed a terminal. Each extra tab now carries
    its own × and a right-click Close terminal; both arm the same inline
    confirm through `armClose`, and main gets neither."""
    code = RAIL.read_text()
    strip = _strip()
    assert strip.count("armClose(id)") == 2, "the × and the menu item"
    assert strip.count("if !id.isEmpty {") >= 2, "main has no ×, no menu close"
    assert "Button(MissionTabRules.closeVerb) { armClose(id) }" in strip
    at = code.index("private func armClose(_ id: String)")
    arm = code[at:code.index("private func closeTab()", at)]
    assert "guard !busy, !id.isEmpty" in arm
    assert "tabChoice.selected = id" in arm
    assert "closeArmed = true" in arm
    assert "missionTabClose" not in arm, "arming never closes on its own"
