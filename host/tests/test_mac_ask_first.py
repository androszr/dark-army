"""Answering in place on the Mac (`docs/panel-window-contract.md`, *Answering
in place*): one holding step in front of the existing answer verbs, one place
that decides what may be answered, and one copy of the rules with the iPhone."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"

NEW = ("AskRules.swift", "AskModel.swift", "AskPresses.swift", "AskCards.swift",
       "LeadFacts.swift", "AskBand.swift")

# The answer verbs: the client's, the board client's and the row's.
VERBS = re.compile(
    r"\.(answer|reply|answerQuestion|answerQuestions|answerQuestionInOwnWords|"
    r"answerPermission|sendAnswer|sendAnswers|sendReply|sendPermission|"
    r"chiefQueueAnswer|chiefQueueAnswerParts|chiefQueueSnooze)\(")


def _read(name: str) -> str:
    return (PANEL / name).read_text()


def _code(text: str) -> str:
    return "\n".join(line.split("//")[0] for line in text.splitlines())


def test_only_ask_presses_calls_an_answer_verb():
    for name in NEW:
        if name == "AskPresses.swift":
            continue
        for match in VERBS.finditer(_code(_read(name))):
            before = _code(_read(name))[:match.start()]
            # A card asks the holding step, which is not a send.
            assert before.endswith("presses"), f"{name} calls {match.group(0)}"


def test_one_file_decides_what_is_answered_here():
    deciding = [path.name for path in sorted(PANEL.glob("*.swift"))
                if re.search(r"\banswerableHere(:| = )(?!Bool)", _code(path.read_text()))]
    assert deciding == ["AskModel.swift"]


def test_held_answers_leave_wherever_held_presses_do():
    found = 0
    for name in ("main.swift", "Lifecycle.swift"):
        lines = [line.strip() for line in _read(name).splitlines()]
        for index, line in enumerate(lines):
            if line == "LookPresses.shared.flush()":
                assert lines[index + 1] == "AskPresses.shared.flush()", (name, index)
                found += 1
    assert found == 5


def test_the_rules_are_the_iphones():
    start = "enum AskShape: Equatable {"

    def pinned(path: Path) -> str:
        text = path.read_text()
        return text[text.index(start):]

    assert pinned(PANEL / "AskRules.swift") == pinned(PHONE / "AskRules.swift")
    # The Chief Agent's Queue and Chat words, the iPhone's file.
    start = "enum ChiefPaneRules {"
    assert pinned(PANEL / "ChiefPaneRules.swift") == pinned(PHONE / "ChiefPaneRules.swift")


def test_the_inbox_is_still_read_in_one_place():
    for name in NEW:
        assert "Inbox.items(" not in _code(_read(name)), name


def test_no_new_window_wide_key_monitor():
    for name in NEW:
        assert "addLocalMonitorForEvents" not in _read(name), name


def test_a_direct_answer_drops_the_held_one():
    for name, count in (("Triage.swift", 4), ("MissionChatPane.swift", 2),
                        ("TalkController.swift", 2)):
        assert _code(_read(name)).count("AskPresses.shared.drop(session:") == count, name


def test_next_waiting_reaches_everything_that_waits():
    """The button and the needs cell open the next entry of any kind; only ⌘J
    stops at the band's cards first, and an empty list still opens the board."""
    panel = _code(_read("PanelView.swift"))
    assert "onNextWaiting: { jumpNextWaiting() }" in panel
    assert panel.count("askBand.next()") == 1
    assert "if inbox.isEmpty { onInbox() } else { onNextWaiting() }" in \
        _code(_read("DashboardView.swift"))


def test_a_held_answer_goes_with_the_question_it_was_pressed_on():
    presses = _code(_read("AskPresses.swift"))
    assert "sendAnswer(agent, questionId: questionId" in presses
    assert "sendAnswers(agent, questionId: questionId" in presses
    triage = _code(_read("Triage.swift"))
    body = triage[triage.index("func sendAnswer("):triage.index("private func settleSend(")]
    assert "questionId: agent.question.id" not in body


def test_hiding_the_window_lets_a_card_go():
    main = _code(_read("main.swift"))
    body = main[main.index("func releaseSwitcherFocus("):][:600]
    assert "|| AskBandState.keyboardHeld || keys.askHeld" in body
    assert "makeFirstResponder(nil)" in body


def test_only_a_real_put_away_offers_the_keyboard_again():
    view = _code(_read("PanelView.swift"))
    hidden = view[view.index(".onChange(of: focus.hidden)"):]
    assert "askBand.putAway()" in hidden[:hidden.index(".onChange(of: focus.shown)")]
    shown = view[view.index(".onChange(of: focus.shown)"):]
    assert "askBand.comeBack()" in shown[:200]
    assert view.count("askBand.putAway()") == 1
