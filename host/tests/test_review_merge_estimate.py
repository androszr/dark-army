"""A running Review & merge carries a ring and a time-left guess, judged
against how long earlier Review & merge runs took — the same object and the
same honest fill as a running card's `run_estimate`."""

from __future__ import annotations

import json
import time

import pytest

from dark_army_daemon import paths, run_estimate
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _stub_close


def test_no_estimate_until_three_runs_are_known():
    hist = [{"root": "/p", "seconds": 600}] * 2
    assert run_estimate.review_estimate(120, hist, root="/p") is None
    est = run_estimate.review_estimate(
        300, hist + [{"root": "/p", "seconds": 600}], root="/p")
    assert est is not None
    assert est["expected_seconds"] == 600
    assert est["remaining_seconds"] == 300
    assert 0 < est["progress"] < 0.8
    assert est["over"] is False
    assert est["basis"] == 3 and est["similar"] == 3


def test_a_run_past_the_slow_ones_says_over_and_never_reads_done():
    hist = [{"root": "/p", "seconds": s} for s in (300, 400, 500, 600)]
    est = run_estimate.review_estimate(3600, hist, root="/p")
    assert est["over"] is True
    assert est["progress"] <= run_estimate.CEILING
    assert est["remaining_seconds"] == 0


def test_junk_and_too_short_runs_are_not_evidence():
    hist = [{"root": "/p", "seconds": 10}, {"seconds": "x"}, "nope",
            {"root": "/p", "seconds": 600}, {"root": "/q", "seconds": 900}]
    assert run_estimate.review_estimate(60, hist, root="/p") is None


@pytest.mark.asyncio
async def test_a_reviewing_card_carries_the_ring_and_history_survives_restart(
        daemon, repo, monkeypatch):
    d, store = daemon
    _stub_spawn(d, monkeypatch, repo, [])
    _stub_close(d, monkeypatch)
    card = await _done_card(d, store, repo)
    ok, _ = await d.review_merge_card(card["id"])
    assert ok
    entry = d._consults[card["id"]]
    entry["session_id"] = "rm-1"
    entry["started"] = time.time() - 125
    norm = entry["root"]
    d._review_merge_history = [{"root": norm, "seconds": 600, "at": 1.0}] * 3

    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    est = snap.get("review_merge_estimate")
    assert est is not None, snap.get("review_merge_phase")
    assert est["remaining_seconds"] == 480   # floored to 2 working minutes

    # A finished run is remembered and comes back after a restart.
    d._record_review_merge_seconds(norm, time.time() - 300)
    assert len(d._review_merge_history) == 4
    await d._save_review_merge_state()
    saved = json.loads(paths.REVIEW_MERGE_STATE_PATH.read_text())
    assert len(saved["history"]) == 4
    d._review_merge_history = []
    d._restore_review_merge_state()
    assert len(d._review_merge_history) == 4


@pytest.mark.asyncio
async def test_a_waiting_card_carries_no_ring(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    d._review_merge_history = [{"root": "", "seconds": 600, "at": 1.0}] * 5
    d._card_press_waiting = {card["id"]: {"verb": "review_merge",
                                          "why": "queued", "since": 1.0}}
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap.get("review_merge_phase") == "waiting"
    assert "review_merge_estimate" not in snap
