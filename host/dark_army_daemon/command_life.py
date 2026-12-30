"""Whether a background command a turn was held for is still working.

`background_watch.PARK_MAX_SECONDS` stops believing a launch after ninety
minutes, because an output file with no exit line cannot tell a long build
from a hung or a dead one. This can: the command's shell is a direct child of
the session's own process, started when the call was made, and a command at
work uses CPU somewhere in that shell's tree. A run queued for the test line
(`suite_line`) uses none and counts all the same.

Sampled, because nothing is pushed: a command that stands still sends no
event. `sample` runs off the loop with one process table a pass; `state` and
`moving` only read the memo. **Unproven calls the person**: no pid, no table,
no shell or two that fit, or a reading gone old all say "not moving".
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Iterable, Optional

from . import suite_line

#: How often the daemon samples.
SAMPLE_SECONDS = 60
#: The tree has to have used `MIN_CPU_SECONDS` within this long.
WINDOW_SECONDS = 5 * 60
MIN_CPU_SECONDS = 1.0
#: How far a shell's start may lie outside the call and its launch record.
CALL_SLACK_SECONDS = 2.0
#: The same when the call's own time is unknown: before the launch record.
UNKNOWN_CALL_SLACK_SECONDS = 10.0
#: A reading older than this proves nothing.
FRESH_SECONDS = 3 * SAMPLE_SECONDS

MOVING = "moving"
STUCK = "stuck"
GONE = "gone"
UNPROVEN = "unproven"


def process_table() -> dict:
    """`{pid: (ppid, start, None)}` of every process but the ended ones not
    yet collected. CPU is asked per process, for a command's own tree only
    (`cpu_seconds`)."""
    from . import process_table as running

    return {pid: (row.ppid, row.started, None)
            for pid, row in running.rows().items()
            if row.started and not row.zombie}


def cpu_seconds(pid: int) -> float:
    """The CPU seconds `pid` has used; raises when it cannot be read."""
    import psutil

    times = psutil.Process(pid).cpu_times()
    return times.user + times.system


def find_shell(table: dict, session_pid: int, call_at: Optional[float],
               launch_at: float) -> "Optional[tuple]":
    """`(pid, create_time)` of the one child of `session_pid` started for this
    command, or None when none or more than one fits."""
    earliest = (call_at - CALL_SLACK_SECONDS if call_at is not None
                else launch_at - UNKNOWN_CALL_SLACK_SECONDS)
    latest = launch_at + CALL_SLACK_SECONDS
    found = [(pid, born) for pid, (ppid, born, _cpu) in table.items()
             if ppid == session_pid and earliest <= born <= latest]
    return found[0] if len(found) == 1 else None


def tree(table: dict, root: int) -> list:
    """`root` and every process under it."""
    children: dict = {}
    for pid, (ppid, _born, _cpu) in table.items():
        children.setdefault(ppid, []).append(pid)
    out, seen, todo = [], set(), [root]
    while todo:
        pid = todo.pop()
        if pid in seen or pid not in table:
            continue
        seen.add(pid)
        out.append(pid)
        todo.extend(children.get(pid, ()))
    return out


class _Moving:
    """`moving(task_id)` for one session; `wide` says a command older than the
    ordinary ceiling is working, so the transcript has to be read further."""

    def __init__(self, life: "ProofOfLife", sid: str) -> None:
        self._life = life
        self._sid = sid

    def __call__(self, task_id: str) -> bool:
        return self._life.state(self._sid, task_id) == MOVING

    @property
    def wide(self) -> bool:
        return self._life.old_and_moving(self._sid)


class ProofOfLife:
    def __init__(self, table: Callable[[], dict] = process_table,
                 clock: Callable[[], float] = time.time,
                 in_line: Callable = suite_line.in_line,
                 cpu: Callable[[int], float] = cpu_seconds) -> None:
        self._table = table
        self._cpu = cpu
        self._clock = clock
        self._in_line = in_line
        self._lock = threading.Lock()
        #: `{(sid, task_id): row}`
        self._rows: dict = {}

    def sample(self, commands: Iterable[tuple]) -> None:
        """One look at `(sid, task_id, session pid, call time, launch time)`
        each, over one process table. Never on the loop."""
        commands = list(commands)
        if not commands:
            return
        try:
            table = self._table()
        except Exception:  # an unreadable table proves nothing
            table = None
        now = self._clock()
        for sid, task_id, pid, call_at, launch_at in commands:
            key = (sid, task_id)
            with self._lock:
                row = dict(self._rows.get(key) or {})
            row.update(at=now, launch_at=launch_at)
            row["state"] = self._read(row, table, pid, call_at, launch_at,
                                      now)
            with self._lock:
                self._rows[key] = row

    def _read(self, row: dict, table, pid, call_at, launch_at, now) -> str:
        if table is None or not pid:
            return UNPROVEN
        shell = row.get("shell")
        if shell is None:
            shell = find_shell(table, pid, call_at, launch_at)
            if shell is None:
                return UNPROVEN
            row.update(shell=shell, first=now, cpu={}, used=[])
        elif shell[0] not in table or table[shell[0]][1] != shell[1]:
            return GONE
        cpu = self._tree_cpu(table, shell[0])
        before = row["cpu"]
        # The rise since the last look, plus the whole use of a new process.
        rise = sum(max(0.0, used - before.get(who, 0.0))
                   for who, used in cpu.items()) if before else 0.0
        row["cpu"] = cpu
        row["used"] = [(at, used) for at, used in row["used"]
                       if now - at < WINDOW_SECONDS] + [(now, rise)]
        if (now - row["first"] < WINDOW_SECONDS
                or sum(used for _at, used in row["used"]) >= MIN_CPU_SECONDS):
            return MOVING
        try:
            queued = bool(self._in_line(pid))
        except Exception:
            queued = False
        return MOVING if queued else STUCK

    def _tree_cpu(self, table: dict, root: int) -> dict:
        """`{(pid, start): cpu seconds}` of the shell's tree. A table without
        CPU numbers has each one asked; an unreadable one is left out."""
        found = {}
        for pid in tree(table, root):
            used = table[pid][2]
            if used is None:
                try:
                    used = self._cpu(pid)
                except Exception:
                    continue
            found[(pid, table[pid][1])] = used
        return found

    def state(self, sid: str, task_id: str) -> str:
        with self._lock:
            row = self._rows.get((sid, task_id))
        if row is None:
            return UNPROVEN
        if row["state"] != GONE and self._clock() - row["at"] > FRESH_SECONDS:
            return UNPROVEN
        return row["state"]

    def moving(self, sid: str) -> _Moving:
        return _Moving(self, sid)

    def old_and_moving(self, sid: str) -> bool:
        from .background_watch import PARK_MAX_SECONDS

        now = self._clock()
        with self._lock:
            rows = [row for (who, _task), row in self._rows.items()
                    if who == sid]
        return any(row["state"] == MOVING and now - row["at"] <= FRESH_SECONDS
                   and time.time() - row["launch_at"] > PARK_MAX_SECONDS
                   for row in rows)

    def keep_only(self, sids: Iterable[str]) -> None:
        keep = set(sids)
        with self._lock:
            for key in [k for k in self._rows if k[0] not in keep]:
                del self._rows[key]
