"""A keeper a test started is not forgotten because macOS will not describe it.

The clean-ups look for a left-over terminal keeper by its command line and
skip a process macOS refuses to describe, which is nearly always somebody
else's. Every keeper those tests start is a direct child of the test process,
and macOS gives the parent without permission: a live child still refused
after `RETRY_SECONDS` therefore fails the clean-up. Nothing here signals.
"""
from __future__ import annotations

import time

import psutil

REFUSED = (psutil.AccessDenied, PermissionError, SystemError)
#: How long a refused child is read again; one on its way out is refused for a
#: moment.
RETRY_SECONDS = 2.0


def _unread(child) -> bool:
    try:
        if child.status() == psutil.STATUS_ZOMBIE:
            return False
        child.cmdline()
    except psutil.NoSuchProcess:
        return False
    except REFUSED:
        return True
    return False


def unread_children() -> list:
    """Pids of this process's live children whose command line is refused."""
    deadline = time.monotonic() + RETRY_SECONDS
    pending = psutil.Process().children()
    while True:
        pending = [child for child in pending if _unread(child)]
        if not pending or time.monotonic() >= deadline:
            return [child.pid for child in pending]
        time.sleep(0.05)


def refuse(monkeypatch, times: dict) -> None:
    """Refuse `cmdline()` for each pid in `times`, that many times, the way
    macOS does."""
    left = dict(times)
    real = psutil.Process.cmdline

    def cmdline(proc):
        if left.get(proc.pid, 0) > 0:
            left[proc.pid] -= 1
            raise SystemError("KERN_PROCARGS2") from PermissionError(proc.pid)
        return real(proc)

    monkeypatch.setattr(psutil.Process, "cmdline", cmdline)
