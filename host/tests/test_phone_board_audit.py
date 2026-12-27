"""Wiring the phone's Board must keep, pinned on the source.

Each test guards one fault an audit found where only a screen could show it;
the rules behind them run under `swiftc` in `test_phone_board_stages.py` and
`test_phone_card_hold.py`.
Contract: `docs/phone-contract.md`, *The Board shows one stage at a time*.
"""

from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"


def _code(name: str) -> str:
    text = (PHONE / name).read_text()
    return "\n".join(re.sub(r"//.*$", "", line) for line in text.splitlines())


def _block(text: str, start: str, end: str = "\n    }\n") -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def test_a_batch_press_reads_only_ticks_on_the_page():
    page = _code("BoardSelectView.swift")
    ids = _block(page, "private var ids: [String]")
    assert "PhoneRowSelection.acting(column, selected: selection, cards: cards" in ids
    assert "let all = cards" in _block(page, "private var chosen: [BoardCard]")
    assert "selection.count" not in page.split("struct BoardSelectView", 1)[1]
    assert "PhoneRowSelection.holding(" in _code("BoardView.swift")


def test_the_ship_row_counts_only_merged_cards():
    ship = _code("ShipView.swift")
    detail = _block(ship, "static func rowDetail(_ group: DeployGroup, live: Bool)")
    assert "$1.cards.count" in detail and "DeployRules.otherLine($0)" in detail
    for name in ("ShipView.swift", "BoardView.swift"):
        assert "rowDetail(merged: DeployRules.count" not in _code(name), name


def test_a_clear_question_kept_or_swiped_away_arms_nothing():
    board = _code("BoardView.swift")
    assert re.search(r"\.onChange\(of: ask\?\.id\) \{ _, now in\s+"
                     r"if now == nil \{ askedClear = nil \}", board)
    assert "ask?.id == expected.armId" in _block(board, "private func noteClearSnapshot()")


def test_a_clear_for_a_project_that_left_done_asks_nothing():
    asked = _block(_code("BoardView.swift"), "private func askClear(root: String)")
    assert "guard let scope = ClearDoneScope.asked(root: root, board: board) else" in asked
    assert ".every(board)" not in asked


def test_one_cards_clear_reads_the_card_again_when_answered():
    board = _code("BoardView.swift")
    rest = _block(board, "private func pressRest(")
    assert "clearNow(id)" in rest and "clear(card)" not in rest
    now = _block(board, "private func clearNow(_ id: String)")
    assert 'board.shownCards(in: "done").first(where: { $0.id == id })' in now
    assert "PhoneCardSwipe.finishOffered(" in now
    assert now.index("clearRefusal = Self.clearChanged") < now.index("clear(card)")


def test_the_layout_is_held_under_a_finger_and_let_go():
    board = _code("BoardView.swift")
    rows = _block(board, "private func cardRows(")
    assert "BoardStageRule.steady(" in rows and "held: frozen" in rows
    assert "let first = sections.waiting" in rows
    assert "frozen = frozen ?? liveSections(stage)" in board
    assert "drawnMembers(stage, cards: cards)" in _block(
        board, "private func stageSections(")
    stage = _block(board, ".onChange(of: stage) { old, new in", "\n        }\n")
    assert "frozen = nil" in stage
    assert ".onDisappear {\n            if dragged == card.id" in board


def test_an_epic_does_not_count_queued_cards_as_startable():
    assert "&& !$0.isQueued" in _block(_code("BoardEpicView.swift"),
                                       "private var planned: Int")


def test_a_merge_result_waits_for_done_and_keeps_the_refusal():
    board = _code("BoardView.swift")
    result = _block(board, "private var mergeResult: some View")
    assert "client.doneArchiveState == .ready" in result
    assert "archiveReady: archiveReady" in result
    note = _block(board, "private func mergeNote(_ id: String)")
    assert note.count("nonEmpty(") == 3 and "MergeRunRule.decodeNotes" in note
    assert "MergeRunRule.encodeNotes(kept)" in result


def test_an_unpair_drops_the_held_press_and_only_sent_merges_are_kept():
    client = _code("Client.swift")
    forget = _block(client, "private func forgetPairing()")
    assert "LookPresses.shared.undo()" in forget
    assert "MergeRunRule.notesKey" in forget
    # The other Mac's cards: every held page and its stamp goes.
    for held in ("heldDoneArchive = []", 'doneArchiveClearStamp = ""',
                 'doneArchiveViewStamp = ""', "heldLeftOut = []", 'heldLeftOutToken = ""'):
        assert held in forget, held
    merge = _block(_code("BoardSelectView.swift"), "static func merge(")
    assert "if result.ok { accepted.append(card) }" in merge
    assert "keepRun(accepted, client: client)" in merge
    assert "MergeRunRule.encode(ids)" not in merge
    kept = _block(_code("BoardSelectView.swift"), "static func keepRun(")
    assert "MergeRunRule.carried(previous, unmerged: unmerged, new: accepted)" in kept


def test_two_merge_alls_have_their_own_held_press():
    page = _code("BoardSelectView.swift")
    made = _block(page, "static func mergeId(")
    assert "ids.sorted()" in made and '"board:mergeall:\\(cards)"' in made
    assert 'id.hasPrefix("board:mergeall")' in page


def test_releases_past_the_newest_can_be_shown():
    ship = _code("ShipView.swift")
    assert "allReleases ? group.releases" in ship
    assert "ShipWords.allReleases(group.releases.count)" in ship


def test_a_start_keeps_the_face_passed_at_the_tap_and_is_never_queued():
    page = _code("BoardSelectView.swift")
    hold = _block(page, "static func hold(")
    assert "let away = CardPress.isAway(client)" in hold and "send(away)" in hold
    for start in ("static func start(", "static func startEpic("):
        body = _block(page, start)
        assert "client.post(" in body and "authorised: authorised" in body
        assert "enqueue" not in body
    assert page.count("authorised: authorised") == 2
    assert "authorised: true" not in page


def test_only_a_list_that_can_tell_its_end_follows_a_joining_card():
    board = _code("BoardView.swift")
    assert "if #available(iOS 18.0, *), shownStage == .queue, spot.atEnd" in board


def test_a_portrait_is_never_inside_a_borderless_button():
    """The Board's list needs `.borderless` so a tap cannot reach a
    neighbour, and that style draws `LookFace`'s image as a flat tinted
    disc (the frozen view names no rendering mode). So the card's button
    holds only the portrait's place and the row lays the portrait over it."""
    row = _block(_code("BoardView.swift"), "private func cardRow(")
    assert "BoardTile(facts: tile, faceOutside: true)" in row
    label = row.split("DecryptButton {", 1)[1].split(".buttonStyle(.borderless)", 1)[0]
    assert "LookFace(" not in label
    over = row.split(".overlay(alignment: .topLeading)", 1)[1]
    assert "LookFace(slug: face.slug" in over
    assert ".allowsHitTesting(false)" in over.split(".overlay(", 1)[0]
    for name in ("BoardSwipeRow.swift", "BoardQueueGroup.swift"):
        assert "LookFace(" not in _code(name), name


def test_a_card_tried_again_drops_its_kept_refusal():
    board = _code("BoardView.swift")
    write = _block(board, "private func write(")
    assert "if verb == .reviewMerge || verb == .fix { forgetMergeNote(card.id) }" in write
    result = _block(board, "private var mergeResult: some View")
    assert "MergeRunRule.underWay(client.boardReading($0).kind)" in result
    assert "for id in now { forgetMergeNote(id) }" in result
    forget = _block(board, "private func forgetMergeNote(_ id: String)")
    assert "MergeRunRule.without(notes, [id])" in forget
    assert "client.readQueueNote(for: id)" in forget


def test_a_tap_on_a_card_cannot_press_a_neighbour():
    for name in ("BoardSwipeRow.swift", "BoardTiles.swift"):
        code = _code(name)
        assert ".buttonStyle(.plain)" not in code, name
        assert ".buttonStyle(.borderless)" in code, name
    assert ".disabled(!shown)" in _code("BoardSwipeRow.swift")
    board = _code("BoardView.swift")
    row = _block(board, "private func cardRow(")
    assert ".buttonStyle(.plain)" not in row
    assert "LookVerbButton(" not in row and "TileVerbButton(" in row
    assert "LookVerbButton(" not in _block(board, "private func stopped(")
    queue = _block(_code("BoardQueueGroup.swift"), "private func row(")
    assert ".buttonStyle(.plain)" not in queue
