"""The Mac's card window: one row, one sender, one answer to a refusal."""
import re
from pathlib import Path

from tests import mac_card_window

ROOT = Path(__file__).resolve().parents[2]
PANEL = mac_card_window.PANEL
PHONE = ROOT / "ios" / "BobPhone"

#: The one-card arming slots the held press replaced.
RETIRED = ("armedHere", "doneArmed", "donePinned", "dashboardAsks", "mergeArmed",
           "fixArmed", "reviewMergeArmed", "dashboardOpened",
           "pressUndo", "undoOffer")


def test_no_arming_slot_survives_in_the_panel():
    for path in sorted(PANEL.glob("*.swift")):
        text = path.read_text()
        for word in (w for w in RETIRED if w in text):
            assert not re.search(rf"\b{word}\b", text), (path.name, word)


def test_the_window_sends_no_column_verb_itself():
    text = mac_card_window.source()
    for send in ("client.boardDispatch(", "client.boardMove(", "client.boardClose(",
                 "client.boardRefine(", "client.boardMerge(", "client.boardReviewMerge(",
                 "client.boardApprovePlan(", "client.boardArchive(", "client.boardDelete("):
        assert send not in text, send
    assert "nextAction(" not in text
    assert "LookPresses(" not in (PANEL / "CardWindow.swift").read_text()


def test_the_form_and_how_soon_are_the_phones():
    assert (PANEL / "HowSoonRule.swift").read_bytes() == (PHONE / "HowSoonRule.swift").read_bytes()
    assert "HowSoonRule.words(" in (PANEL / "CardEditMode.swift").read_text()


def test_messages_is_no_tab_on_either_side():
    for path in (PANEL / "CardSections.swift", PHONE / "CardDetailView.swift"):
        assert 'case messages = "Messages"' not in path.read_text(), path.name


def test_the_view_model_has_no_second_reader():
    text = mac_card_window.source()
    assert "EventSource" not in text and "/api/events" not in text
