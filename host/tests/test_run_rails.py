"""The Review & merge rail's one daemon fact: `review_merge_phase`, which of
the press's in-memory steps a Done card is on (`_review_merge_phase`),
published by `_decorate_merge` and drawn by `CardJourney.reviewMergeRail` on
both clients. Absent where no press is in flight, so an older client and a
quiet card see nothing new."""
from __future__ import annotations

import pytest

from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _template_repo, daemon, repo)


def _snap(d, store, cid):
    return d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(cid)), {})


@pytest.mark.asyncio
async def test_the_phase_follows_the_press_and_is_absent_otherwise(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    assert "review_merge_phase" not in _snap(d, store, cid)

    d._card_press_waiting = {cid: {"verb": "review_merge", "why": "queued",
                                   "since": 1.0}}
    assert _snap(d, store, cid)["review_merge_phase"] == "waiting"

    d._card_press_waiting = {}
    d._consults[cid] = {"card_id": cid, "purpose": "review_merge",
                        "session_id": ""}
    assert _snap(d, store, cid)["review_merge_phase"] == "reviewing"

    d._review_merge_pending = {cid: {"tip": "abc", "session_id": "",
                                     "since": 1.0}}
    assert _snap(d, store, cid)["review_merge_phase"] == "approved"

    d._review_merge_pending = {}
    d._consults.pop(cid)
    assert "review_merge_phase" not in _snap(d, store, cid)


@pytest.mark.asyncio
async def test_a_plain_review_or_merge_press_is_no_phase(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    d._consults[cid] = {"card_id": cid, "purpose": "review", "session_id": ""}
    d._card_press_waiting = {cid: {"verb": "merge", "since": 1.0}}
    assert "review_merge_phase" not in _snap(d, store, cid)
