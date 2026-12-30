# host/tests/test_decision_needs_you.py
"""A card parked on a decision reaches the person away from the board: one
phone buzz per question, a Needs you entry that answering clears, and two
safe figures on the diary events.

`plans/2026-12-13-waiting-decision-needs-you.md`. The daemon half; the two
clients' lists are pinned by `test_phone_inbox.py`.
"""
import asyncio
from types import SimpleNamespace

import pytest

from dark_army_daemon import (decision_delivery, inbox_ack, live_activity,
                              needs_you, relay)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

Q1 = "Keep the old column or drop it? I recommend keeping it."
Q2 = "Which index should the new column use?"


def _store(tmp_path):
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    return store


@pytest.fixture
def rig(tmp_path, monkeypatch):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = _store(tmp_path)
    d._board = store
    d.phone_push_enabled = True
    d.remote_access_enabled = True
    d._agents_snapshot_cache = {"waiting": [1]}
    calls = []
    d._relay_connector = SimpleNamespace(calls=calls)

    async def push_alert(device_id, body):
        calls.append((device_id, body))
        return True
    d._relay_connector.push_alert = push_alert
    monkeypatch.setattr(relay, "channel_ids", lambda: ["d1"])
    monkeypatch.setattr(relay, "push_token", lambda device: "tok")
    events = []
    d._log_card_event = lambda card, kind, session_id="", **detail: events.append(
        (kind, detail))
    wakes = []

    async def wake():
        wakes.append(1)
    d._wake_surfaces = wake

    async def push(*args, **kwargs):
        return True
    monkeypatch.setattr(d, "push_channel_event", push)
    card, _ = store.create({"title": "rework the store", "project": "bob",
                            "root": "/tmp", "prompt": "go", "tool": "claude",
                            "column_name": "backlog"})
    store.bind_session(card["id"], "s1")
    try:
        yield SimpleNamespace(d=d, store=store, card=card, calls=calls,
                              events=events, wakes=wakes)
    finally:
        store.close()


async def _settle():
    for _ in range(3):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_buzz_one_push_with_a_closed_body_and_no_question_words(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    assert card is not None
    await _settle()
    (device, body), = rig.calls
    assert body == {"title": "A decision is waiting on you", "badge": 1,
                    "kind": "attention", "route": "needs"}
    blob = repr(body)
    assert "column" not in blob and card["id"] not in blob
    assert rig.events[-1] == ("card_decision", {"status": "sent", "count": 0})


@pytest.mark.asyncio
async def test_buzz_the_same_question_again_sends_no_second_push(rig):
    await rig.d.flag_decision_by_session("s1", Q1)
    await rig.d.flag_decision_by_session("s1", Q1)
    await _settle()
    assert len(rig.calls) == 1
    assert rig.events[-1] == ("card_decision", {"status": "repeat", "count": 0})


@pytest.mark.asyncio
async def test_buzz_a_new_question_buzzes_again(rig):
    await rig.d.flag_decision_by_session("s1", Q1)
    await rig.d.flag_decision_by_session("s1", Q2)
    await _settle()
    assert len(rig.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("attr,value,word", [
    ("phone_push_enabled", False, "push_off"),
    ("remote_access_enabled", False, "remote_off"),
])
async def test_buzz_gates_say_which_gate_held(rig, attr, value, word):
    setattr(rig.d, attr, value)
    await rig.d.flag_decision_by_session("s1", Q1)
    await _settle()
    assert rig.calls == []
    assert rig.events[-1] == ("card_decision", {"status": word, "count": 0})


@pytest.mark.asyncio
async def test_buzz_no_devices_sends_nothing(rig, monkeypatch):
    monkeypatch.setattr(relay, "channel_ids", lambda: [])
    await rig.d.flag_decision_by_session("s1", Q1)
    await _settle()
    assert rig.calls == []
    assert rig.events[-1] == ("card_decision", {"status": "no_devices",
                                                "count": 0})


@pytest.mark.asyncio
async def test_answer_empties_the_stamp_and_logs_how_long_it_waited(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    assert card["id"] in rig.d._decision_buzzed
    ok, detail = await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    assert ok, detail
    assert rig.d._decision_buzzed == {}
    kind, detail = rig.events[-1]
    assert kind == "card_decision_answered"
    assert detail["duration_seconds"] >= 0


@pytest.mark.asyncio
async def test_answer_after_a_restart_logs_no_duration(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    rig.d._decision_buzzed.clear()
    await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    assert rig.events[-1] == ("card_decision_answered", {"outcome": "none"})


@pytest.mark.asyncio
async def test_answer_then_the_same_question_again_buzzes_once_more(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    await rig.d.flag_decision_by_session("s1", Q1)
    await _settle()
    assert len(rig.calls) == 2


@pytest.mark.asyncio
async def test_answer_clears_the_decision_entry_and_its_ack(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    snap = rig.d._board_state["cards"][0]
    assert inbox_ack.card_kind_and_fp(snap)[0] == "decision"
    store = rig.d._inbox_acks
    kind, fp = inbox_ack.card_kind_and_fp(snap)
    store.ack("c:" + card["id"], kind, fp)
    ok, _ = await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    assert ok
    assert not any(r["key"] == "c:" + card["id"] and r["kind"] == "decision"
                   for r in store.records())
    after = next(c for c in rig.d._board_state["cards"] if c["id"] == card["id"])
    assert not after.get("decision_due")
    live = inbox_ack.card_kind_and_fp(after)
    assert live is None or live[0] != "decision"


@pytest.mark.asyncio
async def test_answer_settles_what_else_the_card_is_live_under(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    rig.d._inbox_live = lambda key: ("ended_work",
                                     inbox_ack.fingerprint("ended_work", ""))
    await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    rows = rig.d._inbox_acks.records()
    assert {"key": "c:" + card["id"], "kind": "ended_work",
            "fp": inbox_ack.fingerprint("ended_work", "")} in rows


@pytest.mark.asyncio
async def test_both_verbs_wake_the_surfaces(rig):
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    assert len(rig.wakes) == 1
    await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    assert len(rig.wakes) == 2


@pytest.mark.asyncio
async def test_answer_leaves_no_decision_entry_and_no_subject_naming_the_session(
        rig, monkeypatch):
    """Acceptance 4: after the answer the card has no `decision` entry and
    the Live Activity no longer names the session — the steered answer makes
    the session work again (assumption 7); its own wait is not settled."""
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    stopped = {"waiting": [{"session_id": "s1", "nickname": "Audit",
                            "idle_seconds": 5}]}
    before = rig.d._board_state["cards"]
    head = live_activity.subject(stopped, {}, cards=before)
    assert head["session_id"] == "s1" and head["card_id"] == card["id"]
    ok, _ = await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    assert ok
    after = rig.d._board_state["cards"]
    posted = next(c for c in after if c["id"] == card["id"])
    kind_fp = inbox_ack.card_kind_and_fp(posted)
    assert kind_fp is None or kind_fp[0] != "decision"
    # The answer landed: the session is working again, nobody is waiting.
    working = {"running": [{"session_id": "s1", "nickname": "Audit",
                            "idle_seconds": 0}]}
    assert live_activity.subject(working, {}, cards=after) is None
    # Row still STOPPED: never the decision's candidate. The kept answer is
    # no entry of the card's, so the row stands for itself, once.
    assert posted["decision_delivery"] == decision_delivery.HELD
    assert kind_fp is None

    def listed(cards):
        return [e["key"] for e in needs_you.entries(
            agents=stopped, cards=cards, acks=rig.d._inbox_acks.records())]

    ranked = live_activity.waiters(stopped, {}, cards=after)
    assert not any(w.get("card_id") for w in ranked)
    assert [(w["session_id"], w["kind"]) for w in ranked] == [
        ("s1", "attention")]
    assert listed(after) == ["s:s1"]
    # Late, the card has its own entry again (`needs_you`), which takes the
    # stopped row's slot under the one-entry rule: no decision face.
    monkeypatch.setattr(decision_delivery, "LATE_SECONDS", 0)
    await rig.d._flush_held_answers()
    late = rig.d._board_state["cards"]
    assert inbox_ack.card_kind_and_fp(late[0])[0] == "ended_work"
    assert live_activity.waiters(stopped, {}, cards=late) == []
    assert listed(late) == ["c:" + card["id"]]


@pytest.mark.asyncio
async def test_a_hidden_stop_stays_hidden_while_the_answer_travels(rig):
    """The answer settles the card's stopped run; the agent then ends without
    it, which is the same stop and is not raised again."""
    card, _ = await rig.d.flag_decision_by_session("s1", Q1)
    await rig.d.answer_card_decision(card["id"], "keep it", Q1)
    key = "c:" + card["id"]
    assert [r["key"] for r in rig.d._inbox_acks.records()] == [key]
    rig.store.update(card["id"], {"link_state": "ended"}, bump=False)
    await rig.d._publish_board()
    ended = rig.d._board_state["cards"]
    assert ended[0]["link_state"] == "ended" and ended[0]["needs_you"] is True
    assert needs_you.entries(agents={}, cards=ended,
                             acks=rig.d._inbox_acks.records()) == []


@pytest.mark.asyncio
async def test_a_routed_decision_sends_no_push(rig, monkeypatch):
    """A Lead or the Chief Agent has it first (`lead_route.py`)."""
    monkeypatch.setattr(rig.d, "_lead_route_open", lambda *a, **kw: True)
    await rig.d.flag_decision_by_session("s1", Q1)
    await _settle()
    assert not rig.calls
    assert rig.events[-1] == ("card_decision", {"status": "routed", "count": 0})
