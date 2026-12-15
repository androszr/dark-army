#!/usr/bin/env python3
"""Prove the code and analytics/events.md agree.

Standard library only; runs under any python3 (3.9 included). Finds every
``track("event_name"`` call in the project's source and every row of the
catalogue's events table. Exit 1 when the code sends an event the catalogue
does not list, or a row's name breaks the naming rule. A `live` row that no
code sends is a warning. `planned` and `retired` rows are expected to be absent,
and a `mapped` row is sent by a table rather than a literal `track("…")` call
(a diary or log mapping), so it is not looked for.

    python3 .claude/skills/analytics/analytics_check.py [--root .] [--strict]

``--strict`` also fails on the warnings.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

CATALOGUE = Path("analytics") / "events.md"
SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".swift", ".py"}
SKIP_DIRS = {
    ".git", "node_modules", ".worktrees", ".claude", ".agents", ".codex", ".grok",
    "dist", "build", ".build", ".next", ".venv", "venv", "__pycache__", "DerivedData",
    "Pods", "coverage", ".vercel", "tests", "Tests", "__tests__",
}
TRACK_CALL = re.compile(r"""\btrack\(\s*(?:event:\s*)?["'`](\$?[A-Za-z0-9_]+)["'`]""")
EVENT_NAME = re.compile(r"^\$?[a-z][a-z0-9]*(_[a-z0-9]+)+$")
ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|(.*)\|\s*$")


def catalogue_rows(path: Path) -> dict[str, str]:
    rows: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line.strip())
        if not m:
            continue
        cells = [c.strip() for c in m.group(2).split("|")]
        status = cells[-1].strip("` ").lower() if cells else "live"
        rows[m.group(1)] = status if status in {"live", "planned", "retired", "mapped"} else "live"
    return rows


def code_events(root: Path) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in root.rglob("*"):
        if path.suffix not in SOURCE_SUFFIXES or not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if re.search(r"\.(test|spec)\.[a-z]+$", path.name) or path.name.startswith("test_"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for m in TRACK_CALL.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            found.setdefault(m.group(1), []).append("%s:%d" % (rel, line))
    return found


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", default=".")
    p.add_argument("--strict", action="store_true")
    args = p.parse_args(argv)
    root = Path(args.root).resolve()
    cat = root / CATALOGUE
    if not cat.is_file():
        print("FAIL: %s is missing; run /analytics audit" % CATALOGUE)
        return 1
    rows = catalogue_rows(cat)
    sent = code_events(root)
    fails: list[str] = []
    warns: list[str] = []
    for name in sorted(rows):
        if not EVENT_NAME.match(name):
            fails.append("catalogue event %r is not snake_case object_verb" % name)
    for name, where in sorted(sent.items()):
        if name not in rows:
            fails.append("%s is sent (%s) but not in the catalogue" % (name, where[0]))
        elif rows[name] == "retired":
            fails.append("%s is retired in the catalogue but still sent (%s)" % (name, where[0]))
        elif rows[name] == "planned":
            warns.append("%s is sent (%s) but still marked planned; mark it live" % (name, where[0]))
    for name, status in sorted(rows.items()):
        if status == "live" and name not in sent and not name.startswith("$"):
            warns.append("%s is live in the catalogue but no code sends it" % name)
    for line in fails:
        print("FAIL: " + line)
    for line in warns:
        print("WARN: " + line)
    live = sum(1 for s in rows.values() if s in ("live", "mapped"))
    print("analytics: %d catalogued (%d live), %d sent in code, %d fail, %d warn"
          % (len(rows), live, len(sent), len(fails), len(warns)))
    if fails or (args.strict and warns):
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
