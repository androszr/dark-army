"""A terminate signal reaches Quit once, and always ends the process."""
import ast
import inspect
import os
import signal
import threading
import time

import pytest

from dark_army_daemon import daemon as daemon_mod
from dark_army_menubar import app as A
from dark_army_menubar import banner_answers, panel_process, signal_quit


def _until(check, seconds=10.0):
    end = time.monotonic() + seconds
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    return check()


@pytest.fixture
def rig():
    """A watch reading a pipe we write signal bytes to, its exits recorded."""
    fds, watches = [], []

    def build(on_signal=None):
        calls, exits, fed = [], [], []

        def ask():
            calls.append(1)
            if on_signal:
                on_signal()

        watch = signal_quit.SignalWatch(ask, 0.2, exits.append)
        real = watch.feed
        watch.feed = lambda signum: fed.append(real(signum))
        r, w = os.pipe()
        thread = threading.Thread(target=watch._watch, args=(r,), daemon=True)
        thread.start()
        fds.append((r, w))
        watches.append(thread)
        return lambda signum: os.write(w, bytes([signum])), calls, exits, fed

    yield build
    for (r, w), thread in zip(fds, watches):
        os.close(w)
        thread.join(1)
        os.close(r)


def test_one_terminate_signal_asks_to_quit_once(rig):
    send, calls, _exits, fed = rig()
    send(signal.SIGTERM)
    assert _until(lambda: fed)
    assert calls == [1] and fed == [True]


def test_later_terminate_signals_do_not_ask_again(rig):
    send, calls, _exits, fed = rig()
    for _ in range(3):
        send(signal.SIGTERM)
    assert _until(lambda: len(fed) == 3)
    assert calls == [1] and fed == [True, False, False]


def test_the_deadline_ends_the_process_once(rig):
    send, _calls, exits, _fed = rig()
    send(signal.SIGTERM)
    send(signal.SIGTERM)
    assert _until(lambda: exits)
    time.sleep(0.25)
    assert exits == [1]


def test_another_signal_is_ignored(rig):
    send, calls, exits, fed = rig()
    send(signal.SIGINT)
    assert _until(lambda: fed)
    time.sleep(0.3)
    assert calls == [] and exits == [] and fed == [False]


def test_a_quit_that_raises_still_arms_the_deadline(rig):
    def broken():
        raise RuntimeError("no quit")

    send, calls, exits, _fed = rig(broken)
    send(signal.SIGTERM)
    assert _until(lambda: exits)
    assert calls == [1] and exits == [1]


def test_the_signal_is_a_quit_and_harmless_during_one(monkeypatch):
    instance = object.__new__(A.BobCompanionApp)
    asked = []
    instance._on_quit = asked.append
    instance._on_terminate_signal()
    assert asked == [None]

    del instance._on_quit
    instance._restarting = True
    started = []
    monkeypatch.setattr(A.threading, "Thread", lambda **kwargs: started.append(kwargs))
    instance._on_terminate_signal()
    assert started == []


def test_main_installs_the_watch_before_the_run_loop():
    tree = ast.parse(inspect.getsource(A.main))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    install = [n for n in calls
               if ast.unparse(n.func) == "signal_quit.install"]
    run = [n for n in calls if ast.unparse(n.func) == "app.run"]
    assert len(install) == 1 and len(run) == 1
    assert ast.unparse(install[0].args[0]) == (
        "lambda: callAfter(app._on_terminate_signal)")
    assert install[0].lineno < run[0].lineno


def test_the_time_limits_fit_together():
    longest_quit = (banner_answers.LEAVING_WAIT_SECONDS
                    + panel_process.PANEL_QUIT_WAIT_SECONDS
                    + A.DAEMON_SHUTDOWN_TIMEOUT_SECONDS)
    assert longest_quit < signal_quit.DEADLINE_SECONDS
    assert signal_quit.DEADLINE_SECONDS < daemon_mod.TAKEOVER_WAIT_SECONDS
    assert signal_quit.DEADLINE_SECONDS == 13.0
    assert daemon_mod.TAKEOVER_WAIT_SECONDS == 14.0
