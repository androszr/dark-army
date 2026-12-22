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
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(path))
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_HELD", raising=False)
    monkeypatch.delenv("DARK_ARMY_SUITE_LOCK_TIMEOUT", raising=False)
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
