"""What the dashboard has measured, kept across a restart.

Three meters live in the daemon's memory and need a past to say anything:
the hour of machine readings (`machine_vitals.VitalsHistory`), the previous
samples a CPU share is a delta against (`machine_vitals`, `fleet_load`) and
the burn meter (`fleet_figures.BurnMeter`). A rebuild and restart emptied all
three: blank charts, dashes for CPU, no hourly rate for ten minutes.

One JSON file beside `sessions.json` (`paths.DASHBOARD_MEMORY_NAME`, 0600: it
holds session ids), written at most once per `SAVE_INTERVAL` from the
executor and once more at shutdown, read once when the daemon is built.

**Never a made-up figure.** The hour keeps only readings under an hour old,
and the time Dark Army was down stays a gap in the line. The meters are
resumed only when the file is younger than `RESUME_SECONDS`; past that they
start again, as before. Each meter checks its own part, a damaged or missing
file reads as no memory at all, and nothing here raises.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from . import machine_vitals
from .paths import atomic_write_json

logger = logging.getLogger("dark-army.dashboard-memory")

#: How often the file is rewritten while the daemon runs, in seconds.
SAVE_INTERVAL = 60.0

#: How old the file may be for the meters to carry on from it. A rebuild and
#: restart is well inside it; a delta over a longer gap is not a "now".
RESUME_SECONDS = 600.0


def load(path, now: float) -> dict:
    """The stored sections, with `resume` saying whether the meters may carry
    on. `{}` for a missing, damaged or future-dated file."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    saved_at = raw.get("saved_at")
    if isinstance(saved_at, bool) or not isinstance(saved_at, (int, float)):
        return {}
    age = now - saved_at
    if age < 0:
        return {}
    return {**raw, "resume": age <= RESUME_SECONDS}


def save(path, now: float, *, history=None, load_meter=None,
         burn_meter=None) -> bool:
    """Write every meter's state. Executor only (an fsync). False on failure:
    losing this file only costs the past hour."""
    body = {"version": 1, "saved_at": now,
            "cpu_times": machine_vitals.export_cpu_times()}
    if history is not None:
        body["samples"] = history.samples()
    if load_meter is not None:
        body["load"] = load_meter.export()
    if burn_meter is not None:
        body["burn"] = burn_meter.export()
    try:
        atomic_write_json(path, body)
        return True
    except (OSError, TypeError, ValueError):
        logger.debug("dashboard memory not saved", exc_info=True)
        return False
