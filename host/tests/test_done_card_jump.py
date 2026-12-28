"""A Done card with a terminal still connected keeps its jump arrow, on the
line and on the tile — the bare arrow only, never a status line."""

from pathlib import Path

PANEL = Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"


def test_the_jump_does_not_skip_done():
    rule = (PANEL / "CardSessionDoors.swift").read_text()
    assert "card.isRefining ? card.refineSessionId : card.sessionId" in rule
    actions = (PANEL / "BoardCardActions.swift").read_text()
    start = actions.index("func jumpRow(")
    target = actions[start:actions.index("\n    }\n", start)]
    assert "CardSessionDoors.candidates(card)" in target
    assert "isJumpable" in target, "only a terminal that can be reached"
    assert "CardSessionDoors.candidates(card)" in (PANEL / "BoardTileFacts.swift").read_text()


def test_an_agent_opened_from_a_card_window_is_not_left_behind_it():
    """The main window comes in front for every press of a card's window."""
    for name in ("CardSessionDoors.swift", "CardSummaryTab.swift", "CardWorkTab.swift",
                 "CardWindowView.swift", "BoardCardActions.swift"):
        text = (PANEL / name).read_text()
        for post in text.split(".panelShowSession")[1:]:
            assert '"front": true' in post[:260] or (
                "CardSessionDoors.userInfo(" in post[:260]), name
    doors = (PANEL / "CardSessionDoors.swift").read_text()
    body = doors[doors.index("func userInfo("):]
    assert body[:body.index("\n    }\n")].count('"front": true') == 2
    assert 'note.userInfo?["front"] as? Bool == true' in (PANEL / "main.swift").read_text()


def test_every_face_draws_the_arrow_from_one_slot():
    view = (PANEL / "BoardCardView.swift").read_text()
    assert "if facts.canJump {" in view
    assert 'accessibilityLabel("Jump to terminal")' in view
