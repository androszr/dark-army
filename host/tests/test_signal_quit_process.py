"""A real SIGTERM to a child interpreter that runs `signal_quit.install`."""
import signal
import subprocess
import sys
import threading
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent

CHILD = """
import os, threading
from dark_army_menubar import signal_quit

def on_signal():
    print("quit-requested", flush=True)
    {then}

signal_quit.install(on_signal, deadline_seconds=0.5)
print("ready", flush=True)
threading.Event().wait()
"""


def _terminate(then, signals):
    child = subprocess.Popen(
        [sys.executable, "-c", CHILD.format(then=then)], cwd=HOST,
        stdout=subprocess.PIPE, text=True)
    guard = threading.Timer(20, child.kill)
    guard.start()
    try:
        assert child.stdout.readline() == "ready\n"
        child.send_signal(signal.SIGTERM)
        said = child.stdout.readline()
        for _ in range(signals - 1):
            child.send_signal(signal.SIGTERM)
        said += child.communicate(timeout=15)[0]
        return child.returncode, said
    finally:
        guard.cancel()
        child.kill()
        child.wait()


def test_a_stuck_quit_is_ended_at_the_deadline():
    code, said = _terminate("pass", 2)
    assert (code, said) == (1, "quit-requested\n")


def test_a_clean_quit_beats_the_deadline():
    code, said = _terminate("os._exit(0)", 1)
    assert (code, said) == (0, "quit-requested\n")
