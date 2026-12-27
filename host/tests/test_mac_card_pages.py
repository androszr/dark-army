"""The three pages of a card's window: what only the source can say.

Behaviour is `CardPagesTests`
(`docs/panel-window-contract.md`, *A card's three pages*)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PAGES = ("CardSummaryTab.swift", "CardWorkTab.swift", "CardPlanTab.swift",
         "CardStateViews.swift", "CardCheckBlock.swift", "CardPlanBody.swift")


def _read(name: str) -> str:
    return (PANEL / name).read_text(encoding="utf-8")


def test_the_pages_wear_the_new_look_only():
    for name in PAGES:
        assert "Theme." not in _read(name), name


def test_the_pages_keep_no_answer_and_no_sentence_of_their_own():
    for name in PAGES:
        source = _read(name)
        assert "answerQuestion" not in source, name
        assert "stateWords(" not in source, name
    summary = _read("CardSummaryTab.swift")
    assert "live.queuedLine(autostart: board.autostartEnabled)" in summary
    assert "CardStatePanel(reading)" in summary
    assert "CardMerge.notDoneReasons(" in summary


def test_what_is_typed_on_a_page_lives_in_the_windows_model():
    model = _read("CardWindowModel.swift")
    for name in ("answer", "checkNote", "outcomeNote", "lineNotes", "noteWords"):
        assert f"var {name}" in model, name
