"""The pure rule behind lead-first questions (`lead_route.py`,
`docs/chief-agent.md`, *A card's question goes to its Lead first*)."""

import ast
from pathlib import Path

import pytest

from dark_army_daemon import chief, lead_route as lr


def test_the_clocks_are_ten_minutes_each():
    assert chief.LEAD_ANSWER_SECONDS == 600
    assert chief.CHIEF_ANSWER_SECONDS == 600


@pytest.mark.parametrize("why", ["no_action", "no_lead", "undelivered",
                                 "unmoved", "timeout", "rounds"])
def test_a_lead_question_climbs_to_the_chief(why):
    assert lr.climb(lr.STAGE_LEAD, why) == lr.STAGE_CHIEF


@pytest.mark.parametrize("stage,why", [
    (lr.STAGE_LEAD, "asked"), (lr.STAGE_CHIEF, "asked"),
    (lr.STAGE_CHIEF, "timeout"), (lr.STAGE_LEAD, "chief_gone"),
    (lr.STAGE_CHIEF, "chief_gone"), (lr.STAGE_LEAD, "backstop"),
    (lr.STAGE_CHIEF, "backstop"), (lr.STAGE_LEAD, "restart"),
])
def test_what_reaches_the_person(stage, why):
    assert lr.climb(stage, why) == lr.STAGE_PERSON


@pytest.mark.parametrize("why", ["timeout", "no_action", "chief_gone",
                                 "backstop", "asked"])
def test_nothing_moves_a_question_that_is_the_persons(why):
    assert lr.climb(lr.STAGE_PERSON, why) == ""


_STEP = ("90ffcd55aaaa", "Install the tools and build one file",
         "May Homebrew also upgrade lz4? The dry run says it would upgrade one "
         "dependency for llvm: lz4 1.11.1 -> 1.12.0.")
_OTHER = ("08e7b8e4bbbb", "A hidden trial of the look", "Accept the speed miss?")
_REPEATS = (
    'The whole route is paused on one decision from you, on the card '
    '"Install the tools and build one file".\n\n'
    "Homebrew says installing the approved llvm would also upgrade **lz4**. "
    "Nothing from Homebrew has been touched.\n\n"
    "```compare\nA | allow the upgrade\nC | neither\n```\n\n"
    "I left the route as it is.\n\n"
    "<!-- bob-tldr: May Homebrew also upgrade one extra program, lz4, so the "
    "tools can be installed? Answer on the install card. -->\n"
    "<!-- bob-actions: A | B | C -->")


@pytest.mark.parametrize("words,found", [
    (_REPEATS, True),
    (_REPEATS.replace("as it is.", "as it is. Should I also delete the old "
                                   "workflows?"), False),
    (_REPEATS.replace('"Install the tools and build one file"', "for it"),
     False),
    (_REPEATS.replace("as it is.", 'as it is, like "A hidden trial of the '
                                   'look".'), False),
], ids=["real wording", "second question", "no card named",
        "two cards named"])
def test_which_step_a_pilot_repeats(words, found):
    assert lr.step_asked(words, [_STEP, _OTHER]) == (_STEP if found else None)
    # A second ask hidden in the summary or the options needs no mark.
    def hides(old, new):
        return lr.step_asked(words.replace(old, new), [_STEP, _OTHER])

    at, more = "installed? Answer", "installed, and "
    assert hides(at, more + "approve deleting the old saves? Answer") is None
    assert hides(at, more + "confirm the font? Answer") is None
    assert hides(at, more + "approve deleting saves. Answer") is None
    assert hides("card. -->", "card. Approve deleting the saves -->") is None
    assert hides("A | B | C", "A | B | delete the old saves") is None
    # A second thing named with no verb is one too; an option's label is not.
    assert hides(at, "installed and the save format? Answer") is None
    assert hides(at, "installed, along with the save format? Answer") is None
    assert hides("A | B | C", "A: allow it | Yes, allow it") == lr.step_asked(
        words, [_STEP, _OTHER])
    assert not lr.closing_match(
        "If anything fails, the merge stops and needs your Merge press.").rule
    # Nor does a fact set apart from the condition go with it.
    fails, blocked = "If a step fails, it is retried", "the push is still blocked."
    assert lr.closing_match(f"{fails}; {blocked}").rule
    assert lr.closing_match(f"{fails}, but {blocked}").rule
    # A bracketed or idiomatic "if" takes no later fact with it.
    assert lr.closing_match(
        "The work is committed (if anything was left), and the push to main "
        "is still blocked.").rule
    assert lr.closing_match(
        "If anything, the release is blocked until you press Merge.").rule


def test_a_late_lead_report_does_not_pull_it_back_down():
    for why in ("no_action", "undelivered", "unmoved", "no_lead", "rounds"):
        assert lr.climb(lr.STAGE_CHIEF, why) == ""


def test_due_by_the_clock_at_each_step():
    assert lr.due(lr.STAGE_LEAD, 100.0, 0.0, 699.0) == ""
    assert lr.due(lr.STAGE_LEAD, 100.0, 0.0, 700.0) == "timeout"
    assert lr.due(lr.STAGE_CHIEF, 100.0, 0.0, 699.0) == ""
    assert lr.due(lr.STAGE_CHIEF, 100.0, 0.0, 700.0) == "timeout"
    assert lr.due(lr.STAGE_PERSON, 100.0, 0.0, 9999.0) == ""


def test_an_act_that_moves_nothing_for_a_minute_climbs():
    assert lr.due(lr.STAGE_LEAD, 100.0, 200.0, 259.0) == ""
    assert lr.due(lr.STAGE_LEAD, 100.0, 200.0, 260.0) == "unmoved"


def test_the_backstop_catches_a_route_nobody_handed_over():
    assert not lr.backstop(lr.STAGE_LEAD, 100.0, 0.0, 120.0)
    assert lr.backstop(lr.STAGE_LEAD, 100.0, 0.0, 121.0)
    assert not lr.backstop(lr.STAGE_LEAD, 100.0, 101.0, 600.0)
    assert lr.backstop(lr.STAGE_LEAD, 100.0, 101.0, 761.0)
    assert lr.backstop(lr.STAGE_CHIEF, 100.0, 101.0, 761.0)
    assert not lr.backstop(lr.STAGE_PERSON, 100.0, 0.0, 9999.0)


def test_the_fifth_question_in_an_hour_skips_the_lead():
    stamps = [1.0, 2.0, 3.0]
    assert not lr.over_rounds(stamps, 100.0)
    assert lr.over_rounds(stamps + [4.0], 100.0)
    assert not lr.over_rounds(stamps + [4.0], 3602.5)


@pytest.mark.parametrize("kwargs,who", [
    (dict(machine=True), "machine"),
    (dict(first_card_prompt=True), "launch"),
    (dict(lead_acted_at=990.0), "lead"),
    (dict(own_prompt=True), "own"),
    (dict(), "person"),
    (dict(lead_acted_at=930.0), "person"),
])
def test_who_started_the_turn(kwargs, who):
    base = dict(machine=False, first_card_prompt=False, lead_acted_at=0.0,
                own_prompt=False, now=1000.0)
    base.update(kwargs)
    assert lr.turn_by(**base) == who


@pytest.mark.parametrize("who,ok", [
    ("machine", True), ("launch", True), ("lead", True), ("own", True),
    ("person", False), ("", False), (None, False),
])
def test_only_a_turn_the_person_did_not_start_routes(who, ok):
    assert lr.routable(who) is ok


@pytest.mark.parametrize("card,expected", [
    ({"column_name": "prep", "refine_state": "live",
      "refine_session_id": "s-plan"}, ("s-plan", lr.RUN_PLAN)),
    ({"column_name": "prep", "refine_state": "live",
      "refine_session_id": "s-plan", "kind": "goal"}, ("", "")),
    ({"column_name": "prep", "refine_state": "dispatching",
      "refine_session_id": "s-plan"}, ("", "")),
    ({"column_name": "in_progress", "session_id": "s-build",
      "refine_session_id": "s-plan"}, ("s-build", lr.RUN_BUILD)),
    ({"column_name": "done", "session_id": "s-build"},
     ("s-build", lr.RUN_BUILD)),
    ({}, ("", "")),
])
def test_card_session(card, expected):
    assert lr.card_session(card) == expected
    # No planning session named, and a Backlog card's live refine: nobody.
    assert lr.card_session({"column_name": "prep", "refine_state": "live",
                            "refine_session_id": ""}) == ("", "")
    assert lr.card_session({"column_name": "backlog", "refine_state": "live",
                            "refine_session_id": "s-plan"}) == ("", "")


# --- one sentence for every reason ---------------------------------------------

_JUDGES = {
    "daemon_lead_route.py": ("_lead_may_deliver_now", "_lead_question_open",
                             "_lead_word_reason", "_lead_dialog_reason",
                             "_lead_decision_reason"),
    "lead_route.py": ("question_open", "screen_text"),
}


def _leaves(node) -> set:
    """The literal strings a returned expression can be: itself, or either
    branch of a conditional; never a constant inside a test or a call."""
    if isinstance(node, ast.Constant):
        return {node.value} if isinstance(node.value, str) and node.value \
            else set()
    if isinstance(node, ast.IfExp):
        return _leaves(node.body) | _leaves(node.orelse)
    return set()


def _reasons() -> set:
    """Every literal string a judge returns."""
    found: set = set()
    root = Path(lr.__file__).parent
    for name, wanted in _JUDGES.items():
        for node in ast.walk(ast.parse((root / name).read_text())):
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                for ret in ast.walk(node):
                    if isinstance(ret, ast.Return):
                        found |= _leaves(ret.value)
    return found


def test_refusal_words_cover_every_reason_a_judge_returns():
    reasons = _reasons()
    assert {"provider", "person_turn", "quote", "failed",
            "asked_earlier"} <= reasons
    assert reasons <= set(lr.REFUSAL_WORDS)


def test_refusal_words_are_plain():
    for sentence in lr.REFUSAL_WORDS.values():
        assert "_" not in sentence and "`" not in sentence
        assert sentence.endswith(".")


def test_refusal_words_read_an_unknown_reason_as_unreadable():
    assert lr.refusal_words("nonsense") == lr.REFUSAL_WORDS["unreadable"]
