"""The merge-conflict trip against a real git conflict: one attempt, one place
in the project's window, and a clean merge a verdict too
(`test_merge_card_fix.py`'s seams)."""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import dispatch
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _git, _merge, _stub_spawn, _template_repo, daemon, repo)


@pytest.mark.asyncio
async def test_a_conflicting_merge_puts_exactly_one_conflict_in_the_window(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("main edit\n")
    _git(repo, "commit", "-q", "-am", "main edit")

    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "conflict"
    root = dispatch.normalise_root(repo)
    window = d._merge_trips[root]["results"]
    assert [(r["card"], r["state"]) for r in window] == [
        (card["id"], "conflict")]
    assert not d._auto_start_hold(repo)


@pytest.mark.asyncio
async def test_a_clean_merge_is_counted_as_merged(daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, file="fresh.txt", text="new\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    root = dispatch.normalise_root(repo)
    assert [(r["card"], r["state"]) for r in d._merge_trips[root]["results"]] \
        == [(card["id"], "merged")]
