"""Four more repeats the CPU ledger caught in the board pass (7 Dec 2026),
each now answered once and each still exact:

* the run-health counts — held until the board file changes;
* a transcript's question result — skipped while the decision history is
  unchanged since it was last checked;
* a card folder's project label — held across passes while the enrolled
  projects are unchanged, for at most a minute;
* a bound card's outcome run row — once confirmed on this connection, not
  read again (run rows are never deleted or moved).
"""

from __future__ import annotations

import sqlite3

import pytest

from dark_army_daemon import decision_store as ds
from dark_army_daemon import enrollment
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    try:
        yield s
    finally:
        s.close()


def _card(store, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": "/tmp/bob"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    return card


class _Spy:
    """Counts the SQL statements matching `needle` on a wrapped connection."""

    def __init__(self, real, needle):
        self.real, self.needle, self.hits = real, needle, 0

    def __getattr__(self, name):
        return getattr(self.real, name)

    def __enter__(self):
        return self.real.__enter__()

    def __exit__(self, *a):
        return self.real.__exit__(*a)

    def execute(self, sql, *a):
        if self.needle in sql:
            self.hits += 1
        return self.real.execute(sql, *a)


# --- run-health counts -------------------------------------------------------

def test_run_health_counts_are_held_until_the_file_changes(store, tmp_path):
    a = _card(store, title="a")
    store.bind_session(a["id"], "s-1")
    real = store._conn
    spy = _Spy(real, "COUNT(DISTINCT session_id)")
    store._conn = spy
    try:
        first = store.run_health_counts([a["id"]])
        again = store.run_health_counts([a["id"]])
        assert first == again and spy.hits == 1
        # A copy out: editing it never edits the held answer.
        again[a["id"]]["attempts"] = 99
        assert store.run_health_counts([a["id"]]) == first
        assert spy.hits == 1
        # Another set of cards is another question.
        store.run_health_counts([a["id"], "nope"])
        assert spy.hits == 2
    finally:
        store._conn = real
    # A write by another connection is seen at once.
    other = sqlite3.connect(tmp_path / "board.db")
    other.execute("INSERT OR REPLACE INTO outcome_cards(card_id, root, title,"
                  " objective, tracking_since, rework_count)"
                  " VALUES (?, '/tmp/bob', 'a', '{}', 0, 3)", (a["id"],))
    other.commit()
    other.close()
    assert store.run_health_counts([a["id"]])[a["id"]]["returns"] == 3


# --- question results --------------------------------------------------------

@pytest.fixture
def decisions(tmp_path):
    s = ds.DecisionStore(tmp_path / "decisions.db")
    s.open()
    yield s
    s.close()


def test_a_question_result_is_checked_once_per_change(decisions):
    decisions.observe("question:s", dict(
        root="/a", project="p", session_id="s", source_id="t1",
        kind="question", question_text="go?",
        questions=[{"text": "go?", "options": ["yes", "no"]}]))
    real = decisions.db
    spy = _Spy(real, "WHERE slot=?")
    decisions.db = spy
    decisions._results_conn = spy     # the same connection, wrapped
    try:
        decisions.observed_question_result("s", "t1", "yes")
        n = spy.hits
        assert n >= 1
        decisions.observed_question_result("s", "t1", "yes")
        decisions.observed_question_result("s", "t1", "yes")
        assert spy.hits == n
        # A different outcome is a different result.
        decisions.observed_question_result("s", "t1", "no")
        assert spy.hits > n
    finally:
        decisions.db = real
    row = real.execute("SELECT data FROM episodes").fetchone()
    assert '"answered_observed"' in row[0]


def test_a_reopened_connection_forgets_the_checked_results(decisions):
    decisions.observed_question_result("s", "t1", "yes")
    assert decisions._results_seen
    decisions._results_conn = object()
    decisions.observed_question_result("s", "t1", "yes")
    assert decisions._results_conn is decisions.db


# --- card folder labels ------------------------------------------------------

def test_card_root_labels_hold_until_the_enrolment_changes(monkeypatch):
    d = object.__new__(BobDaemon)
    roots = {"/a"}
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: set(roots))
    memo = d._card_root_labels()
    memo["/a/x"] = "a"
    assert d._card_root_labels() is memo
    roots.add("/b")
    assert d._card_root_labels() == {}


def test_card_root_labels_age_out(monkeypatch):
    d = object.__new__(BobDaemon)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {"/a"})
    memo = d._card_root_labels()
    memo["/a/x"] = "a"
    roots, at, held = d._card_label_memo
    d._card_label_memo = (roots, at - d.CARD_LABEL_HOLD_SECONDS - 1, held)
    assert d._card_root_labels() == {}


def test_the_relabel_loop_reads_the_memo():
    import inspect
    from dark_army_daemon import daemon_board
    src = inspect.getsource(daemon_board.BoardVerbsMixin._reconcile_board)
    assert "self._card_root_labels()" in src


# --- outcome run rows --------------------------------------------------------

def test_a_settled_run_row_is_not_read_again(store):
    a = _card(store, title="a", tool="claude")
    real = store._conn
    spy = _Spy(real, "FROM outcome_runs WHERE provider=?")
    assert store.record_outcome_run(a["id"], "claude", "s-1",
                                    "implementation", late=True)
    store._conn = spy
    store._runs_settled_conn = spy    # the same connection, wrapped
    try:
        for _ in range(3):
            assert store.record_outcome_run(a["id"], "claude", "s-1",
                                            "implementation", late=True)
        assert spy.hits == 0
        # Another session is another row: read.
        store.record_outcome_run(a["id"], "claude", "s-2",
                                 "implementation", late=True)
        assert spy.hits == 1
    finally:
        store._conn = real
    n = real.execute("SELECT COUNT(*) FROM outcome_runs").fetchone()[0]
    assert n == 2


def test_a_conflicting_run_is_never_settled(store):
    a = _card(store, title="a", tool="claude")
    b = _card(store, title="b", tool="claude")
    assert store.record_outcome_run(a["id"], "claude", "s-1",
                                    "implementation", late=True)
    assert not store.record_outcome_run(b["id"], "claude", "s-1",
                                        "implementation", late=True)
    assert (b["id"], "claude", "s-1", "implementation") not in store._runs_settled
