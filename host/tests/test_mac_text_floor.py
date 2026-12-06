"""The Mac's real text sits at `Theme.Text.micro` or larger, and the view
switch's edge is the control ink (UI audit F3, F4 —
`plans/2026-12-06-ui-audit-pass.md`).

Nothing below `micro` (10pt) except inside a badge or a keycap
(`Theme.Text`'s own rule). These are the lines of real text on main
surfaces the audit found at 9pt — the board tile's area, tool, run-health and
crew lines, the agents table's question headings, the detail tiles, the comm
tab's word and the card window's crew role — pinned by the line that draws
each, so a regression back to 9pt fails here.
"""

from __future__ import annotations

from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"

# file -> how many lines in it draw at `Theme.Text.micro` after the audit.
FLOORED = {
    "BoardCardView.swift": 5,
    "ProcessTable.swift": 2,
    "AgentDetailPane.swift": 2,
    "CommRail.swift": 1,
    "BoardCardSheet.swift": 1,
}


def test_the_audited_lines_draw_at_micro_or_larger():
    for name, floor in FLOORED.items():
        text = (PANEL / name).read_text()
        drawn = text.count("Theme.Text.micro.mono(")
        assert drawn >= floor, (name, drawn, floor)


def test_the_view_switch_edge_is_the_control_ink():
    section = (PANEL / "SettingsSection.swift").read_text()
    assert ".stroke(Theme.control, lineWidth: 1))" in section
    assert ".stroke(Theme.dim.opacity(0.55)" not in section
