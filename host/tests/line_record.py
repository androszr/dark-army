"""Opt-in pytest plugin: what each test runs, for the sealed fault check.

    DARK_ARMY_LINE_RECORD=<dir> .venv/bin/pytest -n 6 -p no:cacheprovider

Nothing at all without the variable: `conftest.py` does not even import this
file, and loaded by hand (`-p tests.line_record`) it takes no monitoring tool,
installs no hook and writes nothing. With it (Python 3.12 or later), every
process that runs tests appends one JSON line a test to
`<dir>/lines-<worker>.jsonl` (`main` without xdist) and takes the variable
out of its environment, so a pytest that a test starts records nothing:

- `id` — the node id; `outcome` — `passed`, `failed` or `skipped`;
  `seconds` — over setup, call and teardown;
- `rows` — the position of each table row, `callspec.indices`;
- `lines` — `{repo-relative product file: [line, …]}`;
- `jumps` — `{file: [[from line, to line], …]}`, the branches and jumps taken;
- `program` — it started a program. What that program runs is not seen, so
  such a test is no candidate for removal;
- `files` — the repo files it opened for reading, imports left out.

*Product* is the code under `PRODUCT`. A line run while a module is imported,
outside any test, is nobody's and is not written. What a fixture wider than
one test ran, read or started is credited to every test whose fixtures
include it, not only to the first, which built it; its teardown lands on the
last. A fixture fetched by name alone (`getfixturevalue`) is credited only to
the test that built it.

Not collected: no `test_` prefix.
"""
from __future__ import annotations

import bisect
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

ENV = "DARK_ARMY_LINE_RECORD"
TOOL_NAME = "dark-army-line-record"
ROOT = os.path.realpath(Path(__file__).resolve().parents[2])
PRODUCT = ("host/dark_army_daemon/", "host/dark_army_menubar/", "tools/",
           ".claude/skills/")
_UNREAD = ("host/.venv/", ".git/")
_STARTS = frozenset({"subprocess.Popen", "os.system", "os.posix_spawn",
                     "os.spawn", "os.fork", "os.forkpty", "os.exec",
                     "pty.spawn"})
_WRITING = os.O_WRONLY | os.O_RDWR


class _Bucket:
    """What ran between two points: a test, or a wide fixture's setup."""

    def __init__(self):
        self.lines: set = set()
        self.jumps: set = set()
        self.files: set = set()
        self.program = False

    def add(self, other: "_Bucket") -> None:
        self.lines |= other.lines
        self.jumps |= other.jumps
        self.files |= other.files
        self.program = self.program or other.program


class _Record:
    def __init__(self, folder: str):
        self.folder = folder
        self.tool = None
        self.stack: list = []
        self.fixtures: dict = {}
        self.paths: dict = {}
        self.offsets: dict = {}
        self.destinations: dict = {}
        self.outcomes: dict = {}
        self.handle = None
        self.guard = threading.local()

    # --- where a file is ----------------------------------------------------

    def relative(self, name: str) -> "str | None":
        """`name` under the checkout, or `None`."""
        try:
            return self.paths[name]
        except KeyError:
            pass
        found = None
        if not name.startswith("<"):
            full = os.path.realpath(name)
            if full.startswith(ROOT + os.sep):
                found = full[len(ROOT) + 1:]
        self.paths[name] = found
        return found

    def product(self, code) -> "str | None":
        rel = self.relative(code.co_filename)
        return rel if rel is not None and rel.startswith(PRODUCT) else None

    def line_of(self, code, offset: int) -> "int | None":
        held = self.offsets.get(id(code))
        if held is None:
            rows = list(code.co_lines())
            # The code object is held so its id is never handed out again.
            held = (code, [r[0] for r in rows], [r[2] for r in rows])
            self.offsets[id(code)] = held
        at = bisect.bisect_right(held[1], offset) - 1
        return held[2][at] if at >= 0 else None

    # --- sys.monitoring -----------------------------------------------------

    def on_line(self, code, line):
        rel = self.product(code)
        if rel is not None and self.stack:
            self.stack[-1].lines.add((rel, line))
        return sys.monitoring.DISABLE

    def _jumped(self, code, source, destination) -> bool:
        rel = self.product(code)
        if rel is None:
            return False
        if self.stack:
            start = self.line_of(code, source)
            end = self.line_of(code, destination)
            if start is not None and end is not None:
                self.stack[-1].jumps.add((rel, start, end))
        return True

    def on_jump(self, code, source, destination):
        """A jump, or one side of a branch: it has one place to go."""
        self._jumped(code, source, destination)
        return sys.monitoring.DISABLE

    def on_branch(self, code, source, destination):
        """Python 3.12's one event for both sides: switching it off after the
        first side would hide the second, so wait until both were taken."""
        if not self._jumped(code, source, destination):
            return sys.monitoring.DISABLE
        seen = self.destinations.setdefault((id(code), source), set())
        seen.add(destination)
        return sys.monitoring.DISABLE if len(seen) > 1 else None

    def restart(self) -> None:
        self.destinations.clear()
        sys.monitoring.restart_events()

    def start(self) -> None:
        monitoring = sys.monitoring
        for tool in (4, 3):
            if monitoring.get_tool(tool) is None:
                break
        else:
            raise pytest.UsageError(f"{ENV}: no free monitoring tool")
        monitoring.use_tool_id(tool, TOOL_NAME)
        self.tool = tool
        events = monitoring.events
        wanted = [(events.LINE, self.on_line), (events.JUMP, self.on_jump)]
        if hasattr(events, "BRANCH_LEFT"):
            wanted += [(events.BRANCH_LEFT, self.on_jump),
                       (events.BRANCH_RIGHT, self.on_jump)]
        else:
            wanted.append((events.BRANCH, self.on_branch))
        mask = 0
        for event, callback in wanted:
            monitoring.register_callback(tool, event, callback)
            mask |= event
        monitoring.set_events(tool, mask)

    def stop(self) -> None:
        if self.tool is not None:
            sys.monitoring.set_events(self.tool, 0)
            sys.monitoring.free_tool_id(self.tool)
            self.tool = None
        if self.handle is not None:
            self.handle.close()
            self.handle = None

    # --- programs started and files read ------------------------------------

    def audit(self, event: str, args: tuple) -> None:
        if not self.stack or self.tool is None:
            return
        if event in _STARTS:
            self.stack[-1].program = True
            return
        if event != "open" or getattr(self.guard, "busy", False):
            return
        self.guard.busy = True
        try:
            path, mode, flags = args[0], args[1], args[2]
            if isinstance(mode, str):
                if any(c in mode for c in "wax+"):
                    return
            elif (flags or 0) & _WRITING:
                return
            if isinstance(path, int):
                return
            # An import's own read of a module says nothing about the test.
            if sys._getframe(1).f_code.co_filename.startswith("<frozen importlib"):
                return
            rel = self.relative(os.path.abspath(os.fsdecode(path)))
            if (rel is not None and not rel.startswith(_UNREAD)
                    and not rel.endswith(".pyc")):
                self.stack[-1].files.add(rel)
        except Exception:  # an audit hook that raises breaks the open itself
            return
        finally:
            self.guard.busy = False

    # --- writing ------------------------------------------------------------

    def write(self, row: dict) -> None:
        if self.handle is None:
            worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
            self.handle = open(os.path.join(self.folder, f"lines-{worker}.jsonl"),
                               "a", encoding="utf-8")
        self.handle.write(json.dumps(row, sort_keys=True) + "\n")
        self.handle.flush()


#: The one recording of this process, or `None` when nothing was asked for.
_record: "_Record | None" = None
_hooked = False


def _audit(event, args):
    if _record is not None:
        _record.audit(event, args)


def pytest_configure(config):
    global _record, _hooked
    folder = os.environ.get(ENV)
    if not folder or _record is not None:
        return
    if (getattr(config.option, "numprocesses", None)
            and not hasattr(config, "workerinput")):
        return  # the xdist controller runs no test; its workers inherit ENV
    # Taken: a pytest that a test starts must not record into the same folder.
    del os.environ[ENV]
    if not hasattr(sys, "monitoring"):
        raise pytest.UsageError(f"{ENV} needs Python 3.12 or later")
    folder = os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    record = _Record(folder)
    record.start()
    _record = record
    if not _hooked:  # an audit hook cannot be removed; it goes quiet instead
        sys.addaudithook(_audit)
        _hooked = True


def pytest_unconfigure(config):
    global _record
    if _record is not None:
        _record.stop()
        _record = None


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    record = _record
    if record is None:
        return (yield)
    bucket = _Bucket()
    record.stack = [bucket]
    record.outcomes.clear()
    record.restart()
    began = time.perf_counter()
    try:
        return (yield)
    finally:
        seconds = time.perf_counter() - began
        record.stack = []
        info = getattr(item, "_fixtureinfo", None)
        for definitions in getattr(info, "name2fixturedefs", {}).values():
            for definition in definitions:
                held = record.fixtures.get(definition)
                if held is not None:
                    bucket.add(held)
        record.write(_row(item, record, bucket, seconds))


def _row(item, record: _Record, bucket: _Bucket, seconds: float) -> dict:
    lines: dict = {}
    for rel, line in bucket.lines:
        lines.setdefault(rel, []).append(line)
    jumps: dict = {}
    for rel, start, end in bucket.jumps:
        jumps.setdefault(rel, []).append([start, end])
    callspec = getattr(item, "callspec", None)
    outcomes = set(record.outcomes.values())
    return {
        "id": item.nodeid,
        "outcome": next((o for o in ("failed", "skipped") if o in outcomes), "passed"),
        "seconds": round(seconds, 6),
        "rows": dict(getattr(callspec, "indices", {}) or {}),
        "lines": {rel: sorted(found) for rel, found in sorted(lines.items())},
        "jumps": {rel: sorted(found) for rel, found in sorted(jumps.items())},
        "program": bucket.program,
        "files": sorted(bucket.files),
    }


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(fixturedef, request):
    record = _record
    if record is None or not record.stack or fixturedef.scope == "function":
        return (yield)
    bucket = _Bucket()
    record.stack.append(bucket)
    record.restart()  # lines the test already ran must be seen again here
    try:
        return (yield)
    finally:
        record.stack.pop()
        record.stack[-1].add(bucket)
        record.fixtures.setdefault(fixturedef, _Bucket()).add(bucket)
        record.restart()


def pytest_runtest_logreport(report):
    if _record is not None and report.outcome != "passed":
        _record.outcomes[report.when] = report.outcome
