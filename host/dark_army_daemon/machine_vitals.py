"""The host Mac's vitals — how busy its processors and its graphics
processor are, how full its memory is, and how quickly the internet answers.

Published as the omittable `vitals` section of `ApiServer.state()`, beside
`power`, for the Mac panel's dashboard and the phone's Fleet tab
(`docs/phone-contract.md`, *The Fleet tab names the Mac's vitals*).

Read on the snapshot executor, never on the loop
(`BobDaemon._vitals_refresh`), at most once per `VITALS_INTERVAL`.

**Quantised, so it is news only when it moves.** The phone's delta answer
digests each section; a reading that changed its last digit every pass would
re-send the section every pass. CPU and GPU are rounded to 5%, memory to a whole
percent, the round trip to 5 ms under 100 ms and 10 ms above. No clock rides
the result.

**CPU and memory** come from psutil, already a dependency
(`codex_rollouts`). CPU is the busy share of the `cpu_times()` delta since
this module's previous reading (`_last_times`), never psutil's own
`cpu_percent(interval=None)`: that one keeps its last sample per *thread*,
and the snapshot executor runs each read on whichever worker is free, so it
answered 0% on a busy Mac (6 Dec 2026). The first reading after start is
`None` (drawn as nothing), never a false 0% — unless the daemon was only
restarted, when the previous sample comes back from `dashboard_memory`.

**GPU** is the graphics processor's "Device Utilization %" from the
`IOAccelerator` registry entry's `PerformanceStatistics`, read by
`/usr/sbin/ioreg` (fixed argv, no root): the figure Activity Monitor's GPU
History draws. Several accelerators (a Mac with two GPUs) read as the
busiest. A Mac whose driver publishes no such figure reads `gpu_pct: None`.

**The round trip** is one ICMP echo by `/sbin/ping` (setuid on macOS, no
root needed) to `PING_HOST`, with a one-second wait: the whole of the
outbound traffic this module makes, a few dozen bytes every
`VITALS_INTERVAL`. No answer is `ping_ms: None` with `online: False`.

A capability probe, not a platform test: any failure of one reading leaves
that one field `None`; nothing here raises. `subprocess` and `psutil` are
module globals so a test can stand in.

**The last hour is kept** (`VitalsHistory`): one sample per reading, at most
`HISTORY_SECONDS` old and `HISTORY_MAX_SAMPLES` long, served on the
loopback-only `GET /api/vitals-history` for the dashboard's charts.
`dashboard_memory` carries it across a restart. A sample also holds the
chip's temperature and the fans' speeds (`machine_sensors.py`), which are
**only** in the history: never in `compose`, whose section rides every state
frame.
"""

from __future__ import annotations

import re
import subprocess
import threading

try:  # psutil is in requirements.txt; a missing wheel only blanks CPU/RAM.
    import psutil
except Exception:  # pragma: no cover - the bundle always freezes it
    psutil = None

#: How often the daemon re-reads the vitals, in seconds.
VITALS_INTERVAL = 15.0

#: The address pinged for the internet round trip: Cloudflare's resolver,
#: an anycast address near every network. An address, not a name, so a
#: broken resolver does not read as a slow internet.
PING_HOST = "1.1.1.1"

#: The one command run for the round trip, by absolute path, fixed argv:
#: one echo, wait at most 1000 ms for it, quiet summary.
PING_ARGV = ("/sbin/ping", "-c", "1", "-W", "1000", "-q", PING_HOST)

#: How long the whole `ping` may take before it is given up.
PING_TIMEOUT_SECONDS = 2.5

#: The one command run for the GPU reading, by absolute path, fixed argv:
#: the accelerator entries one level deep, their properties only.
IOREG_ARGV = ("/usr/sbin/ioreg", "-r", "-d", "1", "-c", "IOAccelerator")

#: How long `ioreg` may take before it is given up.
IOREG_TIMEOUT_SECONDS = 2.0

_GPU_RE = re.compile(r'"Device Utilization %"\s*=\s*(\d+)')

_RTT_RE = re.compile(r"=\s*([\d.]+)/([\d.]+)/([\d.]+)")


def unavailable() -> dict:
    """The reading before the first one: clients draw nothing."""
    return {"available": False}


def quantise_cpu(value) -> int | None:
    """CPU percent rounded to 5, clamped 0–100; `None` stays `None`."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return int(max(0, min(100, 5 * round(v / 5))))


def quantise_ram(value) -> int | None:
    """Memory percent as a whole number, clamped 0–100."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return int(max(0, min(100, round(v))))


def quantise_ping(value) -> int | None:
    """The round trip in ms: 5 ms steps under 100 ms, 10 ms steps above,
    never below 1 ms (a LAN answer is not "0 ms")."""
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None
    step = 5 if v < 100 else 10
    return int(max(1, step * round(v / step)))


def parse_ping(text: str) -> float | None:
    """The average round trip from `ping -q`'s summary line
    (`round-trip min/avg/max/stddev = 12.1/12.1/12.1/0.000 ms`), or None."""
    if not isinstance(text, str):
        return None
    match = _RTT_RE.search(text)
    if not match:
        return None
    try:
        return float(match.group(2))
    except ValueError:
        return None


def parse_gpu(text: str) -> float | None:
    """The busiest accelerator's "Device Utilization %" in `ioreg`'s
    output, or None when no accelerator publishes one."""
    if not isinstance(text, str):
        return None
    values = [int(m) for m in _GPU_RE.findall(text)]
    return float(max(values)) if values else None


def read_gpu(run=None) -> float | None:
    """The graphics processor's busy share in percent, or None."""
    runner = run if run is not None else subprocess.run
    try:
        done = runner(list(IOREG_ARGV), capture_output=True, text=True,
                      timeout=IOREG_TIMEOUT_SECONDS)
    except Exception:
        return None
    if getattr(done, "returncode", 1) != 0:
        return None
    return parse_gpu(getattr(done, "stdout", "") or "")


def read_ping(run=None) -> float | None:
    """One echo to `PING_HOST`; the round trip in ms, or None."""
    runner = run if run is not None else subprocess.run
    try:
        done = runner(list(PING_ARGV), capture_output=True, text=True,
                      timeout=PING_TIMEOUT_SECONDS)
    except Exception:
        return None
    if getattr(done, "returncode", 1) != 0:
        return None
    return parse_ping(getattr(done, "stdout", "") or "")


#: The previous `cpu_times()` reading; module-wide, so every executor
#: thread measures against the same sample.
_last_times = None


def busy_percent(before, after) -> float | None:
    """The busy share of the time between two `cpu_times()` readings, or
    None when no time passed. Idle (and iowait where there is one) is the
    only time not counted busy."""
    try:
        total = sum(after) - sum(before)
        idle = (getattr(after, "idle", 0) - getattr(before, "idle", 0)
                + getattr(after, "iowait", 0) - getattr(before, "iowait", 0))
    except Exception:
        return None
    if total <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * (total - idle) / total))


def read_cpu() -> float | None:
    global _last_times
    if psutil is None:
        return None
    try:
        now = psutil.cpu_times()
    except Exception:
        return None
    before, _last_times = _last_times, now
    if before is None:
        return None
    return busy_percent(before, now)


def export_cpu_times() -> list | None:
    """The previous `cpu_times()` sample as a plain list, for the file."""
    return list(_last_times) if _last_times is not None else None


def resume_cpu_times(values) -> bool:
    """Measure the next reading against a sample an earlier daemon took.
    Refused when the counters went backwards: the Mac itself restarted."""
    global _last_times
    if psutil is None or not isinstance(values, list):
        return False
    try:
        now = psutil.cpu_times()
        if len(values) != len(now) or any(
                float(v) > n for v, n in zip(values, now)):
            return False
        _last_times = type(now)(*(float(v) for v in values))
    except Exception:
        return False
    return True


def read_ram() -> float | None:
    if psutil is None:
        return None
    try:
        return psutil.virtual_memory().percent
    except Exception:
        return None


def compose(cpu, ram, ping, *, first: bool = False, gpu=None) -> dict:
    """The `vitals` section from the raw readings. `first` marks the
    reading straight after start, whose CPU figure measures nothing. GPU
    is the driver's own running figure, so it is good from the first."""
    ping_ms = quantise_ping(ping)
    return {
        "available": True,
        "cpu_pct": None if first else quantise_cpu(cpu),
        "gpu_pct": quantise_cpu(gpu),
        "ram_pct": quantise_ram(ram),
        "ping_ms": ping_ms,
        "online": ping_ms is not None,
    }


def read(*, first: bool = False, run=None) -> dict:
    """Take every reading. Executor only: spawns `ioreg` and `ping` and may
    wait up to `IOREG_TIMEOUT_SECONDS` + `PING_TIMEOUT_SECONDS`."""
    gpu = read_gpu(run)
    return compose(read_cpu(), read_ram(), read_ping(run), first=first,
                   gpu=gpu)


#: How far back the in-memory history reaches, in seconds.
HISTORY_SECONDS = 3600.0

#: The ring's length cap: an hour of readings at `VITALS_INTERVAL`, plus
#: headroom for a refresh that lands a little early.
HISTORY_MAX_SAMPLES = int(HISTORY_SECONDS / VITALS_INTERVAL) + 16


def history_sample(reading: dict, power: dict | None, ts: float,
                   sensors: dict | None = None) -> dict:
    """One history row from a `compose` reading and the `power` section:
    `ts` (wall clock, whole seconds), the four vitals, `online`, and the
    battery's `percent` / `source` (`power`'s own names: `ac`, `battery`)
    when the Mac has one, else `None` / `""`; and `sensors`'s `chip_c` and
    `fan_rpm` (`machine_sensors.SensorReader.read`), else `None` / `[]`."""
    power = power if isinstance(power, dict) else {}
    has_battery = bool(power.get("available")) and bool(power.get("present"))
    percent = power.get("percent") if has_battery else None
    sensors = sensors if isinstance(sensors, dict) else {}
    return {
        "ts": int(ts),
        "cpu_pct": reading.get("cpu_pct"),
        "gpu_pct": reading.get("gpu_pct"),
        "ram_pct": reading.get("ram_pct"),
        "ping_ms": reading.get("ping_ms"),
        "online": bool(reading.get("online")),
        "percent": percent if isinstance(percent, int) else None,
        "source": str(power.get("source") or "") if has_battery else "",
        "chip_c": sensors.get("chip_c"),
        "fan_rpm": list(sensors.get("fan_rpm") or []),
    }


def reading_of(sample: dict) -> dict:
    """A history row as the `vitals` section, for the moment between a
    restart and the first new reading."""
    return {"available": True,
            **{k: sample.get(k) for k in ("cpu_pct", "gpu_pct", "ram_pct", "ping_ms")},
            "online": bool(sample.get("online"))}


class VitalsHistory:
    """The last hour of vitals, oldest first.

    Appended on the snapshot executor (`BobDaemon._vitals_refresh`) and
    read on the loop, so both sides take the lock; a reader gets a copy.
    Bounded twice: by count (`max_samples`) and by age (`seconds` behind
    the newest sample), so a Mac that slept does not show yesterday's
    hour."""

    def __init__(self, seconds: float = HISTORY_SECONDS,
                 max_samples: int = HISTORY_MAX_SAMPLES) -> None:
        self._seconds = float(seconds)
        self._max = int(max_samples)
        self._rows: list[dict] = []
        self._lock = threading.Lock()

    def append(self, sample: dict) -> None:
        with self._lock:
            # A wall clock that stepped backwards would leave the ring out
            # of order; start again from the new reading rather than draw
            # time running backwards.
            if self._rows and sample["ts"] < self._rows[-1]["ts"]:
                self._rows = []
            self._rows.append(dict(sample))
            floor = sample["ts"] - self._seconds
            keep = [r for r in self._rows if r["ts"] >= floor]
            self._rows = keep[-self._max:]

    def restore(self, rows, now: float) -> None:
        """Take back the rows an earlier daemon saved: under an hour old,
        in order, every figure a whole number or `None`, `fan_rpm` a list of
        at most 8 of those. Anything else is dropped, never repaired."""
        def figure(value):
            return (value if isinstance(value, int)
                    and not isinstance(value, bool) else None)

        def speeds(value):
            good = (isinstance(value, list) and len(value) <= 8
                    and all(v is None or figure(v) is not None for v in value))
            return list(value) if good else []

        for row in rows if isinstance(rows, list) else []:
            ts = figure(row.get("ts")) if isinstance(row, dict) else None
            if ts is None or not now - self._seconds <= ts <= now:
                continue
            self.append({
                "ts": ts,
                **{k: figure(row.get(k))
                   for k in ("cpu_pct", "gpu_pct", "ram_pct", "ping_ms")},
                "online": bool(row.get("online")),
                "percent": figure(row.get("percent")),
                "source": str(row.get("source") or ""),
                "chip_c": figure(row.get("chip_c")),
                "fan_rpm": speeds(row.get("fan_rpm")),
            })

    def samples(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._rows]

    def snapshot(self) -> dict:
        """`/api/vitals-history`'s body."""
        return {"interval_s": int(VITALS_INTERVAL), "samples": self.samples()}
