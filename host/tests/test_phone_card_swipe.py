"""A card swipes both ways on the phone's Board.

Right for the next step, left for the rest; a side with nothing does not
open and a full swipe fires nothing. The gates and the arithmetic
(`ios/BobPhone/CardSwipe.swift`) are Foundation-only and run here under
`swiftc`, beside the Mac's `CardActionWeight`; which stage offers what is
`BoardStageRule` (`test_phone_board_stages.py`). The wiring is pinned by
source greps; the XCTest twin is `ios/BobPhoneTests/CardSwipeTests.swift`.
The gesture itself is the one thing only a real phone can confirm.
Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess

import pytest

from dark_army_daemon.api_server import ApiServer
from tests.test_phone_action_queue import SOURCES
from tests.xcode_project import member_problems
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULE = PHONE / "CardSwipe.swift"
ROW_RULE = PHONE / "RowSelection.swift"
WEIGHT = ROOT / "panel" / "Sources" / "BobPanel" / "CardActionWeight.swift"
BOARD = PHONE / "BoardView.swift"
SWIPE_ROW = PHONE / "BoardSwipeRow.swift"
CARD = PHONE / "CardDetailView.swift"
XCTEST = ROOT / "ios" / "BobPhoneTests" / "CardSwipeTests.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"
PANEL_DOC = ROOT / "docs" / "context-panel.md"

HARNESS = r'''
import Foundation

enum PhoneClient {
    static let autostartSettlingKey = "board_autostart"
    static func parallelSettlingKey(_ root: String) -> String { "parallel:\(root)" }
}
enum PrepareRoute: Equatable { case mac, phone }
enum OutboxStore {
    static let backoffStart: TimeInterval = 10
    static let backoffCap: TimeInterval = 300
}

struct Payload: Decodable {
    var snapshot = ""
    var dispatchEnabled = true
    var canRefine = true
    var canStart = true
    var columns: [String] = []
    var translations: [Double] = []
}

@main
enum Runner {
    @MainActor
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let p = try JSONDecoder().decode(Payload.self, from: data)
        let snap = try p.snapshot.isEmpty ? Snapshot()
            : JSONDecoder().decode(Snapshot.self, from: Data(p.snapshot.utf8))
        for card in snap.board.cards {
            print("WORKED \(card.id) \(card.beingWorked.map { "\($0)" } ?? "nil")")
            let start = PhoneCardSwipe.canStart(card: card, dispatchEnabled: p.dispatchEnabled)
            let refine = PhoneRowSelection.tickable("prep", card: card,
                                                    dispatchEnabled: p.dispatchEnabled)
            let primary = PhoneCardSwipe.primary(column: card.column, canRefine: refine,
                                                 canStart: start)
            let weight = CardActionWeight.primary(column: card.column, kind: card.kind)
            print("START \(card.id) \(start)")
            print("PRIMARY \(card.id) \(primary.map { "\($0)" } ?? "nil")")
            print("WEIGHT \(card.id) \(weight.map { $0.rawValue } ?? "nil")")
        }
        for column in p.columns {
            let r = PhoneCardSwipe.primary(column: column, canRefine: p.canRefine,
                                           canStart: p.canStart)
            print("COLUMN \(column) \(r.map { "\($0)" } ?? "nil")")
        }
        print("LABEL start \(PhoneCardSwipe.startLabel)")
        print("WIDTHS \(PhoneCardSwipe.minimumDrag) \(PhoneCardSwipe.revealTravel) \(PhoneCardSwipe.buttonWidth)")
        func name(_ side: PhoneCardSwipe.Side?) -> String { side.map { "\($0)" } ?? "shut" }
        let sides: [(String, PhoneCardSwipe.Side?)] = [("shut", nil), ("next", .next), ("rest", .rest)]
        for t in p.translations {
            for (word, side) in sides {
                print("OFFSET \(t) \(word) \(PhoneCardSwipe.offset(forTranslation: CGFloat(t), open: side, next: 92, rest: 184))")
                print("AFTER \(t) \(word) \(name(PhoneCardSwipe.openAfter(translation: CGFloat(t), open: side)))")
            }
        }
        print("FLICK \(PhoneCardSwipe.flickSpeed)")
        for (t, v, side) in [(-20, -400, "shut"), (-20, -100, "shut"), (20, 400, "rest"),
                             (20, 100, "rest"), (20, 400, "shut"), (-80, 0, "shut")] {
            let open = sides.first { $0.0 == side }!.1
            print("FLICKAFTER \(t) \(v) \(side) \(name(PhoneCardSwipe.openAfter(translation: CGFloat(t), velocity: CGFloat(v), open: open)))")
        }
        print("DOMINANT 30 10 \(PhoneCardSwipe.dominantHorizontal(dx: 30, dy: 10))")
        print("DOMINANT 10 30 \(PhoneCardSwipe.dominantHorizontal(dx: 10, dy: 30))")
        print("DOMINANT -30 10 \(PhoneCardSwipe.dominantHorizontal(dx: -30, dy: 10))")
    }
}
'''


def _read(path: pathlib.Path) -> str:
    return path.read_text()


def _code(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


@pytest.fixture(scope="module")
def rule_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-card-swipe")
    sources = [str(PHONE / name) for name in SOURCES] + [
        str(ROW_RULE), str(RULE), str(WEIGHT),
        str(PHONE / "CardStateRule.swift"), str(PHONE / "CardCheckRule.swift")]
    return swift_build.build(sources, name="phone-card-swipe", harness=HARNESS,
                             harness_name="swipe_main.swift", timeout=240,
                             missing="fail", into=folder)


def _card(**fields) -> dict:
    card = {"id": "c1", "column_name": "backlog", "root": "/r/a",
            "plan_path": "plans/x.md", "tool": "claude"}
    card.update(fields)
    return card


def _run(binary: pathlib.Path, payload: dict) -> list[str]:
    home = binary.parent / "home"
    home.mkdir(exist_ok=True)
    payload = {"dispatchEnabled": True, "canRefine": True, "canStart": True,
               "columns": [], "translations": [], **payload}
    cards = payload.pop("cards", [])
    payload["snapshot"] = json.dumps(
        {"board": {"available": True, "cards": cards}}) if cards else ""
    proc = subprocess.run([str(binary)], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=30,
                          check=False, env={**os.environ, "HOME": str(home)})
    assert proc.returncode == 0, proc.stderr or proc.stdout
    return proc.stdout.splitlines()


def _table(lines: list[str], key: str) -> dict[str, str]:
    out = {}
    for line in lines:
        head, _, rest = line.partition(" ")
        if head == key:
            name, _, value = rest.partition(" ")
            out[name] = value
    return out


# --- the rule, run -------------------------------------------------------------

BROKEN = [
    ("column", {"column_name": "in_progress"}),
    ("no assistant", {"tool": ""}),
    ("queued", {"queue_state": "queued"}),
    ("session", {"session_id": "s1"}),
    ("link dispatching", {"link_state": "dispatching"}),
    ("link live", {"link_state": "live"}),
    ("refine dispatching", {"refine_state": "dispatching"}),
    ("refine live", {"refine_state": "live"}),
    ("in a batch", {"batch": {"rank": 2, "size": 3, "state": "waiting"}}),
]


def test_can_start_mirrors_the_card_screens_seven_terms(rule_bin):
    cards = [_card(id="ok")] + [
        _card(id=f"b{i}", **fields) for i, (_, fields) in enumerate(BROKEN)]
    out = _table(_run(rule_bin, {"cards": cards}), "START")
    assert out["ok"] == "true"
    for i, (name, _) in enumerate(BROKEN):
        assert out[f"b{i}"] == "false", name
    off = _table(_run(rule_bin, {"cards": cards, "dispatchEnabled": False}), "START")
    assert set(off.values()) == {"false"}


def test_primary_agrees_with_card_action_weight_on_both_rows(rule_bin):
    cards = [
        _card(id="prep", column_name="prep", plan_path=""),
        _card(id="scout", column_name="prep", plan_path="", kind="scout"),
        _card(id="backlog"),
    ]
    lines = _run(rule_bin, {"cards": cards})
    primary = _table(lines, "PRIMARY")
    weight = _table(lines, "WEIGHT")
    for card_id in ("prep", "scout", "backlog"):
        assert primary[card_id] == weight[card_id], card_id
    assert primary == {"prep": "refine", "scout": "start", "backlog": "start"}
    # Both gates closed: nothing is offered, and nothing is promoted.
    shut = _table(_run(rule_bin, {"cards": cards, "dispatchEnabled": False}), "PRIMARY")
    assert set(shut.values()) == {"nil"}
    # The other columns never swipe, whatever the gates say.
    out = _table(_run(rule_bin, {
        "columns": ["in_progress", "done", "", "prep", "backlog"],
        "canRefine": True, "canStart": True}), "COLUMN")
    assert out["in_progress"] == out["done"] == out[""] == "nil"
    assert (out["prep"], out["backlog"]) == ("refine", "start")
    # A Prep card that cannot be refined but can be started offers Start.
    out = _table(_run(rule_bin, {"columns": ["prep", "backlog"],
                                 "canRefine": False, "canStart": True}), "COLUMN")
    assert (out["prep"], out["backlog"]) == ("start", "start")
    out = _table(_run(rule_bin, {"columns": ["prep", "backlog"],
                                 "canRefine": True, "canStart": False}), "COLUMN")
    assert (out["prep"], out["backlog"]) == ("refine", "nil")


def test_an_in_progress_card_has_no_column_verb_of_its_own(rule_bin):
    """The column rule offers an In progress card nothing; Active's Mark as
    done is `BoardStageRule`'s, read off `being_worked` as the Mac says it."""
    cards = [_card(id="yes", column_name="in_progress", being_worked=True),
             _card(id="no", column_name="in_progress", being_worked=False),
             _card(id="old", column_name="in_progress")]
    lines = _run(rule_bin, {"cards": cards})
    assert _table(lines, "WORKED") == {"yes": "true", "no": "false", "old": "nil"}
    assert _table(lines, "PRIMARY") == {"yes": "nil", "no": "nil", "old": "nil"}


def test_the_start_word_and_the_card_screens_questions(rule_bin):
    assert "LABEL start Start" in _run(rule_bin, {})
    card = _read(CARD)
    # The card screen asks in one sheet, never a relabelled second press.
    for word in ("Start without a plan?", "Start unplanned", "Remove this card?"):
        assert f'"{word}"' in card, word


def test_the_card_never_travels_past_a_sides_buttons(rule_bin):
    lines = _run(rule_bin, {"translations": [-300, -56, -55, 0, 55, 56, 300]})
    assert "WIDTHS 20.0 56.0 92.0" in lines
    offsets, after = {}, {}
    for line in lines:
        parts = line.split(" ")
        if parts[0] == "OFFSET":
            offsets[(float(parts[1]), parts[2])] = float(parts[3])
        if parts[0] == "AFTER":
            after[(float(parts[1]), parts[2])] = parts[3]
    assert all(-184 <= value <= 92 for value in offsets.values())
    assert offsets[(300.0, "shut")] == 92 and offsets[(-300.0, "shut")] == -184
    assert offsets[(0.0, "next")] == 92 and offsets[(0.0, "rest")] == -184
    assert after[(56.0, "shut")] == "next" and after[(55.0, "shut")] == "shut"
    assert after[(-56.0, "shut")] == "rest" and after[(-55.0, "shut")] == "shut"
    # One drag shuts an open side; it never crosses to the other.
    assert after[(-300.0, "next")] == "shut"
    assert after[(300.0, "rest")] == "shut"
    assert "DOMINANT 30 10 true" in lines
    assert "DOMINANT 10 30 false" in lines
    assert "DOMINANT -30 10 true" in lines


def test_a_quick_flick_opens_or_shuts_whatever_the_travel(rule_bin):
    """The system's swipe rows answer a flick; so does the card."""
    lines = _run(rule_bin, {})
    assert "FLICK 300.0" in lines
    assert "FLICKAFTER -20 -400 shut rest" in lines      # a short fast flick opens
    assert "FLICKAFTER -20 -100 shut shut" in lines      # a short slow drag does not
    assert "FLICKAFTER 20 400 shut next" in lines
    assert "FLICKAFTER 20 400 rest shut" in lines        # a fast flick back shuts
    assert "FLICKAFTER 20 100 rest rest" in lines
    assert "FLICKAFTER -80 0 shut rest" in lines         # travel alone still opens


# --- source pins ---------------------------------------------------------------

def test_the_rule_is_foundation_only_and_names_every_static():
    text = _read(RULE)
    imports = [line for line in text.splitlines() if line.startswith("import ")]
    assert imports == ["import Foundation"]
    assert "import SwiftUI" not in text
    xctest = _read(XCTEST)
    statics = re.findall(r"^    static (?:let|func) (\w+)", text, flags=re.M)
    assert statics
    for name in statics:
        assert f"PhoneCardSwipe.{name}" in xctest, name


def test_the_card_screen_reads_the_moved_gate():
    card = _read(CARD)
    head = "    var canStart: Bool {"
    body = card.split(head, 1)[1].split("\n    }\n", 1)[0]
    assert body.count(
        "PhoneCardSwipe.canStart(card: card, dispatchEnabled: board.dispatchEnabled)") == 1
    for term in ("card.tool.isEmpty", "card.sessionId.isEmpty", "holdsBatchMark",
                 'card.column == "prep"'):
        assert term not in body, term
    assert card.count(
        "PhoneCardSwipe.canStart(card: card, dispatchEnabled: board.dispatchEnabled)") == 1


def test_the_swipe_is_wired_to_the_card_screens_presses():
    board = _code(_read(BOARD))
    press = board.split("    private func press(_ verb: CardVerb", 1)[1].split(
        "    private func write(", 1)[0]
    # One confirmation rule for every surface.
    assert "CardVerbWords.confirm(verb," in press
    assert "CardPress.hold(verb" in press and "ask = verb == .done" in press
    assert press.index("card.planPath.isEmpty && !card.isScout") < press.index(
        "verb = .startUnplanned")
    assert board.count("skip_plan_gate") == 1
    # Clear closes the terminal first, sent at once and awaited.
    clear = board.split("    private func clear(_ card: BoardCard)", 1)[1].split(
        "\n    }\n", 1)[0]
    assert clear.index("PhoneActions.closeTerminal") < clear.index("guard closed.ok")
    assert clear.index("guard closed.ok") < clear.rindex("delete(card)")
    assert '"by_person": "1"' in clear and "client.post(" in clear
    rest = board.split("    private func pressRest(", 1)[1].split(
        "    private func delete(", 1)[0]
    assert 'act: "Remove card"' in rest and "delete(card)" in rest
    assert "PhoneActions.boardUnqueue" in rest
    assert "own_terminal" not in board
    assert ".highPriorityGesture(" not in board
    assert ".confirmationDialog(" not in board
    assert "withAnimation(" not in board
    assert not re.search(r"(?<![A-Za-z])Button\(", board)
    assert ".lineLimit(" not in board


def test_the_swipe_survives_a_cancelled_drag_and_reads_every_note():
    row = _code(_read(SWIPE_ROW))
    # iOS 17's drag resets itself on a cancel; iOS 18's pan zeroes its travel
    # on end, cancel and failure, so the card never stays part-slid.
    assert "@GestureState private var legacyDrag" in row
    assert ".updating($legacyDrag)" in row and ".onChanged" not in row
    assert row.count("PhoneCardSwipe.dominantHorizontal(") == 3
    assert row.count("panDrag = 0") == 2
    assert "other is UIPanGestureRecognizer && other.view is UIScrollView" in row
    assert "shouldBeRequiredToFailBy" in row
    assert "case .cancelled, .failed:" in row
    assert "Motion.animation(.snappy, reduced: reduceMotion)" in row
    # Every button is a VoiceOver action on the card.
    assert ".accessibilityActions {" in row and "next + rest" in row
    board = _code(_read(BOARD))
    card = board.split("    private func cardRow(", 1)[1].split(
        "    private func tallySpoken(", 1)[0]
    assert "client.readQueueNote(for: card.id)" in card
    # The Mac's note is drawn ahead of the phone's own refusal.
    assert card.index("client.queueNote(for: card.id)?.text") < card.index(
        "client.pipelineNotices[card.id]")


def test_the_swipe_actions_stay_hidden_while_the_line_is_at_rest():
    # The swipe buttons are taller than a one-line card; drawn at rest they
    # peek out above and below it.
    row = _code(_read(SWIPE_ROW))
    assert ".opacity(shown ? 1 : 0)" in row
    assert "side(next, shown: at > 0)" in row
    assert "side(rest, shown: at < 0)" in row
    assert ".disabled(!shown)" in row


def test_a_card_with_nothing_to_do_offers_no_plan_or_start():
    # Its own screen offers Remove alone, so the swipe must not offer more.
    facts = _code(_read(BOARD)).split("private func rowFacts(", 1)[1].split(
        "private func showsFix(", 1)[0]
    for offered in ("canRefine", "canStart"):
        assert re.search(offered + r": !card\.noWorkDue\s*&&", facts), offered


def test_the_doors_already_carry_the_three_verbs():
    for verb in ("board_dispatch", "board_refine", "board_delete"):
        assert ApiServer.LAN_ACTIONS.count(verb) == 1, verb
        assert ApiServer.REMOTE_ACTIONS.count(verb) == 1, verb
        assert verb in ApiServer._LAN_BOARD, verb


def test_the_project_lists_both_new_files():
    # Membership read from the project's records (`tests/xcode_project.py`),
    # not its comment strings.
    assert member_problems({
        "BobPhone/CardSwipe.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/CardSwipeTests.swift": frozenset({"BobPhoneTests"}),
    }) == []
    assert XCTEST.exists()


def test_xctest_names_the_same_cases():
    xctest = _read(XCTEST)
    for case in (
        "testCanStartMirrorsTheCardScreensSevenTerms",
        "testPrimaryFollowsTheColumnAndTheGates",
        "testTheCardNeverTravelsPastASidesButtons",
        "testBothDirectionsThresholdsAndFlicks",
        "testAnOpenSideOnlyShutsAndOneDragNeverCrossesTheMiddle",
    ):
        assert f"func {case}()" in xctest, case


def test_the_contract_says_so():
    contract = _read(CONTRACT)
    heading = "## The Board shows one stage at a time"
    assert contract.count("\n" + heading + "\n") == 1
    section = contract.split(heading, 1)[1].split("\n## ", 1)[0]
    for word in ("Swipe right for the next step", "BoardSwipeRow", "PhoneCardSwipe",
                 "VoiceOver", "CardVerbWords.confirm", "test_phone_card_swipe.py"):
        assert word in section, word
    assert "a card swiping\nboth ways" in _read(PANEL_DOC)
