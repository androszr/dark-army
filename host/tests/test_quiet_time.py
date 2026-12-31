"""The quiet-time rule, its choices, the table of what starts by itself and the
last gate in front of a new process (`docs/quiet-time.md`)."""

import ast
import asyncio
import inspect
import json
import re
import textwrap
import time
from datetime import datetime
from pathlib import Path

import pytest

from dark_army_daemon import dispatch, paths, ptyhost, quiet_time, steering
from dark_army_daemon.daemon import BobDaemon
from dark_army_menubar.hooks import NOTIFY_SCRIPT

DAEMON = Path(quiet_time.__file__).parent


def test_a_damaged_past_or_far_future_record_is_not_quiet():
    hook: dict = {"__name__": "notify"}
    exec(compile(NOTIFY_SCRIPT, "dark-army-notify", "exec"), hook)
    now = 1_000_000.0
    good = {"version": 1, "id": "q", "start": now - 60, "until": now + 3600}
    rows = [
        (good, True),
        (dict(good, a_newer_key=1), True),
        (None, False),
        (dict(good, start="soon"), False),
        (dict(good, until=float("nan")), False),
        (dict(good, until=now), False),
        (dict(good, until=now + 25 * 3600), False),
    ]
    for record, quiet in rows:
        assert quiet_time.active(record, now) is quiet, record
        assert hook["_quiet_active"](record, now) is quiet, record


def test_every_choice_ends_at_the_right_local_instant(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Warsaw")
    time.tzset()
    try:
        def at(*args):
            return time.mktime(datetime(*args).timetuple())

        rows = [
            ("2h", at(2026, 12, 30, 23, 0), "", "",
             at(2026, 12, 30, 23, 0), at(2026, 12, 31, 1, 0)),
            # Across both clock changes the end is the wall clock's 08:00.
            ("morning", at(2027, 3, 27, 20, 0), "", "",
             at(2027, 3, 27, 20, 0), at(2027, 3, 28, 8, 0)),
            ("morning", at(2026, 10, 24, 20, 0), "", "",
             at(2026, 10, 24, 20, 0), at(2026, 10, 25, 8, 0)),
            ("between", at(2026, 12, 30, 20, 0), "22:00", "06:00",
             at(2026, 12, 30, 22, 0), at(2026, 12, 31, 6, 0)),
            ("between", at(2026, 12, 31, 1, 0), "22:00", "06:00",
             at(2026, 12, 31, 1, 0), at(2026, 12, 31, 6, 0)),
        ]
        for choice, now, start, end, want_start, want_until in rows:
            assert quiet_time.until_from(choice, now, start, end) == (
                want_start, want_until), (choice, now)
        # Just after 08:00 before the longer day: still a time that is believed.
        early = at(2026, 10, 24, 8, 10)
        start, until = quiet_time.until_from("morning", early)
        assert quiet_time.active({"start": start, "until": until}, early)
        assert quiet_time.until_from("morning", at(2027, 3, 27, 20, 0))[1] \
            - at(2027, 3, 27, 20, 0) == 11 * 3600
        assert quiet_time.until_from(
            "between", at(2026, 12, 30, 20, 0), "25:00", "06:00") is None
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


SPAWNS = ("create_subprocess_exec", "create_subprocess_shell", "Popen")


def _starters_in_the_code() -> set:
    found = set(re.findall(
        r"self\.(_flush\w+|_settle\w+|_close\w+|_\w+_tick)",
        _code(BobDaemon._push_agents_snapshot)))
    found |= set(re.findall(r"create_task\(self\.(\w+)\(", _code(BobDaemon.run)))
    for path in DAEMON.glob("*.py"):
        text = path.read_text()
        calls = [at for at, line in enumerate(text.splitlines(), 1)
                 if any(f".{name}(" in line for name in SPAWNS)]
        if calls:    # parsing and walking every module took two seconds
            found |= {f"{path.stem}.{name}"
                      for name in _functions_around(ast.parse(text), calls)}
    return found | {f"steer:{kind}" for kind in steering.KINDS}


def _functions_around(node, calls):
    for child in ast.iter_child_nodes(node):
        if hasattr(child, "lineno") and not any(
                child.lineno <= at <= child.end_lineno for at in calls):
            continue
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield child.name
        yield from _functions_around(child, calls)


def _code(function) -> str:
    """Its code alone: no comment, and every call on one line."""
    return ast.unparse(ast.parse(textwrap.dedent(inspect.getsource(function))))


def test_the_table_of_starters_matches_the_code():
    table = quiet_time.STARTERS
    assert set(table) == _starters_in_the_code()
    assert set(table.values()) == {"held", "runs"}


def test_a_new_process_is_refused_unless_the_person_asked(tmp_path,
                                                          monkeypatch):
    path = tmp_path / "quiet-time.json"
    monkeypatch.setattr(paths, "QUIET_TIME_PATH", path)
    path.write_text(json.dumps({"id": "q", "start": time.time() - 1,
                                "until": time.time() + 600}))
    started = []

    class Host:
        async def start(self, where, argv, name, **kw):
            started.append(name)
            return True, name, 1

    monkeypatch.setattr(ptyhost, "current", lambda: Host())
    for spawn in (dispatch.spawn_local, dispatch.spawn_terminal_app):
        ok, detail, pid = asyncio.run(spawn(str(tmp_path), ["claude"], "no"))
        assert (ok, pid) == (False, None)
        assert detail.startswith("Quiet until ")
    ok, _, _ = asyncio.run(dispatch.spawn_local(
        str(tmp_path), ["claude"], "mine", quiet_ok=True))
    assert ok and started == ["mine"]
