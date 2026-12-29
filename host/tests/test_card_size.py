"""The card size rule (`dark_army_daemon/card_size.py`, `docs/card-size.md`):
when a plan is too big, what the card says, what the agent is told and what a
split of it must look like."""
import re
from pathlib import Path

import pytest

from dark_army_daemon import card_size as cs
from dark_army_daemon import channel_server

PACKAGE = Path(__file__).resolve().parents[1] / "dark_army_daemon"
LONG_REASON = "the parts share one schema and cannot ship apart"


def plan(steps=3, chars=100, *, header=(), acceptance=True, steps_heading=True,
         listed=None):
    """A plan's text with `steps` numbered lines and a `## Steps` of exactly
    `chars` characters."""
    lines = ["# A plan", "", *header, "", "## How I'll build it", ""]
    lines += (listed if listed is not None
              else [f"{n}. Build thing {n}." for n in range(1, steps + 1)])
    if steps_heading:
        lines += ["", "## Steps", "", "x" * chars]
    if acceptance:
        lines += ["", "## Acceptance criteria", "", "- [ ] it works"]
    return "\n".join(lines) + "\n"


def size(*args, **kwargs):
    return cs.measure(plan(*args, **kwargs))


def stage(place, count, steps=5, **kwargs):
    return size(steps, header=[f"- **Stage:** {place} of {count}",
                               "- **Split from:** plans/whole.md"], **kwargs)


@pytest.mark.parametrize("steps,expected", [(8, False), (9, True)])
def test_the_step_limit(steps, expected):
    assert cs.over(size(steps)) is expected


@pytest.mark.parametrize("chars,expected", [(14_000, False), (14_001, True)])
def test_the_text_limit(chars, expected):
    measured = size(3, chars)
    assert measured.chars == chars
    assert cs.over(measured) is expected


@pytest.mark.parametrize("text", [
    "", "# A plan\n\n## Steps\n\n" + "x" * 20_000,
    "## How I'll build it\n\nProse with no list.\n\n## Steps\n" + "x" * 20_000,
])
def test_a_list_nobody_can_read_is_never_too_big(text):
    measured = cs.measure(text)
    assert measured.steps is None
    assert not cs.over(measured)
    assert cs.card_line(measured) == ""


def test_a_list_inside_a_code_fence_does_not_count():
    listed = ["1. one", "```", "## Not a heading"] + [
        f"{n}. quoted" for n in range(2, 20)] + ["```", "2. two"]
    assert size(listed=listed).steps == 2


def test_nested_numbers_do_not_count():
    assert size(listed=["1. one", "   1. under", "2) two", "- 3. no"]).steps == 2


def test_a_written_reason_keeps_a_big_plan_whole():
    measured = size(12, header=[f"- **One card because:** {LONG_REASON}"])
    assert cs.over(measured)
    assert not cs.too_big(measured)
    assert cs.card_line(measured) == f"Kept as one card: {LONG_REASON}."


@pytest.mark.parametrize("value", [
    "too short", "<why this must stay one card, in one sentence>"])
def test_a_short_or_placeholder_reason_does_not_count(value):
    measured = size(12, header=[f"- **One card because:** {value}"])
    assert measured.reason == ""
    assert cs.too_big(measured)


def test_a_reason_below_the_first_heading_does_not_count():
    text = plan(12) + f"- **One card because:** {LONG_REASON}\n"
    assert cs.measure(text).reason == ""


def test_stage_and_stages_headers_do_not_collide():
    measured = size(3, header=["- **Stages:** bc-implementer | bc-verifier",
                               "- **Stage:** 2 of 3"])
    assert (measured.stage, measured.stages) == (2, 3)


@pytest.mark.parametrize("steps,chars,expected", [
    (3, 30_000, 3)])
def test_the_fewest_stages(steps, chars, expected):
    assert cs.fewest(size(steps, chars)) == expected
    assert cs.fewest(size(9, 10)) == 2  # the steps alone ask for two


@pytest.mark.parametrize("measured,words", [
    (size(12), "Too big for one card: 12 things to build, and the limit is 8."),
    (size(3, 22_800), "Too big for one card: its instructions are 22,800 "
                      "characters, and the limit is 14,000."),
    (stage(2, 3), "Stage 2 of 3."),
    (size(3), ""),
    (None, ""),
])
def test_the_cards_words(measured, words):
    assert cs.card_line(measured) == words
    for prefix in ("this card has no plan yet", "this card's plan has changed",
                   "this card changed on the Mac"):
        assert not words.startswith(prefix)


def test_a_long_reason_is_cut_on_the_card():
    measured = size(12, header=["- **One card because:** " + "word " * 80])
    assert len(cs.card_line(measured)) <= len("Kept as one card: .") + 160


def test_the_orders_name_everything_and_stay_short():
    orders = cs.split_orders(size(12), "/p/plans/whole.md")
    assert len(orders) < cs.MAX_ORDERS_CHARS
    for needle in ("2 to 3", "Stage:", "Split from:", "/p/plans/whole.md",
                   "Depends on:", "Supersedes:", "One card because:",
                   "dark_army_split_card", "success criterion"):
        assert needle in orders
    assert "dark_army_split_card" not in cs.split_orders(
        size(12), "/p.md", tool="")


def test_a_good_split_passes():
    assert cs.check_stages(size(9), [stage(1, 2), stage(2, 2)]) == ""


@pytest.mark.parametrize("stages,words", [
    ([stage(1, 1, 8)], "you sent 1"),
    ([stage(n, 4) for n in range(1, 5)], "you sent 4"),
    ([stage(1, 2), None], "can be read"),
    ([stage(1, 2), stage(2, 2, listed=[])], "can be read"),
    ([stage(1, 2), stage(2, 2, 9)], "still too big"),
    ([stage(2, 2), stage(1, 2)], "Stage:"),
    ([stage(1, 2, 2), stage(2, 2, 2)], "nothing may be dropped"),
    ([stage(1, 2), stage(2, 2, steps_heading=False)], "## Steps"),
    ([stage(1, 2), stage(2, 2, acceptance=False)], "Acceptance"),
])
def test_every_way_a_split_is_refused(stages, words):
    assert words in cs.check_stages(size(9), stages)


def test_a_reason_does_not_excuse_a_stage():
    big = size(9, header=["- **Stage:** 2 of 2",
                          f"- **One card because:** {LONG_REASON}"])
    assert "still too big" in cs.check_stages(size(9), [stage(1, 2), big])


@pytest.mark.parametrize("steps,code,word", [
    (3, 0, "ok"), (12, 1, "too big"), (0, 2, "cannot tell")])
def test_the_script(tmp_path, capsys, steps, code, word):
    path = tmp_path / "p.md"
    path.write_text(plan(steps))
    assert cs.main([str(path)]) == code
    assert capsys.readouterr().out.strip().endswith(word)


def test_the_script_with_no_file_cannot_tell(tmp_path):
    assert cs.main([str(tmp_path / "missing.md")]) == 2


def test_only_one_module_holds_a_limit():
    defined = re.compile(r"MAX_STEP_CHARS\s*=|14_?000")
    holders = [p.name for p in sorted(PACKAGE.glob("*.py"))
               if defined.search(p.read_text(encoding="utf-8"))]
    assert holders == ["card_size.py"]


def test_the_channels_stage_count_matches_the_rule():
    assert channel_server.MAX_SPLIT_STAGES == cs.MAX_STAGES


@pytest.mark.parametrize("measured", [size(49), size(3, 90_000)])
def test_a_plan_six_stages_cannot_hold_gets_orders_that_can_be_met(measured):
    orders = cs.split_orders(measured, "/p.md")
    assert "Write " not in orders and "Cut its scope".lower() in orders.lower()
    assert f"{cs.MAX_STAGES * cs.MAX_STEPS} things" in orders
    assert f"{cs.MAX_STAGES * cs.MAX_STEP_CHARS:,} characters" in orders
    assert "One card because:" in orders
    assert len(orders) < cs.MAX_ORDERS_CHARS
    route = cs.split_orders(measured, "/p.md", tool="")
    assert "smaller steps of the route" in route
    assert "cut" in cs.check_stages(measured, [stage(1, 2), stage(2, 2)])
