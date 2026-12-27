"""A card that only waits for a test run lends its place
(`docs/context-board.md`, *A card that only waits for a test*).

Reads the shared test line's own files (`tools/suite_lock.py`) and says which
runs stand in it, and whether a session has gone quiet. The daemon decides
(`_waiting_places_refresh`). Blocking; executor only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

from . import session_stats
from .daemon_work_road import _alive

#: No word in the session's transcript, nor in a helper's, for this long.
QUIET_SECONDS = 120.0
#: A place is lent only while at most this many runs wait in the test line. A
#: longer line is the bottleneck, and one more card would only lengthen it.
LINE_MOST = 1
#: Nor while this many cards run on the whole Mac.
LIVE_MOST = 8


def _entry(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def test_line(folder: Path) -> "tuple[int, list[str]]":
    """`(runs waiting, the folders of every run waiting or going)`. A run
    whose program has gone does not count; an old copy's ticket names no
    folder, so it counts in the line and lends nothing."""
    waiting, folders = 0, []
    try:
        names = os.listdir(folder / "heavy-suite.lock.queue")
    except OSError:
        names = []
    for name in names:
        pid = name.rsplit("-", 1)[-1]
        if name.startswith(".") or not pid.isdigit() or not _alive(int(pid)):
            continue
        waiting += 1
        folders.append(_entry(folder / "heavy-suite.lock.queue" / name).get("cwd"))
    for place in ("heavy-suite.lock", "heavy-suite.lock.2"):
        entry = _entry(folder / place)
        pid = entry.get("pid")
        if isinstance(pid, int) and _alive(pid):
            folders.append(entry.get("cwd"))
    return waiting, [f for f in folders if isinstance(f, str) and f]


def runs_in(worktree: str, folders) -> bool:
    """Whether one of the runs belongs to this card's own folder. The case is
    ignored: one folder is spelled two ways on a Mac."""
    top = str(worktree or "").rstrip("/").casefold()
    return bool(top) and any(
        f.casefold() == top or f.casefold().startswith(top + "/")
        for f in folders)


def quiet_for(transcript: str, now: float) -> Optional[float]:
    """Seconds since the session or one of its helpers last wrote a word;
    None when that cannot be read."""
    try:
        newest = os.stat(transcript).st_mtime
        helpers = session_stats._subagents_dir(transcript)
        if helpers is not None and helpers.is_dir():
            for path in helpers.glob("*.jsonl"):
                newest = max(newest, path.stat().st_mtime)
    except (OSError, ValueError):
        return None
    return now - newest
