"""Source pin for the Mac dashboard's machine panel
(`plans/2026-12-21-denser-dashboard.md`): it draws one line per reading, one
under the other, and cuts neither a name nor a figure. Five charts side by side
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


def test_the_readings_are_stacked_never_side_by_side():
    rows = _struct("MachineRows")
    assert "VStack" in rows
    assert re.search(r"ForEach\(series", rows)
    before_loop = rows[:rows.index("ForEach(series")]
    assert "HStack" not in before_loop


def test_neither_the_name_nor_the_figure_is_cut():
    rows = _struct("MachineRows")
    for helper in ("labelText", "valueText"):
        start = rows.index(f"static func {helper}")
        assert ".fixedSize()" in rows[start:start + 300], helper
    assert ".truncationMode(" not in rows
