"""Quit and Restart get their answer: the loop lives until `_shutdown` is done.

`run` used to return as soon as shutting down began, so the menu bar's thread
closed the loop under the later steps and `_shutdown_daemon` waited out its
eight seconds on every restart.
"""
import asyncio
import threading

import pytest

from dark_army_daemon.daemon import BobDaemon


def _owned_loop(daemon):
    """`run`'s last lines on a loop owned by another thread, as the app has it."""
    loop, ready = asyncio.new_event_loop(), threading.Event()

    async def serve():
        ready.set()
        await daemon._shutdown_event.wait()
        await daemon._shutdown_done.wait()

    def own():
        loop.run_until_complete(serve())
        loop.close()

    thread = threading.Thread(target=own, daemon=True)
    thread.start()
    assert ready.wait(10)
    return loop, thread


@pytest.mark.parametrize("fails", [False, True])
def test_a_shutdown_asked_from_another_thread_is_answered(monkeypatch, fails):
    daemon, steps = BobDaemon(), []

    async def teardown(keep_terminals):
        daemon._shutdown_event.set()
        await asyncio.sleep(0.2)
        steps.append(keep_terminals)
        if fails:
            raise RuntimeError("a step failed")

    monkeypatch.setattr(daemon, "_teardown", teardown)
    loop, thread = _owned_loop(daemon)
    answer = asyncio.run_coroutine_threadsafe(daemon._shutdown(), loop)
    if fails:
        with pytest.raises(RuntimeError):
            answer.result(timeout=10)
    else:
        answer.result(timeout=10)
    thread.join(10)
    assert steps == [True] and not thread.is_alive()


def test_run_returns_only_once_the_shutdown_is_done():
    import inspect
    body = inspect.getsource(BobDaemon.run)
    assert body.index("_shutdown_event.wait()") < body.index("_shutdown_done.wait()") \
        < body.index("Daemon stopped serving")
