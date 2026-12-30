"""The CPU ledger (`cpu_watch.py`): labels carry no paths, the machine
tally groups a session with its descendants, the kernel thread reading
works on this Mac, and one real window writes a well-formed line."""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time

import pytest

from dark_army_daemon import cpu_watch, stall_watch


def test_spawn_label_names_program_and_subcommand_only():
    assert cpu_watch.spawn_label(["/usr/bin/git", "-C", "/secret/repo",
                                  "status", "--porcelain"]) == "git status"
    assert cpu_watch.spawn_label("ps -Ao pid=") == "ps"
    assert cpu_watch.spawn_label(["/bin/cat", "/Users/x/private.txt"]) == "cat"
    assert cpu_watch.spawn_label([]) == "?"


def test_route_key_folds_ids():
    assert cpu_watch.route_key("/api/state") == "/api/state"
    assert cpu_watch.route_key("/api/cards/3791048a-aaaa/messages/x") == \
        "/api/cards/*"


def test_parse_cputime_forms():
    assert cpu_watch.parse_cputime("0:00.09") == 0.09
    assert cpu_watch.parse_cputime("132:22.80") == 132 * 60 + 22.8
    assert cpu_watch.parse_cputime("1:02:03.5") == 3723.5
    assert cpu_watch.parse_cputime("1-00:00:01") == 86401


def test_thread_label():
    assert cpu_watch.thread_label("ThreadPoolExecutor-3_7") == "ThreadPoolExecutor-3"
    assert cpu_watch.thread_label("Thread-5 (_serve_daemon)") == "_serve_daemon"
    assert cpu_watch.thread_label("MainThread") == "MainThread"


def test_group_machine_folds_descendants_into_their_session():
    host, panel, broker, sess, pytest_w, git, other = 100, 101, 50, 60, 61, 102, 70
    rows = [
        (host, 1, 0, "/Applications/Dark Army.app/Contents/MacOS/Dark Army"),
        (panel, host, 0, "/Applications/Dark Army.app/Contents/Resources/"
                         "Dark Army.app/Contents/MacOS/Dark Army --hidden"),
        (broker, 1, 0, "/x/python -m dark_army_daemon.pty_broker --port 1"),
        (sess, broker, 0, "/Users/u/.local/bin/claude --name x"),
        (pytest_w, sess, 0, "/opt/python3.12 -m pytest -n auto"),
        (git, host, 0, "git status"),
        (other, 1, 0, "/System/WindowServer"),
    ]
    deltas = {host: 6, panel: 12, broker: 1, sess: 3, pytest_w: 30,
              git: 2, other: 9}
    groups = cpu_watch.group_machine(rows, deltas, host, {sess: "dark-army · Plan"})
    by = {g["group"]: g for g in groups}
    assert by["session: dark-army · Plan"]["cpu_s"] == 33
    assert by["dark-army: panel"]["cpu_s"] == 12
    assert by["dark-army: host (menu bar + daemon)"]["cpu_s"] == 6
    assert by["dark-army: host children"]["cpu_s"] == 2
    assert by["dark-army: pty broker"]["cpu_s"] == 1
    assert by["other: WindowServer"]["cpu_s"] == 9
    assert groups[0]["group"] == "session: dark-army · Plan"
    assert by["session: dark-army · Plan"]["programs"][0][0] == "python -m pytest"


def test_group_machine_counts_a_session_under_a_carrier():
    """Each hosted terminal is started by a carrier of its own; the carrier
    is Dark Army's and its child is the session."""
    host, broker, carrier, sess, tool = 100, 50, 51, 60, 61
    rows = [
        (host, 1, 0, "/Applications/Dark Army.app/Contents/MacOS/Dark Army"),
        # The keeper is a job itself: its parent is a carrier, not the app.
        (49, 1, 0, "/x/python -m dark_army_daemon.terminal_carrier "
                   "--sock /y/carrier-cd.sock"),
        (broker, 49, 0, "/x/python -m dark_army_daemon.pty_broker --port 1"),
        (carrier, 1, 0, "/x/python -m dark_army_daemon.terminal_carrier "
                        "--sock /y/carrier-ab.sock"),
        (sess, carrier, 0, "/Users/u/.local/bin/claude --name x"),
        (tool, sess, 0, "git status"),
    ]
    deltas = {broker: 1, carrier: 2, sess: 3, tool: 4}
    by = {g["group"]: g["cpu_s"] for g in
          cpu_watch.group_machine(rows, deltas, host, {sess: "Plan"})}
    assert by == {"session: Plan": 7, "dark-army: pty broker": 3}
    # Unlabelled, the carrier's child still names the session.
    groups = cpu_watch.group_machine(rows, deltas, host, {})
    assert "session: claude" in {g["group"] for g in groups}


def test_mach_threads_reads_this_process():
    reading = cpu_watch.MachThreads().read()
    assert reading, "Mach thread readings unavailable on this Mac"
    assert threading.get_native_id() in reading


def test_registry_drains():
    cpu_watch.count("x.test", 2)
    cpu_watch.record_time("t.test", 0.25)
    counts, timers = cpu_watch._REGISTRY.drain()
    assert counts["x.test"] == 2
    assert timers["t.test"] == {"n": 1, "total_ms": 250.0, "max_ms": 250.0}
    assert cpu_watch._REGISTRY.drain() == ({}, {})


def test_one_window_writes_a_private_line(tmp_path):
    ledger = tmp_path / "cpu-watch.jsonl"
    stop = threading.Event()

    def busy():
        while not stop.is_set():
            sum(i * i for i in range(2000))

    worker = threading.Thread(target=busy, name="busy-worker", daemon=True)
    worker.start()
    watch = cpu_watch.CpuWatch(ledger, window_s=0.6, sample_hz=50,
                               ps=lambda: [], labeller=lambda: {})
    try:
        watch.start()
        # Spawned until the first line lands: a spawn before the watch's own
        # first reset is (rightly) not counted in any window.
        deadline = time.time() + 60
        while time.time() < deadline and not ledger.exists():
            subprocess.run(["/usr/bin/true"])
            time.sleep(0.05)
    finally:
        watch.stop()
        stop.set()
    assert ledger.stat().st_mode & 0o777 == 0o600
    record = json.loads(ledger.read_text().splitlines()[0])
    host = record["host"]
    # Sampled more than once; the count itself is load-dependent (a busy CI
    # runner starves the sampler against the GIL-holding worker: 4 of 30 seen).
    assert host["samples"] >= 2
    assert any(t == "busy-worker" for t, _ in host["threads"])
    assert any(s["thread"] == "busy-worker" for s in host["hot_stacks"])
    assert host["spawns"].get("true", 0) >= 1
    assert "lock.late" in host["timers"]
    assert "cpu-watch" in cpu_watch.summary_line(record) or "host" in \
        cpu_watch.summary_line(record)
    # The hook comes off with the watch.
    assert not getattr(subprocess.Popen.__init__, "_cpu_watch", False)


def test_pause_flag_writes_nothing(tmp_path):
    ledger = tmp_path / "cpu.jsonl"
    flag = tmp_path / "cpu-watch.off"
    flag.write_text("")
    watch = cpu_watch.CpuWatch(ledger, window_s=0.2, ps=lambda: [],
                               pause_flag=flag)
    watch.start()
    time.sleep(0.6)
    watch.stop()
    assert not ledger.exists()


def test_trim_keeps_newest(tmp_path):
    p = tmp_path / "l.jsonl"
    p.write_text("".join(f"{i}\n" for i in range(200)))
    cpu_watch.trim(p, 100)
    lines = p.read_text().splitlines()
    assert len(lines) == 100 and lines[-1] == "199"


def test_read_ps_survives_non_ascii_command_lines(monkeypatch):
    """The app's embedded interpreter does not coerce to UTF-8; one
    non-ASCII (or invalid) command line must not sink the tally."""
    out = ("  10     1   0:01.50 /usr/bin/claude --name Zażółć · x\n"
           "  11    10   1:00.00 /bin/zsh\n").encode() + b"  12 1 0:00.10 bad\xff\n"

    class Done:
        stdout = out

    def fake_run(argv, **kw):
        assert "text" not in kw, "read_ps decodes itself"
        return Done()

    monkeypatch.setattr(cpu_watch.subprocess, "run", fake_run)
    rows = cpu_watch.read_ps()
    assert [r[0] for r in rows] == [10, 11, 12]
    assert rows[1][2] == 60.0


def test_a_late_wake_is_written_down_and_counted_once_an_hour(monkeypatch,
                                                              caplog):
    """An injected clock and sleep: one wake 4.4 s late, then quiet for
    several report periods."""
    monkeypatch.setattr(stall_watch, "REPORT_S", 10.0)
    now = [100.0]
    lates = [4.4] + [0.0] * 100

    async def sleep(seconds):
        if not lates:
            raise asyncio.CancelledError
        now[0] += seconds + lates.pop(0)

    sent = []
    cpu_watch._REGISTRY.drain()
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(stall_watch.watch(
            lambda *event: sent.append(event), lambda: now[0], sleep))
    counts, timers = cpu_watch._REGISTRY.drain()
    assert counts["loop.stood_still"] == 1
    assert timers["loop.late"]["n"] == 101
    assert [r.getMessage() for r in caplog.records
            if r.name == stall_watch.__name__] == \
        ["Dark Army stood still for 4.4 s"]
    assert sent == [("service_freeze_counted",
                     {"count": 1, "longest": "2_5s"})]


def test_spawn_caller_names_the_asking_function_past_the_git_helpers():
    from dark_army_daemon import cpu_watch as cw

    def _git_blocking():          # a forwarder: skipped
        return cw.spawn_caller()

    def outer():
        return _git_blocking()

    # This test module is not `dark_army_*`, so nothing on the stack names a
    # Dark Army caller: the honest answer is "?".
    assert outer() == "?"
    ns = {"__name__": "dark_army_daemon.example", "cw": cw}
    exec("def _git_blocking():\n    return cw.spawn_caller()\n"
         "def reader():\n    return _git_blocking()\n"
         "def wrap():\n    return reader()\n", ns)
    assert ns["wrap"]() == "example:reader"


def test_run_as_credits_an_executor_spawn_to_the_awaiting_coroutine():
    import asyncio
    import functools
    import subprocess
    from dark_army_daemon import cpu_watch as cw

    cw._drain_spawn_callers()
    cw._install_spawn_hook()
    try:
        ns = {"__name__": "dark_army_daemon.example", "cw": cw,
              "asyncio": asyncio, "functools": functools,
              "subprocess": subprocess}
        exec("def _git_blocking():\n"
             "    return subprocess.run(['true'])\n"
             "async def _run_git():\n"
             "    loop = asyncio.get_running_loop()\n"
             "    return await loop.run_in_executor(None, functools.partial(\n"
             "        cw.run_as, cw.caller_here(),\n"
             "        _git_blocking))\n"
             "async def board_reader():\n"
             "    await _run_git()\n", ns)
        asyncio.run(ns["board_reader"]())
    finally:
        cw._remove_spawn_hook()
    assert cw._drain_spawn_callers().get("true <- example:board_reader") == 1
