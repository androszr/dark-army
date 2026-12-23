"""What is using this Mac, process by process: the dashboard's *processes*
box (`GET /api/processes`, a loopback-only read).

`fleet_load` measures Dark Army's own share for the load ceiling and stops at
one figure per session. This module answers the person's question behind it:
*what is eating the processor, the memory and the graphics chip right now* —
inside Dark Army (each session's process tree, process by process, and Dark
Army's own daemon, menu bar, panel and pty broker) and outside it (every other
app, its helper processes folded under the app that owns them).

**Where the figures come from.** `ps` sees every process on the Mac,
including root's that `psutil` is refused, so one `ps -axo
pid=,ppid=,rss=,time=,comm=` gives the tree, the resident memory and the
cumulative processor time of each. The processor figure is the delta of that
time between two readings over the wall time between them, as a percent of
**one core** (Activity Monitor's convention: a process using two cores reads
200%). The graphics figure is the same delta over the GPU time each client
has submitted, from `ioreg -c AGXDeviceUserClient` (`AppUsage` →
`accumulatedGPUTime`, nanoseconds; Apple silicon only — an Intel Mac reads
none and says so). A process's memory is the smaller of its resident size and
its physical footprint (`process_memory.py`). The two sides of the memory
meter are not both sums: Dark Army's share is measured, held at what the Mac
says is used, and the other part is the rest of the used figure (other apps
and macOS), unknown when the used figure is. A row can still count a shared
page again, so app rows may add up to more than that part.

**Cost.** Read only when asked, on the executor, at most once per
`MIN_INTERVAL` (a second asker gets the memo). A first reading, or one after
a long gap, takes a baseline and waits `BASELINE_WAIT` seconds for the delta,
so the first answer is a real measurement, never a false 0.

Nothing here raises: a failed `ps` is `{"available": False}`. The parsers and
`compose` are pure, so a test hands them text.
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from typing import Callable, Iterable, Mapping, Optional

from .process_memory import fair_memory

PS_ARGV = ("/bin/ps", "-axo", "pid=,ppid=,rss=,time=,comm=")
IOREG_ARGV = ("/usr/sbin/ioreg", "-r", "-d", "1", "-c", "AGXDeviceUserClient")
RUN_TIMEOUT_SECONDS = 4.0

#: A reading younger than this is served from the memo.
MIN_INTERVAL = 2.0
#: A previous sample older than this is too stale to measure against.
STALE_SECONDS = 60.0
#: The first reading's wait between the baseline and the measurement.
BASELINE_WAIT = 1.0

#: How many outside apps the reply carries: the union of the heaviest by
#: each of the three figures, so a memory hog with no processor use is kept.
TOP_APPS = 30
#: Processes listed under each group, heaviest first.
TOP_PROCESSES = 12

#: The owner key of Dark Army's own processes.
OWN_KEY = ""

_CREATOR_RE = re.compile(r'"IOUserClientCreator"\s*=\s*"pid\s+(\d+)')
_GPU_TIME_RE = re.compile(r'"accumulatedGPUTime"\s*=\s*(\d+)')


def parse_cpu_time(text: str) -> Optional[float]:
    """`ps`'s `time` column — `[dd-][hh:]mm:ss[.cc]` — in seconds."""
    text = (text or "").strip()
    if not text:
        return None
    days = 0
    if "-" in text:
        head, text = text.split("-", 1)
        try:
            days = int(head)
        except ValueError:
            return None
    parts = text.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    total = 0.0
    for n in nums:
        total = total * 60.0 + n
    return days * 86400.0 + total


def parse_ps(text: str) -> dict:
    """`{pid: (ppid, rss_kb, cpu_seconds, path)}` from `PS_ARGV`'s output."""
    out: dict = {}
    for line in (text or "").splitlines():
        bits = line.split(None, 4)
        if len(bits) < 5:
            continue
        try:
            pid, ppid, rss = int(bits[0]), int(bits[1]), int(bits[2])
        except ValueError:
            continue
        cpu = parse_cpu_time(bits[3])
        if cpu is None:
            continue
        out[pid] = (ppid, rss, cpu, bits[4].strip())
    return out


def parse_gpu(text: str) -> dict:
    """`{pid: accumulated GPU nanoseconds}`, every client of a pid summed."""
    out: dict = {}
    for block in (text or "").split("+-o"):
        creator = _CREATOR_RE.search(block)
        if creator is None:
            continue
        total = sum(int(v) for v in _GPU_TIME_RE.findall(block))
        pid = int(creator.group(1))
        out[pid] = out.get(pid, 0) + total
    return out


def process_name(path: str) -> str:
    """The name a person reads: the executable's file name."""
    path = (path or "").rstrip("/")
    return os.path.basename(path) or path or "?"


def app_of(path: str) -> tuple:
    """`(app name, bundle path)` for the outermost `.app` the executable
    sits in — every Chrome helper is "Google Chrome" — or `(file name, "")`
    for a bare executable."""
    parts = (path or "").split("/")
    for i, part in enumerate(parts):
        if part.endswith(".app") and len(part) > 4:
            return part[:-4], "/".join(parts[: i + 1])
    return process_name(path), ""


def owners(procs: Mapping, roots: Mapping, own_pids: Iterable[int]) -> dict:
    """`{pid: owner}` for every pid inside a session's tree (owner = the
    session id) or Dark Army's own (owner = `OWN_KEY`). A pid in neither is
    absent. The nearest root up the parent chain wins, so a hosted session
    under Dark Army's broker is still its own row. Pure."""
    root_of: dict = {}
    for sid, pid in sorted(roots.items()):
        root_of.setdefault(int(pid), sid)
    for pid in own_pids:
        root_of.setdefault(int(pid), OWN_KEY)
    memo: dict = {}
    for pid in procs:
        chain = []
        cur = pid
        found = None
        seen = set()
        while cur and cur not in seen:
            if cur in memo:
                found = memo[cur]
                break
            seen.add(cur)
            chain.append(cur)
            if cur in root_of:
                found = root_of[cur]
                break
            entry = procs.get(cur)
            if entry is None:
                break
            cur = entry[0]
        for c in chain:
            memo[c] = found
    return {pid: o for pid, o in memo.items() if o is not None and pid in procs}


def _round1(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(value, 1)


def compose(now_procs: Mapping, before: Mapping, span: float,
            gpu_now: Mapping, gpu_before: Mapping, gpu_ok: bool,
            roots: Mapping, own_pids: Iterable[int], cores: int,
            mem_total_mb: Optional[int], mem_used_mb: Optional[int],
            at: float, mem_of: Optional[Mapping] = None) -> dict:
    """The reply, from two `parse_ps` samples `span` seconds apart. Pure.

    A pid counts against its previous sample only with the same path and a
    time that did not go backwards (a reused pid starts over); a pid born
    since counts all of its time. `mem_of` is each pid's memory in bytes; a
    pid absent from it counts its resident size.
    """
    own_pids = set(own_pids)
    owner_of = owners(now_procs, roots, own_pids)
    span = max(1e-6, float(span))
    span_ns = span * 1e9
    mem_of = mem_of or {}
    rows = []
    for pid, (ppid, rss_kb, cpu_s, path) in now_procs.items():
        prev = before.get(pid)
        if prev is not None and prev[3] == path and cpu_s >= prev[2]:
            used = cpu_s - prev[2]
        elif prev is None and before:
            used = cpu_s
        else:
            used = 0.0
        cpu = max(0.0, min(100.0 * cores, 100.0 * used / span))
        gpu = None
        if gpu_ok:
            g_now = gpu_now.get(pid)
            g_prev = gpu_before.get(pid)
            if g_now is not None:
                delta = g_now - g_prev if g_prev is not None and g_now >= g_prev \
                    else (g_now if g_prev is None and gpu_before else 0)
                gpu = max(0.0, min(100.0, 100.0 * delta / span_ns))
            else:
                gpu = 0.0
        own = owner_of.get(pid)
        if own is None and "/Dark Army.app/" in path:
            own = OWN_KEY  # the pty broker and anything else of the app's
        rows.append({"pid": pid, "path": path, "name": process_name(path),
                     "cpu": cpu,
                     "ram_mb": mem_of.get(pid, rss_kb * 1024) / (1024.0 * 1024.0),
                     "gpu": gpu,
                     "owner": own})

    groups: dict = {}
    for row in rows:
        if row["owner"] is not None:
            kind = "dark_army" if row["owner"] == OWN_KEY else "session"
            key = (kind, row["owner"])
            name, bundle = ("Dark Army", "") if kind == "dark_army" \
                else ("", "")
        else:
            name, bundle = app_of(row["path"])
            kind = "app"
            key = (kind, name)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"kind": kind, "key": key[1], "name": name,
                               "bundle": bundle, "cpu": 0.0, "ram_mb": 0.0,
                               "gpu": 0.0 if gpu_ok else None, "count": 0,
                               "processes": []}
        g["cpu"] += row["cpu"]
        g["ram_mb"] += row["ram_mb"]
        if gpu_ok:
            g["gpu"] += row["gpu"] or 0.0
        g["count"] += 1
        g["processes"].append(row)

    def finish(g: dict) -> dict:
        procs = sorted(g["processes"],
                       key=lambda r: (-r["cpu"], -r["ram_mb"], r["pid"]))
        return {
            "kind": g["kind"], "key": g["key"], "name": g["name"],
            "bundle": g["bundle"], "cpu": _round1(g["cpu"]),
            "ram_mb": int(round(g["ram_mb"])),
            "gpu": _round1(min(100.0, g["gpu"])) if g["gpu"] is not None else None,
            "count": g["count"],
            "processes": [{"pid": r["pid"], "name": r["name"],
                           "cpu": _round1(r["cpu"]),
                           "ram_mb": int(round(r["ram_mb"])),
                           "gpu": _round1(r["gpu"])}
                          for r in procs[:TOP_PROCESSES]],
        }

    inside = [finish(g) for g in groups.values() if g["kind"] != "app"]
    apps = [g for g in groups.values() if g["kind"] == "app"]
    keep: set = set()
    for metric in ("cpu", "ram_mb", "gpu"):
        ranked = sorted(apps, key=lambda g: -(g[metric] or 0.0))
        keep.update(id(g) for g in ranked[:TOP_APPS])
    outside = [finish(g) for g in apps if id(g) in keep]

    def total(items: list, metric: str) -> Optional[float]:
        if metric == "gpu" and not gpu_ok:
            return None
        return sum(g[metric] or 0.0 for g in items)

    every_inside = [g for g in groups.values() if g["kind"] != "app"]
    sum_cpu = total(rows, "cpu") or 0.0
    inside_mb = int(round(total(every_inside, "ram_mb") or 0))
    outside_mb = None
    if mem_used_mb is not None:
        inside_mb = min(inside_mb, mem_used_mb)
        outside_mb = mem_used_mb - inside_mb
    return {
        "available": True,
        "at": round(at, 3),
        "span_s": round(span, 2),
        "cores": int(cores),
        "gpu_available": bool(gpu_ok),
        "mem_total_mb": mem_total_mb,
        "mem_used_mb": mem_used_mb,
        "processes": len(rows),
        "machine_cpu_pct": _round1(min(100.0, sum_cpu / max(1, cores))),
        "dark_army": {"cpu": _round1(total(every_inside, "cpu")),
                      "ram_mb": inside_mb,
                      "gpu": _round1(total(every_inside, "gpu"))},
        "outside": {"cpu": _round1(total(apps, "cpu")),
                    "ram_mb": outside_mb,
                    "gpu": _round1(total(apps, "gpu"))},
        "groups": inside + outside,
    }


def unavailable() -> dict:
    return {"available": False, "groups": []}


def _run(argv) -> Optional[str]:
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True,
                              timeout=RUN_TIMEOUT_SECONDS, check=False)
    except Exception:
        return None
    if done.returncode != 0:
        return None
    return done.stdout


class ProcessCensus:
    """The previous sample and the memo. Executor-only."""

    def __init__(self, run: Optional[Callable] = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep,
                 footprint: Optional[Callable] = None) -> None:
        self._run = run or _run
        self._footprint = footprint
        self._clock = clock
        self._sleep = sleep
        self._before: dict = {}
        self._gpu_before: dict = {}
        self._wall: Optional[float] = None
        self._memo: Optional[dict] = None
        # Two askers at once (the panel and a curl) share one reading.
        self._lock = threading.Lock()

    def _sample(self) -> tuple:
        procs = parse_ps(self._run(PS_ARGV) or "")
        gpu_text = self._run(IOREG_ARGV)
        gpu = parse_gpu(gpu_text or "")
        return procs, gpu, bool(gpu)

    def read(self, roots: Mapping, own_pids: Iterable[int]) -> dict:
        with self._lock:
            return self._read(roots, own_pids)

    def _read(self, roots: Mapping, own_pids: Iterable[int]) -> dict:
        now = self._clock()
        if self._memo is not None and self._wall is not None \
                and now - self._wall < MIN_INTERVAL:
            return self._memo
        if self._wall is None or now - self._wall > STALE_SECONDS \
                or not self._before:
            procs, gpu, _ = self._sample()
            if not procs:
                return unavailable()
            self._before, self._gpu_before, self._wall = procs, gpu, self._clock()
            self._sleep(BASELINE_WAIT)
        procs, gpu, gpu_ok = self._sample()
        wall = self._clock()
        if not procs:
            return self._memo or unavailable()
        cores = os.cpu_count() or 1
        mem_total = mem_used = None
        try:
            import psutil
            vm = psutil.virtual_memory()
            mem_total = int(vm.total / (1024 * 1024))
            mem_used = int((vm.total - vm.available) / (1024 * 1024))
        except Exception:
            pass
        span = wall - (self._wall if self._wall is not None else wall)
        reply = compose(procs, self._before, span,
                        gpu, self._gpu_before, gpu_ok, roots, own_pids,
                        cores, mem_total, mem_used, wall,
                        mem_of=fair_memory(
                            {pid: entry[1] * 1024
                             for pid, entry in procs.items()},
                            self._footprint))
        self._before, self._gpu_before, self._wall = procs, gpu, wall
        self._memo = reply
        return reply
