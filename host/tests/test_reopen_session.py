"""Open in terminal: an ended Grok session continued under its own id."""

import json
import time
from types import SimpleNamespace

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_daemon import dispatch, enrollment, ptyhost, terminal_app
from dark_army_daemon.api_server import ApiServer
from tests.test_adhoc_terminal import (  # noqa: F401  (fixtures used by name)
    _enrol, _stub_spawn, daemon, project)

SID = "01a2b3c8-c579-75a1-b9a1-52676ccef1c0"


def _end(d, cwd, provider="grok"):
    d._finished[SID] = {
        "stub": {"session_id": SID, "provider": provider, "cwd": str(cwd)},
        "finished_at": time.time(), "end_reason": "ended"}


def _owner(monkeypatch, root):
    monkeypatch.setattr(
        enrollment, "enrolled_owner",
        lambda p: str(root) if str(p).startswith(str(root)) else "")


def test_the_argv_resumes_by_id_and_takes_nothing_else():
    assert dispatch.reopen_argv("grok", "/bin/grok", SID, trusted=True) == [
        "/bin/grok", "--trust", "--resume", SID]
    assert dispatch.reopen_argv("grok", "/bin/grok", SID) == [
        "/bin/grok", "--resume", SID]
    for bad in ("", "--always-approve", "a title", SID.upper(), None):
        assert dispatch.reopen_argv("grok", "/bin/grok", bad) is None
    assert dispatch.reopen_argv("codex", "/bin/codex", SID) is None


@pytest.mark.asyncio
async def test_it_opens_in_dark_armys_own_terminal(daemon, project, monkeypatch):  # noqa: F811
    d, _ = daemon
    folder = project / ".worktrees" / "card-1"
    folder.mkdir(parents=True)
    _enrol(monkeypatch, project)
    _owner(monkeypatch, dispatch.normalise_root(str(project)))
    opened = []
    _stub_spawn(monkeypatch, opened)
    d.board_launcher = "terminal"   # the Terminal app choice does not apply here
    _end(d, folder)
    ok, detail = await d.reopen_finished_session(SID)
    assert ok, detail
    assert opened[0]["argv"][1:] == ["--trust", "--resume", SID]
    assert opened[0]["root"] == dispatch.normalise_root(str(folder))


@pytest.mark.asyncio
async def test_refusals_open_nothing(daemon, project, monkeypatch):  # noqa: F811
    d, _ = daemon
    _enrol(monkeypatch, project)
    _owner(monkeypatch, dispatch.normalise_root(str(project)))
    opened = []
    _stub_spawn(monkeypatch, opened)
    assert not (await d.reopen_finished_session(SID))[0]          # unknown
    _end(d, project, provider="claude")
    assert not (await d.reopen_finished_session(SID))[0]
    _end(d, project.parent)                                       # not enrolled
    assert not (await d.reopen_finished_session(SID))[0]
    _end(d, project)
    d._finished[SID]["end_reason"] = "evicted"                    # may be alive
    assert not (await d.reopen_finished_session(SID))[0]
    _end(d, project)
    d._session_states[SID] = {"state": "idle"}                    # live again
    assert await d.reopen_finished_session(SID) == (
        False, daemon_mod.REOPEN_LIVE_REFUSAL)
    del d._session_states[SID]
    d.board_dispatch_enabled = False
    assert not (await d.reopen_finished_session(SID))[0]
    assert opened == []


@pytest.mark.parametrize("change,offered", [
    ({}, True), ({"provider": "claude"}, False), ({"cwd": ""}, False),
    ({"alive": True}, False), ({"end_reason": "evicted"}, False)])
def test_the_offer(daemon, change, offered):  # noqa: F811
    d, _ = daemon
    stub = {"_category": "finished", "alive": False, "end_reason": "ended",
            "provider": "grok", "cwd": "/p", **change}
    assert d._finished_reopenable(stub) is offered


def test_the_verb_is_the_desks_alone():
    assert "reopen_session" not in ApiServer.LAN_ACTIONS
    assert "reopen_session" not in ApiServer.REMOTE_ACTIONS

    class Req:
        path, method = "/api/action", "POST"

        def json(self):
            return json.loads('{"action": "reopen_session", "session_id": "x"}')

    api = ApiServer.__new__(ApiServer)
    api._authorised = lambda _r: False
    assert api._reopen_request(Req()) is None
    api._authorised = lambda _r: True
    assert api._reopen_request(Req()) == "x"


@pytest.mark.parametrize("owner,inherited", [("Terminal", False), ("python3.15", True)])
def test_an_inherited_terminal_stamp_is_not_a_terminal_window(
        monkeypatch, owner, inherited):
    """A session on another program's pty has no tab: Jump used to be offered
    and then find nothing."""
    class Proc:
        def __init__(self, pid, tty, name, parent=None):
            self.pid, self._t, self._n, self._p = pid, tty, name, parent

        def terminal(self): return self._t
        def name(self): return self._n
        def parent(self): return self._p

    top = Proc(50, None, owner)
    leaf = Proc(70, "/dev/ttys001", "grok", Proc(60, "/dev/ttys001", "zsh", top))
    monkeypatch.setattr(terminal_app.psutil, "Process", lambda pid: leaf)
    assert terminal_app._inherited_only(70) is inherited


def test_only_the_projects_own_checkout_is_trusted(tmp_path):
    root = tmp_path / "proj"
    (root / ".git" / "worktrees" / "c1").mkdir(parents=True)
    (root / "src").mkdir()
    card = root / ".worktrees" / "c1"
    card.mkdir(parents=True)
    (card / ".git").write_text(f"gitdir: {root}/.git/worktrees/c1\n")
    clone = root / "vendor" / "x"
    (clone / ".git").mkdir(parents=True)
    (clone / "deep").mkdir()
    module = root / "sub"
    module.mkdir()
    (module / ".git").write_text("gitdir: ../.git/modules/sub\n")
    for ok in (root, root / "src", card):
        assert dispatch.same_checkout(str(ok), str(root)), ok
    for no in (clone, clone / "deep", module, tmp_path):
        assert not dispatch.same_checkout(str(no), str(root)), no


def _term(host, handle, sid="", exited=False):
    host._terms[handle] = SimpleNamespace(
        handle=handle, session_id=sid, exited=exited)
    if sid:
        host._by_session[sid] = handle


def test_a_reopened_session_shows_its_new_terminal_not_the_dead_one():
    host = ptyhost.PtyHost()
    host.persist = False
    _term(host, "old", SID, exited=True)
    _term(host, "new")
    assert host.rename_to("new", SID)
    assert host.for_session(SID) == "new"
    assert host._terms["old"].session_id == ""
    _term(host, "third")
    assert not host.rename_to("third", SID)       # "new" is still running
    assert host.for_session(SID) == "new"


@pytest.mark.asyncio
async def test_the_press_names_the_terminal_and_a_second_is_refused(
        daemon, project, monkeypatch):  # noqa: F811
    d, _ = daemon
    _enrol(monkeypatch, project)
    _owner(monkeypatch, dispatch.normalise_root(str(project)))
    opened = []
    _stub_spawn(monkeypatch, opened)
    d._pty.persist = False
    _term(d._pty, "h1")
    monkeypatch.setattr(d._pty, "owns", lambda pid: "h1")
    _end(d, project)
    d._grok_ended.add(SID)
    assert (await d.reopen_finished_session(SID))[0]
    assert d._pty.for_session(SID) == "h1"
    assert SID not in d._grok_ended
    assert await d.reopen_finished_session(SID) == (
        False, daemon_mod.REOPEN_LIVE_REFUSAL)
    assert len(opened) == 1
    # Its first hook is a reload, never a turn in flight.
    d._step_session_start(SID, SimpleNamespace(now=time.time(), source="load"))
    assert d._session_states[SID].get("turn_closed") is True
