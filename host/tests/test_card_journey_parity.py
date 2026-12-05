"""The journey rail's rule (`CardJourney`) is one rule on the Mac and the
phone: the panel's copy in `panel/Sources/BobPanel/CardJourney.swift` is the
phone's in `ios/BobPhone/AgentDetailView.swift`, written exactly alike."""
from __future__ import annotations

from pathlib import Path

from tests.test_card_timeline import _block, _read, _squashed

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel" / "CardJourney.swift"
PHONE = ROOT / "ios" / "BobPhone" / "AgentDetailView.swift"
START = "enum CardJourney {"


def test_the_panel_copy_is_written_exactly_as_the_phones():
    assert _squashed(_block(_read(PANEL), START)) == _squashed(_block(_read(PHONE), START))
    assert _read(PANEL).count(START) == 1
    assert _read(PHONE).count(START) == 1


def test_a_doctored_copy_is_noticed():
    panel = _block(_read(PANEL), START)
    doctored = panel.replace('return "IDEA"', 'return "IDEAS"', 1)
    assert doctored != panel
    assert _squashed(doctored) != _squashed(panel)


def test_the_opened_card_draws_the_rail():
    view = _read(ROOT / "panel" / "Sources" / "BobPanel" / "BoardCardView.swift")
    assert "if face == .opened {\n                CardJourneyRail(client: client, card: card)" in view
