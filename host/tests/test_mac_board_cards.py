"""The Mac board's cards say what the phone says, and send from one place.

The state rule, the check-step rule and the verbs' words are byte copies of
the phone's; the tile has one menu at each right-click and one file that sends.
"""

from pathlib import Path

from tests import mac_card_window

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def tail_from(path: Path, marker: str) -> str:
    text = read(path)
    return text[text.index(marker):].rstrip()


def block(text: str, head: str) -> str:
    """One declaration, from its first line through its closing brace."""
    at = text.index(head)
    depth = 0
    for i in range(text.index("{", at), len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[at:i + 1]
    raise AssertionError(f"unclosed: {head}")


def test_the_state_rule_is_the_phones_byte_for_byte():
    # The Mac's Done row stands in the rule's order, and Do next is the
    # queue's own verb.
    assert "CardStateRule.doneOrder(" in (PANEL / "BoardVisible.swift").read_text("utf-8")
    assert 'beforeId: "first"' in (PANEL / "BoardCardActions.swift").read_text("utf-8")
    marker = "enum CardStateTone"
    assert (tail_from(PANEL / "CardStateRule.swift", marker)
            == tail_from(PHONE / "CardStateRule.swift", marker))


def test_the_check_rule_is_the_phones_byte_for_byte():
    marker = "enum CardCheckRule"
    assert (tail_from(PANEL / "CardCheckRule.swift", marker)
            == tail_from(PHONE / "CardCheckRule.swift", marker))


def test_the_verbs_words_are_the_phones_byte_for_byte():
    mine = read(PANEL / "CardVerbWords.swift")
    phones = read(PHONE / "CardBarRule.swift")
    for head in ("enum CardVerb: String, CaseIterable", "enum CardVerbWords"):
        assert block(mine, head) == block(phones, head), head


NEW = ["CardStateRule.swift", "CardCheckRule.swift", "CardVerbWords.swift",
       "BoardCardActions.swift", "BoardCardMenu.swift",
       "LookProgressBar.swift", "BoardCardView.swift", "BoardTileFacts.swift"]


def test_the_new_card_files_draw_from_the_new_look():
    for name in NEW:
        text = read(PANEL / name)
        assert "AlarmOutline" not in text, name
        if name == "BoardCardView.swift":
            # The preparation step line at the foot is the card window's.
            text = text[:text.index("/// The running preparation's step line")]
        assert "Theme." not in text, name


def test_one_list_at_each_right_click():
    tile = read(PANEL / "BoardView.swift")
    queue = read(PANEL / "BoardQueueRow.swift")
    assert queue.count(".contextMenu {") == 1
    for text in (tile, queue):
        at = text.index("BoardCardMenuItems(card: card")
        assert "via:" in text[at:at + 200]
    at = tile.index("via: .contextMenu")
    assert "BoardCardMenuItems" in tile[at - 200:at]
    assert "confirmationDialog" not in tile
    card = read(PANEL / "BoardCardView.swift")
    for gone in ("offerUndo", "armDelete", "armReviewMerge", "confirmBar",
                 "Theme.mono"):
        assert gone not in card, gone


def test_the_board_sends_a_cards_verbs_from_one_file():
    """No view of the board talks to the client about a card itself."""
    verbs = ("boardDispatch", "boardRefine", "boardUpdate", "boardReset",
             "boardReorder", "boardDelete", "boardMerge(", "boardMergeFix",
             "boardReviewRun", "boardPromote", "boardUnqueue",
             "boardQueueMove", "boardStartWhenPlanned")
    for name in ("BoardView.swift", "BoardCardView.swift",
                 "BoardQueueRow.swift", "BoardCardMenu.swift"):
        text = read(PANEL / name)
        for verb in verbs:
            assert f"client.{verb}" not in text, f"{name}: {verb}"


def test_every_old_gate_is_named_once():
    actions = read(PANEL / "BoardCardActions.swift")
    offers = block(actions, "struct CardOffers")
    for gate in ("dispatchEnabled", "runLinkFree", "holdsBatchMark",
                 "isQueued", "isPreparingFolder", "isRefining",
                 "isDispatching", "reviewMergeOffered", "mergeOffered",
                 "fixOffered", "reviewOffered", "awaitsReview", "goalMerging",
                 "reportPath", "RowSelection.tickable"):
        assert gate in offers, gate


def test_the_card_window_reads_what_left_the_tile():
    sheet = read(mac_card_window.VIEW)
    for field in ("live.worktreeNote", "live.goalLine", "live.goalMark"):
        assert field in sheet, field
