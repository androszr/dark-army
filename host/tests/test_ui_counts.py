# host/tests/test_ui_counts.py
"""The one table of UI counts (`tests/ui_counts.py`) holds on the tree, names
only files that exist, and points a deliberate change at exactly one line.

`plans/2026-12-06-retire-swift-text-pins.md`. The seam is a copy of the
panel's sources under `tmp_path`, laid out like the repository, so a doctored
tree never touches the real one.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from tests import ui_counts
from tests.ui_counts import (
    CHATTER_CALL_SITES, EXACT_COUNTS, FOLDERS, HELP_SITES,
    PHONE_FIXED_SIZE_FLOOR, PHONE_LINE_LIMIT_CEILING, PHONE_NAVIGATION_TITLES,
    drift)

ROOT = Path(__file__).resolve().parents[2]


def _panel_copy(tmp_path: Path) -> Path:
    """`tmp_path` laid out as a repository holding only the panel's sources."""
    shutil.copytree(ROOT / FOLDERS["panel"], tmp_path / FOLDERS["panel"])
    return tmp_path


def test_every_exact_count_holds_on_the_tree():
    assert len(EXACT_COUNTS) >= 10, "the table lost its rows"
    assert drift(ROOT) == []


def test_every_file_a_table_names_exists():
    """Anti-vacuous: a count over a file that is gone would read 0 and could
    match a table that says 0 by accident."""
    panel, phone = ROOT / FOLDERS["panel"], ROOT / FOLDERS["phone"]
    assert HELP_SITES and PHONE_LINE_LIMIT_CEILING and PHONE_FIXED_SIZE_FLOOR
    for name in HELP_SITES:
        assert (panel / name).is_file(), name
    for name in set(PHONE_LINE_LIMIT_CEILING) | set(PHONE_FIXED_SIZE_FLOOR):
        assert (phone / name).is_file(), name
    for folder, name, *_ in EXACT_COUNTS:
        assert (ROOT / FOLDERS[folder] / name).is_file(), (folder, name)
    assert set(CHATTER_CALL_SITES) == {"panel", "phone"}
    assert all(title.startswith('"') for title in PHONE_NAVIGATION_TITLES)


def test_an_unchanged_copy_has_no_drift(tmp_path):
    assert drift(_panel_copy(tmp_path)) == []


def test_one_added_tooltip_names_one_line_of_the_table(tmp_path):
    """The success criterion: a hover hint added on purpose fails as exactly
    one line, naming the file and `HELP_SITES` — the one line to edit."""
    root = _panel_copy(tmp_path)
    name = sorted(HELP_SITES)[0]
    path = root / FOLDERS["panel"] / name
    path.write_text(path.read_text(encoding="utf-8") + '\n// .help("x")\n',
                    encoding="utf-8")
    lines = drift(root)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"HELP_SITES[{name!r}]"), lines
    assert f"carries {HELP_SITES[name] + 1}" in lines[0]


def test_a_tooltip_in_an_unlisted_file_names_the_table(tmp_path):
    root = _panel_copy(tmp_path)
    panel = root / FOLDERS["panel"]
    unlisted = next(p for p in sorted(panel.glob("*.swift"))
                    if p.name not in HELP_SITES)
    unlisted.write_text(unlisted.read_text(encoding="utf-8") + '\n// .help("x")\n',
                        encoding="utf-8")
    lines = drift(root)
    assert lines == [f"HELP_SITES[{unlisted.name!r}]: "
                     f"{FOLDERS['panel'] / unlisted.name} carries 1 .help( site(s), "
                     "the table says 0"]


def test_a_moved_count_names_its_exact_counts_row(tmp_path):
    """A second key-monitor call fails as the one `EXACT_COUNTS` row it
    breaks, at the scope and comment-stripping the row carries."""
    root = _panel_copy(tmp_path)
    index = next(i for i, row in enumerate(EXACT_COUNTS)
                 if row[1] == "KeyMonitor.swift" and row[3] == "case 48:")
    path = root / FOLDERS["panel"] / "KeyMonitor.swift"
    text = path.read_text(encoding="utf-8")
    # A comment does not count: the row strips comments.
    path.write_text(text + "\n// case 48:\n", encoding="utf-8")
    assert drift(root) == []
    path.write_text(text + "\nlet probe = 0 // case 48: in code below\n"
                    "/* nothing */ let x = { switch 0 { case 48: break; default: break } }\n",
                    encoding="utf-8")
    lines = drift(root)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"EXACT_COUNTS[{index}] (KeyMonitor.swift, 'case 48:')"), lines


def test_a_block_row_counts_inside_its_block_only():
    """`ClaimsKeyboardFocus` notes twice inside its own block (a block count,
    not a file count), and a block that is gone reads as drift, never as 0."""
    row = next(r for r in EXACT_COUNTS if r[2] == "struct ClaimsKeyboardFocus: ViewModifier {")
    text = ui_counts.code((ROOT / FOLDERS["panel"] / row[1]).read_text(encoding="utf-8"))
    scoped = ui_counts.block(text, row[2])
    assert scoped and len(scoped) < len(text)
    assert scoped.count(row[3]) == row[4]
    assert ui_counts.block(text, "no such block {") is None
    gone = (row[0], row[1], "no such block {", row[3], 0, row[5])
    lines = drift(ROOT, [gone])
    assert lines == [f"EXACT_COUNTS[0] ({row[1]} in 'no such block {{', {row[3]!r}): "
                     "counted no balanced block 'no such block {' in "
                     f"{row[1]}, the table says 0"]
