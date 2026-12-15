#!/usr/bin/env python3
"""Measure what is loading this Mac, and compare two readings.

Prints the load average, memory and swap, the top processes by CPU and by
resident memory, and totals per *family* (Spotlight, the storage scan, the
editor, the browser, the assistants, Dark Army, another background agent).
Run it before and after the clean-up steps in `docs/machine-load.md`, with the
same things open, and `compare` prints what moved.

Read-only and stdlib-only. The readers run with the decimal point pinned
(`LC_NUMERIC=C`), so a comma-decimal Mac reads like any other. It reads `sysctl`, `vm_stat` and `ps`, nothing
else: no directory walk, no Spotlight query, and no signal to any process.
It writes a file only where `--json <path>` names one.

    python3 tools/machine_load_probe.py snapshot [--json before.json]
    python3 tools/machine_load_probe.py watch --seconds 60 [--json after.json]
    python3 tools/machine_load_probe.py compare before.json after.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

TOP_N = 12
SAMPLE_SECONDS = 10

#: family name -> command-name matchers. A matcher ending in `*` is a prefix;
#: otherwise an exact match. First family to match wins; the rest are `other`.
FAMILIES = {
    "Spotlight": ("mds_stores", "mds", "mdworker_shared", "mdworker*"),
    "Storage scan": ("StorageManagementService", "ApplicationsStorageExtension",
                     "Storage"),
    "VS Code": ("Code Helper*", "Electron", "Code"),
    "Chrome": ("Google Chrome*",),
    "Assistants": ("claude", "codex", "grok"),
    "Dark Army": ("Dark Army", "BobPanel", "pty_broker"),
    "Other agent": ("rabbit-agent",),
}
OTHER = "other"


def _reader_env() -> dict:
    """The caller's environment with the decimal point pinned: `LC_ALL`
    outranks `LC_NUMERIC`, so it is dropped, and `LC_NUMERIC=C` makes
    `sysctl` and `ps` print `8.91`, never `8,91`."""
    env = {k: v for k, v in os.environ.items() if k != "LC_ALL"}
    env["LC_NUMERIC"] = "C"
    return env


def _run(argv, timeout: float = 10.0) -> str:
    try:
        done = subprocess.run(argv, capture_output=True, text=True,
                              timeout=timeout, check=False,
                              env=_reader_env())
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout


# ---- pure parsers ----------------------------------------------------------

def parse_loadavg(text: str) -> list:
    """`{ 18.40 17.21 15.88 }` -> [18.4, 17.21, 15.88]; [] when unreadable."""
    nums = re.findall(r"\d+(?:\.\d+)?", text or "")
    return [float(n) for n in nums[:3]] if len(nums) >= 3 else []


def parse_swapusage(text: str) -> dict:
    """`total = 5120.00M  used = 4444.16M  free = 675.84M` -> MB figures."""
    out = {}
    for key in ("total", "used", "free"):
        m = re.search(key + r"\s*=\s*([\d.]+)\s*([MG])", text or "")
        if m:
            value = float(m.group(1))
            out[key + "_mb"] = value * (1024.0 if m.group(2) == "G" else 1.0)
    return out


def parse_vm_stat(text: str) -> dict:
    """The `vm_stat` block -> `{page_size, free, active, inactive, wired,
    compressed, pageouts}`, pages as integers (missing keys are 0)."""
    size = 16384
    m = re.search(r"page size of (\d+) bytes", text or "")
    if m:
        size = int(m.group(1))
    wanted = {
        "Pages free": "free", "Pages active": "active",
        "Pages inactive": "inactive", "Pages wired down": "wired",
        "Pages occupied by compressor": "compressed", "Pageouts": "pageouts",
    }
    out = {"page_size": size, "free": 0, "active": 0, "inactive": 0,
           "wired": 0, "compressed": 0, "pageouts": 0}
    for line in (text or "").splitlines():
        name, _, rest = line.partition(":")
        key = wanted.get(name.strip().strip('"'))
        digits = re.sub(r"[^\d]", "", rest)
        if key and digits:
            out[key] = int(digits)
    return out


def parse_ps(text: str) -> list:
    """`ps -Aceo pid,pcpu,rss,etime,comm` -> rows of `{pid, cpu, rss_kb,
    etime, comm}`. The command name is last and may hold spaces."""
    rows = []
    for line in (text or "").splitlines():
        parts = line.split(None, 4)
        if len(parts) < 5 or not parts[0].isdigit():
            continue
        try:
            rows.append({"pid": int(parts[0]), "cpu": float(parts[1]),
                         "rss_kb": int(parts[2]), "etime": parts[3],
                         "comm": parts[4].strip()})
        except ValueError:
            continue
    return rows


def family_of(comm: str) -> str:
    for family, matchers in FAMILIES.items():
        for matcher in matchers:
            if matcher.endswith("*"):
                if comm.startswith(matcher[:-1]):
                    return family
            elif comm == matcher:
                return family
    return OTHER


def group_families(rows: list) -> dict:
    """`{family: {cpu, rss_mb, procs}}` for every family seen, `other` too."""
    out = {}
    for row in rows:
        fam = family_of(row.get("comm", ""))
        slot = out.setdefault(fam, {"cpu": 0.0, "rss_mb": 0.0, "procs": 0})
        slot["cpu"] += float(row.get("cpu", 0.0))
        slot["rss_mb"] += float(row.get("rss_kb", 0)) / 1024.0
        slot["procs"] += 1
    for slot in out.values():
        slot["cpu"] = round(slot["cpu"], 1)
        slot["rss_mb"] = round(slot["rss_mb"], 1)
    return out


def _top(rows: list, key: str) -> list:
    return sorted(rows, key=lambda r: r.get(key, 0), reverse=True)[:TOP_N]


def compare(before: dict, after: dict) -> list:
    """Printable lines: the load, swap and per-family signed deltas."""
    def delta(a, b) -> str:
        d = round(float(b) - float(a), 1)
        return "0" if d == 0 else f"{d:+g}"

    lines = []
    b_load = (before.get("load") or [0.0])[0]
    a_load = (after.get("load") or [0.0])[0]
    lines.append(f"load: {b_load} -> {a_load} ({delta(b_load, a_load)})")
    b_swap = (before.get("swap") or {}).get("used_mb", 0.0)
    a_swap = (after.get("swap") or {}).get("used_mb", 0.0)
    lines.append(f"swap: {b_swap:g} MB -> {a_swap:g} MB "
                 f"({delta(b_swap, a_swap)} MB)")
    b_out = (before.get("vm") or {}).get("pageouts", 0)
    a_out = (after.get("vm") or {}).get("pageouts", 0)
    lines.append(f"pageouts: {b_out} -> {a_out} ({delta(b_out, a_out)})")
    b_top = max((r.get("cpu", 0.0) for r in before.get("top_cpu") or []),
                default=0.0)
    a_top = max((r.get("cpu", 0.0) for r in after.get("top_cpu") or []),
                default=0.0)
    lines.append(f"top process cpu: {b_top:g} -> {a_top:g} "
                 f"({delta(b_top, a_top)})")
    fams = sorted(set(before.get("families") or {})
                  | set(after.get("families") or {}))
    for fam in fams:
        b = (before.get("families") or {}).get(fam, {})
        a = (after.get("families") or {}).get(fam, {})
        lines.append(
            f"family {fam}: cpu {b.get('cpu', 0):g} -> {a.get('cpu', 0):g} "
            f"({delta(b.get('cpu', 0), a.get('cpu', 0))}), memory "
            f"{b.get('rss_mb', 0):g} -> {a.get('rss_mb', 0):g} MB "
            f"({delta(b.get('rss_mb', 0), a.get('rss_mb', 0))} MB)")
    return lines


# ---- reading the machine ----------------------------------------------------

def read_once() -> dict:
    rows = parse_ps(_run(["ps", "-Aceo", "pid,pcpu,rss,etime,comm"]))
    try:
        cores = int(_run(["sysctl", "-n", "hw.ncpu"]).strip() or 0)
    except ValueError:
        cores = 0
    try:
        mem_gb = round(int(_run(["sysctl", "-n", "hw.memsize"]).strip() or 0)
                       / 1024 ** 3, 1)
    except ValueError:
        mem_gb = 0.0
    return {
        "load": parse_loadavg(_run(["sysctl", "-n", "vm.loadavg"])),
        "cores": cores,
        "mem_gb": mem_gb,
        "swap": parse_swapusage(_run(["sysctl", "-n", "vm.swapusage"])),
        "vm": parse_vm_stat(_run(["vm_stat"])),
        "top_cpu": _top(rows, "cpu"),
        "top_rss": _top(rows, "rss_kb"),
        "families": group_families(rows),
    }


def watch(seconds: int, sleeper=time.sleep) -> dict:
    """`seconds / 10` samples averaged: CPU and memory per family and the
    load; swap and pageouts are the last reading."""
    count = max(1, int(seconds // SAMPLE_SECONDS))
    readings = []
    for i in range(count):
        readings.append(read_once())
        if i < count - 1:
            sleeper(SAMPLE_SECONDS)
    last = readings[-1]
    merged = dict(last)
    fams = {}
    for name in {f for r in readings for f in r["families"]}:
        slots = [r["families"].get(name, {"cpu": 0.0, "rss_mb": 0.0,
                                          "procs": 0}) for r in readings]
        fams[name] = {
            "cpu": round(sum(s["cpu"] for s in slots) / len(slots), 1),
            "rss_mb": round(sum(s["rss_mb"] for s in slots) / len(slots), 1),
            "procs": round(sum(s["procs"] for s in slots) / len(slots)),
        }
    merged["families"] = fams
    loads = [r["load"][0] for r in readings if r["load"]]
    if loads:
        merged["load"] = [round(sum(loads) / len(loads), 2)] + last["load"][1:]
    merged["samples"] = count
    return merged


def render(reading: dict) -> list:
    load = reading.get("load") or []
    swap = reading.get("swap") or {}
    vm = reading.get("vm") or {}
    page = vm.get("page_size", 16384)
    lines = [
        "load: " + " ".join(f"{n:g}" for n in load)
        + f"  on {reading.get('cores', 0)} cores",
        f"swap: {swap.get('used_mb', 0):g} MB used of "
        f"{swap.get('total_mb', 0):g} MB",
        f"memory: {reading.get('mem_gb', 0)} GB installed; "
        f"free {vm.get('free', 0) * page // 1048576} MB, "
        f"active {vm.get('active', 0) * page // 1048576} MB, "
        f"compressed {vm.get('compressed', 0) * page // 1048576} MB; "
        f"pageouts {vm.get('pageouts', 0)}",
        "top by cpu:",
    ]
    for r in reading.get("top_cpu") or []:
        lines.append(f"  {r['cpu']:6.1f}%  {r['rss_kb'] // 1024:6d} MB  "
                     f"{r['etime']:>12}  {r['comm']}")
    lines.append("top by memory:")
    for r in reading.get("top_rss") or []:
        lines.append(f"  {r['rss_kb'] // 1024:6d} MB  {r['cpu']:6.1f}%  "
                     f"{r['etime']:>12}  {r['comm']}")
    fams = reading.get("families") or {}
    for name in sorted(fams, key=lambda n: fams[n]["cpu"], reverse=True):
        f = fams[name]
        lines.append(f"family {name}: cpu {f['cpu']:g}%  memory "
                     f"{f['rss_mb']:g} MB  processes {f['procs']}")
    return lines


def _write_json(path: str, reading: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(reading, fh, indent=2, sort_keys=True)
        fh.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="machine_load_probe.py",
        description=(__doc__ or "").strip().split("\n\n")[0]
        + " Reads sysctl, vm_stat and ps only.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    snap = sub.add_parser("snapshot", help="one reading of the machine")
    snap.add_argument("--json", help="also write the reading to this file")
    wat = sub.add_parser("watch", help="average a window of samples")
    wat.add_argument("--seconds", type=int, default=60)
    wat.add_argument("--json", help="also write the reading to this file")
    cmp_ = sub.add_parser("compare", help="what moved between two readings")
    cmp_.add_argument("before")
    cmp_.add_argument("after")
    args = parser.parse_args(argv)

    if args.cmd == "compare":
        try:
            with open(args.before, encoding="utf-8") as fh:
                before = json.load(fh)
            with open(args.after, encoding="utf-8") as fh:
                after = json.load(fh)
        except (OSError, ValueError) as exc:
            print(f"machine_load_probe: cannot read a reading: {exc}",
                  file=sys.stderr)
            return 2
        print("\n".join(compare(before, after)))
        return 0

    reading = read_once() if args.cmd == "snapshot" else watch(args.seconds)
    print("\n".join(render(reading)))
    if args.json:
        _write_json(args.json, reading)
    return 0


if __name__ == "__main__":
    sys.exit(main())
