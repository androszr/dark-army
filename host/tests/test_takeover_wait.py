"""A new copy waits for an old one that is still closing."""
import logging
import subprocess
import sys
import threading
import time

import pytest

from dark_army_daemon import daemon as daemon_mod

HOLDER = """
import signal, sys, time
from filelock import FileLock

def leave(*_):
    time.sleep(4)
    sys.exit(0)

lock = FileLock(sys.argv[1])
lock.acquire()
signal.signal(signal.SIGTERM, {handler})
print("ready", flush=True)
time.sleep(60)
"""


@pytest.fixture
def holder(monkeypatch):
    """A real process holding the daemon lock, named by the pid file."""
    children = []

    def start(handler):
        daemon_mod.ensure_state_dir()
        child = subprocess.Popen(
            [sys.executable, "-c", HOLDER.format(handler=handler),
             str(daemon_mod.LOCK_PATH)], stdout=subprocess.PIPE, text=True)
        children.append(child)
        guard = threading.Timer(30, child.kill)
        guard.daemon = True
        guard.start()
        assert child.stdout.readline() == "ready\n"
        daemon_mod.PID_PATH.write_text(str(child.pid))
        monkeypatch.setattr(daemon_mod, "_looks_like_bob_daemon",
                            lambda proc: True)

    yield start
    for child in children:
        child.kill()
        child.wait()
        child.stdout.close()


def test_a_copy_that_takes_four_seconds_to_quit_is_waited_for(holder):
    holder("leave")
    begun = time.monotonic()
    lock = daemon_mod._acquire_lock(takeover=True)
    took = time.monotonic() - begun
    lock.release()
    assert 3.5 <= took < 14


def test_a_copy_that_will_not_quit_is_said_in_the_log(holder, monkeypatch,
                                                      caplog):
    holder("signal.SIG_IGN")
    monkeypatch.setattr(daemon_mod, "TAKEOVER_WAIT_SECONDS", 1.0)
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as leaving:
        daemon_mod._acquire_lock(takeover=True)
    assert leaving.value.code == 1
    assert "lock was still held" in caplog.text
