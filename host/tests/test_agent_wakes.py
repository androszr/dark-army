"""What wakes the Chief Agent and the Leads, and what it costs.

Every folder here is a temporary one: nothing reads `~/.claude*`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import importlib.util
import json
import sqlite3
import types
from pathlib import Path

import pytest

from dark_army_daemon import agent_wakes, chief, daemon as daemon_mod
from dark_army_daemon import analytics_review, limit_resume
from dark_army_daemon.history import HistoryStore
from dark_army_daemon.transcript_scan import scan

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "agent_wakes.jsonl"


def _lines():
    """The fixture, with a hand-off's opening as `chief` writes it now."""
    head = chief.delegation_text("mission", "|").partition("|")[0]
    return FIXTURE.read_text().replace(
        "{HANDOFF_HEAD}", head).splitlines(keepends=True)


def _wakes():
    return {w["uuid"]: w["cause"] for w in agent_wakes.parse_wakes(_lines())}


@pytest.fixture
def store(tmp_path):
    s = HistoryStore(tmp_path / "history.db")
    s.connect()
    yield s
    s.close()


def _ts(day="2026-12-22", hour=10, minute=0):
    return dt.datetime.fromisoformat(f"{day}T{hour:02d}:{minute:02d}:00").timestamp()


def _wake(store, sid, cause, ts, uuid=None):
    store.add_agent_wake(uuid=uuid or f"{sid}-{cause}-{ts}", session_id=sid,
                         ts=ts, cause=cause)


def _turn(store, sid, ts, mid, read=1_000_000, out=1000, **kw):
    store.add_turn(sid, ts, message_id=mid, model="claude-opus-4-8",
                   cache_read=read, output_tokens=out, provider="claude", **kw)


def _report(store, day="2026-12-22"):
    return agent_wakes.fold(*store.agent_wakes(day), day=day)


@pytest.mark.parametrize("uuid,cause", [
    ("u1", "briefing"), ("u2", "handoff"), ("u3", "milestone"),
    ("u4", "queue_answer"), ("u5", "timer"), ("u6", "background"),
    ("u7", "helper"), ("u8", "peer"), ("u9", "person"), ("u10", "other"),
    ("u11", "timer"), ("u12", "timer"), ("u13", "helper"),
])
def test_each_message_that_starts_a_turn_has_its_cause(uuid, cause):
    assert _wakes()[uuid] == cause


def test_what_does_not_start_a_turn_starts_none():
    assert sorted(_wakes(), key=lambda u: int(u[1:])) == [
        f"u{n}" for n in range(1, 14)]


def test_the_persons_answers_on_his_own_chat_are_queue_answers():
    for text in (chief.next_answer_text("q", "a"),
                 chief.multi_reply_text(2, "a"),
                 chief.relay_answer_text("Lead", "q", "a")):
        assert agent_wakes.cause_of(text, origin="human") == "queue_answer"


def test_no_stored_row_holds_words_from_a_message(store, tmp_path):
    folder = tmp_path / "projects" / "-repo"
    folder.mkdir(parents=True)
    (folder / "lead1.jsonl").write_text("".join(_lines()))
    scan(store, tmp_path / "projects")
    rows = store._query("SELECT * FROM agent_wakes")
    assert len(rows) == 13
    assert "zebrawords" not in json.dumps([dict(r) for r in rows])
    assert set(rows[0].keys()) == {"uuid", "session_id", "ts", "day", "cause"}


def test_a_subagent_file_wakes_nobody(store, tmp_path):
    folder = tmp_path / "projects" / "-repo" / "lead1" / "subagents"
    folder.mkdir(parents=True)
    (folder / "agent-a.jsonl").write_text("".join(_lines()))
    scan(store, tmp_path / "projects")
    assert store._query("SELECT * FROM agent_wakes") == []


def test_a_wake_and_its_answers_read_by_different_scans(store, tmp_path):
    folder = tmp_path / "projects" / "-repo"
    folder.mkdir(parents=True)
    path = folder / "lead1.jsonl"
    path.write_text("".join(_lines()[1:2]))
    scan(store, tmp_path / "projects")
    with path.open("a") as handle:
        handle.write(json.dumps({
            "type": "assistant", "sessionId": "lead1",
            "timestamp": "2026-12-22T10:02:30Z",
            "message": {"id": "m1", "model": "claude-opus-4-8", "usage": {
                "cache_read_input_tokens": 5000, "output_tokens": 10}}}) + "\n")
    scan(store, tmp_path / "projects")
    row = _report(store)["lead"]["causes"]["handoff"]
    assert (row["count"], row["calls"], row["read"]) == (1, 1, 5000)


def test_the_fold_sums_the_turns_and_leaves_other_sessions_out(store):
    _wake(store, "chief", "briefing", _ts(minute=1))
    _wake(store, "chief", "person", _ts(minute=10))
    _wake(store, "lead", "handoff", _ts(minute=2))
    _wake(store, "card", "person", _ts(minute=3))
    _turn(store, "chief", _ts(minute=4), "a", read=100, out=1)
    _turn(store, "chief", _ts(minute=11), "b", read=200, out=2)
    _turn(store, "lead", _ts(minute=5), "c", read=400, out=4)
    _turn(store, "card", _ts(minute=5), "d", read=800, out=8)
    _turn(store, "lead", _ts(minute=6), "e", read=999, is_sidechain=True)
    _turn(store, "lead", _ts(minute=7), "f", read=999, agent_id="h")
    got = _report(store)
    chief_rows = got["chief"]["causes"]
    assert chief_rows["briefing"]["read"] == 100
    assert chief_rows["person"]["read"] == 200
    assert got["lead"]["causes"]["handoff"]["read"] == 400
    total = sum(r["read"] for role in got.values() for r in role["causes"].values())
    assert total == 700
    assert chief_rows["briefing"]["cost"] > 0


def test_a_schedule_a_hand_off_made_is_still_the_leads(store):
    _wake(store, "lead", "handoff", _ts("2026-12-21"))
    _wake(store, "lead", "timer", _ts())
    _turn(store, "lead", _ts(minute=1), "a")
    got = _report(store)
    assert got["lead"]["causes"]["timer"]["count"] == 1
    assert "handoff" not in got["lead"]["causes"]


def test_shortenings_are_counted_per_role(store):
    _wake(store, "lead", "handoff", _ts())
    store.add_compaction("lead", _ts(minute=2), uuid="k1", trigger="manual")
    store.add_compaction("elsewhere", _ts(minute=2), uuid="k2")
    got = _report(store)
    assert got["lead"]["shortened"] == 1 and got["chief"]["shortened"] == 0


def test_a_database_from_before_the_count_is_read_again(tmp_path):
    path = tmp_path / "history.db"
    s = HistoryStore(path)
    s.connect()
    s.set_scan_position("/x/a.jsonl", 1.0, 3)
    s.set_scan_position("/x/updates.jsonl", 1.0, 3)
    s._write("UPDATE schema_meta SET value = '8' WHERE key = 'version'", ())
    s.close()
    s = HistoryStore(path)
    s.connect()
    assert sorted(s.scan_positions()) == ["/x/updates.jsonl"]
    s.close()


def test_wakes_are_pruned_beside_turns(store):
    _wake(store, "lead", "handoff", _ts("2020-01-01"))
    store.mark_wake_day("2020-01-01")
    store.set_scan_mark(agent_wakes.MARK_CAUGHT_UP, 1.0)
    store.prune()
    assert store._query("SELECT * FROM agent_wakes") == []
    assert store.wake_days() == set()
    assert store.scan_mark(agent_wakes.MARK_CAUGHT_UP) == 1.0


# --- once a day --------------------------------------------------------------


def _counter(store):
    d = types.SimpleNamespace(_history=store, sent=[])
    d.track_event = lambda name, props=None: d.sent.append((name, props))
    d._count_agent_wakes = types.MethodType(
        daemon_mod.BobDaemon._count_agent_wakes, d)
    return d


def _seed_days(store, today):
    for n in range(1, 11):
        day = (today - dt.timedelta(days=n)).isoformat()
        _wake(store, f"lead{n}", "handoff", _ts(day))
        _turn(store, f"lead{n}", _ts(day, minute=1), f"m{n}", read=2_400_000)


def _count(d, today):
    asyncio.run(d._count_agent_wakes(today))
    return [p for _n, p in d.sent]


def test_the_daily_count_goes_once_per_day_and_across_a_restart(store):
    today = dt.date(2026, 12, 30)
    _seed_days(store, today)
    store.set_scan_mark(agent_wakes.MARK_CAUGHT_UP, 1.0)
    store.wakes_since("2026-12-01")
    first = _count(_counter(store), today)
    assert len(first) == 7
    assert first[0] == {"role": "lead", "cause": "handoff", "count": 1,
                        "calls": 1, "read_m": 2, "shortened": 0}
    assert _count(_counter(store), today) == []


def test_nothing_is_counted_while_older_records_are_still_being_read(store):
    today = dt.date(2026, 12, 30)
    _seed_days(store, today)
    store.wakes_since("2026-12-01")
    assert _count(_counter(store), today) == []
    assert store.wake_days() == set()


def test_days_before_the_first_run_are_never_counted(store):
    today = dt.date(2026, 12, 30)
    _seed_days(store, today)
    store.set_scan_mark(agent_wakes.MARK_CAUGHT_UP, 1.0)
    assert _count(_counter(store), today) == []
    later = today + dt.timedelta(days=1)
    _wake(store, "lead1", "handoff", _ts(today.isoformat()))
    assert [p["count"] for p in _count(_counter(store), later)] == [1]


def test_only_the_briefing_and_hand_off_rows_say_shortened():
    folded = {"chief": {"shortened": 2, "causes": {
        "person": {"count": 1, "calls": 1, "read": 0}}},
        "lead": {"shortened": 0, "causes": {}}}
    rows = agent_wakes.events(folded)
    assert {r["cause"] for r in rows if "shortened" in r} == {"briefing"}


def test_dark_armys_own_fixed_lines_are_not_the_person():
    review = analytics_review.line("2026-12-22", "http://127.0.0.1:1/x")
    resume = limit_resume.RESUME_TEXT
    assert agent_wakes.cause_of(review, origin="human") == "other"
    assert agent_wakes.cause_of(resume, origin="human") == "other"
    assert agent_wakes.cause_of(resume + " please", origin="human") == "person"


def test_a_scan_that_crosses_midnight_counts_for_the_day_it_began(
        store, monkeypatch):
    began = dt.date(2026, 12, 22)
    clock = {"today": began}

    class _Date(dt.date):
        @classmethod
        def today(cls):
            return clock["today"]

    d = daemon_mod.BobDaemon()
    d._history = store
    counted = []

    def crossing(_store, *args, **kwargs):
        clock["today"] = began + dt.timedelta(days=1)
        return {}

    async def count(today):
        counted.append(today)
        d._running = False

    monkeypatch.setattr(daemon_mod, "datetime", types.SimpleNamespace(
        date=_Date, timedelta=dt.timedelta, datetime=dt.datetime))
    monkeypatch.setattr(daemon_mod.transcript_scan, "scan", crossing)
    monkeypatch.setattr(daemon_mod.grok_scan, "scan", lambda s: {})
    monkeypatch.setattr(daemon_mod.codex_history, "scan", lambda s: {})
    monkeypatch.setattr(daemon_mod, "TRANSCRIPT_SCAN_INTERVAL", 0)
    monkeypatch.setattr(d, "_count_agent_wakes", count)
    d._running = True
    asyncio.run(d._transcript_scanner())
    assert counted == [began]


# --- the command -------------------------------------------------------------


def _command():
    spec = importlib.util.spec_from_file_location(
        "agent_wakes_cli", ROOT / "tools" / "agent_wakes.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seeded(tmp_path, caught_up=True):
    path = tmp_path / "history.db"
    s = HistoryStore(path)
    s.connect()
    _wake(s, "lead", "handoff", _ts("2026-12-21"))
    _turn(s, "lead", _ts("2026-12-21", minute=1), "a", read=1_000_000)
    _wake(s, "lead", "handoff", _ts(), uuid="w2")
    _wake(s, "lead", "handoff", _ts(minute=2), uuid="w3")
    _turn(s, "lead", _ts(minute=3), "b", read=1_000_000)
    if caught_up:
        s.set_scan_mark(agent_wakes.MARK_CAUGHT_UP, 1.0)
    s.close()
    return path


def test_the_command_prints_a_day(tmp_path, capsys):
    path = _seeded(tmp_path)
    assert _command().main(["--day", "2026-12-22", "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Leads" in out and "handoff" in out and "$" in out
    assert "1.00M" in out
    assert "still reading" not in out


def test_the_command_compares_a_day_with_another(tmp_path, capsys):
    path = _seeded(tmp_path)
    assert _command().main(["--day", "2026-12-22", "--against", "2026-12-21",
                            "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "2026-12-21" in out and "+100%" in out


def test_the_command_on_an_empty_day_says_so(tmp_path, capsys):
    path = _seeded(tmp_path, caught_up=False)
    assert _command().main(["--day", "2026-01-01", "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "nothing" in out and "still reading older records" in out


def test_the_command_without_the_table_fails_quietly(tmp_path, capsys):
    path = tmp_path / "old.db"
    sqlite3.connect(path).close()
    assert _command().main(["--day", "2026-12-22", "--db", str(path)]) == 1
    assert "no wake-up count" in capsys.readouterr().out
    assert _command().main(["--day", "2026-12-22",
                            "--db", str(tmp_path / "none.db")]) == 1
    assert not (tmp_path / "none.db").exists()


# --- a landing told once -----------------------------------------------------

from unittest.mock import AsyncMock  # noqa: E402

from tests.test_chief_asks import ASK, _rows, _two_asking  # noqa: E402
from tests.test_mission_control import checkout, daemon  # noqa: E402,F401


def _merged():
    return chief.coordination_text("merged", "A card", "c1")


def test_a_landing_is_recognised_only_from_a_merged_milestone():
    assert chief.is_merged_milestone(_merged())
    assert not chief.is_merged_milestone(
        chief.coordination_text("stopped", "A card", "c1"))
    assert not chief.is_merged_milestone(chief.coordination_text(
        "merge_stopped", "A card", "c1", "conflict"))
    assert not chief.is_merged_milestone("its branch is merged")


async def _landing(daemon, monkeypatch, text, words):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    d._prompt_submits["l1"] = 3
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    await d._delegate_send("bob", "l1", "mission", text, "tab main",
                           kind="milestone", card="c1")
    state = d._chief_state()
    d._prompt_submits["l1"] = 4
    d._agents_snapshot_cache = _rows(l1=words, l2="quiet")
    return d._chief_answers(state, state["delegations"]["l1"]["at"] + 5)


@pytest.mark.asyncio
async def test_a_landing_report_rides(daemon, monkeypatch):
    lines = await _landing(daemon, monkeypatch, _merged(), "It landed.")
    assert [chief.wake_class(x) for x in lines] == ["ride"]
    assert chief.wake_class(str(lines[0])) == "ride"
    lines = await _landing(daemon, monkeypatch, _merged(), "It landed. " + ASK)
    assert "ride" not in {chief.wake_class(x) for x in lines}


@pytest.mark.asyncio
async def test_a_landing_is_not_assumed_for_a_stopped_milestone(
        daemon, monkeypatch):
    text = chief.coordination_text("stopped", "A card", "c1")
    lines = await _landing(daemon, monkeypatch, text, "It stopped.")
    assert [chief.wake_class(x) for x in lines] == ["soon"]


@pytest.mark.asyncio
async def test_a_landing_during_another_hand_off_does_not_hold_its_report(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    await d._delegate_send("bob", "l1", "mission", "Fix the other card",
                           "tab main", kind="handoff")
    await d._delegate_send("bob", "l1", "mission", _merged(), "tab main",
                           kind="milestone", card="c1")
    state = d._chief_state()
    d._agents_snapshot_cache = _rows(l1="The other card failed.", l2="quiet")
    lines = d._chief_answers(state, state["delegations"]["l1"]["at"] + 5)
    assert [chief.wake_class(x) for x in lines] == ["soon"]
    # The same where that hand-off has sent only a note from a parked turn.
    state["delegations"].clear()
    state["follow_ups"] = {"l1": {"answered": False}}
    await d._delegate_send("bob", "l1", "mission", _merged(), "tab main",
                           kind="milestone", card="c1")
    d._agents_snapshot_cache = _rows(l1="It failed again.", l2="quiet")
    lines = d._chief_answers(state, state["delegations"]["l1"]["at"] + 5)
    assert [chief.wake_class(x) for x in lines] == ["soon"]


@pytest.mark.asyncio
async def test_a_finished_cards_report_waits_only_while_it_moves(
        daemon, monkeypatch):
    d, _store = daemon
    _two_asking(d, monkeypatch)
    monkeypatch.setattr(d, "reply_to_session",
                        AsyncMock(return_value=(True, "")))
    d._agents_snapshot_cache = _rows(l1="quiet", l2="quiet")
    await d._chief_pass(1000.0)
    state = d._chief_state()
    held = {"brief": "Hold the merge: until Monday"}
    cases = [
        ("under review", {"review_merge_phase": "reviewing"}, "news"),
        ("held", {}, "news"),
        ("merged", {"merge_state": "merged"}, "news"),
        ("nothing under way", {}, "soon"),
        ("STOP", {"review_merge_phase": "reviewing",
                  "review_verdict": "stop"}, "soon"),
        ("conflict", {"merge_state": "conflict"}, "soon"),
        ("open question", {"review_merge_phase": "reviewing",
                           "decision_question": "Keep it?"}, "soon"),
        ("closing block", {"review_merge_phase": "reviewing"}, "soon"),
        ("older hand-off", {"review_merge_phase": "reviewing"}, "soon"),
        ("answer still owed", {"review_merge_phase": "reviewing"}, "soon"),
    ]
    for n, (name, fields, cls) in enumerate(cases):
        d._board_state = {"cards": [{
            "id": "c1", "title": "A card", "column_name": "done", **fields}]}
        state["coordinating"] = {"c1": held} if name == "held" else {}
        state["delegations"].clear()
        state["follow_ups"] = {}
        if name == "answer still owed":     # only a parked note so far
            state["follow_ups"]["l1"] = {"answered": False}
        if name == "older hand-off":
            await d._delegate_send("bob", "l1", "mission", "Fix the other one",
                                   "tab main", kind="handoff")
        await d._delegate_send(
            "bob", "l1", "mission",
            chief.coordination_text("finished", "A card", "c1"), "tab main",
            kind="milestone", card="c1")
        words = f"Report {n}: it is with the reviewer."
        if name == "closing block":
            words += "\n\n" + ASK
        d._agents_snapshot_cache = _rows(l1=words, l2="quiet")
        lines = d._chief_answers(state, state["delegations"]["l1"]["at"] + 5)
        answers = [x for x in lines if x.startswith("\u21a9")]
        assert [chief.wake_class(x) for x in answers] == [cls], name
