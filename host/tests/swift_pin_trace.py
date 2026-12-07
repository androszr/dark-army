"""Opt-in pytest plugin: which tests really open the apps' Swift.

    DARK_ARMY_SWIFT_PIN_TRACE=<dir> PYTHONPATH=. \\
        .venv/bin/pytest -n auto -p no:cacheprovider -p tests.swift_pin_trace

Inert unless `DARK_ARMY_SWIFT_PIN_TRACE` names a folder. When it does, every
worker process appends JSON lines to `<dir>/trace-<worker>.jsonl`:

- `{"kind": "collect", "module": <nodeid>, "files": [...]}` — app source read
  while a module was being imported (a module-level `SRC = path.read_text()`);
- `{"kind": "test", "nodeid": …, "files": [...], "spawned": [...],
  "duration": <seconds over setup, call and teardown>, "outcome": …}`.

*App source* is any path under `panel/Sources`, `panel/Tests` or `ios/` with
the suffix `.swift` or `.pbxproj`. Reads are seen through `builtins.open` and
`io.open` (what `Path.read_text` / `read_bytes` call, wrapped once each, never
a layer on top of a layer) and through the argv of a spawned process. A
module fixture is built inside the first test's setup, so the trace charges
the read to that test alone — the static rule (`swift_pin_static.py`)
attributes the rest.

The `subprocess.Popen._execute_child` wrapper chains to whatever is installed
and never replaces it (`tests/slow_tier.py` installs its own), carrying the
original's signature so the slow-tier guard still binds its arguments. Every
wrapper is restored at `pytest_unconfigure` when it is still the outermost
one, and goes inert when another wrapper sits above it.

Not collected: no `test_` prefix.
"""
from __future__ import annotations

import builtins
import functools
import io
import json
import os
import subprocess
import threading
from pathlib import Path

ENV = "DARK_ARMY_SWIFT_PIN_TRACE"
ROOT = Path(__file__).resolve().parents[2]
_SUFFIXES = (".swift", ".pbxproj")
_APP_FOLDERS = tuple(str(ROOT / p) + os.sep
                     for p in ("panel/Sources", "panel/Tests", "ios"))

_lock = threading.RLock()
_state: dict = {"on": False, "dir": None, "current": None, "phase": None,
                "collecting": None, "guard": threading.local()}
_per_test: dict[str, dict] = {}
_collected: dict[str, set] = {}
_patched: dict = {}


def app_source(path) -> str | None:
    """The repo-relative path when `path` is app source, else `None`."""
    try:
        text = os.fspath(path)
    except TypeError:
        return None
    if not isinstance(text, str) or not text.endswith(_SUFFIXES):
        return None
    full = os.path.abspath(text)
    if full.startswith(_APP_FOLDERS):
        return os.path.relpath(full, ROOT)
    return None


def _note(path, spawned: bool = False) -> None:
    if not _state["on"]:
        return
    rel = app_source(path)
    if rel is None:
        return
    with _lock:
        nodeid = _state["current"]
        if nodeid is not None:
            entry = _per_test.setdefault(nodeid, {"files": set(), "spawned": set()})
            entry["spawned" if spawned else "files"].add(rel)
        elif _state["collecting"] is not None:
            _collected.setdefault(_state["collecting"], set()).add(rel)


def _opener(original):
    @functools.wraps(original)
    def traced_open(file, *args, **kwargs):
        guard = _state["guard"]
        if _state["on"] and not getattr(guard, "busy", False):
            guard.busy = True
            try:
                _note(file)
            finally:
                guard.busy = False
        return original(file, *args, **kwargs)
    traced_open._swift_pin_trace = True
    return traced_open


def _spawner(original):
    @functools.wraps(original)
    def execute_child(self, args, *rest, **kwargs):
        if _state["on"]:
            try:
                items = [args] if isinstance(args, (str, bytes, os.PathLike)) \
                    else list(args)
                for item in items:
                    if isinstance(item, (str, os.PathLike)):
                        _note(item, spawned=True)
                if items:
                    first = os.path.basename(os.fsdecode(items[0]))
                    with _lock:
                        nodeid = _state["current"]
                        if nodeid is not None:
                            _per_test.setdefault(
                                nodeid, {"files": set(), "spawned": set()}
                            )["spawned"].add(f"argv0:{first}")
            except (TypeError, ValueError):
                pass
        return original(self, args, *rest, **kwargs)
    execute_child._swift_pin_trace = True
    return execute_child


def _worker() -> str:
    return os.environ.get("PYTEST_XDIST_WORKER", "main")


def _write(record: dict) -> None:
    folder = _state["dir"]
    if folder is None:
        return
    line = json.dumps(record, sort_keys=True)
    guard = _state["guard"]
    guard.busy = True
    try:
        with _patched["real_open"](
                os.path.join(folder, f"trace-{_worker()}.jsonl"), "a",
                encoding="utf-8") as handle:
            handle.write(line + "\n")
    finally:
        guard.busy = False


def pytest_configure(config):
    folder = os.environ.get(ENV)
    if not folder:
        return
    os.makedirs(folder, exist_ok=True)
    _state.update(on=True, dir=folder)
    _patched["real_open"] = builtins.open
    _patched["builtins.open"] = builtins.open
    _patched["io.open"] = io.open
    _patched["execute_child"] = subprocess.Popen._execute_child
    builtins.open = _opener(builtins.open)
    io.open = _opener(io.open)
    subprocess.Popen._execute_child = _spawner(subprocess.Popen._execute_child)
    _patched["mine"] = (builtins.open, io.open,
                        subprocess.Popen._execute_child)


def pytest_unconfigure(config):
    if not _state["on"]:
        return
    _state["on"] = False
    mine_open, mine_io, mine_spawn = _patched["mine"]
    if builtins.open is mine_open:
        builtins.open = _patched["builtins.open"]
    if io.open is mine_io:
        io.open = _patched["io.open"]
    if subprocess.Popen._execute_child is mine_spawn:
        subprocess.Popen._execute_child = _patched["execute_child"]
    # A wrapper installed above ours stays, calling ours: `on` is False, so
    # ours only forwards.


def pytest_collectstart(collector):
    if _state["on"] and type(collector).__name__ == "Module":
        with _lock:
            _state["collecting"] = collector.nodeid


def pytest_collectreport(report):
    if not _state["on"]:
        return
    with _lock:
        module = _state["collecting"]
        _state["collecting"] = None
        files = _collected.pop(module, None) if module else None
    if module and files:
        _write({"kind": "collect", "module": module, "files": sorted(files)})


def pytest_runtest_protocol(item, nextitem):
    if _state["on"]:
        with _lock:
            _state["current"] = item.nodeid
            _per_test.pop(item.nodeid, None)
            _per_test[item.nodeid] = {"files": set(), "spawned": set(),
                                      "duration": 0.0, "outcome": "passed"}
    return None


def pytest_runtest_logreport(report):
    if not _state["on"]:
        return
    with _lock:
        entry = _per_test.get(report.nodeid)
        if entry is None:
            return
        entry["duration"] = entry.get("duration", 0.0) + float(report.duration)
        if report.outcome != "passed" and entry.get("outcome") == "passed":
            entry["outcome"] = report.outcome
        if report.when != "teardown":
            return
        _per_test.pop(report.nodeid, None)
        if _state["current"] == report.nodeid:
            _state["current"] = None
    _write({
        "kind": "test", "nodeid": report.nodeid,
        "files": sorted(entry["files"]), "spawned": sorted(entry["spawned"]),
        "duration": round(entry["duration"], 6), "outcome": entry["outcome"],
    })
