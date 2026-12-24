"""The phone's Library, project page, goals and ideas to borrow.

`LibraryRules.swift`, `ProjectRules.swift` and `BorrowRules.swift` are
Foundation only and run here under `swiftc` (with stand-ins for the board's
two shapes); the wiring — who reads what, one goal page, one loading and
failure state, one way to confirm — is pinned by source greps. Contract:
`docs/phone-contract.md`, *The Library* and *A project has a screen of its
own*.
"""

from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
RULES = ("LibraryRules.swift", "ProjectRules.swift", "BorrowRules.swift")
PAGES = ("PlansView", "LibraryView", "ScoutReportsView", "ScoutReportReaderView",
         "ScoutingScreen", "ProjectScreen", "ProjectGitView", "KnowledgeView",
         "AutopilotView", "GoalPageBody")

HARNESS = r'''
import Foundation

extension KeyedDecodingContainer {
    func value<T: Decodable>(_ key: Key, _ fallback: T) -> T {
        ((try? decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
    }
}

struct Dependency { var met = true }
struct BoardCard {
    var id = ""
    var kind = ""
    var column = "backlog"
    var planPath = "/p"
    var planApproved = ""
    var sessionId = ""
    var queueState = ""
    var startWhenPlanned = false
    var goalMark = ""
    var dependencies: [Dependency] = []
    var root = ""
    var project = ""
    var title = ""
}
struct Board {
    var cards: [BoardCard] = []
    var planApprovalSupported = true
}

func plan(_ path: String, _ project: String, _ day: String, _ card: String) -> PlanRow {
    var row = PlanRow()
    row.path = path
    row.project = project
    row.day = day
    row.cardId = card
    return row
}

var blocked = BoardCard()
blocked.id = "blocked"
blocked.dependencies = [Dependency(met: false)]
var approved = BoardCard()
approved.id = "approved"
approved.planApproved = "d"
var first = BoardCard()
first.id = "first"
var second = BoardCard()
second.id = "second"
var goal = BoardCard()
goal.id = "goal"
goal.kind = "goal"
goal.column = "in_progress"
let board = Board(cards: [blocked, first, approved, goal, second])
let rows = [plan("/new", "alpha", "2026-12-20", "blocked"),
            plan("/second", "beta", "2026-01-01", "second"),
            plan("/approved", "alpha", "2026-12-19", "approved"),
            plan("/first", "alpha", "2026-02-01", "first"),
            plan("/loose", "beta", "2026-12-23", "")]
let waiting = LibraryRules.waitingRows(rows, board: board)
let groups = LibraryRules.groups(rows, excluding: waiting, chosen: "beta")
let page = waiting.map(\.path) + groups.flatMap { $0.rows.map(\.path) }
print("PAGE \(page.joined(separator: " "))")
print("WAITING \(waiting.map(\.path).joined(separator: " "))")
print("GROUPS \(groups.map(\.project).joined(separator: " "))")
print("GOALS \(LibraryRules.runningGoals(in: board).map(\.id).joined(separator: " "))")
print("OLDMAC \(LibraryRules.waiting(in: Board(cards: [first], planApprovalSupported: false)).count)")
print("SIZE \(BorrowRules.sizeAndKind(effort: "S", kind: "feature"))")
print("RESULTS \(ResultsWords.make(accepted: 0, submitted: 225, reworked: 0).lines.joined(separator: "|"))")
print("ROWS \(ProjectRules.rows(ProjectMarkers()).count)")
'''


@pytest.fixture(scope="module")
def library_out(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-library")
    binary = swift_build.build(
        [PHONE / "Plans.swift", PHONE / "ScoutReports.swift",
         *[PHONE / name for name in RULES]],
        name="phone-library", harness=HARNESS, timeout=240, missing="fail",
        into=folder)
    proc = subprocess.run([str(binary)], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return dict(line.split(" ", 1) if " " in line else (line, "")
                for line in proc.stdout.splitlines())


def test_every_waiting_plan_stands_above_every_other(library_out):
    waiting = library_out["WAITING"].split()
    assert waiting == ["/first", "/second"], "the board's own order"
    page = library_out["PAGE"].split()
    assert page[:len(waiting)] == waiting
    assert len(page) == len(set(page)) == 5, "no plan twice, none lost"


def test_the_chosen_project_goes_first_and_the_counts(library_out):
    assert library_out["GROUPS"].split() == ["beta", "alpha"]
    assert library_out["GOALS"] == "goal"
    assert library_out["OLDMAC"] == "0"
    assert library_out["SIZE"] == "Small, new feature"
    assert library_out["RESULTS"] == "225 finished|None marked yet"
    assert library_out["ROWS"] == "0"


def test_the_rule_files_are_foundation_only():
    for name in RULES:
        text = (PHONE / name).read_text()
        assert not re.search(r"^import (AppKit|UIKit|SwiftUI)", text, re.M), name


def _callers(name: str) -> dict:
    return {path.stem: path.read_text().count("client." + name + "(")
            for path in PHONE.glob("*.swift")
            if "client." + name + "(" in path.read_text()}


@pytest.mark.parametrize("read, callers", [
    ("plansIndex", {"PlansView", "SearchView", "ProjectScreen"}),
    ("scoutReportsIndex", {"ScoutReportsView", "SearchView", "ProjectScreen"}),
    ("knowledgeReport", {"KnowledgeView", "ProjectScreen"}),
    ("autopilotPage", {"GoalPageBody", "AutopilotView"}),
    ("autopilotList", {"AutopilotView"}),
    ("scoutingList", {"ScoutingScreen"}),
])
def test_each_read_has_only_the_callers_named(read, callers):
    """No poll, background refresh or widget reads a page."""
    assert set(_callers(read)) == callers


def test_one_goal_page_and_one_library():
    everything = "\n".join(p.read_text() for p in PHONE.glob("*.swift"))
    for name in ("GoalMissionTile", "PhoneOutcomeProjects", "ScoutReportListRow",
                 "PlanListRow"):
        assert name not in everything, name
    for name in ("CardDetailView", "AgentDetailView", "AutopilotView"):
        assert "GoalPageBody(" in (PHONE / f"{name}.swift").read_text(), name


def test_one_loading_state_and_one_way_to_confirm():
    for name in PAGES:
        text = (PHONE / f"{name}.swift").read_text()
        for word in ("CommentLine", "RetryButton", "AlarmOutline", "arm.confirm"):
            assert word not in text, (name, word)


def test_the_held_presses_send_without_a_task_and_read_no_view_state():
    for name in ("ScoutReportReaderView", "ScoutingScreen", "AutopilotView"):
        text = (PHONE / f"{name}.swift").read_text()
        assert "enqueueHeld(" in text, name
        assert "VerdictHold.shared" not in text, name


@pytest.mark.parametrize("name", [
    "ScoutReports", "AutopilotModels", "KnowledgeModels", "OutcomeModels",
    "OutcomeViews", "ProjectGitRules", "ScoutingModels"])
def test_the_shared_files_stay_one(name):
    if name == "ScoutingModels":
        phone = (PHONE / "ScoutingRules.swift").read_text()
        panel = (PANEL / "ScoutingRules.swift").read_text()
        assert phone[phone.index("\nenum ScoutingRules {"):] in panel
        return
    assert (PHONE / f"{name}.swift").read_text() == (
        PANEL / f"{name}.swift").read_text(), name


def test_the_project_numbers_count_and_open_the_boards_own_stages():
    """One `BoardStage` and one count: a number never opens a stage that
    holds another number of cards."""
    project = (PHONE / "ProjectScreen.swift").read_text()
    assert "board.shownCards(in: stage.column)" in project
    assert "PhoneRouter.shared.openBoard(stage)" in project
    everything = "\n".join(p.read_text() for p in PHONE.glob("*.swift"))
    assert len(re.findall(r"^enum BoardStage\b", everything, re.M)) == 1
    assert "board.rowFlips" not in everything
    board = (PHONE / "BoardView.swift").read_text()
    assert "PhoneRouter.shared.takeBoardStage()" in board
