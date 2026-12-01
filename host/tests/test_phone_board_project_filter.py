# host/tests/test_phone_board_project_filter.py
"""The phone's Board tab filters by project with Fleet's own strip.

Source pins in the neighbouring `test_phone_*` idiom, plus the two pure enums
(`FleetProjects`, `BoardProjects`) run under `swiftc` rather than read
(`test_comm_rules.py`'s idiom). What is pinned, each being what the next
reader would delete or duplicate:

* one strip, `PhoneProjectStrip`, declared once and drawn by both tabs —
  the Board never grows a second chip view of its own;
* the Board resolves its choice through Fleet's `FleetProjects.resolve`,
  on read and on write-back, with the offline keep answered by whether the
  Mac published a board;
* the Board keeps its **own** stored choice (`board.project`), with Fleet's
  storage kind, so narrowing one tab never narrows the other;
* a filter that hides cards says so in words, per row and for the board.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
FLEET = PHONE / "FleetView.swift"
BOARD = PHONE / "BoardView.swift"


def _read(path: Path) -> str:
    assert path.is_file(), f"missing file: {path}"
    return path.read_text()


def _code(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def _block(text: str, signature: str) -> str:
    """From `signature` to its matching closing brace."""
    start = text.index(signature)
    brace = text.index("{", start)
    depth = 0
    for i, ch in enumerate(text[brace:], brace):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise AssertionError(f"unclosed block: {signature}")


# --- one strip, two tabs --------------------------------------------------------


def test_the_strip_is_declared_once_and_drawn_by_both_tabs():
    declared = [p.name for p in PHONE.glob("*.swift")
                if "struct PhoneProjectStrip" in _read(p)]
    assert declared == ["FleetView.swift"]
    fleet, board = _code(_read(FLEET)), _code(_read(BOARD))
    assert "PhoneProjectStrip(" in _block(fleet, "private var projectStrip")
    assert "PhoneProjectStrip(" in _block(board, "private var projectStrip")
    # The Board draws no chip of its own: the chip view, its count text and
    # its cap live in the shared strip alone.
    for copied in ("private func chip(", 'Text("\\(count)")', "minHeight: 32",
                   "Circle().fill(Color.red)", ".lineLimit("):
        assert copied not in board, copied


def test_the_strip_owns_no_selection():
    strip = _block(_code(_read(FLEET)), "struct PhoneProjectStrip")
    assert "Storage" not in strip, "the strip must not store a choice"
    assert "let active: String" in strip
    assert "let select: (String) -> Void" in strip
    assert "let on = active == name" in strip
    # The shown project pressed again is ALL (the Mac rail's rule).
    assert "select(ProjectChipFacts.pressed(name, active: active))" in strip
    assert 'chip(title: "ALL", name: "", waiting: 0, working: false, count: total)' in strip


def test_the_board_keeps_its_own_choice_with_fleet_s_storage():
    fleet, board = _code(_read(FLEET)), _code(_read(BOARD))
    assert fleet.count('@SceneStorage("fleet.project") private var project = ""') == 1
    assert board.count('@SceneStorage("board.project") private var project = ""') == 1
    assert '"fleet.project"' not in board


def test_the_board_resolves_through_fleet_s_step():
    board = _code(_read(BOARD))
    active = _block(board, "private var activeProject")
    assert "FleetProjects.resolve(selected: project, in: projects, heard: board.available)" in active
    change = _block(board, ".onChange(of: projects)")
    assert "FleetProjects.resolve(" in change
    assert "heard: board.available" in change
    assert "project = next" in change
    # ALL stays reachable while a stale choice is up — Fleet's condition.
    assert "if !projects.isEmpty || !activeProject.isEmpty {" in board
    names = _block(board, "private var projects")
    assert "board.projects.map(\\.name)" in names
    # Only open windows name a chip — a card's project alone never does.
    assert "allCards" not in names


def test_the_filter_narrows_every_row_before_the_search():
    board = _code(_read(BOARD))
    partition = _block(board, "private var visibleCards: BoardVisibleCards<BoardCard>")
    assert "BoardProjects.matches(project: $0.project, active: activeProject)" in partition
    assert partition.index("keepProject:") < partition.index("keepSearch:")
    # The project rule runs first inside the partition, the search on its result.
    struct = _code(_read(PHONE / "BoardVisibleCards.swift"))
    assert struct.index("cards(id).filter(keepProject)") \
        < struct.index("inProject.filter(keepSearch)")
    heading = _block(board, "private func rowHeading(for item:")
    assert "searching || !activeProject.isEmpty" in heading


def test_a_draw_reads_the_choice_once_per_row_not_once_per_card():
    """`activeProject` walks every card on the board; read inside the
    filter's closure it made each row O(cards²) — half a second of main
    thread per publish on a 180-card board, the Board tab's frozen scroll.
    And a poll that moved no card redraws no tile."""
    board = _code(_read(BOARD))
    # One partition per redraw: the project rule and the search rule are each
    # written once, and the per-row helper that re-filtered is gone.
    partition = _block(board, "private var visibleCards: BoardVisibleCards<BoardCard>")
    hoist = partition.index("let activeProject = activeProject")
    assert hoist < partition.index("BoardProjects.matches(")
    assert board.count("BoardSearch.matches(") == 1
    assert board.count("BoardProjects.matches(") == 1
    assert "visibleCards(in" not in board
    assert "func projectCards(in" not in board
    assert "struct BoardVisibleCards" in _code(_read(PHONE / "BoardVisibleCards.swift"))
    columns_body = _block(board, "private var columnsBody")
    assert columns_body.count("visibleCards") == 1
    active = _block(board, "private var activeProject")
    assert active.index("guard !project.isEmpty") \
        < active.index("FleetProjects.resolve(")
    assert "extension PhoneBoardCard: Equatable {}" in board
    link = _block(board, "private func cardLink(_ card: BoardCard,")
    assert ".equatable()" in link
    tickable = _block(board, "private func tickableCard(_ card: BoardCard)")
    assert ".equatable()" in tickable


def test_a_filtered_out_list_says_so_in_words():
    board = _code(_read(BOARD))
    body = _block(board, "private func rowBody(for id: String,")
    # Row genuinely empty first, then emptied by the filter, then by search.
    empty = body.index('CommentLine(text: "nothing here")')
    filtered = body.index("BoardProjects.rowLine(project: activeProject)")
    searched = body.index('CommentLine(text: "no cards match")')
    assert empty < filtered < searched
    columns = _block(board, "private var columnsBody")
    assert "BoardProjects.boardLine(project: activeProject)" in columns
    assert "!activeProject.isEmpty && !visible.anyVisible" in columns


# --- the rules, run -------------------------------------------------------------


def _enum(text: str, name: str) -> str:
    return _block(text, f"enum {name} {{")


HARNESS = r'''
import Foundation
var out: [String: Any] = [:]
out["names"] = BoardProjects.names(open: ["c", "", "a", "c"])
out["allMatches"] = BoardProjects.matches(project: "", active: "")
out["otherMatches"] = BoardProjects.matches(project: "a", active: "b")
out["sameMatches"] = BoardProjects.matches(project: "a", active: "a")
out["counts"] = BoardProjects.counts(["a", "b", "a"])
out["open"] = BoardProjects.openColumns
out["rowLine"] = BoardProjects.rowLine(project: "dark-army")
out["boardLine"] = BoardProjects.boardLine(project: "dark-army")
out["keptOffline"] = FleetProjects.resolve(selected: "gone", in: [], heard: false)
out["forgotten"] = FleetProjects.resolve(selected: "gone", in: ["a"], heard: true)
out["kept"] = FleetProjects.resolve(selected: "a", in: ["a"], heard: true)
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    tmp = tmp_path_factory.mktemp("board-projects-probe")
    source = tmp / "main.swift"
    source.write_text("\n".join([
        HARNESS.split("var out", 1)[0],
        _enum(_read(FLEET), "FleetProjects"),
        _enum(_read(BOARD), "BoardProjects"),
        "var out" + HARNESS.split("var out", 1)[1],
    ]))
    exe = tmp / "probe"
    built = subprocess.run([swiftc, str(source), "-o", str(exe)],
                           capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def test_names_are_the_open_projects_only_like_fleet(probe):
    assert probe["names"] == ["a", "c"]


def test_all_matches_everything_and_a_name_only_itself(probe):
    assert probe["allMatches"] is True
    assert probe["otherMatches"] is False
    assert probe["sameMatches"] is True


def test_chips_count_open_cards(probe):
    assert probe["counts"] == {"a": 2, "b": 1}
    assert probe["open"] == ["prep", "backlog", "in_progress"]


def test_the_filter_lines_name_the_project(probe):
    assert probe["rowLine"] == "no dark-army cards in this row"
    assert probe["boardLine"] == "no dark-army cards on the board · ALL shows every project"


def test_the_shared_resolution_step_keeps_and_forgets(probe):
    assert probe["keptOffline"] == "gone"
    assert probe["forgotten"] == ""
    assert probe["kept"] == "a"


def test_the_one_pass_partition_runs(tmp_path):
    """`BoardVisibleCards` is Foundation-only and generic, so it runs under
    `swiftc` on plain strings: project first, search on its result, one pass
    per column, an unknown column empty."""
    swiftc = shutil.which("swiftc")
    if not swiftc:
        pytest.skip("Swift toolchain unavailable")
    source = tmp_path / "main.swift"
    source.write_text(_read(PHONE / "BoardVisibleCards.swift") + r'''
var asked = 0
let table = ["prep": ["alpha dark", "beta desk"], "backlog": ["gamma dark"]]
let p = BoardVisibleCards<String>(
    columns: ["prep", "backlog", "done"],
    cards: { asked += 1; return table[$0] ?? [] },
    keepProject: { $0.hasSuffix("dark") },
    keepSearch: { $0.contains("alpha") })
var out: [String: Any] = [:]
out["asked"] = asked
out["project"] = p.projectCards(in: "prep")
out["visible"] = p.visible(in: "prep")
out["backlog"] = p.visible(in: "backlog")
out["unknown"] = p.visible(in: "nowhere")
out["any"] = p.anyVisible
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
''')
    exe = tmp_path / "probe"
    built = subprocess.run([swiftc, str(source), "-o", str(exe)],
                           capture_output=True, text=True, timeout=180)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    assert got == {"asked": 3, "project": ["alpha dark"], "visible": ["alpha dark"],
                   "backlog": [], "unknown": [], "any": True}


def test_every_strip_carries_the_live_marks():
    """The Mac rail's tile marks on every phone strip (1 Dec 2026): Fleet,
    Board and Worktrees all hand the strip the same snapshot facts."""
    for path in (FLEET, BOARD, PHONE / "WorktreesView.swift"):
        block = _block(_code(_read(path)), "private var projectStrip")
        assert "projectChipFacts" in block, path.name
