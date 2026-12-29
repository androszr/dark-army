"""Equal briefing lines are one line with the number of times
(`docs/chief-agent.md`, *The briefing*)."""

from __future__ import annotations

from dark_army_daemon import chief
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

LINE = "\u26a0 Lead Agents (Delta) could not be reached"


def test_three_equal_lines_are_one_with_the_count():
    assert chief.fold_equal([LINE] * 3) == [f"{LINE} (3 times)"]
    text = chief.render([LINE] * 3)
    assert text.count(LINE) == 1 and "(3 times)" in text


def test_lines_that_differ_in_one_word_stay_two():
    other = LINE.replace("Delta", "Alpha")
    assert chief.fold_equal([LINE, other]) == [LINE, other]


def test_a_leftover_count_adds_up():
    assert chief.fold_equal([f"{LINE} (2 times)", LINE]) == [
        f"{LINE} (3 times)"]


def test_the_line_sits_where_its_last_copy_was():
    assert chief.fold_equal([LINE, "\u2713 Done: A (p)", LINE]) == [
        "\u2713 Done: A (p)", f"{LINE} (2 times)"]


def test_the_counted_tail_adds_each_lines_count():
    lines = [f"\uff0b New card in Prep: card number {i}" for i in range(40)]
    text, left = chief.compose(lines + lines)
    assert not left
    shown = [ln for ln in text.split("\n")[1:] if ln.startswith("\uff0b")]
    more = int(text.rsplit("and ", 1)[1].split()[0])
    assert 2 * len(shown) + more == 80


def test_a_clipped_line_keeps_its_count():
    long = "\u26a0 " + "word " * 500
    text = chief.render([long, long])
    assert text.endswith("\u2026 (2 times)")
    landed = "\u2713 " + "word " * 500
    assert chief.render([landed, landed]).endswith("\u2026 (2 times)")


def test_twelve_notes_held_while_he_is_away_read_twelve_times(daemon):
    d, _ = daemon
    d._chief_tell("\u26a0 an older note")
    for _ in range(12):
        d._chief_tell(LINE)
    assert d._chief_state()["held_notes"] == [
        "\u26a0 an older note", f"{LINE} (12 times)"]
    # Over the saved limit, waiting reports go before an answer.
    real = "\u21a9 Lead Agents (Bravo) answered: yes"
    waiting = [chief.Waiting(f"\u21a9 Lead Agents (Alpha) answered: {n}")
               for n in range(8)]
    d._chief_state().update(lines=[real, *waiting], answers_left=[real])
    notes = chief._clean_notes(d._chief_lines_payload()["notes"])
    assert notes == [real, *waiting[1:]]


def test_a_riding_line_keeps_its_class_and_stays_apart():
    line = "\u2713 Done: A (p)"
    got = chief.fold_equal([chief.Riding(line), line, chief.Riding(line)])
    assert got == [line, f"{line} (2 times)"]
    assert [chief.wake_class(x) for x in got] == ["news", "ride"]
    got = chief.fold_equal([chief.Waiting(line), line, chief.Waiting(line)])
    assert got == [line, f"{line} (2 times)"]
    assert isinstance(got[1], chief.Waiting)


def test_a_large_folded_tail_stays_within_the_limit():
    now = "\u26a0 " + "y" * 3000
    ride = "\uff0b " + "z" * 3000
    text = chief.render([now] + [ride] * 100)
    assert "and 100 more" in text and len(text) <= chief.BRIEFING_CHARS


def test_a_leads_own_zero_or_one_times_is_never_dropped():
    for own in ("(0 times)", "(1 times)", "(03 times)"):
        line = f"\u21a9 Lead Agents (Delta): the check failed {own}"
        assert chief.split_times(line) == (line, 1)
        assert line in chief.render([line])
