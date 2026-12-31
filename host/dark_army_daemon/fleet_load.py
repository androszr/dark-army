"""How much of this Mac Dark Army's own processes are using, and the
ceiling that holds the queue while they use too much.

**What is measured.** The process tree of every session Dark Army knows a
pid for (Claude Code, Codex, Grok — each assistant and everything it ran:
`node`, test runners, builds) plus Dark Army's own process tree (the daemon,
the menu bar and the panel). CPU is the busy share of the *whole machine*
(every core) those processes used since the previous reading, from the
`cpu_times()` delta per process; memory is their summed resident size over
the Mac's physical memory. Resident size counts shared pages once per
process, so the memory figure errs high, which is the safe direction for a
ceiling. The per-owner rows the dashboard draws (`owner_rows`) count each
process fairly instead (`process_memory.fair_memory`); the ceiling does not.

**What the ceiling does.** macOS has no per-group CPU or memory cap to
apply, and stopping a running assistant mid-turn would lose work, so the
ceiling is an *admission* gate: while the reading is at or above it, no
further card starts — a press queues the card with the reason in words and
the drain waits — **as long as at least one card is already running**. The
first card always goes, so a ceiling set below what the person's own
sessions use can never wedge the board. After any queued start, the drain
also waits for a fresh reading (`SETTLE_SECONDS`), so a burst of starts
cannot all slip under a reading taken before any of them began.

Read on the snapshot executor, beside `machine_vitals`, at most once per
`machine_vitals.VITALS_INTERVAL`. Nothing here raises: a failed read is
`None` and an unknown reading holds nothing. `psutil` is a module global so
a test can stand in.
"""

from __future__ import annotations

import os
import time
from typing import Callable, Iterable, Mapping, Optional

from .process_memory import fair_memory

try:  # psutil is in requirements.txt; a missing wheel only disables the gate.
    import psutil

    from . import process_table
except Exception:  # pragma: no cover - the bundle always freezes it
    psutil = None

#: The stored default, percent of the machine. 0 means the gate is off.
DEFAULT_CEILING = 50

#: The settable range, in percent; 0 (off) is the one value below it.
CEILING_MIN = 10
CEILING_MAX = 95

#: After the drain starts a queued card, how long it waits before it may
#: start another one under a ceiling: long enough for the next reading
#: (`VITALS_INTERVAL`, 15 s) to include the new assistant's load.
SETTLE_SECONDS = 35.0


def clamp_ceiling(value) -> int:
    """One integer: 0 (off) or a percent in `CEILING_MIN..CEILING_MAX`.

    A non-integer reads as the default; a negative reads as off.
    """
    if isinstance(value, bool):
        return DEFAULT_CEILING
    try:
        want = int(value)
    except (TypeError, ValueError):
        return DEFAULT_CEILING
    if want <= 0:
        return 0
    return max(CEILING_MIN, min(CEILING_MAX, want))


def tree_pids(roots: Iterable[int], parent_of: Mapping[int, int]) -> set:
    """Every pid in `parent_of` that is one of `roots` or descends from one.

    Pure. `parent_of` is `{pid: ppid}` for the whole machine, read once, so
    the walk is one pass over it rather than one process scan per root.
    """
    roots = {int(p) for p in roots if p}
    children: dict = {}
    for pid, ppid in parent_of.items():
        children.setdefault(ppid, []).append(pid)
    seen: set = set()
    stack = [p for p in roots if p in parent_of]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(children.get(pid, ()))
    return seen


class FleetLoad:
    """The running reading. One instance per daemon; executor-only.

    `read(roots)` returns `{"cpu_pct": int | None, "ram_pct": int | None,
    "processes": int}`. The first reading's CPU is `None` (there is no
    previous sample to take a delta from), never a false 0.
    """

    def __init__(self, footprint: Optional[Callable] = None) -> None:
        #: Reads one pid's footprint; `None` is this Mac's own.
        self._footprint = footprint
        #: pid -> (create_time, cpu seconds) at the previous reading.
        self._last: dict = {}
        self._last_wall: Optional[float] = None
        self.reading: dict = {"cpu_pct": None, "ram_pct": None,
                              "processes": 0}
        #: The same reading split by owner (`owner_rows`): one row per
        #: session whose tree holds a live process, plus Dark Army's own.
        self.owners: list = []

    def export(self) -> dict:
        """The previous sample, for `dashboard_memory`."""
        return {"wall": self._last_wall, "owners": list(self.owners),
                "pids": [[pid, created, total] for pid, (created, total)
                         in dict(self._last).items()]}

    def resume(self, data, now: float) -> None:
        """Measure the next reading against an earlier daemon's sample. A pid
        counts only with the same creation time (`read`), so a reused one is
        never mistaken for the process that was sampled. `reading` stays
        unknown: the load ceiling waits for a fresh one."""
        try:
            wall = float(data["wall"])
            last = {int(pid): (float(created), float(total))
                    for pid, created, total in data["pids"]}
            owners = [dict(row) for row in data["owners"]]
        except (KeyError, TypeError, ValueError):
            return
        if wall > now:
            return
        self._last, self._last_wall, self.owners = last, wall, owners

    def read(self, roots, own_pids: Iterable[int] = ()) -> dict:
        """`roots` is the session pids — a plain iterable, or a mapping
        `{session_id: pid}`, which also fills `owners` per session.
        `own_pids` are further processes of Dark Army's own that are not in
        its tree (a terminal's carrier, whose parent is launchd)."""
        if psutil is None:
            return self.reading
        try:
            parent_of = {pid: row.ppid
                         for pid, row in process_table.rows().items()}
        except Exception:
            return self.reading
        named = dict(roots) if isinstance(roots, Mapping) else {}
        root_pids = set(named.values()) if named else set(roots)
        own = {os.getpid(), *own_pids}
        pids = tree_pids(root_pids | own, parent_of)
        # Each pid's owner: every session's tree first, in a stable order
        # with the first claim kept — a hosted session may sit under Dark
        # Army's own tree, and is still its own row — then whatever is left
        # of Dark Army's tree.
        owner_of: dict = {}
        for sid in sorted(named):
            for pid in tree_pids({named[sid]}, parent_of):
                owner_of.setdefault(pid, sid)
        for pid in tree_pids(own, parent_of):
            owner_of.setdefault(pid, OWN_ROW)
        now = time.time()
        sample: dict = {}
        rss_of: dict = {}
        rss = 0
        for pid in pids:
            try:
                proc = psutil.Process(pid)
                with proc.oneshot():
                    times = proc.cpu_times()
                    created = proc.create_time()
                    one = int(proc.memory_info().rss)
                rss += one
                rss_of[pid] = one
                sample[pid] = (created, float(times.user) + float(times.system))
            except Exception:
                continue  # gone, or not ours to read: it simply drops out
        cpu_pct = None
        busy_of: dict = {}
        cores = max(1, int(psutil.cpu_count() or 1))
        span = None
        if self._last_wall is not None and now > self._last_wall:
            span = (now - self._last_wall) * cores
            busy = 0.0
            for pid, (created, total) in sample.items():
                before = self._last.get(pid)
                if before is not None and before[0] == created:
                    used = max(0.0, total - before[1])
                elif created >= self._last_wall:
                    used = total  # born since the last reading: all of it is new
                else:
                    used = 0.0
                busy += used
                busy_of[pid] = used
            cpu_pct = int(round(100.0 * busy / span))
            cpu_pct = max(0, min(100, cpu_pct))
        try:
            total_mem = int(psutil.virtual_memory().total)
        except Exception:
            total_mem = 0
        self.owners = (owner_rows(owner_of,
                                  fair_memory(rss_of, self._footprint),
                                  busy_of, span, cores)
                       if named else [])
        ram_pct = None
        if total_mem > 0:
            ram_pct = max(0, min(100, int(round(100.0 * rss / total_mem))))
        self._last = sample
        self._last_wall = now
        self.reading = {"cpu_pct": cpu_pct, "ram_pct": ram_pct,
                        "processes": len(sample)}
        return self.reading


#: The owner key of Dark Army's own process tree in `owners`.
OWN_ROW = ""

#: Memory is stated to this many megabytes, CPU to a tenth of a percent
#: of the whole machine, so a still fleet re-sends an equal section.
RAM_STEP_MB = 10

#: How many owner rows the `vitals` section carries.
TOP_ROWS = 12


def owner_rows(owner_of: Mapping, mem_of: Mapping, busy_of: Mapping,
               span: Optional[float], cores: int = 1) -> list:
    """Per owner: `{"session_id", "cpu_pct", "cpu_core_pct", "ram_mb",
    "processes"}`, heaviest first. Pure.

    `cpu_pct` is the owner's share of the whole machine (every core), one
    decimal, `None` before a delta exists (never a false 0). `cpu_core_pct`
    is the same busy time as a percent of *one* core — Activity Monitor's
    and `ps`'s convention, above 100 for a session using several cores —
    because a whole-machine share rounds an ordinary assistant (a few
    percent of one core) to 0.0 on a many-core Mac. `ram_mb` its
    summed `mem_of` bytes, rounded to `RAM_STEP_MB`. Dark Army's own tree is
    the row whose `session_id` is `OWN_ROW`. Only pids actually read count.
    """
    acc: dict = {}
    for pid, mem in mem_of.items():
        owner = owner_of.get(pid)
        if owner is None:
            continue
        row = acc.setdefault(owner, [0.0, 0, 0])
        row[0] += float(busy_of.get(pid, 0.0))
        row[1] += int(mem)
        row[2] += 1
    out = []
    for owner, (busy, mem, count) in acc.items():
        cpu = core = None
        if span:
            cpu = max(0.0, min(100.0, round(100.0 * busy / span, 1)))
            n = max(1, int(cores))
            core = max(0.0, min(100.0 * n,
                                round(100.0 * busy * n / span, 1)))
        mb = int(round(mem / (1024 * 1024) / RAM_STEP_MB)) * RAM_STEP_MB
        out.append({"session_id": owner, "cpu_pct": cpu,
                    "cpu_core_pct": core, "ram_mb": mb,
                    "processes": count})
    out.sort(key=lambda r: (-(r["cpu_pct"] or 0.0), -r["ram_mb"],
                            r["session_id"]))
    return out


def over_ceiling(reading: Optional[Mapping], ceiling: int) -> bool:
    """Whether this reading is at or above the ceiling. Pure.

    Off (0) and an unknown reading never hold.
    """
    if not ceiling or not reading:
        return False
    for key in ("cpu_pct", "ram_pct"):
        value = reading.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) \
                and value >= ceiling:
            return True
    return False


def load_reason(reading: Optional[Mapping], ceiling: int,
                autostart: bool) -> str:
    """What a card held by the ceiling says, in one sentence."""
    head = ("Queued — Dark Army will start it" if autostart
            else "Queued — press Start")
    parts = []
    reading = reading or {}
    cpu = reading.get("cpu_pct")
    ram = reading.get("ram_pct")
    if isinstance(cpu, int) and cpu >= ceiling:
        parts.append(f"{cpu}% of the processor")
    if isinstance(ram, int) and ram >= ceiling:
        parts.append(f"{ram}% of the memory")
    using = " and ".join(parts) or "too much of this Mac"
    tail = (f"once Dark Army's agents use less than {ceiling}% of this Mac "
            f"(now {using})")
    return f"{head} {tail}"
