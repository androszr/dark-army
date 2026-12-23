"""A Prep or Backlog card is swiped on the phone's Board tab.

`plans/2026-10-03-phone-card-swipe-actions.md`. A sideways swipe on a card in
the Prep or Backlog row shows two buttons: the card's one next action (Start,
or Refine in Prep) and Delete. Under one confirmation rule (UI audit B2)
Refine and a planned Start send on the first press; an unplanned Start and
Delete arm, and an inline `[Cancel] [Verb]` pair confirms.
The rule (`ios/BobPhone/CardSwipe.swift`) is Foundation-only and runs here
under `swiftc`, beside the Mac's `CardActionWeight`; the wiring in
`BoardView.swift` and the card screen is pinned by source greps; the
XCTest twin is `ios/BobPhoneTests/CardSwipeTests.swift`. The gesture itself
is the one thing only a real phone can confirm.
Contract: `docs/phone-contract.md`, *A Prep or Backlog card is swiped on
the Board tab*.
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
        print("LABEL refine \(PhoneCardSwipe.refineLabel)")
        print("LABEL delete \(PhoneCardSwipe.deleteLabel)")
        print("LABEL delete-spoken \(PhoneCardSwipe.deleteSpoken)")
        print("LABEL delete-icon \(PhoneCardSwipe.deleteIcon)")
        print("ROWS " + PhoneCardSwipe.rows.joined(separator: ","))
        print("WIDTHS \(PhoneCardSwipe.minimumDrag) \(PhoneCardSwipe.revealTravel) \(PhoneCardSwipe.actionsWidth)")
        for t in p.translations {
            print("OFFSET \(t) shut \(PhoneCardSwipe.offset(forTranslation: CGFloat(t), revealed: false))")
            print("OFFSET \(t) open \(PhoneCardSwipe.offset(forTranslation: CGFloat(t), revealed: true))")
            print("AFTER \(t) shut \(PhoneCardSwipe.revealAfter(translation: CGFloat(t), revealed: false))")
            print("AFTER \(t) open \(PhoneCardSwipe.revealAfter(translation: CGFloat(t), revealed: true))")
        }
        print("FLICK \(PhoneCardSwipe.flickSpeed)")
        for (t, v, open) in [(-20, -400, false), (-20, -100, false), (20, 400, true),
                             (20, 100, true), (20, -400, false), (-80, 0, false)] {
            print("FLICKAFTER \(t) \(v) \(open ? "open" : "shut") \(PhoneCardSwipe.revealAfter(translation: CGFloat(t), velocity: CGFloat(v), revealed: open))")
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
        str(ROW_RULE), str(RULE), str(WEIGHT)]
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


def test_an_in_progress_card_never_swipes_worked_on_or_not(rule_bin):
    """No swipe ever offers Done: In progress has no swipe verb whether the
    Mac says it is worked on, says it is not, or is too old to say."""
    cards = [_card(id="yes", column_name="in_progress", being_worked=True),
             _card(id="no", column_name="in_progress", being_worked=False),
             _card(id="old", column_name="in_progress")]
    lines = _run(rule_bin, {"cards": cards})
    assert _table(lines, "WORKED") == {"yes": "true", "no": "false", "old": "nil"}
    assert _table(lines, "PRIMARY") == {"yes": "nil", "no": "nil", "old": "nil"}


def test_the_labels_are_the_card_screens_words(rule_bin):
    lines = _run(rule_bin, {})
    labels = {}
    for line in lines:
        if line.startswith("LABEL "):
            _, name, value = line.split(" ", 2)
            labels[name] = value
    assert labels == {
        "start": "Start",
        "refine": "Refine",
        "delete": "Delete",
        "delete-spoken": "Delete card",
        "delete-icon": "trash",
    }
    card = _read(CARD)
    # UI audit B2: the card screen confirms by an inline pair, never a
    # relabelled second press.
    for word in ("Start without a plan?", "Start unplanned", "Delete card?"):
        assert f'"{word}"' in card, word


def test_the_gesture_helpers_clamp_and_threshold(rule_bin):
    lines = _run(rule_bin, {"translations": [-300, -57, -55, 0, 55, 57, 300]})
    assert "ROWS prep,backlog" in lines
    assert "WIDTHS 20.0 56.0 148.0" in lines
    offsets = {}
    after = {}
    for line in lines:
        parts = line.split(" ")
        if parts[0] == "OFFSET":
            offsets[(float(parts[1]), parts[2])] = float(parts[3])
        if parts[0] == "AFTER":
            after[(float(parts[1]), parts[2])] = parts[3] == "true"
    for (_, _), value in offsets.items():
        assert -148 <= value <= 0
    assert offsets[(-300.0, "shut")] == -148
    assert offsets[(-57.0, "shut")] == -57
    assert offsets[(0.0, "open")] == -148
    assert offsets[(300.0, "open")] == 0
    assert offsets[(300.0, "shut")] == 0
    assert after[(-57.0, "shut")] is True
    assert after[(-55.0, "shut")] is False
    assert after[(57.0, "open")] is False
    assert after[(0.0, "open")] is True
    assert after[(55.0, "open")] is True
    assert after[(0.0, "shut")] is False
    assert "DOMINANT 30 10 true" in lines
    assert "DOMINANT 10 30 false" in lines
    assert "DOMINANT -30 10 true" in lines


def test_a_quick_flick_opens_or_shuts_whatever_the_travel(rule_bin):
    """The system's swipe rows answer a flick; so does the card."""
    lines = _run(rule_bin, {})
    assert "FLICK 300.0" in lines
    assert "FLICKAFTER -20 -400 shut true" in lines      # a short fast flick opens
    assert "FLICKAFTER -20 -100 shut false" in lines     # a short slow drag does not
    assert "FLICKAFTER 20 400 open false" in lines       # a fast flick back shuts
    assert "FLICKAFTER 20 100 open true" in lines
    assert "FLICKAFTER 20 -400 shut false" in lines      # speed against the travel is ignored
    assert "FLICKAFTER -80 0 shut true" in lines         # travel alone still opens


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
    head = "    private var canStart: Bool {"
    body = card.split(head, 1)[1].split("\n    }\n", 1)[0]
    assert body.count(
        "PhoneCardSwipe.canStart(card: card, dispatchEnabled: board.dispatchEnabled)") == 1
    for term in ("card.tool.isEmpty", "card.sessionId.isEmpty", "holdsBatchMark",
                 'card.column == "prep"'):
        assert term not in body, term
    assert card.count(
        "PhoneCardSwipe.canStart(card: card, dispatchEnabled: board.dispatchEnabled)") == 1


def test_the_swipe_is_wired_to_the_card_screens_presses():
    raw = _read(BOARD)
    board = _code(raw)
    assert board.count("client.enqueue(action: PhoneActions.boardDispatch") == 1
    assert board.count("client.enqueue(action: PhoneActions.boardRefine,") == 1
    assert board.count("client.enqueue(action: PhoneActions.boardDelete") == 1
    # Clear done, batch Start, Review & merge all, Move up / Move down
    # (`moveCard`, 3 Dec 2026: never banked), and Clear's close-terminal leg
    # (5 Dec 2026: awaited, so a refused close deletes nothing).
    assert board.count("client.post(") == 6
    finish = board.split("    private func pressSwipeFinish(", 1)[1].split("\n    }\n", 1)[0]
    assert finish.index("PhoneActions.closeTerminal") < finish.index("guard closed.ok")
    assert finish.index("guard closed.ok") < finish.rindex("sendSwipeDelete(card)")
    assert '"by_person": "1"' in finish
    # One confirmation rule (UI audit B2, 6 Dec 2026): the swipe's verb and
    # its VoiceOver action go through the line's `pressArmed`, so an
    # unplanned Start arms and only the inline pair under the line sends it
    # with `skip_plan_gate`; Refine and a planned Start still send at once.
    assert board.count("skip_plan_gate") == 1
    start = board.split("    private func pressSwipeStart(", 1)[1].split("\n    }\n", 1)[0]
    assert "arm." not in start
    assert start.index("card.planPath.isEmpty && !card.isScout") < start.index("skip_plan_gate")
    refine = board.split("    private func pressSwipeRefine(", 1)[1].split("\n    }\n", 1)[0]
    assert "arm." not in refine
    buttons = board.split("    private func swipeButtons(for", 1)[1].split("\n    }\n", 1)[0]
    assert "sendSwipeDelete(card)" in buttons
    assert "pressArmed(primary, card)" in buttons and "pressSwipe(" not in buttons
    confirms = board.split("    private func lineConfirms(", 1)[1].split("\n    }\n", 1)[0]
    assert "case .refine, .reviewMerge: return false" in confirms
    assert "case .start: return card.planPath.isEmpty && !card.isScout" in confirms
    assert "case .fix, .finish: return true" in confirms
    # pressSwipe is reached only from pressArmed's at-once branch and the
    # confirming half of the inline pair.
    assert board.count("pressSwipe(primary, card)") == 2
    pair = board.split("    private func lineConfirm(for", 1)[1].split("\n    }\n", 1)[0]
    assert pair.index("PhoneCardSwipe.cancelLabel") < pair.index("pressSwipe(primary, card)")
    assert "own_terminal" not in board
    assert board.count(
        ".simultaneousGesture(DragGesture(minimumDistance: PhoneCardSwipe.minimumDrag") == 1
    # iOS 18+: one UIKit pan the scroll view waits on, begun only sideways
    # (the reason a SwiftUI drag in a ScrollView took two or three swipes).
    assert board.count(".gesture(") == 1
    assert board.count("tile.gesture(CardSwipePan(") == 1
    pan = board.split("private struct CardSwipePan", 1)[1]
    assert "PhoneCardSwipe.dominantHorizontal(dx: velocity.x, dy: velocity.y)" in pan
    assert "other is UIPanGestureRecognizer && other.view is UIScrollView" in pan
    assert "shouldBeRequiredToFailBy" in pan
    assert "case .cancelled, .failed:" in pan
    assert ".highPriorityGesture(" not in board
    assert ".confirmationDialog(" not in board
    assert "role: .destructive" not in board
    link = board.split("    private func cardLink(_ card: BoardCard,", 1)[1].split(
        "    // MARK:", 1)[0]
    assert link.count(".accessibilityActions {") == 1
    actions = link.split(".accessibilityActions {", 1)[1].split("DecryptButton(PhoneCardSwipe.deleteSpoken)", 1)[0]
    assert "pressArmed(primary, card)" in actions and "pressSwipe(" not in actions
    primary = board.split("    private func swipePrimary(for", 1)[1].split("\n    }\n", 1)[0]
    assert 'PhoneRowSelection.tickable("prep"' in primary
    assert "PhoneCardSwipe.canStart(" in primary
    assert "withAnimation(" not in board
    assert board.count("revealed = nil") >= 4
    # The slide honours Reduce Motion; no raw Button.
    assert "Motion.animation(.snappy, reduced: reduceMotion)" in board
    assert not re.search(r"(?<![A-Za-z])Button\(", board)
    assert ".lineLimit(" not in board


def test_the_swipe_survives_a_cancelled_drag_and_reads_every_note():
    board = _code(_read(BOARD))
    row = board.split("private struct SwipeRevealRow", 1)[1].split(
        "private struct CardSwipePan", 1)[0]
    # iOS 17's drag resets itself on a cancel; iOS 18's pan zeroes its travel
    # on end, cancel and failure, so the tile never stays part-slid.
    assert "@GestureState private var legacyDrag" in row
    assert ".updating($legacyDrag)" in row and ".onChanged" not in row
    assert row.count("PhoneCardSwipe.dominantHorizontal(") == 2
    assert row.count("panDrag = 0") == 2
    arrived = board.split("    private func swipeNoteArrived(", 1)[1].split("\n    }\n", 1)[0]
    assert "client.readQueueNote(for: card.id)" in arrived
    assert "isPlanGateRefusal" not in arrived
    # The Mac's note is drawn ahead of the phone's own refusal.
    note = board.split("    private func swipeNote(for", 1)[1].split("\n    }\n", 1)[0]
    assert note.index("client.queueNote(for: card.id)?.text") < note.index("swipeRefusal[card.id]")
    assert "PhoneActions.boardDelete" in note and "client.queueMark(for: card.id)" in note
    assert ".onChange(of: client.queueMark(for: card.id))" in board
    # A reveal change, and only one, disarms.
    assert board.count("arm.disarm()") >= 3
    assert "deleting = card" not in board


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
        "testTheLabelsAreTheCardScreensWords",
        "testTheGestureHelpersClampAndThreshold",
    ):
        assert f"func {case}()" in xctest, case


def test_the_contract_says_so():
    contract = _read(CONTRACT)
    heading = "## A Prep or Backlog card is swiped on the Board tab"
    assert contract.count("\n" + heading + "\n") == 1
    section = contract.split(heading, 1)[1].split("\n## ", 1)[0]
    for word in ("CardSections.nextAction", "enqueue", "Delete card",
                 "first press", "VoiceOver", "test_phone_card_swipe.py"):
        assert word in section, word
    assert "A Prep or Backlog card swipes on the phone too" in _read(PANEL_DOC)


def test_the_swipe_actions_stay_hidden_while_the_line_is_at_rest():
    # The swipe buttons are taller than a one-line card; drawn at rest, the
    # Start button's green outline peeked out above and below every line.
    board = _code(_read(BOARD))
    row = board.split("private struct SwipeRevealRow", 1)[1].split(
        "private struct CardSwipePan", 1)[0]
    assert ".opacity(revealed || drag != 0 ? 1 : 0)" in row
