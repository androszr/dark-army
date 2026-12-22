"""Today's spend stays today's spend: across a restart, during a day and in
the seconds before the history store opens. Temporary folders only."""

from __future__ import annotations

import datetime as dt
import json
import os
import stat
import types

import pytest

from dark_army_daemon import agent_wakes, daemon as daemon_mod, paths, spend_today
from dark_army_daemon import transcript_scan
from dark_army_daemon.history import HistoryStore


def _turn_line(mid, ts=None, output=100_000):
    ts = ts or dt.datetime.now(dt.timezone.utc)
    return json.dumps({
        "type": "assistant", "sessionId": "s-" + mid,
        "timestamp": ts.isoformat(),
        "message": {"id": mid, "model": "claude-opus-4-8",
                    "usage": {"output_tokens": output}}}) + "\n"


def _write(folder, name, mid, output=100_000, mtime=None):
    path = folder / "-repo" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        handle.write(_turn_line(mid, output=output))
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


class Machine:
    def __init__(self, tmp_path):
        self.main = tmp_path / "main" / "projects"
        self.other = tmp_path / "other" / "projects"
        self.main.mkdir(parents=True)
        self.other.mkdir(parents=True)
        self.db = tmp_path / "history.db"

    def daemon(self, open_store=True):
        d = types.SimpleNamespace(launch_accounts=[
            {"config_dir": str(self.other.parent)}])
        for name in ("_spend_refresh", "spend_snapshot"):
            setattr(d, name, types.MethodType(
                getattr(daemon_mod.BobDaemon, name), d))
        if open_store:
            d._history = HistoryStore(self.db)
            d._history.connect()
        return d

    def scan(self, d):
        transcript_scan.scan(d._history, self.main, extra_dirs=[self.other])
        d.__dict__.pop("_spend_at", None)
        d._spend_refresh()
        return d.spend_snapshot()


@pytest.fixture
def machine(tmp_path):
    return Machine(tmp_path)


def test_today_is_the_same_after_restart(machine):
    _write(machine.main, "a", "m1")
    _write(machine.other, "b", "m2")
    d = machine.daemon()
    first = machine.scan(d)
    assert first["today_usd"] > 0 and first["today_turns"] == 2
    d._history.close()
    again = machine.daemon()
    again._spend_refresh()
    assert again.spend_snapshot()["today_usd"] == first["today_usd"]
    assert machine.scan(again)["today_usd"] == first["today_usd"]


def test_today_never_falls_through_scans_and_restarts(machine):
    d = machine.daemon()
    seen = []
    for n in range(6):
        folder = machine.main if n % 2 else machine.other
        _write(folder, f"f{n % 3}", f"m{n}")
        seen.append(machine.scan(d)["today_usd"])
        d._history.close()
        d = machine.daemon(open_store=False)
        seen.append(d.spend_snapshot()["today_usd"])
        d._history = HistoryStore(machine.db)
        d._history.connect()
        d._spend_refresh()
        seen.append(d.spend_snapshot()["today_usd"])
    assert seen == sorted(seen) and seen[-1] > seen[0]


def test_before_the_store_opens_the_remembered_figure_is_shown(machine):
    _write(machine.other, "b", "m2")
    d = machine.daemon()
    first = machine.scan(d)
    early = machine.daemon(open_store=False).spend_snapshot()
    assert early["available"] is True and early["counting"] is True
    assert early["today_usd"] == first["today_usd"]
    assert stat.S_IMODE(paths.SPEND_LAST_PATH.stat().st_mode) == 0o600


@pytest.mark.parametrize("content", [
    None, "{broken", "[]",
    json.dumps({"day": "2000-01-01", "today_usd": 9.0, "today_turns": 1,
                "days": [], "priced": "api"}),
])
def test_without_todays_figure_the_start_is_unavailable(machine, content):
    if content is not None:
        paths.SPEND_LAST_PATH.write_text(content)
    d = machine.daemon(open_store=False)
    assert d.spend_snapshot() == {"available": False}


def test_the_live_fleet_figure_never_reaches_the_section(machine):
    d = machine.daemon(open_store=False)
    d.fleet_figures = {"cost_usd": 253.0}
    d._spend_refresh()
    assert d.spend_snapshot() == {"available": False}


def test_counting_until_todays_other_account_files_are_read(machine, monkeypatch):
    d = machine.daemon()
    _write(machine.other, "b", "m2")
    d._spend_refresh()
    assert d.spend_snapshot()["counting"] is True
    assert machine.scan(d)["counting"] is False


def test_todays_files_are_read_before_older_ones_whatever_the_cap(
        machine, monkeypatch):
    monkeypatch.setattr(transcript_scan, "EXTRA_FILES_PER_PASS", 1)
    old = dt.datetime.now().timestamp() - 5 * 86400
    for n in range(3):
        _write(machine.other, f"old{n}", f"o{n}", mtime=old + n)
    for n in range(2):
        _write(machine.other, f"new{n}", f"n{n}")
    d = machine.daemon()
    assert machine.scan(d)["counting"] is False
    read = sorted(os.path.basename(p) for p in d._history.scan_positions()
                  if p.endswith(".jsonl"))
    assert read == ["new0.jsonl", "new1.jsonl"]
    assert not d._history.scan_mark(agent_wakes.MARK_CAUGHT_UP)


def test_compose_says_whether_it_is_still_counting():
    today = dt.date(2026, 12, 22)
    assert spend_today.compose([], today)["counting"] is False
    assert spend_today.compose([], today, counting=True)["counting"] is True
