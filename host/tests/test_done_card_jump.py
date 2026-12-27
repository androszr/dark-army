"""A Done card with a terminal still connected keeps its jump arrow, on the
line and on the tile — the bare arrow only, never a status line."""

from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"


def test_the_jump_does_not_skip_done():
    actions = (PANEL / "BoardCardActions.swift").read_text()
    start = actions.index("func jumpRow(")
    target = actions[start:actions.index("\n    }\n", start)]
    assert "card.isRefining ? card.refineSessionId : card.sessionId" in target
    assert target.count("row.isJumpable") == 2, "only a terminal that can be reached"


def test_every_face_draws_the_arrow_from_one_slot():
    view = (PANEL / "BoardCardView.swift").read_text()
    assert "if facts.canJump {" in view
    assert 'accessibilityLabel("Jump to terminal")' in view
