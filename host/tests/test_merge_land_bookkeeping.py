"""A merge that has landed stays merged, whatever its bookkeeping does.

One real merge per row, its after-land chores made to raise: the card reads
*merged*, main holds the work, no `card_merge_blocked` line is written and the
other chores still run (`docs/card-worktrees.md`, *After it lands*).
"""

from __future__ import annotations

import os

import pytest

from dark_army_daemon import merges
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _done_card, _git, _merge, _rev, _settle, _template_repo, _trust, daemon,
    repo)
from tests.test_review_merge import _armed


def _boom(*_args, **_kwargs):
    raise RuntimeError("made to fail")


async def _boom_async(*_args, **_kwargs):
    raise RuntimeError("made to fail")


def _watch(d, monkeypatch) -> list:
    """Every diary kind, outcome count and kept-review drop, in order."""
    seen: list = []
    log, count, drop = (d._log_card_event, d._note_merge_outcome,
                        d._lane_drop_kept)

    def logged(card, kind, *args, **kw):
        seen.append(kind)
        return log(card, kind, *args, **kw)

    async def counted(card, state):
        seen.append("counted")
        return await count(card, state)

    def dropped(cid):
        seen.append("dropped")
        return drop(cid)

    monkeypatch.setattr(d, "_log_card_event", logged)
    monkeypatch.setattr(d, "_note_merge_outcome", counted)
    monkeypatch.setattr(d, "_lane_drop_kept", dropped)
    return seen


def _break(d, monkeypatch, chore: str) -> None:
    if chore == "diary":
        log = d._log_card_event

        def diary(card, kind, *args, **kw):
            if kind == "card_merged":
                _boom()
            return log(card, kind, *args, **kw)

        monkeypatch.setattr(d, "_log_card_event", diary)
    elif chore == "release":
        release = d._maybe_release_worktree

        async def released(card, **kw):
            if kw.get("merging"):
                _boom()
            return await release(card, **kw)

        monkeypatch.setattr(d, "_maybe_release_worktree", released)
    elif chore == "readback":
        call = d._board_call
        state: list = []

        async def board_call(method, *args, **kw):
            if method == "record_merge" and args[1] == "merged":
                state.append("recorded")
            elif method == "get" and state == ["recorded"]:
                state.append("failed")
                _boom()
            return await call(method, *args, **kw)

        monkeypatch.setattr(d, "_board_call", board_call)
    else:
        name = {"count": "_note_merge_outcome", "delete": "_merge_delete_branch",
                "limits": "_limits_used", "timing": "_lane_log_timing",
                # Past its own guard: only the catch-all is left.
                "drain": "_drain_queue_now"}[chore]
        monkeypatch.setattr(d, name, _boom_async)


@pytest.mark.asyncio
@pytest.mark.parametrize("chore, contained, kept", [
    ("count", False, ()),
    ("diary", False, ()),
    ("limits timing", False, ()),
    ("release", False, (merges.FOLDER_KEPT_SUFFIX, merges.BRANCH_KEPT_SUFFIX)),
    ("delete", False, (merges.BRANCH_KEPT_SUFFIX,)),
    ("count", True, ()),
    ("drain", False, ()),
    ("readback", False, ()),
], ids=["count", "diary", "limits_and_timing", "release", "delete",
        "already_contained", "records_no_stop", "readback"])
async def test_a_failing_chore_keeps_merged(
        daemon, repo, tmp_path, monkeypatch, chore, contained, kept):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    card = await _done_card(d, store, repo, check=False)
    branch = card["worktree_branch"]
    tip = _rev(repo, branch)
    if contained:
        _git(repo, "merge", "-q", "--ff-only", branch)
    before = _rev(repo)
    seen = _watch(d, monkeypatch)
    for one in chore.split():
        _break(d, monkeypatch, one)

    ok, detail = await _merge(d, card["id"])

    assert ok, detail
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    start = (merges.ALREADY_MERGED_NOTE if contained
             else merges.MERGED_NOTE.split("{1}")[0].format("main"))
    assert got["merge_note"].startswith(start)
    assert (_rev(repo) == before) is contained
    _git(repo, "merge-base", "--is-ancestor", tip, "main")
    assert "card_merge_blocked" not in seen
    # One chore failing skips none of the others.
    assert "dropped" in seen
    assert chore == "diary" or "card_merged" in seen
    assert chore == "count" or "counted" in seen
    note = got["merge_note"]
    assert (merges.FOLDER_KEPT_SUFFIX in note) is (
        merges.FOLDER_KEPT_SUFFIX in kept)
    assert (merges.BRANCH_KEPT_SUFFIX in note) is (
        merges.BRANCH_KEPT_SUFFIX in kept)
    if kept:
        assert _rev(repo, branch) == tip
    if chore == "release":
        # A kept folder is not left on the merge's detached commit.
        assert _git(card["worktree_path"], "rev-parse", "--abbrev-ref",
                    "HEAD").strip() == branch


@pytest.mark.asyncio
async def test_review_merge_ship_with_a_failing_count_stays_merged(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    cid = (await _armed(d, store, repo, monkeypatch))["id"]
    seen = _watch(d, monkeypatch)
    _break(d, monkeypatch, "count")
    monkeypatch.setattr(d, "_session_inside", lambda path: False)

    await d._flush_review_merge_pending()
    await _settle(d)

    assert store.get(cid)["merge_state"] == "merged"
    assert cid not in d._review_merge_pending
    assert cid not in (d._review_merge_rounds or {})
    assert "card_merge_blocked" not in seen


@pytest.mark.asyncio
async def test_a_real_stop_still_records_its_state(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    card = await _done_card(d, store, repo, file="a.txt", check=False)
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("main\n")
    _git(repo, "commit", "-q", "-am", "main moved")
    seen = _watch(d, monkeypatch)

    await _merge(d, card["id"])

    assert store.get(card["id"])["merge_state"] == "conflict"
    assert "card_merge_blocked" in seen
