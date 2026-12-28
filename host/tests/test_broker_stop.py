"""The terminal keeper's stops are written down, and said once.

Every broker these tests start listens on its own socket and writes its own
pid file in a temporary folder; only a pid whose argv names that socket is
ever signalled. The system log is never read (`_no_real_system_log`).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil
import pytest

from dark_army_daemon import (broker_stop, daemon as daemon_mod,
                              daemon_broker_stop, event_log, ptyhost)
from dark_army_daemon.ptyhost import PtyHost
from tests import keeper_processes

HOST_DIR = Path(__file__).resolve().parents[1]

#: The two lines loginwindow logged at 00:24 on 25 Dec 2026, in `log show
#: --style ndjson`'s shape.
INCIDENT = "\n".join([
    json.dumps({"timestamp": "2026-12-25 00:24:14.229012+0100",
                "eventMessage": "-[ProcessPanel serverOptionsSheetDidEnd:"
                                "returnCode:] |    Forcequit confirmed, "
                                "quitting app(s)"}),
    json.dumps({"timestamp": "2026-12-25 00:24:14.234000+0100",
                "eventMessage": "Google Chrome [96751] calling back to client "
                                "to terminate"}),
])


async def _wait_for(predicate, timeout: float = 30.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return predicate()


def _short_dir() -> str:
    # AF_UNIX paths are capped at 104 bytes; pytest's tmp_path is longer.
    return tempfile.mkdtemp(prefix="bstop-", dir="/tmp")


def _pids_naming(sock: str) -> list:
    found = []
    # The argv is read per process, never through `process_iter`'s attrs:
    # macOS raises a bare SystemError for one that is exiting, and inside the
    # walk that would end it on a process that has nothing to do with us.
    for proc in psutil.process_iter():
        try:
            argv = proc.cmdline() or []
        except (psutil.Error, OSError, SystemError):
            continue
        if sock in argv:
            found.append(proc.pid)
    return found


def test_an_exiting_process_does_not_end_the_walk(monkeypatch):
    """macOS raises SystemError from cmdline() on a process that is going."""
    class Proc:
        def __init__(self, pid, argv):
            self.pid, self.argv = pid, argv

        def cmdline(self):
            if self.argv is None:
                raise SystemError("KERN_PROCARGS2")
            return self.argv

    table = [Proc(1, None), Proc(2, ["broker", "--sock", "/tmp/x.sock"])]
    monkeypatch.setattr(psutil, "process_iter", lambda: iter(table))
    assert _pids_naming("/tmp/x.sock") == [2]


def _kill_own_brokers(sock: str) -> None:
    # A keeper refused only for a moment is readable by the time we look.
    keeper_processes.unread_children()
    for pid in _pids_naming(sock):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    deadline = time.time() + 30.0
    while _pids_naming(sock) and time.time() < deadline:
        for pid in _pids_naming(sock):
            try:
                os.waitpid(pid, os.WNOHANG)
            except OSError:
                pass
        time.sleep(0.02)


def _clean_up(sock: str) -> None:
    _kill_own_brokers(sock)
    # Unread children first: the other way round, one refused during the walk
    # and readable a moment later is missed by both.
    unread = keeper_processes.unread_children()
    assert unread == [], (f"children of this test process that macOS will not "
                          f"describe: {unread}")
    assert _pids_naming(sock) == []


class Keeper:
    """One private broker's folder, and the hosts that talk to it."""

    def __init__(self):
        self.dir = _short_dir()
        self.sock = os.path.join(self.dir, "s.sock")
        self.pidfile = os.path.join(self.dir, "pty.pid")
        self.stops = broker_stop.beside(self.pidfile)
        self.hosts = []

    def host(self, calls=None) -> PtyHost:
        host = PtyHost(persist=True, sock_path=self.sock,
                       pid_path=self.pidfile, ring_bytes=4096)
        if calls is not None:
            host.on_broker_stop = calls.append
        self.hosts.append(host)
        return host

    def broker_pid(self) -> int:
        return int(Path(self.pidfile).read_text().strip())

    def kill_broker(self, sig=signal.SIGKILL) -> int:
        pid = self.broker_pid()
        assert pid in _pids_naming(self.sock)
        os.kill(pid, sig)
        return pid

    def wrapped(self, idle: float = 3600.0, check: float = 0.1):
        """A broker with its exit timers shortened."""
        code = ("import sys\n"
                "from dark_army_daemon import pty_broker\n"
                f"pty_broker.IDLE_EXIT_SECONDS = {idle}\n"
                f"pty_broker.ORPHAN_CHECK_SECONDS = {check}\n"
                "sys.exit(pty_broker.main(sys.argv[1:]))\n")
        env = dict(os.environ, PYTHONPATH=str(HOST_DIR))
        return subprocess.Popen(
            [sys.executable, "-c", code, "--sock", self.sock,
             "--pidfile", self.pidfile],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)


@pytest.fixture
def keeper(monkeypatch):
    monkeypatch.setattr(ptyhost, "RECONNECT_FIRST_SECONDS", 0.05)
    k = Keeper()
    yield k
    for host in k.hosts:
        host._closing = True
    _clean_up(k.sock)
    shutil.rmtree(k.dir, ignore_errors=True)


def test_a_refused_read_of_our_own_keeper_fails_the_clean_up(keeper, monkeypatch):
    proc = keeper.wrapped()
    stranger = os.getppid()
    table = [psutil.Process(stranger), psutil.Process(proc.pid)]
    monkeypatch.setattr(psutil, "process_iter", lambda: iter(table))
    assert _pids_naming(keeper.sock) == [proc.pid]

    sent = []
    with monkeypatch.context() as m:
        m.setattr(keeper_processes, "RETRY_SECONDS", 0.1)
        m.setattr(os, "kill", lambda *args: sent.append(args))
        keeper_processes.refuse(m, {proc.pid: float("inf")})
        with pytest.raises(AssertionError, match=str(proc.pid)):
            _clean_up(keeper.sock)
    assert sent == []

    # The fixture's own clean-up is the second half: a keeper refused only
    # once is ended, and a stranger never readable is passed over.
    keeper_processes.refuse(monkeypatch, {proc.pid: 1, stranger: float("inf")})


@pytest.fixture
def short_dir():
    folder = _short_dir()
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


# ── pure ─────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("own,sig,code,cause", [
    ("idle", None, 0, "idle"),
    ("kill_switch", 15, None, "kill_switch"),
    (None, 9, None, "signal"),
    (None, None, 1, "exited"),
    (None, None, 0, "exited"),
    (None, None, None, "unknown"),
])
def test_the_cause_comes_from_the_keepers_word_then_its_status(own, sig, code, cause):
    assert broker_stop.cause_of(own, sig, code) == cause


@pytest.mark.parametrize("terminals,cause,tell", [
    (10, "signal", True), (10, "force_quit", True), (1, "stranded", True),
    (1, "unknown", True), (3, "idle", False), (3, "shutdown", False),
    (3, "kill_switch", False), (3, "mac_restart", False),
    (0, "signal", False), (None, "signal", False),
])
def test_only_a_stop_that_cut_live_terminals_off_is_told(terminals, cause, tell):
    assert broker_stop.should_tell(
        {"terminals": terminals, "cause": cause}) is tell


@pytest.mark.parametrize("status,expected", [
    (9, (9, None)), (15, (15, None)), (7 << 8, (None, 7)), (0, (None, 0)),
])
def test_a_wait_status_decodes(status, expected):
    assert broker_stop.decode_status(status) == expected


def test_record_merges_the_same_unnoted_stop(tmp_path):
    path = str(tmp_path / "pty-stops.json")
    broker_stop.record(path, {"pid": 5, "at": 100.0, "via": "self",
                              "cause": "idle", "terminals": 2, "noted": False})
    merged = broker_stop.record(path, {"pid": 5, "at": 101.0, "via": "live",
                                       "cause": "exited", "exit_code": 0,
                                       "terminals": 0, "noted": False})
    assert merged["cause"] == "idle" and merged["terminals"] == 2
    assert merged["via"] == "live" and merged["exit_code"] == 0
    assert merged["at"] == 100.0
    assert len(broker_stop.load(path)) == 1


def test_record_appends_after_a_noted_entry_and_trims(tmp_path):
    path = str(tmp_path / "pty-stops.json")
    broker_stop.record(path, {"pid": 5, "noted": True, "cause": "idle"})
    broker_stop.record(path, {"pid": 5, "noted": False, "cause": "signal"})
    assert len(broker_stop.load(path)) == 2
    for pid in range(100, 130):
        broker_stop.record(path, {"pid": pid, "noted": True})
    stops = broker_stop.load(path)
    assert len(stops) == broker_stop.MAX_STOPS
    assert stops[-1]["pid"] == 129
    assert os.stat(path).st_mode & 0o777 == 0o600


def test_a_damaged_stops_file_reads_as_empty_and_is_replaced(tmp_path):
    path = tmp_path / "pty-stops.json"
    path.write_text("{not json")
    assert broker_stop.load(str(path)) == []
    broker_stop.record(str(path), {"pid": 1, "noted": False, "future": "kept"})
    assert broker_stop.load(str(path))[0]["future"] == "kept"


def test_the_incidents_lines_name_google_chrome():
    assert broker_stop.parse_force_quit(INCIDENT) == "Google Chrome"


def _line(message: str) -> str:
    return json.dumps({"eventMessage": message})


CONFIRMED = INCIDENT.split("\n")[0]


def _quit_call(name: str, pid: int, key: int = 1) -> str:
    return _line(f'_LSForceQuitApplication(asn=0x0-0x17a27a1 "{name}" ({pid}) '
                 "options={  LSForceQuitApplicationPresentFirstForceQuit"
                 f"DialogKey = {key}; }})")


def test_the_call_the_real_log_holds_names_the_picked_app_once():
    text = "\n".join([
        CONFIRMED,
        _quit_call("Google Chrome", 96751),
        _quit_call("Google Chrome", 96751),
        _quit_call("Python", 8991, key=0),
    ])
    assert broker_stop.parse_force_quit(text) == "Google Chrome"


def test_only_the_first_few_names_are_kept():
    text = "\n".join([CONFIRMED] + [_quit_call(f"App {n}", n)
                                    for n in range(9)])
    assert broker_stop.parse_force_quit(text) == "App 0, App 1, App 2"


@pytest.mark.parametrize("text", [
    _quit_call("Google Chrome", 96751),                   # no confirmation
    INCIDENT.split("\n")[1],                              # no confirmation
    INCIDENT.replace("calling back to client to", "asked to"),
    "{broken\nnot json",
    "",
])
def test_anything_else_names_nobody(text):
    assert broker_stop.parse_force_quit(text) == ""


def test_the_log_is_asked_for_both_forms(monkeypatch):
    monkeypatch.setattr(broker_stop, "LOG_TOOL", "/usr/bin/log")
    argv = broker_stop.force_quit_argv(0, 10)
    assert "--info" in argv
    assert "_LSForceQuitApplication(asn=" in argv[-1]
    assert "calling back to client to terminate" in argv[-1]


@pytest.mark.parametrize("at", ["soon", [1], {}, True, float("inf"), -5])
def test_an_at_that_is_no_time_is_dropped(tmp_path, at):
    path = tmp_path / "pty-stops.json"
    path.write_text(json.dumps({"stops": [{"pid": 1, "at": at}]}))
    assert broker_stop.load(str(path)) == [{"pid": 1}]


def test_no_log_tool_means_no_command():
    assert broker_stop.force_quit_argv(0, 10) == []


# ── the exit watch, on a reparented process ──────────────────────────────────


def _orphan(go: str, code: int = 7) -> int:
    script = (
        "import os, sys, time\n"
        "if os.fork():\n    os._exit(0)\n"
        "os.setsid()\n"
        "pid = os.fork()\n"
        "if pid:\n    print(pid, flush=True)\n    os._exit(0)\n"
        "null = os.open(os.devnull, os.O_RDWR)\n"
        "[os.dup2(null, fd) for fd in (0, 1, 2)]\n"
        f"while not os.path.exists({go!r}):\n    time.sleep(0.02)\n"
        f"os._exit({code})\n")
    out = subprocess.run([sys.executable, "-c", script], capture_output=True,
                         text=True, timeout=60).stdout
    return int(out.strip())


@pytest.mark.parametrize("how,expected", [
    (signal.SIGKILL, (9, None)), (signal.SIGTERM, (15, None)),
    ("exit", (None, 7)),
])
def test_the_watch_reads_how_a_reparented_process_ended(tmp_path, how, expected):
    go = str(tmp_path / "go")
    pid = _orphan(go)
    watch = broker_stop.ExitWatch(pid)
    try:
        assert not watch.gone and not watch.refused
        assert watch.poll() is None
        if how == "exit":
            Path(go).touch()
        else:
            os.kill(pid, how)
        status, deadline = None, time.time() + 30
        while status is None and time.time() < deadline:
            status = watch.poll()
            time.sleep(0.02)
        assert broker_stop.decode_status(status) == expected
    finally:
        Path(go).touch()
        watch.close()


def test_a_pid_that_has_gone_says_so():
    proc = subprocess.Popen(["/usr/bin/true"])
    proc.wait()
    watch = broker_stop.ExitWatch(proc.pid)
    assert watch.gone
    watch.close()


# ── the stop nobody was watching ─────────────────────────────────────────────


def _pidfile(tmp_path, pid=4321, mtime=1000.0):
    path = tmp_path / "pty.pid"
    path.write_text(str(pid))
    os.utime(path, (mtime, mtime))
    return str(path), str(tmp_path / "pty-stops.json")


def test_a_gone_keeper_is_found_once(tmp_path):
    pid_path, stops = _pidfile(tmp_path)
    found = broker_stop.find_missed(pid_path, stops, lambda pid: False, 10.0)
    assert [(e["pid"], e["cause"], e["via"]) for e in found] == \
        [(4321, "unknown", "startup")]
    broker_stop.record(stops, dict(found[0], noted=True))
    assert broker_stop.find_missed(pid_path, stops, lambda pid: False, 10.0) == []


@pytest.mark.parametrize("answer", [True, None])
def test_a_live_or_unreadable_keeper_is_not_a_stop(tmp_path, answer):
    pid_path, stops = _pidfile(tmp_path)
    assert broker_stop.find_missed(pid_path, stops, lambda pid: answer, 10.0) == []


def test_an_unnoted_last_word_is_returned_and_not_doubled(tmp_path):
    pid_path, stops = _pidfile(tmp_path)
    broker_stop.record(stops, {"pid": 4321, "at": 1500.0, "via": "self",
                               "cause": "stranded", "terminals": 3,
                               "noted": False})
    found = broker_stop.find_missed(pid_path, stops, lambda pid: False, 10.0)
    assert [e["cause"] for e in found] == ["stranded"]


def test_a_pid_file_from_before_the_boot_is_a_mac_restart(tmp_path):
    pid_path, stops = _pidfile(tmp_path, mtime=1000.0)
    found = broker_stop.find_missed(pid_path, stops, lambda pid: False, 2000.0)
    assert [e["cause"] for e in found] == ["mac_restart"]


def test_no_pid_file_finds_nothing(tmp_path):
    assert broker_stop.find_missed(str(tmp_path / "none"),
                                   str(tmp_path / "s.json"),
                                   lambda pid: False, 0.0) == []


# ── real brokers, each on its own socket ─────────────────────────────────────


@pytest.mark.asyncio
async def test_a_killed_keeper_is_reported_once_with_its_terminals(keeper, tmp_path):
    calls = []
    host = keeper.host(calls)
    ok, detail, _pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    first = keeper.kill_broker()
    assert await _wait_for(lambda: calls)
    assert calls[0]["pid"] == first
    assert calls[0]["signal"] == 9 and calls[0]["terminals"] == 1
    assert await _wait_for(lambda: host.connected)
    await asyncio.sleep(0.2)
    assert len(calls) == 1
    await host.stop_broker()


@pytest.mark.asyncio
async def test_a_host_that_did_not_start_it_still_reads_the_status(keeper, tmp_path):
    first = keeper.host()
    ok, detail, _pid = await first.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    await first.disconnect()
    calls = []
    second = keeper.host(calls)
    assert await second.attach()
    assert second._broker_proc is None
    keeper.kill_broker()
    assert await _wait_for(lambda: calls)
    assert calls[0]["signal"] == 9
    await second.stop_broker()


@pytest.mark.asyncio
async def test_an_idle_keeper_says_so_and_exits_cleanly(keeper):
    proc = keeper.wrapped(idle=0.3)
    assert await _wait_for(lambda: proc.poll() is not None, timeout=60)
    assert proc.returncode == 0
    [entry] = broker_stop.load(keeper.stops)
    assert entry["cause"] == "idle" and entry["terminals"] == 0
    assert entry["via"] == "self" and entry["pid"] == proc.pid


@pytest.mark.asyncio
async def test_a_stranded_keeper_counts_what_it_closed(keeper, tmp_path):
    proc = keeper.wrapped()
    assert await _wait_for(lambda: os.path.exists(keeper.pidfile), timeout=60)
    host = keeper.host()
    ok, detail, _pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    await host.disconnect()
    os.unlink(keeper.sock)
    assert await _wait_for(lambda: proc.poll() is not None, timeout=60)
    assert proc.returncode == 0
    [entry] = broker_stop.load(keeper.stops)
    assert entry["cause"] == "stranded" and entry["terminals"] == 1


@pytest.mark.asyncio
async def test_a_keeper_told_to_stop_is_not_reported(keeper, tmp_path):
    calls = []
    host = keeper.host(calls)
    ok, detail, _pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    await host.stop_broker()
    assert await _wait_for(lambda: os.path.exists(keeper.stops))
    [entry] = broker_stop.load(keeper.stops)
    assert entry["cause"] == "shutdown" and entry["terminals"] == 1
    await asyncio.sleep(0.3)
    assert calls == []


@pytest.mark.asyncio
async def test_disconnecting_reports_and_writes_nothing(keeper, tmp_path):
    calls = []
    host = keeper.host(calls)
    ok, detail, _pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    await host.disconnect()
    await asyncio.sleep(0.3)
    assert calls == [] and not os.path.exists(keeper.stops)


def _broken_keeper(keeper, patch: str):
    """`pty_broker.main()` with one asyncio call made to blow up."""
    code = ("import asyncio, sys\n"
            "from dark_army_daemon import pty_broker\n"
            "async def boom(*a, **k):\n"
            "    raise ValueError('broken on purpose')\n"
            f"{patch} = boom\n"
            "sys.exit(pty_broker.main(sys.argv[1:]))\n")
    return subprocess.run(
        [sys.executable, "-c", code, "--sock", keeper.sock,
         "--pidfile", keeper.pidfile],
        env=dict(os.environ, PYTHONPATH=str(HOST_DIR)),
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)


def test_a_keeper_that_crashes_after_binding_says_so_and_still_raises(keeper):
    done = _broken_keeper(keeper, "asyncio.base_events.Server.serve_forever")
    assert done.returncode == 1
    assert "ValueError: broken on purpose" in done.stderr
    [entry] = broker_stop.load(keeper.stops)
    assert entry["cause"] == "crashed" and entry["exit_code"] == 1


def test_a_keeper_that_fails_before_binding_records_nothing(keeper):
    done = _broken_keeper(keeper, "asyncio.start_unix_server")
    assert done.returncode == 1
    assert broker_stop.load(keeper.stops) == []


# ── the link alone, and the count ────────────────────────────────────────────


class _FakeKeeper:
    def __init__(self, pid: int):
        self.pid = pid
        self.writers = []

    async def serve(self, reader, writer):
        self.writers.append(writer)
        writer.write((json.dumps({"hello": True, "pid": self.pid,
                                  "terminals": []}) + "\n").encode())
        await writer.drain()
        try:
            await reader.read()
        except (ConnectionError, OSError):
            pass
        writer.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("wait", [0.3, 30.0])
async def test_a_dropped_link_to_a_live_keeper_records_nothing(
        monkeypatch, caplog, wait, short_dir):
    monkeypatch.setattr(ptyhost, "EXIT_WAIT_SECONDS", wait)
    monkeypatch.setattr(ptyhost, "RECONNECT_FIRST_SECONDS", 0.05)
    caplog.set_level("INFO")
    sleeper = subprocess.Popen(["/bin/sleep", "60"])
    folder = short_dir
    fake = _FakeKeeper(sleeper.pid)
    server = await asyncio.start_unix_server(
        fake.serve, path=os.path.join(folder, "s.sock"))
    calls = []
    host = PtyHost(persist=True, sock_path=os.path.join(folder, "s.sock"))
    host.on_broker_stop = calls.append
    try:
        assert await host.attach()
        fake.writers[0].close()
        # The reconnect never waits for the exit status.
        assert await _wait_for(lambda: len(fake.writers) >= 2, timeout=10)
        assert any("link dropped" in r.message and r.levelname == "WARNING"
                   for r in caplog.records)
        if wait < 1:
            await asyncio.sleep(0.6)
        assert calls == []
    finally:
        await host.disconnect()
        server.close()
        await server.wait_closed()
        sleeper.kill()
        sleeper.wait()


@pytest.mark.asyncio
async def test_a_terminal_that_went_an_instant_before_is_counted(
        monkeypatch, short_dir):
    monkeypatch.setattr(ptyhost, "RECONNECT_FIRST_SECONDS", 30.0)
    sleeper = subprocess.Popen(["/bin/sleep", "60"])
    folder = short_dir
    fake = _FakeKeeper(sleeper.pid)
    server = await asyncio.start_unix_server(
        fake.serve, path=os.path.join(folder, "s.sock"))
    calls = []
    host = PtyHost(persist=True, sock_path=os.path.join(folder, "s.sock"))
    host.on_broker_stop = calls.append
    try:
        assert await host.attach()
        for name in ("live", "just", "long"):
            host._adopt({"handle": name, "pid": 0, "name": name})
        host.get("just").exited_at = time.time() - 1.0
        host.get("long").exited_at = time.time() - 60.0
        sleeper.kill()
        sleeper.wait()
        fake.writers[0].close()
        assert await _wait_for(lambda: calls, timeout=10)
        assert calls[0]["terminals"] == 2
    finally:
        await host.disconnect()
        server.close()
        await server.wait_closed()


# ── the daemon: one record, one line, one notice ─────────────────────────────


class _Watcher:
    def __init__(self):
        self.alerts = []

    def on_alerts(self, rows):
        self.alerts.extend(rows)


class _Desk:
    def __init__(self, tmp_path, monkeypatch, app_name="Google Chrome"):
        monkeypatch.setattr(daemon_broker_stop, "LOG_SETTLE_SECONDS", 0.0)
        monkeypatch.setattr(daemon_broker_stop.paths, "EVENT_LOG_PATH",
                            tmp_path / "events.jsonl")
        monkeypatch.setattr(daemon_broker_stop.paths, "CPU_WATCH_PATH",
                            tmp_path / "cpu.jsonl")
        self.tmp = tmp_path
        self.watcher = _Watcher()
        self.reads = []
        d = daemon_mod.BobDaemon(sessions_path=tmp_path / "sessions.json",
                                 identities_path=tmp_path / "ids.json")
        d.add_observer(self.watcher)
        d._pty.pid_path = str(tmp_path / "pty.pid")
        d._event_log = event_log.EventLog(path=tmp_path / "log.jsonl")
        d._event_log.open()

        async def read(start, end):
            self.reads.append((start, end))
            return app_name

        d._read_force_quit = read
        d._is_broker = lambda pid: False
        self.daemon = d
        self.stops = str(tmp_path / "pty-stops.json")

    def lines(self):
        return [r for r in self.daemon._event_log.recent()
                if r["kind"] == "terminal_host_stopped"]

    async def settle(self, lines: int = 1):
        await self.daemon._wait_broker_stop_tasks()
        assert await _wait_for(lambda: len(self.lines()) >= lines, timeout=10)


def _stop(**over):
    stop = {"pid": 77, "at": time.time(), "terminals": 10, "signal": 9,
            "exit_code": None}
    stop.update(over)
    return stop


def test_the_daemon_listens_for_a_stop_and_for_a_start(tmp_path, monkeypatch):
    """Both callbacks sit on one host; losing either is silent."""
    daemon = _Desk(tmp_path, monkeypatch).daemon
    assert daemon._pty.on_broker_stop == daemon._on_broker_stop
    assert daemon._pty.on_started == daemon._note_terminal_group


@pytest.mark.asyncio
async def test_a_kill_with_terminals_gives_one_line_and_one_notice(
        tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    desk.daemon._on_broker_stop(_stop())
    await desk.settle()
    [line] = desk.lines()
    [alert] = desk.watcher.alerts
    assert alert["kind"] == "notice"
    assert alert["title"] == "Your agents' terminals were cut off"
    assert alert["body"] == line["text"]
    assert "Google Chrome was force-quit" in line["text"]
    assert "10 agent terminals ended" in line["text"]
    assert line["detail"]["reason"] == "force_quit"
    assert line["detail"]["via"] == "live"
    [entry] = broker_stop.load(desk.stops)
    assert entry["noted"] and entry["app"] == "Google Chrome"


@pytest.mark.asyncio
async def test_an_unreadable_log_says_something_outside_ended_it(
        tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch, app_name="")
    desk.daemon._on_broker_stop(_stop(terminals=1))
    await desk.settle()
    assert "something outside Dark Army ended its terminal host (signal 9): " \
        "1 agent terminal ended" in desk.lines()[0]["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize("cause,terminals", [
    ("idle", 3), ("kill_switch", 3), ("shutdown", 3), ("mac_restart", 3),
    ("stranded", 0),
])
async def test_a_quiet_stop_is_recorded_and_interrupts_nobody(
        tmp_path, monkeypatch, cause, terminals):
    desk = _Desk(tmp_path, monkeypatch)
    broker_stop.record(desk.stops, {"pid": 77, "at": time.time(),
                                    "via": "self", "cause": cause,
                                    "terminals": terminals, "noted": False})
    desk.daemon._on_broker_stop(_stop(signal=None, exit_code=0, terminals=0))
    await desk.settle()
    assert desk.lines()[0]["detail"]["reason"] == cause
    assert desk.watcher.alerts == [] and desk.reads == []


@pytest.mark.asyncio
async def test_a_log_read_that_times_out_still_records(tmp_path, monkeypatch):
    slow = tmp_path / "log"
    slow.write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    slow.chmod(0o700)
    monkeypatch.setattr(broker_stop, "LOG_TOOL", str(slow))
    monkeypatch.setattr(daemon_broker_stop, "LOG_TIMEOUT_SECONDS", 0.3)
    desk = _Desk(tmp_path, monkeypatch)
    del desk.daemon._read_force_quit
    desk.daemon._on_broker_stop(_stop())
    await desk.settle()
    assert desk.lines()[0]["detail"]["reason"] == "signal"


def _dead_keeper(desk, rows=2):
    Path(desk.daemon._pty.pid_path).write_text("77")
    desk.daemon._session_states.update(
        {f"s{i}": {"hosted": True} for i in range(rows)})


@pytest.mark.asyncio
async def test_a_stop_found_at_the_next_start_is_recorded_once(
        tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    _dead_keeper(desk)
    await desk.daemon._look_for_missed_stops(leftover=False)
    desk.daemon._report_missed_stops()
    await desk.settle()
    assert desk.lines()[0]["text"] == (
        "Dark Army's terminal host stopped while Dark Army was not running, "
        "and left no reason: 2 agent terminals ended")
    # A clean quit: the system log is never read.
    assert desk.reads == []
    assert len(desk.watcher.alerts) == 1

    again = _Desk(tmp_path, monkeypatch)
    again.daemon._session_states.update({"s0": {"hosted": True}})
    await again.daemon._look_for_missed_stops(leftover=True)
    again.daemon._report_missed_stops()
    await again.daemon._wait_broker_stop_tasks()
    assert again.watcher.alerts == []
    assert len(broker_stop.load(desk.stops)) == 1


@pytest.mark.asyncio
async def test_a_cut_off_daemon_may_name_the_force_quit_at_the_next_start(
        tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    _dead_keeper(desk)
    hint = time.time() + 5
    (tmp_path / "events.jsonl").write_text("")
    os.utime(tmp_path / "events.jsonl", (hint, hint))
    await desk.daemon._look_for_missed_stops(leftover=True)
    desk.daemon._report_missed_stops()
    await desk.settle()
    [(start, end)] = desk.reads
    assert start == pytest.approx(hint - 15) and end == pytest.approx(hint + 75)
    text = desk.lines()[0]["text"]
    assert text.startswith("At about ") and "Google Chrome" in text


@pytest.mark.asyncio
async def test_the_connected_keeper_is_never_reported(tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    broker_stop.record(desk.stops, {"pid": 77, "cause": "kill_switch",
                                    "at": time.time(), "noted": False,
                                    "via": "kill_switch", "terminals": 4})
    desk.daemon._pty._broker_pid = 77
    await desk.daemon._look_for_missed_stops(leftover=False)
    desk.daemon._report_missed_stops()
    await desk.daemon._wait_broker_stop_tasks()
    assert desk.watcher.alerts == [] and desk.lines() == []
    assert broker_stop.load(desk.stops) == []


@pytest.mark.asyncio
async def test_a_stop_while_quitting_waits_for_the_next_start(
        tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    desk.daemon._shutdown_event.set()
    desk.daemon._on_broker_stop(_stop())
    assert await _wait_for(lambda: os.path.exists(desk.stops), timeout=10)
    assert broker_stop.load(desk.stops)[0]["noted"] is False
    assert desk.lines() == [] and desk.watcher.alerts == []


@pytest.mark.asyncio
async def test_a_stop_from_another_day_names_the_day(tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    at = time.time() - 3 * 86400
    desk.daemon._on_broker_stop(_stop(at=at))
    await desk.settle()
    then = time.localtime(at)
    day = time.strftime("%H:%M on ", then) + f"{then.tm_mday} " \
        + time.strftime("%b", then)
    assert desk.lines()[0]["text"].startswith(f"At {day} Google Chrome")
    assert desk.watcher.alerts[0]["body"] == desk.lines()[0]["text"]


@pytest.mark.asyncio
async def test_a_damaged_time_never_stops_the_look(tmp_path, monkeypatch):
    desk = _Desk(tmp_path, monkeypatch)
    _dead_keeper(desk)
    Path(desk.stops).write_text(json.dumps({"stops": [
        {"pid": 66, "at": "soon", "noted": False, "terminals": 1,
         "cause": "signal", "estimated": True},
        {"pid": 65, "at": [1], "noted": False}]}))
    await desk.daemon._look_for_missed_stops(leftover=True)
    desk.daemon._report_missed_stops()
    await desk.daemon._wait_broker_stop_tasks()
    assert all(e["noted"] for e in broker_stop.load(desk.stops))
