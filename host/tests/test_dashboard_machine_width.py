"""Source pin for the Mac dashboard's machine box, the heat hour: neither a name
nor a figure is cut. Five charts side by side in part of a page cut every one
to "cpu 5…" / "ne… 5…" (21 Dec 2026)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HEAT_HOUR = ROOT / "panel" / "Sources" / "BobPanel" / "HeatHour.swift"


def test_neither_the_name_nor_the_figure_is_cut():
    rows = re.sub(r"//.*", "", HEAT_HOUR.read_text())
    for helper in ("labelText", "valueText"):
        start = rows.index(f"static func {helper}")
        assert ".fixedSize()" in rows[start:start + 300], helper
    assert ".truncationMode(" not in rows
