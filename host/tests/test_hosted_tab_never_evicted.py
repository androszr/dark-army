"""A tab whose terminal still runs is never lost.

The incident (2026-12-22): after a restart one Lead tab was alive and idle with
no session row. The restart took the row back, and 90 s later the liveness pass
evicted it as "no PID, silent past grace": the pidless branch never asked
whether the hosted terminal was still running, and the pid could not be
recovered because the tab ran on a second Claude account, whose registry folder
was never read. Rowless, the tab read "starting" for hours, was never free,
held its messages and shared the name Alpha with another tab.

What must hold: a hosted session whose terminal runs is not evicted; its pid
comes from the terminal's child; a lead tab that was already lost gets its row
back once Claude's registry says it is idle; a rowless tab never reads
"working"; and no two lead tabs share a name.
"""

import asyncio
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import psutil
import pytest

from dark_army_daemon import (
    chief, identity, mission, origin, pid_resolver, session_registry,
    session_store,
)
from dark_army_daemon.daemon import (
    BobDaemon, PIDLESS_GRACE_SECONDS, TERMINAL_CLOSED_REASON,
)
from dark_army_daemon.ptyhost import PtyHost, PtyTerminal, Screen
from dark_army_daemon.session_registry import RegistryEntry
from tests.test_mission_control import (  # noqa: F401 — fixtures
    checkout, daemon)

REPO = Path(__file__).resolve().parents[2]
SID = "56cc2955-675a-4c0e-9d0a-000000000001"
PID = 79612


class _Proc:
    def __init__(self, pid, name="claude"):
        self.pid = pid
        self._name = name

    def name(self):
        return self._name

    def cmdline(self):
        return [self._name]


@pytest.fixture
def procs(monkeypatch):
    """A patched process table: pid -> process name."""
    table = {PID: "claude"}

    def make(pid):
        if pid not in table:
            raise psutil.NoSuchProcess(pid)
        return _Proc(pid, table[pid])
    monkeypatch.setattr(psutil, "Process", make)
    monkeypatch.setattr(pid_resolver, "looks_like_session",
                        lambda comm, cmd, provider=None: comm == "claude")
    return table


def _terminal(host, handle="t1", pid=PID, name=mission.PTY_NAME, root="/p"):
    term = PtyTerminal(handle=handle, name=name, root=root, pid=pid,
                       master=-1, proc=None, screen=Screen(80, 24),
                       cols=80, rows=24)
    host._terms[handle] = term
    host._by_pid[pid] = handle
    return term


def _host(d, tmp_path, *, persist=False):
    d._pty = PtyHost(persist=persist, sock_path=str(tmp_path / "pty.sock"))
    return d._pty


def _plain(tmp_path, *, persist=False):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    _host(d, tmp_path, persist=persist)
    return d


def _row(d, sid=SID, *, age=0.0, **extra):
    d._session_states[sid] = {
        "state": "idle", "project": "p", "cwd": "/p", "provider": "claude",
        "last_event": time.time() - age,
        "last_event_monotonic": time.monotonic() - age, **extra}
    return d._session_states[sid]


def _quiet(d, sid=SID, **extra):
    return _row(d, sid, age=PIDLESS_GRACE_SECONDS + 1, **extra)


def _registry(d, entries):
    d._registry_memo = (time.monotonic(),
                        {e.session_id: e for e in entries})


def _entry(sid=SID, pid=PID, status="idle"):
    return RegistryEntry(session_id=sid, pid=pid, status=status)


# --- kept while the terminal runs -------------------------------------------


@pytest.mark.parametrize("provider", ["claude", "grok"])
def test_a_quiet_pidless_hosted_row_is_kept_while_its_terminal_runs(
        tmp_path, procs, provider):
    d = _plain(tmp_path)
    procs.clear()                     # no pid can be recovered
    _terminal(d._pty)
    d._pty.bind("t1", SID)
    _quiet(d, provider=provider, hosted=True)
    assert d._check_liveness() == []
    assert SID in d._session_states


def test_it_goes_at_once_when_the_terminal_is_dropped(tmp_path, procs):
    d = _plain(tmp_path)
    _quiet(d, hosted=True, state="waiting")
    assert d._check_liveness() == [SID]
    assert d._finished[SID]["end_reason"] == TERMINAL_CLOSED_REASON


def test_a_never_hosted_quiet_row_is_evicted_as_before(tmp_path, procs):
    d = _plain(tmp_path)
    _quiet(d)
    assert d._check_liveness() == [SID]
    assert d._finished[SID]["end_reason"] == "evicted"


# --- the pid from the terminal's child --------------------------------------


def test_the_pid_comes_from_the_terminals_child(tmp_path, procs):
    d = _plain(tmp_path)
    _terminal(d._pty)
    d._pty.bind("t1", SID)
    state = _quiet(d, hosted=True)
    assert d._ensure_session_pid(SID, state) == PID
    assert state["pid"] == PID


def test_a_child_that_is_not_claude_or_is_held_elsewhere_is_refused(
        tmp_path, procs):
    d = _plain(tmp_path)
    _terminal(d._pty)
    d._pty.bind("t1", SID)
    state = _quiet(d, hosted=True)
    procs[PID] = "zsh"
    assert d._ensure_session_pid(SID, state) is None
    assert "pid" not in state

    procs[PID] = "claude"
    d._registry_pid_refused.clear()
    _row(d, "other", pid=PID)
    assert d._ensure_session_pid(SID, state) is None


def test_a_stale_stored_pid_is_replaced_not_evicted(tmp_path, procs):
    d = _plain(tmp_path)
    _terminal(d._pty)
    d._pty.bind("t1", SID)
    state = _quiet(d, hosted=True, pid=111)          # 111 is gone
    assert d._check_liveness() == []
    assert state["pid"] == PID


def test_a_registry_file_in_a_second_account_gives_the_pid(
        tmp_path, procs, monkeypatch):
    main = tmp_path / "claude" / "sessions"
    other = tmp_path / "claude-yahoo" / "sessions"
    main.mkdir(parents=True)
    other.mkdir(parents=True)
    (other / f"{PID}.json").write_text(json.dumps(
        {"pid": PID, "sessionId": SID, "status": "idle"}))
    monkeypatch.setattr(session_registry, "SESSIONS_DIR", main)
    d = _plain(tmp_path)
    d.launch_accounts = [{"id": "yahoo",
                          "config_dir": str(tmp_path / "claude-yahoo")}]
    state = _quiet(d)
    d._registry_memo = None
    d._registry_cached()
    assert d._ensure_session_pid(SID, state) == PID


# --- the incident, end to end -----------------------------------------------


def test_the_incident_a_quiet_row_survives_a_restart(tmp_path, procs):
    path = tmp_path / "sessions.json"
    session_store.save_sessions({SID: {
        "state": "idle", "project": "p", "cwd": "/p", "provider": "claude",
        "hosted": True, "last_event": time.time() - 3600,
    }}, path)
    d = BobDaemon(sessions_path=path)
    _host(d, tmp_path)
    _terminal(d._pty)
    d._pty.bind("t1", SID)
    d._readmit_hosted_quiet_sessions()
    assert SID in d._session_states
    d._session_states[SID]["last_event_monotonic"] -= 91
    assert d._check_liveness() == []
    assert d._session_states[SID]["pid"] == PID


# --- a lost tab comes back ----------------------------------------------------


def _lost_tab(d, tmp_path, *, sid=SID, status="idle", root="/p", **record):
    """The Lead Agents record names a running terminal; no row exists."""
    _host(d, tmp_path)
    _terminal(d._pty, root=root)
    d._mission = {"handle": "t1", "session_id": sid, "root": root,
                  "opened_at": time.time() - 3600, **record}
    _registry(d, [_entry(sid, status=status)])


def test_a_lost_idle_tab_gets_its_row_back(daemon, tmp_path, procs,
                                          monkeypatch):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    events = []
    monkeypatch.setattr(d, "track_event",
                        lambda e, p=None, **kw: events.append((e, p)))
    d._finished[SID] = {"end_reason": "evicted", "finished_mono": time.monotonic(),
                        "finished_at": time.time(), "stub": {"session_id": SID}}
    assert d._check_liveness() == []
    state = d._session_states[SID]
    assert state["state"] == "idle" and state["pid"] == PID
    assert state["cwd"] == "/p" and state["provider"] == "claude"
    assert origin.parse(state["origin"])["by"] == "mission"
    assert SID not in d._finished
    assert ("lead_tab_row_restored", {"tab": "main"}) in events
    on_disk = json.loads((tmp_path / "sessions.json").read_text())
    assert SID in on_disk["sessions"]


@pytest.mark.parametrize("status", ["busy", ""])
def test_a_tab_that_is_not_idle_stays_lost(daemon, tmp_path, procs, status):
    d, _store = daemon
    _lost_tab(d, tmp_path, status=status)
    d._check_liveness()
    assert SID not in d._session_states


def test_no_registry_entry_no_row(daemon, tmp_path, procs):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    _registry(d, [])
    d._check_liveness()
    assert SID not in d._session_states


def test_a_cleared_chat_never_comes_back(daemon, tmp_path, procs):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    d._finished[SID] = {"end_reason": "cleared", "finished_mono": time.monotonic(),
                        "finished_at": time.time(), "stub": {"session_id": SID}}
    d._check_liveness()
    assert SID not in d._session_states


def test_nothing_is_restored_while_the_broker_link_is_down(
        daemon, tmp_path, procs):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    d._pty = PtyHost(persist=True, sock_path=str(tmp_path / "pty.sock"))
    _terminal(d._pty)
    assert d._pty.connected is False
    d._check_liveness()
    assert SID not in d._session_states


# --- free again, and held words delivered -----------------------------------


@pytest.mark.asyncio
async def test_a_restored_tab_is_free_and_gets_its_held_line(
        daemon, tmp_path, procs, monkeypatch):
    d, _store = daemon
    real_sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda s: real_sleep(0))
    _lost_tab(d, tmp_path)
    monkeypatch.setattr(d, "_is_chief_session", lambda sid: sid == "bob")
    reply = AsyncMock(return_value=(True, ""))
    monkeypatch.setattr(d, "reply_to_session", reply)

    entry = d._delegate_pool("mission")[0]
    assert d._delegate_state_words(entry) != "working"
    assert not d._delegate_free(entry, addressed=True)
    ok, detail = await d.chief_delegate("bob", "mission", "look at X", tab="main")
    assert ok, detail
    for _ in range(50):
        await real_sleep(0)
    reply.assert_not_awaited()

    d._check_liveness()
    for _ in range(500):
        if reply.await_count:
            break
        await real_sleep(0)
    reply.assert_awaited()
    assert reply.await_args.args[0] == SID
    assert "look at X" in reply.await_args.args[1]


def test_the_restored_tab_reads_free(daemon, tmp_path, procs):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    d._check_liveness()
    entry = d._delegate_pool("mission")[0]
    assert d._delegate_free(entry, addressed=True)


@pytest.mark.parametrize("age,words", [
    (0.0, "starting"),
    (chief.DELIVERY_WAIT_SECONDS - 5.0, "starting"),
    (chief.DELIVERY_WAIT_SECONDS + 5.0, "idle, not reporting yet"),
])
def test_a_rowless_tab_reads_starting_only_while_it_opens(
        daemon, tmp_path, procs, age, words):
    d, _store = daemon
    _lost_tab(d, tmp_path, status="busy", opened_at=time.time() - age)
    entry = d._delegate_pool("mission")[0]
    assert d._delegate_state_words(entry) == words


# --- one name each ----------------------------------------------------------


def _ids(d, tmp_path, held):
    d._identities = identity.IdentityStore(tmp_path / "identity.json")
    for sid, name in held.items():
        d._identities._sessions[sid] = name


def _lead_row(d, sid):
    _row(d, sid, origin=origin.stamp("mission"))
    return ({"session_id": sid, "provider": "claude", "kind": "interactive"},
            None, None)


def test_a_lost_tab_does_not_share_a_visible_tabs_name(
        daemon, tmp_path, procs):
    d, _store = daemon
    _host(d, tmp_path)
    _terminal(d._pty, "t1")
    _terminal(d._pty, "t2", pid=PID + 1)
    d._mission = {"handle": "t1", "session_id": "visible", "root": "/p",
                  "extras": [{"id": "e1", "handle": "t2", "root": "/p",
                              "session_id": "hidden"}]}
    _ids(d, tmp_path, {"visible": "Alpha", "hidden": "Alpha"})
    out = d._assign_nicknames([_lead_row(d, "visible")])
    assert out["visible"] == "Alpha"
    assert out["hidden"] != "Alpha"
    assert d._identities.assigned()["hidden"] in identity.LEAD_FACES


def test_five_visible_leads_wear_five_names(daemon, tmp_path, procs):
    d, _store = daemon
    _ids(d, tmp_path, {})
    parsed = [_lead_row(d, f"lead-{n}") for n in range(5)]
    out = d._assign_nicknames(parsed)
    names = [out[f"lead-{n}"] for n in range(5)]
    assert len(set(names)) == 5
    assert set(names[:4]) == set(identity.LEAD_FACES)
    assert names[4] in identity.NAMES


def test_pool_labels_are_all_different(daemon, tmp_path, monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "alive": True, "session_id": "a", "main_name": "",
        "tabs": [{"id": "e1", "session_id": "b", "alive": True, "name": "Docs"},
                 {"id": "e2", "session_id": "c", "alive": True, "name": ""}]})
    monkeypatch.setattr(d, "_mission_extras", lambda: [])
    d._nicknames_shown = {"a": "Alpha", "b": "Alpha", "c": "Alpha"}
    labels = [p["label"] for p in d._delegate_pool("mission")]
    assert labels == ["Alpha", "Docs", "tab e2"]


# --- the two clients agree --------------------------------------------------


def test_the_panels_launch_window_is_the_daemons_delivery_wait():
    swift = (REPO / "panel/Sources/BobPanel/ChiefTeam.swift").read_text()
    hit = re.search(r"launchWindowSeconds(?::\s*Double)?\s*=\s*(\d+)", swift)
    assert hit, "ChiefTeamRules states no launch window"
    assert int(hit.group(1)) == chief.DELIVERY_WAIT_SECONDS


def test_the_panel_ages_the_launch_window_against_its_own_clock():
    """The snapshot's clock stands still while nothing changes, so a quiet
    fleet's rowless tab read "starting" long past the window."""
    panel = REPO / "panel/Sources/BobPanel"
    view = (panel / "FleetTileView.swift").read_text()
    calls = re.findall(r"rowlessWords\(\s*openedAt:[^)]*asOf:([^)]*\)?)", view)
    assert calls, "the Lead tile draws no resting words"
    assert all("generatedAt" not in c for c in calls), calls
    assert "TimelineView(.periodic" in view
    rules = (panel / "FleetTiles.swift").read_text()
    assert "ChiefTeamRules.restingWords(openedAt: openedAt, asOf: asOf)" in rules


# --- a leftover registry file in another account's folder -------------------


@pytest.mark.parametrize("live", ["busy", "waiting", "idle"])
def test_a_second_registry_entry_for_the_pid_restores_nothing(
        daemon, tmp_path, procs, live):
    d, _store = daemon
    _lost_tab(d, tmp_path)
    _registry(d, [_entry("leftover", status="idle"),
                  _entry(SID, status=live)])
    d._check_liveness()
    assert SID not in d._session_states
    assert "leftover" not in d._session_states


# --- the visible tab keeps its name -----------------------------------------


def test_a_hidden_tab_never_renames_a_visible_one(daemon, tmp_path,
                                                  monkeypatch):
    d, _store = daemon
    monkeypatch.setattr(d, "mission_snapshot", lambda: {
        "alive": True, "session_id": "hidden", "main_name": "",
        "tabs": [{"id": "e1", "session_id": "visible", "alive": True,
                  "name": ""}]})
    monkeypatch.setattr(d, "_mission_extras", lambda: [])
    _ids(d, tmp_path, {"hidden": "Alpha", "visible": "Alpha"})
    d._nicknames_shown = {"visible": "Alpha"}
    pool = d._delegate_pool("mission")
    assert [(p["tab"], p["label"]) for p in pool] == [
        ("main", "main tab"), ("e1", "Alpha")]
