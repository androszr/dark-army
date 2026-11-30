"""The Comm column's tab verbs on the Mac: + sits on the right beside close,
in close's outline, and neither may be pressed again while either is in
flight — until the snapshot shows the tab arrived or left."""

from pathlib import Path

RAIL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel" / "CommRail.swift"


def _strip() -> str:
    code = RAIL.read_text()
    start = code.index("private var tabStrip: some View")
    return code[start:code.index("private func addTab()", start)]


def test_plus_sits_right_of_the_spacer_in_close_style():
    strip = _strip()
    spacer = strip.index("Spacer(minLength: 4)")
    plus = strip.index("MissionTabRules.addLabel")
    close = strip.index('"close"')
    assert spacer < plus < close, "+ is on the right, just before close"
    plus_block = strip[plus:close]
    assert "AlarmOutline(" in plus_block, "+ wears close's outline"
    assert ".buttonStyle(.plain)" not in plus_block


def test_both_verbs_stay_disabled_until_the_snapshot_agrees():
    code = RAIL.read_text()
    assert "private var busy: Bool { adding || closing != nil }" in code
    assert _strip().count(".disabled(busy)") == 2
    add = code[code.index("private func addTab()"):code.index("private func closeTab()")]
    assert "await settle { mission.tabs.contains" in add
    assert add.index("await settle") < add.index("adding = false"), \
        "adding clears only after the tab is on the snapshot"
    at = code.index("private func closeTab()")
    close = code[at:code.index("var body: some View", at)]
    assert "guard !busy" in close
    assert "await settle { !mission.tabs.contains" in close
    assert close.index("await settle") < close.index("closing = nil")
