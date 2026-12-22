"""Only a report that ends on the question block raises a question
(`plans/2026-12-20-chief-ask-closing-block-only.md`)."""

from __future__ import annotations

import pytest

from dark_army_daemon import chief
from dark_army_daemon.daemon_chief import ChiefMixin
from tests.test_chief_asks import _rows, _two_asking
from tests.test_mission_control import (  # noqa: F401 — fixtures
    _close_all, _enrol, _real_spawn, checkout, daemon)

M = chief.ASK_MARKER
LEGACY = chief.LEGACY_ASK_MARKER
MENTION = (f"a delegate now ends its report on a **{M}** block, with "
           "options and their recommendation first, and Dark Army carries "
           "it to the Chief Agent as a \u2753 line.")
BLOCK = f"{M} Push?\n1. Finish off\n2. Push this"
BRIEF_FENCE = ("```\n" + M + " The meeting list fix is committed on main. What next?\n"
               "1. Finish off (recommended) \u2014 nothing more.\n"
               "2. Push this \u2014 push main.\n"
               "3. Commit & push everything \u2014 then push.\n```")

CARD_REPORT = ("## Work done\n**Asked:** Route delegate questions.\n"
               f"**Changed:** {MENTION}\n**Verified:** the suite passes.\n"
               "Committed as 61c7b82 on main.")
MUST_NOT = {
    "N1": CARD_REPORT,
    "N2": f"Finished the work.\n{MENTION}",
    "N3": (f'When a Lead Agents tab needs a decision it ends with "{M}" and '
           "Dark Army raises it.\n\nThe queue keeps one entry per tab.\n\n"
           "Each settles when the tab runs again."),
    "N4": f"Notes.\n`{M}` is the marker",
    "N5": f"Notes.\n> {M} Push?",
    "N6": BRIEF_FENCE + "\n\nThat is the form delegates are taught.",
    "N7a": BLOCK + "\n\nAlso, I fixed the tests.",
    "N7b": BLOCK + "\n\n## Notes\nnothing",
    "N8": f"The delegate ends its report on\n{M} Push?\nand then more.",
}
MUST = {
    "R1": ("Done. " + M + " Push this?\n1. Push now \u2014 ships it\n"
           "2) Hold - wait\n3. Stand by", "Push this?", 3),
    "R2": (f"Report.\n\n**{M}** Push?\n\n1. Yes\n2. No\n"
           "<!-- bob-actions\nx\n-->", "Push?", 2),
    "R3": ("Built it.\n\n" + BRIEF_FENCE,
           "The meeting list fix is committed on main. What next?", 3),
    "R4": ("Report.\n" + LEGACY.lower() + " Push?\n1. Yes", "Push?", 1),
    "R5": (f"First line.\n\n{MENTION}\n\n{M} Real?\n1. A\n2. B",
           "Real?", 2),
    "R6": ("Done. " + M + " push? 1. Push this 2. Finish off",
           "push? 1. Push this 2. Finish off", 0),
    "R7": ("tail of code\n```\n\n" + BLOCK, "Push?", 2),
    # The line above the block need not end a sentence: a label, a list
    # item, a colon, a parenthesis or a bare commit line all end reports.
    "R8": ("**Verified:** suite passes\n" + BLOCK, "Push?", 2),
    "R9": ("- fixed the bug\n- added tests\n" + BLOCK, "Push?", 2),
    "R10": ("Here is where it stands:\n" + BLOCK, "Push?", 2),
    "R11": ("Committed as 61c7b82 on main\n" + BLOCK, "Push?", 2),
    "R12": ("Left it local (not pushed)\n" + BLOCK, "Push?", 2),
    "R13": (f"Done.\n\n**{M} Push?**\n1. Yes", "Push?", 1),
}


@pytest.mark.parametrize("name", sorted(MUST_NOT))
def test_a_mention_raises_nothing(name):
    t = MUST_NOT[name]
    assert not chief.asks(t) and chief.ask_block(t) is None
    assert chief.parse_ask(t) == {"question": "", "options": []}
    lines = ChiefMixin._delegate_lines("main", t, "")
    assert len(lines) == 1 and lines[0].startswith("\u21a9")


def test_the_card_report_quoting_the_marker_raises_nothing():
    assert not chief.asks(CARD_REPORT)


def test_an_explanation_quoting_the_marker_raises_nothing():
    assert not chief.asks(MUST_NOT["N3"])


@pytest.mark.parametrize("name", sorted(MUST))
def test_a_closing_block_raises_with_its_options(name):
    t, question, n = MUST[name]
    b = chief.ask_block(t)
    assert b is not None
    got = chief.parse_ask(t)
    assert got["question"] == question and len(got["options"]) == n
    line = chief.ask_line("main", t)
    assert "<!--" not in line and "```" not in line
    assert t[b.start:].startswith(t[b.start:b.after])
    assert any(x.startswith("\u2753")
               for x in ChiefMixin._delegate_lines("main", t, ""))


def test_a_final_fenced_block_is_the_closing_block():
    t = "Built the thing. All good.\n\n" + BRIEF_FENCE
    assert len(chief.parse_ask(t)["options"]) == 3
    assert "```" not in chief.ask_line("main", t)
    assert chief.gist(t) == "Built the thing."


def test_the_last_marker_wins():
    t = MUST["R5"][0]
    assert chief.gist(t) == "First line."
    assert chief.ask_line("main", t).count("Real?") == 1


def test_garbage_never_raises():
    for junk in (None, "", 7, object(), "```\nQuestion for the Chief Agent:"):
        chief.ask_block(junk)
        assert chief.parse_ask(junk) == {"question": "", "options": []} \
            or chief.asks(junk)


@pytest.mark.asyncio
async def test_a_quoting_report_never_reaches_the_question_list(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    real = (f"**{M}** Push?\n\n1. Yes\n2. No\n<!-- x\ny -->")
    d._agents_snapshot_cache = _rows(l1=CARD_REPORT, l2=real)
    await d._chief_pass(1100.0)
    asks = d._chief_state()["open_asks"]
    assert [a["session_id"] for a in asks] == ["l2"]
    assert len(asks[0]["options"]) == 2
