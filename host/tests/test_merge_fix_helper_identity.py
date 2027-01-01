"""FIXING… means Dark Army's Fix helper, not any session in the card's folder.

A stopped merge with only the card's own earlier assistant open shows the
stop and says a session is still open; MERGE and Fix stay drawn and the press
is refused in words. Seams: the cached agents snapshot and the stub spawner of
`test_merge_card.py`.
"""

import pytest

from dark_army_daemon import merges
from tests.test_merge_card import (  # noqa: F401 — fixtures
    _done_card, _inside_row, _stub_spawn, _template_repo, daemon, repo)
from tests.test_merge_card import _fixer_row
from tests.test_review_merge import _lead_tab


def _stop(store, cid, kind):
    if kind == "conflict":
        store.record_merge(cid, "conflict", "Merge needs you: stopped.")
    elif kind == "checks_failed":
        store.record_merge(cid, "checks_failed", merges.CHECKS_FAILED_NOTE
                           .format(1, "log"))
    elif kind == "unsaved":
        store.record_merge(cid, "blocked",
                           merges.OVERLAP_REFUSAL.format("a.txt"))
    else:
        store.record_merge(cid, "blocked", merges.DIRTY_FOLDER_REFUSAL)


def _snap(d, store, cid):
    return d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(cid)), {})


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["conflict", "checks_failed", "unsaved",
                                  "folder_dirty"])
async def test_the_cards_own_open_session_is_not_fixing(daemon, repo, kind):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, kind)
    path = store.get(cid)["worktree_path"]
    d._agents_snapshot_cache = _inside_row(path)
    snap = _snap(d, store, cid)
    assert "merge_fix_running" not in snap
    assert "merge_fix_session_id" not in snap
    assert snap["merge_line"].endswith(merges.SESSION_OPEN_SUFFIX)
    assert snap["merge_line"].startswith(
        store.get(cid)["merge_note"][:20])
    assert snap["merge_offered"] is True


@pytest.mark.asyncio
async def test_a_stamped_fix_helper_reads_fixing(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._agents_snapshot_cache = {"running": [_fixer_row("fx", cid, path, "")]}
    snap = _snap(d, store, cid)
    assert snap["merge_fix_running"] is True
    assert snap["merge_fix_session_id"] == "fx"
    assert snap["merge_offered"] is False
    assert snap["merge_line"].endswith(merges.HELPER_AT_WORK_SUFFIX)


@pytest.mark.asyncio
async def test_another_cards_fixer_does_not_count(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._agents_snapshot_cache = {
        "running": [_fixer_row("fx", "other-card", path, "")]}
    snap = _snap(d, store, cid)
    assert "merge_fix_running" not in snap
    assert snap["merge_line"].endswith(merges.SESSION_OPEN_SUFFIX)


@pytest.mark.asyncio
async def test_a_review_receipt_is_not_fixing(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    d._hold_folder(cid, repo, "p", "review")
    d._agents_snapshot_cache = {}
    snap = _snap(d, store, cid)
    assert "merge_fix_running" not in snap
    assert snap["merge_line"].endswith(merges.SESSION_OPEN_SUFFIX)


@pytest.mark.asyncio
async def test_a_fix_receipt_reads_fixing_before_the_helper_is_seen(
        daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    d._hold_folder(cid, repo, "p", "fix")
    d._agents_snapshot_cache = {}
    snap = _snap(d, store, cid)
    assert snap["merge_fix_running"] is True
    assert "merge_fix_session_id" not in snap


@pytest.mark.asyncio
async def test_an_unstamped_helper_binds_and_holds_after_the_window(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._hold_folder(cid, repo, "p", "fix")
    # A Lead's tab in the folder is not the helper Dark Army waits for.
    _lead_tab(d, path, monkeypatch)
    d._bind_merge_helpers(store.cards())
    assert not d._merge_helpers[cid].get("bound")
    d._agents_snapshot_cache = _inside_row(path, "s-h")
    d._bind_merge_helpers(store.cards())
    entry = d._merge_helpers[cid]
    assert entry["bound"] is True and entry["session_id"] == "s-h"
    d._merge_helpers = {cid: {**entry, "since": 0.0}}
    snap = _snap(d, store, cid)
    assert snap["merge_fix_running"] is True
    assert snap["merge_fix_session_id"] == "s-h"
    d._agents_snapshot_cache = {}
    assert "merge_fix_running" not in _snap(d, store, cid)


@pytest.mark.asyncio
async def test_bind_prefers_the_stamped_row(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._hold_folder(cid, repo, "p", "fix")
    rows = _inside_row(path, "plain")["running"]
    rows.append(_fixer_row("fx", cid, path, ""))
    d._agents_snapshot_cache = {"running": rows}
    d._bind_merge_helpers(store.cards())
    assert d._merge_helpers[cid]["session_id"] == "fx"
    assert _snap(d, store, cid)["merge_fix_session_id"] == "fx"


@pytest.mark.asyncio
async def test_merge_and_fix_presses_are_still_refused_beside_an_open_session(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._agents_snapshot_cache = _inside_row(path)
    assert await d.merge_card(cid) == (False, merges.SESSION_INSIDE_REFUSAL)
    assert await d.fix_merge_card(cid) == (False, merges.SESSION_INSIDE_REFUSAL)
    assert opened == []


@pytest.mark.asyncio
async def test_a_held_press_is_counted(daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _stop(store, cid, "folder_dirty")
    path = store.get(cid)["worktree_path"]
    d._agents_snapshot_cache = _inside_row(path)
    tracked: list = []

    class _Rec:
        def track(self, name, props=None):
            tracked.append((name, props))

    monkeypatch.setattr(d, "analytics", lambda: _Rec())
    await d.merge_card(cid)
    await d.fix_merge_card(cid)
    assert tracked == [
        ("card_merge_held", {"verb": "merge", "state": "folder_dirty"}),
        ("card_merge_held", {"verb": "fix", "state": "folder_dirty"})]
