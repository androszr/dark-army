"""Only a parked question its agent marked routine may reach a Lead or the
Chief Agent, and only past the word screen. Every other question is the
person's, on every path: the opener, a Lead's acts, the Chief Agent's, climbs,
hand-offs passed on and a restart."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import board as board_mod
from dark_army_daemon import board_queue, channel_server, chief
from dark_army_daemon import lead_route as lr
from tests.test_lead_route_daemon import World
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

SAFE = "Which colour should the button be?"
RISKY = {
    "spend": "Shall I buy the larger plan?",
    "delete": "Shall I delete the old table?",
    "publish": "Shall I publish this to the store?",
    "security": "Shall I put the API token in the config?",
}
#: Every way a question is not a Lead's.
CASES = ["unmarked", "unknown_mark", "stale_mark", "other_session", "codex",
         "dialog", "permission", "plain_stop", *RISKY]
#: The reason each case is refused for; the rest are `unmarked`.
WHY = {"codex": "provider", "dialog": "question_open",
       "permission": "permission", "plain_stop": "question_open"}
ACTS = ("message_card", "answer_card_decision", "answer_questions")


@pytest.fixture
def world(daemon, monkeypatch):
    d, _ = daemon
    return World(d, monkeypatch)


def _card(world):
    return world.d._board_state["cards"][0]


def _make(world, monkeypatch, case):
    """Leave the card agent asking something of kind `case`."""
    d = world.d
    ask = RISKY.get(case, SAFE)
    mark = board_queue.routine_stamp(ask)
    _card(world).update(decision_question=ask, decision_answer="",
                        decision_session_id="s-card", decision_mark=mark)
    d._session_states["s-card"]["state"] = "idle"
    if case == "unmarked":
        _card(world)["decision_mark"] = ""
    elif case == "unknown_mark":
        _card(world)["decision_mark"] = "urgent"
    elif case == "stale_mark":
        _card(world)["decision_mark"] = board_queue.routine_stamp("older?")
    elif case == "other_session":
        _card(world)["decision_session_id"] = "s-before"
    elif case == "codex":
        monkeypatch.setattr(d, "_session_provider", lambda sid: "codex")
    elif case == "dialog":
        d._pending_questions["s-card"] = {"text": SAFE, "options": ["a"]}
    elif case == "permission":
        monkeypatch.setattr(d, "_prompts_by_session",
                            lambda: {"s-card": [{"tool_name": "Bash"}]})
    elif case == "plain_stop":
        _card(world).update(decision_question="", decision_mark="")


def _hand(world, monkeypatch, who):
    """Give `lead-main` the card as `who`, with every act stubbed."""
    d = world.d
    acts = {name: AsyncMock(return_value=(True, "ok")) for name in ACTS}
    for name, mock in acts.items():
        monkeypatch.setattr(d, name, mock)
    record = {"target": "mission", "text": "From the Chief Agent: card c1"}
    if who == "routed":
        record = {"target": "mission", "route": "c1", "kind": "milestone",
                  "card": "c1"}
    d._chief_state()["delegations"]["lead-main"] = record
    return acts


async def _press(world, sid, action):
    args = {"answer": {"text": "yes"}, "message": {"text": "go on"}}[action]
    ok, detail, _ = await world.d.handoff_action(
        sid, action, {"card_id": "c1", **args})
    return ok, detail


# --- the mark ----------------------------------------------------------------


def test_the_tool_takes_one_value_and_says_what_routine_means():
    schema = channel_server.DECISION_TOOL["inputSchema"]
    assert schema["properties"]["mark"]["enum"] == ["routine"]
    assert schema["required"] == ["question"]
    words = channel_server.DECISION_TOOL["description"]
    assert "When in doubt, leave the mark off." in words
    for part in ("spends no money", "deletes and publishes nothing",
                 "security"):
        assert part in words


def test_the_board_keeps_the_mark_with_its_own_question(tmp_path):
    store = board_mod.BoardStore(tmp_path / "board.db")
    store.connect()
    try:
        card, _ = store.create({"title": "t", "project": "p", "root": "/tmp",
                                "prompt": "go", "tool": "claude",
                                "column_name": "backlog"})
        cid = card["id"]
        store.bind_session(cid, "s1")
        for given in ("", "urgent", "ROUTINE"):
            card, _ = store.flag_decision(cid, "s1", SAFE, given)
            assert card["decision_mark"] == ""
            assert not board_queue.decision_marked(card)
        card, _ = store.flag_decision(cid, "s1", SAFE, "routine")
        assert board_queue.decision_marked(card)
        # A build without the column re-parks and leaves the old mark.
        assert not board_queue.decision_marked(
            {**card, "decision_question": RISKY["delete"]})
        card, _ = store.answer_decision(cid, "red", SAFE)
        assert card["decision_mark"] == ""
        card, _ = store.flag_decision(cid, "s1", SAFE, "routine")
        card, _ = store.flag_decision(cid, "s1", SAFE)
        assert card["decision_mark"] == ""
    finally:
        store.close()


# --- the second guard ---------------------------------------------------------


@pytest.mark.parametrize("words", [
    *RISKY.values(), "Pay the invoice?", "Run rm -rf on it?", "Push the tag?",
    "Shall I order three licences?", "Shall I upgrade us to the Pro tier?",
    "Shall I get rid of the old rows?",
    "Should I send the newsletter to every customer?",
    "Should I make the repository visible to everyone?",
    "Shall I turn off the login check?", "Should I merge it into main?",
    "", "   ", None])
def test_the_screen_keeps_it_for_the_person(words):
    assert lr.screen_text(words)


@pytest.mark.parametrize("words", [
    SAFE, "Which order should the tabs be in?"])
def test_the_screen_passes_an_ordinary_question(words):
    assert lr.screen_text(words) == ""


def test_a_decision_at_the_cap_may_have_been_cut():
    assert lr.screen_decision("x " * 500, 1000) == "unreadable"


# --- every path ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
async def test_the_opener_never_routes_it(world, monkeypatch, case):
    _make(world, monkeypatch, case)
    assert not world.d._lead_route_open("s-card", _card(world))
    assert not world.d._lead_routes and not world.with_who()
    assert not world.run_pass() and not world.queued


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["coordinator", "routed", "chief"])
@pytest.mark.parametrize("case", CASES)
async def test_no_act_answers_it(world, monkeypatch, case, who):
    """The Chief Agent has no press at all; a Lead's is read as it fires."""
    _make(world, monkeypatch, case)
    acts = _hand(world, monkeypatch, who)
    sid = "bob" if who == "chief" else "lead-main"
    for action in ("answer", "message"):
        ok, detail = await _press(world, sid, action)
        assert not ok, action
        if who != "chief":
            assert detail.startswith(lr.refusal_words((WHY.get(case, "unmarked")
                                              if (case, action) != ("plain_stop", "message")
                                              else "asked_earlier")))
    assert all(mock.await_count == 0 for mock in acts.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["coordinator", "routed"])
async def test_a_routine_question_is_the_leads_to_answer(
        world, monkeypatch, who):
    world.park()
    acts = _hand(world, monkeypatch, who)
    ok, detail = await _press(world, "lead-main", "answer")
    assert ok, detail
    assert acts["answer_card_decision"].await_args.args == (
        "c1", "yes", "Which colour?")


@pytest.mark.asyncio
async def test_a_message_reaches_only_a_working_agent(world, monkeypatch):
    acts = _hand(world, monkeypatch, "coordinator")
    state = world.d._session_states["s-card"]
    for stopped in ("idle", "waiting", "confused", "error"):
        state["state"] = stopped
        world.says("## Work done\n\nBuilt it.")
        assert not (await _press(world, "lead-main", "message"))[0]
        # Not even with a routine question parked: a typed line could be
        # taken to answer whatever the agent closed on since.
        _make(world, monkeypatch, "routine")
        state["state"] = stopped
        assert not (await _press(world, "lead-main", "message"))[0]
        _make(world, monkeypatch, "plain_stop")
    state["state"] = "working"
    ok, detail = await _press(world, "lead-main", "message")
    assert ok, detail
    assert acts["message_card"].await_count == 1


@pytest.mark.asyncio
async def test_a_mark_never_answers_a_newer_question(world, monkeypatch):
    world.park()
    acts = _hand(world, monkeypatch, "routed")
    for case in ("dialog", "permission"):
        _make(world, monkeypatch, case)
        for action in ("answer", "message"):
            assert not (await _press(world, "lead-main", action))[0]
    assert all(mock.await_count == 0 for mock in acts.values())


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [c for c in CASES if c != "plain_stop"])
async def test_no_line_asks_anyone_once_it_is_the_persons(
        world, monkeypatch, case):
    """The hand-over, a time-out and the Chief Agent's line each re-read it."""
    for moment in ("hand", "timeout", "line"):
        d = world.d
        d._lead_routes.clear()
        world.queued.clear()
        d._active_notifications.clear()
        d._pending_questions.pop("s-card", None)
        d.__dict__.pop("_lead_route_rounds", None)
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
        monkeypatch.setattr(d, "_session_provider", lambda sid: "claude")
        assert world.stop()
        if moment != "hand":
            world.run_pass()
            world.queued.clear()
        if moment == "line":
            d._lead_route_to_chief(world.route(), "no_action")
        _make(world, monkeypatch, case)
        if _card(world)["decision_question"] != world.route().ask:
            world.route().ask = _card(world)["decision_question"]
        later = time.time() + (chief.LEAD_ANSWER_SECONDS + 1
                               if moment == "timeout" else 0)
        lines = world.run_pass(later)
        assert world.route().stage == lr.STAGE_PERSON, moment
        assert not lines and not world.queued, moment


@pytest.mark.asyncio
@pytest.mark.parametrize("case", [c for c in CASES
                                  if c not in ("plain_stop", "dialog")])
async def test_a_coordinator_is_never_handed_it(world, monkeypatch, case):
    d = world.d
    _make(world, monkeypatch, case)
    d._chief_state().setdefault("coordinating", {})["c1"] = {
        "tab": "main", "label": "Bravo", "at": time.time()}
    lines, routed = d._coordination_pass(
        d._chief_state(), {"s-card": ("agent", "p", SAFE)},
        time.time(), "bob")
    assert not world.queued and not routed
    assert not any("\u21e2" in line for line in lines)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES)
async def test_passing_it_on_gives_no_right_to_answer(world, monkeypatch, case):
    """The Chief Agent's own hand-off of the card is still checked."""
    d = world.d
    _make(world, monkeypatch, case)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, _ = await d._delegate_send(
        "bob", "lead-main", "mission", "Answer card c1", "Bravo",
        kind="answer", cards=["c1"])
    assert ok
    acts = {name: AsyncMock(return_value=(True, "ok")) for name in ACTS}
    for name, mock in acts.items():
        monkeypatch.setattr(d, name, mock)
    for action in ("answer", "message"):
        assert not (await _press(world, "lead-main", action))[0]
    assert all(mock.await_count == 0 for mock in acts.values())


@pytest.mark.asyncio
async def test_a_restart_raises_it_and_the_mark_still_decides(
        world, monkeypatch):
    """The route record is memory only; the row's `with_who` is saved."""
    d = world.d
    _make(world, monkeypatch, "unmarked")
    d._session_states["s-card"].update(state="idle", with_who="Bravo")
    world.tick()
    assert world.card() is not None and not d._lead_routes
    acts = _hand(world, monkeypatch, "coordinator")
    assert not (await _press(world, "lead-main", "answer"))[0]
    assert acts["answer_card_decision"].await_count == 0


# --- an unmarked and a half-marked pop-up --------------------------------------

POPUPS = {"unmarked_popup": [""], "half_marked_popup": ["Routine", "Fonts"]}


def _popup(world, headers):
    d = world.d
    raw = [{"text": "Which colour?", "header": header, "id": "tu1",
            "options": ["red", "blue"]} for header in headers]
    msg = {"questions": raw}
    d._pending_questions["s-card"] = d._clamped_reading(msg)
    d._questions["s-card"] = dict(d._pending_questions["s-card"])
    d._lead_route_dialog("s-card", msg)
    d._session_states["s-card"]["state"] = "waiting"


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["coordinator", "routed"])
@pytest.mark.parametrize("case", sorted(POPUPS))
async def test_no_lead_picks_in_a_popup_that_is_the_persons(
        world, monkeypatch, case, who):
    _popup(world, POPUPS[case])
    assert not world.d._lead_routes and not world.with_who()
    acts = _hand(world, monkeypatch, who)
    ok, detail, _ = await world.d.handoff_action(
        "lead-main", "pick", {"card_id": "c1", "picks": [1]})
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert acts["answer_questions"].await_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(POPUPS))
async def test_no_clock_coordination_or_restart_hands_a_popup_on(
        world, monkeypatch, case):
    d = world.d
    _popup(world, POPUPS[case])
    d._chief_state().setdefault("coordinating", {})["c1"] = {
        "tab": "main", "label": "Bravo", "at": time.time()}
    lines = world.run_pass(time.time() + 3600)
    lines += d._coordination_pass(
        d._chief_state(), {"s-card": ("agent", "p", SAFE)},
        time.time(), "bob")[0]
    world.tick(time.time() + 3600)
    assert not world.queued and not any("\u21e2" in line for line in lines)
    d._session_states["s-card"]["with_who"] = "Bravo"
    world.tick()
    assert world.card() is not None and not d._lead_routes


# --- a finished report that ends on a question --------------------------------

REPORT = ("## Work done\n\n**Changed:** the button.\n\n"
          "Shall I also tidy the list?")


def _report(world):
    """The card agent has finished, and its report asks something."""
    world.says(REPORT)
    world.d._session_states["s-card"]["state"] = "idle"


@pytest.mark.asyncio
async def test_a_finished_report_with_a_question_is_red_at_once(world):
    world.says(REPORT)
    assert not world.end_turn()
    assert world.card() is not None
    assert not world.d._lead_routes and not world.with_who()


@pytest.mark.asyncio
@pytest.mark.parametrize("who", ["coordinator", "routed"])
async def test_no_lead_acts_on_a_finished_report_with_a_question(
        world, monkeypatch, who):
    _report(world)
    acts = _hand(world, monkeypatch, who)
    ok, detail = await _press(world, "lead-main", "message")
    assert not ok and detail.startswith(lr.refusal_words("question_open"))
    assert not (await _press(world, "lead-main", "answer"))[0]
    ok, _, _ = await world.d.handoff_action(
        "lead-main", "pick", {"card_id": "c1", "picks": [1]})
    assert not ok
    assert all(mock.await_count == 0 for mock in acts.values())


@pytest.mark.asyncio
async def test_a_finished_report_with_a_question_is_never_handed_on(world):
    d = world.d
    world.says(REPORT)
    assert not world.end_turn()
    d._chief_state().setdefault("coordinating", {})["c1"] = {
        "tab": "main", "label": "Bravo", "at": time.time()}
    lines = world.run_pass(time.time() + 3600)
    lines += d._coordination_pass(
        d._chief_state(), {"s-card": ("agent", "p", SAFE)},
        time.time() + 3600, "bob")[0]
    world.tick(time.time() + 3600)
    assert not world.queued and not any("\u21e2" in line for line in lines)
    assert not d._lead_routes and world.card() is not None


@pytest.mark.asyncio
async def test_that_report_after_a_routed_question_is_the_persons(world):
    assert world.park()
    world.says(REPORT)
    assert not world.end_turn()
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card() is not None and not world.with_who()


# --- a restart, every kind -----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case",
                         [*CASES, "finished_report", *sorted(POPUPS)])
async def test_a_restart_raises_every_kind_and_gives_no_lead_a_press(
        world, monkeypatch, case):
    d = world.d
    if case in POPUPS:
        _popup(world, POPUPS[case])
    elif case == "finished_report":
        _report(world)
    else:
        _make(world, monkeypatch, case)
        d._session_states["s-card"]["state"] = "idle"
    # What a restart keeps: the row's saved word, and no route record.
    d._lead_routes.clear()
    d._session_states["s-card"]["with_who"] = "Bravo"
    world.tick()
    assert world.card() is not None
    assert not d._lead_routes and not world.with_who()
    acts = _hand(world, monkeypatch, "coordinator")
    for action in ("answer", "message"):
        assert not (await _press(world, "lead-main", action))[0]
    ok, _, _ = await d.handoff_action(
        "lead-main", "pick", {"card_id": "c1", "picks": [1]})
    assert not ok
    assert all(mock.await_count == 0 for mock in acts.values())
