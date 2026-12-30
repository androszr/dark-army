"""Where Dark Army's CPU goes — measured, once a minute, into a ledger.

A measuring instrument, not a feature: it answers "what is eating the CPU"
with numbers a person (or the next plan) can act on. Four readings, all
taken inside the host process, written as one JSON line per window to
`~/.dark-army/cpu-watch.jsonl` (0600, ≤ `MAX_LINES` lines) and summarised
in one INFO line of the ordinary log (`cpu-watch: …`):

1. **Per thread.** CPU seconds per thread from the kernel itself
   (`task_threads` + `thread_info`, through ctypes), named by the Python
   thread they belong to. The AppKit main thread, the daemon's loop thread
   and each executor pool are told apart.
2. **Hot stacks.** Ten times a second, every thread the kernel reports as
   *running* has its Python stack collapsed and counted. A thread blocked in
   `select` or on a lock is not sampled, so the shares are of real work.
3. **Children and counters.** Every process the host spawns
   (`subprocess.Popen`, which asyncio's subprocesses go through too),
   counted by program and sub-command, with the reaped children's CPU; and
   the named counters and timers other modules report (`count`,
   `record_time`) — the SSE frames and the API routes.
4. **The whole machine.** `ps` once a window; each process's CPU time is
   differenced and grouped as the host, the panel, the pty broker, each
   agent session *with every descendant it started* (a session's pytest
   workers and Xcode builds count against that session), and everything
   else by program name.

Default on. `DARK_ARMY_CPU_WATCH=0` in the environment keeps it off for the
process; a file `~/.dark-army/cpu-watch.off` pauses it live (checked every
window). The watch measures its own cost (`watch_overhead_pct`).

Privacy: the ledger names programs, sub-commands and session titles — never
an argument list or a path — and is in `paths._PRIVATE_FILES`.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import resource
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Callable, Iterable, Optional

logger = logging.getLogger(__name__)

WINDOW_S = 60.0
SAMPLE_HZ = 10.0
MAX_LINES = 1440          # a day of one-minute windows
TOP_STACKS = 15
TOP_GROUPS = 15
TOP_CALLERS = 25
STACK_DEPTH = 10

ENV_SWITCH = "DARK_ARMY_CPU_WATCH"


# --------------------------------------------------------------------------
# Counters and timers — the cheap seam every other module reports through.

class _Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: Counter = Counter()
        self._times: dict[str, list[float]] = {}

    def count(self, name: str, n: int = 1) -> None:
        with self._lock:
            self._counts[name] += n

    def record_time(self, name: str, seconds: float) -> None:
        with self._lock:
            slot = self._times.get(name)
            if slot is None:
                self._times[name] = [1, seconds, seconds]
            else:
                slot[0] += 1
                slot[1] += seconds
                if seconds > slot[2]:
                    slot[2] = seconds

    def drain(self) -> tuple[dict, dict]:
        with self._lock:
            counts, self._counts = dict(self._counts), Counter()
            times, self._times = self._times, {}
        return counts, {
            k: {"n": int(v[0]), "total_ms": round(v[1] * 1000, 1),
                "max_ms": round(v[2] * 1000, 1)}
            for k, v in times.items()}


_REGISTRY = _Registry()


def count(name: str, n: int = 1) -> None:
    """Add `n` to the counter `name` for the current window. Never raises."""
    try:
        _REGISTRY.count(name, n)
    except Exception:  # noqa: BLE001 - a measurement never breaks the caller
        pass


def record_time(name: str, seconds: float) -> None:
    """Add one timing of `seconds` to the timer `name`. Never raises."""
    try:
        _REGISTRY.record_time(name, seconds)
    except Exception:  # noqa: BLE001
        pass


class timed:
    """`with cpu_watch.timed("x"):` — wall time of the block into timer x."""

    __slots__ = ("name", "t0")

    def __init__(self, name: str) -> None:
        self.name = name

    def __enter__(self) -> "timed":
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc) -> None:
        record_time(self.name, time.perf_counter() - self.t0)


def route_key(path: str) -> str:
    """A bounded counter name for an API path: at most three segments, and
    any segment that looks like an id folded to `*`."""
    parts = [p for p in (path or "").split("?")[0].split("/") if p][:3]
    out = []
    for p in parts:
        if len(p) > 24 or re.search(r"\d{3,}|[0-9a-f]{8}-", p):
            out.append("*")
        else:
            out.append(p)
    return "/" + "/".join(out)


# --------------------------------------------------------------------------
# Spawn accounting.

_spawns: Counter = Counter()
_spawn_callers: Counter = Counter()
_spawns_lock = threading.Lock()
_orig_popen_init = None
#: Frames that only forward a spawn — the git helpers every reader goes
#: through — are skipped, so a caller names the code that asked.
_FORWARDERS = frozenset({"_git_blocking", "_run_git", "_git", "_run", "run_git",
                         "_run_git_sync", "git_output", "_git_text", "check_output",
                         "call", "run_as"})
#: The asker handed across an executor hop: `run_in_executor` keeps no stack
#: of the coroutine that awaited it, so `run_as` carries its name over.
_asked = threading.local()


def caller_here(depth: int = 1) -> str:
    """`module:function` of the nearest Dark Army frame above the caller,
    past the forwarders; "?" when none. For an `await` that hops to the
    executor, read on the loop where the awaiting coroutines are still on
    the stack."""
    try:
        frame = sys._getframe(depth + 1)
    except ValueError:
        return "?"
    while frame is not None:
        mod = frame.f_globals.get("__name__", "")
        name = frame.f_code.co_name
        if mod.startswith("dark_army_") and mod != __name__ \
                and name not in _FORWARDERS:
            return f"{mod.rsplit('.', 1)[-1]}:{name}"
        frame = frame.f_back
    return "?"


def run_as(label: str, fn):
    """Run `fn()` with spawns inside it credited to `label`."""
    before = getattr(_asked, "label", None)
    _asked.label = label
    try:
        return fn()
    finally:
        _asked.label = before


def spawn_caller() -> str:
    """`module:function` of the nearest Dark Army frame that asked for this
    spawn, past the shared git helpers; "?" when none is on the stack. A
    module and a function name only — never an argument."""
    found = caller_here(2)
    if found == "?":
        return getattr(_asked, "label", None) or "?"
    return found


#: How far into an argv the label reader looks for the sub-command: a git
#: read's hardening head puts it past index 13.
SPAWN_LABEL_ARGS = 24


def spawn_label(args) -> str:
    """Program and sub-command only — never a path or an argument value."""
    try:
        if isinstance(args, (str, bytes)):
            argv = (args.decode() if isinstance(args, bytes) else args).split()
        else:
            argv = [a.decode() if isinstance(a, bytes) else str(a)
                    for a in list(args)[:SPAWN_LABEL_ARGS]]
    except Exception:  # noqa: BLE001
        return "?"
    if not argv:
        return "?"
    prog = os.path.basename(argv[0])[:24] or "?"
    sub = ""
    skip = False
    for a in argv[1:]:
        if skip:
            skip = False
            continue
        if a in ("-C", "-c", "--git-dir", "--work-tree", "-o", "-p"):
            skip = True
            continue
        if a.startswith("-"):
            continue
        if "/" in a or len(a) > 24 or "=" in a:
            break
        sub = a
        break
    return f"{prog} {sub}".strip()


def _install_spawn_hook() -> None:
    global _orig_popen_init
    if _orig_popen_init is not None:
        return
    orig = subprocess.Popen.__init__

    def init(self, args, *a, **kw):  # noqa: ANN001
        try:
            label = spawn_label(args)
            caller = spawn_caller()
            with _spawns_lock:
                _spawns[label] += 1
                _spawn_callers[f"{label} <- {caller}"] += 1
        except Exception:  # noqa: BLE001
            pass
        return orig(self, args, *a, **kw)

    init._cpu_watch = True  # type: ignore[attr-defined]
    _orig_popen_init = orig
    subprocess.Popen.__init__ = init  # type: ignore[method-assign]


def _remove_spawn_hook() -> None:
    global _orig_popen_init
    if _orig_popen_init is None:
        return
    if getattr(subprocess.Popen.__init__, "_cpu_watch", False):
        subprocess.Popen.__init__ = _orig_popen_init  # type: ignore[method-assign]
    _orig_popen_init = None


def _drain_spawns() -> dict:
    with _spawns_lock:
        out = dict(_spawns)
        _spawns.clear()
    return out


def _drain_spawn_callers() -> dict:
    with _spawns_lock:
        out = dict(_spawn_callers)
        _spawn_callers.clear()
    return out


# --------------------------------------------------------------------------
# Kernel thread readings (macOS Mach, through ctypes).

THREAD_BASIC_INFO = 3
THREAD_BASIC_INFO_COUNT = 10
THREAD_IDENTIFIER_INFO = 4
THREAD_IDENTIFIER_INFO_COUNT = 6
TH_STATE_RUNNING = 1
TH_FLAGS_IDLE = 0x2


class MachThreads:
    """`read()` → {native thread id: (cpu seconds, running?)}, or None when
    the Mach calls are unavailable."""

    def __init__(self) -> None:
        self.ok = False
        try:
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            self._task = ctypes.c_uint32.in_dll(lib, "mach_task_self_").value
            self._task_threads = lib.task_threads
            self._task_threads.argtypes = [
                ctypes.c_uint32, ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32)),
                ctypes.POINTER(ctypes.c_uint32)]
            self._task_threads.restype = ctypes.c_int
            self._thread_info = lib.thread_info
            self._thread_info.argtypes = [
                ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint32)]
            self._thread_info.restype = ctypes.c_int
            self._port_dealloc = lib.mach_port_deallocate
            self._port_dealloc.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
            self._vm_dealloc = lib.vm_deallocate
            self._vm_dealloc.argtypes = [ctypes.c_uint32, ctypes.c_size_t,
                                         ctypes.c_size_t]
            self.ok = True
        except Exception:  # noqa: BLE001
            logger.debug("cpu-watch: mach thread readings unavailable",
                         exc_info=True)

    def read(self) -> Optional[dict[int, tuple[float, bool]]]:
        if not self.ok:
            return None
        arr = ctypes.POINTER(ctypes.c_uint32)()
        n = ctypes.c_uint32(0)
        if self._task_threads(self._task, ctypes.byref(arr), ctypes.byref(n)) != 0:
            return None
        out: dict[int, tuple[float, bool]] = {}
        basic = (ctypes.c_int32 * THREAD_BASIC_INFO_COUNT)()
        ident = (ctypes.c_uint64 * 3)()
        try:
            for i in range(n.value):
                port = arr[i]
                try:
                    cnt = ctypes.c_uint32(THREAD_IDENTIFIER_INFO_COUNT)
                    if self._thread_info(port, THREAD_IDENTIFIER_INFO,
                                         ctypes.cast(ident, ctypes.c_void_p),
                                         ctypes.byref(cnt)) != 0:
                        continue
                    cnt = ctypes.c_uint32(THREAD_BASIC_INFO_COUNT)
                    if self._thread_info(port, THREAD_BASIC_INFO,
                                         ctypes.cast(basic, ctypes.c_void_p),
                                         ctypes.byref(cnt)) != 0:
                        continue
                    cpu = (basic[0] + basic[1] / 1e6 + basic[2] + basic[3] / 1e6)
                    running = (basic[6] == TH_STATE_RUNNING
                               and not basic[7] & TH_FLAGS_IDLE)
                    out[int(ident[0])] = (cpu, running)
                finally:
                    self._port_dealloc(self._task, port)
        finally:
            self._vm_dealloc(self._task, ctypes.cast(arr, ctypes.c_void_p).value or 0,
                             n.value * ctypes.sizeof(ctypes.c_uint32))
        return out


def thread_label(name: str) -> str:
    """`ThreadPoolExecutor-3_7` → `ThreadPoolExecutor-3`;
    `Thread-5 (_serve_daemon)` → `_serve_daemon`."""
    m = re.match(r"Thread-\d+ \((.+)\)$", name)
    if m:
        return m.group(1)
    return re.sub(r"_\d+$", "", name)


def collapse(frame, depth: int = STACK_DEPTH) -> str:
    parts: list[str] = []
    while frame is not None and len(parts) < depth:
        code = frame.f_code
        parts.append(f"{Path(code.co_filename).stem}:{code.co_name}")
        frame = frame.f_back
    return ";".join(reversed(parts))


# --------------------------------------------------------------------------
# Machine-wide tally from `ps`.

def parse_cputime(text: str) -> float:
    """`ps` TIME: `M:SS.ss`, `H:MM:SS.ss` or `D-HH:MM:SS`."""
    text = text.strip()
    days = 0
    if "-" in text:
        d, text = text.split("-", 1)
        days = int(d)
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return days * 86400 + total


def read_ps() -> list[tuple[int, int, float, str]]:
    # Bytes, decoded here: the app's embedded interpreter does not coerce
    # the C locale to UTF-8, and one non-ASCII command line would otherwise
    # sink the whole tally.
    raw = subprocess.run(["/bin/ps", "-Ao", "pid=,ppid=,time=,command="],
                         capture_output=True, timeout=10).stdout
    out = raw.decode("utf-8", errors="replace")
    rows = []
    for line in out.splitlines():
        bits = line.split(None, 3)
        if len(bits) < 4:
            continue
        try:
            rows.append((int(bits[0]), int(bits[1]),
                         parse_cputime(bits[2]), bits[3][:300]))
        except ValueError:
            continue
    return rows


def program_name(command: str) -> str:
    """The program's name only: `.app` bundles by bundle name, a Python
    interpreter by the module it runs when it says (`-m x`), else basename."""
    m = re.search(r"/([^/]+)\.app/Contents/MacOS/", command)
    if m and m.group(1) != "Python":
        name = m.group(1)
        inner = re.findall(r"/([^/]+)\.app/", command.split(" -")[0])
        if inner:
            name = inner[-1]
        return name[:40]
    first = command.split(" ")[0]
    base = os.path.basename(first)
    if m and m.group(1) == "Python":
        base = "python"
    if base.lower().startswith("python"):
        m = re.search(r" -m ([\w.]+)", command)
        if m:
            return f"python -m {m.group(1)}"[:40]
        m = re.search(r" ([^ ]+\.py)\b", command)
        if m:
            return f"python {os.path.basename(m.group(1))}"[:40]
        if " -c " in command:
            return "python -c (worker)"
    return base[:40] or "?"


def group_machine(rows: list[tuple[int, int, float, str]],
                  deltas: dict[int, float], self_pid: int,
                  labels: dict[int, str]) -> list[dict]:
    """CPU seconds per group (see the module docstring), heaviest first,
    each with its heaviest programs."""
    parent = {pid: ppid for pid, ppid, _, _ in rows}
    command = {pid: cmd for pid, _, _, cmd in rows}
    broker = next((pid for pid, _, _, cmd in rows
                   if "pty_broker" in cmd and "dark_army" in cmd), None)
    # One per terminal from a newer keeper, each the parent of its agent.
    carriers = {pid for pid, _, _, cmd in rows
                if "-m dark_army_daemon.terminal_carrier" in cmd}

    def group_of(pid: int) -> str:
        cmd = command.get(pid, "")
        if pid == self_pid:
            return "dark-army: host (menu bar + daemon)"
        if pid == broker or pid in carriers:
            return "dark-army: pty broker"
        if "Dark Army.app" in cmd and "--hidden" in cmd:
            return "dark-army: panel"
        # Walk up: a session under the broker, or a child of the host.
        seen = 0
        cur = pid
        while cur and seen < 64:
            up = parent.get(cur)
            if up is None or up <= 1:
                break
            if up == broker or up in carriers:
                label = labels.get(cur) or program_name(command.get(cur, ""))
                return f"session: {label}"
            if up == self_pid:
                if "--hidden" in command.get(cur, ""):
                    return "dark-army: panel"
                return "dark-army: host children"
            if cur in labels and cur != pid:
                return f"session: {labels[cur]}"
            cur = up
            seen += 1
        if pid in labels:
            return f"session: {labels[pid]}"
        return f"other: {program_name(cmd)}"

    groups: dict[str, float] = defaultdict(float)
    programs: dict[str, Counter] = defaultdict(Counter)
    for pid, secs in deltas.items():
        if secs <= 0:
            continue
        g = group_of(pid)
        groups[g] += secs
        programs[g][program_name(command.get(pid, ""))] += secs
    ordered = sorted(groups.items(), key=lambda kv: -kv[1])
    return [{"group": g, "cpu_s": round(s, 2),
             "programs": [[p, round(v, 2)]
                          for p, v in programs[g].most_common(4)]}
            for g, s in ordered]


# --------------------------------------------------------------------------
# The watch.

class CpuWatch:
    def __init__(self, path: Path, *, window_s: float = WINDOW_S,
                 sample_hz: float = SAMPLE_HZ,
                 labeller: Optional[Callable[[], dict[int, str]]] = None,
                 ps: Callable[[], list] = read_ps,
                 pause_flag: Optional[Path] = None) -> None:
        self._path = Path(path)
        self._window_s = window_s
        self._period = 1.0 / sample_hz
        self._labeller = labeller
        self._ps = ps
        self._pause_flag = pause_flag
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._mach = MachThreads()
        self._prev_ps: dict[int, float] = {}
        self._self_pid = os.getpid()

    # -- lifecycle ---------------------------------------------------------

    @staticmethod
    def enabled() -> bool:
        return os.environ.get(ENV_SWITCH, "1").strip().lower() not in (
            "0", "off", "false", "no")

    def start(self) -> None:
        if self._thread is not None:
            return
        _install_spawn_hook()
        self._thread = threading.Thread(target=self._run, name="cpu-watch",
                                        daemon=True)
        self._thread.start()
        logger.info("cpu-watch: measuring every %.0fs into %s",
                    self._window_s, self._path)

    def stop(self) -> None:
        self._stop.set()
        _remove_spawn_hook()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)

    # -- the loop ----------------------------------------------------------

    def _paused(self) -> bool:
        return self._pause_flag is not None and self._pause_flag.exists()

    def _run(self) -> None:
        try:
            self._prime()
            while not self._stop.is_set():
                if self._paused():
                    self._stop.wait(self._window_s)
                    self._prime()
                    continue
                record = self._window()
                if record is not None and not self._stop.is_set():
                    self._write(record)
                    logger.info("cpu-watch: %s", summary_line(record))
        except Exception:  # noqa: BLE001 - the instrument never takes the app down
            logger.warning("cpu-watch stopped", exc_info=True)

    def _prime(self) -> None:
        self._t0 = time.monotonic()
        self._threads0 = self._mach.read() or {}
        self._self0 = time.process_time()
        self._kids0 = _children_cpu()
        self._watch0 = time.thread_time()
        _REGISTRY.drain()
        _drain_spawns()
        _drain_spawn_callers()
        try:
            self._prev_ps = {pid: cpu for pid, _, cpu, _ in self._ps()}
        except Exception:  # noqa: BLE001
            if not getattr(self, "_tally_warned", False):
                self._tally_warned = True
                logger.warning("cpu-watch: ps read failed", exc_info=True)
            self._prev_ps = {}

    def _window(self) -> Optional[dict]:
        stacks: Counter = Counter()
        busy_by_thread: Counter = Counter()
        samples = 0
        deadline = self._t0 + self._window_s
        me = threading.get_native_id()
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= deadline:
                break
            self._sample(stacks, busy_by_thread, me)
            samples += 1
            asked = min(self._period, max(0.0, deadline - now))
            before = time.monotonic()
            if not self._stop.wait(asked):
                # How late this thread's own wait came back. `loop.late`
                # high and this low is the loop's own work; both high is
                # the interpreter lock being held (`stall_watch`).
                record_time("lock.late",
                            max(0.0, time.monotonic() - before - asked))
        if self._stop.is_set():
            return None
        record = self._close(stacks, busy_by_thread, samples)
        self._prime()
        return record

    def _sample(self, stacks: Counter, busy: Counter, me: int) -> None:
        running = self._mach.read()
        names = {t.native_id: t.name for t in threading.enumerate()
                 if t.native_id is not None}
        idents = {t.native_id: t.ident for t in threading.enumerate()
                  if t.native_id is not None}
        frames = sys._current_frames()
        if running is None:
            # No kernel view: sample every Python thread, flagged as such.
            targets = [nid for nid in idents if nid != me]
        else:
            targets = [nid for nid, (_, run) in running.items()
                       if run and nid != me]
        for nid in targets:
            label = thread_label(names.get(nid, "native"))
            busy[label] += 1
            frame = frames.get(idents.get(nid)) if nid in idents else None
            if frame is None:
                stacks[(label, "<native code, no Python frame>")] += 1
            else:
                stacks[(label, collapse(frame))] += 1

    def _close(self, stacks: Counter, busy: Counter, samples: int) -> dict:
        elapsed = max(1e-6, time.monotonic() - self._t0)
        pct = lambda s: round(100.0 * s / elapsed, 1)  # noqa: E731
        threads1 = self._mach.read() or {}
        names = {t.native_id: thread_label(t.name)
                 for t in threading.enumerate() if t.native_id is not None}
        per_thread: dict[str, float] = defaultdict(float)
        for nid, (cpu, _) in threads1.items():
            delta = cpu - self._threads0.get(nid, (0.0, False))[0]
            if delta > 0:
                per_thread[names.get(nid, "native")] += delta
        total_stack = sum(stacks.values()) or 1
        hot = [{"thread": t, "stack": s,
                "share_pct": round(100.0 * n / total_stack, 1)}
               for (t, s), n in stacks.most_common(TOP_STACKS)]
        counters, timers = _REGISTRY.drain()
        machine: list[dict] = []
        try:
            rows = self._ps()
            deltas = {}
            for pid, _, cpu, _ in rows:
                if pid in self._prev_ps:
                    deltas[pid] = cpu - self._prev_ps[pid]
            labels = {}
            if self._labeller is not None:
                try:
                    labels = self._labeller() or {}
                except Exception:  # noqa: BLE001
                    labels = {}
            machine = group_machine(rows, deltas, self._self_pid, labels)
        except Exception:  # noqa: BLE001
            if not getattr(self, "_tally_warned", False):
                self._tally_warned = True
                logger.warning("cpu-watch: machine tally failed", exc_info=True)
        for g in machine:
            g["pct"] = pct(g.pop("cpu_s"))
            g["programs"] = [[p, pct(s)] for p, s in g["programs"]]
        return {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "window_s": round(elapsed, 1),
            "host": {
                "cpu_pct": pct(time.process_time() - self._self0),
                "threads": [[t, pct(s)] for t, s in
                            sorted(per_thread.items(), key=lambda kv: -kv[1])
                            if pct(s) >= 0.1],
                "samples": samples,
                "busy_samples": dict(busy.most_common()),
                "hot_stacks": hot,
                "spawns": dict(Counter(_drain_spawns()).most_common()),
                # Which code asked for each spawn (7 Dec 2026): the top
                # callers only, `program sub <- module:function`.
                "spawn_callers": dict(
                    Counter(_drain_spawn_callers()).most_common(TOP_CALLERS)),
                "children_cpu_pct": pct(_children_cpu() - self._kids0),
                "counters": dict(sorted(counters.items())),
                "timers": dict(sorted(timers.items())),
                "watch_overhead_pct": pct(time.thread_time() - self._watch0),
            },
            "machine": {
                "cores": os.cpu_count(),
                "total_pct": round(sum(g["pct"] for g in machine), 1),
                "groups": machine[:TOP_GROUPS],
            },
        }

    def _write(self, record: dict) -> None:
        line = json.dumps(record, separators=(",", ":")) + "\n"
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                         0o600)
            with os.fdopen(fd, "a") as fh:
                fh.write(line)
            trim(self._path, MAX_LINES)
        except OSError:
            logger.debug("cpu-watch: ledger write failed", exc_info=True)


def _children_cpu() -> float:
    ru = resource.getrusage(resource.RUSAGE_CHILDREN)
    return ru.ru_utime + ru.ru_stime


def trim(path: Path, max_lines: int) -> None:
    """Keep the newest `max_lines`; rewrites only past 1.1× the bound."""
    try:
        with open(path, "rb") as fh:
            lines = fh.readlines()
    except OSError:
        return
    if len(lines) <= int(max_lines * 1.1):
        return
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.writelines(lines[-max_lines:])
    os.replace(tmp, path)


def summary_line(record: dict) -> str:
    host = record.get("host", {})
    threads = ", ".join(f"{t} {p}%" for t, p in host.get("threads", [])[:4])
    spawns = host.get("spawns", {})
    spawn_txt = ", ".join(f"{k}×{v}" for k, v in list(spawns.items())[:4])
    groups = record.get("machine", {}).get("groups", [])[:5]
    machine = "; ".join(f"{g['group']} {g['pct']}%" for g in groups)
    return (f"host {host.get('cpu_pct')}% [{threads}] spawns {sum(spawns.values())}"
            f" ({spawn_txt}) children {host.get('children_cpu_pct')}%"
            f" | machine: {machine}")


def read_ledger(path: Path, last: Optional[int] = None) -> Iterable[dict]:
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return []
    if last:
        lines = lines[-last:]
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
