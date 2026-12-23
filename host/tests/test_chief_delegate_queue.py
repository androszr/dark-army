"""A hand-off to a named, busy tab waits in that tab's line and goes out
when the tab finishes (`docs/chief-agent.md`, *dark_army_delegate*).

20 Dec 2026: the busy tab refused "still busy; try again", the Chief Agent told the
person the work was queued, and nothing was queued anywhere."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures


def _fast(monkeypatch):
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))


async def _until(cond, tries: int = 20000):
    for _ in range(tries):
        if cond():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition never held")


@pytest.mark.asyncio
async def test_a_busy_named_tab_queues_and_delivers_when_it_finishes(
        daemon, monkeypatch):
    d, _store = daemon
    cats = {"l1": "running"}
    _pool(d, monkeypatch, {"main": "l1"}, cats)
    monkeypatch.setattr(d, "_reconciled_categories", lambda: dict(cats))
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    _fast(monkeypatch)
    ok, detail = await d.chief_delegate("bob", "mission", "add enrolling",
                                        tab="main")
    assert ok and "busy" in detail and "moment it finishes" in detail
    ok, detail = await d.chief_delegate("bob", "mission", "and unenrolling",
                                        tab="main")
    assert ok and "1 ahead" in detail
    state = d._chief_state()
    assert len(state["queued"]["main"]) == 2
    for _ in range(20):
        await asyncio.sleep(0)
    assert not reply.await_count                   # still working
    # The tab with queued work is not free for an unnamed hand-off either.
    assert not d._delegate_free({"tab": "main", "session_id": "l1"})
    cats["l1"] = "waiting"
    await _until(lambda: reply.await_count == 1)
    assert reply.await_args.args[0] == "l1"
    assert "add enrolling" in reply.await_args.args[1]
    # The second waits for the first's answer to be taken for the Chief Agent.
    for _ in range(20):
        await asyncio.sleep(0)
    assert reply.await_count == 1
    state["delegations"].pop("l1")
    await _until(lambda: reply.await_count == 2)
    assert "and unenrolling" in reply.await_args.args[1]
    await _until(lambda: "main" not in state["queue_tasks"])
    assert "main" not in state["queued"]
    assert not state["lines"]


@pytest.mark.asyncio
async def test_a_line_that_never_clears_tells_bob(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)
    monkeypatch.setattr(chief, "QUEUED_WAIT_SECONDS", 0)
    ok, _detail = await d.chief_delegate("bob", "mission", "x", tab="main")
    assert ok
    state = d._chief_state()
    await state["queue_tasks"]["main"]
    assert not reply.await_count
    assert any("did not get 1 waiting hand-off" in line
               for line in state["lines"])
    assert state["urgent"]


@pytest.mark.asyncio
async def test_a_fresh_hand_off_outlives_the_line_it_joined(daemon, monkeypatch):
    """Only the hand-off that waited too long goes back; the one that joined
    later keeps its own time."""
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "reply_to_session", AsyncMock(return_value=(True, "")))
    _fast(monkeypatch)
    loop = asyncio.get_running_loop()
    with monkeypatch.context() as clock:
        clock.setattr(loop, "time", _leaping(loop.time))
        for words in ("old", "fresh"):
            ok, _ = await d.chief_delegate("bob", "mission", words, tab="main")
            assert ok
        state = d._chief_state()
        line = state["queued"]["main"]
        line[0]["at"] -= chief.QUEUED_WAIT_SECONDS + 1
        await _until(lambda: len(line) == 1)
        for _ in range(20):
            await asyncio.sleep(0)
        assert "fresh" in line[0]["text"]
        task = state["queue_tasks"]["main"]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _leaping(real):
    """A loop clock that runs an hour a look: the delivery task is old at once."""
    looks = iter(range(10 ** 9))
    return lambda: real() + 3600 * next(looks)


@pytest.mark.asyncio
async def test_a_full_line_refuses(daemon, monkeypatch):
    d, _store = daemon
    _pool(d, monkeypatch, {"main": "l1"}, {"l1": "running"})
    monkeypatch.setattr(d, "_delegate_queued", AsyncMock())
    for n in range(chief.MAX_QUEUED_PER_TAB):
        ok, _ = await d.chief_delegate("bob", "mission", f"m{n}", tab="main")
        assert ok
    ok, detail = await d.chief_delegate("bob", "mission", "one more",
                                        tab="main")
    assert not ok and "waiting" in detail
