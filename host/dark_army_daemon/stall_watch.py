"""How late the daemon loop is: Dark Army notices its own freezes.

One task on the daemon loop sleeps `TICK_S` and records how late it woke as
the `cpu_watch` timer `loop.late`. A loop that stands still pushes no event,
so this has to look at the clock itself. From `LONG_S` it also counts
`loop.stood_still`, writes one warning and, at most once an hour and only
for an hour that had one, sends `service_freeze_counted`.

The clock does not run while the Mac sleeps, so a nap is not a freeze.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

from . import cpu_watch

logger = logging.getLogger(__name__)

TICK_S = 0.25
LONG_S = 1.0
REPORT_S = 3600.0


def band(seconds: float) -> str:
    if seconds < 2.0:
        return "1_2s"
    if seconds < 5.0:
        return "2_5s"
    return "5s_plus"


async def watch(track: Callable[..., object],
                clock: Callable[[], float] = time.monotonic,
                sleep: Callable[[float], Awaitable] = asyncio.sleep) -> None:
    """Run until cancelled. A failure in one tick is logged, never raised."""
    freezes, longest, hour = 0, 0.0, clock()
    warned = False
    while True:
        try:
            asked = clock()
            await sleep(TICK_S)
            now = clock()
            late = max(0.0, now - asked - TICK_S)
            cpu_watch.record_time("loop.late", late)
            if late >= LONG_S:
                freezes, longest = freezes + 1, max(longest, late)
                cpu_watch.count("loop.stood_still")
                logger.warning("Dark Army stood still for %.1f s", late)
            if now - hour >= REPORT_S:
                count, worst = freezes, longest
                freezes, longest, hour = 0, 0.0, now
                if count:
                    track("service_freeze_counted",
                          {"count": count, "longest": band(worst)})
        except Exception:  # noqa: BLE001 - an instrument never stops the daemon
            if not warned:
                warned = True
                logger.warning("stall watch failed", exc_info=True)
            await asyncio.sleep(TICK_S)
