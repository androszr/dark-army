"""A card agent's parked routine question goes to its Lead first, then the
Chief Agent, then the person: each path end to end with stubs. Every other
question is the person's."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import board_queue, chief, daemon as daemon_mod
from dark_army_daemon import lead_route as lr
from dark_army_daemon import route_push
from dark_army_daemon.daemon_lead_route import CHIEF_WORD
from tests.test_lead_coordinates_cards import _card, _lead
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

ASK_WORDS = ("Done what I could.\n\n**Question for the Chief Agent:** "
             "Which colour?\n1. red\n2. blue")


class World:
    """A card session on an In progress card, one Lead, one Chief Agent."""

    def __init__(self, d, monkeypatch, cards=None, leads=("lead-main",)):
        self.d = d
        cards = cards or [_card(column="in_progress", session_id="s-card",
                                link_state="live")]
        self.events, self.pushed, _ = _lead(d, monkeypatch, cards)
        d._chief_state()["delegations"].clear()
        self.queued: list = []
        self.sent: list = []
        self.buzzes: list = []
        self.full = False
        self.bob = "bob"
        pool = [{"tab": "main" if i == 0 else f"t{i}", "session_id": sid,
                 "label": "Bravo" if i == 0 else f"Lead{i}"}
                for i, sid in enumerate(leads)]
        self.pool = pool
        monkeypatch.setattr(d, "_delegate_pool",
                            lambda target: [dict(p) for p in self.pool]
                            if target == "mission" else [])
        monkeypatch.setattr(d, "_mission_session_ids",
                            lambda: {p["session_id"] for p in self.pool})
        monkeypatch.setattr(d, "_chief_session_id", lambda: self.bob)
        monkeypatch.setattr(d, "_is_chief_session",
                            lambda sid: sid == "bob")

        def queue(session_id, target, tab, text, label, tied=True, **kw):
            if self.full:
                return False, "full"
            self.queued.append((tab, text, kw))
            return True, "queued"

        monkeypatch.setattr(d, "_delegate_queue", queue)
        monkeypatch.setattr(route_push, "send",
                            lambda daemon, kind: self.buzzes.append(kind)
                            or "sent")
        monkeypatch.setattr(d, "_chief_deliver", AsyncMock(return_value=True))
        monkeypatch.setattr(d, "_publish_board", AsyncMock())
        monkeypatch.setattr(d, "_wake_surfaces", AsyncMock())
        monkeypatch.setattr(d, "_persist_sessions", lambda: None)
        d._schedule_notification_sound = lambda: None
        d.__dict__["_chief_wake"] = asyncio.Event()
        for sid in ["s-card", *leads]:
            d._session_states[sid] = {
                "state": "idle" if sid != "s-card" else "working",
                "last_event": time.time() - 100,
                "last_event_monotonic": time.monotonic() - 100,
                "prompted": True, "subagents": set()}
        d._session_states["s-card"]["turn_by"] = "launch"
        handle, self.transcript = tempfile.mkstemp(suffix=".jsonl")
        os.close(handle)
        d._session_states["s-card"]["transcript_path"] = self.transcript
        self.says("I put it on the card and stopped.")
        d._agents_snapshot_cache = {"waiting": [], "running": [], "sleeping": [
            {"session_id": p["session_id"], "last_text": "", "name": p["label"]}
            for p in pool] + [{"session_id": "s-card", "name": "agent",
                               "last_summary": "Which colour?"}]}

    # --- what happens ---

    def says(self, words):
        """The card agent's closing message, as its transcript holds it."""
        record = {"type": "assistant", "message": {
            "content": [{"type": "text", "text": words}]}}
        with open(self.transcript, "w") as handle:
            handle.write(json.dumps(record) + "\n")

    def park(self, ask="Which colour?", mark=True, cid="c1", sid="s-card"):
        """The agent parks `ask` on its card, marked routine unless told not."""
        card = next(c for c in self.d._board_state["cards"] if c["id"] == cid)
        card.update(decision_question=ask, decision_answer="",
                    decision_session_id=sid,
                    decision_mark=(board_queue.routine_stamp(ask)
                                   if mark else ""))
        return self.d._lead_route_open(sid, card)

    def end_turn(self):
        msg = {"event": "add", "hook": "Stop", "session_id": "s-card",
               "message": "Waiting for input"}
        self.d._session_states["s-card"]["state"] = "idle"
        quiet = self.d._lead_route_stop("s-card", msg)
        if not quiet:
            self.d._raise_card("s-card", msg)
        return quiet

    def stop(self, **kw):
        """Park and end the turn: True when nothing was raised."""
        opened = self.park(**kw)
        self.end_turn()
        return opened

    def dialog(self, header="", qid="tu1", questions=None):
        """A pop-up as the hook reports it: routed before the row turns
        `waiting`."""
        raw = questions or [{"text": "Which colour?", "header": header,
                             "options": ["red", "blue"], "id": qid}]
        msg = {"questions": raw}
        self.d._pending_questions["s-card"] = self.d._clamped_reading(msg)
        self.d._lead_route_dialog("s-card", msg)
        self.d._session_states["s-card"]["state"] = "waiting"

    def run_pass(self, now=None):
        return self.d._lead_route_pass(self.d._chief_state(),
                                       now or time.time(), self.bob)

    def tick(self, now=None):
        self.d._lead_route_tick(now or time.time())

    def route(self, cid="c1"):
        return self.d._lead_routes.get(cid)

    def card(self):
        return self.d._active_notifications.get("s-card")

    def with_who(self):
        return self.d._session_states["s-card"].get("with_who")

    def names(self, event):
        return [p for e, p in self.events if e == event]

    def lead_reports(self, words, sid="lead-main", **extra):
        state = self.d._chief_state()
        state["delegations"][sid] = {
            "target": "mission", "at": time.time(), "seen_working": True,
            "before": "", "label": "Bravo", "route": "c1", "kind": "milestone",
            **extra}
        for row in self.d._agents_snapshot_cache["sleeping"]:
            if row["session_id"] == sid:
                row["last_text"] = words
        return self.d._chief_answers(state, time.time())

    def queue_items(self):
        return self.d._chief_state().get("open_asks") or []


@pytest.fixture
def world(daemon, monkeypatch):
    d, _ = daemon
    return World(d, monkeypatch)


def _run(fn):
    async def go():
        fn()
        await asyncio.sleep(0)
    asyncio.run(go())


# --- opening -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stop_opens_a_quiet_route_with_the_lead(world):
    assert world.stop()
    assert world.card() is None
    assert world.with_who() == "Bravo"
    assert world.route().stage == lr.STAGE_LEAD
    assert not world.d._pending_sound_sessions
    assert world.names("lead_route_opened")


@pytest.mark.asyncio
async def test_the_pass_types_the_question_to_the_lead_and_never_clears(
        world, monkeypatch):
    wrap = AsyncMock()
    monkeypatch.setattr(world.d, "wrap_up_session", wrap, raising=False)
    world.stop()
    world.run_pass()
    assert world.queued[0][0] == "main"
    assert world.queued[0][2]["route"] == "c1"
    assert "c1" in world.queued[0][1]
    assert world.route().handed_at
    wrap.assert_not_called()


@pytest.mark.asyncio
async def test_a_coordinating_lead_is_asked_first(daemon, monkeypatch):
    d, _ = daemon
    world = World(d, monkeypatch, leads=("lead-main", "lead-two"))
    d._chief_state().setdefault("coordinating", {})["c1"] = {
        "tab": "t1", "label": "Lead1", "at": time.time()}
    world.stop()
    assert world.route().tab == "t1"
    assert world.names("lead_route_opened")[0]["pick"] == "coordinator"


@pytest.mark.asyncio
async def test_the_shortest_line_when_no_lead_is_free(daemon, monkeypatch):
    d, _ = daemon
    world = World(d, monkeypatch, leads=("lead-main", "lead-two"))
    for sid in ("lead-main", "lead-two"):
        d._session_states[sid]["state"] = "working"
    d._chief_state().setdefault("queued", {})["main"] = [{"text": "x"}]
    world.stop()
    assert world.route().tab == "t1"
    assert world.names("lead_route_opened")[0]["pick"] == "line"


# --- settled by the Lead -----------------------------------------------------


@pytest.mark.asyncio
async def test_settled_by_the_lead_calls_nobody(world):
    assert world.stop()
    world.run_pass()
    world.route().acted_at = time.time()
    world.d._lead_route_answered_decision("c1")
    assert world.route() is None
    assert world.card() is None and not world.buzzes
    assert not world.with_who()
    assert world.names("lead_route_closed")[0]["outcome"] == "answered"


@pytest.mark.asyncio
async def test_a_dialog_is_the_persons_even_with_a_question_on_its_way(world):
    assert world.stop()
    world.dialog()
    assert world.route().stage == lr.STAGE_PERSON
    assert not world.with_who() and world.card()["climbed"] is True


@pytest.mark.asyncio
async def test_a_plain_stop_is_the_persons(world):
    assert not world.end_turn()
    assert world.route() is None and world.card() is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("closing", [
    "Shall I delete the old table?", "Also, which name do you want?", ""])
async def test_a_turn_that_closes_on_something_else_is_the_persons(
        world, closing):
    assert world.park()
    world.says(closing)
    assert not world.end_turn()
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card()["climbed"] is True


# --- the climbs ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_leads_block_reaches_the_person_with_one_buzz(world):
    world.stop()
    world.run_pass()
    world.lead_reports(ASK_WORDS)
    assert world.route().stage == lr.STAGE_PERSON
    assert len(world.queue_items()) == 1
    assert world.queue_items()[0]["card_id"] == "c1"
    assert world.card()["climbed"] is True
    assert not world.with_who()
    assert not world.buzzes
    assert len(world.d._pending_sound_sessions) == 1


@pytest.mark.asyncio
async def test_one_buzz_the_idle_notification_adds_nothing(world):
    world.stop()
    world.run_pass()
    world.lead_reports(ASK_WORDS)
    before = dict(world.card())
    world.d._raise_card("s-card", {"event": "add", "hook": "Notification",
                                   "session_id": "s-card",
                                   "message": "Waiting for input"})
    assert world.card()["climbed"] is True
    assert len(world.queue_items()) == 1
    assert before["climbed"] and not world.buzzes


@pytest.mark.asyncio
async def test_one_buzz_the_alert_is_a_question(world):
    from dark_army_daemon import alerts
    assert alerts._kind({}, {"hook": "Stop", "climbed": True},
                        "card") == "question"
    assert alerts._kind({}, {"hook": "Stop"}, "card") == "finished"


@pytest.mark.asyncio
async def test_no_action_sends_it_to_the_chief(world):
    world.stop()
    world.run_pass()
    world.lead_reports("I looked and did nothing.")
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.with_who() == CHIEF_WORD
    assert world.card() is None
    assert world.names("lead_route_climbed")[-1] == {
        "to": "chief", "why": "no_action", "kind": "decision"}


@pytest.mark.asyncio
async def test_a_later_turn_replacing_the_answer_sends_it_up(world):
    world.stop()
    world.run_pass()
    world.d._prompt_submits["lead-main"] = 5
    world.lead_reports("something else", submits=1)
    assert world.route().stage == lr.STAGE_CHIEF


@pytest.mark.asyncio
async def test_the_lead_clock_runs_out(world):
    world.stop()
    world.run_pass()
    world.run_pass(time.time() + chief.LEAD_ANSWER_SECONDS + 1)
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.card() is None


@pytest.mark.asyncio
async def test_no_lead_open_goes_straight_to_the_chief(daemon, monkeypatch):
    d, _ = daemon
    world = World(d, monkeypatch, leads=())
    assert world.stop()
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.with_who() == CHIEF_WORD and world.card() is None


@pytest.mark.asyncio
async def test_a_full_line_goes_to_the_chief(world):
    world.stop()
    world.full = True
    world.run_pass()
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.names("lead_route_climbed")[-1]["why"] == "undelivered"


@pytest.mark.asyncio
async def test_a_closed_tab_goes_to_the_chief(world):
    world.stop()
    world.run_pass()
    world.pool.clear()
    world.run_pass()
    assert world.route().stage == lr.STAGE_CHIEF


@pytest.mark.asyncio
async def test_a_cleared_tab_climbs_instead_of_returning_a_note(world):
    world.stop()
    world.run_pass()
    notes = world.d._chief_state().get("held_notes") or []
    world.d._chief_held_back("mission", "Bravo", "cleared", [
        {"text": "q", "route": "c1", "kind": "milestone"}])
    assert world.route().stage == lr.STAGE_CHIEF
    assert (world.d._chief_state().get("held_notes") or []) == notes
    assert not world.d._chief_state()["lines"]


@pytest.mark.asyncio
async def test_acted_but_unmoved_goes_up(world):
    world.stop()
    world.run_pass()
    world.route().acted_at = time.time() - 61
    world.run_pass()
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.names("lead_route_climbed")[-1]["why"] == "unmoved"


@pytest.mark.asyncio
async def test_the_fifth_question_in_an_hour_opens_at_the_chief(world):
    for _ in range(4):
        world.stop()
        world.d._lead_route_close(world.route(), "answered")
    world.stop()
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.names("lead_route_climbed")[-1]["why"] == "rounds"


@pytest.mark.asyncio
async def test_the_chief_gets_one_line_with_the_card_and_his_choices(world):
    world.stop()
    world.run_pass()
    world.route().acted_at = time.time() - 61
    lines = world.run_pass() + world.run_pass()
    mine = [x for x in lines if str(x).startswith("\u23f3")]
    assert len(mine) == 1
    assert "c1" in mine[0] and "dark_army_queue_ask" in mine[0]
    assert "dark_army_delegate" in mine[0]
    world.bob = "bob2"
    assert [x for x in world.run_pass() if str(x).startswith("\u23f3")]


@pytest.mark.asyncio
async def test_the_chief_files_it_and_it_is_the_persons(world, monkeypatch):
    world.stop()
    world.run_pass()
    world.route().acted_at = time.time() - 61
    world.run_pass()
    monkeypatch.setattr(world.d, "_queue_board_card",
                        lambda cid: world.d._board_state["cards"][0])
    ok, ident = world.d.chief_queue_file("bob", "Which colour?",
                                         ["red", "blue"], card_id="c1")
    assert ok, ident
    assert world.route().stage == lr.STAGE_PERSON
    assert world.route().ask_id == ident
    assert world.card()["climbed"] is True and not world.buzzes


@pytest.mark.asyncio
async def test_the_chiefs_clock_runs_out(world):
    world.stop()
    world.run_pass()
    world.run_pass(time.time() + 601)
    world.run_pass(time.time() + 1300)
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card()["climbed"] is True


@pytest.mark.asyncio
async def test_the_chief_leaving_mid_route_reaches_the_person(world):
    world.stop()
    world.run_pass()
    world.bob = ""
    start = time.time()
    world.tick(start)
    assert world.route().stage == lr.STAGE_LEAD
    world.tick(start + 31)
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card() is not None


# --- backstop and restart ------------------------------------------------------


@pytest.mark.asyncio
async def test_backstop_raises_when_every_pass_fails(world, monkeypatch):
    world.stop()
    monkeypatch.setattr(world.d, "_chief_pass",
                        AsyncMock(side_effect=RuntimeError("no")))
    with pytest.raises(RuntimeError):
        await world.d._chief_pass(time.time())
    world.tick(time.time() + 21)
    assert world.card() is not None
    assert world.names("lead_route_climbed")[-1]["why"] == "backstop"


@pytest.mark.asyncio
async def test_backstop_past_the_clock_of_a_handed_route(world):
    world.stop()
    world.run_pass()
    world.tick(time.time() + 661)
    assert world.card() is not None


@pytest.mark.asyncio
async def test_restart_raises_a_session_that_was_with_somebody(world):
    world.d._session_states["s-card"].update(state="idle", with_who="Bravo")
    world.tick()
    assert world.card() is not None
    assert not world.with_who()
    assert world.names("lead_route_climbed")[-1]["why"] == "restart"


@pytest.mark.asyncio
async def test_restart_leaves_a_working_session_alone(world):
    world.d._session_states["s-card"].update(state="working", with_who="Bravo")
    world.tick()
    assert world.card() is None and not world.with_who()
    assert world.buzzes == []


@pytest.mark.asyncio
async def test_restart_buzzes_a_decision_left_on_a_working_session(world):
    """Nothing is raised over a working row, and no other buzz is coming."""
    world.d._board_state["cards"][0]["decision_due"] = True
    world.d._session_states["s-card"].update(state="working", with_who="Bravo")
    world.tick()
    world.tick()
    assert world.buzzes == ["needs"] and world.card() is None


# --- one ask, both directions ---------------------------------------------------


def _to_person(world):
    world.stop()
    world.run_pass()
    world.lead_reports(ASK_WORDS)
    return world.queue_items()[0]


@pytest.mark.asyncio
async def test_answering_the_item_drops_the_red_card_and_restarts_the_clock(
        world, monkeypatch):
    item = _to_person(world)
    before = world.route().stage_at
    world.queued.clear()
    monkeypatch.setattr(world.d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, detail = await world.d._queue_answer_item(item, 1, "", "panel")
    assert ok, detail
    assert world.route().stage == lr.STAGE_LEAD
    assert world.route().stage_at >= before
    assert world.card() is None and world.with_who() == "Bravo"


@pytest.mark.asyncio
async def test_answering_at_the_row_removes_the_item(world):
    _to_person(world)
    world.d._lead_route_answered_decision("c1")
    assert world.route() is None and not world.queue_items()


@pytest.mark.asyncio
async def test_dismissing_the_item_drops_the_card_too(world):
    item = _to_person(world)
    ok, _ = world.d.chief_ask_dismiss(item["id"])
    assert ok
    assert world.route() is None and world.card() is None


@pytest.mark.asyncio
async def test_dismissing_the_row_removes_the_item(world):
    _to_person(world)
    await world.d.dismiss_notification("s-card")
    assert world.route() is None and not world.queue_items()


@pytest.mark.asyncio
async def test_two_cards_one_lead_keep_both_items(daemon, monkeypatch):
    d, _ = daemon
    cards = [_card(column="in_progress", session_id="s-card",
                   link_state="live"),
             _card("c2", column="in_progress", session_id="s-two",
                   link_state="live")]
    world = World(d, monkeypatch, cards=cards)
    d._session_states["s-two"] = dict(d._session_states["s-card"],
                                      subagents=set())
    world.stop()
    assert world.park(cid="c2", sid="s-two")
    world.run_pass()
    world.lead_reports(ASK_WORDS)
    state = d._chief_state()
    state["delegations"]["lead-main"] = {
        "target": "mission", "at": time.time(), "seen_working": True,
        "before": "", "label": "Bravo", "route": "c2", "kind": "milestone"}
    d._lead_routes["c2"].lead_sid = "lead-main"
    for row in d._agents_snapshot_cache["sleeping"]:
        if row["session_id"] == "lead-main":
            row["last_text"] = ASK_WORDS.replace("Which colour", "Which shape")
    d._chief_answers(state, time.time())
    assert sorted(a["card_id"] for a in world.queue_items()) == ["c1", "c2"]


@pytest.mark.asyncio
async def test_coordinated_decision_reaches_the_queue(world):
    card = world.d._board_state["cards"][0]
    card["decision_question"] = "Which colour?"
    card["decision_session_id"] = "s-card"
    card["decision_mark"] = board_queue.routine_stamp("Which colour?")
    state = world.d._chief_state()
    state.setdefault("coordinating", {})["c1"] = {"tab": "main"}
    now = time.time()
    world.d._queue_cards_sweep(state, now)
    assert not world.queue_items()
    world.d._queue_cards_sweep(state, now + chief.LEAD_ANSWER_SECONDS + 1)
    assert [a["source"] for a in world.queue_items()] == ["card"]


@pytest.mark.asyncio
async def test_an_unmarked_coordinated_decision_queues_at_once(world):
    card = world.d._board_state["cards"][0]
    card["decision_question"] = "Which colour?"
    state = world.d._chief_state()
    state.setdefault("coordinating", {})["c1"] = {"tab": "main"}
    world.d._queue_cards_sweep(state, time.time())
    assert [a["source"] for a in world.queue_items()] == ["card"]


@pytest.mark.asyncio
async def test_a_routed_decision_stays_out_of_the_queue_until_it_climbs(world):
    world.park()
    state = world.d._chief_state()
    world.d._queue_cards_sweep(state, time.time())
    assert not world.queue_items()
    assert "c1" in world.d._lead_quiet_cards
    world.d._lead_route_to_person(world.route(), "backstop")
    world.d._queue_cards_sweep(state, time.time())
    assert [a["card_id"] for a in world.queue_items()] == ["c1"]
    assert "c1" not in world.d._lead_quiet_cards


@pytest.mark.asyncio
async def test_a_working_session_is_not_buzzed_until_it_stops(world):
    world.park()
    world.d._lead_route_to_person(world.route(), "timeout")
    assert world.card() is None and not world.buzzes
    world.end_turn()
    assert world.card()["climbed"] is True


# --- what stays the person's ----------------------------------------------------


@pytest.mark.parametrize("why", [
    "typed", "permission", "no_chief", "no_briefer", "no_card", "goal",
    "done_card", "codex", "grok", "stop_failure", "unlinked"])
@pytest.mark.asyncio
async def test_these_stay_the_persons(world, monkeypatch, why):
    d = world.d
    card = d._board_state["cards"][0]
    st = d._session_states["s-card"]
    msg = {"event": "add", "hook": "Stop", "session_id": "s-card"}
    if why == "typed":
        st["turn_by"] = "person"
    elif why == "permission":
        monkeypatch.setattr(d, "_prompts_by_session", lambda: {"s-card": {}})
    elif why == "no_chief":
        world.bob = ""
    elif why == "no_briefer":
        d.__dict__.pop("_chief_wake")
    elif why == "no_card":
        d._board_state = {"cards": []}
    elif why == "goal":
        card["kind"] = "goal"
    elif why == "done_card":
        card["column_name"] = "done"
    elif why in ("codex", "grok"):
        st["provider"] = why
    elif why == "stop_failure":
        msg["hook"] = "StopFailure"
    else:
        card["link_state"] = "ended"
    if why == "no_card":
        assert not d._lead_route_open("s-card", dict(card))
        return
    if why == "stop_failure":
        world.park()
        assert not d._lead_route_stop("s-card", msg)
        assert not st.get("with_who")
        return
    assert not world.park()
    assert not st.get("with_who")


@pytest.mark.asyncio
async def test_a_persons_prompt_makes_the_next_question_his(world):
    d = world.d
    d._step_dismiss("s-card", daemon_mod._HookStep(
        hook="UserPromptSubmit", agent_id="", tool_name="", parked=False,
        quiet=False, subagent_type="", now=time.time(), now_mono=0.0))
    assert d._session_states["s-card"]["turn_by"] == "person"
    assert not world.park()


@pytest.mark.asyncio
async def test_a_helpers_hand_back_still_routes(world):
    d = world.d
    d._step_dismiss("s-card", daemon_mod._HookStep(
        hook="UserPromptSubmit", agent_id="", tool_name="", parked=False,
        quiet=False, subagent_type="", now=time.time(), now_mono=0.0,
        machine_prompt=True))
    assert d._session_states["s-card"]["turn_by"] == "machine"
    assert world.stop()


@pytest.mark.asyncio
async def test_the_first_published_snapshot_already_says_who_has_it(world):
    world.stop()
    assert world.d._reconciled_categories()["s-card"] == "sleeping"
    assert world.with_who() == "Bravo" and world.card() is None


@pytest.mark.asyncio
async def test_the_typed_line_records_a_narrow_hand_over(world, monkeypatch):
    d = world.d
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, _ = await d._delegate_send(
        "bob", "lead-main", "mission", "From Dark Army, for the card below",
        "Bravo", kind="milestone", card="c1", route="c1")
    assert ok
    assert d._chief_state()["delegations"]["lead-main"]["route"] == "c1"
    assert d._handoff_scope("lead-main") == "c1"
    assert d._live_record("lead-main") is None
    # Counted as Dark Army's own line, never as a hand-off's words.
    assert d._chief_state()["handed"]["lead-main"]["text"] == ""


@pytest.mark.asyncio
async def test_the_routed_lines_own_prompt_is_not_the_person_typing(
        world, monkeypatch):
    d = world.d
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    lead = d._lead_of("lead-main")
    d._work()[lead[0]] = {"terminal": lead[1], "at": time.time(), "open": True}
    d._prompt_submits["lead-main"] = 5
    d._chief_state()["handed"] = {"lead-main": {"text": "job", "submits": 4}}
    ok, _ = await d._delegate_send(
        "bob", "lead-main", "mission", "From Dark Army, for the card below",
        "Bravo", kind="milestone", card="c1", route="c1")
    assert ok
    d._prompt_submits["lead-main"] = 6
    d._permission_typed("lead-main")
    assert d._work()[lead[0]]["open"]
    d._prompt_submits["lead-main"] = 7          # the person's own prompt
    d._permission_typed("lead-main")
    assert not d._work()[lead[0]]["open"]


@pytest.mark.asyncio
async def test_a_question_keeps_its_leads_conversation(world):
    """A new job never clears, and a rest never closes, the tab a question is
    with."""
    d = world.d
    assert not d._coordination_holds("main")
    world.stop()
    assert world.route().tab == "main"
    assert d._coordination_holds("main")
    assert not d._delegate_free(world.pool[0])


@pytest.mark.asyncio
async def test_the_lead_that_reads_it_is_the_one_asked(world, monkeypatch):
    """Queued behind a `/clear`, the question lands in the successor: that
    conversation's answer counts and nothing climbs."""
    d = world.d
    world.stop()
    world.run_pass()
    world.pool[0]["session_id"] = "lead-new"
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    ok, _ = await d._delegate_send(
        "bob", "lead-new", "mission", "the question", "Bravo",
        kind="milestone", card="c1", route="c1")
    assert ok and world.route().lead_sid == "lead-new"
    world.run_pass()
    assert world.route().stage == lr.STAGE_LEAD


@pytest.mark.asyncio
async def test_a_question_already_in_the_queue_is_linked_not_filed_twice(
        world, monkeypatch):
    world.stop()
    world.run_pass()
    world.route().acted_at = time.time() - 61
    world.run_pass()
    monkeypatch.setattr(world.d, "_queue_board_card",
                        lambda cid: world.d._board_state["cards"][0])
    ok, ident = world.d.chief_queue_file("bob", "Which colour?",
                                         ["red", "blue"])
    assert ok and world.route().stage == lr.STAGE_CHIEF
    ok, detail = world.d.chief_queue_file("bob", "Which colour?",
                                          ["red", "blue"], card_id="c1")
    assert not ok and detail == chief.ALREADY_OPEN_REFUSAL
    assert world.route().stage == lr.STAGE_PERSON
    assert world.route().ask_id == ident
    assert [a["card_id"] for a in world.queue_items()] == ["c1"]


def test_no_two_mixins_of_the_daemon_define_the_same_name():
    """Python takes the first and says nothing, so a second one's callers
    reach the wrong method."""
    seen: dict = {}
    twice = []
    for cls in daemon_mod.BobDaemon.__mro__:
        if not cls.__module__.startswith("dark_army_daemon"):
            continue
        for name, value in vars(cls).items():
            if name.startswith("__") or not (
                    callable(value) or isinstance(
                        value, (staticmethod, classmethod, property))):
                continue
            if name in seen:
                twice.append((name, seen[name], cls.__name__))
            seen.setdefault(name, cls.__name__)
    assert twice == []


def test_a_routes_waiting_line_is_never_written_to_disk(world):
    state = world.d._chief_state()
    state.setdefault("queued", {})["main"] = [
        {"text": "q", "route": "c1", "at": 1.0},
        {"text": "keep", "at": 1.0}]
    assert [e["text"] for e in
            world.d._chief_lines_payload()["queued"]["main"]] == ["keep"]


# --- pop-ups (R1) --------------------------------------------------------------


def _q(header="Routine", text="Which colour?", options=("red", "blue"),
       qid="tu1", **kw):
    return {"text": text, "header": header, "options": list(options),
            "id": qid, **kw}


async def _hook(world, event, hook, **kw):
    """One hook message through the daemon's own path."""
    await world.d._handle_message({
        "event": event, "hook": hook, "session_id": "s-card",
        "transcript_path": world.transcript, "provider": "claude", **kw})


async def _popup(world, questions=None, qid="tu1"):
    await _hook(world, "tool_use", "PreToolUse", tool_name="AskUserQuestion",
                questions=questions or [_q(qid=qid)])


@pytest.mark.asyncio
async def test_a_routine_popup_goes_to_a_lead_without_turning_red(world):
    await _popup(world)
    assert world.route().stage == lr.STAGE_LEAD
    assert world.route().kind == "question"
    assert world.with_who() == "Bravo"
    assert world.d._session_states["s-card"]["state"] == "waiting"
    assert world.d._reconciled_categories()["s-card"] == "sleeping"
    assert world.card() is None and world.buzzes == []
    world.run_pass()
    assert "pick" in world.queued[0][1] and "Which colour?" in world.queued[0][1]


@pytest.mark.asyncio
@pytest.mark.parametrize("case,questions", [
    ("popup one of two unmarked", [_q(), _q(header="Fonts")]),
    ("popup near word", [_q(header="Routines")]),
    ("popup no header", [_q(header="")]),
    ("popup no id", [_q(qid="")]),
    ("popup cut text", [_q(text="x" * 900)]),
    ("popup risky option", [_q(options=("Keep", "Delete the old table"))]),
    ("popup risky description", [_q(details=["", "publishes the release"])]),
    ("popup at the cap", [_q(), _q(), _q(), _q()]),
])
async def test_a_popup_that_is_not_routine_is_the_persons(
        world, case, questions):
    await _popup(world, questions)
    assert world.route() is None, case
    assert not world.with_who()


@pytest.mark.asyncio
async def test_a_popup_that_only_asks_for_a_raise_goes_to_a_lead(world):
    ask = "Raise the test limit by 3?"
    options = ("Raise the test limit", "Take tests out")
    second = _q("Tests", ask + " Which colour?", options)
    risky = _q("Tests", ask, ("Raise the test limit", "Delete the old table"))
    assert not lr.dialog_routine({}, {"id": "tu0", "questions": [second]})
    assert not lr.dialog_routine({}, {"id": "tu0", "questions": [risky]})
    # An option alone never makes another subject a raise question.
    other = _q("Tests", "Pick the database for the new store.",
               ("Postgres", "Raise the test limit"))
    mixed = _q("Tests", ask + " Also tell me which colour the button should be.",
               ("Raise the test limit", "Blue"))
    assert not lr.dialog_routine({}, {"id": "tu0", "questions": [other]})
    assert not lr.dialog_routine({}, {"id": "tu0", "questions": [mixed]})
    # Being over the limit and asking what to do is the same subject.
    ways = ("Raise the test limit", "Take other tests out")
    over = _q("Tests", "The change is 3 tests over. What should I do?", ways)
    suite = _q("Tests", "The host suite is 3 tests over. How do I proceed?", ways)
    assert lr.only_raises({"questions": [over]})
    assert lr.only_raises({"questions": [suite]})
    assert lr.dialog_routine({}, {"id": "tu0", "questions": [over, suite]})
    plain = _q("Tests", "Raise the test limit?", ("Yes", "No, keep it"))
    assert lr.dialog_routine({}, {"id": "tu0", "questions": [plain]})

    def lead(text, options=("Yes", "No"), **kw):
        return lr.only_raises({"questions": [_q("Tests", text, options, **kw)]})

    assert not lead("Raise the test limit and switch the button to blue?")
    assert not lead("Raise the test limit, and which database should we use?",
                    ("Raise the test limit", "Take tests out"))
    assert not lead("Which database should we use, given the test limit?",
                    ("Postgres, with its tests", "Raise the test limit"))
    assert not lead("Raise the test limit?",
                    details=["Also moves the store to Postgres", ""])
    assert lead("Should I raise the test limit by 3? The new cases cover the "
                "refusal.")
    assert lead("The card is finished but for one thing. Should I raise the "
                "test limit?", ("Yes (Recommended)", "No"))
    assert lead("The host suite is 3 over. Should I raise the test limit?",
                ("Raise it", "Keep it"))
    assert lead("Should I raise the test limit or take tests out?",
                ("Raise the test limit", "Split the card"))
    await _popup(world, [_q(header="Tests", text=ask, options=options)])
    assert world.route().stage == lr.STAGE_LEAD
    assert world.names("test_limit_refused") == [{"via": "popup"}]
    world.run_pass()
    assert "no raise is given" in world.queued[0][1]


@pytest.mark.asyncio
async def test_a_popup_mark_ignores_case_and_spaces(world):
    await _popup(world, [_q(header="  rOUTINE ")])
    assert world.route() is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["codex", "grok"])
async def test_a_popup_from_another_assistant_is_the_persons(
        world, monkeypatch, provider):
    monkeypatch.setattr(world.d, "_session_provider", lambda sid: provider)
    await _popup(world)
    assert world.route() is None


@pytest.mark.asyncio
async def test_a_popup_route_survives_the_companions_and_a_helper(world):
    await _popup(world)
    await _hook(world, "permission", "PermissionRequest",
                tool_name="AskUserQuestion")
    await _hook(world, "add", "Notification", message="Waiting for input")
    await _hook(world, "tool_use", "PreToolUse", tool_name="Read",
                agent_id="helper-1")
    await _hook(world, "subagent_stop", "SubagentStop", agent_id="helper-1")
    assert world.route().stage == lr.STAGE_LEAD
    assert world.card() is None and world.buzzes == []
    assert world.d._pending_questions["s-card"]["id"] == "tu1"
    assert world.d._session_states["s-card"]["state"] == "waiting"


@pytest.mark.asyncio
async def test_a_popup_answered_closes_its_route(world):
    await _popup(world)
    await _hook(world, "tool_done", "PostToolUse",
                tool_name="AskUserQuestion")
    assert world.route() is None and not world.with_who()
    assert world.card() is None


@pytest.mark.asyncio
async def test_a_new_popup_replaces_the_old_route(world):
    await _popup(world)
    await _popup(world, qid="tu2")
    assert world.route().dialog == "tu2"
    assert world.names("lead_route_closed")[-1]["outcome"] == "moved"


@pytest.mark.asyncio
async def test_a_popup_that_times_out_is_red_with_no_item(world):
    await _popup(world)
    await _hook(world, "add", "Stop", message="Waiting for input")
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card()["climbed"] is True
    assert not world.d._chief_state().get("open_asks")
    assert world.d._session_states["s-card"]["open_ask"] is True


@pytest.mark.asyncio
async def test_an_unsettled_popup_climbs_to_the_person_with_one_buzz(world):
    await _popup(world)
    world.run_pass()
    world.run_pass(time.time() + chief.LEAD_ANSWER_SECONDS + 1)
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.card() is None
    world.run_pass(time.time() + 2 * chief.LEAD_ANSWER_SECONDS + 5)
    assert world.route().stage == lr.STAGE_PERSON
    assert world.card() is not None


@pytest.mark.parametrize("change", ["another_lead", "taken_back"])
@pytest.mark.asyncio
async def test_a_waiting_question_climbs_when_its_card_changes_hands(
        world, change):
    """Queued behind a busy Lead, the line leaves with the card: the question
    goes up at once, not when the Lead's clock runs out."""
    world.stop()
    world.run_pass()
    state, tab = world.d._chief_state(), world.route().tab
    # As `_lead_route_hand` leaves it while the Lead is busy.
    state.setdefault("queued", {})[tab] = [
        {"text": "q", "route": "c1", "card": "c1", "kind": "milestone"}]
    assert world.route().stage == lr.STAGE_LEAD
    if change == "another_lead":
        world.d._permission_give("c1", tab + "-other", "t-other", "Other",
                                 "handed")
    else:
        world.d._permission_take_back("c1", tab)
    assert not state["queued"].get(tab)
    assert world.route().stage == lr.STAGE_CHIEF
    assert world.names("lead_route_climbed")[-1]["why"] == "undelivered"


@pytest.mark.asyncio
async def test_after_compact_the_persons_own_words_are_the_persons(world):
    """A compaction used to read as a launch, so the person's typed turn on a
    card's run sent its question to a Lead."""
    d, sid = world.d, "s-card"
    prompt = {"session_id": sid, "event": "dismiss",
              "hook": "UserPromptSubmit"}
    await d._handle_message({"session_id": sid, "hook": "SessionStart",
                             "event": "session_start", "source": "compact"})
    # A line Dark Army typed as its own is not the person's turn.
    await d._handle_message({**prompt, "own_prompt": True})
    assert d._session_states[sid]["turn_by"] == "own"
    await d._handle_message(prompt)
    assert d._session_states[sid]["turn_by"] == "person"
