"""A Lead with nothing left closes, and a closed one opens again
(`docs/chief-agent.md`, *A new job starts afresh*). Fakes only."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from dark_army_daemon import api_server, chief, identity
from dark_army_daemon.api_server import ApiServer
from tests.test_lead_fresh_daemon import Fresh
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures

TEN = chief.IDLE_LEAD_SECONDS


class Rest(Fresh):
    def __init__(self, d, monkeypatch, tmp_path, tabs=None, **kw):
        tabs = tabs or {"main": "l1", "t2": "l2"}
        super().__init__(d, monkeypatch, tmp_path, tabs,
                         history=tuple(tabs.values()), **kw)
        self.closed = []

        async def close(tab, still=None):
            if still is not None and not still():
                return False, "work"
            self.closed.append(tab)
            self.tabs.pop(tab, None)
            return True, "closed"

        monkeypatch.setattr(d, "close_mission_tab", close)
        self.now = time.time()

    async def pass_at(self, after):
        self.d._lead_rest_pass(self.d._chief_state(), {}, self.now + after)
        await self.settle_rest()

    async def settle_rest(self):
        state = self.d._chief_state()
        if state.get("resting"):
            await asyncio.wait(list(state["resting"].values()))

    async def ten_minutes(self):
        await self.pass_at(0)
        await self.pass_at(TEN + 1)

    def rested(self):
        return [p for e, p in self.events if e == "lead_rested"]


@pytest.fixture
def world(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    return Rest(d, monkeypatch, tmp_path)


@pytest.mark.asyncio
async def test_a_lead_closes_by_itself_at_ten_minutes_and_not_at_nine(world):
    await world.pass_at(0)
    await world.pass_at(TEN - 60)
    assert world.closed == [] and world.wrapped == []
    await world.pass_at(TEN + 1)
    assert world.closed == ["t2"]
    assert world.rested() and world.rested()[-1]["act"] in ("closed",
                                                           "refreshed")


@pytest.mark.asyncio
async def test_the_main_tab_is_refreshed_not_closed(world):
    await world.ten_minutes()
    assert "main" not in world.closed and world.wrapped == ["l1"]
    assert {p["act"] for p in world.rested()} == {"closed", "refreshed"}


def _line(world):
    world.d._chief_state().setdefault("queued", {})["t2"] = [
        {"text": "x", "at": world.now, "conv": "l2"}]


def _card(world):
    world.card("cardone1", tab="t2")


def _permission(world):
    world.card("cardone1", tab="t2", coordinate=False, hold=True)


def _question(world):
    world.d._chief_state()["open_asks"].append(
        {"id": "a", "source": "delegate", "session_id": "l2"})


def _report(world):
    world.d._chief_state()["delegations"]["l2"] = {"at": world.now}


def _running(world):
    world.cats["l2"] = "running"


def _timer(world):
    world.d._lead_timer_set("l2")


def _person(world):
    world.d.note_person_typed("l2", "x")


def _watch(world):
    world.mp.setattr(world.d, "_delegate_parked", lambda sid: sid == "l2")


def _pressed(world):
    world.mp.setattr(world.d, "_lead_restarting",
                     lambda rec, now: True)


def _moving(world):
    world.mp.setattr(world.d, "_lead_moving", lambda sid: sid == "l2")


@pytest.mark.parametrize("hold", [
    _line, _card, _permission, _question, _report, _running, _timer, _person,
    _watch, _pressed, _moving])
@pytest.mark.asyncio
async def test_each_blocker_keeps_the_lead_open(world, monkeypatch, hold):
    world.mp = monkeypatch
    hold(world)
    world.now = time.time()
    await world.pass_at(0)
    await world.pass_at(30)
    await world.pass_at(TEN + 1)
    assert "t2" not in world.closed


@pytest.mark.asyncio
async def test_work_that_arrives_before_the_close_stops_it(world):
    await world.pass_at(0)
    world.d._lead_rest_pass(world.d._chief_state(), {}, world.now + TEN + 1)
    _line(world)
    await world.settle_rest()
    assert "t2" not in world.closed


@pytest.mark.asyncio
async def test_the_persons_opened_tab_stays(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Rest(d, monkeypatch, tmp_path, handed=False)
    await w.ten_minutes()
    assert w.closed == [] and w.wrapped == []


@pytest.mark.asyncio
async def test_nothing_happens_without_the_chief(world, monkeypatch):
    monkeypatch.setattr(world.d, "_chief_session_id", lambda: "")
    world.d._pty.connected = False
    world.d._pty.terminals = lambda: []
    await world.d._chief_pass(world.now)
    await world.d._chief_pass(world.now + TEN + 1)
    assert world.closed == [] and world.d._chief_state().get("rest_spells") == {}


@pytest.mark.asyncio
async def test_the_pass_wakes_itself_while_a_lead_is_quiet(world):
    await world.pass_at(0)
    state = world.d._chief_state()
    state["sid"] = "bob"
    wait = world.d._chief_wait_seconds(world.now + 60)
    assert wait is not None and wait <= TEN - 60 + 1


@pytest.mark.asyncio
async def test_a_terminal_that_is_not_a_leads_is_refused(
        daemon, monkeypatch, tmp_path):
    d, _ = daemon
    ok, detail = await d.close_mission_tab("nope")
    assert not ok


@pytest.mark.asyncio
async def test_close_asks_again_under_the_lock(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    d._mission = {"extras": [{"id": "t2", "handle": "h", "session_id": "l2"}]}

    class Pty:
        closed = []

        def get(self, handle):
            class T:
                exited = False
                session_id = ""
                name = "x"
            return T()

        async def close(self, handle):
            self.closed.append(handle)
            return True

    d._pty = Pty()
    monkeypatch.setattr(d, "_is_mission_terminal", lambda term: True)
    ok, _ = await d.close_mission_tab("t2", still=lambda: False)
    assert not ok and Pty.closed == []


def _open_tab(world, monkeypatch, sid="n1", tab="t9"):
    async def open_tab(**kw):
        world.tabs[tab] = sid
        world.cats[sid] = "waiting"
        world.d._agents_snapshot_cache["sleeping"].append(
            {"session_id": sid, "name": "Lead Agents - Ready",
             "last_text": "ready"})
        world.d._mission["extras"].append(
            {"id": tab, "handle": f"h-{tab}", "session_id": sid})
        return True, tab

    monkeypatch.setattr(world.d, "open_mission_tab", open_tab)


@pytest.mark.asyncio
async def test_a_closed_leads_name_opens_one_with_that_name_and_its_report(
        world, monkeypatch):
    world.d._chief_state()["rested"] = {"Bravo": "Left the sidebar half done."}
    _open_tab(world, monkeypatch)
    ok, detail = await world.hand(tab="Bravo", new_job=False)
    assert ok, detail
    assert "Bravo had closed" in detail
    await world.done()
    said = [t for s, t in world.texts() if s == "n1"]
    assert "Left the sidebar half done." in said[0] and "do the job" in said[1]
    assert world.d._identities.assigned()["n1"] == "Bravo"
    assert "Bravo" not in world.d._chief_state()["rested"]


@pytest.mark.asyncio
async def test_a_new_job_for_a_closed_lead_carries_no_handover(
        world, monkeypatch):
    world.d._chief_state()["rested"] = {"Bravo": "Old news."}
    _open_tab(world, monkeypatch)
    ok, detail = await world.hand(tab="Bravo")
    assert ok, detail
    await world.done()
    assert [s for s, _ in world.texts()] == ["n1"]
    assert "Old news." not in world.texts()[0][1]


@pytest.mark.asyncio
async def test_two_live_tabs_never_share_a_name(world):
    ids = world.d._identities
    assert not ids.claim_face("n9", "Bravo", {"Bravo"})
    assert ids.claim_face("n9", "Bravo", {"Alpha"})
    assert ids.assigned()["n9"] == "Bravo"
    assert not ids.claim_face("n8", "Nobody", set())
    assert not ids.claim_face("n8", "Cipher", set())
    assert "Bravo" in identity.LEAD_FACES


@pytest.mark.asyncio
async def test_the_fifth_lead_is_refused(daemon, monkeypatch, tmp_path):
    d, _ = daemon
    w = Rest(d, monkeypatch, tmp_path,
             {"main": "l1", "t2": "l2", "t3": "l3", "t4": "l4"})
    opened = AsyncMock()
    monkeypatch.setattr(d, "open_mission_tab", opened)
    ok, detail = await w.hand(tab="Delta")
    assert not ok and "no Lead Agents tab" in detail
    opened.assert_not_awaited()
    ok, detail = await w.hand(tab="abcd1234")
    assert not ok and "no Lead Agents tab" in detail


@pytest.mark.asyncio
async def test_a_look_starts_the_ten_minutes_again(world):
    await world.pass_at(0)
    world.d.__dict__.setdefault("_looked", {})["l2"] = world.now + TEN - 10
    await world.pass_at(TEN - 5)
    await world.pass_at(TEN + 1)
    assert "t2" not in world.closed
    world.d._looked.clear()                    # nobody has looked since
    await world.pass_at(3 * TEN)
    await world.pass_at(4 * TEN + 2)
    assert "t2" in world.closed


@pytest.mark.asyncio
async def test_a_live_terminal_stream_keeps_the_lead_open(world):
    world.d.lead_watch("h-t2", 1)
    world.d.lead_watch("h-t2", 1)
    world.d.lead_watch("h-t2", -1)
    await world.ten_minutes()
    await world.pass_at(3 * TEN)
    assert "t2" not in world.closed
    world.d.lead_watch("h-t2", -1)
    world.d._looked.clear()
    await world.pass_at(4 * TEN)
    await world.pass_at(5 * TEN + 1)
    assert "t2" in world.closed


@pytest.mark.asyncio
async def test_a_hidden_panes_desk_stream_does_not_keep_a_lead_open(
        world, monkeypatch):
    """The panel keeps the stream open while it is hidden."""
    server = ApiServer.__new__(ApiServer)
    server._daemon = world.d
    server._stream_writers = set()

    async def serve(*a, **k):
        await world.ten_minutes()              # still attached

    monkeypatch.setattr(api_server.terminal_stream, "serve", serve)
    monkeypatch.setattr(world.d, "terminal_attach",
                        lambda sid: ("h-t2", b"", False, ""))
    writer = MagicMock()
    writer.drain = AsyncMock()
    await server._serve_terminal_stream(
        SimpleNamespace(query="session=l2"), None, writer)
    assert "t2" in world.closed


@pytest.mark.asyncio
async def test_the_phones_stream_is_watched_while_attached(world, monkeypatch):
    server = ApiServer.__new__(ApiServer)
    server._daemon = world.d
    server._stream_writers = set()
    server._lan_streams = {}
    server._lan_replaced = {}
    frame = {"id": "s1", "body": {"session": "l2"}}
    monkeypatch.setattr(server, "_home_open",
                        lambda *a, **k: ("dev", b"k" * 32, frame))
    monkeypatch.setattr(server, "_bot_refusal", lambda *a: "")
    monkeypatch.setattr(server, "_lan_stream_input", lambda *a: None)
    seen = []

    async def serve(*a, **k):
        seen.append(dict(world.d._watched))

    monkeypatch.setattr(api_server.terminal_stream, "serve", serve)
    monkeypatch.setattr(api_server.terminal_stream, "SealedCodec",
                        lambda *a: None)
    monkeypatch.setattr(world.d, "terminal_attach",
                        lambda sid: ("h-t2", b"", False, ""))
    writer = MagicMock()
    writer.drain = AsyncMock()
    await server._serve_lan_terminal_stream(
        SimpleNamespace(body=b"x"), None, writer)
    assert seen == [{"h-t2": 1}] and world.d._watched == {}
