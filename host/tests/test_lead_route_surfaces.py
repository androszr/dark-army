"""One case per reader of a waiting row: while a question is with a Lead or
the Chief Agent, nothing counts, lists or announces it."""

from __future__ import annotations

import time

import pytest

from dark_army_daemon import alerts, autopilot_view, chief
from dark_army_daemon import session_stats as ss
from tests.test_lead_route_daemon import World
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)


@pytest.fixture
def world(daemon, monkeypatch):
    d, _ = daemon
    return World(d, monkeypatch)


def test_the_bucket_reads_quiet_unless_it_is_working():
    assert ss.categorize("waiting", 0, False, with_who=True) == "sleeping"
    assert ss.categorize("idle", 0, True, with_who=True) == "sleeping"
    assert ss.categorize("working", 0, False, with_who=True) == "running"
    assert ss.categorize("waiting", 0, False) == "waiting"


@pytest.mark.asyncio
async def test_the_counts_and_strip_stay_quiet(world):
    world.stop()
    assert world.d._reconciled_categories()["s-card"] == "sleeping"


@pytest.mark.asyncio
async def test_a_permission_prompt_always_wins(world, monkeypatch):
    world.stop()
    world.d._session_states["s-card"]["state"] = "waiting"
    monkeypatch.setattr(world.d, "_prompts_by_session",
                        lambda: {"s-card": {"tool": "Bash"}})
    assert world.d._reconciled_categories()["s-card"] == "waiting"


@pytest.mark.asyncio
async def test_it_is_never_evicted(world):
    world.stop()
    state = world.d._session_states["s-card"]
    assert world.d._waiting_on_human("s-card", state)


def test_the_finished_promotion_and_the_compactor_skip_it():
    import inspect
    from dark_army_daemon.daemon import BobDaemon
    assert 'e.get("with_who")' in inspect.getsource(
        BobDaemon._enrich_agent_stubs)
    assert '"with_who"' in inspect.getsource(BobDaemon._decide_auto_compacts)


def test_with_who_moving_is_a_full_push():
    from dark_army_daemon.daemon import BobDaemon
    assert "with_who" in BobDaemon._STRUCTURAL_STUB_FIELDS


def test_no_report_banner_for_a_routed_row():
    policy = alerts.AlertPolicy()
    entry = {"session_id": "s", "nickname": "Vex", "project": "p",
             "work_report": {"headline": "Done"}, "idle_seconds": 1,
             "with_who": "Bravo"}
    assert not policy.evaluate({"sleeping": [entry]}, {}, time.time())
    entry.pop("with_who")
    assert policy.evaluate({"sleeping": [entry]}, {}, time.time())


def test_a_routed_row_reaches_no_needs_you_reader():
    snap = {"sleeping": [{"session_id": "s", "with_who": "Bravo",
                          "question": {"text": "?"}}], "waiting": []}
    assert chief.waiting_marks(snap) == {}
    assert not alerts.AlertPolicy().evaluate(snap, {}, time.time())


@pytest.mark.asyncio
async def test_a_climbed_row_is_not_told_the_chief_twice(world):
    world.stop()
    world.d._lead_route_to_person(world.route(), "backstop")
    assert "s-card" in world.d._lead_route_persons()


def test_decision_due_is_false_while_quiet(daemon, monkeypatch):
    d, _ = daemon
    card = {"id": "c1", "column_name": "in_progress",
            "decision_question": "Ship it?", "decision_answer": ""}
    d._lead_quiet_cards = frozenset()
    assert d._lead_decision_due(card) is True
    d._lead_quiet_cards = frozenset({"c1"})
    assert d._lead_decision_due(card) is False


def test_the_autopilot_page_does_not_list_a_routed_card():
    goal = {"id": "g", "column_name": "in_progress"}
    kid = {"id": "k", "title": "t", "decision_question": "?"}
    rows = [{"card_id": "k", "number": 1, "title": "t"}]
    needs = autopilot_view._needs_you(goal, [kid], rows, {"k": "decision"},
                                      set(), "running", quiet_ids={"k"})
    assert needs == []
    assert autopilot_view._needs_you(goal, [kid], rows, {"k": "decision"},
                                     set(), "running")


@pytest.mark.asyncio
async def test_a_routed_session_holds_no_run_place(world):
    d = world.d
    card = d._board_state["cards"][0]
    card["work_active"] = True
    d._session_states["s-card"]["state"] = "idle"
    assert d._held_slot_reason(card, "bob")[0] == "idle"
    d._session_states["s-card"].update(state="idle", with_who="Bravo")
    assert d._held_slot_reason(card, "bob")[0] == ""


@pytest.mark.asyncio
async def test_the_account_handoff_does_not_call_it_idle(world):
    d = world.d
    d._handoff_facts  # noqa: B018 — exists
    d._session_states["s-card"]["with_who"] = "Bravo"
    ep = type("E", (), {"state": "x"})()
    facts = d._handoff_facts("s-card", ep, {}, "sleeping", None)
    assert facts.idle is False


@pytest.mark.asyncio
async def test_the_goal_wake_leaves_it_alone(world):
    d = world.d
    d._session_states["s-card"].update(state="idle", with_who="Bravo")
    assert d._goal_thread_stopped("s-card") is False
    d._session_states["s-card"].pop("with_who")
    assert d._goal_thread_stopped("s-card") is True


@pytest.mark.asyncio
async def test_a_reply_is_still_accepted(world):
    assert "sleeping" in world.d._REPLY_BUCKETS
