"""A card closed with its work uncommitted is never recorded merged, and a
stale merged mark does not block a branch that has commits main lacks.

Seen 21 Dec 2026 on card 9798edb6: its run closed to Done with twelve files
uncommitted in its folder and an empty branch. Review & merge read "nothing
ahead of main", recorded the card merged, and — once the work was committed
on the branch — refused every later press with "already merged". Real git,
the seams of `test_merge_card.py` and `test_review_merge.py`.
"""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import merges
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _git, _stub_spawn, _template_repo, daemon, repo)
from tests.test_review_merge import _empty_done_card


def _leave_work(card) -> None:
    with open(os.path.join(card["worktree_path"], "new.txt"), "w") as f:
        f.write("work\n")


def _commit_work(card) -> None:
    path = card["worktree_path"]
    _git(path, "add", "-A")
    _git(path, "-c", "user.email=t@example.com", "-c", "user.name=t",
         "commit", "-q", "-m", "the card's work")


@pytest.mark.asyncio
async def test_uncommitted_work_beside_an_empty_branch_is_not_merged(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _empty_done_card(d, store, repo, title="uncommitted")
    _leave_work(card)
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (False, merges.UNCOMMITTED_WORK_REFUSAL)
    assert opened == []
    assert store.get(card["id"])["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_clean_empty_branch_is_still_recorded_merged(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _empty_done_card(d, store, repo, title="nothing")
    ok, detail = await d.review_merge_card(card["id"])
    assert (ok, detail) == (True, merges.NOTHING_TO_MERGE_REFUSAL)
    assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_stale_merged_mark_does_not_block_new_commits(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _empty_done_card(d, store, repo, title="stale mark")
    # The mark an older build wrote on the empty close.
    store.record_merge(card["id"], "merged", merges.ALREADY_MERGED_NOTE)
    _leave_work(card)
    _commit_work(card)
    fresh = store.get(card["id"])
    # The snapshot's cached read runs no git and still says merged.
    assert d._merge_gate_sync(fresh, busy=False, cached=True)[0] \
        == merges.ALREADY_MERGED_REFUSAL
    # A press reads the branch: it has a commit main lacks.
    assert d._merge_gate_sync(fresh, busy=False)[0] \
        != merges.ALREADY_MERGED_REFUSAL
    ok, detail = await d.review_merge_card(card["id"])
    assert ok, detail
    assert detail != merges.NOTHING_TO_MERGE_REFUSAL
    assert len(opened) == 1  # a reviewer was sent
    assert store.get(card["id"])["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_real_merged_mark_still_refuses(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _empty_done_card(d, store, repo, title="really merged")
    store.record_merge(card["id"], "merged", merges.ALREADY_MERGED_NOTE)
    fresh = store.get(card["id"])
    # Nothing ahead of main: the mark is true and the press refuses.
    assert d._merge_gate_sync(fresh, busy=False)[0] \
        == merges.ALREADY_MERGED_REFUSAL
    assert (await d.review_merge_card(card["id"]))[1] \
        == merges.ALREADY_MERGED_REFUSAL


def test_the_branch_ahead_read_fails_safe(daemon, repo):
    d, _store = daemon
    assert d._branch_ahead_sync(repo, "card/no-such-branch") is False
    assert d._branch_ahead_sync("", "x") is False
    assert d._uncommitted_beside_empty_sync(repo, "x", "") is False
