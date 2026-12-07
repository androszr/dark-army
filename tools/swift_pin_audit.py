#!/usr/bin/env python3
"""Measure the host tests that read the apps' Swift; never delete one.

Stdlib only. Two subcommands::

    swift_pin_audit.py report --root . --out DIR [--tests PATH ...]
                              [--compare BASELINE.json]
    swift_pin_audit.py check-marker --report DIR/report.json

``report`` runs the host suite under the opt-in trace plugin
(`host/tests/swift_pin_trace.py`, one JSON-lines file per worker), collects
`-m swift_pin` to see what the marker catches today, merges both with the
static rule (`host/tests/swift_pin_static.py`) and sorts every test into
exactly one category, in this precedence:

N  not a reader: it never opened app source and the static rule finds no path
   to one (the marker over-reached);
A  keep: an invariant pin (`host/tests/swift_pin_keep.py`), a byte pin built
   on `tests.swift_source`, or the deliberate UI-count table;
R  runs Swift (`tests.swift_build`, or a traced `swiftc` / `xcrun` spawn):
   kept, out of this programme;
D  one of five or more cases of a parametrised function: collapse candidate;
B  asserts on a Swift symbol a Swift test also names: twin candidate;
C  the rest: text-grep candidate.

A *reader* is a test whose own run opened app source, or that the static rule
says reaches it (a module-level read, a fixture built in another test's
setup), or that the static rule cannot judge in a module whose import read
some. `traced_readers` counts those; `marked` is the old module-wide
marker's count and is never the figure a batch quotes. The 30% target is on
`traced_readers`.

``check-marker`` exits 1 naming any reader the marker misses and any marked
test with no evidence at all. ``--compare`` prints `readers-then`,
`readers-now` and the reduction.
"""
from __future__ import annotations

import argparse
import ast
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

CATEGORIES = ("A", "R", "B", "C", "D", "N")
PARAM_SWEEP_MIN = 5
SWIFT_PROGRAMS = frozenset({"swiftc", "swift", "swift-frontend", "xcrun",
                            "xcodebuild"})
TARGET_FRACTION = 0.7


# ---- node ids ---------------------------------------------------------------

def split_nodeid(nodeid: str) -> tuple[str, str | None, str, str]:
    """`tests/f.py::Cls::fn[p]` -> (`tests/f.py`, `Cls`, `fn`, `p`)."""
    parts = nodeid.split("::")
    path = parts[0]
    last = parts[-1]
    name, _, rest = last.partition("[")
    cls = parts[1] if len(parts) > 2 else None
    return path, cls, name, rest.rstrip("]")


def group_of(nodeid: str) -> str:
    path, cls, name, _ = split_nodeid(nodeid)
    return "::".join(x for x in (path, cls, name) if x)


# ---- the trace --------------------------------------------------------------

def read_trace(folder: Path) -> tuple[dict[str, dict], dict[str, set]]:
    """Merge every worker's lines: `{nodeid: record}` and `{module: files}`.

    A node id seen twice (a rerun, a worker restarted) counts once, the last
    line winning, so no test is double counted.
    """
    tests: dict[str, dict] = {}
    collected: dict[str, set] = {}
    for file in sorted(Path(folder).glob("trace-*.jsonl")):
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("kind") == "test":
                tests[row["nodeid"]] = {
                    "files": list(row.get("files", [])),
                    "spawned": list(row.get("spawned", [])),
                    "duration": float(row.get("duration", 0.0)),
                    "outcome": row.get("outcome", ""),
                }
            elif row.get("kind") == "collect":
                collected.setdefault(row["module"], set()).update(row["files"])
    return tests, collected


# ---- the symbols a test asserts on -------------------------------------------

_SYMBOL = re.compile(r"\b(?:[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+|[a-z]+[A-Z][A-Za-z0-9]*)\b")
_TICKED = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]*)`")


def swift_test_tokens(root: Path) -> frozenset[str]:
    """Every CamelCase word in the Swift test folders."""
    found: set[str] = set()
    folders = [root / "panel" / "Tests"]
    ios = root / "ios"
    if ios.is_dir():
        folders += [p for p in ios.iterdir() if p.name.endswith("Tests")]
    for folder in folders:
        for file in folder.rglob("*.swift"):
            try:
                found.update(_SYMBOL.findall(file.read_text(encoding="utf-8")))
            except OSError:
                continue
    return frozenset(found)


def test_symbols(tree: ast.Module, cls: str | None, name: str) -> set[str]:
    """CamelCase words in the string constants of test `name` (and the
    backticked words of its docstring) — the Swift symbols it asserts on."""
    scope: list[ast.stmt] = tree.body
    if cls is not None:
        scope = next((n.body for n in tree.body
                      if isinstance(n, ast.ClassDef) and n.name == cls), [])
    func = next((n for n in scope
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == name), None)
    if func is None:
        return set()
    out: set[str] = set()
    doc = ast.get_docstring(func) or ""
    for word in _TICKED.findall(doc):
        out.update(_SYMBOL.findall(word))
    body = func.body[1:] if doc else func.body
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                out.update(_SYMBOL.findall(node.value))
    return out


# ---- classification -----------------------------------------------------------

def is_reader(trace_hit: bool, static: bool | None, collect_hit: bool) -> bool:
    return bool(trace_hit or static is True or (static is None and collect_hit))


def classify(*, reader: bool, kept: bool, runs: bool, cases: int,
             twin: bool) -> str:
    """One category, in precedence N > A > R > D > B > C."""
    if not reader:
        return "N"
    if kept:
        return "A"
    if runs:
        return "R"
    if cases >= PARAM_SWEEP_MIN:
        return "D"
    if twin:
        return "B"
    return "C"


def target_readers(traced_readers: int) -> int:
    """30% fewer readers: what the count must fall to."""
    return int(TARGET_FRACTION * traced_readers)


def summarise(rows: list[dict]) -> dict:
    """Counts, per-file counts and runtime shares over classified rows."""
    counts = {c: 0 for c in CATEGORIES}
    per_file: dict[str, dict[str, int]] = {}
    seconds = {c: 0.0 for c in CATEGORIES}
    suite = 0.0
    for row in rows:
        counts[row["category"]] += 1
        file = per_file.setdefault(row["nodeid"].split("::", 1)[0],
                                   {c: 0 for c in CATEGORIES})
        file[row["category"]] += 1
        seconds[row["category"]] += row["duration"]
        suite += row["duration"]
    readers = sum(n for c, n in counts.items() if c != "N")
    reader_seconds = sum(s for c, s in seconds.items() if c != "N")
    share = lambda s: round(s / suite, 4) if suite else 0.0  # noqa: E731
    return {
        "counts": counts,
        **{c: counts[c] for c in CATEGORIES},
        "traced_readers": readers,
        "per_file": per_file,
        "suite_seconds": round(suite, 3),
        "runtime_share": {
            "readers_of_suite": share(reader_seconds),
            "per_category": {c: share(seconds[c]) for c in CATEGORIES},
        },
        "target_readers": target_readers(readers),
        "must_go": readers - target_readers(readers),
    }


def compare_lines(baseline: dict, now: dict) -> list[str]:
    then, cur = int(baseline["traced_readers"]), int(now["traced_readers"])
    cut = then - cur
    pct = (100.0 * cut / then) if then else 0.0
    return [
        f"readers-then: {then}",
        f"readers-now: {cur}",
        f"reduction: {cut} ({pct:.1f}%) of the {baseline['must_go']} the "
        f"30% target asks for (target_readers {baseline['target_readers']})",
    ]


def _few(files: list[str], n: int = 3) -> str:
    more = f" +{len(files) - n} more" if len(files) > n else ""
    return ", ".join(files[:n]) + more


def check_marker(report: dict) -> list[str]:
    """What is wrong with the marker, as one line each; empty when sound."""
    problems: list[str] = []
    for row in report["tests"]:
        if row["reader"] and not row["marked"]:
            problems.append(f"unmarked reader: {row['nodeid']} "
                            f"(trace {_few(row['trace_files'])}, static {row['static']})")
        elif row["marked"] and not row["reader"]:
            problems.append(f"marked with no evidence: {row['nodeid']} "
                            f"(static {row['static']})")
    return problems


# ---- running pytest -------------------------------------------------------------

def _pytest(root: Path) -> str:
    return str(root / "host" / ".venv" / "bin" / "pytest")


def run_traced(root: Path, out: Path, tests: list[str]) -> int:
    trace = out / "trace"
    trace.mkdir(parents=True, exist_ok=True)
    for old in trace.glob("trace-*.jsonl"):
        old.unlink()
    env = dict(os.environ, DARK_ARMY_SWIFT_PIN_TRACE=str(trace),
               PYTHONPATH=str(root / "host"))
    cmd = [_pytest(root), "-q", "-n", "auto", "-p", "no:cacheprovider",
           "-p", "tests.swift_pin_trace", *tests]
    with (out / "pytest.log").open("w", encoding="utf-8") as log:
        return subprocess.run(cmd, cwd=root / "host", env=env, stdout=log,
                              stderr=subprocess.STDOUT, check=False).returncode


def collect_marked(root: Path, tests: list[str]) -> list[str]:
    cmd = [_pytest(root), "-q", "--collect-only", "-p", "no:cacheprovider",
           "-m", "swift_pin", *tests]
    done = subprocess.run(cmd, cwd=root / "host", capture_output=True,
                          text=True, check=False)
    return [ln.strip() for ln in done.stdout.splitlines()
            if ln.startswith("tests/") and "::" in ln]


# ---- the report -------------------------------------------------------------------

def build_rows(root: Path, trace: dict[str, dict], collected: dict[str, set],
               marked: list[str]) -> list[dict]:
    sys.path.insert(0, str(root / "host"))
    from tests import swift_pin_keep, swift_pin_static  # noqa: E402
    tests_dir = root / "host" / "tests"
    analyser = swift_pin_static.Analyser(tests_dir)
    index = swift_pin_keep.pin_index()
    tokens = swift_test_tokens(root)
    marked_set = set(marked)
    nodeids = sorted(set(trace) | marked_set)
    cases: dict[str, int] = {}
    for nodeid in nodeids:
        cases[group_of(nodeid)] = cases.get(group_of(nodeid), 0) + 1
    trees: dict[str, ast.Module | None] = {}
    rows = []
    for nodeid in nodeids:
        path, cls, name, _ = split_nodeid(nodeid)
        file = root / "host" / path
        static = analyser.reads(file, name, cls)
        record = trace.get(nodeid, {})
        hit = bool(record.get("files"))
        collect_hit = bool(collected.get(path))
        reader = is_reader(hit, static, collect_hit)
        spawned = {s[6:] for s in record.get("spawned", []) if s.startswith("argv0:")}
        runs = bool(analyser.runs_swift(file, name, cls)) or bool(spawned & SWIFT_PROGRAMS)
        kept = (swift_pin_keep.is_pinned(nodeid, index)
                or bool(analyser.byte_pins(file, name, cls))
                or bool(analyser.uses_counts(file, name, cls)))
        if path not in trees:
            try:
                trees[path] = ast.parse(file.read_text(encoding="utf-8"))
            except (OSError, SyntaxError, ValueError):
                trees[path] = None
        tree = trees[path]
        twin = bool(tree is not None and test_symbols(tree, cls, name) & tokens)
        rows.append({
            "nodeid": nodeid,
            "category": classify(reader=reader, kept=kept, runs=runs,
                                 cases=cases[group_of(nodeid)], twin=twin),
            "marked": nodeid in marked_set,
            "reader": reader,
            "static": static,
            "trace_files": record.get("files", []),
            "duration": record.get("duration", 0.0),
        })
    return rows


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=root, capture_output=True,
                          text=True, check=False)
    return done.stdout.strip()


def write_report(out: Path, summary: dict, rows: list[dict], marked: int,
                 meta: dict, compare: list[str]) -> None:
    out.mkdir(parents=True, exist_ok=True)
    over = sum(1 for r in rows if r["marked"] and r["category"] == "N")
    doc = {**meta, "marked": marked, **summary, "over_marked": over,
           "tests": rows}
    (out / "report.json").write_text(json.dumps(doc, indent=1, sort_keys=True),
                                     encoding="utf-8")
    groups: dict[str, dict] = {}
    for row in rows:
        if row["category"] in ("D", "B", "C"):
            g = groups.setdefault(group_of(row["nodeid"]),
                                  {"cat": row["category"], "n": 0, "s": 0.0})
            g["n"] += 1
            g["s"] += row["duration"]
    top = sorted(groups.items(), key=lambda kv: (-kv[1]["n"], kv[0]))[:30]
    files = sorted(summary["per_file"].items(),
                   key=lambda kv: -sum(v for c, v in kv[1].items() if c != "N"))[:40]
    lines = [
        "# Swift-pin audit", "",
        f"- commit `{meta['commit']}`, {meta['date']}",
        f"- tests seen: {len(rows)}; marked `swift_pin`: {marked}; "
        f"**traced readers: {summary['traced_readers']}**; "
        f"marked but not readers: {over}",
        f"- readers' share of suite runtime: "
        f"{summary['runtime_share']['readers_of_suite']:.1%} "
        f"(of {summary['suite_seconds']}s of test time)",
        f"- **target: {summary['target_readers']} readers or fewer** "
        f"(30% fewer than {summary['traced_readers']}): "
        f"{summary['must_go']} must go.", "",
        "| category | tests | runtime share |", "|---|---|---|",
    ]
    meaning = {"A": "keep (invariant / byte pin / UI counts)",
               "R": "runs Swift (keep)", "B": "twin candidate",
               "C": "text-grep candidate", "D": "parametrised sweep",
               "N": "not a reader"}
    for c in CATEGORIES:
        lines.append(f"| {c} {meaning[c]} | {summary['counts'][c]} | "
                     f"{summary['runtime_share']['per_category'][c]:.1%} |")
    removable = summary["counts"]["D"] + summary["counts"]["B"] + summary["counts"]["C"]
    lines += ["", f"Removable from D + B + C alone: {removable} "
              f"({'enough' if removable >= summary['must_go'] else 'NOT enough'} "
              f"for the {summary['must_go']} the target needs; "
              "A and R are never counted).", ""]
    if compare:
        lines += ["## Against the baseline", ""] + [f"- {x}" for x in compare] + [""]
    lines += ["## Top D / B / C groups", "", "| group | cat | tests | seconds |",
              "|---|---|---|---|"]
    lines += [f"| `{k}` | {v['cat']} | {v['n']} | {v['s']:.2f} |" for k, v in top]
    lines += ["", "## Readers per file (top 40)", "",
              "| file | " + " | ".join(CATEGORIES) + " |",
              "|---|" + "---|" * len(CATEGORIES)]
    for name, cats in files:
        lines.append(f"| `{name}` | " + " | ".join(str(cats[c]) for c in CATEGORIES) + " |")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_report(args) -> int:
    root = Path(args.root).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    tests = list(args.tests or [])
    code = run_traced(root, out, tests)
    trace, collected = read_trace(out / "trace")
    if not trace:
        print(f"error: no trace written; see {out / 'pytest.log'}", file=sys.stderr)
        return 2
    marked = collect_marked(root, tests)
    rows = build_rows(root, trace, collected, marked)
    summary = summarise(rows)
    meta = {"date": datetime.date.today().isoformat(),
            "commit": _git(root, "rev-parse", "--short", "HEAD"),
            "pytest_exit": code}
    compare: list[str] = []
    if args.compare:
        base = json.loads(Path(args.compare).read_text(encoding="utf-8"))
        compare = compare_lines(base, summary)
    write_report(out, summary, rows, len(marked), meta, compare)
    print(f"report: {out / 'report.md'} (pytest exit {code})")
    print(f"marked: {len(marked)}  traced_readers: {summary['traced_readers']}  "
          f"counts: {summary['counts']}  target_readers: {summary['target_readers']}")
    for line in compare:
        print(line)
    return 0


def cmd_check(args) -> int:
    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    problems = check_marker(report)
    for line in problems:
        print(line)
    if problems:
        print(f"check-marker: {len(problems)} problem(s)")
        return 1
    print("check-marker: ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    rep = sub.add_parser("report")
    rep.add_argument("--root", default=".")
    rep.add_argument("--out", required=True)
    rep.add_argument("--tests", nargs="*", default=[])
    rep.add_argument("--compare")
    rep.set_defaults(func=cmd_report)
    chk = sub.add_parser("check-marker")
    chk.add_argument("--report", required=True)
    chk.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
