"""`tools/suite_lock.py`: whole test runs take turns on one Mac.

Every case points the lock at `tmp_path` and clears the re-entry variable, so
a run of this file never queues behind (or ahead of) a real agent's suite.
The processes are real: the queue is a kernel `flock`, and only two live
wrappers show that the second one waits and then runs.
"""

from __future__ import annotations

import ast
import fcntl
import importlib.util
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools" / "suite_lock.py"


def _load():
    spec = importlib.util.spec_from_file_location("suite_lock_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def lock(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "l"
    # The suite itself may run from a card's folder, which would be counted.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(path))
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_HELD", raising=False)
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_TIMEOUT", raising=False)
    # A Review & merge helper runs this suite too.
    monkeypatch.delenv("BOB_COMPANION_ORIGIN", raising=False)
    return path


def _wrapper(*args: str, **kwargs) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, str(TOOL), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)


def _run(*args: str, timeout: float = 30) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL), *args], text=True,
                          capture_output=True, timeout=timeout)


def _hold(path: Path):
    """The test process itself holding the lock, on its own open file."""
    handle = open(path, "a+")
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


def test_an_uncontended_run_passes_the_exit_code_and_leaves_a_holder_line(lock):
    done = _run("--label", "unit", "--", sys.executable, "-c",
                f"import sys; sys.stdout.write(open({str(lock)!r}).read()); sys.exit(3)")
    assert done.returncode == 3
    line = json.loads(done.stdout)
    assert line["label"] == "unit" and isinstance(line["pid"], int) and line["since"] > 0
    assert "waiting" not in done.stderr
    assert _run("--", sys.executable, "-c", "pass").returncode == 0


def test_two_suites_queue_one_after_the_other(lock, tmp_path):
    marks = tmp_path / "marks"
    child = ("import time; f=open(%r,'a'); f.write('start %%f\\n' %% time.time()); f.flush(); "
             "time.sleep(1); f.write('end %%f\\n' %% time.time()); f.close()" % str(marks))
    first = _wrapper("--label", "first", "--", sys.executable, "-c", child)
    time.sleep(0.4)  # the first has the lock before the second starts
    second = _wrapper("--label", "second", "--", sys.executable, "-c", child)
    _, first_err = first.communicate(timeout=30)
    _, second_err = second.communicate(timeout=30)
    assert first.returncode == 0 and second.returncode == 0
    assert f"waiting for another suite (pid {first.pid}" in second_err
    assert "first" in second_err and "since" in second_err
    assert "waiting" not in first_err
    rows = [line.split() for line in marks.read_text().splitlines()]
    assert [r[0] for r in rows] == ["start", "end", "start", "end"], rows
    assert float(rows[1][1]) <= float(rows[2][1])


def test_a_killed_holder_lets_the_next_suite_straight_in(lock):
    # Its own session, so the orphaned `sleep 300` can be reaped by group,
    # never by a name that would match another process on this Mac.
    first = _wrapper("--", "sleep", "300", start_new_session=True)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not (lock.exists() and lock.read_text().strip()):
        time.sleep(0.05)
    assert lock.read_text().strip(), "the first wrapper never took the lock"
    try:
        first.send_signal(signal.SIGKILL)
        first.wait(timeout=60)
        _assert_next_suite_gets_straight_in()
    finally:
        try:
            os.killpg(first.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _assert_next_suite_gets_straight_in():
    started = time.monotonic()
    done = _run("--", sys.executable, "-c", "pass")
    assert done.returncode == 0
    assert time.monotonic() - started < 3 + 1.5  # acquires within 3 s of the kill


def test_a_wait_that_runs_out_exits_75_and_runs_nothing(lock, tmp_path):
    marker = tmp_path / "ran"
    held = _hold(lock)
    try:
        started = time.monotonic()
        done = _run("--timeout", "2", "--", sys.executable, "-c",
                    f"open({str(marker)!r}, 'w').close()")
    finally:
        held.close()
    assert done.returncode == 75
    assert "gave up after" in done.stderr and "nothing ran" in done.stderr
    assert "not a test failure" in done.stderr
    assert not marker.exists()
    assert time.monotonic() - started < 15


def test_re_entry_from_a_living_holder_runs_at_once_and_a_dead_pid_waits(lock, monkeypatch):
    held = _hold(lock)
    try:
        monkeypatch.setenv("DARK_ARMY_SUITE_LOCK_HELD", str(os.getpid()))
        again = _run("--timeout", "1", "--", sys.executable, "-c", "pass")
        assert again.returncode == 0 and "waiting" not in again.stderr
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        monkeypatch.setenv("DARK_ARMY_SUITE_LOCK_HELD", str(dead.pid))
        stale = _run("--timeout", "1", "--", sys.executable, "-c", "pass")
        assert stale.returncode == 75 and "waiting for another suite" in stale.stderr
    finally:
        held.close()


def test_the_child_carries_the_re_entry_variable_naming_the_wrapper(lock):
    done = _run("--", sys.executable, "-c",
                "import os; print(os.environ['DARK_ARMY_SUITE_LOCK_HELD'])")
    assert done.returncode == 0 and done.stdout.strip().isdigit()


def test_an_unavailable_lock_runs_the_command_without_it(tmp_path, monkeypatch):
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_HELD", raising=False)
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "missing" / "dir" / "l"))
    done = _run("--", sys.executable, "-c", "print('ran')")
    assert done.returncode == 0 and "ran" in done.stdout
    assert "running without it" in done.stderr


def test_a_read_only_lock_file_still_queues(lock):
    lock.write_text("")
    lock.chmod(0o400)
    held = _hold_ro(lock)
    try:
        done = _run("--timeout", "1", "--", sys.executable, "-c", "pass")
    finally:
        held.close()
    if os.geteuid() == 0:
        pytest.skip("root opens a 0400 file read-write")
    assert done.returncode == 75


def _hold_ro(path: Path):
    handle = open(path, "rb")
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


def test_sigterm_reaches_the_child_and_the_wrapper_exits_nonzero(lock, tmp_path):
    ready = tmp_path / "ready"
    marker = tmp_path / "got-term"
    child = (
        "import signal, sys, time\n"
        f"def h(*a):\n    open({str(marker)!r}, 'w').close(); sys.exit(7)\n"
        "signal.signal(signal.SIGTERM, h)\n"
        f"open({str(ready)!r}, 'w').close()\n"
        "time.sleep(30)\n"
    )
    wrapper = _wrapper("--", sys.executable, "-c", child)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and not ready.exists():
        time.sleep(0.05)
    assert ready.exists()
    wrapper.send_signal(signal.SIGTERM)
    wrapper.communicate(timeout=60)
    assert marker.exists()
    assert wrapper.returncode != 0


def test_child_argv_is_the_one_place_the_command_is_shaped():
    assert _load().child_argv(["a", "b"]) == ["a", "b"]


def test_the_tool_is_python_39_and_stdlib_only():
    source = TOOL.read_text(encoding="utf-8")
    tree = ast.parse(source, feature_version=(3, 9))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.add((node.module or "").split(".")[0])
    assert names and names <= set(sys.stdlib_module_names), names - set(sys.stdlib_module_names)


def test_help_exits_zero():
    assert _run("--help").returncode == 0


# --- turns: first come, first served --------------------------------------------

OLD_TOOL = REPO / "host/tests/fixtures/suite_lock/suite_lock_2026_12_22.py"


def _queue(lock: Path) -> Path:
    return Path(str(lock) + ".queue")


def _tickets(lock: Path) -> list:
    folder = _queue(lock)
    if not folder.is_dir():
        return []
    return sorted(n for n in os.listdir(folder) if not n.startswith("."))


def _until(check, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    raise AssertionError("the condition never came true")


def _rows(lock: Path) -> list:
    path = lock.parent / "suite-runs.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _mark(marks: Path, name: str, seconds: float = 0.2) -> list:
    """A child that records when it began and ended, to show the order."""
    return [sys.executable, "-c",
            "import time; f=open(%r,'a'); f.write('start %s\\n'); f.flush(); time.sleep(%s); "
            "f.write('end %s\\n'); f.close()" % (str(marks), name, seconds, name)]


def _queued(lock: Path, marks: Path, name: str, *flags: str) -> subprocess.Popen:
    """Start a waiter and return once its ticket is in the line."""
    before = len(_tickets(lock))
    proc = _wrapper("--label", name, *flags, "--", *_mark(marks, name))
    _until(lambda: len(_tickets(lock)) > before)
    return proc


def _suspend(proc: subprocess.Popen, lock: Path) -> None:
    """Suspend a waiter between two of its looks. A stop signal lands late on a
    busy Mac: the waiter may still freshen its ticket, or freeze in the middle
    of a look holding the turn lock, which nobody gets past. So wait until it
    has really stopped, and let it go on when it holds that lock."""
    def stopped() -> bool:
        state = subprocess.run(["/bin/ps", "-o", "state=", "-p", str(proc.pid)],
                               capture_output=True, text=True, timeout=30).stdout
        return state.strip().startswith("T")

    def between_looks() -> bool:
        proc.send_signal(signal.SIGSTOP)
        _until(stopped, timeout=60)
        with open(str(lock) + ".turn", "a+") as turn:
            try:
                fcntl.flock(turn, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return True
            except BlockingIOError:
                proc.send_signal(signal.SIGCONT)
                return False

    _until(between_looks, timeout=60)


def _started(marks: Path) -> list:
    if not marks.is_file():
        return []
    return [line.split()[1] for line in marks.read_text().splitlines() if line.startswith("start")]


def _no_overlap(marks: Path) -> None:
    kinds = [line.split() for line in marks.read_text().splitlines()]
    assert [k for k, _ in kinds] == ["start", "end"] * (len(kinds) // 2), kinds
    assert all(kinds[i][1] == kinds[i + 1][1] for i in range(0, len(kinds), 2)), kinds


def test_order_five_waiters_run_in_the_order_they_came(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        waiters = [_queued(lock, marks, "w%d" % i) for i in range(5)]
    finally:
        held.close()
    errs = [w.communicate(timeout=60)[1] for w in waiters]
    assert [w.returncode for w in waiters] == [0] * 5
    assert _started(marks) == ["w0", "w1", "w2", "w3", "w4"]
    _no_overlap(marks)
    assert "0 ahead of you" in errs[0] and "4 ahead of you" in errs[4]
    assert _tickets(lock) == []


def test_order_a_killed_waiter_is_skipped_and_its_ticket_removed(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        first, middle, last = (_queued(lock, marks, n) for n in ("a", "b", "c"))
        middle.send_signal(signal.SIGKILL)
        middle.wait(timeout=10)
    finally:
        held.close()
    first.communicate(timeout=60)
    last.communicate(timeout=60)
    assert _started(marks) == ["a", "c"]
    assert _tickets(lock) == []


def test_order_a_killed_holder_lets_the_first_in_line_in(lock, tmp_path):
    marks = tmp_path / "marks"
    holder = _wrapper("--", "sleep", "30", start_new_session=True)
    try:
        _until(lambda: lock.exists() and lock.read_text().strip())
        first = _queued(lock, marks, "a")
        second = _queued(lock, marks, "b")
        holder.send_signal(signal.SIGKILL)
        holder.wait(timeout=10)
        first.communicate(timeout=30)
        second.communicate(timeout=30)
    finally:
        try:
            os.killpg(holder.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    assert _started(marks) == ["a", "b"]


def test_order_a_suspended_waiter_is_passed_over_not_removed(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    stopped = None
    try:
        stopped = _queued(lock, marks, "a")
        (name,) = _tickets(lock)
        _suspend(stopped, lock)
        old = time.time() - 120
        os.utime(_queue(lock) / name, (old, old))
        second = _queued(lock, marks, "b")
        held.close()
        second.communicate(timeout=30)
        assert _started(marks) == ["b"]
        assert name in _tickets(lock)
        stopped.send_signal(signal.SIGCONT)
        stopped.communicate(timeout=30)
    finally:
        held.close()
        if stopped is not None and stopped.poll() is None:
            stopped.send_signal(signal.SIGCONT)
            stopped.kill()
    assert _started(marks) == ["b", "a"]


def test_order_a_newcomer_does_not_overtake_on_a_free_lock(lock, tmp_path):
    folder = _queue(lock)
    folder.mkdir()
    ticket = folder / ("%020d-%d" % (1, os.getpid()))
    handle = open(ticket, "w")
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        done = _run("--timeout", "2", "--", *_mark(tmp_path / "marks", "late"))
    finally:
        handle.close()
    assert done.returncode == 75 and "1 ahead of you" in done.stderr
    assert _started(tmp_path / "marks") == []
    assert ticket.exists() and _tickets(lock) == [ticket.name]


@pytest.mark.parametrize("how", ["not-a-folder", "read-only"])
def test_order_an_unusable_queue_folder_falls_back(lock, how):
    if how == "not-a-folder":
        _queue(lock).write_text("")
    else:
        if os.geteuid() == 0:
            pytest.skip("root writes into a 0500 folder")
        _queue(lock).mkdir(mode=0o500)
    done = _run("--", sys.executable, "-c", "print('ran')")
    assert done.returncode == 0 and "ran" in done.stdout
    assert "no queue folder" in done.stderr
    held = _hold(lock)
    try:
        waited = _run("--timeout", "1", "--", sys.executable, "-c", "pass")
    finally:
        held.close()
    assert waited.returncode == 75


def test_order_sigterm_while_waiting_leaves_the_line_and_runs_nothing(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        waiter = _queued(lock, marks, "a")
        waiter.send_signal(signal.SIGTERM)
        _, err = waiter.communicate(timeout=10)
    finally:
        held.close()
    assert waiter.returncode == 75
    assert "left the line after" in err and "not a test failure" in err
    assert _started(marks) == [] and _tickets(lock) == []
    assert [r["ended"] for r in _rows(lock)] == ["left"]


def test_order_a_waiter_under_nohup_keeps_its_place_when_the_terminal_closes(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)  # what nohup hands down
    try:
        waiter = _queued(lock, marks, "a")
    finally:
        signal.signal(signal.SIGHUP, before)
    try:
        waiter.send_signal(signal.SIGHUP)
        time.sleep(1.5)
        assert waiter.poll() is None and len(_tickets(lock)) == 1
    finally:
        held.close()
    waiter.communicate(timeout=30)
    assert waiter.returncode == 0 and _started(marks) == ["a"]


def test_the_wait_is_an_hour_by_default():
    assert _load().DEFAULT_TIMEOUT == 3600.0


# --- sharing the line with the old tool -----------------------------------------


def _either(tool: Path, *args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, str(tool), *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


@pytest.mark.parametrize("holder, waiter", [(OLD_TOOL, TOOL), (TOOL, OLD_TOOL)],
                         ids=["old-holds", "new-holds"])
def test_old_tool_and_new_take_turns(lock, tmp_path, holder, waiter):
    marks = tmp_path / "marks"
    first = _either(holder, "--", *_mark(marks, "a", 1.0))
    _until(lambda: _started(marks) == ["a"])
    second = _either(waiter, "--", *_mark(marks, "b"))
    first.communicate(timeout=30)
    second.communicate(timeout=30)
    assert first.returncode == 0 and second.returncode == 0
    _no_overlap(marks)


def test_old_tool_and_new_three_of_each_never_overlap(lock, tmp_path):
    marks = tmp_path / "marks"
    procs = [_either(tool, "--", *_mark(marks, "%s%d" % (kind, i)))
             for i in range(3) for kind, tool in (("old", OLD_TOOL), ("new", TOOL))]
    for proc in procs:
        proc.communicate(timeout=90)
    assert [p.returncode for p in procs] == [0] * 6
    assert len(_started(marks)) == 6
    _no_overlap(marks)


# --- the watch: a stuck, runaway or memory-eating run is ended --------------------


def _gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def _sleeper(pid_file: Path) -> list:
    return ["sh", "-c", "echo $$ > %s; exec sleep 60" % pid_file]


def test_a_stuck_run_is_ended_as_76_and_leaves_no_process(lock, tmp_path):
    pid_file = tmp_path / "pid"
    started = time.monotonic()
    done = _run("--idle-limit", "2", "--label", "unit", "--", *_sleeper(pid_file))
    assert done.returncode == 76, done.stderr
    assert time.monotonic() - started < 25
    assert "ended a stuck run (unit, pid " in done.stderr and "not a test failure" in done.stderr
    assert "not a pass and not a failure" in done.stderr
    assert _gone(int(pid_file.read_text()))
    (row,) = _rows(lock)
    assert row["ended"] == "stuck" and row["code"] == 76 and row["tries"] == 1
    assert row["label"] == "unit" and row["quiet_s"] >= 2 and row["v"] == 1
    assert "sleep" not in json.dumps({k: v for k, v in row.items() if k != "cwd"})


def test_a_busy_silent_loop_is_not_stuck_but_ends_over_time(lock):
    # Room for a loaded Mac: the loop needs 1 s of processor time in any 10 s.
    done = _run("--idle-limit", "10", "--run-limit", "16", "--", sys.executable, "-c",
                "while True:\n    pass", timeout=90)
    assert done.returncode == 76, done.stderr
    assert "ran past" in done.stderr and "no processor" not in done.stderr
    assert _rows(lock)[-1]["ended"] == "over_time"


def test_a_stuck_run_takes_the_grandchild_left_to_launchd(lock, tmp_path):
    pid_file = tmp_path / "grandchild"
    middle = ("import subprocess, time; p = subprocess.Popen(['sleep', '60']); "
              "open(%r, 'w').write(str(p.pid)); time.sleep(2.5)" % str(pid_file))
    top = ("import subprocess, sys, time; subprocess.run([sys.executable, '-c', %r]); "
           "time.sleep(60)" % middle)
    done = _run("--idle-limit", "5", "--", sys.executable, "-c", top, timeout=60)
    assert done.returncode == 76, done.stderr
    _until(lambda: _gone(int(pid_file.read_text())), 5)


def test_a_grandchild_whose_parent_no_look_ever_saw_is_still_the_runs(lock, tmp_path,
                                                                      monkeypatch):
    """On a loaded Mac one `ps` takes seconds: the parent came and went
    between two looks, and its child was left running after the end."""
    tool = _load()
    pid_file, go = tmp_path / "grandchild", tmp_path / "go"
    middle = ("import os, subprocess, time; p = subprocess.Popen(['sleep', '120']); "
              "open(%r, 'w').write('%%d\\n' %% p.pid); "
              "[time.sleep(0.05) for _ in range(2000) if not os.path.exists(%r)]"
              % (str(pid_file), str(go)))
    top = ("import subprocess, sys, time; subprocess.run([sys.executable, '-c', %r]); "
           "time.sleep(120)" % middle)
    listing, grandchild = tool.read_ps, []

    def slow_ps():
        """The first listing is asked for once launchd has the grandchild."""
        if not grandchild:
            _until(lambda: pid_file.is_file() and pid_file.read_text().endswith("\n"), 60)
            pid = int(pid_file.read_text())
            _until(lambda: pid in watch.noted, 60)
            go.touch()
            _until(lambda: (listing() or {}).get(pid, (0,))[0] == 1, 60)
            grandchild.append(pid)
        return listing()

    monkeypatch.setattr(tool, "read_ps", slow_ps)
    proc = subprocess.Popen([sys.executable, "-c", top])
    watch = tool.Watch(proc.pid, idle_limit=2, run_limit=0, memory_limit=0,
                       started=time.monotonic())
    try:
        assert tool.watch_run(proc, watch, "unit")[1] == "stuck"
        _until(lambda: _gone(grandchild[0]), 5)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if grandchild and not _gone(grandchild[0]):
            os.kill(grandchild[0], signal.SIGKILL)


def test_a_programs_birth_reads_as_ps_prints_it():
    tool = _load()
    child = subprocess.Popen(["sleep", "30"])
    try:
        parent, start = tool.birth(child.pid)
        assert (parent, start) == tool.read_ps()[child.pid][:2]
        assert child.pid in tool.children_of(os.getpid())
    finally:
        child.kill()
        child.wait()
    assert tool.birth(child.pid) is None and tool.children_of(child.pid) == []


def test_a_stuck_run_leaves_another_program_of_the_same_name_alone(lock, tmp_path):
    outside = subprocess.Popen(["sleep", "60"])
    try:
        assert _run("--idle-limit", "2", "--", *_sleeper(tmp_path / "p")).returncode == 76
        assert outside.poll() is None
    finally:
        outside.kill()
        outside.wait()


def test_watch_only_ends_a_stuck_run_as_76_and_takes_no_place(lock, tmp_path):
    seen = tmp_path / "held"
    script = tmp_path / "pytest"
    script.write_text("#!/bin/sh\ntrap 'exit 0' TERM\n"
                      'printf %%s "${DARK_ARMY_SUITE_LOCK_HELD-unset}" > %s\n'
                      "sleep 60 &\nwait\n" % seen)
    script.chmod(0o755)
    with _hold(lock):  # a run that joined the line would wait here
        done = _run("--watch-only", "--idle-limit", "1", "--", str(script))
    assert done.returncode == 76, done.stderr
    assert "ended a stuck run (pytest, pid " in done.stderr and "not a test failure" in done.stderr
    assert "not a pass and not a failure" in done.stderr
    assert seen.read_text() == "unset"
    assert not (lock.parent / "suite-runs.jsonl").exists() and not _queue(lock).exists()


def test_a_child_exiting_zero_on_sigterm_is_still_a_stuck_76(lock):
    done = _run("--idle-limit", "2", "--", sys.executable, "-c",
                "import signal, sys, time; signal.signal(signal.SIGTERM, lambda *a: sys.exit(0)); "
                "time.sleep(60)")
    assert done.returncode == 76, done.stderr


def test_a_stuck_rule_turned_off_leaves_a_quiet_run_alone(lock):
    done = _run("--idle-limit", "0", "--run-limit", "0", "--", "sleep", "2")
    assert done.returncode == 0 and "ended" not in done.stderr
    (row,) = _rows(lock)
    assert row["ended"] == "own" and row["code"] == 0 and row["tries"] == 1


def test_the_stuck_and_over_time_limits_are_the_documented_ones():
    tool = _load()
    assert (tool.IDLE_LIMIT, tool.IDLE_CPU, tool.RUN_LIMIT, tool.PYTEST_RUN_LIMIT,
            tool.MEMORY_LIMIT, tool.CHECK_EVERY) == (300.0, 1.0, 1200.0, 1800.0, 12.0, 10.0)
    assert tool.run_limit_for(["python", "-m", "pytest", "-q"]) == 1800.0
    assert tool.run_limit_for(["sh", "-c", "swift test"]) == 1200.0


def test_the_phone_release_build_outlasts_its_own_limit_before_it_is_over_time():
    tool = _load()
    source = (REPO / "tools/phone_archive_check.py").read_text(encoding="utf-8")
    minutes = int(re.search(r"^BUILD_TIMEOUT = (\d+) \* 60$", source, re.M).group(1))
    for name in tool.LONG_TOOLS:
        assert (REPO / "tools" / name).is_file()
        assert tool.run_limit_for(["python3", "tools/" + name, "--since", "x"]) > minutes * 60


def _table(*rows):
    """pid, ppid, start, processor seconds and, optionally, the program."""
    return {row[0]: (row[1], row[2], row[3], row[4] if len(row) > 4 else "x")
            for row in rows}


def test_stuck_arithmetic_counts_new_programs_and_gains(monkeypatch):
    tool = _load()
    monkeypatch.setattr(tool, "footprint", lambda pid: None)
    watch = tool.Watch(100, idle_limit=300, run_limit=0, memory_limit=0, started=0.0)
    assert watch.look(_table((100, 1, "a", 5.0)), 10.0) is None
    # a new program brings all its seconds
    assert watch.look(_table((100, 1, "a", 5.0), (101, 100, "b", 2.0)), 200.0) is None
    assert watch.look(_table((100, 1, "a", 5.2), (101, 100, "b", 2.5)), 400.0) is None
    # 0.7 s gained in the last 300 s
    assert watch.look(_table((100, 1, "a", 5.2), (101, 100, "b", 2.5)), 500.0) == "stuck"


def test_memory_over_the_limit_on_two_looks_ends_on_one_does_not(monkeypatch):
    tool = _load()
    sizes = {100: 13 * 1024 ** 3}
    monkeypatch.setattr(tool, "footprint", lambda pid: sizes.get(pid))
    watch = tool.Watch(100, idle_limit=0, run_limit=0, memory_limit=12, started=0.0)
    table = _table((100, 1, "a", 5.0))
    assert watch.look(table, 10.0) is None
    sizes[100] = 1024 ** 3
    assert watch.look(table, 20.0) is None
    sizes[100] = 13 * 1024 ** 3
    assert watch.look(table, 30.0) is None
    assert watch.look(table, 40.0) == "memory"
    assert watch.peak_gb == 13.0


def test_memory_is_one_program_never_the_sum(monkeypatch):
    tool = _load()
    monkeypatch.setattr(tool, "footprint", lambda pid: 8 * 1024 ** 3)
    watch = tool.Watch(100, idle_limit=0, run_limit=0, memory_limit=12, started=0.0)
    table = _table((100, 1, "a", 1.0), (101, 100, "b", 1.0))
    assert watch.look(table, 10.0) is None and watch.look(table, 20.0) is None


def test_memory_footprint_of_a_live_program_reads(tmp_path):
    size = _load().footprint(os.getpid())
    assert size is not None and 1024 ** 2 < size < 64 * 1024 ** 3


def test_a_stuck_signal_skips_a_pid_whose_start_time_differs(monkeypatch):
    tool = _load()
    sent = []
    monkeypatch.setattr(tool.os, "kill", lambda pid, sig: sent.append((pid, sig)))
    monkeypatch.setattr(tool, "read_ps", lambda: _table((200, 1, "new", 0.0), (201, 200, "kept", 0.0)))
    tool.signal_known({200: "old", 201: "kept"}, signal.SIGTERM)
    assert sent == [(201, signal.SIGTERM)]


def test_over_time_still_applies_when_ps_is_refused(monkeypatch):
    tool = _load()
    monkeypatch.setattr(tool, "read_ps", lambda: None)
    proc = subprocess.Popen(["sleep", "30"])
    try:
        watch = tool.Watch(proc.pid, idle_limit=0.2, run_limit=1.0, memory_limit=12,
                           started=time.monotonic())
        code, reason = tool.watch_run(proc, watch)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    assert reason == "over_time" and code != 0


# --- the one retry of a stuck phone test -----------------------------------------

FAKE_XCODEBUILD = """#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
n=$(($(wc -l < "$CALLS")))
case "$MODE" in
  freeze-once) [ $n -eq 1 ] && exec sleep 110 ;;
  freeze-twice) exec sleep 110 ;;
  red-retry) [ $n -eq 1 ] && exec sleep 110; exit 3 ;;
esac
exit 0
"""
FAKE_XCRUN = """#!/bin/sh
[ -n "$SIMCTL_SILENT" ] && exit 1
cat "$DEVICES"
"""


def _devices(*booted: str) -> str:
    runtime = "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
    names = ["iPhone 17", "iPhone 17 Pro", "iPhone Air"]
    return json.dumps({"devices": {runtime: [
        {"name": n, "state": "Booted" if n in booted else "Shutdown"} for n in names]}})


@pytest.fixture
def phone_fakes(lock, tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("xcodebuild", FAKE_XCODEBUILD), ("xcrun", FAKE_XCRUN)):
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    calls, devices = tmp_path / "calls", tmp_path / "devices.json"
    devices.write_text(_devices("iPhone 17", "iPhone 17 Pro"))
    monkeypatch.setenv("PATH", "%s%s%s" % (bin_dir, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setenv("DEVICES", str(devices))
    monkeypatch.setenv("DARK_ARMY_SIMULATOR_LOCK_DIR", str(tmp_path / "sim-locks"))
    monkeypatch.delenv("SIMCTL_SILENT", raising=False)

    def go(mode, *command, **env):
        monkeypatch.setenv("MODE", mode)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        command = command or ("xcodebuild", "test", "-destination",
                              "platform=iOS Simulator,name=iPhone 17")
        # Room for a loaded Mac: a fake that ends by itself needs over 2 s there.
        done = _run("--idle-limit", "6", "--label", "phone", "--", *command, timeout=120)
        return done, (calls.read_text().splitlines() if calls.exists() else [])

    go.devices = devices
    return go


def test_a_stuck_phone_test_is_tried_once_more_on_another_iphone(lock, phone_fakes):
    done, calls = phone_fakes("freeze-once")
    assert done.returncode == 0, done.stderr
    assert "trying once more on iPhone 17 Pro instead of iPhone 17" in done.stderr
    assert len(calls) == 2 and calls[1].endswith("name=iPhone 17 Pro")
    (row,) = _rows(lock)
    assert row["tries"] == 2 and row["ended"] == "own" and row["device"] == "iPhone 17 Pro"
    assert row["quiet_s"] >= 2


def test_a_stuck_phone_test_inside_a_shell_string_gets_the_other_iphone_too(phone_fakes):
    done, calls = phone_fakes(
        "freeze-once", "bash", "-c",
        'xcodebuild test -destination "platform=iOS Simulator,name=iPhone 17" -quiet')
    assert done.returncode == 0, done.stderr
    assert "name=iPhone 17 Pro -quiet" in calls[1]


@pytest.mark.parametrize("why", ["no-other", "by-id", "silent-simctl"])
def test_a_stuck_phone_test_with_no_other_iphone_ends_76_after_one_try(phone_fakes, why):
    command, env = (), {}
    if why == "no-other":
        phone_fakes.devices.write_text(_devices("iPhone 17"))
    elif why == "by-id":
        command = ("xcodebuild", "test", "-destination", "platform=iOS Simulator,id=ABC")
    else:
        env = {"SIMCTL_SILENT": "1"}
    done, calls = phone_fakes("freeze-once", *command, **env)
    assert done.returncode == 76, done.stderr
    assert len(calls) == 1 and "trying once more" not in done.stderr


def test_a_phone_test_stuck_twice_is_76(lock, phone_fakes):
    done, calls = phone_fakes("freeze-twice")
    assert done.returncode == 76 and len(calls) == 2, done.stderr
    assert _rows(lock)[-1]["ended"] == "stuck" and _rows(lock)[-1]["tries"] == 2


def test_a_red_retry_of_a_stuck_phone_test_keeps_its_own_code(phone_fakes):
    done, calls = phone_fakes("red-retry")
    assert done.returncode == 3 and len(calls) == 2, done.stderr


def test_a_stuck_pytest_is_never_retried(lock, tmp_path):
    test = tmp_path / "test_hang.py"
    test.write_text("import time\n\ndef test_hang():\n    time.sleep(60)\n")
    done = _run("--idle-limit", "3", "--", sys.executable, "-m", "pytest", "-q",
                "-p", "no:cacheprovider", "--rootdir", str(tmp_path), str(test), timeout=60)
    assert done.returncode == 76, done.stdout + done.stderr
    assert _rows(lock)[-1]["tries"] == 1


def test_the_other_iphone_is_read_from_the_newest_runtime_holding_the_named_one(phone_fakes):
    tool = _load()
    phone_fakes.devices.write_text(json.dumps({"devices": {
        "com.apple.CoreSimulator.SimRuntime.iOS-9-0": [
            {"name": "iPhone 17", "state": "Booted"}, {"name": "iPhone old", "state": "Booted"}],
        "com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
            {"name": "iPad Pro", "state": "Booted"}, {"name": "iPhone 17", "state": "Booted"},
            {"name": "iPhone off", "state": "Shutdown"}, {"name": "iPhone new", "state": "Booted"}],
    }}))
    assert tool.another_iphone("iPhone 17") == "iPhone new"
    assert tool.another_iphone("iPhone missing") is None


def test_a_missing_helper_means_no_other_iphone(monkeypatch, tmp_path):
    tool = _load()
    monkeypatch.setattr(tool, "SIMULATOR_HELPER", tmp_path / "gate.sh")
    assert tool.another_iphone("iPhone 17") is None


# --- the record -----------------------------------------------------------------


def test_the_record_holds_a_wait_and_never_the_command(lock, tmp_path):
    held = _hold(lock)
    try:
        assert _run("--timeout", "2", "--label", "late", "--", "sh", "-c", "exit 9").returncode == 75
    finally:
        held.close()
    assert _run("--", "sh", "-c", "exit 4").returncode == 4
    gave_up, own = _rows(lock)
    assert gave_up["ended"] == "gave_up" and gave_up["wait_s"] >= 2 and gave_up["held_s"] == 0
    assert own["ended"] == "own" and own["code"] == 4 and own["cwd"] == os.getcwd()
    assert set(own) == {"v", "at", "label", "cwd", "wait_s", "held_s", "device", "ended",
                        "tries", "code", "quiet_s", "peak_gb", "key", "joined"}
    assert (lock.parent / "suite-runs.jsonl").stat().st_mode & 0o777 == 0o600


def test_an_unwritable_record_changes_no_exit_code(lock):
    (lock.parent / "suite-runs.jsonl").mkdir()
    assert _run("--", "sh", "-c", "exit 4").returncode == 4
    assert _run("--idle-limit", "2", "--", "sleep", "60").returncode == 76


def test_the_record_is_trimmed_to_the_newest(lock):
    path = lock.parent / "suite-runs.jsonl"
    path.write_text("".join('{"n": %d}\n' % i for i in range(3001)))
    assert _run("--", "true").returncode == 0
    lines = path.read_text().splitlines()
    assert len(lines) == 2000
    assert json.loads(lines[-1])["code"] == 0 and json.loads(lines[0])["n"] == 1002


# --- the merge check's place: `--front` -------------------------------------------

#: The tool card folders run: tickets, no `--front`.
TICKETED_TOOL = REPO / "host/tests/fixtures/suite_lock/suite_lock_2026_12_23.py"


def _was_front(lock: Path) -> None:
    """The last run to hold the lock was a front run."""
    lock.write_text(json.dumps({"pid": 1, "label": "merge", "since": 1, "front": True}) + "\n")


def _ticket_of(lock: Path, proc: subprocess.Popen) -> str:
    """The name of `proc`'s ticket ("" while it has none)."""
    for name in _tickets(lock):
        if name.endswith("-%d" % proc.pid):
            return name
    return ""


def _join(lock: Path, marks: Path, name: str, *flags: str, tool: Path = TOOL,
          seconds: float = 0.2) -> subprocess.Popen:
    proc = _either(tool, "--label", name, *flags, "--", *_mark(marks, name, seconds))
    _until(lambda: _ticket_of(lock, proc) or proc.poll() is not None)
    return proc


def _finish(*procs) -> list:
    return [p.communicate(timeout=60) for p in procs]


def test_front_goes_before_three_waiting_builders(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        builders = [_join(lock, marks, "b%d" % i) for i in range(3)]
        front = _join(lock, marks, "f0", "--front")
        assert _ticket_of(lock, front).startswith("00-front-")
    finally:
        held.close()
    _finish(front, *builders)
    assert _started(marks) == ["f0", "b0", "b1", "b2"]
    _no_overlap(marks)


def test_front_waits_for_the_run_in_progress_which_ends_with_its_own_code(lock, tmp_path):
    marks, go = tmp_path / "marks", tmp_path / "go"
    # It runs until told, so a slow start of the waiter cannot outlast it.
    holder = _wrapper("--label", "busy", "--", sys.executable, "-c",
                      "import os, sys, time\n"
                      "while not os.path.exists(sys.argv[1]): time.sleep(0.05)\n"
                      "sys.exit(5)", str(go))
    _until(lambda: lock.exists() and lock.read_text().strip())
    front = _join(lock, marks, "f0", "--front")
    time.sleep(1.2)
    assert holder.poll() is None and _started(marks) == []
    go.write_text("")
    _finish(holder, front)
    assert holder.returncode == 5 and front.returncode == 0
    assert _started(marks) == ["f0"]


def test_front_two_keep_their_order(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        builder = _join(lock, marks, "b0")
        first = _join(lock, marks, "f0", "--front")
        second = _join(lock, marks, "f1", "--front")
    finally:
        held.close()
    _finish(builder, first, second)
    assert _started(marks) == ["f0", "b0", "f1"]
    _no_overlap(marks)


@pytest.mark.parametrize("builders_tool", [TOOL, TICKETED_TOOL], ids=["new", "ticketed"])
def test_front_steady_stream_takes_turns_with_the_builders(lock, tmp_path, builders_tool):
    marks = tmp_path / "marks"
    held = _hold(lock)
    fronts, builders = [], []
    try:
        builders = [_join(lock, marks, "b%d" % i, tool=builders_tool, seconds=1.5)
                    for i in range(3)]
        fronts = [_join(lock, marks, "f0", "--front", seconds=1.5)]
    finally:
        held.close()
    # Each front run is replaced the moment it begins, until three builders ran.
    while not all(b.poll() is not None for b in builders):
        latest = "f%d" % (len(fronts) - 1)
        if latest in _started(marks):
            assert len(fronts) < 8, _started(marks)
            fronts.append(_join(lock, marks, "f%d" % len(fronts), "--front", seconds=1.5))
        time.sleep(0.05)
    _finish(*builders, *fronts)
    order = _started(marks)
    assert order[:6] == ["f0", "b0", "f1", "b1", "f2", "b2"], order
    _no_overlap(marks)


def test_front_after_front_goes_straight_in_with_nobody_waiting(lock):
    _was_front(lock)
    done = _run("--front", "--timeout", "10", "--", sys.executable, "-c", "pass")
    assert done.returncode == 0 and "waiting" not in done.stderr
    assert json.loads(lock.read_text())["front"] is True


def test_front_does_not_wait_for_a_dead_builder(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    _was_front(lock)
    try:
        builder = _join(lock, marks, "b0")
        front = _join(lock, marks, "f0", "--front")
        _until(lambda: _ticket_of(lock, front).startswith(_ticket_of(lock, builder) + "-front-"))
        builder.send_signal(signal.SIGKILL)
        builder.wait(timeout=10)
    finally:
        held.close()
    _finish(front)
    assert front.returncode == 0 and _started(marks) == ["f0"]
    assert _tickets(lock) == []


def test_front_does_not_wait_for_a_suspended_builder(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    _was_front(lock)
    builder = None
    try:
        builder = _join(lock, marks, "b0")
        name = _ticket_of(lock, builder)
        _suspend(builder, lock)
        old = time.time() - 120
        os.utime(_queue(lock) / name, (old, old))
        front = _join(lock, marks, "f0", "--front")
        held.close()
        _finish(front)
        assert _started(marks) == ["f0"] and name in _tickets(lock)
        builder.send_signal(signal.SIGCONT)
        _finish(builder)
    finally:
        held.close()
        if builder is not None and builder.poll() is None:
            builder.send_signal(signal.SIGCONT)
            builder.kill()
    assert _started(marks) == ["f0", "b0"]


def test_front_a_deleted_ticket_comes_back_at_its_place(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    _was_front(lock)
    try:
        builder = _join(lock, marks, "b0")
        front = _join(lock, marks, "f0", "--front")
        behind = _ticket_of(lock, builder) + "-front-"
        _until(lambda: _ticket_of(lock, front).startswith(behind))
        name = _ticket_of(lock, front)
        os.unlink(_queue(lock) / name)
        _until(lambda: name in _tickets(lock))
    finally:
        held.close()
    _finish(builder, front)
    assert _started(marks) == ["b0", "f0"]


def test_front_with_no_queue_folder_falls_back(lock):
    _queue(lock).write_text("")
    done = _run("--front", "--", sys.executable, "-c", "print('ran')")
    assert done.returncode == 0 and "ran" in done.stdout
    assert "no queue folder" in done.stderr


def test_front_checks_again_under_the_lock_and_gives_it_back(lock, monkeypatch):
    """The holder line can change between the look and the lock: a very short
    front run ended in the gap. The waiter reads it again and steps back."""
    tool = _load()
    _queue(lock).mkdir()
    builder = _queue(lock) / ("%020d-%d" % (1, os.getpid()))
    handle = open(builder, "w")
    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    reads = []

    def holder(fd):
        reads.append(1)
        # Unknown while joining and looking; front once the lock is taken.
        return {} if len(reads) <= 2 else {"front": True, "since": 1}

    monkeypatch.setattr(tool, "holder", holder)
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        assert tool.acquire(fd, lock, 1.5, "merge", front=True) is None
        other = os.open(str(lock), os.O_RDWR)
        try:
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(other)
    finally:
        os.close(fd)
        handle.close()
    assert len(reads) >= 3


def test_front_is_off_without_the_flag(lock, tmp_path):
    marks = tmp_path / "marks"
    held = _hold(lock)
    try:
        builder = _join(lock, marks, "b0")
        assert re.match(r"^\d{20}-\d+$", _ticket_of(lock, builder))
    finally:
        held.close()
    _finish(builder)
    assert "front" not in _rows(lock)[-1]
    assert "front" not in json.loads(lock.read_text())


def test_front_rows_that_ran_and_gave_up_carry_the_key(lock):
    held = _hold(lock)
    try:
        assert _run("--front", "--timeout", "1", "--", "true").returncode == 75
    finally:
        held.close()
    assert _run("--front", "--", "true").returncode == 0
    gave_up, own = _rows(lock)
    assert gave_up["ended"] == "gave_up" and gave_up["front"] is True
    assert own["ended"] == "own" and own["front"] is True


def test_front_always_says_when_its_turn_began(lock):
    done = _run("--front", "--label", "merge", "--", "true")
    assert done.returncode == 0
    assert "suite lock: acquired (merge) after 0m 0s" in done.stderr


# --- the simulator's app is this run's work ---------------------------------------

UDID, OTHER_UDID = "AAAA-1111", "BBBB-2222"
PHONE_DEST = "-destination platform=iOS Simulator,name=iPhone Air -skipPackagePluginValidation"


def _plist(tmp_path: Path, udid: str, name: str) -> None:
    folder = tmp_path / "CoreSimulator" / "Devices" / udid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "device.plist").write_bytes(plistlib.dumps({"name": name, "UDID": udid}))


def _app(tmp_path: Path, udid: str, tail: str = "BobPhone.app/BobPhone") -> str:
    return "%s/CoreSimulator/Devices/%s/data/Containers/Bundle/Application/CD/%s" % (
        tmp_path, udid, tail)


def _phone_looks(monkeypatch, tmp_path, args, looks, program=None, idle=300.0,
                 run_limit=0.0, plists=True):
    """A quiet `xcodebuild` (pid 101, under the run's root) and, at each
    `(now, seconds of the app or None)`, the simulator's app (pid 900, nobody's
    child here). Returns the watch and the reason of every look."""
    tool = _load()
    monkeypatch.setattr(tool, "footprint", lambda pid: None)
    monkeypatch.setattr(tool, "read_args", lambda pid: args)
    if plists:
        _plist(tmp_path, UDID, "iPhone Air")
        _plist(tmp_path, OTHER_UDID, "iPhone 17")
    program = program or _app(tmp_path, UDID)
    watch = tool.Watch(100, idle_limit=idle, run_limit=run_limit, memory_limit=0,
                       started=0.0)
    reasons = []
    for now, seconds in looks:
        rows = [(100, 1, "r", 1.0, "python3"), (101, 100, "x", 1.0, "/usr/bin/xcodebuild")]
        if seconds is not None:
            rows.append((900, 1, "a", seconds, program))
        reasons.append(watch.look(_table(*rows), now))
    return watch, reasons


_BUSY = [(10.0, 50.0), (200.0, 80.0), (400.0, 110.0), (600.0, 140.0)]
_TEST = "/usr/bin/xcodebuild test -scheme BobPhone "


@pytest.mark.parametrize("dest", [PHONE_DEST,
                                  "-destination platform=iOS Simulator,id=" + UDID],
                         ids=["by-name", "by-id"])
def test_a_phone_working_on_its_own_phone_is_never_stuck(monkeypatch, tmp_path, dest):
    watch, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + dest, _BUSY)
    assert reasons == [None] * 4
    # Counted, never a member: nothing there is signalled or measured.
    assert 900 not in watch.known


@pytest.mark.parametrize("dest", [PHONE_DEST,
                                  "-destination platform=iOS Simulator,id=" + UDID],
                         ids=["by-name", "by-id"])
def test_a_busy_app_on_another_phone_leaves_the_run_stuck(monkeypatch, tmp_path, dest):
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + dest, _BUSY,
                              program=_app(tmp_path, OTHER_UDID))
    assert reasons[-1] == "stuck"


def test_an_app_standing_still_leaves_the_run_stuck(monkeypatch, tmp_path):
    # Its time so far is no work done now.
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + PHONE_DEST,
                              [(10.0, 50.0), (200.0, 50.0), (400.0, 50.0)])
    assert reasons[-1] == "stuck"


@pytest.mark.parametrize("args, plists", [
    (_TEST + "-destination platform=iOS Simulator,OS=latest", True),
    (None, True),
    (_TEST + PHONE_DEST, False),
], ids=["no-name-or-id", "unreadable-arguments", "unreadable-plist"])
def test_an_unknown_phone_counts_every_app_so_it_is_not_stuck(monkeypatch, tmp_path,
                                                              args, plists):
    _, reasons = _phone_looks(monkeypatch, tmp_path, args, _BUSY,
                              program=_app(tmp_path, OTHER_UDID), plists=plists)
    assert reasons == [None] * 4


def test_a_build_counts_no_app_and_can_be_stuck(monkeypatch, tmp_path):
    _, reasons = _phone_looks(monkeypatch, tmp_path,
                              "/usr/bin/xcodebuild build-for-testing " + PHONE_DEST, _BUSY)
    assert reasons[-1] == "stuck"


def test_a_widget_is_not_the_app_so_the_run_is_stuck(monkeypatch, tmp_path):
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + PHONE_DEST, _BUSY,
                              program=_app(tmp_path, UDID,
                                           "BobPhone.app/PlugIns/W.appex/W"))
    assert reasons[-1] == "stuck"


def test_the_pictures_tool_is_not_stuck_while_its_own_phone_works(monkeypatch, tmp_path):
    # The member is found by its program's name, whatever the command's words.
    args = ("/usr/bin/xcodebuild test-without-building -destination "
            "platform=iOS Simulator,id=" + UDID)
    _, reasons = _phone_looks(monkeypatch, tmp_path, args, _BUSY)
    assert reasons == [None] * 4


def test_an_app_that_finished_while_xcodebuild_hangs_ends_stuck(monkeypatch, tmp_path):
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + PHONE_DEST,
                              [(10.0, 50.0), (100.0, 80.0), (200.0, None),
                               (390.0, None), (400.0, None)])
    assert reasons == [None, None, None, None, "stuck"]


def test_an_app_left_open_and_still_ends_stuck(monkeypatch, tmp_path):
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + PHONE_DEST,
                              [(10.0, 50.0), (100.0, 80.0), (390.0, 80.0), (400.0, 80.0)])
    assert reasons == [None, None, None, "stuck"]


@pytest.mark.parametrize("command, limit", [
    (["xcodebuild", "test"], 1200.0),
    (["python3", "tools/phone_look_pictures.py"], 1800.0),
], ids=["phone", "pictures"])
def test_a_busy_app_never_holds_the_run_past_its_over_time_limit(monkeypatch, tmp_path,
                                                                 command, limit):
    tool = _load()
    assert tool.run_limit_for(command) == limit
    looks = [(t, 50.0 + t) for t in range(10, int(limit) + 20, 100)]
    _, reasons = _phone_looks(monkeypatch, tmp_path, _TEST + PHONE_DEST,
                              looks + [(limit, 9999.0)], run_limit=limit)
    assert "stuck" not in reasons and reasons[-1] == "over_time"
    assert all(r is None for (now, _), r in zip(looks, reasons) if now < limit)


def test_the_destination_is_read_from_the_programs_own_arguments():
    tool = _load()
    read = tool.phones_in
    assert read("xcodebuild build " + PHONE_DEST) is None
    assert read(_TEST + PHONE_DEST) == (set(), {"iPhone Air"})
    assert read("xcodebuild -destination platform=iOS Simulator,name=iPhone 17 test") \
        == (set(), {"iPhone 17"})
    assert read(_TEST + "-destination platform=iOS Simulator,name=iPhone Air,OS=27.2") \
        == (set(), {"iPhone Air"})
    assert read(_TEST + "-destination platform=iOS Simulator,id=AB") == ({"AB"}, set())
    assert read(None) == (set(), set())
    # A build setting after the destination is no part of the phone's name or id.
    assert read(_TEST + PHONE_DEST + " CODE_SIGNING_ALLOWED=NO") == (set(), {"iPhone Air"})
    assert read(_TEST + "-destination platform=iOS Simulator,id=AB"
                " EXCLUDED_ARCHS[sdk=iphonesimulator*]=x86_64") == ({"AB"}, set())


@pytest.mark.parametrize("args, name, counted", [
    (PHONE_DEST, "Clone 2 of iPhone Air", True),
    (PHONE_DEST, "Clone 2 of iPhone 17", False),
    ("-destination platform=iOS Simulator,id=AB", "Clone 1 of iPhone Air", True),
])
def test_a_copy_xcode_made_of_the_phone_counts_as_the_phone(tmp_path, args, name, counted):
    tool = _load()
    folder = tmp_path / "XCTestDevices/COPY"
    folder.mkdir(parents=True)
    (folder / "device.plist").write_bytes(plistlib.dumps({"name": name, "UDID": "COPY"}))
    program = f"{folder}/data/Containers/Bundle/Application/CD/BobPhone.app/BobPhone"
    found = tool.SIMULATOR_APP.match(program)
    watch = tool.Watch(1, 300.0, 0.0, 0.0, 0.0)
    assert watch._on(tool.phones_in(_TEST + args), found.group("udid"),
                     found.group("phone")) is counted


def test_the_table_names_the_program_of_every_row_spaces_and_all(monkeypatch):
    tool = _load()
    out = ("  7  1 Thu Dec 24 17:00:00 2026   1:02.50 /Applications/Dark Army.app/x/y\n"
           "garbage\n")
    monkeypatch.setattr(tool.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))
    assert tool.read_ps() == {7: (1, "Thu Dec 24 17:00:00 2026", 62.5,
                                  "/Applications/Dark Army.app/x/y")}


# --- the same, with real programs ------------------------------------------------


def _pretend(program: str, body: str, *args: str) -> list:
    """A real program whose argv[0] is `program`, running the Perl `body`."""
    return ["bash", "-c", 'exec -a "$0" /usr/bin/perl -e "$@"', program, body, "--", *args]


_SPIN = "$e = time() + %d; while (time() < $e) { }"


def _pretend_xcodebuild(tmp_path: Path, body: str) -> list:
    return _pretend(str(tmp_path / "usr/bin/xcodebuild"), body, "test", "-destination",
                    "platform=iOS Simulator,id=" + UDID)


@pytest.mark.parametrize("own, code", [(True, 0), (False, 76)],
                         ids=["own-phone", "another-phone"])
def test_end_to_end_only_the_runs_own_phone_keeps_it_from_being_stuck(lock, tmp_path,
                                                                      own, code):
    # The limit leaves a loaded Mac room: the app needs 1 s of processor time
    # in any 10 s. `xcodebuild` alone would be ended well before it finishes.
    # The stuck case ends about 10 s in; its sleep is long because one look at
    # the programs that comes back empty rightly starts the 10 s again.
    # The other phone's app is at work longer than the hang lasts, so a run
    # that counted it would end green.
    # A simulator no other case has: the app is found among all of the Mac's
    # programs, so under one shared id another worker's app, or another card's,
    # counts as this run's. Written here, not in the shared helper: a change to
    # that has every slow test of this file timed again (`docs/test-budget.md`).
    phone, other = ("AAAA-" + os.urandom(6).hex() for _ in range(2))
    hangs = _pretend_xcodebuild(tmp_path, "sleep %d" % (120 if code else 25))
    app = subprocess.Popen(_pretend(_app(tmp_path, phone if own else other),
                                    _SPIN % (60 if own else 150)))
    try:
        done = _run("--idle-limit", "10", "--",
                    *[word.replace(UDID, phone) for word in hangs],
                    timeout=180)
    finally:
        app.kill()
        app.wait()
    assert done.returncode == code, done.stderr


def test_end_to_end_an_app_that_exits_lets_a_hanging_xcodebuild_be_ended(lock, tmp_path):
    phone = "AAAA-" + os.urandom(6).hex()  # its own, as above
    hangs = _pretend_xcodebuild(tmp_path, "sleep 170")
    app = subprocess.Popen(_pretend(_app(tmp_path, phone), _SPIN % 15))
    started = time.monotonic()
    try:
        done = _run("--idle-limit", "10", "--",
                    *[word.replace(UDID, phone) for word in hangs],
                    timeout=180)  # an empty look starts the 10 s again, as above
    finally:
        app.kill()
        app.wait()
    assert done.returncode == 76, done.stderr
    # Without the app's work it is ended about 10 s in; with it, 10 s after the
    # app's last work.
    assert time.monotonic() - started >= 18
    assert "over_time" not in _rows(lock)[-1]["ended"]


# --- the check before the line -----------------------------------------------------

PHONE_PBXPROJ = """\
    DEC1 /* BobPhoneTests */ = {
        isa = PBXNativeTarget;
        buildPhases = ();
        name = BobPhoneTests;
    };
"""
#: Row 32 of the record: the class list was one argument of the scratch script,
#: and the unquoted variable split it inside `sh -c`.
ROW32 = ('cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
         '-destination "platform=iOS Simulator,name=iPhone Air" $ONLY')
STUB_XCODEBUILD = """#!/bin/sh
echo "$*" >> "$CALLS"
case "$*" in
  *-showBuildSettings*)
    for w in "$@"; do
      case "$w" in BoardSearchTests)
        echo "xcodebuild: error: Unknown build action 'BoardSearchTests'." >&2; exit 65;;
      esac
    done ;;
esac
exit 0
"""


@pytest.fixture
def stub_project(lock, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "ios/BobPhone.xcodeproj").mkdir(parents=True)
    (root / "ios/BobPhoneTests").mkdir()
    (root / "ios/BobPhone.xcodeproj/project.pbxproj").write_text(PHONE_PBXPROJ)
    (root / "ios/BobPhoneTests/ActionReplyTests.swift").write_text(
        "final class ActionReplyTests: XCTestCase {\n  func testReply() {}\n}\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "xcodebuild").write_text(STUB_XCODEBUILD)
    (bin_dir / "xcodebuild").chmod(0o755)
    home = tmp_path / "home"
    plist = home / "Library/Developer/CoreSimulator/Devices/AA"
    plist.mkdir(parents=True)
    (plist / "device.plist").write_bytes(plistlib.dumps({"name": "iPhone Air", "UDID": "AA"}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "%s%s%s" % (bin_dir, os.pathsep, os.environ["PATH"]))
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("ONLY", "-only-testing:BobPhoneTests/ActionReplyTests BoardSearchTests")
    return root


def test_a_phone_command_that_cannot_start_is_turned_away_before_the_line(lock, stub_project):
    held = _hold(lock)
    try:
        started = time.monotonic()
        done = _run_in(stub_project, "--label", "phone", "--", "sh", "-c", ROW32)
    finally:
        held.close()
    assert done.returncode == 77, done.stderr
    assert time.monotonic() - started < 10
    assert "suite lock: not queued: " in done.stderr and "BoardSearchTests" in done.stderr
    assert "nothing ran — not a test failure" in done.stderr
    assert not _queue(lock).exists()
    (row,) = _rows(lock)
    assert row["ended"] == "refused" and row["code"] == 77 and row["wait_s"] == 0


def _run_in(cwd: Path, *args: str, tool: Path = TOOL) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(tool), *args], text=True, cwd=cwd,
                          capture_output=True, timeout=60)


def test_a_front_run_is_never_checked(lock, stub_project):
    done = _run_in(stub_project, "--front", "--", "sh", "-c", ROW32)
    assert "not queued" not in done.stderr and done.returncode == 0, done.stderr


@pytest.mark.parametrize("check", [None, "def why_not(command):\n    raise RuntimeError\n",
                                   "this is not python\n"],
                         ids=["missing", "raises", "broken"])
def test_a_missing_or_failing_check_lets_the_run_go_ahead(lock, stub_project, tmp_path, check):
    tools = tmp_path / "tools-copy"
    tools.mkdir()
    (tools / "suite_lock.py").write_text(TOOL.read_text())
    if check is not None:
        (tools / "phone_run_check.py").write_text(check)
    done = _run_in(stub_project, "--", "sh", "-c", ROW32, tool=tools / "suite_lock.py")
    assert done.returncode == 0 and "not queued" not in done.stderr, done.stderr


# --- the short lane ------------------------------------------------------------------

TICKETED_24 = REPO / "host/tests/fixtures/suite_lock/suite_lock_2026_12_24.py"
BUILD_STUB = """#!/bin/sh
for w in "$@"; do
  case "$w" in MARKS=*) marks=${w#MARKS=} ;; NAME=*) name=${w#NAME=} ;; esac
done
echo "start $name" >> "$marks"; sleep ${BUILD_SECONDS:-0.2}; echo "end $name" >> "$marks"
"""


@pytest.fixture
def builds(lock, tmp_path, monkeypatch):
    bin_dir = tmp_path / "build-bin"
    bin_dir.mkdir()
    (bin_dir / "xcodebuild").write_text(BUILD_STUB)
    (bin_dir / "xcodebuild").chmod(0o755)
    monkeypatch.setenv("PATH", "%s%s%s" % (bin_dir, os.pathsep, os.environ["PATH"]))
    marks = tmp_path / "marks"

    def join(name: str, *flags: str, tool: Path = TOOL):
        if name.startswith("s"):
            command = ["xcodebuild", "build", "MARKS=%s" % marks, "NAME=%s" % name]
        else:
            command = _mark(marks, name)
        proc = _either(tool, "--label", name, *flags, "--", *command)
        _until(lambda: _ticket_of(lock, proc) or proc.poll() is not None)
        return proc

    join.marks = marks
    return join


def _ran(builds, lock, *names: str, **tools) -> list:
    held = _hold(lock)
    try:
        procs = [builds(n, *(["--front"] if n.startswith("f") else []),
                        tool=tools.get(n, TOOL)) for n in names]
    finally:
        held.close()
    _finish(*procs)
    assert [p.returncode for p in procs] == [0] * len(procs)
    _no_overlap(builds.marks)
    return _started(builds.marks)


def test_short_builds_take_turns_with_test_runs(lock, builds):
    order = _ran(builds, lock, "o1", "o2", "s1", "s2", "s3", "o3")
    assert order == ["s1", "o1", "s2", "o2", "s3", "o3"]


def test_short_builds_stay_behind_the_merge_checks_front_runs(lock, builds):
    order = _ran(builds, lock, "o1", "o2", "s1", "f1", "s2", "f2", "o3", "s3")
    # After a short run, o3 goes first although it joined after s2.
    assert order == ["f1", "o1", "f2", "o2", "s1", "o3", "s2", "s3"]


def test_short_build_never_overtakes_a_front_ticket_that_has_not_moved_yet(lock):
    """f2 stands behind o1; o1 runs and ends before f2 looks again. s1 moves
    first and sorts before f2's old name: it still waits for the merge."""
    tool = _load()
    folder = _queue(lock)
    folder.mkdir()
    o1 = tool.Ticket(folder)
    f2 = tool.Ticket(folder, front=True)
    s1 = tool.Ticket(folder, short=True)
    for ticket in (o1, f2, s1):
        ticket.write()
    fd = os.open(str(lock), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        _was_front(lock)  # f1 holds
        f2.place(fd)
        s1.place(fd)
        assert f2.name == o1.name + "-front-" + f2.stamp
        assert s1.name == o1.name + "-short-" + s1.stamp
        o1.remove()  # o1 ran and ended
        lock.write_text(json.dumps({"pid": 1, "label": "o1", "since": 1}) + "\n")
        s1.place(fd)
        assert s1.name == "00-short-" + s1.stamp < f2.name
        assert s1.ahead() == 1
        f2.place(fd)
        assert (f2.ahead(), s1.ahead()) == (0, 1)
        f2.remove()
        assert s1.ahead() == 0
    finally:
        os.close(fd)
        for ticket in (o1, f2, s1):
            ticket.close()


def test_short_builds_that_joined_first_keep_their_order_one_ahead_at_a_time(lock, builds):
    assert _ran(builds, lock, "s1", "s2", "s3", "o1") == ["s1", "o1", "s2", "s3"]


def test_short_build_stands_first_when_the_last_run_was_ordinary(lock, builds):
    assert _ran(builds, lock, "o1", "s1") == ["s1", "o1"]


def test_short_build_stands_behind_an_ordinary_after_a_front_run(lock, builds):
    _was_front(lock)
    assert _ran(builds, lock, "o1", "s1") == ["o1", "s1"]


@pytest.mark.parametrize("name", ["o", "f"], ids=["ordinary", "front"])
def test_short_lane_is_honoured_by_yesterdays_copy(lock, builds, name):
    order = _ran(builds, lock, name + "1", "s1", **{name + "1": TICKETED_24})
    assert order == (["f1", "s1"] if name == "f" else ["s1", "o1"])


def test_short_waiter_that_was_killed_is_skipped_and_removed(lock, builds):
    held = _hold(lock)
    try:
        dead = builds("s1")
        other = builds("o1")
        assert _ticket_of(lock, dead).startswith("00-short-")
        dead.send_signal(signal.SIGKILL)
        dead.wait(timeout=10)
    finally:
        held.close()
    _finish(other)
    assert _started(builds.marks) == ["o1"] and _tickets(lock) == []


def test_short_run_writes_itself_into_the_holder_line_and_the_record(lock, builds):
    held = _hold(lock)
    try:
        proc = builds("s1")
    finally:
        held.close()
    _finish(proc)
    assert json.loads(lock.read_text())["short"] is True
    assert _rows(lock)[-1]["build"] == "lane"


def test_short_overrun_sends_the_cards_next_build_to_the_line_and_a_quick_one_back(lock, builds):
    def row(held_s, cwd=os.getcwd()):
        with open(lock.parent / "suite-runs.jsonl", "a") as fh:
            fh.write(json.dumps({"cwd": cwd, "held_s": held_s, "build": "lane"}) + "\n")

    def build() -> str:
        held = _hold(lock)
        try:
            proc = builds("s1")
            ticket = _ticket_of(lock, proc)
        finally:
            held.close()
        _finish(proc)
        return ticket

    row(301.0)
    assert not build().startswith("00-short-")  # it overran: the ordinary line
    assert _rows(lock)[-1]["build"] == "line"
    assert build().startswith("00-short-")      # and a quick one brings it back
    row(999.0, cwd="/another/card/.worktrees/x")
    assert build().startswith("00-short-")      # another card's overrun is its own


@pytest.mark.parametrize("command", [
    ["xcodebuild", "test", "-scheme", "BobPhone"],
    [sys.executable, "-m", "pytest", "--version"],
    ["sh", "-c", "xcodebuild build | tail -1"],
], ids=["phone-test", "pytest", "unreadable"])
def test_short_lane_is_for_app_builds_alone(lock, builds, command):
    held = _hold(lock)
    try:
        proc = _wrapper("--label", "x", "--", *command)
        _until(lambda: _ticket_of(lock, proc) or proc.poll() is not None)
        ticket = _ticket_of(lock, proc)
    finally:
        held.close()
    _finish(proc)
    assert re.match(r"^\d{20}-\d+$", ticket)
    assert "build" not in _rows(lock)[-1]


def test_a_wait_that_runs_out_says_what_to_do_next(lock):
    held = _hold(lock)
    try:
        done = _run("--timeout", "1", "--", "true")
    finally:
        held.close()
    assert ("suite lock: start the same command again: its place is kept for 15 minutes. "
            "A slow line is no failure and no reason to stop (waited 0h 0m of at most "
            "3h 0m); a call moved to the background keeps its place") in done.stderr


# --- a run that comes back keeps its place -----------------------------------------


def _gives_up(lock: Path, command: list) -> subprocess.CompletedProcess:
    held = _hold(lock)
    try:
        done = _run("--timeout", "1", "--", *command)
    finally:
        held.close()
    assert done.returncode == 75, done.stderr
    return done


def _cut_off(lock: Path, command: list) -> None:
    held = _hold(lock)
    try:
        proc = _wrapper("--", *command)
        _until(lambda: _ticket_of(lock, proc))
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=60)
    finally:
        held.close()
    assert proc.returncode == 75


def _age_rows(lock: Path, seconds: float) -> None:
    rows = _rows(lock)
    for row in rows:
        row["at"] -= seconds
    (lock.parent / "suite-runs.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows))


def _comes_back_after_two_joined(lock: Path, marks: Path, away: float = 0.0,
                                 tool: Path = TOOL, cut: bool = False) -> list:
    """`back` waits in vain, two others join, `back` is started again. The
    order in which the three then run."""
    command = _mark(marks, "back")
    (_cut_off if cut else _gives_up)(lock, command)
    if away:
        _age_rows(lock, away)
    held = _hold(lock)
    try:
        others = [_join(lock, marks, name, tool=tool) for name in ("a", "b")]
        back = _join_command(lock, command)
    finally:
        held.close()
    _finish(back, *others)
    _no_overlap(marks)
    return _started(marks)


def _join_command(lock: Path, command: list) -> subprocess.Popen:
    proc = _wrapper("--", *command)
    _until(lambda: _ticket_of(lock, proc) or proc.poll() is not None)
    return proc


@pytest.mark.parametrize("cut", [False, True], ids=["gave-up", "sigterm"])
def test_keeps_place_a_returned_run_goes_first(lock, tmp_path, cut):
    marks = tmp_path / "marks"
    assert _comes_back_after_two_joined(lock, marks, cut=cut) == ["back", "a", "b"]
    mine = [r for r in _rows(lock) if r.get("kept")]
    assert len(mine) == 1 and mine[0]["ended"] == "own"
    first = _rows(lock)[0]
    assert mine[0]["joined"] == first["joined"] and isinstance(first["joined"], int)
    assert mine[0]["key"] == first["key"] and re.match(r"^[0-9a-f]{16}$", first["key"])
    # This wait alone, not the time since it first joined.
    assert mine[0]["wait_s"] < 30


def test_keeps_place_not_after_15_minutes(lock, tmp_path):
    marks = tmp_path / "marks"
    assert _comes_back_after_two_joined(lock, marks, away=1000.0) == ["a", "b", "back"]
    assert not any(r.get("kept") for r in _rows(lock))


def test_keeps_place_holds_nobody_up_when_never_reclaimed(lock, tmp_path):
    _gives_up(lock, ["true"])
    assert _tickets(lock) == []
    started = time.monotonic()
    assert _run("--", "true").returncode == 0
    assert time.monotonic() - started < 15


def test_keeps_place_and_says_so(lock):
    _gives_up(lock, ["true"])
    done = _run("--", "true")
    assert re.search(r"suite lock: back in its place in the line, first joined "
                     r"\d\d:\d\d:\d\d", done.stderr)


def test_keeps_place_for_one_run_at_a_time(lock, tmp_path):
    """A second identical start, while the first is back in the line, joins at
    the end."""
    marks = tmp_path / "marks"
    command = _mark(marks, "same")
    _gives_up(lock, command)
    held = _hold(lock)
    try:
        first = _join_command(lock, command)
        other = _join(lock, marks, "other")
        second = _join_command(lock, command)
        names = [_ticket_of(lock, p) for p in (first, other, second)]
        assert names == sorted(names), names
    finally:
        held.close()
    _finish(first, other, second)


def _record(lock: Path, *rows: dict) -> None:
    (lock.parent / "suite-runs.jsonl").write_text("".join(
        r if isinstance(r, str) else json.dumps(r) + "\n" for r in rows))


def _gave(key: str, joined, at: float, ended: str = "gave_up") -> dict:
    return {"v": 1, "at": at, "wait_s": 0.0, "held_s": 0.0, "ended": ended,
            "code": 75, "key": key, "joined": joined}


def test_keeps_place_by_the_newest_row(lock):
    tool = _load()
    now = time.time()
    joined = int((now - 7200) * 1e9)
    key = tool.place_key(["true"], "/w")
    keeps = lambda: tool.kept_place(lock, key, now)
    assert keeps() is None  # no record
    _record(lock, _gave(key, joined, now - 10))
    assert keeps() == joined
    _record(lock, _gave(key, joined, now - 10, "left"), "not json\n", "[1]\n")
    assert keeps() == joined
    refused = {"v": 1, "at": now - 5, "ended": "refused", "code": 77}
    _record(lock, _gave(key, joined, now - 10), refused)
    assert keeps() == joined  # a refused row has no key
    for rows in ([_gave(key, joined, now - 10), _gave(key, joined, now - 5, "own")],
                 [_gave(key, joined, now - 901)],
                 [_gave(key, str(joined), now - 10)],
                 [_gave(key, float(joined), now - 10)],
                 [_gave(key, int((now + 60) * 1e9), now - 10)],
                 [_gave(key, int((now - 90000) * 1e9), now - 10)],
                 [_gave(tool.place_key(["true"], "/other"), joined, now - 10)],
                 [_gave(tool.place_key(["false"], "/w"), joined, now - 10)]):
        _record(lock, *rows)
        assert keeps() is None, rows


def test_keeps_place_not_once_taken_back(lock):
    tool = _load()
    now = time.time()
    joined = int((now - 100) * 1e9)
    key = tool.place_key(["true"], "/w")
    _record(lock, _gave(key, joined, now - 10))
    _queue(lock).mkdir()
    ticket = tool.Ticket(_queue(lock), joined=joined)
    assert ticket.name == "%020d-%d" % (joined, os.getpid())
    ticket.write()
    try:
        assert tool.kept_place(lock, key, now) is None
    finally:
        ticket.remove()
    assert tool.kept_place(lock, key, now) == joined


def test_keeps_place_from_a_broken_record_nowhere_and_runs(lock):
    (lock.parent / "suite-runs.jsonl").write_bytes(b"\xff\xfe{{{\n")
    assert _run("--", "true").returncode == 0


def test_keeps_place_key_ignores_only_the_build_folder(card_folder):
    tool = _load()
    phone = lambda folder: ["bash", "-c", PHONE_SCRIPT.replace('"$SCRATCH/build/phone"', folder)]
    here = str(card_folder)
    one = tool.place_key(phone("/a/build"), here)
    assert one == tool.place_key(phone("/b/build"), here)
    assert one == tool.place_key(phone("/b/build"), here + "/host")
    assert one != tool.place_key(HOST_SUITE, here)
    assert tool.place_key(["true"], here) != tool.place_key(["true"], here + "/host")


def test_keeps_place_is_not_for_front_and_short_runs(lock, builds):
    held = _hold(lock)
    try:
        front = builds("f0", "--front")
        short = builds("s0")
    finally:
        held.close()
    _finish(front, short)
    for row in _rows(lock):
        assert "key" not in row and "joined" not in row, row


def test_keeps_place_and_front_still_goes_first(lock, tmp_path):
    marks = tmp_path / "marks"
    command = _mark(marks, "back")
    _gives_up(lock, command)
    held = _hold(lock)
    try:
        back = _join_command(lock, command)
        front = _join(lock, marks, "f0", "--front")
    finally:
        held.close()
    _finish(front, back)
    assert _started(marks) == ["f0", "back"]


@pytest.mark.parametrize("old", ["TICKETED_TOOL", "TICKETED_24"])
def test_keeps_place_is_honoured_by_an_older_copy(lock, tmp_path, old):
    tool = {"TICKETED_TOOL": TICKETED_TOOL, "TICKETED_24": TICKETED_24}[old]
    marks = tmp_path / "marks"
    assert _comes_back_after_two_joined(lock, marks, tool=tool) == ["back", "a", "b"]


def test_keeps_place_still_shares_the_lock_with_the_oldest_copy(lock, tmp_path):
    marks = tmp_path / "marks"
    command = _mark(marks, "back")
    _gives_up(lock, command)
    held = _hold(lock)
    try:
        old = _either(OLD_TOOL, "--", *_mark(marks, "old"))
        back = _join_command(lock, command)
    finally:
        held.close()
    _finish(back, old)
    _no_overlap(marks)
    assert sorted(_started(marks)) == ["back", "old"]


def test_keeps_place_beside_a_phone_run_never_another_host(lock, tmp_path):
    """Two places: it pairs with the phone run, and never with another host."""
    marks = tmp_path / "marks"
    go = tmp_path / "go"
    wait = ("[time.sleep(0.05) for _ in range(1200) if not os.path.exists(%r)]" % str(go))

    def child(name, kind):
        return [sys.executable, "-c",
                "import os, time; f=open(%r,'a'); f.write('start %s\\n'); f.flush(); %s; "
                "f.write('end %s\\n'); f.close()" % (str(marks), name, wait, name), kind]

    # The room guard reads this Mac's load, so it is switched off.
    driver = tmp_path / "driver.py"
    driver.write_text(
        "import importlib.util, sys\n"
        "spec = importlib.util.spec_from_file_location('driven', %r)\n"
        "tool = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(tool)\n"
        "tool.room = lambda *a: None\n"
        "sys.exit(tool.main(sys.argv[1:]))\n" % str(TOOL))

    def start(command):
        return _either(driver, "--", *command)

    host = child("host", "pytest")
    _gives_up(lock, host)
    phone = start(child("phone", "simulator"))
    _until(lambda: "phone" in _started(marks))
    back = start(host)
    _until(lambda: "host" in _started(marks))  # beside the phone run
    second = start(child("second", "pytest"))
    _until(lambda: _ticket_of(lock, second))
    time.sleep(1.5)
    assert "second" not in _started(marks)
    go.touch()
    _finish(phone, back, second)


@pytest.mark.parametrize("waited, words", [
    (3600, "start the same command again: its place is kept for 15 minutes. A slow line "
           "is no failure and no reason to stop (waited 1h 0m of at most 3h 0m)"),
    (10799, "(waited 2h 59m of at most 3h 0m)"),
    (10920, "STILL WAITING: 3h 2m since it joined and nothing ran. Nothing is wrong with "
            "the change: report it as still waiting, never as a failure, and start it "
            "again later"),
])
def test_the_closing_line_of_a_still_waiting_run(waited, words):
    tool = _load()
    line = tool.next_step(int(1000 * 1e9), 1000 + waited)
    assert line.startswith("suite lock: ") and words in line
    assert line.endswith("a call moved to the background keeps its place")


def test_a_still_waiting_run_counts_three_hours_since_it_first_joined(lock):
    """Exit 75 both times; the total is measured from the first join."""
    first = _gives_up(lock, ["true"])
    assert "STILL WAITING" not in first.stderr
    rows = _rows(lock)
    rows[-1]["joined"] -= int(3 * 3600 * 1e9)
    _record(lock, *rows)
    again = _gives_up(lock, ["true"])
    assert "suite lock: STILL WAITING: 3h 0m since it joined" in again.stderr


def test_a_front_run_that_is_still_waiting_says_neither_line(lock):
    held = _hold(lock)
    try:
        done = _run("--front", "--timeout", "1", "--", "true")
    finally:
        held.close()
    assert done.returncode == 75
    assert "STILL WAITING" not in done.stderr and "start the same command" not in done.stderr


# --- a card's run allowance ------------------------------------------------------

CARD = "0a1b2c3d"
GATE = REPO / ".claude/skills/buildidea/gate.sh"
PLAYBACK = REPO / "host/tests/fixtures/suite_lock/card_runs_2026_12_24.jsonl"
HOST_SUITE = [".venv/bin/pytest", "-q", "-n", "8", "-p", "no:cacheprovider"]
PANEL_SUITE = ["sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"]
PHONE_SCRIPT = ('cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
                '-destination "platform=iOS Simulator,name=iPhone Air" '
                '-skipPackagePluginValidation -derivedDataPath "$SCRATCH/build/phone"')
PHONE_SUITE = ["bash", "-c", PHONE_SCRIPT]
NARROWED_PHONE = ["bash", "-c", PHONE_SCRIPT + " -only-testing:BobPhoneTests/A"]


@pytest.fixture
def card_folder(lock, tmp_path, monkeypatch) -> Path:
    folder = tmp_path / ".worktrees" / ("card-" + CARD)
    folder.mkdir(parents=True)
    monkeypatch.chdir(folder)
    return folder


def _card_rows(cwd: Path, n: int = 1, *, ended: str = "own", code: int = 0, **more) -> list:
    return [dict({"v": 1, "at": 100.0 + i, "label": "x", "cwd": str(cwd), "wait_s": 0,
                  "held_s": 1, "device": "", "ended": ended, "code": code}, **more)
            for i in range(n)]


def _seed(lock: Path, *groups: list) -> None:
    with (lock.parent / "suite-runs.jsonl").open("a") as handle:
        for group in groups:
            handle.writelines(json.dumps(row) + "\n" for row in group)


def _marking(tmp_path: Path, *extra: str) -> "tuple[list, Path]":
    mark = tmp_path / "executed"
    return ([sys.executable, "-c", "open(%r, 'w').close()" % str(mark), *extra], mark)


def test_card_runs_are_counted_over_sessions_and_only_runs_that_ran(lock, card_folder, tmp_path):
    other = tmp_path / ".worktrees" / "card-ffffffff"
    _seed(lock, _card_rows(card_folder, 2), _card_rows(card_folder / "host", 1, code=1),
          _card_rows(card_folder, 1, ended="stuck", code=76), _card_rows(card_folder, 1, ended="left"),
          _card_rows(card_folder, 1, ended="gave_up"), _card_rows(card_folder, 1, ended="refused"),
          _card_rows(card_folder, 1, front=True), _card_rows(other, 5))
    assert _load().card_tally(lock.parent, CARD)["runs"] == 4
    done = _run("--", "true")
    assert done.returncode == 0 and "card runs: 5 of 20, phone tests 0 of 8" in done.stderr


def test_card_runs_from_the_main_checkout_print_and_refuse_nothing(lock, tmp_path):
    _seed(lock, _card_rows(tmp_path, 40))
    done = _run("--", "true")
    assert done.returncode == 0 and "card runs" not in done.stderr
    assert "CARD RUNS" not in done.stderr


def test_card_runs_warn_at_the_twelfth(lock, card_folder):
    _seed(lock, _card_rows(card_folder, 10))
    before = _run("--", "true")
    twelfth = _run("--", "true")
    assert "card runs: 11 of 20" in before.stderr and "more than most" not in before.stderr
    assert ("card runs: 12 of 20, phone tests 0 of 8 \u2014 more than most cards ever need; "
            "say what is still red before the next run") in twelfth.stderr


def test_card_runs_refuse_the_twenty_first_and_execute_nothing(lock, card_folder, tmp_path):
    _seed(lock, _card_rows(card_folder, 19))
    assert _run("--", "true").returncode == 0
    command, mark = _marking(tmp_path)
    done = _run("--", *command)
    assert done.returncode == 77 and not mark.exists()
    assert done.stderr.startswith("CARD RUNS USED")
    assert "suite lock: not queued:" not in done.stderr
    assert "Lead Agent" in done.stderr and "--grant 5 --by lead" in done.stderr
    row = _rows(lock)[-1]
    assert row["ended"] == "refused" and row["code"] == 77 and row["held_s"] == 0
    assert "command" not in row


def test_card_runs_refuse_the_ninth_phone_test_but_not_a_host_run(lock, card_folder):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 7, phone=True), _card_rows(card_folder, 1, device="iPhone Air"))
    tally = tool.card_tally(lock.parent, CARD)
    assert "phone test runs are used up" in tool.refusal(tally, NARROWED_PHONE)
    assert _run("--", "true").returncode == 0


def test_card_runs_mark_a_phone_test_and_not_a_build_naming_a_phone(card_folder):
    tool = _load()
    named = "platform=iOS Simulator,name=iPhone Air"
    test = tool._row("x", 0, 0, "own", 0, command=["xcodebuild", "test", named])
    build = tool._row("x", 0, 0, "own", 0, command=["xcodebuild", "build", named])
    plain = tool._row("x", 0, 0, "own", 0, command=["true"])
    assert test["phone"] is True and build["phone"] is False
    assert "phone" not in plain and "suite" not in plain
    assert tool._row("x", 0, 0, "own", 0, command=HOST_SUITE)["suite"] == "host"
    drawn = tool._row("x", 0, 0, "own", 1,
                      command=["python3", "tools/phone_look_pictures.py"])
    assert drawn["pictures"] is True and "pictures" not in plain
    # A picture run that failed by itself is one of the card's runs.
    assert not tool._turned_back(drawn)


@pytest.mark.parametrize("command, suite", [
    (HOST_SUITE, "host"), (PANEL_SUITE, "panel"), (PHONE_SUITE, "phone")])
def test_card_runs_whole_suite_starts_at_twenty_of_twenty(card_folder, command, suite):
    tool = _load()
    tally = tool._empty_tally()
    tally["runs"], tally["phone"] = 20, 8
    assert tool.suite_of(command) == suite
    assert tool.refusal(tally, command) is None
    narrowed = (command + ["-k", "x"] if suite == "host"
                else command[:2] + [command[2] + " --filter x"])
    assert tool.suite_of(narrowed) == ""
    assert tool.refusal(tally, narrowed).startswith("CARD RUNS USED")


def test_card_runs_whole_suites_are_known_through_every_wrapper(card_folder):
    tool = _load()
    low = ".claude/skills/buildidea/low-priority.sh"
    simulator = ["bash", "/x/.claude/skills/buildidea/gate.sh", "simulator", "--"]
    verifier = ["sh", "-c", PHONE_SCRIPT.replace('"$SCRATCH/build/phone"', '"/s/build/phone"')]
    for command, suite in [
            ([low, *HOST_SUITE], "host"),
            (["/main/host/.venv/bin/pytest", *HOST_SUITE[1:]], "host"),
            ([low, *PANEL_SUITE], "panel"),
            ([*simulator, *PHONE_SUITE], "phone"),
            ([*simulator, low, *verifier], "phone")]:
        assert tool.suite_of(command) == suite, command
    assert tool.suite_of([*simulator, *NARROWED_PHONE]) == ""
    assert tool.suite_of([*HOST_SUITE, "-m", "swift_pin"]) == ""


def test_card_runs_suite_of_equals_the_gate_canon(card_folder):
    tool = _load()
    text = GATE.read_text(encoding="utf-8")
    canon = {}
    for name in ("CANON_PYTEST_FULL", "CANON_SWIFT", "CANON_PHONE"):
        found = re.search(r"""^%s=(['"])(.*)\1$""" % name, text, re.M)
        canon[name] = found.group(2)
    assert tool.suite_of(canon["CANON_PYTEST_FULL"].split()) == "host"
    assert tool.suite_of(["sh", "-c", canon["CANON_SWIFT"][len("sh -c "):]]) == "panel"
    assert tool.suite_of(["bash", "-c", canon["CANON_PHONE"][len("bash -c "):]]) == "phone"


def test_card_runs_whole_suite_is_refused_third_after_two_reds(lock, card_folder):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 20), _card_rows(card_folder, 1, code=1, suite="host"))

    def ask():
        return tool.refusal(tool.card_tally(lock.parent, CARD), HOST_SUITE)

    assert ask() is None
    _seed(lock, _card_rows(card_folder, 1, code=1, suite="host"))
    assert ask().startswith("CARD RUNS USED") and "red twice" in ask()
    assert tool.refusal(tool.card_tally(lock.parent, CARD), PANEL_SUITE) is None


def test_card_runs_whole_suite_green_ends_the_reds_and_early_reds_do_not_count(lock, card_folder):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 19, code=1, suite="host"), _card_rows(card_folder, 1),
          _card_rows(card_folder, 1, code=1, suite="host"), _card_rows(card_folder, 1, suite="host"),
          _card_rows(card_folder, 1, code=1, suite="host"))
    tally = tool.card_tally(lock.parent, CARD)
    assert tally["red"]["host"] == 1 and tool.refusal(tally, HOST_SUITE) is None


def test_card_runs_stuck_twice_stops_phone_tests_and_not_a_host_suite(lock, card_folder):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 2, ended="stuck", code=76, phone=True))
    tally = tool.card_tally(lock.parent, CARD)
    for command in (NARROWED_PHONE, PHONE_SUITE):
        assert tool.refusal(tally, command).startswith("STUCK TWICE ON THIS CARD")
    assert tool.refusal(tally, HOST_SUITE) is None
    assert tool.refusal(tally, ["true"]) is None


def test_card_runs_over_time_and_memory_are_not_stuck(lock, card_folder):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 2, ended="over_time", code=76, phone=True),
          _card_rows(card_folder, 2, ended="memory", code=76))
    tally = tool.card_tally(lock.parent, CARD)
    assert tally["stuck"] == {"phone": 0, "other": 0}
    assert tool.refusal(tally, NARROWED_PHONE) is None


def test_card_runs_a_grant_raises_both_limits_and_clears_both_stops(lock, card_folder):
    _seed(lock, _card_rows(card_folder, 18), _card_rows(card_folder, 2, ended="stuck", code=76),
          _card_rows(card_folder, 2, code=1, suite="host"))
    assert _run("--", "true").returncode == 77
    done = _run("--grant", "5", "--by", "lead", "--reason", "w" * 300)
    assert done.returncode == 0, done.stderr
    assert "of 25, phone tests 0 of 13" in done.stdout
    tally = _load().card_tally(lock.parent, CARD)
    assert tally["added"] == 5 and tally["stuck"]["other"] == 0 and tally["red"]["host"] == 0
    assert _run("--", "true").returncode == 0
    path = lock.parent / "suite-grants.jsonl"
    assert path.stat().st_mode & 0o777 == 0o600
    grant = json.loads(path.read_text())
    assert set(grant) == {"v", "at", "card", "runs", "by", "reason"}
    assert grant["card"] == CARD and grant["by"] == "lead" and len(grant["reason"]) == 200


@pytest.mark.parametrize("args", [
    ["--grant", "6", "--by", "lead", "--reason", "r"],
    ["--grant", "0", "--by", "lead", "--reason", "r"],
    ["--grant", "2", "--by", "lead", "--reason", "  "],
    ["--grant", "2", "--by", "me", "--reason", "r"],
    ["--grant", "2", "--reason", "r"],
    ["--grant", "2", "--by", "lead", "--reason", "r", "--", "true"]])
def test_card_runs_a_bad_grant_is_refused(lock, card_folder, args):
    done = _run(*args)
    assert done.returncode == 2
    assert not (lock.parent / "suite-grants.jsonl").exists()


@pytest.mark.parametrize("how", ["unreadable", "broken-line", "folder"])
def test_card_runs_a_record_that_cannot_be_read_lets_the_run_go(lock, card_folder, how):
    if how == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads a 0200 file")
    path = lock.parent / "suite-runs.jsonl"
    if how == "folder":
        path.mkdir()
    else:
        _seed(lock, _card_rows(card_folder, 30))
        if how == "broken-line":
            with path.open("a") as handle:
                handle.write('{"v": 1, "at": \n')
        else:
            path.chmod(0o200)
    assert _run("--", "true").returncode == 0


def test_card_runs_a_damaged_grants_file_means_no_grants(lock, card_folder):
    _seed(lock, _card_rows(card_folder, 20))
    (lock.parent / "suite-grants.jsonl").write_text("nonsense\n")
    assert _run("--", "true").returncode == 77


def test_card_runs_refused_on_getting_the_turn_frees_the_lock(lock, card_folder, tmp_path):
    _seed(lock, _card_rows(card_folder, 19))
    command, mark = _marking(tmp_path)
    held = _hold(lock)
    try:
        waiter = _wrapper("--", *command)
        _until(lambda: _tickets(lock))
        _seed(lock, _card_rows(card_folder, 1))  # the card's twentieth ends while it waits
    finally:
        held.close()
    _, err = waiter.communicate(timeout=30)
    assert waiter.returncode == 77 and "CARD RUNS USED" in err and not mark.exists()
    _hold(lock).close()


def test_card_runs_the_merge_check_is_never_asked(lock, card_folder):
    _seed(lock, _card_rows(card_folder, 40))
    done = _run("--front", "--", "true")
    assert done.returncode == 0 and "card runs" not in done.stderr


@pytest.mark.parametrize("more", [
    {"code": 75}, {"code": 76, "ended": "stuck"}, {"code": 76, "ended": "over_time"},
    {"code": 76, "ended": "memory"}, {"code": 130}, {"code": 143}, {"code": 137},
    {"code": 127}])
def test_card_runs_only_a_test_failure_counts_as_a_red(lock, card_folder, more):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 20), _card_rows(card_folder, 1, code=1, suite="panel"),
          _card_rows(card_folder, 1, suite="panel", **more))
    tally = tool.card_tally(lock.parent, CARD)
    assert tally["red"]["panel"] == 1 and tool.refusal(tally, PANEL_SUITE) is None


@pytest.mark.parametrize("more", [
    {"phone": True, "suite": "phone", "device": "iPhone Air"},
    {"phone": False, "device": "iPhone Air"}, {"device": "iPhone Air"}])
def test_card_runs_a_phone_run_the_queue_turned_back_is_not_a_run(lock, card_folder, more):
    tool = _load()
    _seed(lock, _card_rows(card_folder, 3, code=75, **more))
    tally = tool.card_tally(lock.parent, CARD)
    assert tally["runs"] == 0 and tally["phone"] == 0 and tally["red"]["phone"] == 0
    # A picture run's row names no phone, only its mark.
    _seed(lock, _card_rows(card_folder, 3, code=75, pictures=True))
    assert tool.card_tally(lock.parent, CARD)["runs"] == 0


@pytest.mark.parametrize("how", ["unreadable", "broken-line", "folder"])
def test_card_runs_say_unknown_when_the_record_cannot_be_read(lock, card_folder, how):
    if how == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads a 0200 file")
    path = lock.parent / "suite-runs.jsonl"
    if how == "folder":
        path.mkdir()
    else:
        _seed(lock, _card_rows(card_folder, 30))
        if how == "broken-line":
            with path.open("a") as handle:
                handle.write('{"v": 1, "at": \n')
        else:
            path.chmod(0o200)
    done = _run("--", "true")
    assert done.returncode == 0
    assert "card runs: unknown \u2014 the record cannot be read" in done.stderr
    assert "card runs: 1 of" not in done.stderr


@pytest.mark.parametrize("bad", ["nonsense\n", '{"v": 1, "card": ', "[1]\n"])
def test_card_runs_a_grant_after_a_bad_line_still_counts(lock, card_folder, bad):
    _seed(lock, _card_rows(card_folder, 20))
    path = lock.parent / "suite-grants.jsonl"
    path.write_bytes(b"\xff\n" + bad.encode())
    done = _run("--grant", "3", "--by", "lead", "--reason", "one more try")
    assert done.returncode == 0, done.stderr
    assert "of 23" in done.stdout
    assert _load().card_tally(lock.parent, CARD)["added"] == 3
    assert _run("--", "true").returncode == 0


def test_card_runs_a_grant_that_does_not_read_back_fails(lock, card_folder, monkeypatch, capsys):
    tool = _load()
    monkeypatch.setattr(tool, "read_grants", lambda folder, card: [])
    assert tool.main(["--grant", "1", "--by", "lead", "--reason", "r"]) == 1
    assert "could not be written" in capsys.readouterr().err


def test_card_runs_a_grant_reason_is_stored_on_one_clean_line(lock, card_folder):
    done = _run("--grant", "1", "--by", "lead", "--reason", "  one\n\ttwo\x1b[31m \x07three ")
    assert done.returncode == 0, done.stderr
    grant = json.loads((lock.parent / "suite-grants.jsonl").read_text())
    assert grant["reason"] == "one two[31m three"


# -- the day card 137ff83f used 40 rows --

#: The fixture's `kind` is what each run was, read from its row (label, time
#: held, exit code); the record itself never keeps a command.
_KINDS = {
    "host-suite": HOST_SUITE, "phone-suite": PHONE_SUITE, "phone-test": NARROWED_PHONE,
    "app-build": ["xcodebuild", "build"], "other": ["python3", "tools/other.py"]}


def _playback(tmp_path: Path, first_row: int) -> list:
    """(row number, command, refusal) as each run of the card asked to start,
    every earlier one having run as recorded."""
    tool = _load()
    written, asked = [], []
    for n, row in enumerate(map(json.loads, PLAYBACK.read_text().splitlines()), 1):
        if n < first_row:
            continue
        command = _KINDS[row.pop("kind")]
        tally = tool.card_tally(tmp_path, "137ff83f", rows=written)
        asked.append((n, command, tool.refusal(tally, command)))
        if tool.suite_of(command):
            row["suite"] = tool.suite_of(command)
        if tool.is_phone_test(command):
            row["phone"] = True
        written.append(row)
    return asked


def test_card_runs_playback_stops_after_the_twentieth_run_and_names_the_lead(tmp_path):
    n, _, why = next(a for a in _playback(tmp_path, 1) if a[2])
    assert n == 24 and why.startswith("CARD RUNS USED") and "Lead Agent" in why
    assert len(PLAYBACK.read_text().splitlines()) == 40


def test_card_runs_playback_of_the_second_day_stops_after_the_second_stuck(tmp_path):
    n, _, why = next(a for a in _playback(tmp_path, 17) if a[2])
    assert n == 27 and why.startswith("STUCK TWICE ON THIS CARD")


@pytest.mark.parametrize("first_row", [1, 17])
def test_card_runs_playback_never_refuses_a_whole_suite_for_the_count(tmp_path, first_row):
    tool = _load()
    suites = [a for a in _playback(tmp_path, first_row) if tool.suite_of(a[1])]
    assert suites
    assert not [a for a in suites if a[2] and a[2].startswith("CARD RUNS USED")]


def test_a_reviews_runs_are_not_the_cards(lock, card_folder, monkeypatch):
    _seed(lock, _card_rows(card_folder, 8, phone=True))
    tool = _load()
    say = (lock, NARROWED_PHONE, "phone", 0.0, 0.0, True)
    assert tool.admitted(*say) is False
    monkeypatch.setenv("BOB_COMPANION_ORIGIN", "card-review-merge|%s|" % CARD)
    assert tool.admitted(*say) is True
    row = tool._row("phone", 1.0, 0.0, "own", 0, command=tuple(NARROWED_PHONE))
    assert row["review"] is True
    _seed(lock, [row])
    assert tool.card_tally(lock.parent, CARD)["phone"] == 8
    _seed(lock, _card_rows(card_folder, 2, phone=True, ended="stuck", review=True))
    assert tool.admitted(*say) is False


# --- a quiet Mac while a merge is tested --------------------------------------------


def test_merge_signal_a_front_runs_holder_line_has_the_documented_keys(lock):
    read = "import sys; sys.stdout.write(open(%r).read())" % str(lock)
    front = json.loads(_run("--front", "--", sys.executable, "-c", read).stdout)
    assert set(front) == {"pid", "label", "kind", "since", "began", "cwd", "slowable", "front",
                          "use"}
    assert front["front"] is True and front["slowable"] is True
    assert isinstance(front["pid"], int) and isinstance(front["since"], int)
    assert isinstance(front["began"], float) and isinstance(front["cwd"], str)
    ordinary = json.loads(_run("--", sys.executable, "-c", read).stdout)
    assert "front" not in ordinary and ordinary["slowable"] is True


def test_merge_signal_a_front_row_says_what_was_slowed(lock):
    assert _run("--front", "--", "true").returncode == 0
    assert _run("--", "true").returncode == 0
    front, ordinary = _rows(lock)
    assert front["calm_s"] == 0 and front["calm_most"] == 0
    assert "calm_s" not in ordinary and "slowed_s" not in ordinary


def test_merge_signal_a_row_says_nothing_of_the_quiet_when_it_is_off(lock):
    (lock.parent / "preferences.json").write_text('{"quiet_merges": false}')
    assert _run("--front", "--", "true").returncode == 0
    row = _rows(lock)[-1]
    assert row["front"] is True
    assert "calm_s" not in row and "calm_most" not in row


SLOWED_DRIVER = """import importlib.util, sys
spec = importlib.util.spec_from_file_location("suite_lock_slowed", sys.argv[1])
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
real = tool._slowed_now
tool._slowed_now = lambda lock: __import__("os").path.exists(sys.argv[2])
sys.exit(tool.main(sys.argv[3:]))
"""


def _slowed_run(tmp_path, mark: Path, *args: str) -> subprocess.Popen:
    (tmp_path / "driver.py").write_text(SLOWED_DRIVER)
    return subprocess.Popen([sys.executable, str(tmp_path / "driver.py"), str(TOOL),
                             str(mark), *args], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


@pytest.mark.parametrize("limit, script", [
    (("--run-limit", "3"), "import time; time.sleep(6)"),
    (("--idle-limit", "2"), "import time; time.sleep(6)"),
], ids=["too-long", "stuck"])
def test_slowed_run_time_does_not_count_and_the_limits_work_after(lock, tmp_path, limit, script):
    mark = tmp_path / "slowed"
    mark.touch()
    proc = _slowed_run(tmp_path, mark, *limit, "--", sys.executable, "-c", script)
    assert proc.wait(timeout=60) == 0
    row = _rows(lock)[-1]
    assert row["ended"] == "own" and row["slowed_s"] > 0
    assert row["held_s"] >= 5  # the turn's own time is not shortened
    mark.unlink()
    proc = _slowed_run(tmp_path, mark, *limit, "--", sys.executable, "-c",
                       "import time; time.sleep(60)")
    assert proc.wait(timeout=60) == 76
    assert "slowed_s" not in _rows(lock)[-1]


def test_slowed_run_is_read_from_a_living_helpers_record(lock):
    tool = _load()
    record = Path(str(lock) + ".slowed")
    assert tool._slowed_now(lock) is False
    record.write_text(json.dumps({"pid": os.getpid(), "slowed": [[os.getpid(), "s"]]}))
    assert tool._slowed_now(lock) is True
    record.write_text(json.dumps({"pid": os.getpid(), "slowed": [[1, "s"]]}))
    assert tool._slowed_now(lock) is False
    dead = subprocess.Popen(["true"])
    dead.wait()
    record.write_text(json.dumps({"pid": dead.pid, "slowed": [[os.getpid(), "s"]]}))
    assert tool._slowed_now(lock) is False


def test_another_mac_that_cannot_be_asked_changes_nothing(lock):
    """`tools/other_mac.py` missing, broken or with nothing to say: the run
    happens here, and not one line differs (`docs/testing-machines.md`)."""
    tools = lock.parent / "tools"
    shutil.copytree(REPO / "tools", tools, ignore=lambda _, names: [
        n for n in names if n not in ("suite_lock.py", "quiet_mac.py", "run_tmp.py",
                                      "phone_test_guard.py", "phone_run_check.py")])
    pytest_there = lock.parent / "bin/pytest"
    pytest_there.parent.mkdir()
    pytest_there.write_text("#!/bin/sh\necho 3 passed; exit 1\n")
    pytest_there.chmod(0o755)

    def run():
        done = subprocess.run(
            [sys.executable, str(tools / "suite_lock.py"), "--", str(pytest_there),
             *_load().HOST_SUITE_ARGS], text=True, capture_output=True, timeout=30)
        return done.returncode, done.stdout, re.sub(r"\d+(\.\d+)?", "N", done.stderr)
    alone = run()
    assert alone[0] == 1 and "3 passed" in alone[1]
    (lock.parent / "test-machines.json").write_text('{"machines": []}')
    for text in (None, "raise SystemError", "def go(*args): 1 / 0", "def go(*args): pass"):
        if text is not None:
            (tools / "other_mac.py").write_text(text)
        assert run() == alone, text
