"""The panel wrap-up button closes the terminal tab rather than typing /clear.

A new verb, a new flag, a new route. wrap_up_session is left typing /clear as
the fallback behind `wrap_up_or_close_session`, which is what the `wrap_up` API
action — sent only by stale close-out.sh copies — now reaches.
"""
import asyncio
import inspect
from pathlib import Path

import pytest

from tests.typing_seam import foreign_terminal
from dark_army_daemon.codex_rollouts import CodexProcessIdentity, CodexRecord
from dark_army_daemon.daemon import BobDaemon


def _daemon(monkeypatch, closed=None, result=None):
    vr = foreign_terminal(monkeypatch)

    async def _close(pid, tty):
        if closed is not None:
            closed.append((pid, tty))
        return result

    monkeypatch.setattr(vr, "close_terminal", _close)
    daemon = BobDaemon(headless=True)
    daemon._session_states["s1"] = {"pid": 4242, "last_event": 0}
    return daemon


def _codex_record(thread_id, *, match_kind="explicit_resume",
                  parent_thread_id="", pid=4242):
    identity = None
    if match_kind:
        identity = CodexProcessIdentity(
            pid=pid, executable="/usr/local/bin/codex", cwd="/code/bob",
            create_time=1.0, argv=("codex", "resume", thread_id),
            match_kind=match_kind,
        )
    return CodexRecord(
        session_id=f"codex:{thread_id}", thread_id=thread_id,
        path=Path(f"{thread_id}.jsonl"), cwd="/code/bob",
        pid=pid, process_identity=identity,
        parent_thread_id=parent_thread_id,
        originator="codex-tui", source_kind="cli", thread_source="user",
        revision=(10, 20), last_event=1.0,
    )


def test_a_permission_prompt_blocks_the_close(monkeypatch):
    closed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True})
    monkeypatch.setattr(daemon, "_prompts_by_session",
                        lambda: {"s1": {"request_id": "r1"}})
    ok, detail = asyncio.run(daemon.close_session_terminal("s1"))
    assert ok is False and "permission prompt" in detail
    assert closed == []


def test_no_pid_comes_back_as_a_person_readable_refusal(monkeypatch):
    daemon = _daemon(monkeypatch, result={"matched": True, "closed": True})
    daemon._session_states["s2"] = {"last_event": 0}
    ok, detail = asyncio.run(daemon.close_session_terminal("s2"))
    assert ok is False
    assert detail == "Dark Army has no process on record for this session."
    assert "no pid" not in detail


def test_no_matching_window_comes_back_as_a_person_readable_refusal(monkeypatch):
    daemon = _daemon(monkeypatch, result=None)
    ok, detail = asyncio.run(daemon.close_session_terminal("s1"))
    assert ok is False
    assert detail == ("Dark Army did not start this session's terminal, "
                      "so it cannot close it.")
    assert "0.1.9" not in detail


def test_a_claude_row_is_dismissed_and_forgotten_as_closed(monkeypatch):
    closed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True,
                                           "terminalName": "claude"})
    daemon._active_notifications["s1"] = {"session_id": "s1",
                                          "message": "waiting for you"}
    ok, detail = asyncio.run(daemon.close_session_terminal("s1"))
    assert (ok, detail) == (True, "")
    assert closed == [(4242, "")]
    assert "s1" not in daemon._session_states
    assert "s1" not in daemon._active_notifications
    assert daemon._finished["s1"]["end_reason"] == "closed"


def test_a_grok_leader_pid_is_refused_and_nothing_is_closed(monkeypatch):
    from dark_army_daemon import daemon as daemon_mod

    closed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True})
    daemon._session_states["grok-1"] = {
        "pid": 111, "last_event": 0, "provider": "grok", "state": "idle",
    }
    monkeypatch.setattr(daemon, "_ensure_session_pid", lambda sid, st: 111)
    monkeypatch.setattr(daemon_mod, "_grok_session_pid_ok", lambda pid: False)
    ok, detail = asyncio.run(daemon.close_session_terminal("grok-1"))
    assert ok is False
    assert detail == "Dark Army has no process on record for this session."
    assert closed == []
    assert "grok-1" in daemon._session_states


@pytest.mark.asyncio
async def test_a_codex_explicit_resume_row_closes_the_matched_pid(monkeypatch):
    """The snapshot pid is not aimed at — Stop's live process is. Hide waits
    until that pid is gone, or a shutdown flush restores the row."""
    from types import SimpleNamespace

    vr = foreign_terminal(monkeypatch)
    from dark_army_daemon import codex_rollouts

    closed = []
    confirmed = []
    matched = []

    async def _close(pid, tty):
        closed.append((pid, tty))
        return {"matched": True, "closed": True, "terminalName": "codex"}

    async def _confirm(session_id, identity, reason="stopped"):
        confirmed.append((session_id, identity, reason))

    def _match(record, identity, destructive=False, records=None):
        matched.append({"destructive": destructive, "pid": identity.pid})
        return SimpleNamespace(pid=5555)

    monkeypatch.setattr(vr, "close_terminal", _close)
    monkeypatch.setattr(codex_rollouts, "matching_process_identity", _match)
    daemon = BobDaemon(headless=True)
    monkeypatch.setattr(daemon, "_confirm_codex_stop", _confirm)
    record = _codex_record("abc", match_kind="explicit_resume", pid=4242)
    daemon._codex_records[record.session_id] = record
    daemon._active_notifications[record.session_id] = {
        "session_id": record.session_id, "message": "waiting for you",
    }
    ok, detail = await daemon.close_session_terminal(record.session_id)
    await asyncio.sleep(0)
    assert (ok, detail) == (True, "")
    assert closed == [(5555, "")]
    assert matched == [{"destructive": True, "pid": 4242}]
    assert confirmed == [(record.session_id, record.process_identity, "closed")]
    assert daemon._closed_by_bob(record.session_id)
    assert record.session_id in daemon._codex_records
    assert record.session_id not in daemon._hidden_codex
    assert record.session_id not in daemon._active_notifications


@pytest.mark.asyncio
async def test_a_codex_close_settles_once_the_pid_is_gone(monkeypatch):
    from types import SimpleNamespace

    from dark_army_daemon import daemon as daemon_mod
    vr = foreign_terminal(monkeypatch)
    from dark_army_daemon import codex_rollouts

    monkeypatch.setattr(codex_rollouts, "load_recent", lambda: [])
    monkeypatch.setattr(
        codex_rollouts, "matching_process_identity",
        lambda *a, **k: SimpleNamespace(pid=5555))

    async def _close(pid, tty):
        return {"matched": True, "closed": True, "terminalName": "codex"}

    monkeypatch.setattr(vr, "close_terminal", _close)
    daemon = BobDaemon(headless=True)
    record = _codex_record("abc", match_kind="explicit_resume", pid=4242)
    daemon._codex_records[record.session_id] = record
    real_confirm = daemon._confirm_codex_stop
    scheduled = []

    async def capture(session_id, identity, reason="stopped"):
        scheduled.append((session_id, identity, reason))

    monkeypatch.setattr(daemon, "_confirm_codex_stop", capture)
    ok, detail = await daemon.close_session_terminal(record.session_id)
    await asyncio.sleep(0)
    assert (ok, detail) == (True, "")
    assert scheduled == [(record.session_id, record.process_identity, "closed")]
    assert record.session_id in daemon._codex_records

    async def instant(_delay):
        return None

    monkeypatch.setattr(daemon_mod.asyncio, "sleep", instant)
    monkeypatch.setattr(daemon_mod.psutil, "pid_exists", lambda pid: False)
    await real_confirm(record.session_id, record.process_identity, reason="closed")
    assert record.session_id not in daemon._codex_records
    assert record.session_id in daemon._hidden_codex
    assert daemon._closed_by_bob(record.session_id)
    assert daemon._finished[record.session_id]["end_reason"] == "closed"


@pytest.mark.asyncio
async def test_a_codex_identity_mismatch_refuses_and_closes_nothing(monkeypatch):
    from dark_army_daemon import daemon as daemon_mod
    vr = foreign_terminal(monkeypatch)
    from dark_army_daemon import codex_rollouts

    closed = []

    async def _close(pid, tty):
        closed.append((pid, tty))
        return {"matched": True, "closed": True}

    monkeypatch.setattr(vr, "close_terminal", _close)
    monkeypatch.setattr(
        codex_rollouts, "matching_process_identity",
        lambda *a, **k: None)
    monkeypatch.setattr(daemon_mod.psutil, "pid_exists", lambda pid: True)
    daemon = BobDaemon(headless=True)
    record = _codex_record("abc", match_kind="explicit_resume", pid=4242)
    daemon._codex_records[record.session_id] = record
    ok, detail = await daemon.close_session_terminal(record.session_id)
    assert ok is False
    assert "identity changed" in detail
    assert "codex identity changed" not in detail
    assert closed == []
    assert record.session_id in daemon._codex_records
    assert record.session_id not in daemon._hidden_codex


@pytest.mark.asyncio
async def test_a_codex_pid_already_gone_settles_without_closing(monkeypatch):
    from dark_army_daemon import daemon as daemon_mod
    vr = foreign_terminal(monkeypatch)
    from dark_army_daemon import codex_rollouts

    closed = []

    async def _close(pid, tty):
        closed.append((pid, tty))
        return {"matched": True, "closed": True}

    monkeypatch.setattr(vr, "close_terminal", _close)
    monkeypatch.setattr(
        codex_rollouts, "matching_process_identity",
        lambda *a, **k: None)
    monkeypatch.setattr(daemon_mod.psutil, "pid_exists", lambda pid: False)
    monkeypatch.setattr(codex_rollouts, "load_recent", lambda: [])
    daemon = BobDaemon(headless=True)
    record = _codex_record("abc", match_kind="explicit_resume", pid=4242)
    daemon._codex_records[record.session_id] = record
    daemon._active_notifications[record.session_id] = {
        "session_id": record.session_id, "message": "waiting for you",
    }
    ok, detail = await daemon.close_session_terminal(record.session_id)
    assert (ok, detail) == (True, "")
    assert closed == []
    assert record.session_id not in daemon._codex_records
    assert record.session_id in daemon._hidden_codex
    assert record.session_id not in daemon._active_notifications
    assert daemon._closed_by_bob(record.session_id)
    assert daemon._finished[record.session_id]["end_reason"] == "closed"


def test_a_codex_unique_cwd_row_is_refused(monkeypatch):
    from dark_army_daemon import codex_rollouts

    closed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True})
    monkeypatch.setattr(
        codex_rollouts, "matching_process_identity",
        lambda *a, **k: pytest.fail("unique_cwd must not reach matching"))
    record = _codex_record("uniq", match_kind="unique_cwd", pid=7002)
    daemon._codex_records[record.session_id] = record
    ok, detail = asyncio.run(daemon.close_session_terminal(record.session_id))
    assert ok is False
    assert detail == "Dark Army has no process on record for this session."
    assert closed == []
    assert record.session_id in daemon._codex_records


def test_a_codex_child_row_is_refused(monkeypatch):
    from dark_army_daemon import codex_rollouts

    closed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True})
    monkeypatch.setattr(
        codex_rollouts, "matching_process_identity",
        lambda *a, **k: pytest.fail("a child row must not reach matching"))
    record = _codex_record("child", match_kind="explicit_resume",
                           parent_thread_id="parent", pid=8001)
    daemon._codex_records[record.session_id] = record
    ok, detail = asyncio.run(daemon.close_session_terminal(record.session_id))
    assert ok is False
    assert detail == "Dark Army has no process on record for this session."
    assert closed == []
    assert record.session_id in daemon._codex_records


def test_wrap_up_session_still_types_clear_and_does_not_close():
    src = inspect.getsource(BobDaemon._wrap_up_session_now)
    assert "send_text" in src
    assert "close_terminal" not in src


def test_can_close_is_true_for_a_waiting_claude_row(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(vr, "can_close_terminal", _can)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = BobDaemon(headless=True)
    stubs = [
        {"session_id": "s1", "pid": 4242, "_category": "waiting", "cwd": ""},
    ]
    out = daemon._enrich_agent_stubs(stubs)
    assert out["waiting"][0]["can_close"] is True
    assert asked == [4242]


def test_can_close_is_false_for_a_running_row_and_is_not_asked(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(vr, "can_close_terminal", _can)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = BobDaemon(headless=True)
    stubs = [
        {"session_id": "s2", "pid": 4343, "_category": "running", "cwd": ""},
    ]
    out = daemon._enrich_agent_stubs(stubs)
    assert out["running"][0]["can_close"] is False
    assert asked == []


def test_can_close_is_false_for_codex_without_can_stop(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(vr, "can_close_terminal", _can)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = BobDaemon(headless=True)
    stubs = [
        {"session_id": "codex:a", "pid": 4242, "_category": "waiting",
         "cwd": "", "provider": "codex", "can_stop": False},
    ]
    out = daemon._enrich_agent_stubs(stubs)
    assert out["waiting"][0]["can_close"] is False
    assert asked == []


def test_can_close_is_true_for_codex_with_can_stop(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(vr, "can_close_terminal", _can)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = BobDaemon(headless=True)
    stubs = [
        {"session_id": "codex:b", "pid": 4242, "_category": "waiting",
         "cwd": "", "provider": "codex", "can_stop": True},
    ]
    out = daemon._enrich_agent_stubs(stubs)
    assert out["waiting"][0]["can_close"] is True
    assert asked == [4242]


def test_can_close_is_false_for_a_background_row(monkeypatch):
    vr = foreign_terminal(monkeypatch)

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(vr, "can_close_terminal", _can)
    monkeypatch.setattr(vr, "can_send_text", lambda pid, tty="": True)
    daemon = BobDaemon(headless=True)
    stubs = [
        {"session_id": "bg", "pid": 4242, "_category": "waiting",
         "cwd": "", "kind": "background"},
    ]
    out = daemon._enrich_agent_stubs(stubs)
    assert out["waiting"][0]["can_close"] is False
    assert asked == []


@pytest.mark.asyncio
async def test_the_api_exposes_close_terminal_and_reports_its_refusal():
    from dark_army_daemon import api_server

    class _Daemon:
        def __init__(self):
            self.close_calls = []
            self.wrap_calls = []

        async def close_session_terminal(self, session_id, *, by_person=False):
            self.close_calls.append((session_id, by_person))
            return False, "No VS Code window owns this session's terminal."

        async def wrap_up_session(self, session_id):
            self.wrap_calls.append(session_id)
            return True, ""

    daemon = _Daemon()
    server = api_server.ApiServer(daemon)
    server.token = "t"
    request = api_server._Request(
        "POST", "/api/action", "",
        {"x-bob-token": "t"},
        b'{"action": "close_terminal", "session_id": "s1"}')
    # `(session_id, by_person)`; the flag is absent here, which is
    # `close-out.sh`'s own route and therefore today's behaviour.
    assert server._close_terminal_request(request) == ("s1", False)
    status, _ctype, body = await server._close_terminal("s1")
    assert status == 409 and b"VS Code" in body
    assert daemon.close_calls == [("s1", False)]
    assert daemon.wrap_calls == []


def test_an_unauthorised_close_terminal_is_not_routed():
    from dark_army_daemon import api_server

    server = api_server.ApiServer(object())
    server.token = "t"
    request = api_server._Request(
        "POST", "/api/action", "", {},
        b'{"action": "close_terminal", "session_id": "s1"}')
    assert server._close_terminal_request(request) is None


@pytest.mark.asyncio
async def test_wrap_up_reaches_wrap_up_or_close():
    """The route re-pointed: neither daemon verb is called directly."""
    from dark_army_daemon import api_server

    class _Daemon:
        def __init__(self):
            self.either_calls = []
            self.wrap_calls = []
            self.close_calls = []

        async def wrap_up_or_close_session(self, session_id):
            self.either_calls.append(session_id)
            return True, ""

        async def wrap_up_session(self, session_id):
            self.wrap_calls.append(session_id)
            return True, ""

        async def close_session_terminal(self, session_id, **_kw):
            self.close_calls.append(session_id)
            return True, ""

    daemon = _Daemon()
    server = api_server.ApiServer(daemon)
    server.token = "t"
    request = api_server._Request(
        "POST", "/api/action", "",
        {"x-bob-token": "t"},
        b'{"action": "wrap_up", "session_id": "s1"}')
    assert server._wrap_up_request(request) == "s1"
    status, _ctype, _body = await server._wrap_up("s1")
    assert status == 200
    assert daemon.either_calls == ["s1"]
    assert daemon.wrap_calls == []
    assert daemon.close_calls == []


# ── wrap_up_or_close_session: close first, /clear only as a fallback ─────────


def _stubbed(monkeypatch, close_result, wrap_result=(True, "")):
    """The daemon with both verbs replaced by recorders."""
    daemon = _daemon(monkeypatch)
    calls = {"close": [], "wrap": []}

    async def _close(session_id, **_kw):
        calls["close"].append(session_id)
        return close_result

    async def _wrap(session_id):
        calls["wrap"].append(session_id)
        return wrap_result

    monkeypatch.setattr(daemon, "close_session_terminal", _close)
    monkeypatch.setattr(daemon, "wrap_up_session", _wrap)
    return daemon, calls


def test_wrap_up_with_the_gate_off_only_clears(monkeypatch):
    daemon, calls = _stubbed(monkeypatch, (True, ""), (True, ""))
    daemon.board_close_terminal_enabled = False
    assert asyncio.run(daemon.wrap_up_or_close_session("s1")) == (True, "")
    assert calls == {"close": [], "wrap": ["s1"]}


def test_wrap_up_with_the_gate_on_closes_and_says_so(monkeypatch, caplog):
    daemon, calls = _stubbed(monkeypatch, (True, ""))
    daemon.board_close_terminal_enabled = True
    with caplog.at_level("INFO", logger="dark-army"):
        assert asyncio.run(daemon.wrap_up_or_close_session("s1")) == (True, "")
    assert calls == {"close": ["s1"], "wrap": []}
    assert "old close-out script" in caplog.text


def test_wrap_up_never_clears_a_prompt_blocked_session(monkeypatch):
    from dark_army_daemon.daemon import PROMPT_BLOCKED_REFUSAL

    daemon, calls = _stubbed(monkeypatch, (False, PROMPT_BLOCKED_REFUSAL))
    daemon.board_close_terminal_enabled = True
    ok, detail = asyncio.run(daemon.wrap_up_or_close_session("s1"))
    assert (ok, detail) == (False, PROMPT_BLOCKED_REFUSAL)
    assert calls == {"close": ["s1"], "wrap": []}


def test_wrap_up_never_clears_when_codex_identity_changed(monkeypatch):
    from dark_army_daemon.daemon import CODEX_IDENTITY_REFUSAL

    daemon, calls = _stubbed(monkeypatch, (False, CODEX_IDENTITY_REFUSAL))
    daemon.board_close_terminal_enabled = True
    ok, detail = asyncio.run(daemon.wrap_up_or_close_session("s1"))
    assert (ok, detail) == (False, CODEX_IDENTITY_REFUSAL)
    assert calls == {"close": ["s1"], "wrap": []}


def test_wrap_up_falls_back_to_clear_on_another_refusal(monkeypatch):
    daemon, calls = _stubbed(
        monkeypatch,
        (False, "Dark Army has no process on record for this session."),
        (False, "No PID on record for this session."))
    daemon.board_close_terminal_enabled = True
    ok, detail = asyncio.run(daemon.wrap_up_or_close_session("s1"))
    assert (ok, detail) == (False, "No PID on record for this session.")
    assert calls == {"close": ["s1"], "wrap": ["s1"]}


def test_wrap_up_on_a_real_prompt_refuses_in_the_shared_words(monkeypatch):
    """Unstubbed: the daemon's own prompt gate, the shared constant, and no
    keystroke or close anywhere near the session."""
    vr = foreign_terminal(monkeypatch)
    from dark_army_daemon.daemon import PROMPT_BLOCKED_REFUSAL

    closed = []
    typed = []
    daemon = _daemon(monkeypatch, closed, {"matched": True, "closed": True})

    async def _send(pid, tty, text):
        typed.append((pid, text))
        return {"sent": True}

    monkeypatch.setattr(vr, "send_text", _send)
    monkeypatch.setattr(daemon, "_prompts_by_session",
                        lambda: {"s1": {"request_id": "r1"}})
    daemon.board_close_terminal_enabled = True
    ok, detail = asyncio.run(daemon.wrap_up_or_close_session("s1"))
    assert (ok, detail) == (False, PROMPT_BLOCKED_REFUSAL)
    assert closed == []
    assert typed == []


@pytest.mark.asyncio
async def test_codex_navigation_proof_never_grants_stop_close_or_typing(tmp_path, monkeypatch):
    from tests.test_agents_poll import _navigation_daemon
    from unittest.mock import AsyncMock, Mock
    term = foreign_terminal(monkeypatch)
    daemon, roots, _processes = _navigation_daemon(tmp_path, monkeypatch)
    close, send, signal = AsyncMock(), AsyncMock(), Mock()
    monkeypatch.setattr(term, "close_terminal", close)
    monkeypatch.setattr(term, "send_text", send)
    monkeypatch.setattr("os.kill", signal)
    root = roots[0]
    assert not daemon.stop_codex_session(root.session_id)[0]
    assert not (await daemon.close_session_terminal(root.session_id))[0]
    assert not (await daemon.wrap_up_session(root.session_id))[0]
    close.assert_not_called()
    send.assert_not_called()
    signal.assert_not_called()


@pytest.mark.asyncio
async def test_a_codex_planning_terminal_is_left_to_the_person():
    """Dark Army reaches only terminals it started; a Codex terminal never is."""
    from dark_army_daemon.daemon import CODEX_TERMINAL_CLOSE_REFUSAL
    daemon = BobDaemon(headless=True)
    assert await daemon.close_refinement_terminal("codex:abc") == (
        False, CODEX_TERMINAL_CLOSE_REFUSAL)
    assert await daemon.close_refinement_terminal("claude-1") == (
        False, "Only a Codex planning session can request this close.")
    assert await daemon._close_native_codex_by_person("codex:abc") == (
        False, CODEX_TERMINAL_CLOSE_REFUSAL)


def test_a_hook_evicted_idle_claude_still_offers_close(monkeypatch):
    """A finished run now leaves its terminal open for the person to close,
    so Close must stay reachable after five quiet minutes: the hook row is
    evicted, and the interactive session `claude agents --json` still lists
    is re-emitted as an age-only roster row that sleeps and keeps
    `can_close`."""
    from dark_army_daemon import agents_poll, session_io

    asked = []

    def _can(pid, tty=""):
        asked.append(pid)
        return True

    monkeypatch.setattr(session_io, "can_close_terminal", _can)
    daemon = BobDaemon(headless=True)
    daemon._agent_records["s-quiet"] = agents_poll.AgentRecord(
        session_id="s-quiet", kind="interactive", activity="idle", pid=4242)
    # The roster row is only published while its process lives
    # (`_drop_dead_agent_records`); 4242 stands for one that does.
    monkeypatch.setattr(session_io, "pid_alive", lambda pid: True)
    assert "s-quiet" not in daemon._session_states
    out = daemon._enrich_agent_stubs(daemon._collect_agent_stubs())
    rows = [r for r in out["sleeping"] if r["session_id"] == "s-quiet"]
    assert len(rows) == 1
    assert rows[0]["can_close"] is True
    assert asked == [4242]


def test_unmatched_close_sentinel_is_the_named_constant(monkeypatch):
    from dark_army_daemon.daemon import NO_CLOSING_WINDOW_DETAIL
    daemon = _daemon(monkeypatch, result=None)
    assert asyncio.run(daemon._close_session_terminal("s1")) == (
        False, NO_CLOSING_WINDOW_DETAIL)
    assert asyncio.run(daemon._close_terminal_by_pid(4242)) == (
        False, NO_CLOSING_WINDOW_DETAIL)


def test_unmatched_close_sentinel_maps_to_the_person_refusal(monkeypatch):
    from dark_army_daemon.daemon import (NO_CLOSING_WINDOW_DETAIL,
                                         NO_CLOSING_WINDOW_REFUSAL)
    daemon = _daemon(monkeypatch, result=None)
    ok, detail = asyncio.run(daemon.close_session_terminal("s1"))
    assert (ok, detail) == (False, NO_CLOSING_WINDOW_REFUSAL)
    assert NO_CLOSING_WINDOW_DETAIL not in detail


def test_close_sentinel_names_no_extension_version():
    import re
    from dark_army_daemon import daemon as daemon_module
    assert "0.1.9" not in Path(daemon_module.__file__).read_text()
    assert not re.search(r"(?i)extension|editor|vs ?code|\d+\.\d+",
                         daemon_module.NO_CLOSING_WINDOW_DETAIL)
