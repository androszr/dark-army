#!/usr/bin/env python3
"""Watch where this Mac's CPU goes, keep the data, and say what could fix it.

    python3 tools/cpu_monitor.py                 # run until stopped, 60 s windows
    python3 tools/cpu_monitor.py --window 30 --once
    python3 tools/cpu_monitor.py --report        # findings from the kept data only

Every window it:

1. differences every process's CPU time from `ps` and groups it the way
   `host/dark_army_daemon/cpu_watch.py` does — Dark Army's host, panel and
   pty broker, each agent session *with all its descendants* (named from
   the loopback API), and everything else by program;
2. polls the host's children once a second to count what Dark Army itself
   keeps launching (git, ps, …);
3. folds in the newest line of the in-app ledger (`~/.dark-army/cpu-watch.jsonl`)
   when the installed app writes one — threads, hot stacks, SSE frames;
4. appends the window to `~/.dark-army/cpu-monitor/samples.jsonl` and
   rewrites `~/.dark-army/cpu-monitor/report.md` with averages and findings,
   and prints the findings.

Findings are rules over the last `--horizon` windows; each says what is
costing, how much, and the setup change or the code fix that would cut it.
Stdlib only; reads nothing outside the process table, the loopback API and
the two ledgers.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "host"))
from dark_army_daemon import cpu_watch  # noqa: E402  (stdlib-only module)

STATE_DIR = Path.home() / ".dark-army"
OUT_DIR = STATE_DIR / "cpu-monitor"
SAMPLES = OUT_DIR / "samples.jsonl"
REPORT = OUT_DIR / "report.md"
APP_LEDGER = STATE_DIR / "cpu-watch.jsonl"
API = "http://127.0.0.1:19874/api/state"


# ---------------------------------------------------------------- readings

def session_labels() -> dict[int, str]:
    try:
        with urllib.request.urlopen(API, timeout=5) as resp:
            state = json.load(resp)
    except Exception:  # noqa: BLE001
        return {}
    out: dict[int, str] = {}
    agents = state.get("agents") or {}
    rows = []
    if isinstance(agents, dict):
        for bucket in agents.values():
            if isinstance(bucket, list):
                rows.extend(bucket)
    for row in rows:
        try:
            pid = int(row.get("pid") or 0)
        except (TypeError, ValueError):
            continue
        if pid <= 0:
            continue
        name = (row.get("title") or row.get("cli_name") or row.get("kind")
                or "session")
        out[pid] = (f"{row.get('project') or '?'} · {str(name)[:40]}"
                    f" (pid {pid})")
    return out


def host_pid() -> int | None:
    for pid, ppid, _, cmd in cpu_watch.read_ps():
        if cmd.startswith("/Applications/Dark Army.app/Contents/MacOS/Dark Army") \
                and "--hidden" not in cmd:
            return pid
    return None


def app_ledger_line(since: float) -> dict | None:
    lines = list(cpu_watch.read_ledger(APP_LEDGER, last=1))
    if not lines:
        return None
    try:
        mtime = APP_LEDGER.stat().st_mtime
    except OSError:
        return None
    return lines[-1] if mtime >= since else None


def window(seconds: float) -> dict:
    t0 = time.time()
    m0 = time.monotonic()
    before = {pid: cpu for pid, _, cpu, _ in cpu_watch.read_ps()}
    hp = host_pid()
    seen_children: dict[int, str] = {}
    while time.monotonic() - m0 < seconds:
        if hp:
            try:
                out = subprocess.run(["ps", "-Ao", "pid=,ppid=,command="],
                                     capture_output=True, text=True,
                                     timeout=5).stdout
            except subprocess.SubprocessError:
                out = ""
            for line in out.splitlines():
                bits = line.split(None, 2)
                if len(bits) == 3 and bits[1] == str(hp) \
                        and "--hidden" not in bits[2]:
                    seen_children.setdefault(int(bits[0]),
                                             cpu_watch.spawn_label(bits[2].strip("()")))
        time.sleep(1.0)
    elapsed = time.monotonic() - m0
    rows = cpu_watch.read_ps()
    deltas = {pid: cpu - before[pid] for pid, _, cpu, _ in rows if pid in before}
    labels = session_labels()
    groups = cpu_watch.group_machine(rows, deltas, hp or -1, labels)
    for g in groups:
        g["pct"] = round(100 * g.pop("cpu_s") / elapsed, 1)
        g["programs"] = [[p, round(100 * s / elapsed, 1)] for p, s in g["programs"]]
    commands = [cmd for _, _, _, cmd in rows]
    return {
        "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "window_s": round(elapsed, 1),
        "cores": os.cpu_count(),
        "total_pct": round(sum(g["pct"] for g in groups), 1),
        "groups": groups[:25],
        "host_spawns_seen": dict(Counter(seen_children.values()).most_common(10)),
        "mission_control_sessions": sum(
            1 for c in commands if "--name Mission Control" in c
            and "/claude" in c.split(" --")[0]),
        "sessions_labelled": len(labels),
        "app_ledger": app_ledger_line(t0),
    }


# ---------------------------------------------------------------- findings

def averages(windows: list[dict]) -> dict[str, float]:
    tot: dict[str, float] = defaultdict(float)
    for w in windows:
        for g in w.get("groups", []):
            tot[g["group"]] += g["pct"]
    n = max(1, len(windows))
    return {k: round(v / n, 1) for k, v in sorted(tot.items(), key=lambda kv: -kv[1])}


def program_avgs(windows: list[dict]) -> dict[str, float]:
    tot: dict[str, float] = defaultdict(float)
    for w in windows:
        for g in w.get("groups", []):
            for p, pct in g.get("programs", []):
                tot[p] += pct
    n = max(1, len(windows))
    return {k: round(v / n, 1) for k, v in sorted(tot.items(), key=lambda kv: -kv[1])}


def findings(windows: list[dict]) -> list[tuple[float, str]]:
    """(weight, text) — heaviest first. Each names the cost and the fix."""
    if not windows:
        return []
    avg = averages(windows)
    progs = program_avgs(windows)
    out: list[tuple[float, str]] = []
    host = avg.get("dark-army: host (menu bar + daemon)", 0.0)
    panel = avg.get("dark-army: panel", 0.0)
    kids = avg.get("dark-army: host children", 0.0)
    ledgers = [w["app_ledger"] for w in windows if w.get("app_ledger")]

    spawns: Counter = Counter()
    for w in windows:
        spawns.update(w.get("host_spawns_seen", {}))
    per_min = {k: v / len(windows) * (60 / max(1, windows[-1]["window_s"]))
               for k, v in spawns.items()}
    if ledgers:
        exact: Counter = Counter()
        for led in ledgers:
            exact.update(led.get("host", {}).get("spawns", {}))
        per_min = {k: v / len(ledgers) for k, v in exact.items()}

    if host >= 8:
        detail = ""
        if ledgers:
            led = ledgers[-1]["host"]
            threads = ", ".join(f"{t} {p}%" for t, p in led.get("threads", [])[:3])
            stack = (led.get("hot_stacks") or [{}])[0]
            detail = (f" Busiest threads: {threads}. Hottest stack "
                      f"({stack.get('share_pct')}% of busy samples, "
                      f"{stack.get('thread')}): …{str(stack.get('stack'))[-160:]}")
        else:
            detail = (" Rebuild & restart the app to get the per-thread and "
                      "hot-stack breakdown from the in-app CPU ledger.")
        out.append((host, f"**Dark Army host averages {host}% CPU.**{detail}"))
    heavy_spawns = {k: v for k, v in per_min.items() if v >= 10}
    if heavy_spawns:
        txt = ", ".join(f"`{k}` {v:.0f}/min" for k, v in
                        sorted(heavy_spawns.items(), key=lambda kv: -kv[1])[:5])
        out.append((sum(heavy_spawns.values()) / 10 + kids,
                    f"**Dark Army keeps launching processes:** {txt} "
                    f"(their own CPU {kids}%, plus the fork cost in the host). "
                    "Fix in code: cache the result keyed on the repo's "
                    "`.git/index` / `HEAD` mtime, or lengthen the poll; setup: "
                    "fewer enrolled projects / worktrees left open means fewer "
                    "repos polled."))
    if panel >= 8:
        frames = ""
        if ledgers:
            c = ledgers[-1]["host"].get("counters", {})
            frames = (f" The daemon sent {c.get('sse.frame_sent', 0)} full frames "
                      f"+ {c.get('sse.frame_sent_clock_only', 0)} clock-only frames "
                      f"in the last minute ({c.get('sse.broadcast_asked', 0)} asked).")
        out.append((panel, f"**The panel averages {panel}% CPU** while it redraws "
                    f"(SwiftUI re-layout).{frames} Setup: hide the panel window "
                    "when you are not looking at it (a hidden panel stops its "
                    "stream); keep the board collapsed to fewer columns. Code: "
                    "fewer frames per minute and narrower view invalidation."))

    sessions = {k: v for k, v in avg.items() if k.startswith("session: ")}
    for name, pct in list(sessions.items())[:6]:
        if pct < 30:
            continue
        prog = next((g["programs"] for g in reversed(windows[-1]["groups"])
                     if g["group"] == name), [])
        top = ", ".join(f"{p} {v}%" for p, v in prog[:3])
        out.append((pct, f"**{name[9:]} uses {pct}%** ({top})."))
    test_cpu = sum(v for k, v in progs.items() if "pytest" in k)
    if test_cpu >= 100:
        out.append((test_cpu, f"**Test suites take {test_cpu:.0f}% (≈{test_cpu/100:.1f} "
                    "cores).** Setup: lower the board's parallel card limit so "
                    "fewer card runs test at once; full suites already queue on "
                    "`tools/suite_lock.py` at eight workers, so a suite started "
                    "outside it (one worker per core) is the one to find; run the "
                    "touched test files rather than the whole suite."))
    build_cpu = sum(v for k, v in progs.items()
                    if any(x in k for x in ("swift", "xcodebuild", "xctest", "SWBBuild")))
    if build_cpu >= 50:
        out.append((build_cpu, f"**Swift builds and tests take {build_cpu:.0f}%.** "
                    "Setup: one card run building the panel at a time "
                    "(each worktree has its own `.build`, so nothing is shared); "
                    "prefer `swift build` of the touched target over a full `swift test`."))
    mc = windows[-1].get("mission_control_sessions", 0)
    if mc > 1:
        out.append((5 * mc, f"**{mc} Mission Control chats are alive.** Only one "
                    "is needed; each idle Claude Code process still ticks "
                    "(status line, file watching) and holds ~1–2 GB. Close the "
                    "older ones from the Fleet tab."))
    for name, pct in avg.items():
        if not name.startswith("other: "):
            continue
        prog = name[7:]
        if pct < 15:
            continue
        hint = {
            "WindowServer": "draws every animated window: the menu-bar strip's "
                            "`work` animation, a visible panel, the Claude app. "
                            "Setup: hide what you are not watching; Reduce motion helps.",
            "Claude": "the Claude desktop app's renderer: close idle "
                      "conversations or quit it while agents run here.",
            "Claude Helper (Renderer)": "the Claude desktop app's renderer: "
                                        "close idle conversations or quit it.",
            "fseventsd": "file-change events: builds and test runs in many "
                         "worktrees at once (each `.build`, `.pytest_cache`, "
                         "`__pycache__`). Setup: fewer parallel card runs; "
                         "exclude `.worktrees/` from Spotlight (System Settings "
                         "› Siri & Spotlight › Spotlight Privacy).",
            "mds_stores": "Spotlight indexing build output. Setup: add the "
                          "checkout's `.worktrees/` and `.build` folders to "
                          "Spotlight Privacy.",
            "mds_worker": "Spotlight indexing build output. Setup: add "
                          "`.worktrees/` to Spotlight Privacy.",
        }.get(prog, "outside Dark Army.")
        out.append((pct * 0.8, f"**{prog} averages {pct}%** — {hint}"))
    return sorted(out, key=lambda x: -x[0])


def render(windows: list[dict], horizon: int) -> str:
    recent = windows[-horizon:]
    lines = [f"# CPU monitor — {time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             f"{len(windows)} windows kept; findings over the last "
             f"{len(recent)} (≈{sum(w['window_s'] for w in recent)/60:.0f} min). "
             f"100% = one core; this Mac has {recent[-1]['cores'] if recent else '?'}.",
             "", "## Findings", ""]
    fs = findings(recent)
    lines += [f"{i}. {t}" for i, (_, t) in enumerate(fs, 1)] or ["Nothing over the thresholds."]
    lines += ["", "## Average CPU by group (recent)", "", "| group | avg % |", "|---|---|"]
    for k, v in list(averages(recent).items())[:20]:
        lines.append(f"| {k} | {v} |")
    lines += ["", "## Heaviest programs (recent)", "", "| program | avg % |", "|---|---|"]
    for k, v in list(program_avgs(recent).items())[:15]:
        lines.append(f"| {k} | {v} |")
    led = next((w["app_ledger"] for w in reversed(recent) if w.get("app_ledger")), None)
    lines += ["", "## Inside the host (in-app ledger)", ""]
    if led:
        h = led["host"]
        lines.append(f"Host {h['cpu_pct']}%, children {h['children_cpu_pct']}%, "
                     f"watch overhead {h['watch_overhead_pct']}%.")
        lines += ["", "Threads: " + ", ".join(f"{t} {p}%" for t, p in h["threads"][:8]), ""]
        lines.append("Hot stacks:")
        for s in h["hot_stacks"][:8]:
            lines.append(f"- {s['share_pct']}% `{s['thread']}` — `{s['stack'][-200:]}`")
        lines += ["", "Timers: " + ", ".join(
            f"{k} n={v['n']} total={v['total_ms']}ms max={v['max_ms']}ms"
            for k, v in sorted(h["timers"].items(),
                               key=lambda kv: -kv[1]["total_ms"])[:8])]
        lines.append("Spawns/min: " + ", ".join(f"{k}×{v}" for k, v in h["spawns"].items()))
    else:
        lines.append("Not written yet — the installed app predates the CPU ledger. "
                     "Rebuild & restart to get threads, hot stacks and SSE counts.")
    return "\n".join(lines) + "\n"


def load(path: Path) -> list[dict]:
    return list(cpu_watch.read_ledger(path))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--window", type=float, default=60.0)
    ap.add_argument("--horizon", type=int, default=10,
                    help="windows the findings look back over")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--report", action="store_true",
                    help="print findings from kept data and exit")
    args = ap.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.report:
        windows = load(SAMPLES)
        sys.stdout.write(render(windows, args.horizon) if windows else "no data\n")
        return 0
    while True:
        w = window(args.window)
        fd = os.open(SAMPLES, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps(w, separators=(",", ":")) + "\n")
        cpu_watch.trim(SAMPLES, 10080)  # a week of minutes
        windows = load(SAMPLES)
        text = render(windows, args.horizon)
        REPORT.write_text(text)
        top = ", ".join(f"{g['group']} {g['pct']}%" for g in w["groups"][:6])
        print(f"[{w['at']}] total {w['total_pct']}% | {top}", flush=True)
        for _, f in findings(windows[-args.horizon:])[:5]:
            print(f"   → {f[:300]}", flush=True)
        if args.once:
            return 0


if __name__ == "__main__":
    sys.exit(main())
