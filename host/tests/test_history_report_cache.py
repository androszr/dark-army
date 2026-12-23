"""`/api/history`'s aggregate is cached 30 s per (range, root, day), single-flight."""
import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import api_server as api_mod, history
from dark_army_daemon.api_server import ApiServer


class FakeStore:
    def __init__(self, gate=None):
        self.calls = 0
        self.gate = gate
        self.sessions = 0

    def totals(self, days):
        self.calls += 1
        if self.gate is not None:
            self.gate.wait(30)
        return {"days": days}

    def by_agent(self, days):
        return []

    def skill_costs(self, days, skill=None):
        return {"skills": []}

    def daily_report(self, days):
        return []

    def by_project(self, days):
        return []

    by_model = waiting_summary = limits_report = hourly_report = by_project
    context_pressure = by_project

    def recent_sessions(self, days, limit=50):
        return []

    def top_dispatches(self, days):
        return []

    def session_record(self, sid):
        self.sessions += 1
        return {"id": sid}


def make(store):
    daemon = SimpleNamespace(_history=store)
    return ApiServer(daemon, port=0)


def req(query):
    return SimpleNamespace(query=query)


@pytest.fixture
def clock(monkeypatch):
    now = {"mono": 1000.0}
    # A shim, not `time.monotonic` itself: the event loop reads that one.
    shim = SimpleNamespace(monotonic=lambda: now["mono"], time=time.time)
    monkeypatch.setattr(api_mod, "time", shim)
    return now


async def ask(srv, query="range=30d"):
    status, _ctype, body = await srv._history_report(req(query))
    return status, body


@pytest.mark.asyncio
async def test_second_identical_request_is_served_from_cache(clock):
    store = FakeStore()
    srv = make(store)
    a = await ask(srv)
    b = await ask(srv)
    assert a == b and a[0] == 200 and store.calls == 1


@pytest.mark.asyncio
async def test_other_range_root_or_day_recomputes(clock, monkeypatch):
    store = FakeStore()
    srv = make(store)
    await ask(srv, "range=30d")
    await ask(srv, "range=7d")
    await ask(srv, "range=30d&root=/x")
    assert store.calls == 3
    monkeypatch.setattr(history, "local_day", lambda ts: "2999-01-01")
    await ask(srv, "range=30d")
    assert store.calls == 4


@pytest.mark.asyncio
async def test_expires_after_thirty_seconds(clock):
    store = FakeStore()
    srv = make(store)
    await ask(srv)
    clock["mono"] += 29
    await ask(srv)
    assert store.calls == 1
    clock["mono"] += 2
    await ask(srv)
    assert store.calls == 2


@pytest.mark.asyncio
async def test_concurrent_identical_requests_compute_once(clock):
    gate = threading.Event()
    store = FakeStore(gate)
    srv = make(store)
    tasks = [asyncio.ensure_future(ask(srv)) for _ in range(5)]
    await asyncio.sleep(0.05)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert store.calls == 1
    assert len({r[1] for r in results}) == 1


@pytest.mark.asyncio
async def test_session_branch_and_errors_are_not_cached(clock):
    store = FakeStore()
    srv = make(store)
    await ask(srv, "session=abc")
    await ask(srv, "session=abc")
    assert store.sessions == 2
    assert (await ask(srv, "range=bogus"))[0] == 400
    closed = make(None)
    s1 = json.loads((await ask(closed))[1])
    assert s1["available"] is False
    closed._daemon._history = store
    assert json.loads((await ask(closed))[1])["available"] is True


@pytest.mark.asyncio
async def test_cache_is_bounded_and_evicts_oldest(clock):
    store = FakeStore()
    srv = make(store)
    for i in range(ApiServer.HISTORY_REPORT_CACHE_MAX + 4):
        await ask(srv, f"range=30d&root=/r{i}")
    assert len(srv._history_report_cache) == ApiServer.HISTORY_REPORT_CACHE_MAX
    before = store.calls
    await ask(srv, "range=30d&root=/r0")  # evicted
    assert store.calls == before + 1
