"""The card sheet's swipe: the row-order rules run under swiftc, the source is pinned.

`ios/BobPhone/CardSheetSwipe.swift` holds the Foundation-only rule the Board
tab's row draws from and the In progress card sheet's swipe walks, so the two
cannot disagree. It is compiled here beside `AgentSheetSwipe.swift` (whose
`neighbour` the lane walks it with) and executed case by case; the phone job
runs the same table (`CardSheetSwipeTests.swift`).
"""
from pathlib import Path
import subprocess

import pytest

from tests import swift_build

def _block(text, start, length=900):
    assert start in text
    return text.split(start, 1)[1][:length]


ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULES = PHONE / "CardSheetSwipe.swift"
AGENT_RULES = PHONE / "AgentSheetSwipe.swift"
HOST = PHONE / "PhoneSheetHost.swift"
BOARD = PHONE / "BoardView.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"

MAIN = r'''
import Foundation

struct C { let id: String; let project: String }

func c(_ id: String, _ project: String = "") -> C { C(id: id, project: project) }
func order(_ cards: [C], _ waiting: Set<String> = []) -> [String] {
    CardSheetSwipe.order(cards, waiting: waiting, id: \.id)
}
switch CommandLine.arguments[1] {
case "order_keeps_the_macs_order":
    let o = order([c("b1", "b"), c("a2", "a"), c("u3"), c("b4", "b")])
    precondition(o == ["b1", "a2", "u3", "b4"], "\(o)")
case "order_waiting_cards_stand_first":
    let o = order([c("b1"), c("a2"), c("u3"), c("b4")], ["u3", "b4"])
    precondition(o == ["u3", "b4", "b1", "a2"], "\(o)")
case "order_dedupes_keeping_the_first":
    precondition(order([c("a1"), c("a1")]) == ["a1"])
case "order_empty":
    precondition(order([]) == [])
case "order_ends_stop_and_steps_walk":
    let o = order([c("a2"), c("b1"), c("u3")])
    precondition(AgentSheetSwipe.neighbour(of: "u3", in: o, .next) == nil)
    precondition(AgentSheetSwipe.neighbour(of: "a2", in: o, .previous) == nil)
    precondition(AgentSheetSwipe.neighbour(of: "a2", in: o, .next) == "b1")
    precondition(AgentSheetSwipe.neighbour(of: "u3", in: o, .previous) == "b1")
default:
    fatalError("unknown case")
}
print("ok")
'''

CASES = [
    "order_keeps_the_macs_order",
    "order_waiting_cards_stand_first",
    "order_dedupes_keeping_the_first",
    "order_empty",
    "order_ends_stop_and_steps_walk",
]


@pytest.fixture(scope="module")
def rules_binary(tmp_path_factory):
    folder = tmp_path_factory.mktemp("card-sheet-swipe")
    return swift_build.build([RULES, AGENT_RULES], name="rules",
                             harness=MAIN, timeout=240,
                             missing="skip", into=folder)


@pytest.mark.parametrize("case", CASES)
def test_the_rule_table_runs(rules_binary, case):
    out = subprocess.run([str(rules_binary), case], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"


def test_the_board_and_the_lane_put_waiting_cards_first():
    board = BOARD.read_text()
    assert "BoardStageRule.sections(" in board
    assert "drawnGroups" not in board


def test_the_lane_reads_the_boards_order_under_its_project_choice():
    text = HOST.read_text()
    # One shared choice since 1 Dec 2026: the sheet reads the object the
    # Board tab reads, resolved through the same `active(board:)`.
    assert text.count('@SceneStorage("board.project")') == 0
    assert text.count("choice.active(board:") == 1
    assert text.count("CardSheetSwipe.order(") == 1
    assert text.count("PhoneSheetKind.answeringColumn") == 1
    assert text.count("BoardProjects.matches(") == 1
    assert "FleetProjects.resolve(" not in text
    assert text.count("AgentSheetSwipe.neighbour(") == 1
    lane = _block(text, "private var swipeLane", 600).split("\n    }\n", 1)[0]
    assert lane.count("PhoneSheetKind.answers(.card, column:") == 1
    assert text.count("PhoneSheetKind.answers(.card, column:") == 1
    move = _block(text, "private func move(", 300)
    assert move.count("router.replaceTop(next)") == 1
    assert text.count("router.replaceTop(next)") == 1


def test_the_labels_live_in_one_block():
    text = HOST.read_text()
    labels = _block(text, "private var swipeLabels", 500).split("\n    }\n", 1)[0]
    for label in ('"Next In progress card"', '"Previous In progress card"',
                  '"Next waiting agent"', '"Previous waiting agent"'):
        assert text.count(label) == 1
        assert label in labels
    assert text.count(".accessibilityActions {") == 1


def test_no_new_literals_and_no_view_drift():
    text = HOST.read_text()
    assert '"in_progress"' not in text
    assert ".lineLimit(" not in text
    assert "DetailTab" not in text


def test_the_contract_names_the_swipe_once():
    heading = "The card sheet swipes to the next In progress card"
    assert CONTRACT.read_text().count(heading) == 1
    assert (ROOT / "docs" / "context-panel.md").read_text().count(heading) == 1
