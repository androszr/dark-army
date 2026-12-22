# host/tests/test_phone_board_project_filter.py
"""The phone's Board tab filters by project with Fleet's own strip.

Source pins in the neighbouring `test_phone_*` idiom, plus the two pure enums
(`FleetProjects`, `BoardProjects`) run under `swiftc` rather than read
(`test_comm_rules.py`'s idiom). What is pinned, each being what the next
reader would delete or duplicate:

* one strip, `PhoneProjectStrip`, declared once and drawn by both tabs —
  the Board never grows a second chip view of its own;
* the choice is **one** shared object, `PhoneProjectChoice`, read by Fleet,
  Board, Worktrees, Terminals, Review and the card sheet (1 Dec 2026), and
  resolved through `FleetProjects.resolve` on read, with the offline keep
  answered by whether the Mac published a board;
* the chosen chip pressed again opens the project screen; ALL is its own chip;
* a filter that hides cards says so in words, per row and for the board.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests import swift_build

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
    assert "PhoneProjectStrip(" in _block(fleet, "private func projectStrip")
    assert "PhoneProjectStrip(" in _block(board, "private var projectStrip")
    # The Board draws no chip of its own: the chip view, its count text and
    # its cap live in the shared strip alone.
    for copied in ("private func chip(", 'Text("\\(count)")', "the chip's own text grows past it",
                   "Circle().fill(Color.red)", "Circle().fill(Theme.needsYou)", ".lineLimit("):
        assert copied not in board, copied


def test_the_strip_owns_no_selection():
    strip = _block(_code(_read(FLEET)), "struct PhoneProjectStrip")
    assert "Storage" not in strip, "the strip must not store a choice"
    assert "let active: String" in strip
    assert "let press: (ProjectChipFacts.Press) -> Void" in strip
    assert "let on = active == name" in strip
    # The shown project pressed again opens its screen; ALL is its own chip.
    assert "press(ProjectChipFacts.press(name, active: active))" in strip
    assert 'chip(title: "ALL", name: "", waiting: 0, working: false, count: total)' in strip


def test_every_tab_reads_the_one_shared_choice():
    """No tab stores a project of its own; each reads the one
    `PhoneProjectChoice` from the environment."""
    for path in PHONE.glob("*.swift"):
        text = _code(_read(path))
        assert not re.search(r'@SceneStorage\("[a-z.]*project"\)', text), path.name
    for name in ("FleetView.swift", "BoardView.swift",
                 "TerminalsView.swift", "PhoneSheetHost.swift"):
        text = _code(_read(PHONE / name))
        assert "@EnvironmentObject private var choice: PhoneProjectChoice" in text \
            or "@EnvironmentObject var choice: PhoneProjectChoice" in text, name
    app = _code(_read(PHONE / "BobPhoneApp.swift"))
    assert app.count("@StateObject private var projectChoice = PhoneProjectChoice()") == 1
    assert ".environmentObject(projectChoice)" in app
    assert "projectChoice.sync(board:" in app and "projectChoice.forget()" in app


def test_the_board_resolves_through_the_shared_choice():
    board = _code(_read(BOARD))
    active = _block(board, "private var activeProject")
    assert "choice.active(board: board)" in active
    names = _block(board, "private var projects")
    assert "choice.names(board: board)" in names
    choice = _code(_read(PHONE / "ProjectChoice.swift"))
    resolve = _block(choice, "func active(board: Board)")
    assert "Rules.resolve(selected: name, names: names(board: board)" in resolve
    assert "heard: board.available" in resolve
    sync = _block(choice, "func sync(board: Board)")
    assert "if next != name { name = next }" in sync
    names_fn = _block(choice, "func names(board: Board)")
    assert "board.projects.map(\\.name)" in names_fn
    # ALL stays reachable while a stale choice is up — Fleet's condition.
    assert "if !projects.isEmpty || !activeProject.isEmpty {" in board
    # Only open windows name a chip — a card's project alone never does.
    assert "allCards" not in _block(board, "private var projects")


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
    assert active.index("guard !choice.name.isEmpty") \
        < active.index("choice.active(")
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


# --- the pinned strip (the phone's Board) ---------------------------------------


def test_the_board_pins_the_project_strip_above_the_scroll():
    """Scrolled well down, the projects are still under the header: the strip
    sits above the list's one `ScrollView`, and the rest scrolls with it."""
    board = _code(_read(BOARD))
    columns = _block(board, "private var columnsBody")
    scroll = columns.index("ScrollView {")
    assert columns.count("projectStrip") == 1
    assert columns.index("projectStrip") < scroll
    assert columns.index("pipelineLink") > scroll
    assert columns.index("searchField") > scroll


def test_only_the_board_asks_for_the_slimmer_pinned_strip():
    assert "pinned: true" in _block(_code(_read(BOARD)), "private var projectStrip")
    others = [p.name for p in PHONE.rglob("*.swift")
              if p != BOARD and "pinned: true" in _code(_read(p))]
    assert others == []
    strip = _block(_code(_read(FLEET)), "struct PhoneProjectStrip")
    assert "var pinned = false" in strip


def test_the_column_row_and_its_jump_are_gone():
    board = _read(BOARD)
    for gone in ("columnStrip", "stripTint", "rowAnchor"):
        assert gone not in board, gone


def test_a_project_change_lands_at_the_top_and_writes_no_fold():
    board = _code(_read(BOARD))
    columns = _block(board, "private var columnsBody")
    assert ".onChange(of: activeProject) { _, _ in landAtTop(proxy) }" in columns
    assert ".id(Self.listTop)" in columns
    landing = _block(board, "private func landAtTop(")
    assert "proxy.scrollTo(Self.listTop, anchor: .top)" in landing
    assert "rowFlips" not in landing
    assert board.count("rowFlipsJoined =") == 1


def test_a_chip_tap_that_changes_the_project_is_counted_without_a_name():
    board = _code(_read(BOARD))
    assert "noteProjectPress(press)" in _block(board, "private var projectStrip")
    note = _block(board, "private func noteProjectPress(")
    assert "boardProjectChosen(" in note
    assert 'scope: name.isEmpty ? "all" : "one"' in note
    assert "scrolled: spot.down" in note
    assert "name != activeProject" in note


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
out["pressChoose"] = "\(ProjectChipFacts.press("a", active: "b"))"
out["pressOpen"] = "\(ProjectChipFacts.press("a", active: "a"))"
out["pressAll"] = "\(ProjectChipFacts.press("", active: "a"))"
out["ruleKeptOffline"] = PhoneProjectChoice.Rules.resolve(selected: "gone", names: [], heard: false)
out["ruleForgotten"] = PhoneProjectChoice.Rules.resolve(selected: "gone", names: ["a"], heard: true)
out["ruleKept"] = PhoneProjectChoice.Rules.resolve(selected: "a", names: ["a"], heard: true)
out["settledShow"] = PhoneProjectChoice.Rules.settled(wantShown: true, listed: true)
out["pendingShow"] = PhoneProjectChoice.Rules.settled(wantShown: true, listed: false)
out["settledHide"] = PhoneProjectChoice.Rules.settled(wantShown: false, listed: false)
out["pendingHide"] = PhoneProjectChoice.Rules.settled(wantShown: false, listed: true)
print(String(data: try! JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
'''


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("board-projects-probe")
    source = tmp / "main.swift"
    # `ProjectChipFacts.press` is run beside the real `FleetProjects`, and
    # the shared choice's pure core (`Rules`) is cut out of its class.
    fleet_text = _read(FLEET)
    chips = _enum(fleet_text, "ProjectChipFacts")
    chips = chips[:chips.index("    struct Live")] + chips[chips.index("    /// What a press on a chip means."):]
    chips = chips[:chips.index("    /// \"dark-army, 3 agents")] + "}\n"
    rules = _enum(_read(PHONE / "ProjectChoice.swift"), "Rules")
    source.write_text("\n".join([
        HARNESS.split("var out", 1)[0],
        _enum(_read(FLEET), "FleetProjects"),
        _enum(_read(BOARD), "BoardProjects"),
        chips,
        "enum PhoneProjectChoice {\n" + rules + "\n}",
        "var out" + HARNESS.split("var out", 1)[1],
    ]))
    exe = tmp / "probe"
    swift_build.build([], name=exe.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=180, missing="skip",
                      into=exe.parent)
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
    assert probe["ruleKeptOffline"] == "gone"
    assert probe["ruleForgotten"] == ""
    assert probe["ruleKept"] == "a"


def test_a_press_chooses_unless_the_chosen_chip_is_pressed_again(probe):
    assert probe["pressChoose"] == 'choose("a")'
    assert probe["pressOpen"] == 'open("a")'
    assert probe["pressAll"] == 'choose("")'


def test_a_pressed_show_or_hide_settles_when_the_board_agrees(probe):
    assert probe["settledShow"] is True and probe["pendingShow"] is False
    assert probe["settledHide"] is True and probe["pendingHide"] is False


@pytest.mark.slow
def test_the_one_pass_partition_runs(tmp_path):
    """`BoardVisibleCards` is Foundation-only and generic, so it runs under
    `swiftc` on plain strings: project first, search on its result, one pass
    per column, an unknown column empty."""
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
    swift_build.build([], name=exe.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=180, missing="skip",
                      into=exe.parent)
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout)
    assert got == {"asked": 3, "project": ["alpha dark"], "visible": ["alpha dark"],
                   "backlog": [], "unknown": [], "any": True}


def test_every_strip_carries_the_live_marks():
    """The Mac rail's tile marks on every phone strip (1 Dec 2026): Fleet
    and Board both hand the strip the same snapshot facts."""
    for path in (FLEET, BOARD):
        # Fleet's strip is a function of the per-body fold; the others are vars.
        head = "private func projectStrip" if path == FLEET else "private var projectStrip"
        block = _block(_code(_read(path)), head)
        assert "projectChipFacts" in block, path.name
