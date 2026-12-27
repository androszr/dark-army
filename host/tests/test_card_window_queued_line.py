"""The card window's QUEUED section says Dark Army's own wait line.

`plans/2026-12-21-card-window-queued-line.md`. The board tile draws
`BoardCard.queuedLine(autostart:)`; the window used to write its own sentence,
so the two places could contradict each other. `BoardQueueTests` proves what
that function returns; this scan pins that the window calls it.
"""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import block, code, read

from tests import mac_card_window

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"
SHEET = mac_card_window.VIEW

RETIRED = ("Waiting for a free launch slot", "queuedExplanation")


def test_the_card_windows_queued_section_draws_the_shared_line():
    section = code(block(read(SHEET), "var queueSection: some View"))
    assert "queuedLine(autostart: board.autostartEnabled)" in section


def test_no_panel_source_keeps_a_wording_of_its_own():
    sources = sorted(PANEL.rglob("*.swift"))
    assert len(sources) > 50
    found = [
        f"{path.name}: {words}"
        for path in sources
        for words in RETIRED
        if words in path.read_text()
    ]
    assert found == []
