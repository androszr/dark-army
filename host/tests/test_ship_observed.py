"""`tools/ship_efficiency.py observed` — what each helper spent on a project's
card runs, per phase, read from Dark Army's own ledgers.

Hermetic: a `HistoryStore` on a temp `history.db` seeded through `add_turn`,
and a temp `board.db` made from `board_outcome_store.SCHEMA` with
`outcome_runs` rows inserted. What is pinned: the tool's per-helper fold
agrees with the daemon's own `HistoryStore.by_agent` and its per-phase cost
with `board_outcome_store._card_cost` (the tool imports neither — it is
stdlib-only and runs under the 3.9 system `python3` — so these parity tests
are what keeps the two copies of each rule together); the session's own
turns are `(parent)`; one unpriced turn makes a helper's dollars
`unavailable`, never `0.0`; another root and an old run are left out; both
databases are opened read-only and a missing one is `error:` and exit 2
with no file created; the written reading carries no path or identifier.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from dark_army_daemon import board_outcome_store
from dark_army_daemon.history import HistoryStore

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "ship_efficiency.py"
_spec = importlib.util.spec_from_file_location("ship_efficiency", TOOL)
se = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(se)

NOW = time.time()
RECENT = NOW - 3600
OLD = NOW - 40 * 86400

CARD_IMPL = "card-impl-7f3a"
CARD_REF = "card-ref-91bc"
CARD_OTHER = "card-other-0d2e"


def _run(card, session, phase, root, *, bound_at=RECENT, amount=None, currency="USD",
         late=0, conflict=0, provider="claude"):
    return {"card_id": card, "provider": provider, "session_id": session, "phase": phase,
            "root": root, "bound_at": bound_at, "late": late, "amount": amount,
            "currency": currency if amount is not None else None,
            "cost_coverage": "complete" if amount is not None else "unknown",
            "cost_conflict": conflict}


def _make_board(path: Path, runs: list[dict]) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(board_outcome_store.SCHEMA)
        for run in runs:
            conn.execute(
                "INSERT INTO outcome_runs(card_id, provider, session_id, phase, root, bound_at,"
                " late, amount, currency, source, observed_at, cost_coverage, cost_conflict)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run["card_id"], run["provider"], run["session_id"], run["phase"], run["root"],
                 run["bound_at"], run["late"], run["amount"], run["currency"], "test",
                 run["bound_at"], run["cost_coverage"], run["cost_conflict"]))
        conn.commit()
    finally:
        conn.close()


class _Seed:
    def __init__(self, store: HistoryStore):
        self.store = store
        self.n = 0

    def turn(self, session, *, agent=None, agent_id=None, ts=RECENT, **fields):
        self.n += 1
        self.store.add_turn(session, ts, message_id=f"m{self.n}", model="claude-sonnet-4-6",
                            attr_agent=agent, agent_id=agent_id, **fields)


@pytest.fixture
def ledgers(tmp_path):
    project = (tmp_path / "proj").resolve()
    project.mkdir()
    other = str((tmp_path / "elsewhere").resolve())
    root = str(project)
    runs = [
        _run(CARD_IMPL, "sess-impl-1", "implementation", root, amount=4.0),
        _run(CARD_IMPL, "sess-impl-2", "implementation", root, amount=2.5),
        _run(CARD_REF, "sess-ref-1", "refinement", root, amount=1.0),
        _run(CARD_REF, "sess-ref-nohist", "refinement", root),
        _run(CARD_OTHER, "sess-other", "implementation", other, amount=9.0),
        _run(CARD_IMPL, "sess-old", "implementation", root, bound_at=OLD, amount=3.0),
    ]
    board = tmp_path / "board.db"
    _make_board(board, runs)

    history = tmp_path / "history.db"
    store = HistoryStore(history)
    store.connect()
    s = _Seed(store)
    # implementation, session 1: the parent, the builder twice, a checker,
    # and a project's own helper outside the load set.
    s.turn("sess-impl-1", input_tokens=10, output_tokens=5, cache_read=1000, cache_creation=50)
    s.turn("sess-impl-1", input_tokens=12, output_tokens=6, cache_read=900, cache_creation=0)
    s.turn("sess-impl-1", agent="bc-implementer", agent_id="a1",
           input_tokens=20, output_tokens=40, cache_read=5000, cache_creation=300)
    s.turn("sess-impl-1", agent="bc-implementer", agent_id="a1",
           input_tokens=22, output_tokens=44, cache_read=5100, cache_creation=0)
    s.turn("sess-impl-1", agent="bc-implementer", agent_id="a2",
           input_tokens=5, output_tokens=9, cache_read=700, cache_creation=70)
    s.turn("sess-impl-1", agent="bc-verifier", agent_id="v1",
           input_tokens=8, output_tokens=16, cache_read=3000, cache_creation=200)
    s.turn("sess-impl-1", agent="house-helper", agent_id="h1",
           input_tokens=1, output_tokens=2, cache_read=30, cache_creation=3)
    # implementation, session 2: a checker, and an auditor whose every turn
    # carried a measured cost (a Grok tick), and a reviewer with one unpriced.
    s.turn("sess-impl-2", agent="bc-verifier", agent_id="v2",
           input_tokens=9, output_tokens=18, cache_read=3100, cache_creation=10)
    s.turn("sess-impl-2", agent="bc-bug-auditor", agent_id="b1",
           input_tokens=4, output_tokens=8, cache_read=400, cache_creation=4, cost_usd=0.25)
    s.turn("sess-impl-2", agent="bc-bug-auditor", agent_id="b1",
           input_tokens=4, output_tokens=8, cache_read=410, cache_creation=0, cost_usd=0.5)
    s.turn("sess-impl-2", agent="bc-security-reviewer", agent_id="r1",
           input_tokens=3, output_tokens=7, cache_read=300, cache_creation=0, cost_usd=0.75)
    s.turn("sess-impl-2", agent="bc-security-reviewer", agent_id="r1",
           input_tokens=3, output_tokens=7, cache_read=310, cache_creation=0)
    # refinement: the parent and the planner.
    s.turn("sess-ref-1", input_tokens=6, output_tokens=3, cache_read=600, cache_creation=60)
    s.turn("sess-ref-1", agent="bc-planner", agent_id="p1",
           input_tokens=30, output_tokens=60, cache_read=8000, cache_creation=800)
    # Another root's run and an old run: never in the report.
    s.turn("sess-other", agent="bc-implementer", agent_id="x1",
           input_tokens=999, output_tokens=999, cache_read=99999, cache_creation=999)
    s.turn("sess-old", agent="bc-implementer", agent_id="o1", ts=OLD,
           input_tokens=777, output_tokens=777, cache_read=77777, cache_creation=777)
    yield {"board": board, "history": history, "project": project, "root": root,
           "runs": runs, "store": store, "tmp": tmp_path}
    store.close()


def _cli(*args, cwd=None, python=None):
    return subprocess.run([python or sys.executable, str(TOOL), "observed", *map(str, args)],
                          capture_output=True, text=True, check=False, cwd=cwd)


def _fold(ledgers, since=0.0):
    runs = se.observed_runs(ledgers["board"], ledgers["root"], since)
    rows = se.observed_turns(ledgers["history"], [r["session_id"] for r in runs], since)
    return runs, se.observed_fold(runs, rows, 30, ledgers["root"])


# --- parity with the daemon's own arithmetic ------------------------------------------


def test_parity_tokens_every_helper_matches_history_by_agent(ledgers):
    runs, result = _fold(ledgers)
    assert set(result["phases"]) == {"implementation", "refinement"}
    for phase, data in result["phases"].items():
        sessions = sorted({r["session_id"] for r in runs if r["phase"] == phase})
        reference = {e["name"]: e for e in ledgers["store"].by_agent(None, session_ids=sessions)}
        ours = {name: e for name, e in data["roles"].items() if name != se.PARENT_NAME}
        assert set(ours) == set(reference), phase
        for name, entry in ours.items():
            for key in ("turns", "dispatches", "input_tokens", "output_tokens",
                        "cache_read", "cache_creation"):
                assert entry[key] == reference[name][key], (phase, name, key)


@pytest.mark.parametrize("runs", [
    [],
    [{"amount": 4.0, "currency": "USD"}, {"amount": 2.5, "currency": "USD"}],
    [{"amount": 4.0, "currency": "USD"}, {"amount": None, "currency": None}],
    [{"amount": 4.0, "currency": "USD", "late": 1}],
    [{"amount": 4.0, "currency": "USD", "cost_conflict": 1}],
    [{"amount": 4.0, "currency": "USD"}, {"amount": 3.0, "currency": "EUR"}],
    [{"amount": 1.5, "currency": ""}],
    [{"amount": None, "currency": None}],
])
def test_parity_dollars_phase_cost_is_the_card_cost_rule(runs):
    rows = [dict({"late": 0, "cost_conflict": 0}, **r) for r in runs]
    assert se.phase_cost(rows) == board_outcome_store._card_cost(rows, False)


def test_parity_dollars_on_the_ledger_rows_themselves(ledgers):
    runs, result = _fold(ledgers)
    for phase, data in result["phases"].items():
        phase_runs = [r for r in runs if r["phase"] == phase]
        assert data["cost"] == board_outcome_store._card_cost(phase_runs, False), phase


# --- the fold -------------------------------------------------------------------------


def test_the_parent_holds_the_unattributed_turns_and_by_agent_has_no_such_row(ledgers):
    _runs, result = _fold(ledgers)
    parent = result["phases"]["implementation"]["roles"][se.PARENT_NAME]
    assert parent["turns"] == 2 and parent["dispatches"] == 0
    assert parent["input_tokens"] == 22 and parent["cache_read"] == 1900
    assert parent["in_load_set"] is False
    names = {e["name"] for e in ledgers["store"].by_agent(None)}
    assert se.PARENT_NAME not in names and "" not in names and None not in names


def test_load_set_roles_are_marked_and_other_names_are_kept_under_their_own(ledgers):
    _runs, result = _fold(ledgers, since=NOW - 30 * 86400)
    roles = result["phases"]["implementation"]["roles"]
    assert roles["bc-implementer"]["in_load_set"] is True
    assert roles["bc-implementer"]["dispatches"] == 2 and roles["bc-implementer"]["turns"] == 3
    assert roles["house-helper"]["in_load_set"] is False


def test_one_unpriced_turn_makes_a_helper_unavailable_never_zero(ledgers):
    _runs, result = _fold(ledgers)
    roles = result["phases"]["implementation"]["roles"]
    assert roles["bc-bug-auditor"]["measured_cost_usd"] == 0.75
    assert roles["bc-security-reviewer"]["measured_cost_usd"] == "unavailable"
    assert roles["bc-implementer"]["measured_cost_usd"] == "unavailable"
    assert roles[se.PARENT_NAME]["measured_cost_usd"] == "unavailable"


def test_a_session_with_no_history_counts_as_a_session_but_not_with_history(ledgers):
    _runs, result = _fold(ledgers, since=NOW - 30 * 86400)
    refinement = result["phases"]["refinement"]
    assert refinement["runs"] == 2 and refinement["sessions"] == 2
    assert refinement["sessions_with_history"] == 1
    assert refinement["cost"] == {"totals": {"USD": 1.0}, "coverage": "partial"}


def test_another_root_and_a_run_before_the_window_are_left_out(ledgers):
    proc = _cli("--board", ledgers["board"], "--history", ledgers["history"],
                "--project", ledgers["project"], "--days", 30,
                "--output", ledgers["tmp"] / "out.json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads((ledgers["tmp"] / "out.json").read_text(encoding="utf-8"))
    impl = data["phases"]["implementation"]
    assert impl["runs"] == 2 and impl["sessions"] == 2
    assert impl["cost"] == {"totals": {"USD": 6.5}, "coverage": "complete"}
    # 999 / 777 are the other root's and the old run's figures.
    assert impl["roles"]["bc-implementer"]["input_tokens"] == 47
    assert impl["roles"]["bc-implementer"]["dispatches"] == 2


def test_the_printout_names_each_phase_then_its_helpers_heaviest_first(ledgers):
    proc = _cli("--board", ledgers["board"], "--history", ledgers["history"],
                "--project", ledgers["project"], "--days", 30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    lines = proc.stdout.splitlines()
    head = lines.index(next(line for line in lines if line.startswith("phase implementation")))
    assert lines[head] == ("phase implementation: 2 runs, 2 sessions (2 with history), "
                           "cost $6.50 (complete)")
    assert lines[head + 1].startswith("  bc-implementer: 2 dispatches, 3 turns, in 47 ")
    assert "cost unavailable" in lines[head + 1]
    assert any(line.startswith("  bc-bug-auditor: ") and line.endswith("cost $0.75") for line in lines)
    assert any(line.startswith("phase refinement: 2 runs, 2 sessions (1 with history), "
                               "cost $1.00 (partial)") for line in lines)


def test_a_card_worktree_reads_its_main_checkout(tmp_path):
    main = (tmp_path / "main").resolve()
    (main / ".git" / "worktrees" / "card-x").mkdir(parents=True)
    (main / ".git" / "worktrees" / "card-x" / "commondir").write_text("../..\n", encoding="utf-8")
    tree = main / ".worktrees" / "card-x"
    tree.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'card-x'}\n", encoding="utf-8")
    assert se.project_root(tree) == main
    assert se.project_root(main) == main
    plain = tmp_path / "plain"
    plain.mkdir()
    assert se.project_root(plain) == plain.resolve()


# --- read-only, errors, redaction ----------------------------------------------------


def _stamp(path: Path):
    return path.read_bytes(), path.stat().st_mtime_ns


def test_read_only_both_ledgers_are_byte_for_byte_unchanged(ledgers):
    ledgers["store"].close()
    before = {p: _stamp(p) for p in (ledgers["board"], ledgers["history"])}
    proc = _cli("--board", ledgers["board"], "--history", ledgers["history"],
                "--project", ledgers["project"], "--days", 30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for path, stamp in before.items():
        assert _stamp(path) == stamp, path


def test_read_only_a_missing_database_is_an_error_and_is_never_created(ledgers, tmp_path):
    for flag, other in (("--board", "--history"), ("--history", "--board")):
        missing = tmp_path / f"absent-{flag.strip('-')}.db"
        proc = _cli(flag, missing, other, ledgers["history" if other == "--history" else "board"],
                    "--project", ledgers["project"])
        assert proc.returncode == 2, proc.stdout + proc.stderr
        assert proc.stderr.startswith("error:") and "Traceback" not in proc.stderr
        assert not missing.exists()
        assert not Path(f"{missing}-wal").exists() and not Path(f"{missing}-shm").exists()


def test_a_board_without_the_ledger_table_is_an_error_not_a_traceback(ledgers, tmp_path):
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    proc = _cli("--board", empty, "--history", ledgers["history"], "--project", ledgers["project"])
    assert proc.returncode == 2 and proc.stderr.startswith("error:") and "Traceback" not in proc.stderr
    proc = _cli("--board", ledgers["board"], "--history", ledgers["history"], "--days", 0)
    assert proc.returncode == 2 and "--days" in proc.stderr


def test_the_written_reading_carries_no_path_or_identifier(ledgers):
    out = ledgers["tmp"] / "reading.json"
    proc = _cli("--board", ledgers["board"], "--history", ledgers["history"],
                "--project", ledgers["project"], "--days", 30, "--output", out)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    blob = out.read_text(encoding="utf-8")
    data = json.loads(blob)
    assert data["kind"] == "observed" and data["project"] == "proj" and data["window_days"] == 30
    for forbidden in ("/Users/", "/private/", "/var/", str(ledgers["tmp"]), '"session_id"', '"card_id"'):
        assert forbidden not in blob, forbidden
    for run in ledgers["runs"]:
        assert run["session_id"] not in blob and run["card_id"] not in blob


@pytest.mark.skipif(not (os.path.exists("/usr/bin/python3") and shutil.which("/usr/bin/python3")),
                    reason="no system python3 on this machine")
def test_the_report_runs_under_the_system_python(ledgers):
    # The store stays open, as the daemon keeps the live files open: an older
    # SQLite cannot open a WAL database read-only once its last writer has
    # gone and taken the shared-memory file with it (that case is `error:`).
    holder = sqlite3.connect(ledgers["board"])
    try:
        holder.execute("SELECT COUNT(*) FROM outcome_runs").fetchone()
        proc = _cli("--board", ledgers["board"], "--history", ledgers["history"],
                    "--project", ledgers["project"], "--days", 30, python="/usr/bin/python3")
    finally:
        holder.close()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("phase implementation: 2 runs")
