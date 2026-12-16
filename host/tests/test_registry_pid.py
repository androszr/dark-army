"""A session stopped on a question across a restart keeps its pid.

`session_store` drops every pid on read and `claude agents --json` lists only
some sessions, so a session parked on an `AskUserQuestion` (which fires no hook
until answered) came back pid-less: `can_type` went false and the panel drew
its answers as captions. `_ensure_session_pid` now adopts Claude's registry
pid, verified against the process table (16 Dec 2026)."""

from types import SimpleNamespace

import psutil

from dark_army_daemon import pid_resolver
from dark_army_daemon.daemon import BobDaemon


def _daemon(states, registry):
    d = BobDaemon.__new__(BobDaemon)
    d._session_states = states
    d._agent_records = {}
    d._grok_records = {}
    d._registry_memo = (0.0, registry)
    return d


class _Proc:
    def __init__(self, pid, name="claude", cmd=("claude",)):
        self.pid = pid
        self._name = name
        self._cmd = list(cmd)

    def name(self):
        return self._name

    def cmdline(self):
        return self._cmd


def _procs(monkeypatch, table):
    def make(pid):
        if pid not in table:
            raise psutil.NoSuchProcess(pid)
        return table[pid]
    monkeypatch.setattr(psutil, "Process", make)
    monkeypatch.setattr(pid_resolver, "looks_like_session",
                        lambda comm, cmd, provider=None: comm == "claude")


def test_a_pidless_session_adopts_its_registry_pid(monkeypatch):
    st = {"state": "waiting", "provider": "claude"}
    d = _daemon({"s1": st}, {"s1": SimpleNamespace(pid=30694)})
    _procs(monkeypatch, {30694: _Proc(30694)})
    assert d._ensure_session_pid("s1", st) == 30694
    assert st["pid"] == 30694


def test_a_recycled_registry_pid_is_refused_and_asked_once(monkeypatch):
    st = {"state": "waiting", "provider": "claude"}
    d = _daemon({"s1": st}, {"s1": SimpleNamespace(pid=555)})
    calls = []
    _procs(monkeypatch, {555: _Proc(555, name="Dock", cmd=("Dock",))})
    real = psutil.Process

    def counting(pid):
        calls.append(pid)
        return real(pid)
    monkeypatch.setattr(psutil, "Process", counting)
    assert d._ensure_session_pid("s1", st) is None
    assert d._ensure_session_pid("s1", st) is None
    assert calls == [555]
    assert "pid" not in st


def test_a_pid_another_session_holds_is_not_adopted(monkeypatch):
    other = {"state": "working", "provider": "claude", "pid": 777}
    st = {"state": "waiting", "provider": "claude"}
    d = _daemon({"a": other, "s1": st}, {"s1": SimpleNamespace(pid=777)})
    _procs(monkeypatch, {777: _Proc(777)})
    assert d._ensure_session_pid("s1", st) is None


def test_no_registry_memo_and_other_providers_adopt_nothing(monkeypatch):
    _procs(monkeypatch, {1234: _Proc(1234)})
    st = {"state": "waiting", "provider": "claude"}
    d = _daemon({"s1": st}, {"s1": SimpleNamespace(pid=1234)})
    d._registry_memo = None
    assert d._ensure_session_pid("s1", st) is None
    codex = {"state": "waiting", "provider": "codex"}
    d = _daemon({"s1": codex}, {"s1": SimpleNamespace(pid=1234)})
    assert d._ensure_session_pid("s1", codex) is None


def test_a_hook_pid_still_wins(monkeypatch):
    _procs(monkeypatch, {1234: _Proc(1234)})
    st = {"state": "waiting", "provider": "claude", "pid": 42}
    d = _daemon({"s1": st}, {"s1": SimpleNamespace(pid=1234)})
    assert d._ensure_session_pid("s1", st) == 42
