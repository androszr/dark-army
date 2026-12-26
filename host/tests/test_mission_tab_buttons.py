"""Lead Agents' tab verbs on the Mac: the tabs are the agents' own
(`TerminalTabRow`), the + stands at the end, one question closes, and neither
verb may be pressed again while either is in flight."""

from pathlib import Path

RAIL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel" / "CommRail.swift"


TAB = RAIL.parent / "TerminalTabView.swift"


def _strip() -> str:
    code = RAIL.read_text()
    start = code.index("private var tabStrip: some View")
    return code[start:code.index("private func show(chat: Bool)", start)]


def _column() -> str:
    code = RAIL.read_text()
    return code[code.index("struct MissionTerminalColumn"):]


def _func(start: str, end: str) -> str:
    code = _column()
    at = code.index(start)
    return code[at:code.index(end, at)]


def test_both_rows_draw_the_same_tab():
    assert "TerminalTabRow(" in _strip()
    pane = (RAIL.parent / "TerminalsPane.swift").read_text()
    assert "TerminalTabRow(" in pane
    column = _column()
    for gone in ("closeConfirm", "ArmedVerbStrip", "AlarmOutline", "viewFlip"):
        assert gone not in column, gone


def test_the_plus_stands_at_the_end_and_is_gone_where_it_cannot_open():
    new = _func("private var newTab: TerminalTabNewTab?", "private func addTab()")
    assert "guard !chiefShowing" in new
    assert "ProjectRailRules.maxSupportTabs" in new
    assert "MissionLocalChoice.asks(mission.localOffer)" in new
    assert '"New conversation on"' in new
    assert '"local_model_chosen"' in new
    view = TAB.read_text()
    assert view.index("scroller\n") < view.index("plus(newTab)")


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


def test_chat_and_terminal_is_a_switch_in_the_toolbar():
    """13 Dec 2026: one button naming the *other* view hid which was on. Both
    sides are drawn, the shown one lit; the switch is the toolbar's segments."""
    code = RAIL.read_text()
    assert 'Button(showsChat ? "terminal" : "chat")' not in code
    panel = (RAIL.parent / "PanelView.swift").read_text()
    assert 'bar.segments = [("chat", "Chat"), ("terminal", "Terminal")]' in panel
    assert "flipped: leadFlipped" in panel


def test_both_verbs_stay_disabled_until_the_snapshot_agrees():
    code = RAIL.read_text()
    assert "private var busy: Bool { adding || closing != nil }" in code
    new = _func("private var newTab: TerminalTabNewTab?", "private func addTab()")
    assert new.count("busy: busy") == 2, "+ waits, button or menu"
    view = TAB.read_text()
    assert ".disabled(item.busy)" in view and ".disabled(busy)" in view
    add = code[code.index("private func openTab(model: String)"):
               code.index("private func openSupportTab()")]
    assert "await settle { mission.tabs.contains" in add
    assert add.index("await settle") < add.index("adding = false"), \
        "adding clears only after the tab is on the snapshot"
    close = _func("private func closeTab(", "var body: some View")
    assert "guard !busy" in close
    assert "await settle { !mission.tabs.contains" in close
    assert close.index("await settle") < close.index("closing = nil")


def test_close_asks_one_question_and_end_keeps_its_inline_pair():
    """UI audit B2: neither can be undone. An extra tab's × and its menu put
    the one question at the tab (`armClose`), and `closeTab` runs only from
    its answer. End keeps the rail's inline pair."""
    code = RAIL.read_text()
    assert "Really end?" not in code and "close? yes" not in code
    assert '"close"' not in code
    strip = _strip()
    assert "onConfirm: { closeTab($0) }" in strip
    assert "case .close: armClose(id, byKey: false)" in strip
    assert _column().count("closeTab(") == 2, "the answer and the definition"
    arm = _func("private func armClose(", "private func closeTab(")
    assert "guard !busy, !id.isEmpty" in arm
    assert "!$0.chief" in arm
    assert "tabChoice.selected = id" in arm
    assert "MissionTabRules.closeQuestion" in arm
    assert "Its conversation ends. This cannot be undone." in arm
    assert "missionTabClose" not in arm, "asking never closes on its own"
    close = _func("private func closeTab(", "var body: some View")
    assert "mission.tabs.first(where: { $0.id == question.tabId })" in close
    assert "desk.drop(question)" in close, "a tab already gone is said, not swallowed"
    # A refused + or rename on main is said under the row too.
    assert "if activeAlive, !note.isEmpty {" in _column()
    assert "if extra != nil, !note.isEmpty" not in _column()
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


def test_only_an_extra_tab_has_a_cross():
    item = _func("private func tabItem(_ id: String)", "private var newTab")
    assert "closable: !id.isEmpty && !chief" in item
    view = TAB.read_text()
    assert "if item.closable { cross(item, on: on) }" in view
