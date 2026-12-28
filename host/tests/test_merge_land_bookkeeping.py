"""A merge that has landed stays merged, whatever its bookkeeping does.

Real merges with the after-land chores made to raise: the card reads *merged*,
main holds the work, no `card_merge_blocked` line is written and every chore is
still attempted (`docs/card-worktrees.md`, *After it lands*).
"""

from __future__ import annotations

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
    """Every after-land step attempted, in order, whether it then fails or
    not: called after `_break`, so it sits outside the failure."""
    seen: list = []
    log, drop = d._log_card_event, d._lane_drop_kept

    def logged(card, kind, *args, **kw):
        seen.append(kind)
        return log(card, kind, *args, **kw)

    def dropped(cid):
        seen.append("dropped")
        return drop(cid)

    def noting(name, step):
        async def noted(*args, **kw):
            seen.append(name)
            return await step(*args, **kw)
        return noted

    monkeypatch.setattr(d, "_log_card_event", logged)
    monkeypatch.setattr(d, "_lane_drop_kept", dropped)
    for chore, name in _STEPS.items():
        monkeypatch.setattr(d, name, noting(chore, getattr(d, name)))
    return seen


#: The steps that fail by raising outright.
_STEPS = {"limits": "_limits_used", "delete": "_merge_delete_branch",
          "timing": "_lane_log_timing", "count": "_note_merge_outcome",
          # Past every guard: only the catch-all is left.
          "drain": "_drain_queue_now"}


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
        monkeypatch.setattr(d, _STEPS[chore], _boom_async)


@pytest.mark.asyncio
@pytest.mark.parametrize("chores, contained, kept", [
    # Every step fails in one merge: one without its guard would end the
    # landing there, and the steps after it would not be seen.
    ("limits release readback timing diary count drain", False,
     (merges.FOLDER_KEPT_SUFFIX, merges.BRANCH_KEPT_SUFFIX)),
    ("delete count", True, (merges.BRANCH_KEPT_SUFFIX,)),
], ids=["every_step", "already_contained"])
async def test_failing_chores_keep_merged(
        daemon, repo, tmp_path, monkeypatch, chores, contained, kept):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    card = await _done_card(d, store, repo, check=False)
    branch = card["worktree_branch"]
    tip = _rev(repo, branch)
    if contained:
        _git(repo, "merge", "-q", "--ff-only", branch)
    before = _rev(repo)
    for chore in chores.split():
        _break(d, monkeypatch, chore)
    seen = _watch(d, monkeypatch)

    ok, detail = await _merge(d, card["id"])

    assert ok, detail
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    start = (merges.ALREADY_MERGED_NOTE if contained
             else merges.MERGED_NOTE.split("{1}")[0].format("main"))
    assert got["merge_note"].startswith(start)
    assert (_rev(repo) == before) is contained
    _git(repo, "merge-base", "--is-ancestor", tip, "main")
    # Nothing recorded as a stop, and no step skipped by an earlier failure.
    steps = (["limits", "delete", "dropped", "card_merged", "count", "drain"]
             if contained else
             ["limits", "timing", "dropped", "card_merged", "count", "drain"])
    assert [s for s in seen if s in {*steps, "card_merge_blocked"}] == steps
    for suffix in (merges.FOLDER_KEPT_SUFFIX, merges.BRANCH_KEPT_SUFFIX):
        assert (suffix in got["merge_note"]) is (suffix in kept)
    assert _rev(repo, branch) == tip
    if not contained:
        # A kept folder is not left on the merge's detached commit.
        assert _git(card["worktree_path"], "rev-parse", "--abbrev-ref",
                    "HEAD").strip() == branch


@pytest.mark.asyncio
async def test_review_merge_ship_with_a_failing_count_stays_merged(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    cid = (await _armed(d, store, repo, monkeypatch))["id"]
    _break(d, monkeypatch, "count")
    seen = _watch(d, monkeypatch)
    monkeypatch.setattr(d, "_session_inside", lambda path: False)

    await d._flush_review_merge_pending()
    await _settle(d)

    assert store.get(cid)["merge_state"] == "merged"
    assert cid not in d._review_merge_pending
    assert cid not in (d._review_merge_rounds or {})
    assert "card_merge_blocked" not in seen
