"""Source pin for the Mac dashboard's machine panel
(`plans/2026-12-21-denser-dashboard.md`): it draws one line per reading, in at
most two columns stacked within each, and cuts neither a name nor a figure. Five charts side by side
in part of a page cut every one to "cpu 5…" / "ne… 5…" (21 Dec 2026)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "panel" / "Sources" / "BobPanel" / "DashboardView.swift"


def _code() -> str:
    return re.sub(r"//.*", "", DASHBOARD.read_text())


def _struct(name: str) -> str:
    code = _code()
    start = code.index(f"struct {name}")
    end = re.search(r"\n\}\n", code[start:])
    return code[start:start + end.end()]


def test_at_most_two_columns_each_stacked():
    rows = _struct("MachineRows")
    start = rows.index("func column(")
    column = rows[start:rows.index("\n    }\n", start)]
    assert "VStack" in column and "ForEach(rows" in column
    assert "HStack" not in column
    assert rows.count("ForEach(") == 1
    side = rows[rows.index("HStack("):rows.index("column(split.left + split.right)")]
    assert len(re.findall(r"column\(split\.(left|right)\)", side)) == 2
    assert rows.count("HStack(") == 1
    assert "ViewThatFits(in: .horizontal)" in rows


def test_neither_the_name_nor_the_figure_is_cut():
    rows = _struct("MachineRows")
    for helper in ("labelText", "valueText"):
        start = rows.index(f"static func {helper}")
        assert ".fixedSize()" in rows[start:start + 300], helper
    assert ".truncationMode(" not in rows
