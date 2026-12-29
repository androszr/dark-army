"""Several Prep cards are refined from the phone at once.

The phone's Board pushes a page of its own with a tick on every Prep card
that could be planned now, and one press, held with Undo, that sends
`board_refine_batch` through the phone's press queue. The tick rule
(`PhoneRowSelection`, `ios/BobPhone/RowSelection.swift`) is the card
screen's own Refine rule and is run here under `swiftc` beside
`Receipts.swift`, whose `.cardsRefining` judge says when the press landed;
the XCTest twin is `ios/BobPhoneTests/RowSelectionTests.swift`. The wiring
is pinned by source greps, and the daemon half — the verb on both phone
tuples behind `refine_batch_supported` — by the tuples themselves.
Contract: `docs/phone-contract.md`, *Several cards are chosen on a page of their own*; `docs/transport-contract.md`, *The LAN door is sealed*.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess

import pytest

from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon_board import BoardVerbsMixin
from tests.test_phone_action_queue import SOURCES
from tests.xcode_project import member_problems
from tests import swift_build

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULE = PHONE / "RowSelection.swift"
BOARD = PHONE / "BoardView.swift"
SELECT = PHONE / "BoardSelectView.swift"
CARD = PHONE / "CardDetailView.swift"
ARM = PHONE / "Arm.swift"
MODELS = PHONE / "Models.swift"
ACTIONS = PHONE / "Actions.swift"
RECEIPTS = PHONE / "Receipts.swift"
XCTEST = ROOT / "ios" / "BobPhoneTests" / "RowSelectionTests.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"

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
    var column = "prep"
    var dispatchEnabled = true
    var selected: [String] = []
    var action = ""
    var fields: [String: String] = [:]
    var landed: [String] = []
    enum CodingKeys: String, CodingKey {
        case snapshot, column, dispatchEnabled, selected, action, fields, landed
    }
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        snapshot = try c.decodeIfPresent(String.self, forKey: .snapshot) ?? ""
        column = try c.decodeIfPresent(String.self, forKey: .column) ?? "prep"
        dispatchEnabled = try c.decodeIfPresent(Bool.self, forKey: .dispatchEnabled) ?? true
        selected = try c.decodeIfPresent([String].self, forKey: .selected) ?? []
        action = try c.decodeIfPresent(String.self, forKey: .action) ?? ""
        fields = try c.decodeIfPresent([String: String].self, forKey: .fields) ?? [:]
        landed = try c.decodeIfPresent([String].self, forKey: .landed) ?? []
    }
}

@main
enum Runner {
    @MainActor
    static func main() throws {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        let p = try JSONDecoder().decode(Payload.self, from: data)
        let snap = try p.snapshot.isEmpty ? Snapshot()
            : JSONDecoder().decode(Snapshot.self, from: Data(p.snapshot.utf8))
        let cards = snap.board.cards
        let given = p.selected.compactMap { id in cards.first { $0.id == id } }
        for card in cards {
            let tick = PhoneRowSelection.tickable(p.column, card: card,
                                                  dispatchEnabled: p.dispatchEnabled)
            let admit = PhoneRowSelection.admits(p.column, card: card, given: given,
                                                 dispatchEnabled: p.dispatchEnabled)
            print("TICK \(card.id) \(tick)")
            print("ADMIT \(card.id) \(admit)")
        }
        print("OFFERS \(PhoneRowSelection.offersSelect(p.column, cards: cards, dispatchEnabled: p.dispatchEnabled))")
        print("ORDERED " + PhoneRowSelection.orderedIds(selected: p.selected, in: cards).joined(separator: ","))
        print("PRUNED " + PhoneRowSelection.prune(p.column, selected: p.selected, in: cards,
                                                  dispatchEnabled: p.dispatchEnabled).joined(separator: ","))
        print("VERB \(PhoneRowSelection.verb(p.column, count: p.selected.count))")
        print("ARMED \(PhoneRowSelection.armedVerb(p.column, count: p.selected.count))")
        print("MINIMUM \(PhoneRowSelection.minimum)")
        print("SCOPE \(PhoneRowSelection.scope)")
        let effect = ReceiptLedger.effect(for: p.action, fields: p.fields,
                                          scope: PhoneRowSelection.scope)
        switch effect {
        case .cardsRefining(let ids): print("EFFECT cardsRefining " + ids.joined(separator: ","))
        case .none: print("EFFECT none")
        default: print("EFFECT other")
        }
        if !p.landed.isEmpty {
            print("LANDED \(ReceiptLedger.landed(.cardsRefining(cardIds: p.landed), in: snap))")
            print("EVIDENCE \(ReceiptLedger.evidenceBeforeSending(.cardsRefining(cardIds: p.landed), in: snap))")
        }
    }
}
'''


def _read(path: pathlib.Path) -> str:
    return path.read_text()


def _code(text: str) -> str:
    return "\n".join(line for line in text.splitlines()
                     if not line.strip().startswith("//"))


@pytest.fixture(scope="module")
def rule_bin(tmp_path_factory):
    folder = tmp_path_factory.mktemp("phone-batch-refine")
    sources = [str(PHONE / name) for name in SOURCES] + [str(RULE),
        str(PHONE / "CardStateRule.swift"), str(PHONE / "CardCheckRule.swift")]
    return swift_build.build(sources, name="phone-batch-refine", harness=HARNESS,
                             harness_name="batch_main.swift", timeout=240,
                             missing="fail", into=folder)


def _snapshot(cards: list[dict]) -> str:
    return json.dumps({"board": {"available": True, "cards": cards}})


def _card(**fields) -> dict:
    card = {"id": "c1", "column_name": "prep", "root": "/r/a"}
    card.update(fields)
    return card


def _run(binary: pathlib.Path, payload: dict) -> dict:
    home = binary.parent / "home"
    home.mkdir(exist_ok=True)
    proc = subprocess.run([str(binary)], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=30,
                          check=False, env={**os.environ, "HOME": str(home)})
    assert proc.returncode == 0, proc.stderr or proc.stdout
    out: dict = {"TICK": {}, "ADMIT": {}}
    for line in proc.stdout.splitlines():
        key, _, rest = line.partition(" ")
        if key in ("TICK", "ADMIT"):
            card_id, _, value = rest.partition(" ")
            out[key][card_id] = value == "true"
        else:
            out[key] = rest
    return out


# --- the rule, run -------------------------------------------------------------

#: Each Refine term broken alone, as the card's JSON. The card screen's
#: Refine button reads the same function, so this is its table too.
BROKEN = [
    ("column", {"column_name": "backlog"}),
    ("plan", {"plan_path": "plans/x.md"}),
    ("scout", {"kind": "scout"}),
    ("refine dispatching", {"refine_state": "dispatching"}),
    ("refine live", {"refine_state": "live"}),
    ("session", {"session_id": "s1"}),
    ("start dispatching", {"link_state": "dispatching"}),
]


def test_tickable_mirrors_the_seven_terms_of_refine(rule_bin):
    cards = [_card(id="ok")] + [
        _card(id=f"b{i}", **fields) for i, (_, fields) in enumerate(BROKEN)]
    out = _run(rule_bin, {"snapshot": _snapshot(cards)})
    assert out["TICK"]["ok"] is True
    for i, (name, _) in enumerate(BROKEN):
        assert out["TICK"][f"b{i}"] is False, name
    # Dark Army's launcher off: nothing ticks.
    off = _run(rule_bin, {"snapshot": _snapshot(cards), "dispatchEnabled": False})
    assert not any(off["TICK"].values())
    # An ended refinement may be refined again.
    ended = _run(rule_bin, {"snapshot": _snapshot([_card(id="e", refine_state="ended")])})
    assert ended["TICK"]["e"] is True
    # Every other row answers false.
    for column in ("backlog", "in_progress", "done"):
        other = _run(rule_bin, {"snapshot": _snapshot([_card(id="ok")]), "column": column})
        assert other["TICK"]["ok"] is False, column


def test_admits_refuses_a_second_root_and_accepts_the_same_one(rule_bin):
    cards = [_card(id="a", root="/r/a"), _card(id="b", root="/r/a"),
             _card(id="c", root="/r/b"), _card(id="s", root="/r/a", kind="scout")]
    free = _run(rule_bin, {"snapshot": _snapshot(cards)})
    assert free["ADMIT"] == {"a": True, "b": True, "c": True, "s": False}
    first = _run(rule_bin, {"snapshot": _snapshot(cards), "selected": ["a"]})
    assert first["ADMIT"] == {"a": True, "b": True, "c": False, "s": False}
    # The first *tick* names the project, not the first card on the board.
    other = _run(rule_bin, {"snapshot": _snapshot(cards), "selected": ["c", "a"]})
    assert other["ADMIT"]["b"] is False


def test_the_verb_and_the_armed_verb_carry_the_count(rule_bin):
    out = _run(rule_bin, {"selected": ["a", "b", "c"]})
    assert out["VERB"] == "Plan 3 together"
    assert out["ARMED"] == "Plan 3 cards?"
    assert out["MINIMUM"] == "2"
    assert out["SCOPE"] == "batch:refine"


def test_offers_select_needs_two_tickable_cards(rule_bin):
    one = _run(rule_bin, {"snapshot": _snapshot([
        _card(id="a"), _card(id="p", plan_path="plans/x.md")])})
    assert one["OFFERS"] == "false"
    two = _run(rule_bin, {"snapshot": _snapshot([_card(id="a"), _card(id="b")])})
    assert two["OFFERS"] == "true"
    off = _run(rule_bin, {"snapshot": _snapshot([_card(id="a"), _card(id="b")]),
                          "dispatchEnabled": False})
    assert off["OFFERS"] == "false"


def test_ordered_ids_follow_board_order_not_tick_order(rule_bin):
    cards = [_card(id=i) for i in ("a", "b", "c")]
    out = _run(rule_bin, {"snapshot": _snapshot(cards), "selected": ["c", "zz", "a"]})
    assert out["ORDERED"] == "a,c"


def test_prune_drops_a_card_that_stopped_being_tickable_or_left_the_board(rule_bin):
    cards = [_card(id="a"), _card(id="b", refine_state="live")]
    out = _run(rule_bin, {"snapshot": _snapshot(cards), "selected": ["gone", "a", "b"]})
    assert out["PRUNED"] == "a"


def test_the_batch_effect_is_every_cards_refining(rule_bin):
    """Success criterion — "every ticked card shows planning…": the press is
    judged landed only when the board shows every ticked card's planner at
    work, so the mark stays SENT until then."""
    effect = _run(rule_bin, {"action": "board_refine_batch",
                             "fields": {"card_ids": "a, b,"}})
    assert effect["EFFECT"] == "cardsRefining a,b"
    blank = _run(rule_bin, {"action": "board_refine_batch",
                            "fields": {"card_ids": " , "}})
    assert blank["EFFECT"] == "none"
    one = _snapshot([_card(id="a", refine_state="dispatching"), _card(id="b")])
    out = _run(rule_bin, {"snapshot": one, "landed": ["a", "b"]})
    assert out["LANDED"] == "false" and out["EVIDENCE"] == "false"
    gone = _snapshot([_card(id="a", refine_state="dispatching")])
    out = _run(rule_bin, {"snapshot": gone, "landed": ["a", "b"]})
    assert out["LANDED"] == "false"
    both = _snapshot([_card(id="a", refine_state="dispatching"),
                      _card(id="b", refine_state="live", refine_session_id="s9")])
    out = _run(rule_bin, {"snapshot": both, "landed": ["a", "b"]})
    assert out["LANDED"] == "true"


# --- the marker, both sides ---------------------------------------------------


class _PipelineStub(BoardVerbsMixin):
    def _observers_implementing(self, name):
        return False

    def _board_projects(self):
        return []


def test_the_marker_is_published_and_decoded():
    assert _PipelineStub()._pipeline_writable()["refine_batch_supported"] is True
    models = _read(MODELS)
    assert 'case refineBatchSupported = "refine_batch_supported"' in models
    assert "refineBatchSupported = c.value(.refineBatchSupported, false)" in models
    assert "var refineBatchSupported = false" in models


def test_the_verb_is_on_both_phone_tuples():
    assert ApiServer.LAN_ACTIONS.count("board_refine_batch") == 1
    assert ApiServer.REMOTE_ACTIONS.count("board_refine_batch") == 1
    assert "board_refine_batch" in ApiServer._LAN_BOARD
    assert 'static let boardRefineBatch = "board_refine_batch"' in _read(ACTIONS)


# --- the wiring ---------------------------------------------------------------


def test_the_board_sends_the_batch_through_the_queue_under_one_scope():
    page = _read(SELECT)
    assert page.count("client.enqueueHeld(action: PhoneActions.boardRefineBatch") == 1
    assert "client.post(action: PhoneActions.boardRefineBatch" not in page
    send = page.split("static func plan(", 1)[1].split("\n    }\n", 1)[0]
    assert "scope: PhoneRowSelection.scope" in send
    assert '"card_ids": joined' in send
    assert 'let joined = ids.joined(separator: ",")' in send
    # The note is keyed on the same scope, drawn and read on the Board.
    assert "client.notePipeline(PhoneRowSelection.scope" in send
    board = _read(BOARD)
    assert "case .prep: return [PhoneRowSelection.scope]" in board
    assert "client.readQueueNote(for: key)" in board


def test_the_batch_is_held_with_undo_on_the_joined_ids():
    page = _read(SELECT)
    send = page.split("static func plan(", 1)[1].split("\n    }\n", 1)[0]
    assert '"board:plan:\\(ids.sorted().joined(separator: ","))"' in page
    assert send.index("await hold(id") < send.index("client.enqueueHeld(")
    assert "PhoneRowSelection.acting(column, selected: selection" in page
    assert "refineBatch" not in _read(ARM)


def test_select_is_drawn_only_where_the_mac_says_so():
    board = _read(BOARD)
    menu = board.split("private func menuFacts(", 1)[1].split("\n    }\n", 1)[0]
    assert "board.refineBatchSupported" in menu
    assert "PhoneRowSelection.offersSelect(" in menu
    # Pruned against the whole stage, so a project choice never unticks.
    prune = _read(SELECT).split("private func prune()", 1)[1].split("\n    }\n", 1)[0]
    assert "in: board.cards(in: column)" in prune
    assert "shownCards" not in prune


def test_leaving_the_page_never_touches_the_queue():
    """The page has the back button and nothing to lock: a press queued
    offline stays on the queue list."""
    page = _read(SELECT)
    assert "lead: .back { dismiss() }" in page
    own = page[page.index("struct BoardSelectView"):]
    assert "receipts" not in own and "discard" not in own.lower()


def test_a_barred_box_differs_in_shape_not_colour_alone():
    tile = _read(PHONE / "BoardTiles.swift")
    assert ('tick == .ticked ? "checkmark.circle.fill"\n'
            '                              : (tick == .open ? "circle" '
            ': "minus.circle")') in tile


def test_a_tick_is_drawn_and_spoken_only_on_the_select_page():
    assert "var tick: PhoneRowSelection.Tick? = nil" in _read(
        PHONE / "BoardTiles.swift")
    assert "tick: " not in _read(BOARD)
    page = _read(SELECT)
    for word in ('"chosen"', '"not chosen"', '"cannot be chosen"'):
        assert word in page, word
    assert ".lineLimit(" not in _code(page)


def test_the_rule_file_is_foundation_only():
    text = _read(RULE)
    imports = [line for line in text.splitlines() if line.startswith("import ")]
    assert imports == ["import Foundation"]
    for forbidden in ("SwiftUI", "PhoneClient", "URLSession", "UIKit"):
        assert forbidden not in text, forbidden


def test_both_swift_files_are_registered_in_the_project():
    # Membership read from the project's records (`tests/xcode_project.py`),
    # not its comment strings.
    assert member_problems({
        "BobPhone/RowSelection.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/RowSelectionTests.swift": frozenset({"BobPhoneTests"}),
    }) == []
    assert XCTEST.exists()


def test_xctest_names_the_same_cases():
    xctest = _read(XCTEST)
    for case in (
        "testTickableMirrorsTheTermsOfRefine",
        "testAdmitsRefusesASecondRootAndAcceptsTheSameOne",
        "testTheVerbAndTheArmedVerbCarryTheCount",
        "testOffersSelectNeedsTwoTickableCards",
        "testOrderedIdsFollowBoardOrderNotTickOrder",
        "testPruneDropsACardThatStoppedBeingTickableOrLeftTheBoard",
        "testTheBatchEffectIsEveryCardsRefining",
    ):
        assert f"func {case}()" in xctest, case
    receipts = _read(RECEIPTS)
    assert "case cardsRefining(cardIds: [String])" in receipts
    assert re.search(r"cardIds\.allSatisfy \{ landed\(\.cardRefining\(cardId: \$0\)",
                     receipts)


def test_the_contract_names_the_section():
    assert "## Several cards are chosen on a page of their own" in _read(CONTRACT)


