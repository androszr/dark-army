# host/tests/test_compaction_boundary_audit.py
"""`tools/compaction_boundary_audit.py`: do compactions land mid-task?

Fixture transcripts as JSON lines in `tmp_path` and temp SQLite files with
just the tables the tool reads; nothing touches the real `~/.claude` or
`~/.dark-army`, and every test passes its fixture paths explicitly.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "compaction_boundary_audit.py"
SID = "11111111-aaaa-bbbb-cccc-000000000001"
T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
DAY = date(2026, 12, 1)


@pytest.fixture(scope="module")
def audit():
    spec = importlib.util.spec_from_file_location("compaction_boundary_audit_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def at(seconds: float) -> str:
    return (T0 + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def epoch(seconds: float) -> float:
    return (T0 + timedelta(seconds=seconds)).timestamp()


def assistant(t, *tools, msg="m", tokens=(1, 2, 3), cwd="/work/proj"):
    blocks = [{"type": "tool_use", "id": tid, "name": name, "input": inp}
              for tid, name, inp in tools] or [{"type": "text", "text": "ok"}]
    return {"type": "assistant", "sessionId": SID, "timestamp": at(t), "cwd": cwd,
            "message": {"id": msg, "content": blocks,
                        "usage": {"input_tokens": tokens[0],
                                  "cache_creation_input_tokens": tokens[1],
                                  "output_tokens": tokens[2]}}}


def result(t, tid, error=False):
    return {"type": "user", "sessionId": SID, "timestamp": at(t),
            "message": {"content": [{"type": "tool_result", "tool_use_id": tid,
                                     "is_error": error, "content": "x"}]}}


def prompt(t, text="please do the next thing"):
    return {"type": "user", "sessionId": SID, "timestamp": at(t),
            "message": {"content": text}}


def turn_end(t):
    return {"type": "system", "subtype": "turn_duration", "sessionId": SID,
            "timestamp": at(t)}


def boundary(t, trigger="manual", uuid="u-1", **extra):
    return {"type": "system", "subtype": "compact_boundary", "sessionId": SID,
            "timestamp": at(t), "uuid": uuid, "cwd": extra.pop("cwd", "/work/proj"),
            "compactMetadata": {"trigger": trigger, "preTokens": 200000,
                                "durationMs": 40000}}


def echo(t):
    """The records `/compact` writes after the boundary, none a prompt."""
    return [
        {"type": "user", "isCompactSummary": True, "sessionId": SID, "timestamp": at(t),
         "message": {"content": "This session is being continued ..."}},
        {"type": "user", "isMeta": True, "sessionId": SID, "timestamp": at(t),
         "message": {"content": "<local-command-caveat>x</local-command-caveat>"}},
        {"type": "user", "sessionId": SID, "timestamp": at(t),
         "message": {"content": "<command-name>/compact</command-name>"}},
        {"type": "user", "sessionId": SID, "timestamp": at(t),
         "message": {"content": "<local-command-stdout>Compacted</local-command-stdout>"}},
    ]


def queue_op(t):
    return {"type": "queue-operation", "operation": "enqueue", "content": "/compact",
            "timestamp": at(t), "sessionId": SID}


def write(path: Path, records) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n")
    return path


def make_board(path: Path, intents=(), runs=()):
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE action_intents (id TEXT, kind TEXT, subject TEXT, created_at REAL);"
        "CREATE TABLE outcome_runs (session_id TEXT);")
    conn.executemany("INSERT INTO action_intents VALUES (?,?,?,?)",
                     [(f"i{n}", "autocompact", s, a) for n, (s, a) in enumerate(intents)])
    conn.executemany("INSERT INTO outcome_runs VALUES (?)", [(s,) for s in runs])
    conn.commit()
    conn.close()
    return path


def make_history(path: Path, samples=()):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE metric_samples (session_id TEXT, ts REAL, ctx_pct REAL)")
    conn.executemany("INSERT INTO metric_samples VALUES (?,?,?)", samples)
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def world(tmp_path):
    return {"projects": tmp_path / "projects",
            "board": make_board(tmp_path / "board.db"),
            "history": make_history(tmp_path / "history.db")}


def measure(audit, world, records, name="a.jsonl", **overrides):
    write(world["projects"] / "proj" / name, records)
    stores = audit.Stores(overrides.get("board", world["board"]),
                          overrides.get("history", world["history"]))
    lo = epoch(-86400 * 30)
    hi = epoch(86400 * 30)
    return audit.measure_file(world["projects"] / "proj" / name, lo, hi, stores, set())


def one(audit, world, records, **kw):
    rows = measure(audit, world, records, **kw)
    assert len(rows) == 1
    return rows[0]


# ---------------------------------------------------------------- position

def test_after_turn_end_then_a_person_prompt_is_boundary(audit, world):
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10), *echo(11),
                             prompt(500), assistant(501)])
    assert (row["before"], row["after"], row["mid_task"]) == ("after_turn_end", "waited", False)


def test_after_turn_end_then_end_of_file_is_boundary(audit, world):
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10), *echo(11)])
    assert (row["before"], row["after"], row["mid_task"]) == ("after_turn_end", "waited", False)


def test_a_tool_use_with_no_turn_end_is_mid_turn(audit, world):
    row = one(audit, world, [assistant(0, ("t1", "Bash", {})), boundary(10), *echo(11),
                             result(20, "t1")])
    assert row["before"] == "mid_turn"
    assert row["mid_task"] is True


def test_a_task_notification_then_assistant_is_resumed_unprompted(audit, world):
    note = prompt(30, "<task-notification>done</task-notification>")
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10), *echo(11), note,
                             assistant(31)])
    assert (row["before"], row["after"]) == ("after_turn_end", "resumed_unprompted")
    assert row["mid_task"] is True


def test_the_echo_caveat_and_queue_records_do_not_change_the_position(audit, world):
    records = [assistant(0), turn_end(1), queue_op(2), queue_op(3), boundary(10), *echo(11),
               queue_op(12), prompt(600)]
    row = one(audit, world, records)
    assert (row["before"], row["after"]) == ("after_turn_end", "waited")


def test_a_turn_end_after_the_boundary_means_waited(audit, world):
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10), *echo(11), turn_end(12),
                             assistant(13)])
    assert row["after"] == "waited"


def test_a_boundary_at_the_start_of_a_file_is_after_turn_end(audit, world):
    row = one(audit, world, [boundary(10), *echo(11)])
    assert row["before"] == "after_turn_end"


def test_a_sidechain_assistant_does_not_decide_the_position(audit, world):
    side = assistant(5)
    side["isSidechain"] = True
    row = one(audit, world, [assistant(0), turn_end(1), side, boundary(10), *echo(11)])
    assert row["before"] == "after_turn_end"


# ------------------------------------------------------------------ source

def test_the_auto_trigger_is_the_client(audit, world):
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10, trigger="auto")])
    assert row["source"] == "client"


def test_a_manual_compact_after_an_intent_is_dark_army(audit, world):
    board = make_board(world["board"].parent / "b2.db", intents=[(SID, epoch(10) - 60)])
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10)], board=board)
    assert row["source"] == "dark-army"


def test_an_intent_400_seconds_before_is_a_person(audit, world):
    board = make_board(world["board"].parent / "b3.db", intents=[(SID, epoch(10) - 400)])
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10)], board=board)
    assert row["source"] == "person"


def test_an_intent_for_another_session_is_not_ours(audit, world):
    board = make_board(world["board"].parent / "b4.db", intents=[("other", epoch(10) - 30)])
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10)], board=board)
    assert row["source"] == "person"


def test_one_uuid_in_two_files_is_counted_once(audit, world):
    records = [assistant(0), turn_end(1), boundary(10, uuid="same")]
    write(world["projects"] / "proj" / "a.jsonl", records)
    write(world["projects"] / "proj" / "b.jsonl", records)
    fig, _, _ = audit.run(world["projects"], world["board"], world["history"], DAY, DAY)
    assert fig["total"] == 1


# -------------------------------------------------------------------- cost

def test_a_read_of_a_file_touched_before_is_a_reread_and_a_new_file_is_not(audit, world):
    records = [
        assistant(0, ("e1", "Edit", {"file_path": "/a.py"}), ("r0", "Read", {"file_path": "/b.py"})),
        turn_end(1), boundary(10), *echo(11), prompt(20),
        assistant(21, ("r1", "Read", {"file_path": "/a.py"}), ("r2", "Read", {"file_path": "/c.py"})),
    ]
    row = one(audit, world, records)
    assert (row["reads"], row["rereads"]) == (2, 1)


def test_a_read_long_before_the_lookback_is_not_a_reread(audit, world):
    records = [assistant(0, ("e1", "Edit", {"file_path": "/a.py"})), turn_end(1),
               boundary(7300), prompt(7310),
               assistant(7320, ("r1", "Read", {"file_path": "/a.py"}))]
    assert one(audit, world, records)["rereads"] == 0


def test_error_rate_counts_is_error_true(audit, world):
    records = [assistant(0), turn_end(1), boundary(10), *echo(11), prompt(20),
               assistant(21, ("a", "Bash", {}), ("b", "Bash", {}), ("c", "Bash", {})),
               result(22, "a"), result(23, "b", error=True), result(24, "c")]
    row = one(audit, world, records)
    assert (row["results"], row["errors"]) == (3, 1)


def test_the_window_stops_at_thirty_tool_calls(audit, world):
    calls = [(f"t{n}", "Bash", {}) for n in range(40)]
    records = [assistant(0), turn_end(1), boundary(10), prompt(20), assistant(21, *calls)]
    records += [result(22 + n, f"t{n}", error=(n >= 30)) for n in range(40)]
    row = one(audit, world, records)
    assert row["results"] == 30 and row["errors"] == 0


def test_the_window_stops_at_an_hour(audit, world):
    records = [assistant(0), turn_end(1), boundary(10), prompt(20),
               assistant(21, ("a", "Bash", {})), result(22, "a"),
               assistant(21 + 4000, ("late", "Bash", {})), result(4030, "late", error=True)]
    row = one(audit, world, records)
    assert (row["results"], row["errors"]) == (1, 0)


def test_no_work_after_the_boundary_has_no_cost_figures(audit, world):
    row = one(audit, world, [assistant(0), turn_end(1), boundary(10), *echo(11)])
    assert (row["reads"], row["results"], row["median_tokens"]) == (0, 0, None)


def test_median_tokens_are_reported_per_assistant_message(audit, world):
    records = [assistant(0), turn_end(1), boundary(10), prompt(20),
               assistant(21, msg="x", tokens=(1, 1, 1)), assistant(22, msg="y", tokens=(5, 5, 5))]
    assert one(audit, world, records)["median_tokens"] == 9


# ------------------------------------------------------------------- reach

def mid_task_records(turn_end_at=1):
    return [assistant(0), turn_end(turn_end_at), assistant(2, ("t1", "Bash", {})),
            boundary(10), *echo(11), result(20, "t1")]


def test_a_dispatched_session_with_a_high_reading_is_preemptable(audit, world):
    board = make_board(world["board"].parent / "r1.db", runs=[SID])
    hist = make_history(world["history"].parent / "h1.db", [(SID, epoch(1) - 30, 65.0)])
    row = one(audit, world, mid_task_records(), board=board, history=hist)
    assert (row["reachable"], row["preemptable"]) == (True, True)


def test_no_sample_is_not_preemptable_and_counts_as_unknown(audit, world):
    board = make_board(world["board"].parent / "r2.db", runs=[SID])
    row = one(audit, world, mid_task_records(), board=board)
    assert (row["reachable"], row["preemptable"], row["preemptable_unknown"]) == (True, False, True)


def test_a_low_reading_is_not_preemptable(audit, world):
    board = make_board(world["board"].parent / "r3.db", runs=[SID])
    hist = make_history(world["history"].parent / "h3.db", [(SID, epoch(1) - 30, 40.0)])
    row = one(audit, world, mid_task_records(), board=board, history=hist)
    assert row["preemptable"] is False and row["preemptable_unknown"] is False


def test_a_sample_over_120_seconds_before_does_not_count(audit, world):
    board = make_board(world["board"].parent / "r4.db", runs=[SID])
    hist = make_history(world["history"].parent / "h4.db", [(SID, epoch(1) - 200, 90.0)])
    assert one(audit, world, mid_task_records(), board=board, history=hist)["preemptable"] is False


def test_a_turn_end_before_the_previous_compaction_is_another_fill(audit, world):
    board = make_board(world["board"].parent / "r5.db", runs=[SID])
    hist = make_history(world["history"].parent / "h5.db", [(SID, epoch(1) - 10, 90.0)])
    records = [assistant(0), turn_end(1), boundary(5, uuid="first"), *echo(6),
               assistant(7, ("t1", "Bash", {})), boundary(10, uuid="second"), result(20, "t1")]
    rows = measure(audit, world, records, board=board, history=hist)
    second = [r for r in rows if r["uuid"] == "second"][0]
    assert second["mid_task"] and second["preemptable"] is False


def test_a_card_worktree_session_is_reachable(audit, world):
    cwd = "/r/.worktrees/card-abc123"
    records = [assistant(0, ("t1", "Bash", {}), cwd=cwd), boundary(10, cwd=cwd), result(20, "t1")]
    assert one(audit, world, records)["reachable"] is True


def test_an_unrelated_session_is_not_reachable(audit, world):
    assert one(audit, world, mid_task_records())["reachable"] is False


# ------------------------------------------------------------------- gates

def group(count, reread=0.1, error=0.05):
    return {"count": count, "reread_ratio": reread, "error_rate": error}


def fig(mid=10, bnd=20, mid_re=0.5, bnd_re=0.1, mid_er=0.05, bnd_er=0.05,
        reachable=8, pre=6):
    return {"total": mid + bnd, "mid_task": group(mid, mid_re, mid_er),
            "boundary": group(bnd, bnd_re, bnd_er),
            "reach": {"reachable": reachable, "preemptable": pre}}


def test_under_thirty_compactions_is_inconclusive(audit):
    assert audit.decide(fig(mid=10, bnd=19)) == ("INCONCLUSIVE", "G0")


def test_nine_mid_task_is_inconclusive(audit):
    assert audit.decide(fig(mid=9, bnd=30)) == ("INCONCLUSIVE", "G0")


def test_nine_boundary_is_inconclusive(audit):
    assert audit.decide(fig(mid=30, bnd=9)) == ("INCONCLUSIVE", "G0")


def test_prevalence_under_twenty_percent_stops_at_g1(audit):
    assert audit.decide(fig(mid=10, bnd=41)) == ("STOP", "G1")   # 19.6%


def test_harm_under_both_bars_stops_at_g2(audit):
    assert audit.decide(fig(mid_re=0.12, bnd_re=0.1, mid_er=0.07, bnd_er=0.05)) == ("STOP", "G2")


def test_the_reread_bar_needs_both_the_factor_and_ten_points(audit):
    # 3x the boundary's, but only 6 points above it
    assert audit.decide(fig(mid_re=0.09, bnd_re=0.03)) == ("STOP", "G2")
    # 10 points above and exactly 1.5x
    assert audit.decide(fig(mid_re=0.30, bnd_re=0.20))[0] == "BUILD"


def test_the_error_bar_alone_is_harm(audit):
    assert audit.decide(fig(mid_re=0.1, bnd_re=0.1, mid_er=0.10, bnd_er=0.05))[0] == "BUILD"


def test_four_preemptable_stops_at_g3(audit):
    assert audit.decide(fig(reachable=6, pre=4)) == ("STOP", "G3")


def test_under_half_of_the_reachable_stops_at_g3(audit):
    assert audit.decide(fig(reachable=20, pre=9)) == ("STOP", "G3")


def test_all_gates_passing_is_build(audit):
    assert audit.decide(fig()) == ("BUILD", "G3")


def test_missing_ratios_are_not_harm(audit):
    assert audit.decide(fig(mid_re=None, mid_er=None))[:2] == ("STOP", "G2")


# --------------------------------------------------------- the whole tool

def test_the_last_line_is_exactly_the_result(audit, world, capsys):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    audit.main(["--projects-dir", str(world["projects"]), "--board-db", str(world["board"]),
                "--history-db", str(world["history"]), "--since", "2026-12-01",
                "--until", "2026-12-01"])
    assert capsys.readouterr().out.splitlines()[-1] == "RESULT: INCONCLUSIVE"


def test_json_prints_figures_then_the_result_line(audit, world, capsys):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    audit.main(["--projects-dir", str(world["projects"]), "--board-db", str(world["board"]),
                "--history-db", str(world["history"]), "--since", "2026-12-01",
                "--until", "2026-12-01", "--json"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == "RESULT: INCONCLUSIVE"
    assert json.loads("\n".join(lines[:-1]))["figures"]["total"] == 1


def test_the_same_window_gives_the_same_answer(audit, world):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    args = (world["projects"], world["board"], world["history"], DAY, DAY)
    assert audit.run(*args) == audit.run(*args)


def test_a_compaction_outside_the_window_is_left_out(audit, world):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    fig_, _, _ = audit.run(world["projects"], world["board"], world["history"],
                           DAY + timedelta(days=1), DAY + timedelta(days=2))
    assert fig_["total"] == 0


def test_both_databases_are_unchanged_by_a_run(audit, world):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    before = (world["board"].read_bytes(), world["history"].read_bytes())
    audit.run(world["projects"], world["board"], world["history"], DAY, DAY)
    assert (world["board"].read_bytes(), world["history"].read_bytes()) == before


def test_a_missing_database_is_tolerated(audit, world, tmp_path):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10)])
    fig_, _, _ = audit.run(world["projects"], tmp_path / "none.db", tmp_path / "none2.db", DAY, DAY)
    assert fig_["total"] == 1


def test_only_top_level_transcripts_are_read(audit, world):
    write(world["projects"] / "proj" / "a.jsonl", [assistant(0), turn_end(1), boundary(10, uuid="a")])
    write(world["projects"] / "proj" / "sub" / "agent-1.jsonl", [boundary(10, uuid="b")])
    write(world["projects"] / "top.jsonl", [boundary(10, uuid="c")])
    fig_, _, _ = audit.run(world["projects"], world["board"], world["history"], DAY, DAY)
    assert fig_["total"] == 1


def test_the_tool_never_opens_the_live_stores_through_their_classes():
    source = TOOL.read_text()
    for forbidden in ("BoardStore", "HistoryStore", "rglob", "os.walk"):
        assert forbidden not in source.replace("never through `BoardStore`", "") \
            .replace("or `HistoryStore`", "")
    assert "mode=ro" in source
