#!/usr/bin/env python3
"""crash_tally.py: one day's crash reports by cause and owner, plus the day's
simulator boots.

    python3 tools/crash_tally.py [--day YYYY-MM-DD] [--dir FOLDER] [--log FILE] [--json]

Reads the `.ips` reports in the Mac's crash folder (top level only) and counts
the boot lines of `CoreSimulator.log`. Read-only. It prints process names and
counts, never a path or anything out of a report's body. The log carries no
year, so boots are those of that month and day.

Stdlib only and Python 3.9-compatible. `docs/machine-load.md`, *The phone's
simulator tests*.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Optional, Tuple

HOME_SCREEN = "home screen crashes"
FORKED = "Python forked children"
AT_SHUTDOWN = "simulator services stopped at shutdown"
OTHER_APPLE = "other Apple services"
ELSE = "everything else"
ROWS = ((HOME_SCREEN, "Apple"), (FORKED, "ours"), (AT_SHUTDOWN, "Apple"),
        (OTHER_APPLE, "Apple"), (ELSE, "ours"))
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
BOOT_LINE = re.compile(r"^(\w{3})\s+(\d+) .*CoreSimulatorService.*Finished loading")


def read(path: Path) -> "Optional[Tuple[dict, dict]]":
    try:
        head, _, body = path.read_text(encoding="utf-8", errors="replace").partition("\n")
        head, body = json.loads(head), json.loads(body)
    except (OSError, ValueError):
        return None
    return (head, body) if isinstance(head, dict) and isinstance(body, dict) else None


def classify(head: dict, body: dict) -> "Tuple[str, str]":
    """(the row, the process name) of one report."""
    proc = str(body.get("procName") or head.get("app_name") or "unknown")
    ident = str((body.get("bundleInfo") or {}).get("CFBundleIdentifier")
                or head.get("bundleID") or body.get("codeSigningID") or "")
    if proc == "SpringBoard":
        return HOME_SCREEN, proc
    if proc.lower().startswith("python"):
        forked = "crashed on child side of fork pre-exec" in json.dumps(body.get("asi") or {})
        return (FORKED if forked else ELSE), proc
    if proc == "xctest" or proc.endswith("-Runner") or not ident.startswith("com.apple."):
        return ELSE, proc
    ended = str((body.get("termination") or {}).get("indicator") or "")
    if ("SimDevice." in str(body.get("coalitionName") or "")
            and ended == "XPC_EXIT_REASON_SIGTERM_TIMEOUT"):
        return AT_SHUTDOWN, proc
    return OTHER_APPLE, proc


def tally(folder: Path, day: datetime.date) -> "Dict[str, Dict[str, int]]":
    found: "Dict[str, Dict[str, int]]" = {cause: {} for cause, _ in ROWS}
    try:
        paths = sorted(p for p in folder.iterdir() if p.name.endswith(".ips"))
    except OSError:
        paths = []
    for path in paths:
        data = read(path)
        try:
            if data is None:
                # No date inside to read: the file's own.
                if datetime.date.fromtimestamp(path.stat().st_mtime) != day:
                    continue
                cause, proc = ELSE, "unreadable report"
            else:
                head, body = data
                stamp = str(head.get("timestamp") or body.get("captureTime") or "")
                if not stamp.startswith(day.isoformat()):
                    continue
                cause, proc = classify(head, body)
        except (OSError, AttributeError, TypeError):
            continue
        proc = " ".join(proc.split())[:80]
        found[cause][proc] = found[cause].get(proc, 0) + 1
    return found


def boots(log: Path, day: datetime.date) -> "Optional[int]":
    """The day's simulator boots, or None when the log cannot be read."""
    count = 0
    try:
        with open(log, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                seen = BOOT_LINE.match(line)
                if seen and seen.group(1) == MONTHS[day.month - 1] and int(seen.group(2)) == day.day:
                    count += 1
    except OSError:
        return None
    return count


def main(argv=None) -> int:
    logs = Path.home() / "Library" / "Logs"
    parser = argparse.ArgumentParser(description="One day's crashes, by cause and owner.")
    parser.add_argument("--day", type=datetime.date.fromisoformat,
                        default=datetime.date.today(), help="YYYY-MM-DD (today)")
    parser.add_argument("--dir", type=Path, default=Path(
        os.environ.get("DARK_ARMY_CRASH_DIR") or logs / "DiagnosticReports"))
    parser.add_argument("--log", type=Path,
                        default=logs / "CoreSimulator" / "CoreSimulator.log")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    found = tally(args.dir, args.day)
    count = boots(args.log, args.day)
    rows = [{"cause": cause, "owner": owner, "count": sum(found[cause].values()),
             "processes": found[cause]} for cause, owner in ROWS]
    if args.json:
        print(json.dumps({"day": args.day.isoformat(), "rows": rows,
                          "simulator_boots": count}))
        return 0
    print("crash reports of %s" % args.day.isoformat())
    for row in rows:
        names = ", ".join("%s ×%d" % (name, n) for name, n in
                          sorted(row["processes"].items(), key=lambda kv: (-kv[1], kv[0])))
        print("%s (%s): %d%s" % (row["cause"], row["owner"], row["count"],
                                 " — " + names if names else ""))
    print("simulator boots: %s" % ("unknown" if count is None else count))
    return 0


if __name__ == "__main__":
    sys.exit(main())
