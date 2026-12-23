# host/tests/test_lead_handoff_clear_confirm.py
"""A hand-off that needs a `/clear` first is typed only once the clear has
been seen (`docs/chief-agent.md`, *dark_army_delegate*).

21 Dec 2026: the Chief Agent handed work to Bravo while Bravo was stopped on
its usage limit. The `/clear` was typed and never ran, the success of "the
Enter byte was written" was taken for a clear, and the hand-off was typed
behind the unsent `/clear`. A tab on its limit is no longer free, a clear has
to show itself (the tab's successor) within `CLEAR_CONFIRM_SECONDS`, and when
it does not the line is wiped and the hand-off goes to another Lead."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest

from dark_army_daemon import chief
from dark_army_daemon.daemon import BobDaemon
from tests.test_chief_agent import _pool
from tests.test_mission_control import checkout, daemon  # noqa: F401 — fixtures
from tests.test_terminal_line_enter import FakePty, _screen_accepting_paste

LIMIT_CARD = {"hook": "StopFailure", "error_kind": "rate_limit"}


class _Term:
    exited = False
    session_id = ""
    name = ""


class _FakePty:
    """Just enough of the host: every write is recorded by handle."""

    def __init__(self):
        self.writes = []

    def for_session(self, sid):
        return None

    def get(self, handle):
        return _Term() if handle else None

    def write(self, handle, text="", data=None):
        self.writes.append((handle, text))
        return True


class _World:
    """The tabs, their categories and rows, the wrap-up that does (or does
    not) clear them, and what was typed."""

    def __init__(self, d, monkeypatch, tabs, *, history=(), clears=()):
        self.d = d
        self.tabs = tabs
        self.cats = {sid: "waiting" for sid in tabs.values()}
        self.names = {sid: "Fix the bug" for sid in history}
        self.prompts = {}
        self.clears = set(clears)             # tabs whose clear takes
        self.wrapped = []
        self.successors = {}
        _pool(d, monkeypatch, tabs, self.cats, self.names)
        monkeypatch.setattr(d, "_prompts_by_session", lambda: self.prompts)
        d._pty = _FakePty()
        d._mission = {"handle": "h-main", "session_id": tabs.get("main", ""),
                      "extras": [{"id": t, "handle": f"h-{t}",
                                  "session_id": sid}
                                 for t, sid in tabs.items() if t != "main"]}
        self.reply = AsyncMock(return_value=(True, ""))
        monkeypatch.setattr(d, "reply_to_session", self.reply)
        monkeypatch.setattr(d, "wrap_up_session", self._wrap)
        self.events = []
        monkeypatch.setattr(d, "track_event",
                            lambda event, props=None, **kw: self.events.append(
                                (event, dict(props or {}))) or True)
        monkeypatch.setattr(chief, "CLEAR_CONFIRM_SECONDS", 0.05)
        real_sleep = asyncio.sleep
        monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0.005))

    async def _wrap(self, sid, still=None):
        self.wrapped.append(sid)
        tab = next(t for t, s in self.tabs.items() if s == sid)
        if tab in self.clears:
            new = sid + "b"
            self.tabs[tab] = new
            self.cats[new] = "waiting"
        return True, ""

    def typed_to(self):
        return [c.args[0] for c in self.reply.await_args_list]

    async def settle(self):
        """Wait for every delivery task the hand-off started, in order."""
        for _ in range(10):
            pending = [t for t in self.d._chief_state()["pending"].values()
                       if isinstance(t, asyncio.Future)]
            if not pending:
                return
            await asyncio.wait(pending, timeout=30)
            await asyncio.sleep(0.01)


def test_a_tab_stopped_on_its_limit_is_not_free(daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1"})
    assert d._delegate_ready("l1") and d._delegate_ready("l1", addressed=True)
    d._active_notifications = {"l1": dict(LIMIT_CARD)}
    assert not d._delegate_ready("l1")
    assert not d._delegate_ready("l1", addressed=True)
    entry = {"tab": "main", "session_id": "l1", "label": "tab main"}
    assert "usage limit" in d._delegate_state_words(entry)
    d._active_notifications = {}
    assert d._delegate_ready("l1") and d._delegate_ready("l1", addressed=True)
    assert w.wrapped == []


@pytest.mark.asyncio
async def test_a_limit_stopped_tab_is_passed_over_for_the_next_free_one(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1", "t2": "l2"}, history=["l1"])
    d._active_notifications = {"l1": dict(LIMIT_CARD)}
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    assert w.typed_to() == ["l2"] and w.wrapped == []


@pytest.mark.asyncio
async def test_a_confirmed_clear_delivers_to_the_successor_only(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1"}, history=["l1"],
               clears=["main"])
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    assert w.typed_to() == ["l1b"]
    assert d._pty.writes == []
    assert [e for e, _ in w.events] == ["lead_job_started"]


@pytest.mark.asyncio
async def test_an_unconfirmed_clear_wipes_once_and_reaches_another_lead(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1", "t2": "l2"},
               history=["l1", "l2"], clears=["t2"])
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    assert d._pty.writes == [("h-main", "\x15")]
    assert w.typed_to() == ["l2b"] and "l1" not in w.typed_to()
    assert ("chief_clear_unconfirmed",
            {"outcome": "rerouted", "wiped": True}) in w.events


@pytest.mark.asyncio
async def test_an_unconfirmed_clear_with_nobody_free_opens_one_more_tab(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1"}, history=["l1"])

    async def open_tab(**kw):
        w.tabs["t9"] = "n1"
        w.cats["n1"] = "waiting"
        d._agents_snapshot_cache["sleeping"].append(
            {"session_id": "n1", "name": "Lead Agents - Ready",
             "last_text": "ready"})
        return True, "t9"

    monkeypatch.setattr(d, "open_mission_tab", open_tab)
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    assert w.typed_to() == ["n1"]
    assert ("chief_clear_unconfirmed",
            {"outcome": "opened", "wiped": True}) in w.events


@pytest.mark.asyncio
async def test_an_unconfirmed_clear_with_every_tab_busy_joins_the_shortest_line(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch,
               {"main": "l1", "t2": "l2", "t3": "l3", "t4": "l4"},
               history=["l1"])
    for sid in ("l2", "l3", "l4"):
        w.cats[sid] = "running"
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    # Joined an untied line (a free Lead may take it from there), and was
    # never typed into the tab that did not clear.
    assert w.typed_to() == []
    assert ("chief_clear_unconfirmed",
            {"outcome": "queued", "wiped": True}) in w.events


@pytest.mark.asyncio
async def test_an_unconfirmed_clear_with_no_other_lead_goes_back_in_words(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1"}, history=["l1"])
    monkeypatch.setattr(d, "open_mission_tab",
                        AsyncMock(return_value=(False, "no room")))
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    lines = d._chief_state()["lines"]
    assert len(lines) == 1 and "do X" in lines[0] and "did not clear" in lines[0]
    assert w.typed_to() == []
    assert ("chief_clear_unconfirmed",
            {"outcome": "returned", "wiped": True}) in w.events


@pytest.mark.asyncio
async def test_an_unconfirmed_clear_over_a_dialog_is_not_wiped(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1", "t2": "l2"},
               history=["l1", "l2"], clears=["t2"])
    real = w._wrap

    async def wrap(sid, still=None):
        if sid == "l1":
            w.prompts["l1"] = {"tool": "Bash"}      # a dialog opens meanwhile
        return await real(sid)

    monkeypatch.setattr(d, "wrap_up_session", wrap)
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    assert d._pty.writes == []
    assert w.typed_to() == ["l2b"]
    assert ("chief_clear_unconfirmed",
            {"outcome": "rerouted", "wiped": False}) in w.events


@pytest.mark.asyncio
async def test_an_unconfirmed_second_clear_goes_back_to_the_chief_not_round_again(
        daemon, monkeypatch):
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1", "t2": "l2"},
               history=["l1", "l2"])
    open_tab = AsyncMock(return_value=(True, "t9"))
    monkeypatch.setattr(d, "open_mission_tab", open_tab)
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    await w.settle()
    assert d._pty.writes == [("h-main", "\x15"), ("h-t2", "\x15")]
    assert w.typed_to() == [] and open_tab.await_count == 0
    assert [e[1]["outcome"] for e in w.events] == ["rerouted", "returned"]
    assert len(d._chief_state()["lines"]) == 1


def test_a_multiline_hand_off_after_a_clear_is_typed_as_it_is(
        tmp_path, monkeypatch):
    """The bytes Dark Army writes: the original line feeds, no `<br>`, no
    bracketed-paste fence, and the Enter as its own write."""
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    d._pty = FakePty()
    _screen_accepting_paste(d)
    monkeypatch.setattr(d, "_session_provider", lambda sid: "claude")

    async def sleep(seconds):
        return None

    monkeypatch.setattr("dark_army_daemon.daemon.asyncio.sleep", sleep)
    text = "First paragraph.\n\nSecond paragraph,\nwith a break."
    ok, _ = asyncio.run(d._terminal_line_input("h-1", text, "s-1"))
    assert ok
    writes = [e[1] for e in d._pty.events if e[0] == "write"]
    assert writes == [text, "\r"]
    assert "<br>" not in "".join(writes) and "\x1b[200~" not in "".join(writes)


@pytest.mark.asyncio
async def test_a_late_successor_is_never_wiped_over_unconfirmed(
        daemon, monkeypatch):
    """The clear lands while the wipe waits for the pty lock: the tab now
    wears its successor, so no Ctrl-U is written."""
    from dark_army_daemon import session_io
    d, _store = daemon
    w = _World(d, monkeypatch, {"main": "l1", "t2": "l2"},
               history=["l1", "l2"], clears=["t2"])
    lock = session_io._pty_lock("h-main")
    await lock.acquire()
    ok, detail = await d.chief_delegate("bob", "mission", "do X")
    assert ok, detail
    for _ in range(2000):                  # past the deadline, wipe waiting
        if lock._waiters:
            break
        await asyncio.sleep(0)
    assert lock._waiters
    w.tabs["main"] = "l1b"                 # the clear lands late
    w.cats["l1b"] = "waiting"
    lock.release()
    await w.settle()
    assert d._pty.writes == []
    assert w.typed_to() == ["l2b"]
