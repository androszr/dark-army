"""Each hosted terminal gets its own macOS app group (coalition).

The real cases here start launchd jobs, so they use a label prefix of their
own, a keeper with its own socket and pid file, and stop only processes they
started, by pid. The keeper on `~/.dark-army/pty.sock` is never touched.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time

import psutil
import pytest

from dark_army_daemon import broker_stop, pty_broker, ptyhost, terminal_carrier
from dark_army_daemon.ptyhost import PtyHost

HOST_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREFIX = f"com.dark-army.test-terminal.{os.getpid()}."
_LAUNCHCTL = "/bin/launchctl"


def _gui_domain() -> bool:
    try:
        return subprocess.run(
            [_LAUNCHCTL, "print", f"gui/{os.getuid()}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


needs_launchd = pytest.mark.skipif(
    not _gui_domain(), reason="no graphical login session: gui/<uid> absent")


def _labels() -> list:
    out = subprocess.run([_LAUNCHCTL, "list"], capture_output=True, text=True,
                         timeout=20).stdout
    return [line.split()[-1] for line in out.splitlines() if PREFIX in line]


def _carrier_files(folder: str) -> list:
    try:
        return [n for n in os.listdir(folder) if n.startswith("carrier-")]
    except OSError:
        return []


class _Coalitions(ctypes.Structure):
    _fields_ = [("ids", ctypes.c_uint64 * 2), ("reserved", ctypes.c_uint64 * 3)]


def _coalition(pid: int) -> tuple:
    """(resource, jetsam) ids of `pid`; read only."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    info = _Coalitions()
    got = lib.proc_pidinfo(int(pid), 20, ctypes.c_uint64(0),
                           ctypes.byref(info), ctypes.sizeof(info))
    assert got > 0, f"no coalition for {pid}: {ctypes.get_errno()}"
    return info.ids[0], info.ids[1]


def _alive(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


async def _wait_for(predicate, timeout: float = 20.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return predicate()


def _folder() -> str:
    # AF_UNIX paths are capped at 104 bytes; pytest's tmp_path is longer.
    return tempfile.mkdtemp(prefix="bobcar-", dir="/tmp")


@pytest.fixture
def folder(monkeypatch):
    path = _folder()
    monkeypatch.setattr(terminal_carrier, "LABEL_PREFIX", PREFIX)
    monkeypatch.setattr(ptyhost, "KEEPER_LABEL_PREFIX", PREFIX)
    # The job's interpreter has to find this package, as `_spawn_broker`
    # arranges for a real keeper.
    monkeypatch.setenv("PYTHONPATH", HOST_DIR)
    # A busy runner is not what these tests measure: the shipped budgets are
    # pinned by `test_the_budgets_fit_inside_one_request` alone.
    monkeypatch.setattr(terminal_carrier, "START_BUDGET_SECONDS", 30.0)
    monkeypatch.setattr(terminal_carrier, "REPLY_BUDGET_SECONDS", 15.0)
    monkeypatch.setattr(terminal_carrier, "_BOOTOUT_SECONDS", 20.0)
    monkeypatch.setattr(ptyhost, "BROKER_RPC_TIMEOUT", 75.0)
    yield path
    deadline = time.time() + 10.0
    while time.time() < deadline and (_labels() or _carrier_files(path)):
        time.sleep(0.05)
    left_labels, left_files = _labels(), _carrier_files(path)
    for label in left_labels:  # only this process's own prefix
        subprocess.run([_LAUNCHCTL, "bootout", f"gui/{os.getuid()}/{label}"],
                       capture_output=True, timeout=20)
    shutil.rmtree(path, ignore_errors=True)
    assert left_labels == []
    assert left_files == []


# ── a real keeper of this test's own ───────────────────────────────────────

_KEEPER = (
    "import sys\n"
    "from dark_army_daemon import terminal_carrier as t\n"
    "t.LABEL_PREFIX = sys.argv[1]\n"
    "t.START_BUDGET_SECONDS = 30.0\n"
    "t.REPLY_BUDGET_SECONDS = 15.0\n"
    "from dark_army_daemon import pty_broker, ptyhost\n"
    # It clamps a close's grace to this.
    "ptyhost.CLOSE_GRACE_SECONDS = 30.0\n"
    "sys.exit(pty_broker.main(sys.argv[2:]))\n")


class _Keeper:
    def __init__(self, folder: str, own_groups: bool = True):
        self.folder = folder
        self.sock = os.path.join(folder, "s.sock")
        self.pidfile = os.path.join(folder, "s.pid")
        argv = [sys.executable, "-c", _KEEPER, PREFIX, "--sock", self.sock,
                "--pidfile", self.pidfile, "--port", "0"]
        if own_groups:
            argv.append("--own-groups")
        env = dict(os.environ, PYTHONPATH=HOST_DIR)
        self.proc = subprocess.Popen(
            argv, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pids: list = []

    async def host(self) -> PtyHost:
        assert await _wait_for(lambda: os.path.exists(self.pidfile))
        host = PtyHost(persist=True, sock_path=self.sock,
                       pid_path=self.pidfile, own_groups=True)
        assert await host.attach()
        return host

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
        for pid in self.pids:  # only processes these tests started
            # Never 0: `os.kill(0, …)` signals this test run's own group.
            if pid > 0 and _alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass


@pytest.fixture
def keeper(folder):
    k = _Keeper(folder)
    hosts: list = []
    k.hosts = hosts
    yield k
    k.stop()


async def _host(keeper) -> PtyHost:
    host = await keeper.host()
    keeper.hosts.append(host)
    return host


async def _open(host, keeper, tmp_path, argv, name="t"):
    ok, detail, pid = await host.start(str(tmp_path), argv, name)
    assert ok, detail
    keeper.pids.append(pid)
    term = host.get(host.owns(pid) or "")
    assert term is not None
    # 0 is a terminal that fell back to the old way; no test may signal it.
    assert term.carrier_pid > 0, "the terminal got no carrier"
    keeper.pids.append(term.carrier_pid)
    return term


async def _finish(host) -> None:
    for term in list(host.terminals()):
        await host.close(term.handle, grace=0.5)
    await host.disconnect()


def _py(body: str, *args: str) -> list:
    return [sys.executable, "-c", body, *args]


def _text(term) -> str:
    return "".join(term.screen.text())


# Writes its own pid and one child's, then waits.
_PARENT = (
    "import json, os, subprocess, sys, time\n"
    "child = subprocess.Popen(['/bin/sleep', '60'])\n"
    "with open(sys.argv[1] + '.tmp', 'w') as fh:\n"
    "    json.dump([os.getpid(), child.pid], fh)\n"
    "os.replace(sys.argv[1] + '.tmp', sys.argv[1])\n"
    "time.sleep(60)\n")


async def _pids_from(path) -> list:
    assert await _wait_for(lambda: os.path.exists(path))
    with open(path) as fh:
        return json.load(fh)


@needs_launchd
@pytest.mark.asyncio
async def test_the_reported_pid_is_the_agent_leading_its_own_terminal(
        keeper, tmp_path):
    host = await _host(keeper)
    body = ("import os, time\n"
            "print('P', os.getpid(), os.getsid(0), os.getpgrp(), "
            "os.tcgetpgrp(0), os.getppid(), 'END', flush=True)\n"
            "time.sleep(60)\n")
    term = await _open(host, keeper, tmp_path, _py(body))
    assert await _wait_for(lambda: "END" in _text(term))
    words = _text(term).split()
    at = words.index("P")
    pid, sid, pgrp, fg, ppid = (int(w) for w in words[at + 1:at + 6])
    assert pid == sid == pgrp == fg == term.pid
    assert ppid == term.carrier_pid != keeper.proc.pid
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_the_agent_gets_the_callers_folder_and_environment(
        keeper, tmp_path):
    host = await _host(keeper)
    body = ("import os, time\n"
            "print('E', os.getcwd(), os.environ['TERM'], "
            "os.environ['COLUMNS'], 'END', flush=True)\n"
            "time.sleep(60)\n")
    ok, detail, pid = await host.start(str(tmp_path), _py(body), "env",
                                       cols=200, rows=30)
    assert ok, detail
    keeper.pids.append(pid)
    term = host.get(host.owns(pid))
    assert await _wait_for(lambda: "END" in _text(term))
    text = _text(term)
    assert os.path.realpath(str(tmp_path)) in text.replace(" E ", " ")
    assert f"{ptyhost.TERM} 200 END" in text
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
@pytest.mark.parametrize("body, code", [
    ("import sys; sys.exit(7)", 7),
    ("import os, signal; os.kill(os.getpid(), signal.SIGKILL)",
     -signal.SIGKILL),
])
async def test_the_exit_status_is_the_agents_own(keeper, tmp_path, body, code):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, _py(body))
    assert await _wait_for(lambda: term.exited)
    assert term.returncode == code
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_resize_reaches_the_agent(keeper, tmp_path):
    host = await _host(keeper)
    body = ("import os, signal, time\n"
            "def show(*_):\n"
            "    s = os.get_terminal_size(0)\n"
            "    print('S', s.columns, s.lines, 'END', flush=True)\n"
            "signal.signal(signal.SIGWINCH, show)\n"
            "print('READY', flush=True)\n"
            "while True: time.sleep(0.05)\n")
    term = await _open(host, keeper, tmp_path, _py(body))
    assert await _wait_for(lambda: "READY" in _text(term))
    assert host.resize(term.handle, 90, 20)
    assert await _wait_for(lambda: "S 90 20 END" in _text(term))
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_ctrl_c_interrupts_the_agent(keeper, tmp_path):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, ["/bin/cat"])
    assert host.write(term.handle, "up\r")
    assert await _wait_for(lambda: "up" in _text(term))
    assert host.write(term.handle, "\x03")
    assert await _wait_for(lambda: term.exited)
    assert term.returncode == -signal.SIGINT
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_close_ends_on_the_hangup_within_the_grace(keeper, tmp_path):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, ["/bin/cat"])
    pid, carrier = term.pid, term.carrier_pid
    began = time.monotonic()
    # A grace no busy runner reaches: only the hangup can end it this soon.
    assert await host.close(term.handle, grace=30.0)
    assert time.monotonic() - began < 20.0
    assert await _wait_for(lambda: not _alive(pid) and not _alive(carrier))
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_a_detached_child_survives_close(keeper, tmp_path):
    host = await _host(keeper)
    out = str(tmp_path / "pids")
    body = _PARENT.replace("['/bin/sleep', '60'])",
                           "['/bin/sleep', '60'], start_new_session=True)")
    term = await _open(host, keeper, tmp_path, _py(body, out))
    _agent, child = await _pids_from(out)
    keeper.pids.append(child)
    carrier = term.carrier_pid
    assert await host.close(term.handle)
    assert await _wait_for(lambda: not _alive(carrier))
    assert _alive(child)
    os.kill(child, signal.SIGKILL)  # started by this test
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_ending_the_keeper_takes_agents_and_carriers(keeper, tmp_path):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, ["/bin/cat"])
    pid, carrier = term.pid, term.carrier_pid
    await host.disconnect()
    keeper.proc.send_signal(signal.SIGTERM)  # this test's own keeper
    keeper.proc.wait(10)
    assert await _wait_for(lambda: not _alive(pid) and not _alive(carrier))


@needs_launchd
@pytest.mark.asyncio
async def test_a_carrier_that_dies_does_not_mark_a_live_agent_exited(
        keeper, tmp_path):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, ["/bin/cat"])
    pid, carrier = term.pid, term.carrier_pid
    os.kill(carrier, signal.SIGKILL)  # this test's own carrier
    assert await _wait_for(lambda: not _alive(carrier))
    await asyncio.sleep(1.2)  # two polls of the agent's pid
    assert not term.exited and _alive(pid)
    assert host.write(term.handle, "still\r")
    assert await _wait_for(lambda: "still" in _text(term))
    assert await host.close(term.handle, grace=0.5)
    assert await _wait_for(lambda: not _alive(pid))
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_a_second_host_finds_the_same_handles_pids_and_carriers(
        keeper, tmp_path):
    host = await _host(keeper)
    term = await _open(host, keeper, tmp_path, ["/bin/cat"])
    handle, pid, carrier = term.handle, term.pid, term.carrier_pid
    await host.disconnect()
    other = await _host(keeper)
    assert other.owns(pid) == handle
    assert other.get(handle).carrier_pid == carrier
    assert other.carrier_pids() == [carrier]
    await _finish(other)


@needs_launchd
@pytest.mark.asyncio
async def test_a_program_that_is_not_there_opens_nothing(keeper, tmp_path):
    host = await _host(keeper)
    ok, detail, pid = await host.start(
        str(tmp_path), ["/nonexistent/program"], "gone")
    assert not ok and pid is None
    # The keeper's engine names the program it could not start.
    assert detail.startswith("could not start program")
    assert host.terminals() == []
    await _finish(host)


# ── a keeper that is itself a launchd job ──────────────────────────────────

# A keeper that closes itself within the test's patience.
_IDLE_KEEPER = _KEEPER.replace(
    "sys.exit(pty_broker.main",
    "pty_broker.IDLE_EXIT_SECONDS = 0.5\n"
    "pty_broker.ORPHAN_CHECK_SECONDS = 0.05\n"
    "sys.exit(pty_broker.main")


class _JobKeeper:
    """A test's own keeper started the daemon's way: own socket, pid file and
    label prefix. Only processes it can prove are its own are ever ended."""

    def __init__(self, folder: str):
        self.sock = os.path.join(folder, "s.sock")
        self.pidfile = os.path.join(folder, "s.pid")
        self.pids: list = []
        self.hosts: list = []

    def command(self, wrapper: str = _KEEPER) -> tuple:
        return ([sys.executable, "-c", wrapper, PREFIX, "--sock", self.sock,
                 "--pidfile", self.pidfile, "--port", "0", "--own-groups"],
                dict(os.environ, PYTHONPATH=HOST_DIR))

    def host(self, wrapper: str | None = _KEEPER) -> PtyHost:
        host = PtyHost(persist=True, sock_path=self.sock,
                       pid_path=self.pidfile, own_groups=True,
                       keeper_job=True)
        if wrapper is not None:  # None: the daemon's own command line
            host._keeper_command = lambda: self.command(wrapper)
        self.hosts.append(host)
        return host

    def pid(self) -> int:
        try:
            with open(self.pidfile) as fh:
                return int(fh.read().strip())
        except (OSError, ValueError):
            return 0

    def stop(self) -> None:
        pid = self.pid()
        try:
            mine = pid > 0 and self.sock in psutil.Process(pid).cmdline()
        except psutil.Error:
            mine = False
        if mine:
            os.kill(pid, signal.SIGTERM)
            deadline = time.time() + 10.0
            while time.time() < deadline and _alive(pid):
                time.sleep(0.02)
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)
        for held in self.pids:  # only processes these tests started
            if held > 0 and _alive(held):
                try:
                    os.kill(held, signal.SIGKILL)
                except OSError:
                    pass


@pytest.fixture
def job_keeper(folder, monkeypatch):
    # The link drops at teardown; nothing may start another keeper then.
    monkeypatch.setattr(ptyhost, "RECONNECT_FIRST_SECONDS", 60.0)
    k = _JobKeeper(folder)
    yield k
    k.stop()


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_shares_no_group_with_its_starter(job_keeper):
    host = job_keeper.host(None)
    read = []
    host.on_keeper = lambda *said: read.append(said)
    assert await host.attach()
    pid = job_keeper.pid()
    assert pid and pid == host._broker_pid
    mine, keeper = _coalition(os.getpid()), _coalition(pid)
    assert keeper[0] != mine[0] and keeper[1] != mine[1]
    parent = psutil.Process(pid).parent()
    assert terminal_carrier.MODULE in parent.cmdline()
    assert read == [("apart", "job", "none")]
    await host.disconnect()


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_gives_each_terminal_its_own_group(
        job_keeper, tmp_path):
    keeper = job_keeper
    host = keeper.host()
    assert await host.attach()
    seen = []
    for name in ("one", "two"):
        out = str(tmp_path / name)
        term = await _open(host, keeper, tmp_path, _py(_PARENT, out), name)
        agent, child = await _pids_from(out)
        keeper.pids.extend([agent, child])
        assert agent == term.pid
        seen.append((term, agent, child))
    broker = _coalition(keeper.pid())
    test = _coalition(os.getpid())
    groups = []
    for term, agent, child in seen:
        mine = _coalition(child)
        assert mine == _coalition(agent) == _coalition(term.carrier_pid)
        for index in (0, 1):
            assert mine[index] != broker[index]
            assert mine[index] != test[index]
        groups.append(mine)
    assert groups[0][0] != groups[1][0]
    assert groups[0][1] != groups[1][1]
    assert host.carrier_pids() and len(host.carrier_pids()) == 2
    await _finish(host)


_STAND_IN = (
    "import asyncio, json, os, sys\n"
    "from dark_army_daemon import ptyhost\n"
    "ptyhost.KEEPER_LABEL_PREFIX = sys.argv[1]\n"
    "async def run():\n"
    "    want = json.loads(sys.argv[2])\n"
    "    host = ptyhost.PtyHost(persist=True, sock_path=want['sock'],\n"
    "        pid_path=want['pidfile'], own_groups=True, keeper_job=True)\n"
    "    host._keeper_command = lambda: (want['argv'], dict(os.environ))\n"
    "    ok, detail, pid = await host.start(want['cwd'], ['/bin/cat'], 'cat')\n"
    "    assert ok, detail\n"
    "    print(json.dumps({'handle': host.owns(pid), 'pid': pid,\n"
    "                      'keeper': host._broker_pid}), flush=True)\n"
    "    await asyncio.sleep(60)\n"
    "asyncio.run(run())\n")


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_and_its_agent_outlive_a_killed_starter(
        job_keeper, tmp_path, monkeypatch):
    argv, env = job_keeper.command()
    want = {"sock": job_keeper.sock, "pidfile": job_keeper.pidfile,
            "argv": argv, "cwd": str(tmp_path)}
    stand_in = subprocess.Popen(
        [sys.executable, "-c", _STAND_IN, PREFIX, json.dumps(want)], env=env,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True)
    try:
        said = json.loads(await asyncio.wait_for(
            asyncio.to_thread(stand_in.stdout.readline), 60.0))
    finally:
        stand_in.kill()  # this test's own stand-in, without warning
        stand_in.wait(10)
        stand_in.stdout.close()
    job_keeper.pids.append(said["pid"])
    assert _alive(said["keeper"]) and _alive(said["pid"])
    host = job_keeper.host()
    monkeypatch.setattr(host, "_keeper_command",
                        lambda: pytest.fail("a second keeper was started"))
    assert await host.attach()
    assert host._broker_pid == said["keeper"]
    assert host.owns(said["pid"]) == said["handle"]
    await _finish(host)


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_that_idles_out_stays_gone(job_keeper):
    host = job_keeper.host(_IDLE_KEEPER)
    assert await host.attach()
    pid = job_keeper.pid()
    watch = broker_stop.ExitWatch(pid)
    await host.disconnect()
    status = None

    def _ended() -> bool:
        nonlocal status
        if status is None:
            status = watch.poll()
        return status is not None

    assert await _wait_for(_ended)
    watch.close()
    assert broker_stop.decode_status(status) == (None, 0)
    stops = broker_stop.load(broker_stop.beside(job_keeper.pidfile))
    assert [(s["pid"], s["cause"]) for s in stops] == [(pid, "idle")]
    await asyncio.sleep(0.1)  # two checks later
    assert not _alive(pid) and job_keeper.pid() in (0, pid)
    assert await _wait_for(lambda: not _labels())


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_ended_by_a_signal_is_still_reported(job_keeper):
    host = job_keeper.host()
    stops = []
    host.on_broker_stop = stops.append
    assert await host.attach()
    pid = job_keeper.pid()
    os.kill(pid, signal.SIGKILL)  # this test's own keeper
    assert await _wait_for(lambda: stops)
    assert stops[0]["pid"] == pid and stops[0]["signal"] == signal.SIGKILL
    await host.disconnect()


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_started_over_a_live_one_leaves_it_alone(job_keeper):
    host = job_keeper.host()
    assert await host.attach()
    pid = job_keeper.pid()
    await host.disconnect()
    await host._start_keeper()
    assert await _wait_for(lambda: len(_labels()) == 1)
    assert job_keeper.pid() == pid and _alive(pid)
    assert await host.attach()
    assert host._broker_pid == pid
    await host.disconnect()


@needs_launchd
@pytest.mark.asyncio
async def test_keeper_job_gets_the_environment_over_the_socket_only(
        job_keeper, folder, monkeypatch):
    seen = os.path.join(folder, "seen.plist")
    monkeypatch.setattr(terminal_carrier, "LAUNCHCTL", _stub(folder, (
        "import os, shutil, sys\n"
        "if sys.argv[1] == 'bootstrap':\n"
        f"    shutil.copy(sys.argv[3], {seen!r})\n"
        f"os.execv({_LAUNCHCTL!r}, [{_LAUNCHCTL!r}, *sys.argv[1:]])\n")))
    marker = "s3cr3t-marker-" + "y" * 8
    monkeypatch.setenv("BOB_TEST_SECRET", marker)
    host = job_keeper.host()
    assert await host.attach()
    keeper = psutil.Process(job_keeper.pid())
    assert keeper.environ()["BOB_TEST_SECRET"] == marker
    with open(seen, "rb") as fh:
        raw = fh.read()
    job = plistlib.loads(raw)
    assert marker.encode() not in raw
    assert set(job["EnvironmentVariables"]) <= set(terminal_carrier.ENV_KEYS)
    assert job["Label"].startswith(PREFIX)
    assert marker not in " ".join(keeper.parent().cmdline())
    await host.disconnect()


# ── launchd says no: the terminal opens the old way, once ──────────────────

def _stub(folder: str, body: str) -> str:
    path = os.path.join(folder, "launchctl")
    with open(path, "w") as fh:
        fh.write(f"#!{sys.executable}\n{body}")
    os.chmod(path, 0o755)
    return path


def _calls(folder: str) -> list:
    try:
        with open(os.path.join(folder, "calls")) as fh:
            return fh.read().split()
    except OSError:
        return []


_NOTE = ("import os, sys\n"
         "here = os.path.dirname(os.path.abspath(__file__))\n"
         "open(os.path.join(here, 'calls'), 'a').write(sys.argv[1] + ' ')\n")

# A job that "starts" and connects, but is not the carrier.
_IMPOSTOR = _NOTE + (
    "import plistlib, subprocess\n"
    "if sys.argv[1] == 'bootstrap':\n"
    "    sock = plistlib.load(open(sys.argv[3], 'rb'))['ProgramArguments'][-1]\n"
    "    subprocess.Popen([sys.executable, '-c',\n"
    "        'import socket, sys, time; s = socket.socket(socket.AF_UNIX);'\n"
    "        's.connect(sys.argv[1]); s.settimeout(10); s.recv(1)', sock],\n"
    "        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,\n"
    "        stderr=subprocess.DEVNULL)\n")


def test_the_budgets_fit_inside_one_request():
    """The daemon stops waiting for a start at `BROKER_RPC_TIMEOUT`; a start
    still running then would open a terminal nobody was told about."""
    assert (terminal_carrier.START_BUDGET_SECONDS
            + terminal_carrier.REPLY_BUDGET_SECONDS
            + terminal_carrier._BOOTOUT_SECONDS) < ptyhost.BROKER_RPC_TIMEOUT


@pytest.mark.asyncio
@pytest.mark.parametrize("body, reason, budget", [
    (_NOTE + "sys.exit(5 if sys.argv[1] == 'bootstrap' else 0)\n",
     "launchctl_failed", 30.0),
    # These two wait the whole budget out.
    (_NOTE, "timed_out", 5.0),
    (_IMPOSTOR, "bad_peer", 8.0),
])
async def test_a_refused_start_opens_the_old_way_exactly_once(
        folder, tmp_path, monkeypatch, caplog, body, reason, budget):
    monkeypatch.setattr(terminal_carrier, "LAUNCHCTL", _stub(folder, body))
    monkeypatch.setattr(terminal_carrier, "START_BUDGET_SECONDS", budget)
    host = PtyHost(own_groups=True, carrier_dir=folder)
    with caplog.at_level(logging.WARNING, logger="dark-army.ptyhost"):
        ok, detail, pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
    assert ok, detail
    term = host.get(host.owns(pid))
    assert term.carrier_pid == 0 and term.group_reason == reason
    assert len(host.terminals()) == 1
    assert psutil.Process(pid).ppid() == os.getpid()
    assert _calls(folder) == ["bootstrap", "bootout"]
    assert _carrier_files(folder) == []
    assert [r for r in caplog.records if reason in r.getMessage()]
    await host.close_all()


@pytest.mark.asyncio
async def test_a_refused_start_of_a_missing_program_answers_once(
        folder, tmp_path, monkeypatch):
    monkeypatch.setattr(terminal_carrier, "LAUNCHCTL", _stub(
        folder, _NOTE + "sys.exit(5 if sys.argv[1] == 'bootstrap' else 0)\n"))
    host = PtyHost(own_groups=True, carrier_dir=folder)
    ok, detail, pid = await host.start(
        str(tmp_path), ["/nonexistent/program"], "gone")
    assert not ok and pid is None
    assert detail.startswith("could not start program")
    assert host.terminals() == []


@needs_launchd
@pytest.mark.asyncio
async def test_no_secret_reaches_the_plist_the_job_or_the_log(
        folder, tmp_path, monkeypatch, caplog):
    seen = os.path.join(folder, "seen.plist")
    monkeypatch.setattr(terminal_carrier, "LAUNCHCTL", _stub(folder, (
        "import os, shutil, sys\n"
        "if sys.argv[1] == 'bootstrap':\n"
        f"    shutil.copy(sys.argv[3], {seen!r})\n"
        f"os.execv({_LAUNCHCTL!r}, [{_LAUNCHCTL!r}, *sys.argv[1:]])\n")))
    marker = "s3cr3t-marker-" + "x" * 8
    monkeypatch.setenv("BOB_TEST_SECRET", marker)
    host = PtyHost(own_groups=True, carrier_dir=folder)
    with caplog.at_level(logging.DEBUG):
        ok, detail, pid = await host.start(
            str(tmp_path), ["/bin/sleep", "31"], "s")
    assert ok, detail
    term = host.get(host.owns(pid))
    assert term.carrier_pid
    with open(seen, "rb") as fh:
        raw = fh.read()
    job = plistlib.loads(raw)
    assert marker.encode() not in raw and b"sleep" not in raw
    assert set(job["EnvironmentVariables"]) <= set(terminal_carrier.ENV_KEYS)
    assert job["Label"].startswith(PREFIX)
    assert job["LaunchOnlyOnce"] is True and job["RunAtLoad"] is True
    assert job["ProcessType"] == "Interactive"
    argv = psutil.Process(term.carrier_pid).cmdline()
    assert marker not in " ".join(argv) and "31" not in argv
    assert marker not in caplog.text
    await host.close_all()


@pytest.mark.asyncio
async def test_a_slow_start_does_not_hold_up_another_terminal(
        folder, tmp_path, monkeypatch):
    release = asyncio.Event()

    async def _slow(argv, cwd, env, slave, where):
        if argv[-1] == "slow":
            await release.wait()
        raise terminal_carrier.CarrierUnavailable("timed_out")

    monkeypatch.setattr(terminal_carrier, "start", _slow)
    sock, pidfile = os.path.join(folder, "s.sock"), os.path.join(folder, "s.pid")
    broker = pty_broker.Broker(0, sock, pidfile, own_groups=True)
    await broker.start()
    host = PtyHost(persist=True, sock_path=sock, pid_path=pidfile)
    try:
        assert await host.attach()
        ok, detail, pid = await host.start(str(tmp_path), ["/bin/cat"], "cat")
        assert ok, detail
        term = host.get(host.owns(pid))
        slow = asyncio.create_task(host.start(
            str(tmp_path), ["/bin/sh", "-c", "exec /bin/cat", "slow"], "slow"))
        await asyncio.sleep(0.2)
        assert host.write(term.handle, "quick\r")
        assert await _wait_for(lambda: "quick" in _text(term), timeout=5.0)
        assert not slow.done()
        release.set()
        ok, detail, _pid = await slow
        assert ok, detail
    finally:
        release.set()
        await broker.engine.close_all()
        await host.disconnect()
        broker._watch_task.cancel()
        broker._server.close()
        ptyhost.install(None)


@pytest.mark.asyncio
async def test_a_keeper_removes_what_a_cut_off_start_left(folder):
    names = ["carrier-0123456789ab.sock", "carrier-0123456789ab.plist"]
    for name in names + ["carrier-notes.txt"]:
        open(os.path.join(folder, name), "w").close()
    broker = pty_broker.Broker(0, os.path.join(folder, "s.sock"),
                               os.path.join(folder, "s.pid"), own_groups=True)
    await broker.start()
    try:
        assert _carrier_files(folder) == ["carrier-notes.txt"]
    finally:
        broker._watch_task.cancel()
        broker._server.close()
        ptyhost.install(None)
        os.unlink(os.path.join(folder, "carrier-notes.txt"))


def test_the_carrier_half_imports_no_event_loop():
    probe = ("import sys; import dark_army_daemon.terminal_carrier; "
             "print('asyncio' in sys.modules, 'psutil' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True,
                         text=True, env=dict(os.environ, PYTHONPATH=HOST_DIR),
                         timeout=60)
    assert out.stdout.split() == ["False", "False"], out.stderr
