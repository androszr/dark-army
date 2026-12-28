"""Lead Agents tabs and the Chief Agent: a question always reaches him, an
idle tab takes its messages, a waiting message survives a restart and a clear
(`plans/2026-12-21-lead-tabs-questions-holds-clears-titles.md`).

The person's word, 21 Dec 2026: a Lead's "Question for the Chief Agent" never
reached the Chief as a briefing; messages to an idle tab stayed held "behind 1
ahead"; a stale "stand down" was typed into a chat the person had just cleared.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief, paths
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

ASK = ("Done. Question for the Chief Agent: Push this?\n"
       "1. Push now \u2014 ships it\n2) Hold - wait for CI")


def _fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))


async def _until(cond, tries: int = 20000):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never held")


def _bob(d, monkeypatch, alive=True):
    monkeypatch.setattr(d, "_chief_session_id", lambda: "bob" if alive else "")
    monkeypatch.setattr(d, "_mission_session_ids", lambda: set())
    d._board_state = {"cards": []}


def _wire_events(d, monkeypatch):
    events: list = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    return events


def _rows(bucket="sleeping", **words):
    return {bucket: [{"session_id": sid, "last_text": text, "name": "x"}
                     for sid, text in words.items()]}


def _restart(d):
    """What a restart leaves: the file, and nothing else of the Chief's state."""
    for task in list(d._chief_state().get("queue_tasks", {}).values()):
        task.cancel()
    d.__dict__.pop("_chief", None)


async def _flush(d):
    await d._chief_saves_done()


# --- item 1: a parked turn is a finished turn ---------------------------------


def test_a_parked_stop_stamps_the_turn_and_a_prompt_clears_it(daemon):
    d, _ = daemon
    from types import SimpleNamespace as NS
    d._step_add("s1", NS(now=5.0, parked=True, hook="Stop", quiet=False))
    assert d._session_states["s1"]["turn_parked_at"] == 5.0
    d._step_prompt("s1", 6.0, machine=True)
    assert "turn_parked_at" not in d._session_states["s1"]
    d._step_add("s1", NS(now=7.0, parked=True, hook="Stop", quiet=False))
    d._step_prompt("s1", 8.0)
    assert "turn_parked_at" not in d._session_states["s1"]
    d._step_add("s1", NS(now=9.0, parked=True, hook="Stop", quiet=False))
    d._step_add("s1", NS(now=10.0, parked=False, hook="Stop", quiet=False))
    assert "turn_parked_at" not in d._session_states["s1"]


def test_turn_over_reads_the_bucket_or_the_parked_stamp(daemon, monkeypatch):
    d, _ = daemon
    cats = {"a": "sleeping", "b": "running", "c": "running", "e": "running"}
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    prompts = {"e": {"id": "p"}}
    monkeypatch.setattr(d, "_prompts_by_session", lambda: dict(prompts))
    d._session_states["b"] = {"state": "working", "turn_parked_at": 3.0}
    d._session_states["e"] = {"state": "working", "turn_parked_at": 3.0}
    assert d._turn_over("a") is True
    assert d._turn_over("b") is True          # parked: the turn is over
    assert d._turn_over("c") is False         # genuinely working
    assert d._turn_over("e") is False         # a permission prompt is open


def test_a_parked_delegation_ending_on_a_question_reaches_the_chief(
        daemon, monkeypatch):
    """The Alpha case: the turn ended parked on a background task, the bucket
    still reads running, and the question was never carried."""
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    state = d._chief_state()
    state["delegations"]["l1"] = {"target": "mission", "at": 100.0,
                                  "seen_working": False, "before": "",
                                  "label": "Alpha"}
    d._agents_snapshot_cache = _rows("running", l1=ASK)
    lines = d._chief_answers(state, 110.0)
    assert any(line.startswith("\u21a9") for line in lines)
    assert any(line.startswith("\u2753") for line in lines)
    assert [a["session_id"] for a in state["open_asks"]] == ["l1"]
    # The sweep keeps it while the tab is parked.
    d._chief_asks_sweep(state, 120.0)
    assert [a["session_id"] for a in state["open_asks"]] == ["l1"]


def test_a_working_delegation_is_still_waited_for(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    state = d._chief_state()
    state["delegations"]["l1"] = {"target": "mission", "at": 100.0,
                                  "seen_working": False, "before": ""}
    d._agents_snapshot_cache = _rows("running", l1=ASK)
    assert d._chief_answers(state, 110.0) == []
    assert state["delegations"]["l1"]["seen_working"] is True


def test_a_direct_parked_tab_asking_the_chief_is_carried(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    state = d._chief_state()
    d._agents_snapshot_cache = _rows("running", l1="quiet")
    d._chief_asks(state, baseline=True)
    d._agents_snapshot_cache = _rows("running", l1=ASK)
    lines = d._chief_asks(state, now=50.0)
    assert len(lines) == 1 and lines[0].startswith("\u2753")
    assert d._chief_asks(state, now=51.0) == []


def test_a_running_tab_that_is_not_parked_asks_nothing_yet(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    state = d._chief_state()
    d._agents_snapshot_cache = _rows("running", l1=ASK)
    assert d._chief_asks(state, now=50.0) == []


# --- item 1b: a restart forgets nothing the Chief has not seen ------------------


def _chief_up(d, monkeypatch):
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    _bob(d, monkeypatch)
    monkeypatch.setattr(d, "_notify_board", lambda: None)
    pushed: list = []

    async def push(sid, text, meta=None):
        pushed.append(text)
        return bool(d.__dict__.get("_deliver_ok", True))

    monkeypatch.setattr(d, "push_channel_event", push)
    monkeypatch.setattr(d, "_reply_to_hosted_terminal",
                        AsyncMock(return_value=None))
    return pushed


@pytest.mark.asyncio
async def test_after_a_restart_an_undelivered_question_is_carried_once(
        daemon, monkeypatch):
    d, _ = daemon
    pushed = _chief_up(d, monkeypatch)
    events = _wire_events(d, monkeypatch)
    d._chief_load_lines()                           # first run: no file
    d._agents_snapshot_cache = _rows(l1="quiet")
    await d._chief_pass(1000.0)                     # the baseline
    d.__dict__["_deliver_ok"] = False               # the Chief refuses lines
    d._agents_snapshot_cache = _rows(l1=ASK)
    await d._chief_pass(1010.0)
    assert pushed and "\u2753" in pushed[-1]        # gathered, not delivered
    await _flush(d)
    # Restart. The question was never delivered: it comes through.
    _restart(d)
    d.__dict__["_deliver_ok"] = True
    pushed.clear()
    d._chief_load_lines()
    await d._chief_pass(2000.0)                     # the baseline after restart
    await d._chief_pass(2010.0)
    assert len(pushed) == 1 and "Push this?" in pushed[0]
    assert [a["session_id"] for a in d._chief_state()["open_asks"]] == ["l1"]
    assert ("chief_ask_carried", {"via": "after_restart"}) in events
    await d._chief_pass(2100.0)
    assert len(pushed) == 1
    await _flush(d)
    # Another restart: it was delivered, so it is not carried again.
    _restart(d)
    pushed.clear()
    d._chief_load_lines()
    await d._chief_pass(3000.0)
    await d._chief_pass(3100.0)
    # Not told to him again, but still waiting on the person: the queue is
    # persisted, so the question is still there after a restart.
    assert pushed == []
    assert [a["session_id"] for a in d._chief_state()["open_asks"]] == ["l1"]


@pytest.mark.asyncio
async def test_a_first_run_with_no_file_carries_nothing_and_writes_digests(
        daemon, monkeypatch):
    d, _ = daemon
    pushed = _chief_up(d, monkeypatch)
    assert not paths.CHIEF_LINES_PATH.exists()
    d._chief_load_lines()
    d._agents_snapshot_cache = _rows(l1=ASK)
    await d._chief_pass(1000.0)
    await d._chief_pass(1100.0)
    assert pushed == [] and d._chief_state()["open_asks"] == []
    await _flush(d)
    data = json.loads(paths.CHIEF_LINES_PATH.read_text())
    assert chief.ask_digest(ASK) in data["delivered"].values()
    assert oct(paths.CHIEF_LINES_PATH.stat().st_mode & 0o777) == "0o600"


def test_the_digest_is_of_the_ask_block_alone():
    a = chief.ask_digest("Report one.\n\n" + ASK)
    b = chief.ask_digest("A different report.\n\n" + ASK)
    assert a == b and len(a) == 16
    assert chief.ask_digest("Question for the Chief Agent: other?") != a


def test_the_lines_file_survives_damage_and_unknown_keys(tmp_path):
    path = tmp_path / "chief-lines.json"
    assert chief.load_lines(path)["fresh"] is True
    path.write_text("{not json")
    assert chief.load_lines(path)["queued"] == {}
    path.write_text(json.dumps({"v": 9, "future": 1, "queued": {
        "main": [{"text": "a"}, "junk", {"nothing": 1}, {"text": "b", "conv": "c"}],
        "bad": "x"}, "delivered": {"s": "d", "t": 5}}))
    got = chief.load_lines(path)
    assert got["fresh"] is False
    assert [e["text"] for e in got["queued"]["main"]] == ["a", "b"]
    assert got["queued"]["main"][0]["conv"] == ""
    assert got["delivered"] == {"s": "d"}


# --- item 2: an idle tab takes what is addressed to it ------------------------


def test_a_parked_tab_is_free_for_a_message_addressed_to_it(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    entry = {"tab": "main", "session_id": "l1", "label": "Alpha"}
    assert d._delegate_free(entry) is False             # untargeted: skipped
    assert d._delegate_free(entry, addressed=True) is True


def test_a_coordinating_idle_tab_takes_an_addressed_message(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    d._chief_state()["coordinating"]["c1"] = {"tab": "main"}
    entry = {"tab": "main", "session_id": "l1", "label": "Alpha"}
    # A card the board does not know still holds untargeted work off.
    assert d._delegate_free(entry) is False
    assert d._delegate_free(entry, addressed=True) is True
    # A quiet one does not.
    d._board_state = {"cards": [{"id": "c1", "column_name": "backlog"}]}
    assert d._delegate_free(entry) is True


def test_an_open_dialog_still_holds_an_addressed_message(daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "sleeping"})
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {"l1": {"id": "p"}})
    entry = {"tab": "main", "session_id": "l1", "label": "Alpha"}
    assert d._delegate_free(entry, addressed=True) is False
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    d._questions = {"l1": {"id": "q"}}
    assert d._delegate_free(entry, addressed=True) is False


@pytest.mark.asyncio
async def test_an_addressed_message_to_a_parked_tab_is_handed_at_once(
        daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    d._session_states["l1"] = {"state": "working", "turn_parked_at": 3.0}
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    ok, detail = await d.chief_delegate("bob", "mission", "stand down",
                                        tab="main")
    assert ok and detail.startswith("handed to")
    assert reply.await_args.args[0] == "l1" and "busy" not in detail
    # An untargeted hand-off takes a parked tab too, typed as it is: no
    # `/clear` to cut its background watch off (`test_chief_delegate_balance`).
    reply.reset_mock()
    d._chief_state()["delegations"].clear()
    wrap = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "wrap_up_session", wrap)
    monkeypatch.setattr(d, "open_mission_tab", AsyncMock(return_value=(False, "no")))
    ok, _ = await d.chief_delegate("bob", "mission", "something else")
    assert ok and reply.await_args.args[0] == "l1" and not wrap.await_count


# --- items 2-3: held lines carry their conversation and survive -----------------


@pytest.mark.asyncio
async def test_a_held_line_survives_a_restart_and_is_delivered_once(
        daemon, monkeypatch):
    d, _ = daemon
    cats = {"l1": "running"}
    _pool(d, monkeypatch, {"main": "l1"}, cats)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    _bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "build it", tab="main")
    assert ok and "busy" in detail
    await _flush(d)
    on_disk = json.loads(paths.CHIEF_LINES_PATH.read_text())
    assert "build it" in on_disk["queued"]["main"][0]["text"]
    assert on_disk["queued"]["main"][0]["conv"] == "l1"
    # Shutdown cancels the task: the file keeps the line.
    d._chief_state()["queue_tasks"]["main"].cancel()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await _flush(d)
    assert json.loads(paths.CHIEF_LINES_PATH.read_text())["queued"]["main"]
    _restart(d)
    d._chief_load_lines()
    assert d._chief_state()["queued"]["main"]
    cats["l1"] = "sleeping"
    await d._chief_pass(1000.0)
    await _until(lambda: reply.await_count == 1)
    assert reply.await_args.args[0] == "l1"
    assert "build it" in reply.await_args.args[1]
    for _ in range(30):
        await asyncio.sleep(0)
    assert reply.await_count == 1
    await _flush(d)
    assert json.loads(paths.CHIEF_LINES_PATH.read_text())["queued"] == {}


@pytest.mark.asyncio
async def test_nothing_restored_is_typed_while_the_chief_is_absent(
        daemon, monkeypatch):
    d, _ = daemon
    cats = {"l1": "running"}
    _pool(d, monkeypatch, {"main": "l1"}, cats)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    _bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    await d.chief_delegate("bob", "mission", "later", tab="main")
    await _flush(d)
    _restart(d)
    _bob(d, monkeypatch, alive=False)
    d._chief_load_lines()
    cats["l1"] = "sleeping"
    await d._chief_pass(1000.0)
    for _ in range(30):
        await asyncio.sleep(0)
    assert not reply.await_count
    assert d._chief_state().get("queue_tasks", {}) == {}
    _bob(d, monkeypatch)
    await d._chief_pass(1010.0)
    await _until(lambda: reply.await_count == 1)


@pytest.mark.asyncio
async def test_a_line_for_a_cleared_chat_is_handed_back_not_typed(
        daemon, monkeypatch):
    """The "stand down" case: queued for the conversation `d3`, the person
    clears the tab, and the new chat `2b` sits idle."""
    d, _ = daemon
    cats = {"d3": "running", "2b": "sleeping"}
    tabs = {"main": "d3"}
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": t, "session_id": s, "label": "Alpha"} for t, s in tabs.items()])
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    d._agents_snapshot_cache = {}
    _bob(d, monkeypatch)
    events = _wire_events(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    ok, _detail = await d.chief_delegate(
        "bob", "mission", "Stand down on the rule edits", tab="main")
    assert ok
    tabs["main"] = "2b"                              # the person cleared it
    task = d._chief_state()["queue_tasks"]["main"]
    await asyncio.wait_for(task, 30)
    assert not reply.await_count
    state = d._chief_state()
    held = [ln for ln in state["lines"] if ln.startswith("\u26a0")]
    assert len(held) == 1
    assert "Alpha" in held[0] and "Stand down on the rule edits" in held[0]
    assert "cleared" in held[0]
    assert ("chief_held_line_returned", {"why": "cleared", "count": 1}) in events
    assert state["urgent"] and "main" not in state["queued"]
    await _flush(d)
    assert json.loads(paths.CHIEF_LINES_PATH.read_text())["queued"] == {}


@pytest.mark.asyncio
async def test_a_line_queued_behind_the_chiefs_own_clear_follows_the_successor(
        daemon, monkeypatch):
    d, _ = daemon
    cats = {"old": "running", "new": "sleeping"}
    tabs = {"main": "old"}
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    monkeypatch.setattr(d, "_delegate_pool", lambda target: [
        {"tab": t, "session_id": s, "label": "Alpha"} for t, s in tabs.items()])
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    monkeypatch.setattr(d, "_prompts_by_session", lambda: {})
    d._agents_snapshot_cache = {}
    _bob(d, monkeypatch)
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    state = d._chief_state()
    state["pending"]["main"] = object()              # the Chief's clear is in flight
    ok, _detail = await d.chief_delegate("bob", "mission", "after the clear",
                                         tab="main")
    assert ok
    assert state["queued"]["main"][0]["conv"] == ""
    tabs["main"] = "new"
    state["pending"].pop("main")
    await _until(lambda: reply.await_count == 1)
    assert reply.await_args.args[0] == "new"
    assert not [ln for ln in state["lines"] if ln.startswith("\u26a0")]


@pytest.mark.asyncio
async def test_a_line_past_its_wait_is_handed_back_with_its_words(
        daemon, monkeypatch):
    d, _ = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    _bob(d, monkeypatch)
    events = _wire_events(d, monkeypatch)
    monkeypatch.setattr(chief, "QUEUED_WAIT_SECONDS", 0)
    ok, _ = await d.chief_delegate("bob", "mission", "very late news", tab="main")
    assert ok
    await d._chief_state()["queue_tasks"]["main"]
    lines = d._chief_state()["lines"]
    assert any("very late news" in ln for ln in lines)
    assert ("chief_held_line_returned",
            {"why": "stayed_busy", "count": 1}) in events
    # Held by a window over its box: said and counted as that, not as busy.
    d._chief_note_hold("main", "window")
    ok, _ = await d.chief_delegate("bob", "mission", "later news", tab="main")
    assert ok
    await d._chief_state()["queue_tasks"]["main"]
    assert any("later news" in ln and "window open over it" in ln
               for ln in d._chief_state()["lines"])
    assert ("chief_held_line_returned", {"why": "window", "count": 1}) in events


# --- the clear's successor is the only target -----------------------------------


def test_a_tab_whose_spawn_id_was_cleared_reports_its_successor(
        daemon, monkeypatch):
    from dark_army_daemon import origin
    import time
    d, _ = daemon
    term = type("T", (), {})()
    term.handle, term.session_id, term.exited = "h-1", "", False
    monkeypatch.setattr(d, "_mission_extras", lambda: [
        {"id": "t1", "handle": "h-1", "session_id": "spawn-id"}])
    monkeypatch.setattr(d._pty, "get", lambda h: term if h == "h-1" else None)
    monkeypatch.setattr(d._pty, "owns", lambda pid: "h-1" if pid == 77 else None)
    monkeypatch.setattr(type(d._pty), "connected", property(lambda self: True))
    monkeypatch.setattr(d._pty, "unbind", lambda sid: None)
    # The spawn id ended by /clear: only a tombstone is left, and it still
    # has a row on the snapshot.
    d._finished["spawn-id"] = {"stub": {"origin": origin.stamp("mission"),
                                        "pid": 77},
                               "finished_mono": time.monotonic()}
    d._agents_snapshot_cache = {"finished": [
        {"session_id": "spawn-id", "origin_by": "mission", "pid": 77,
         "started_at": 1.0},
    ], "sleeping": [
        {"session_id": "succ", "origin_by": "mission", "pid": 77,
         "started_at": 2.0}]}
    tabs = d._mission_tabs_snapshot()
    assert [t["session_id"] for t in tabs] == ["succ"]
