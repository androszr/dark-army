"""`process_table`: the one reading of the Mac's programs. psutil's walk is
the reference it has to agree with."""

from __future__ import annotations

import os
import subprocess
import threading
import time

import psutil
import pytest

from dark_army_daemon import process_table


@pytest.fixture
def child():
    proc = subprocess.Popen(["/bin/sleep", "30"])
    yield proc
    proc.kill()
    proc.wait()


def _agrees(row, seen):
    assert (row.ppid, row.uid) == (seen.ppid(), seen.uids().real)
    assert row.started == pytest.approx(seen.create_time(), abs=0.01)
    assert not row.zombie


def test_parents_users_and_starts_agree_with_psutil(child):
    table = process_table._native_rows()
    _agrees(table[os.getpid()], psutil.Process(os.getpid()))
    _agrees(table[child.pid], psutil.Process(child.pid))


def test_an_ended_child_not_yet_collected_is_marked_zombie():
    proc = subprocess.Popen(["/usr/bin/true"])
    try:
        deadline = time.monotonic() + 10
        while not process_table.rows()[proc.pid].zombie:
            assert time.monotonic() < deadline, "never seen as a zombie"
            time.sleep(0.01)
    finally:
        proc.wait()


def test_an_unexpected_layout_falls_back_to_psutil_and_still_answers(monkeypatch):
    monkeypatch.setattr(process_table, "ROW_SIZE", 640)
    with pytest.raises(ValueError):
        process_table._native_rows()
    assert process_table.rows()[os.getpid()].ppid == os.getppid()
    assert any(p.pid == os.getpid() for p in process_table.my_processes())


def test_when_both_readings_fail_rows_raises(monkeypatch):
    def refused(*_args):
        raise PermissionError("no process table")

    monkeypatch.setattr(process_table, "_native_rows", refused)
    monkeypatch.setattr(process_table.psutil, "process_iter", refused)
    with pytest.raises(PermissionError):
        process_table.rows()


def _only(monkeypatch, *rows):
    monkeypatch.setattr(process_table, "_native_rows",
                        lambda: {row.pid: row for row in rows})


def test_a_reused_pid_gets_a_new_object(monkeypatch):
    own = process_table.Row(os.getpid(), os.getppid(), os.getuid(), 1.0, False)
    _only(monkeypatch, own)
    first, = process_table.process_iter()
    assert next(process_table.process_iter()) is first
    _only(monkeypatch, own._replace(started=2.0))
    assert next(process_table.process_iter()) is not first


def test_my_processes_leaves_out_another_user(monkeypatch):
    own = process_table.Row(os.getpid(), os.getppid(), os.getuid(), 1.0, False)
    other = own._replace(pid=os.getppid(), uid=os.getuid() + 1)
    _only(monkeypatch, own, other)
    assert [p.pid for p in process_table.my_processes()] == [own.pid]
    assert len(list(process_table.process_iter())) == 2


def test_other_threads_run_while_the_kernel_is_slow_to_answer():
    """The freeze: a slow kernel cannot be ordered, so a 300 ms sleep through
    the module's own library handle stands for it."""
    slow = threading.Thread(target=process_table._libc.usleep, args=(300_000,))
    slow.start()
    steps = 0
    while slow.is_alive():
        time.sleep(0.005)
        steps += 1
    slow.join()
    assert steps >= 20
