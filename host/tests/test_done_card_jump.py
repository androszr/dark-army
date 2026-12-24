"""A Done card with a terminal still connected shows the jump arrow, on the
line and on the tile — the bare arrow only, never a status line."""

from pathlib import Path

VIEW = (Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"
        / "BoardCardView.swift").read_text()


def _between(start: str, end: str) -> str:
    at = VIEW.index(start)
    return VIEW[at:VIEW.index(end, at)]


def test_the_line_jump_no_longer_skips_done():
    target = _between("private var lineJumpTarget: Agent?", "private var lineJumpHelp")
    assert "done" not in target, "Done is not excluded from the line's jump"
    assert "row.isJumpable" in target, "only a terminal that can be reached"
    help_ = _between("private var lineJumpHelp", "static func lineJumpsToRefiner")
    assert '"Jump to this card\'s terminal"' in help_


def test_the_done_tile_draws_the_arrow_and_no_status():
    # The next arm also asks `!card.waitsToStart` (card c00a7fec).
    done = _between("} else if isDone {", "} else if card.sessionEnded && ")
    assert "row.isJumpable" in done
    assert 'jumpChip(to: row, help: "Jump to this card\'s terminal")' in done
    for word in ("Text(", "liveLabel", "PixelMark"):
        assert word not in done, "a Done card asserts nothing outstanding"
