"""Source pin for the Mac dashboard's machine panel: its five charts
("machine · last hour") take the page's full width. In a half-width column
beside the limits every chart's name, reading and peak were cut to
"cpu 5…" / "ne… 5…" / "…wer" (21 Dec 2026), so the panel is a direct child
of the page's own column, never inside a row shared with another box."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "panel" / "Sources" / "BobPanel" / "DashboardView.swift"


def _body() -> list[str]:
    """The dashboard's `body`, comments stripped, one line per entry."""
    text = DASHBOARD.read_text()
    start = text.index("    var body: some View {")
    end = text.index(".padding(16)", start)
    lines = [re.sub(r"//.*", "", line).rstrip() for line in text[start:end].splitlines()]
    return [line for line in lines if line.strip()]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def test_the_machine_panel_is_a_sibling_of_the_tiles_and_the_map():
    body = _body()
    tiles = next(line for line in body if line.strip() == "tiles(f)")
    machine = [line for line in body if line.strip() == "machine(f)"]
    assert len(machine) == 1, machine
    assert _indent(machine[0]) == _indent(tiles), (
        "machine(f) must sit in the page's own column, at the tiles' depth")


def test_the_machine_panel_shares_no_row():
    body = _body()
    i = next(n for n, line in enumerate(body) if line.strip() == "machine(f)")
    depth = _indent(body[i])
    # Walk outwards: no enclosing HStack between machine(f) and the page.
    for line in reversed(body[:i]):
        if _indent(line) < depth and line.strip().endswith("{"):
            assert "HStack" not in line, line
            depth = _indent(line)
