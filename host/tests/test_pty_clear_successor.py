# host/tests/test_pty_clear_successor.py
"""`/clear` keeps the process and changes the session id. The terminal Dark
Army opened must follow the live successor, never the finished predecessor.

The bug this pins (6 Dec 2026): the old id's *Recently finished* row carried
the same pid as the live successor, so `_pty_handle_for` named the pane after
the finished row on every frame — the live row lost its terminal and its Jump,
and the stale name, persisted in the broker, survived a restart. A real
`PtyHost` on a real child (`persist` is off under pytest).
"""

import time

import pytest

from dark_army_daemon.daemon import BobDaemon


@pytest.fixture
def daemon(tmp_path):
    return BobDaemon(sessions_path=tmp_path / "sessions.json")


async def _start(d, tmp_path):
    ok, detail, pid = await d._pty.start(
        str(tmp_path), ["/bin/sh", "-c", "sleep 5"], "agent")
    assert ok, detail
    return pid, d._pty.owns(pid)


def _live(d, sid, pid):
    d._session_states[sid] = {"state": "working", "pid": pid,
                              "last_event": time.time()}
    return {"session_id": sid, "kind": "interactive", "_category": "running"}


@pytest.mark.asyncio
async def test_a_finished_row_never_names_the_terminal_by_its_pid(
        daemon, tmp_path, monkeypatch):
    d = daemon
    pid, handle = await _start(d, tmp_path)
    try:
        monkeypatch.setattr(d, "_roster_pid", lambda sid: pid)
        old = {"session_id": "s-old", "kind": "interactive",
               "_category": "finished"}
        assert d._pty_handle_for("s-old", old) is None
        assert d._pty.get(handle).session_id == ""
        new = _live(d, "s-new", pid)
        assert d._pty_handle_for("s-new", new) == handle
        # The finished row asks again on the next frame: it stays off.
        assert d._pty_handle_for("s-old", old) is None
        assert d._pty.get(handle).session_id == "s-new"
    finally:
        await d._pty.close(handle)


@pytest.mark.asyncio
async def test_a_name_left_on_a_forgotten_session_moves_to_the_successor(
        daemon, tmp_path):
    """The repair: the name a missed unbind left behind (or the broker kept
    across a restart) goes to the live row that is the terminal's own child."""
    d = daemon
    pid, handle = await _start(d, tmp_path)
    try:
        assert d._pty.bind(handle, "s-old")      # forgotten: not in states
        new = _live(d, "s-new", pid)
        assert d._pty_handle_for("s-new", new) == handle
        assert d._pty.get(handle).session_id == "s-new"
        assert d._pty.for_session("s-old") is None
    finally:
        await d._pty.close(handle)


@pytest.mark.asyncio
async def test_a_name_held_by_a_live_session_is_never_taken(daemon, tmp_path):
    d = daemon
    pid, handle = await _start(d, tmp_path)
    try:
        assert d._pty.bind(handle, "s-old")
        _live(d, "s-old", pid)                    # still held by Dark Army
        new = _live(d, "s-new", pid)
        assert d._pty_handle_for("s-new", new) is None
        assert d._pty.get(handle).session_id == "s-old"
    finally:
        await d._pty.close(handle)


@pytest.mark.asyncio
async def test_a_descendant_or_background_row_never_takes_a_stale_name(
        daemon, tmp_path, monkeypatch):
    d = daemon
    pid, handle = await _start(d, tmp_path)
    try:
        assert d._pty.bind(handle, "s-old")
        # A background agent of the same pid: refused by kind.
        bg = _live(d, "s-bg", pid)
        bg["kind"] = "background"
        assert d._pty_handle_for("s-bg", bg) is None
        # A descendant process (another pid the terminal owns): refused.
        monkeypatch.setattr(d._pty, "owns", lambda p: handle)
        child = _live(d, "s-child", pid + 100000)
        assert d._pty_handle_for("s-child", child) is None
        assert d._pty.get(handle).session_id == "s-old"
    finally:
        await d._pty.close(handle)
