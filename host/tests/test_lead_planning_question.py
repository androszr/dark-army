"""A card that is still being planned: its planning session's routine pop-up
goes to the card's Lead, who may only `pick` in it (`docs/chief-agent.md`, *A
card's question goes to its Lead first*). The seam is `Words` with a card in
Prep that names the session through its live planning link."""

from __future__ import annotations

import asyncio

import pytest

from dark_army_daemon import daemon_handoff_verbs as verbs, lead_route as lr
from dark_army_daemon import origin
from dark_army_daemon import daemon as daemon_mod
from tests.test_lead_coordinates_cards import _card
from tests.test_lead_route_daemon import _hook, _q
from tests.test_lead_words import Words
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

QUOTE = {"persons_word": "the blue one, please",
         "question": "Which colour?"}
PLANNING_WORDS = ("Its card is still being planned: there is no plan yet, so "
                  "read its notes.")


def _planning(cid="c1", **kw):
    fields = {"column": "prep", "refine_session_id": "s-card",
              "refine_state": "live", **kw}
    column = fields.pop("column")
    return _card(cid, column=column, **{"plan_path": "", **fields})


def _world(d, monkeypatch, *cards):
    return Words(d, monkeypatch, cards=list(cards) or [_planning()])


@pytest.fixture
def plan(daemon, monkeypatch):
    d, _ = daemon
    return _world(d, monkeypatch)


def _first_card(w):
    return w.d._board_state["cards"][0]


def _prompt_open(w, monkeypatch):
    monkeypatch.setattr(w.d, "_prompts_by_session",
                        lambda: {"s-card": {}})


# --- the report ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_report_end_to_end(plan):
    state = plan.state
    state.pop("turn_by")
    state.update(prompted=False,
                 origin=origin.stamp("card-refine", "c1", "bc-planner"))
    plan.d._step_dismiss("s-card", daemon_mod._HookStep(
        hook="UserPromptSubmit", agent_id="", tool_name="", parked=False,
        quiet=False, subagent_type="", now=1.0, now_mono=0.0))
    assert state["turn_by"] == "launch"

    plan.dialog(header="Routine")
    assert plan.with_who() == "Bravo"
    assert plan.d._reconciled_categories()["s-card"] == "sleeping"
    assert plan.card() is None and plan.buzzes == []
    plan.run_pass()
    tab, text, kw = plan.queued[0]
    assert tab == "main" and kw["route"] == "c1"
    assert PLANNING_WORDS in text and "\"pick\"" in text

    ok, detail = await plan.press("pick", picks=[2])
    assert ok, detail
    assert plan.typed == ["2"]
    assert ("bob", "Bravo chose in the pop-up: 2") in plan.notes
    await _hook(plan, "tool_use", "PreToolUse", tool_name="Read")
    assert plan.route() is None and not plan.with_who()
    closed = plan.names("lead_route_closed")
    assert [(c["outcome"], c["run"], c["stage"]) for c in closed] == [
        ("answered", "plan", "lead")]
    assert plan.names("lead_route_opened")[0]["run"] == "plan"
    assert plan.card() is None and plan.buzzes == []


@pytest.mark.asyncio
async def test_a_lead_holding_the_card_picks_without_a_routed_turn(plan):
    """The reported press: the card is the Lead's by a hand-off, and the turn
    it presses from carries no routed question."""
    _hand_the_card(plan)
    plan.dialog(header="Routine")
    ok, detail = await plan.press("pick", picks=[1])
    assert ok, detail
    assert plan.typed == ["1"]


@pytest.mark.asyncio
async def test_a_red_row_is_still_the_persons(plan):
    """A routine pop-up that went up while the Chief Agent was away was never
    routed: the person is being asked, so no Lead chooses in it."""
    plan.bob = ""
    plan.dialog(header="Routine")
    plan.bob = "bob"
    ok, detail = await plan.press("pick", picks=[1])
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not plan.typed


# --- what stays the person's ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("questions", [
    [_q(header="")],
    [_q(), _q(header="Fonts", text="Which font?")],
], ids=["unmarked", "half_marked"])
async def test_an_unmarked_popup_is_the_persons(plan, questions):
    plan.dialog(questions=questions)
    assert plan.route() is None and not plan.with_who()
    assert plan.d._reconciled_categories()["s-card"] == "waiting"
    picks = [1] if len(questions) == 1 else [[1], [1]]
    ok, detail = await plan.press("pick", picks=picks)
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not plan.typed
    asked = " ".join(q["text"] for q in questions)
    ok, detail = await plan.press(
        "pick", picks=picks, persons_word="the first", question=asked)
    assert ok, detail
    assert plan.typed


@pytest.mark.asyncio
async def test_a_quote_of_another_question_is_refused(plan):
    plan.dialog()
    ok, detail = await plan.press(
        "pick", picks=[1], persons_word="yes",
        question="Which font should it use?")
    assert not ok and detail == lr.refusal_words("quote")
    assert not plan.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("quote", [{}, QUOTE], ids=["own", "quoted"])
async def test_a_permission_prompt_refuses_it(plan, monkeypatch, quote):
    plan.dialog(header="Routine")
    _prompt_open(plan, monkeypatch)
    ok, detail = await plan.press("pick", picks=[1], **quote)
    assert not ok and detail == lr.refusal_words("permission")
    assert not plan.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["codex", "grok"])
async def test_another_assistant_is_the_persons(plan, monkeypatch, provider):
    monkeypatch.setattr(plan.d, "_session_provider", lambda sid: provider)
    plan.dialog(header="Routine")
    assert plan.route() is None
    ok, detail = await plan.press("pick", picks=[1], **QUOTE)
    assert not ok and detail == lr.refusal_words("provider")
    assert not plan.typed


# --- the link ------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("fields", [
    {"refine_state": "ended"},
    {"refine_state": "dispatching"},
    {"refine_state": ""},
    {"column": "backlog"},
    {"kind": "goal"},
], ids=["ended", "dispatching", "none", "backlog", "goal"])
async def test_no_live_planning_link_means_no_route_and_no_pick(
        daemon, monkeypatch, fields):
    d, _ = daemon
    w = _world(d, monkeypatch, _planning(**fields))
    w.dialog(header="Routine")
    assert w.route() is None and not w.with_who()
    ok, detail = await w.press("pick", picks=[1])
    assert not ok and detail == verbs.NO_SESSION_REFUSAL
    assert not w.typed


@pytest.mark.asyncio
async def test_a_card_now_being_built_is_the_builders_only(daemon,
                                                           monkeypatch):
    d, _ = daemon
    w = _world(d, monkeypatch, _planning(
        column="in_progress", session_id="s-new", link_state="live"))
    w.dialog(header="Routine")                    # the planning session's
    assert w.route() is None
    assert w.record("pick")["session"] == "s-new"
    ok, detail = await w.press("pick", picks=[1])
    assert not ok and detail == verbs.NO_DIALOG_REFUSAL
    assert not w.typed


# --- between the press and the keys --------------------------------------------


def _plan_attached(w, monkeypatch):
    _first_card(w).update(column_name="backlog", refine_state="")


def _new_planner(w, monkeypatch):
    _first_card(w).update(refine_session_id="s-two")


CHANGES = {"plan_attached": _plan_attached, "new_planner": _new_planner,
           "prompt_opens": _prompt_open}


@pytest.mark.asyncio
@pytest.mark.parametrize("change", sorted(CHANGES))
async def test_a_change_while_the_pick_waits_types_nothing(plan, monkeypatch,
                                                           change):
    plan.dialog(header="Routine")
    gate, held = await plan.hold_lane()
    picking = asyncio.get_running_loop().create_task(
        plan.press("pick", picks=[1]))
    await asyncio.sleep(0.05)
    CHANGES[change](plan, monkeypatch)
    gate.set()
    await held
    ok, _ = await picking
    assert not ok and not plan.typed
    assert plan.dropped()[0]["act"] == "pick"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", sorted(CHANGES))
async def test_a_change_inside_the_last_check_types_nothing(plan, monkeypatch,
                                                            change):
    plan.dialog(header="Routine")
    burst = plan.d._type_answer_burst

    async def changed_then_type(*args, **kw):
        # After the lane's own check, before the one ahead of the first key.
        CHANGES[change](plan, monkeypatch)
        return await burst(*args, **kw)

    monkeypatch.setattr(plan.d, "_type_answer_burst", changed_then_type)
    ok, detail = await plan.press("pick", picks=[1])
    assert not ok and detail == lr.refusal_words(("permission" if change == "prompt_opens"
                                        else "changed"))
    assert not plan.typed
    assert plan.dropped()[0]["act"] == "pick"


# --- one session, several cards ------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("cards", [
    lambda: [_planning(), _planning("c2")],
    lambda: [_planning(batch_id="b1")],
], ids=["two_cards", "batch"])
async def test_several_cards_in_one_session_stay_the_persons(
        daemon, monkeypatch, cards):
    d, _ = daemon
    w = _world(d, monkeypatch, *cards())
    w.dialog(header="Routine")
    assert w.route() is None and not w.with_who()
    ok, detail = await w.press("pick", picks=[1])
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not w.typed
    ok, detail = await w.press("pick", picks=[2], **QUOTE)
    assert ok, detail
    assert w.typed == ["2"]


# --- the card moves on while the question is open ------------------------------


@pytest.mark.asyncio
async def test_a_card_that_moves_on_raises_the_question_once(plan):
    plan.dialog(header="Routine")
    plan.run_pass()
    _first_card(plan).update(column_name="backlog", refine_state="")
    plan.tick()
    assert plan.card() is not None and not plan.with_who()
    plan.tick()
    assert plan.route() is None
    assert [c for c in plan.names("lead_route_climbed")
            if c["to"] == "person"] == [
        {"to": "person", "why": "backstop", "kind": "question"}]


@pytest.mark.asyncio
async def test_a_card_that_moves_on_after_the_answer_raises_nothing(plan):
    plan.dialog(header="Routine")
    _first_card(plan).update(column_name="backlog", refine_state="")
    plan.d._pending_questions.pop("s-card")
    plan.state["state"] = "working"
    plan.tick()
    assert plan.route() is None
    assert plan.card() is None and plan.buzzes == []


@pytest.mark.asyncio
async def test_a_forgotten_planning_session_closes_the_route(plan):
    plan.dialog(header="Routine")
    plan.d._lead_route_forget("s-card")
    assert plan.route() is None
    assert plan.buzzes == ["needs"]


# --- the words -----------------------------------------------------------------


def _hand_the_card(w):
    w.d._chief_state()["delegations"]["lead-main"].pop("route")
    w.d._permission_give("c1", "main", "", "Bravo", "handed")


@pytest.mark.asyncio
@pytest.mark.parametrize("action,args", [
    ("message", {"text": "go on"}),
    ("answer", {"text": "red"}),
    ("close", {}),
])
async def test_only_pick_reaches_a_planning_card(plan, action, args):
    _hand_the_card(plan)
    plan.dialog(header="Routine")
    ok, detail = await plan.press(action, **args)
    assert not ok and detail == verbs.PLANNING_PICK_ONLY_REFUSAL, detail
    assert not plan.typed


@pytest.mark.asyncio
@pytest.mark.parametrize("action,args", [
    ("pick", {"picks": [1]}),
    ("message", {"text": "go on"}),
    ("answer", {"text": "red"}),
    ("close", {}),
])
async def test_a_card_nobody_is_on_says_so(daemon, monkeypatch, action, args):
    d, _ = daemon
    w = _world(d, monkeypatch, _planning(refine_state="ended"))
    _hand_the_card(w)
    ok, detail = await w.press(action, **args)
    assert not ok and detail == verbs.NO_SESSION_REFUSAL, detail
    assert not w.typed


@pytest.mark.asyncio
async def test_a_pick_with_no_popup_says_so(plan):
    ok, detail = await plan.press("pick", picks=[1])
    assert not ok and detail == verbs.NO_DIALOG_REFUSAL
    assert not plan.typed


def test_the_one_helper_reads_the_planning_link(plan):
    assert lr.card_session(_first_card(plan)) == ("s-card", lr.RUN_PLAN)
