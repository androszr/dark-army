"""`lifecycle_insight_facts`: what History's insights read of board.db."""
from __future__ import annotations

import pytest

from dark_army_daemon.board import BoardStore


@pytest.fixture
def store(tmp_path):
    s = BoardStore(tmp_path / "board.db")
    s.connect()
    yield s
    s.close()


def _card(store, cid, root="/p", deleted=None):
    store._conn.execute(
        "INSERT INTO lifecycle_cards(card_id, root, title, tracking_since, deleted_at) "
        "VALUES (?,?,?,?,?)", (cid, root, f"title {cid}", 0.0, deleted))


def _attempt(store, cid, start, end, disp="completed", seq=0, sid="s"):
    cur = store._conn.execute(
        "INSERT INTO lifecycle_attempts(card_id, started_at, ended_at, disposition, "
        "session_id, sequence) VALUES (?,?,?,?,?,?)",
        (cid, start, end, disp, sid, seq))
    return cur.lastrowid


def _span(store, cid, a, b, cat="execution", cause="", coverage="complete"):
    store._conn.execute(
        "INSERT INTO lifecycle_spans(card_id, utc_start, utc_end, category, cause, "
        "coverage) VALUES (?,?,?,?,?,?)", (cid, a, b, cat, cause, coverage))


def test_gap_and_incomplete_spans_are_never_returned(store):
    _card(store, "c1")
    _attempt(store, "c1", 100, 200)
    _span(store, "c1", 100, 200)
    _span(store, "c1", 100, 200, cat="gap", coverage="gap")
    _span(store, "c1", 100, 200, coverage="partial")
    _span(store, "c1", 100, 200, cat="review", cause="manual_check")
    facts = store.lifecycle_insight_facts(since=0, until=1000)
    assert [(s["category"], s["cause"]) for s in facts["spans"]["c1"]] == [
        ("execution", ""), ("review", "manual_check")]


def test_removed_attempts_are_excluded_and_finished_is_the_first_completion(store):
    _card(store, "c1")
    _attempt(store, "c1", 10, 50, disp="completed")
    _attempt(store, "c1", 60, 900, disp="completed", seq=1)
    _attempt(store, "c1", 70, 80, disp="removed", seq=2)
    facts = store.lifecycle_insight_facts(since=0, until=100)
    assert [f["card_id"] for f in facts["finished"]] == ["c1"]
    assert facts["finished"][0]["finished_at"] == 50
    assert [a["disposition"] for a in facts["attempts"]["c1"]] == ["completed", "completed"]
    # Its later completion never makes it finish a second time.
    assert store.lifecycle_insight_facts(since=100, until=1000)["finished"] == []


def test_the_window_is_half_open(store):
    for cid, end in (("a", 100), ("b", 200), ("c", 300)):
        _card(store, cid)
        _attempt(store, cid, 1, end)
    facts = store.lifecycle_insight_facts(since=100, until=300)
    assert sorted(f["card_id"] for f in facts["finished"]) == ["a", "b"]


def test_the_root_filter_and_deleted_cards(store, tmp_path):
    root = str(tmp_path.resolve())
    _card(store, "in", root=root)
    _card(store, "out", root="/elsewhere")
    _card(store, "gone", root=root, deleted=5.0)
    for cid in ("in", "out", "gone"):
        _attempt(store, cid, 1, 50)
    both = store.lifecycle_insight_facts(since=0, until=100)
    assert {f["card_id"] for f in both["finished"]} == {"in", "out", "gone"}
    mine = store.lifecycle_insight_facts(root=root, since=0, until=100)
    assert {f["card_id"] for f in mine["finished"]} == {"in", "gone"}


def test_attempts_started_in_the_window_mark_second_runs(store):
    _card(store, "c1")
    _attempt(store, "c1", 10, 20, disp="cancelled")
    _attempt(store, "c1", 30, 40, seq=1)
    facts = store.lifecycle_insight_facts(since=25, until=100)
    assert [(s["card_id"], s["is_first"]) for s in facts["started"]] == [("c1", False)]
    again = store.lifecycle_insight_facts(since=0, until=25)
    assert [s["is_first"] for s in again["started"]] == [True]
