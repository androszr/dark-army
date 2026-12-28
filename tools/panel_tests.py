#!/usr/bin/env python3
"""Run the panel's whole test suite in several processes at once.

`swift test` runs every test in one process, one after another. On 26 Dec 2026
that was 305 seconds for 3072 tests, and 196 of them, the ones that open a
real window and wait for it to settle, were nearly all of it. The same tests
in separate `xctest` processes wait at the same time instead.

    cd panel && swift build --build-tests && python3 ../tools/panel_tests.py

Nothing is skipped, retried or excused. The list comes from the built bundle
(`swift test list`), each test is given to exactly one process, and the run
fails unless every listed test reported exactly one result and every process
ended well. `Tests/slow-tests.json` holds the seconds of the slow tests and
only balances the processes: a test missing from it still runs.
`--write-times` rewrites it from the run it just made.

`--only <Class>...` runs those test classes alone, for a fix in hand; it is
never the whole suite, and a class the bundle does not hold is an error.

Exit 0: every test ran and none failed. 1: anything else.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PANEL = Path(__file__).resolve().parent.parent / "panel"
TIMES = PANEL / "Tests" / "slow-tests.json"
#: What SwiftPM calls the bundle: the target's name now, the package's before.
BUNDLES = ("BobPanelTests.xctest", "BobPanelPackageTests.xctest")
#: What a test that is not in the times file is taken to need.
ORDINARY = 0.004
#: Tests at least this slow are kept in the times file.
SLOW = 0.1
WORKERS = 8
#: One process with no result for this long is ended: the run has failed.
SILENT = 180.0
PROGRESS_EVERY = 10.0

RESULT = re.compile(
    r"Test Case '-\[(\S+) (\S+)\]' (passed|failed|skipped) \((\d+\.\d+) seconds\)")
LISTED = re.compile(r"^[A-Za-z_]\w*\.[A-Za-z_]\w*/[A-Za-z_]\w*$")


def split(tests, times, workers):
    """`workers` lists holding every test once, the longest given out first,
    each to the process with the least to do. Pure, and the same every time."""
    loads = [0.0] * max(1, min(workers, len(tests) or 1))
    parts = [[] for _ in loads]
    for test in sorted(tests, key=lambda t: (-times.get(t, ORDINARY), t)):
        least = loads.index(min(loads))
        loads[least] += times.get(test, ORDINARY)
        parts[least].append(test)
    return [sorted(p) for p in parts]


def only(tests, classes):
    """`(the tests of these classes, the classes nobody has)`."""
    owner = {t: t.split("/", 1)[0].rsplit(".", 1)[-1] for t in tests}
    wanted = set(classes)
    return ([t for t in tests if owner[t] in wanted],
            sorted(wanted - set(owner.values())))


def verdict(tests, results, codes, shares=()):
    """What is wrong with a finished run, as sentences; empty when nothing is.
    `results` is `[(test, outcome, seconds)]`, `codes` each process's exit and
    `shares` its tests: one that died with some of them open says so."""
    wrong = []
    seen = {}
    for test, outcome, _seconds in results:
        seen[test] = seen.get(test, 0) + 1
        if outcome == "failed":
            wrong.append(f"failed: {test}")
    listed = set(tests)
    wrong += [f"no result: {t}" for t in sorted(listed - set(seen))]
    wrong += [f"not in the list: {t}" for t in sorted(set(seen) - listed)]
    wrong += [f"ran {n} times: {t}" for t, n in sorted(seen.items()) if n > 1]
    for i, code in enumerate(codes):
        if code != 0:
            left = i < len(shares) and not set(shares[i]) <= set(seen)
            wrong.append(f"process {i + 1} ended with code {code}"
                         + (" before its last test" if left else ""))
    if not tests:
        wrong.append("the built bundle lists no test")
    return wrong


def load_times(path=TIMES):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in data.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def swift(args, scratch):
    where = ["--scratch-path", scratch] if scratch else []
    return subprocess.run(["swift", *args, *where], cwd=PANEL, text=True,
                          stdout=subprocess.PIPE, check=True).stdout


class Part(threading.Thread):
    """One `xctest` process and what it reported."""

    def __init__(self, number, tests, bundle, logs):
        super().__init__(daemon=True)
        self.number, self.tests, self.bundle = number, tests, bundle
        self.log = Path(logs) / f"part-{number}.log"
        self.results, self.code = [], None
        self.heard = time.monotonic()
        self.process = None

    def run(self):
        with open(self.log, "w", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                ["xcrun", "xctest", "-XCTest", ",".join(self.tests),
                 str(self.bundle)],
                cwd=PANEL, text=True, errors="replace",
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            for line in self.process.stdout:
                self.heard = time.monotonic()
                log.write(line)
                found = RESULT.search(line)
                if found:
                    owner, name, outcome, seconds = found.groups()
                    self.results.append(
                        (f"{owner}/{name}", outcome, float(seconds)))
            self.code = self.process.wait()


def skip_lines(log):
    """The tests of one log that left themselves out, each with its reason."""
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    return [ln.split(": ", 1)[-1] for ln in text.splitlines()
            if "] : Test skipped" in ln]


def failure_lines(log):
    """The assertion lines of one log, for whoever has to fix them."""
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    return [ln for ln in text.splitlines()
            if ": error: " in ln or "Fatal error" in ln or "' failed (" in ln]


def main(argv=None):
    ask = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ask.add_argument("--workers", type=int, default=WORKERS)
    ask.add_argument("--scratch-path", default="",
                     help="the build folder, when it is not panel/.build")
    ask.add_argument("--write-times", action="store_true")
    ask.add_argument("--only", nargs="+", default=[], metavar="CLASS",
                     help="run these test classes alone")
    given = ask.parse_args(argv)

    listing = swift(["test", "list", "--skip-build"], given.scratch_path)
    tests = sorted({ln.strip() for ln in listing.splitlines()
                    if LISTED.match(ln.strip())})
    if given.only:
        tests, unknown = only(tests, given.only)
        if unknown:
            print(f"panel tests: no such test class: {', '.join(unknown)}")
            return 1
    folder = swift(["build", "--show-bin-path"], given.scratch_path).strip()
    places = [Path(folder.splitlines()[-1]) / name for name in BUNDLES]
    bundle = next((p for p in places if p.exists()), None)
    if bundle is None:
        print(f"panel tests: no built test bundle in {places[0].parent}; run"
              " `swift build --build-tests` first")
        return 1
    logs = tempfile.mkdtemp(prefix="panel-tests-")
    began = time.monotonic()
    parts = [Part(i + 1, p, bundle, logs) for i, p in enumerate(
        split(tests, load_times(), given.workers)) if p]
    print(f"panel tests: {len(tests)} tests in {len(parts)} processes"
          f" — logs in {logs}", flush=True)
    for part in parts:
        part.start()
    said = began
    try:
        while any(p.is_alive() for p in parts):
            time.sleep(0.2)
            now = time.monotonic()
            for part in parts:
                if part.is_alive() and part.process \
                        and now - part.heard > SILENT:
                    print(f"panel tests: process {part.number} said nothing"
                          f" for {SILENT:.0f}s and was ended", flush=True)
                    part.process.kill()
                    part.heard = now
            if now - said >= PROGRESS_EVERY:
                said = now
                done = sum(len(p.results) for p in parts)
                print(f"panel tests: {done} of {len(tests)} after"
                      f" {now - began:.0f}s", flush=True)
    finally:
        for part in parts:
            if part.process and part.process.poll() is None:
                part.process.kill()

    results = [r for p in parts for r in p.results]
    wrong = verdict(tests, results, [p.code for p in parts],
                    [p.tests for p in parts])
    for part in parts:
        if part.code != 0 or any(o == "failed" for _t, o, _s in part.results):
            for line in failure_lines(part.log):
                print(line)
        for line in skip_lines(part.log):
            print(f"panel skip: {line}")
    for line in wrong:
        print(f"panel tests: {line}")
    # For the test budget's time rule (`tools/suite_budget.py`): every class's
    # seconds, and each test slow enough to be priced on its own.
    held = {}
    for test, _outcome, seconds in results:
        owner, _, name = test.split(".", 1)[-1].partition("/")
        entry = held.setdefault(owner, [0.0, 0])
        entry[0] += seconds
        entry[1] += 1
        if seconds >= 0.02:
            print(f"panel time: {owner} {name} {seconds:.3f}")
    for owner, (seconds, count) in sorted(held.items()):
        print(f"panel class: {owner} {seconds:.3f} {count}")
    took = time.monotonic() - began
    skipped = sum(1 for _t, o, _s in results if o == "skipped")
    failed = sum(1 for _t, o, _s in results if o == "failed")
    print(f"Executed {len(results)} tests, with {skipped} tests skipped and"
          f" {failed} failures in {took:.1f} seconds"
          f" ({sum(s for _t, _o, s in results):.0f} one after another)")
    if given.write_times and not wrong and not given.only:
        slow = {t: round(s, 1) for t, _o, s in sorted(results) if s >= SLOW}
        TIMES.write_text(json.dumps(slow, indent=0) + "\n", encoding="utf-8")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
