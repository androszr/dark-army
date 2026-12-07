"""Four repeats the CPU ledger caught in the board refresh and the decisions
thread (7 Dec 2026), each now answered once and each still exact:

* which sessions are shared by more than one card — one `GROUP BY` per board
  snapshot, not one `by_session` per card;
* the "done, awaiting review" read — held until the board file changes;
* a live session's folder — resolved once per snapshot (`cached_realpath`);
* the decision history's prune — the cap's whole-table sort skipped while
  the table is under the cap, where it can match nothing.
"""

from __future__ import annotations

import os
import sqlite3

import pytest

from dark_army_daemon import decision_store as ds
from dark_army_daemon import dispatch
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


def _closed(store, title, sid):
    card = _card(store, title=title, column_name="in_progress")
    store.bind_session(card["id"], sid)
    store.declare_done(card["id"], sid, "done")
    return card


# --- shared sessions ---------------------------------------------------------

def test_shared_session_ids_matches_the_per_card_rule(store):
    a = _card(store, title="a")
    b = _card(store, title="b")
    c = _card(store, title="c")
    _card(store, title="unbound")
    _card(store, title="unbound too")
    store.bind_session(a["id"], "s-1")
    store.bind_session(b["id"], "s-1")
    store.bind_session(c["id"], "s-2")
    shared = store.shared_session_ids()
    assert shared == {"s-1"}
    for sid in ("s-1", "s-2"):
        assert (sid in shared) == (len(store.by_session(sid)) > 1)
    assert "" not in shared


def _daemon_with(board):
    d = object.__new__(BobDaemon)
    d._board = board
    return d


class _CountingBoard:
    def __init__(self, shared):
        self.shared, self.reads, self.per_card = shared, 0, 0

    def shared_session_ids(self):
        self.reads += 1
        return set(self.shared)

    def by_session(self, sid):
        self.per_card += 1
        return [1, 2] if sid in self.shared else [1]


def test_a_snapshot_reads_shared_sessions_once():
    board = _CountingBoard({"s-1"})
    d = _daemon_with(board)
    cards = [{"session_id": "s-1"}, {"session_id": "s-2"}, {"session_id": "s-1"}]
    with dispatch.normalise_memo():
        got = [d._card_shares_session(c) for c in cards]
    assert got == [True, False, True]
    assert board.reads == 1 and board.per_card == 0
    # Outside a snapshot: the per-card read, exactly as before.
    assert d._card_shares_session({"session_id": "s-1"}) is True
    assert board.per_card == 1 and board.reads == 1


def test_a_store_without_the_group_read_falls_back_per_card():
    class Old:
        def by_session(self, sid):
            return [1, 2]
    d = _daemon_with(Old())
    with dispatch.normalise_memo():
        assert d._card_shares_session({"session_id": "s"}) is True
    class Broken(_CountingBoard):
        def shared_session_ids(self):
            raise RuntimeError("locked")
    d = _daemon_with(Broken({"s"}))
    with dispatch.normalise_memo():
        assert d._card_shares_session({"session_id": "s"}) is True


# --- done awaiting review ----------------------------------------------------

def test_awaiting_review_is_held_until_the_file_changes(store, tmp_path):
    _closed(store, "first", "s-1")
    reads = []
    real = store._conn

    class Spy:
        def __getattr__(self, name):
            return getattr(real, name)

        def execute(self, sql, *a):
            if "reviewed_at IS NULL" in sql:
                reads.append(sql)
            return real.execute(sql, *a)

    store._conn = Spy()
    try:
        assert [c["title"] for c in store.done_awaiting_review()] == ["first"]
        got = store.done_awaiting_review()
        assert len(reads) == 1
        # A copy out: decorating it never edits the held answer.
        got[0]["title"] = "scribbled"
        assert store.done_awaiting_review()[0]["title"] == "first"
        assert len(reads) == 1
        # A different limit is a different question.
        store.done_awaiting_review(limit=1)
        assert len(reads) == 2
    finally:
        store._conn = real
    # A write through this store is seen at once.
    second = _closed(store, "second", "s-2")
    assert {c["title"] for c in store.done_awaiting_review()} == {"first", "second"}
    store.mark_reviewed(second["id"])
    assert [c["title"] for c in store.done_awaiting_review()] == ["first"]
    # So is a write by another connection to the same file.
    other = sqlite3.connect(tmp_path / "board.db")
    other.execute("UPDATE cards SET reviewed_at = 1 WHERE title = 'first'")
    other.commit()
    other.close()
    assert store.done_awaiting_review() == []


# --- folders inside a snapshot -----------------------------------------------

def test_cached_realpath_holds_only_inside_a_snapshot(tmp_path, monkeypatch):
    calls = []
    real = os.path.realpath
    monkeypatch.setattr(dispatch.os.path, "realpath",
                        lambda p, *a, **k: calls.append(p) or real(p))
    where = str(tmp_path)
    with dispatch.normalise_memo():
        assert dispatch.cached_realpath(where) == real(where)
        assert dispatch.cached_realpath(where) == real(where)
        # Root strings and other answers never collide in the one memo.
        assert dispatch.normalise_root(where) == real(where)
    assert calls.count(where) == 2
    dispatch.cached_realpath(where)
    assert calls.count(where) == 3


def test_session_lookup_uses_the_snapshot_memo():
    import inspect
    from dark_army_daemon import daemon_board
    src = inspect.getsource(daemon_board.BoardVerbsMixin._session_id_inside)
    assert "os.path.realpath" not in src
    assert src.count("dispatch.cached_realpath(") == 2


# --- the decision history's prune --------------------------------------------

@pytest.fixture
def decisions(tmp_path):
    clock = [10_000_000.0]
    s = ds.DecisionStore(tmp_path / "decisions.db", clock=lambda: clock[0])
    s.open()
    s.test_clock = clock
    yield s
    s.close()


def _facts(text, sid="s"):
    return dict(root="/a", project="p", session_id=sid, source_id=text,
                kind="question", question_text=text,
                questions=[{"text": text, "options": ["yes", "no"]}])


def test_prune_under_the_cap_skips_the_sort_and_still_ages_out(decisions, monkeypatch):
    sorts = []
    real = decisions.db

    class Spy:
        def __getattr__(self, name):
            return getattr(real, name)

        def __enter__(self):
            return real.__enter__()

        def __exit__(self, *a):
            return real.__exit__(*a)

        def execute(self, sql, *a):
            if "NOT IN" in sql:
                sorts.append(sql)
            return real.execute(sql, *a)

    decisions.db = Spy()
    decisions.observe("q:1", _facts("one"))
    assert sorts == []
    # Ninety days on, the old episode and its events go, as before.
    decisions.test_clock[0] += ds.RETENTION_DAYS * 86400 + 10
    decisions.observe("q:2", _facts("two"))
    decisions.db = real
    rows = real.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
    assert rows == 1
    assert real.execute("SELECT value FROM meta WHERE key='pruned_through'").fetchone()


def test_prune_over_the_cap_still_trims_to_it(decisions, monkeypatch):
    monkeypatch.setattr(ds, "MAX_EVENTS", 3)
    monkeypatch.setattr(ds, "MAX_RECORDS", 2)
    for i in range(6):
        decisions.test_clock[0] += 1
        decisions.observe(f"q:{i}", _facts(f"n{i}", sid=str(i)))
    db = decisions.db
    assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] <= 3
    assert db.execute("SELECT COUNT(*) FROM episodes").fetchone()[0] <= 2


def test_prune_indexes_exist(decisions):
    names = {r[0] for r in decisions.db.execute(
        "SELECT name FROM sqlite_master WHERE type='index'")}
    assert {"events_stamp", "episodes_updated", "receipts_stamp"} <= names
