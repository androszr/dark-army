"""Who stands in the test line, or runs from it, read without touching it."""

import fcntl
import json
import os
import time

import pytest

from dark_army_daemon import suite_line

SESSION = 500


@pytest.fixture
def line(tmp_path, monkeypatch):
    lock = tmp_path / "heavy-suite.lock"
    monkeypatch.setenv(suite_line.LOCK_ENV, str(lock))
    (tmp_path / "heavy-suite.lock.queue").mkdir()
    return lock


def ticket(lock, pid=900, *, age=0.0, joined=None):
    p = lock.parent / "heavy-suite.lock.queue" / (
        f"{int((joined or time.time()) * 1e9):020d}-{pid}")
    p.write_text("{}")
    os.utime(p, (time.time() - age,) * 2)
    return p


def holder(lock, pid=900, *, second=False, text=None):
    p = lock.with_name(lock.name + (".2" if second else ""))
    p.write_text(text if text is not None else json.dumps(
        {"pid": pid, "since": time.time()}) + "\n")


def procs(started=-5.0, parents=(700, SESSION, 1), pid=900):
    return lambda p: ((time.time() + started, list(parents))
                      if p == pid else None)


@pytest.mark.parametrize("name, place, look, expected", [
    ("a waiter", ticket, procs(), True),
    # A run that comes back keeps the time it first joined, older than itself.
    ("a returned waiter", lambda lk: ticket(lk, joined=time.time() - 9000),
     procs(), True),
    ("the first place", holder, procs(), True),
    ("the second place", lambda lk: holder(lk, second=True), procs(), True),
    ("a stale ticket", lambda lk: ticket(lk, age=61.0), procs(), False),
    ("somebody else's run", ticket, procs(parents=(700, 501, 1)), False),
    ("a run that ended", holder, procs(pid=901), False),
    ("a pid used again", holder, procs(started=60.0), False),
    ("not a line", lambda lk: holder(lk, text="[]\nx"), procs(), False),
])
def test_membership(line, name, place, look, expected):
    place(line)
    assert suite_line.in_line(SESSION, look=look) is expected, name


def test_no_line_no_session_and_a_fifo_are_no_proof(tmp_path, line, monkeypatch):
    os.mkfifo(line)
    assert suite_line.in_line(SESSION, look=procs()) is False
    ticket(line)
    for pid in (None, 0, 1, True, "500"):
        assert suite_line.in_line(pid, look=procs()) is False
    monkeypatch.setenv(suite_line.LOCK_ENV, str(tmp_path / "none" / "x.lock"))
    assert suite_line.members() == []


def test_the_real_look_finds_this_process_and_the_lock_stays_free(line):
    """`ps` is not mocked here: this test's own process holds the place, and
    its parent is the "session". Reading never takes the lock."""
    holder(line, pid=os.getpid())
    with open(line) as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert suite_line.in_line(os.getppid()) is True
    with open(line) as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
