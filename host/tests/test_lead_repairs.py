"""Holes a review found in what a Lead may do to a card agent: each test was
red before its fix (`docs/chief-agent.md`, *A card's question goes to its Lead
first*)."""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import channel_server, chief
from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import daemon_lead_route, dispatch, session_io, session_stats
from dark_army_daemon import lead_route as lr, steering
from dark_army_daemon.api_server import ApiServer
from dark_army_daemon.daemon_lead_route import PERSONS_ONLY_REFUSAL
from tests.test_lead_route_daemon import ASK_WORDS, World
from tests.test_lead_route_daemon import _popup as _routed_popup
from tests.test_lead_words import Words
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

ROOT = Path(__file__).resolve().parents[2]
COLOUR = "Which colour should the button be?"
RISKY = "Delete the old customer table?"


@pytest.fixture
def words(daemon, monkeypatch):
    d, _ = daemon
    return Words(d, monkeypatch)


@pytest.fixture
def world(daemon, monkeypatch):
    d, _ = daemon
    return World(d, monkeypatch)


def _prompt(d, sid="s-card"):
    d._step_dismiss(sid, daemon_mod._HookStep(
        hook="UserPromptSubmit", agent_id="", tool_name="", parked=False,
        quiet=False, subagent_type="", now=time.time(), now_mono=0.0))


def _popup(w, texts):
    w.stopped()
    w.dialog(questions=[{"text": t, "header": "", "options": ["a", "b"],
                         "id": "tu1"} for t in texts])
    w.state["state"] = "waiting"


def _to_person(world):
    world.stop()
    world.run_pass()
    world.lead_reports(ASK_WORDS)
    return world.queue_items()[0]


# --- B1: one quote never answers a second question ----------------------------


@pytest.mark.asyncio
async def test_b1_a_quote_about_one_question_never_picks_in_the_others(
        words, monkeypatch):
    _popup(words, [COLOUR, RISKY])
    pick = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(words.d, "answer_questions", pick)
    ok, detail = await words.press(
        "pick", picks=[1, 1], persons_word="Blue please", question=COLOUR)
    assert not ok and detail == PERSONS_ONLY_REFUSAL
    assert pick.await_count == 0
    ok, detail = await words.press(
        "pick", picks=[1, 1], persons_word="Blue, and yes delete it",
        question=f"{COLOUR} {RISKY}")
    assert ok, detail


# --- B2: no control character reaches a terminal ------------------------------


@pytest.mark.asyncio
async def test_b2_a_quote_with_a_control_character_is_never_typed(words):
    words.stopped(f"## Work done\n\nBuilt it. {COLOUR}")
    ok, _ = await words.press(
        "message", text="Do it", persons_word="Blue\x1b\rrm -rf x",
        question=COLOUR)
    assert not ok
    assert not words.typed


@pytest.mark.asyncio
async def test_b2_a_pick_with_such_a_quote_is_refused(words, monkeypatch):
    _popup(words, [COLOUR])
    pick = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(words.d, "answer_questions", pick)
    ok, _ = await words.press(
        "pick", picks=[1], persons_word="Blue\rmore", question=COLOUR)
    assert not ok and pick.await_count == 0


# --- B3: a routed item's answer never widens the Lead's hand-over -------------


@pytest.mark.asyncio
async def test_b3_answering_a_person_only_item_keeps_the_one_card_scope(
        world, monkeypatch):
    d = world.d
    item = _to_person(world)
    monkeypatch.setattr(d, "_lead_route_person_only", lambda r: "unmarked")
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await d._queue_answer_item(item, 1, "", "panel")
    assert ok, detail
    assert d._chief_state()["delegations"]["lead-main"]["route"] == "c1"
    assert d._handoff_scope("lead-main") == "c1"
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card() is not None


# --- W1: a red row raised for something else stays ----------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("to", ["lead", "chief"])
async def test_w1_an_item_answer_keeps_a_red_row_raised_for_something_else(
        world, monkeypatch, to):
    d = world.d
    item = _to_person(world)
    d._session_states["s-card"]["asked_since"] = True
    if to == "chief":
        item["source"] = "chief"
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await d._queue_answer_item(item, 1, "", "panel")
    assert ok, detail
    assert world.card() is not None and not world.with_who()
    assert world.route().stage == lr.STAGE_PERSON


# --- W2: a Lead's answer is never presented as the person's -------------------


def test_w2_the_stored_answer_is_not_headed_as_the_persons():
    block = dispatch.decision_block({
        "decision_question": COLOUR,
        "decision_answer": "Answer from Bravo, not from the person: blue"})
    assert "person answered" not in block


@pytest.mark.asyncio
async def test_w2_a_leads_answer_is_not_pushed_as_the_user(words, monkeypatch):
    kinds = []

    async def push(sid, content, meta):
        kinds.append((sid, meta.get("kind")))
        return True

    monkeypatch.setattr(words.d, "push_channel_event", push)
    monkeypatch.setattr(words.d, "_channel_for_session",
                        lambda sid: {"port": 1})
    words.park()
    words.state["state"] = "idle"
    ok, detail = await words.press("answer", text="blue")
    assert ok, detail
    assert ("s-card", "user") not in kinds and ("s-card", "fleet") in kinds


# --- W3: Dark Army's own lines are not the person's turn ----------------------


@pytest.mark.asyncio
async def test_w3_a_leads_queued_line_submitted_late_keeps_the_question_open(
        words):
    ok, detail = await words.send("The check is in the second folder.")
    assert ok, detail
    words.d._lead_acts.clear()                  # the hook came after a minute
    words.state["open_ask"] = True
    _prompt(words.d)
    assert words.state["open_ask"] is True and words.state["turn_by"] == "own"
    _prompt(words.d)                            # the person's own, next
    assert words.state["turn_by"] == "person"
    assert words.state["open_ask"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("line", ["goal", "limit"])
async def test_w3_dark_armys_typed_line_keeps_the_question_open(
        words, monkeypatch, line):
    d = words.d
    words.state.update(state="idle", open_ask=True)
    if line == "goal":
        ok, detail = await d._goal_wake_now("s-card", "Carry on.")
        assert ok, detail
    else:
        d._active_notifications["s-card"] = {
            "hook": "StopFailure", "error_kind": "rate_limit"}
        ok, detail = await d._limit_resume_now("s-card", 4242)
        assert ok, detail
    _prompt(d)
    assert words.state["open_ask"] is True and words.state["turn_by"] == "own"


# --- W4: words refused after they were written are not left on the line -------


def _refused_before_enter(words, monkeypatch, then):
    keys = []

    async def send_text(pid, tty, text, newline=True, *, still_clear=None):
        keys.append((text, newline))
        if still_clear is None:
            return {"sent": True}
        then()
        assert not still_clear()
        return {"sent": False, "typedNotSent": True}

    told = []

    async def push(sid, content, meta):
        told.append(content)
        return True

    monkeypatch.setattr(session_io, "send_text", send_text)
    monkeypatch.setattr(words.d, "push_channel_event", push)
    return keys, told


@pytest.mark.asyncio
async def test_w4_the_input_line_is_cleared_when_that_is_safe(
        words, monkeypatch):
    keys, told = _refused_before_enter(
        words, monkeypatch,
        lambda: words.state.update(turn_no=9, state="idle"))
    ok, _ = await words.send()
    assert not ok
    assert keys[-1] == (daemon_mod.INPUT_LINE_CLEAR, False)
    assert "not typed" in told[-1]


@pytest.mark.asyncio
async def test_w4_over_a_dialog_it_says_typed_but_not_sent(words, monkeypatch):
    keys, told = _refused_before_enter(
        words, monkeypatch,
        lambda: words.d._pending_questions.update(
            {"s-card": {"id": "x", "text": "?"}}))
    ok, _ = await words.send()
    assert not ok
    assert len(keys) == 1
    assert "typed but not sent" in told[-1]
    assert any("typed but not sent" in note for _, note in words.notes)


# --- audit 1: an errored agent never reads quiet ------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("error", ["rate_limit", "server_error"])
async def test_a1_a_stop_failure_takes_the_quiet_route_to_the_person(
        world, error):
    d = world.d
    world.stop()
    await d._handle_message({
        "event": "add", "hook": "StopFailure", "session_id": "s-card",
        "message": "Limit reached", "error_kind": error})
    assert world.route().stage == lr.STAGE_PERSON
    assert not world.with_who() and world.card() is not None
    world.run_pass(time.time() + 3600)
    assert not world.with_who()


@pytest.mark.asyncio
async def test_a1_no_climb_or_hand_over_quietens_an_errored_row(world):
    d = world.d
    world.stop()
    d._session_states["s-card"]["state"] = "error"
    d._lead_route_to_chief(world.route(), "timeout")
    assert world.route().stage == lr.STAGE_PERSON and not world.with_who()


# --- audit 2: after the person types, the question is his ---------------------


@pytest.mark.asyncio
async def test_a2_a_persons_turn_moves_the_route_and_refuses_the_lead(
        words, monkeypatch):
    d = words.d
    words.stop()
    _prompt(d)
    assert words.route().stage == lr.STAGE_PERSON and not words.with_who()
    words.state["state"] = "idle"
    d._active_notifications.pop("s-card", None)
    ok, detail = await words.press("answer", text="blue")
    assert not ok and detail == PERSONS_ONLY_REFUSAL


@pytest.mark.asyncio
async def test_a2_a_coordinator_is_not_handed_it_after_a_persons_turn(world):
    d = world.d
    world.park()
    d._lead_routes.clear()
    d._session_states["s-card"].update(state="idle", turn_by="person")
    d._chief_state().setdefault("coordinating", {})["c1"] = {
        "tab": "main", "label": "Bravo", "at": time.time()}
    lines, routed = d._coordination_pass(
        d._chief_state(), {"s-card": ("agent", "p", COLOUR)},
        time.time(), "bob")
    assert not world.queued and not routed


# --- audit 3: the spent-budget question can route -----------------------------


def test_a3_the_spent_budget_question_passes_the_screen():
    text = (ROOT / ".claude/skills/buildidea/references/implement-questions.md"
            ).read_text(encoding="utf-8")
    section = text.split("## The spent-budget question")[1].split("\n## ")[0]
    quoted = re.findall(r"`ask: ([^`]+)`|`option: ([^`]+)`", section)
    said = [" ".join((a or b).split()) for a, b in quoted]
    assert len(said) == 4
    for words_ in said:
        assert lr.screen_text(words_) == "", words_


def test_a3_the_queue_stop_question_passes_the_screen():
    text = (ROOT / ".claude/skills/buildidea/references/implement-questions.md"
            ).read_text(encoding="utf-8")
    section = text.split("## When the queue stops a card")[1].split("\n## ")[0]
    quoted = re.findall(r"`ask: ([^`]+)`|`option: ([^`]+)`", section)
    said = [" ".join((a or b).split()) for a, b in quoted]
    assert len(said) == 4
    for words_ in said:
        assert lr.screen_text(words_) == "", words_


# --- audit 4: the reply box is the person's turn ------------------------------


@pytest.mark.asyncio
async def test_a4_a_reply_from_dark_armys_box_is_the_persons_turn(
        world, monkeypatch):
    d = world.d
    world.stop()
    state = d._session_states["s-card"]
    state.update(open_ask=True, asked_since=True)
    before = int(state.get("turn_no") or 0)
    d._lead_acts["s-card"] = time.time()
    monkeypatch.setattr(d, "_reply_to_session_now",
                        AsyncMock(return_value=(True, "")))
    status, _, _ = await ApiServer(d, port=0)._reply("s-card", "Blue")
    assert status == 200
    assert state["open_ask"] is False and state["asked_since"] is False
    assert state["turn_by"] == "person" and state["turn_no"] == before + 1
    assert world.route().stage == lr.STAGE_PERSON


@pytest.mark.asyncio
async def test_a4_a_reply_sent_again_is_the_persons_turn(world, monkeypatch):
    d = world.d
    world.stop()
    state = d._session_states["s-card"]
    state.update(open_ask=True, asked_since=True)
    say = AsyncMock(return_value=(False, "not now"))
    monkeypatch.setattr(d, "_reply_to_session_now", say)
    status, _, _ = await ApiServer(d, port=0)._reply("s-card", "Blue")
    assert status == 409 and state["open_ask"] is True
    assert world.route().stage == lr.STAGE_LEAD
    (record,) = d._steer_undelivered["s-card"]
    say.return_value = (True, "")
    d._lead_acts["s-card"] = time.time()
    d._lead_own_typed("s-card")
    ok, detail = await d.resend_waiting_message("s-card", record.handle)
    assert ok, detail
    assert state["open_ask"] is False and state["turn_by"] == "person"
    assert world.route().stage == lr.STAGE_PERSON
    _prompt(d)
    assert state["turn_by"] == "person"


@pytest.mark.asyncio
async def test_a4_a_reply_cancelled_while_it_waited_answers_nothing(
        world, monkeypatch):
    d = world.d
    world.stop()
    state = d._session_states["s-card"]
    state.update(open_ask=True, asked_since=True)
    say = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "_reply_to_session_now", say)
    monkeypatch.setattr(steering, "STEER_REPLY_WAIT_SECONDS", 0.01)
    gate = asyncio.Event()

    async def hold():
        await gate.wait()
        return True, ""

    first = asyncio.ensure_future(
        d._steer("reply", "s-card", {"text": "x"}, work=hold))
    await asyncio.sleep(0)
    status, _, _ = await ApiServer(d, port=0)._reply("s-card", "Blue")
    assert status == 200                       # still waiting its turn
    lanes = d._steering_lanes()
    key = d._steer_lane_key("s-card")
    (handle,) = [v.handle for v in lanes.views(key) if v.can_cancel]
    assert (await d.cancel_waiting_message("s-card", handle))[0]
    gate.set()
    await first
    assert say.await_count == 0
    assert state["open_ask"] is True and state["asked_since"] is True
    assert world.route().stage == lr.STAGE_LEAD


@pytest.mark.asyncio
async def test_a4_dark_armys_own_reply_is_not(world, monkeypatch):
    d = world.d
    state = d._session_states["s-card"]
    state.update(open_ask=True)
    monkeypatch.setattr(d, "_steer", AsyncMock(return_value=(True, "")))
    await d.reply_to_session("s-card", "A line of Dark Army's")
    assert state["open_ask"] is True


# --- audit 5: a dismissed question is not filed again -------------------------


@pytest.mark.asyncio
async def test_a5_a_dismissed_routed_question_is_not_refiled(world):
    d = world.d
    item = _to_person(world)
    ok, _ = d.chief_ask_dismiss(item["id"])
    assert ok
    d._queue_cards_sweep(d._chief_state(), time.time())
    assert not world.queue_items()


# --- repair 4: a routed pop-up answered in the queue ---------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["lead_block", "chief_files"])
async def test_r1_a_popups_item_answered_takes_its_red_row_down(
        world, monkeypatch, how):
    d = world.d
    await _routed_popup(world)
    world.run_pass()
    if how == "lead_block":
        world.lead_reports(ASK_WORDS)
    else:
        world.run_pass(time.time() + 601)
        monkeypatch.setattr(d, "_queue_board_card",
                            lambda cid: d._board_state["cards"][0])
        ok, _ = d.chief_queue_file("bob", "Which colour?", ["red", "blue"],
                                   card_id="c1")
        assert ok
    assert world.route().stage == lr.STAGE_PERSON and world.card() is not None
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await d._queue_answer_item(
        world.queue_items()[0], 1, "", "panel")
    assert ok, detail
    assert world.card() is None and world.with_who()
    assert world.route().stage in lr.QUIET_STAGES


# --- the person's answer waiting in a Lead's line ------------------------------


async def _waiting_answer(world, monkeypatch):
    """The person answers the item while the Lead is busy: it waits."""
    d = world.d
    item = _to_person(world)
    d._session_states["lead-main"]["state"] = "working"
    monkeypatch.setattr(d, "_delegate_free", lambda *a, **k: False)
    del world.d._delegate_queue            # the real line, not World's stub
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    ok, detail = await d._queue_answer_item(item, 1, "", "panel")
    assert ok, detail
    assert _answers(d)


def _answers(d):
    return [e for line in d._chief_state().get("queued", {}).values()
            for e in line if e.get("kind") == "answer"]


@pytest.mark.asyncio
@pytest.mark.parametrize("to", ["chief", "person"])
async def test_r2_a_climb_never_withdraws_the_persons_answer(
        world, monkeypatch, to):
    d = world.d
    await _waiting_answer(world, monkeypatch)
    route = world.route()
    assert route.stage == lr.STAGE_LEAD
    if to == "chief":
        d._lead_route_to_chief(route, "timeout")
    else:
        d._lead_route_to_person(route, "backstop")
    assert _answers(d)


@pytest.mark.asyncio
async def test_r3_a_restart_keeps_the_waiting_answers_words(
        world, monkeypatch):
    d = world.d
    await _waiting_answer(world, monkeypatch)
    await d._chief_saves_done()
    words = chief.held_excerpt(_answers(d)[0]["text"], 1000)
    for _ in range(2):                        # and a second restart
        d._chief_state()["held_notes"] = []
        d._chief_load_lines()
        assert not _answers(d)
        notes = d._chief_state()["held_notes"]
        assert any("not delivered" in n and words in n for n in notes)
        d._chief_save_lines()
        await d._chief_saves_done()


# --- the own-line stamp lapses after a stop ------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("later, who", [(5, "own"), (1200, "person")])
async def test_r4_the_stamp_lapses_soon_after_the_turn_stops(
        words, monkeypatch, later, who):
    d = words.d
    ok, detail = await words.send("The check is in the second folder.")
    assert ok, detail
    d._lead_note_stop("s-card")               # no prompt hook came
    d._lead_acts.clear()
    real = time.time
    monkeypatch.setattr(daemon_lead_route.time, "time", lambda: real() + later)
    _prompt(d)
    assert words.state["turn_by"] == who


# --- dismissing the red row ----------------------------------------------------


@pytest.mark.asyncio
async def test_r5_dismissing_the_red_row_files_no_card_item(world):
    d = world.d
    _to_person(world)
    await d.dismiss_notification("s-card")
    d._queue_cards_sweep(d._chief_state(), time.time())
    assert not world.queue_items()


# --- a long pop-up can still be quoted -----------------------------------------


@pytest.mark.asyncio
async def test_r6_four_long_questions_can_be_answered_by_quote(
        words, monkeypatch):
    texts = [f"Question {i}: " + "which colour should this part be " * 17 + "?"
             for i in range(4)]
    texts = [t[:session_stats.MAX_QUESTION_CHARS] for t in texts]
    _popup(words, texts)
    pick = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(words.d, "answer_questions", pick)
    quoted = " ".join(texts)
    assert len(quoted) > 1500
    ok, detail = await words.press(
        "pick", picks=[1, 1, 1, 1], persons_word="All blue", question=quoted)
    assert ok, detail
    cap = channel_server.HANDOFF_TOOL["inputSchema"]["properties"][
        "question"]["maxLength"]
    assert cap == lr.MAX_QUOTED_CHARS >= 4 * session_stats.MAX_QUESTION_CHARS + 3


# --- the person's words from the card are the person's turn --------------------


@pytest.mark.asyncio
async def test_a_card_message_just_after_a_leads_is_the_persons_turn(words):
    ok, detail = await words.send("The check is in the second folder.")
    assert ok, detail
    ok, detail = await words.d.message_card("c1", "Make it blue instead.")
    assert ok, detail
    assert words.state["turn_by"] == "person"
    _prompt(words.d)
    assert words.state["turn_by"] == "person"


@pytest.mark.asyncio
async def test_the_persons_answer_just_after_a_leads_word_is_their_turn(
        words, monkeypatch):
    monkeypatch.setattr(words.d, "push_channel_event",
                        AsyncMock(return_value=True))
    monkeypatch.setattr(words.d, "_channel_for_session",
                        lambda sid: {"port": 1})
    words.park()
    words.d._lead_acts["s-card"] = time.time()
    words.d._lead_own_typed("s-card")
    ok, detail = await words.d.answer_card_decision("c1", "Blue", COLOUR)
    assert ok, detail
    assert words.state["turn_by"] == "person"
    _prompt(words.d)
    assert words.state["turn_by"] == "person"


@pytest.mark.asyncio
@pytest.mark.parametrize("data,who", [
    (b"\r", "person"), (b"x", "lead"), (b"\x1b[I", "lead")])
async def test_the_persons_enter_in_a_hosted_terminal_is_their_turn(
        words, monkeypatch, data, who):
    d = words.d
    monkeypatch.setattr(d, "_pty_handle_for", lambda sid: (
        "h-card" if sid == "s-card" else None))
    d._lead_acts["s-card"] = d._lead_acts["other"] = time.time()
    d.note_person_typed(handle="h-card", data=data)
    _prompt(d)
    assert words.state["turn_by"] == who
    assert "other" in d._lead_acts
