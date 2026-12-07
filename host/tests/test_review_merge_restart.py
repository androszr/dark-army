"""Review & merge survives a daemon restart (a Rebuild & restart mid-batch).

The in-flight pieces — the bound reviewer, a SHIP waiting to merge and a
press waiting its turn — are saved to `review-merge.json` and taken back on
start, so the card stays "running" instead of being offered again.
"""

from __future__ import annotations

import json

import pytest

from dark_army_daemon import paths
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _SHIP, _stub_close


def _forget(d):
    """What a restart loses: every in-memory piece."""
    d._consults = {}
    d._review_merge_pending = {}
    d._card_press_waiting = {}
    d._review_merge_saved = None


def _running(d, store, cid):
    row = store.get(cid)
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    return snap.get("review_merge_running") is True


@pytest.mark.asyncio
async def test_a_bound_reviewer_comes_back_and_its_ship_still_merges(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    closed = _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    d._consults[card["id"]]["session_id"] = "rm-1"
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"][card["id"]]["session_id"] == "rm-1"

    _forget(d)
    assert not _running(d, store, card["id"])   # the bug: offered again
    d._restore_review_merge_state()
    assert _running(d, store, card["id"])

    _, detail = await d.answer_card_by_session("rm-1", _SHIP)
    assert detail == "answered"
    assert card["id"] in d._review_merge_pending
    assert closed == ["rm-1"]


@pytest.mark.asyncio
async def test_an_unbound_reviewer_is_never_saved(daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    card = await _done_card(d, store, repo)
    assert (await d.review_merge_card(card["id"]))[0]
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"] == {}


@pytest.mark.asyncio
async def test_pending_merge_and_waiting_press_come_back(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    d._review_merge_pending = {cid: {"tip": "abc", "session_id": "rm-1",
                                     "since": 1.0}}
    d._card_press_waiting = {"other": {"verb": "review_merge", "tip": "",
                                       "since": 2.0, "why": "queued"}}
    await d._save_review_merge_state()
    _forget(d)
    d._restore_review_merge_state()
    assert d._review_merge_pending[cid]["tip"] == "abc"
    assert d._card_press_waiting["other"]["why"] == "queued"
    assert _running(d, store, cid)


@pytest.mark.asyncio
async def test_the_line_keeps_its_order_across_a_restart(daemon, repo):
    """The file is written with sorted keys, so the order is the press time
    (`since`), never the card id."""
    d, store = daemon
    root = repo
    d._card_press_waiting = {
        "zzz": {"verb": "review_merge", "since": 1.0, "why": "queued",
                "root": root},
        "aaa": {"verb": "review_merge", "since": 2.0, "why": "queued",
                "root": root},
        # From an older build: no root, still counted in the line.
        "mmm": {"verb": "review_merge", "since": 3.0, "why": "queued"},
    }
    await d._save_review_merge_state()
    _forget(d)
    d._restore_review_merge_state()
    assert d._review_merge_line(root) == ["zzz", "aaa", "mmm"]
    assert d._review_merge_place({"id": "aaa", "root": root}) == 2


def test_a_restored_reviewer_is_not_dropped_before_the_fleet_lists_it(daemon):
    d, _store = daemon
    d._restore_review_merge_state({"consults": {"c1": {
        "session_id": "rm-1", "purpose": "review_merge", "started": 1.0}}})
    import time
    assert d._bind_consults({}, time.time()) is False
    assert "c1" in d._consults
    assert d._bind_consults({}, time.time() + 1000) is True
    assert "c1" not in d._consults


@pytest.mark.parametrize("raw", [None, [], {"consults": "x"},
                                 {"consults": {"c": {"purpose": "review"}}},
                                 {"pending": {"c": 3}}, {"version": 99}])
def test_a_damaged_or_newer_file_restores_nothing(daemon, raw):
    d, _store = daemon
    if raw is None:
        paths.REVIEW_MERGE_STATE_PATH.write_text("{not json")
        d._restore_review_merge_state()
    else:
        d._restore_review_merge_state(raw)
    assert d._consults == {} and d._review_merge_pending == {}


@pytest.mark.asyncio
async def test_a_one_way_ship_survives_a_restart_through_the_store_alone(
        daemon, repo, tmp_path, monkeypatch):
    """A one-way SHIP has no in-memory piece: the store carries it, so a
    fresh daemon on the same file still reads the one-way line, offers no
    Review & merge and restores nothing into the pending merges."""
    from dark_army_daemon import merges
    from dark_army_daemon.board import BoardStore
    from dark_army_daemon.daemon import BobDaemon
    from tests.test_review_merge import _SHIP_ONE_WAY
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    assert (await d.review_merge_card(card["id"]))[0]
    d._consults[card["id"]]["session_id"] = "rm-1"
    # The consult was saved with the plan's door before the answer.
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert saved["consults"][card["id"]]["plan_door"] == ""
    await d.answer_card_by_session("rm-1", _SHIP_ONE_WAY)
    assert d._review_merge_pending == {}
    await d._save_review_merge_state()
    store.close()

    fresh = BobDaemon(sessions_path=tmp_path / "sessions2.json")
    reopened = BoardStore(tmp_path / "board.db")
    reopened.connect()
    fresh._board = reopened
    try:
        fresh._restore_review_merge_state()
        assert fresh._review_merge_pending == {}
        row = reopened.get(card["id"])
        snap = fresh._decorate_card_for_snapshot(
            fresh._trim_card_for_snapshot(row), {})
        assert snap["merge_line"] == merges.REVIEW_ONE_WAY_LINE
        assert snap["review_merge_offered"] is False
        assert "review_rubric" not in snap
    finally:
        reopened.close()
        store.connect()  # the fixture closes it again
