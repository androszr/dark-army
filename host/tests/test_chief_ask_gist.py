"""A delegate's question reaches the Chief Agent with one sentence of what the work was
about (`chief.gist`), so his question to the person says it.

20 Dec 2026: the quote started at the marker, and the Chief Agent asked the person
"Tab b3eaacda committed 61c7b82 … What next?" with no word of the work."""

from __future__ import annotations

from dark_army_daemon import chief

REPORT = (
    "Committed 61c7b82 on main.\n\n## Work done\n\n"
    "**Asked:** Put an icon in the Chief Agent banner instead of his face. "
    "Then commit and rebuild.\n**Changed:** the banner.\n\n"
    "Question for the Chief Agent: Commit is 61c7b82 on main. What next?\n"
    "1. Finish off (recommended) \u2014 stays local.\n2. Push this \u2014 push main.")


def test_the_gist_is_the_asked_line_first_sentence():
    assert chief.gist(REPORT) == (
        "Put an icon in the Chief Agent banner instead of his face.")


def test_without_a_work_done_report_the_first_prose_sentence_is_the_gist():
    words = ("## Fixed\n\nThe **banner** now shows `the icon`. More text.\n\n"
             "Question for the Chief Agent: Push? \n1. No")
    assert chief.gist(words) == "The banner now shows the icon."


def test_a_bare_question_has_no_gist_and_garbage_never_raises():
    assert chief.gist("Question for the Chief Agent: Push?\n1. No") == ""
    assert chief.gist(None) == ""
    assert len(chief.gist("x" * 900)) <= chief.GIST_CHARS


def test_the_ask_line_carries_the_gist_before_the_question():
    line = chief.ask_line("mission", REPORT, "b3eaacda")
    assert line.startswith("\u2753 ")
    assert "(about: Put an icon in the Chief Agent banner" in line
    assert line.index("about:") < line.index(chief.ASK_MARKER)


def test_a_briefing_with_a_question_tells_bob_to_say_what_it_was_about():
    asked = chief.render([chief.ask_line("mission", REPORT, "b3eaacda")])
    assert chief.ABOUT_RULE in asked
    assert chief.ABOUT_RULE not in chief.render(["\u2713 Done: x"])


def test_the_brief_says_a_question_opens_with_what_the_work_was():
    from pathlib import Path
    brief = (Path(__file__).resolve().parents[2] / "docs"
             / "chief-agent-brief.md").read_text()
    assert "what that card or task was about" in brief
