"""A stopped merge's journey after Fix: FIXING… while a helper works, then
back to Review & merge once the main line is in the card's branch.

`test_merge_card.py`'s seams: a real `BoardStore` and a real git repository.
A conflict is recorded by hand (`record_merge`), `main` moves on, and the
card's branch either has or has not taken it in.
"""

import os

import pytest

from dark_army_daemon import merges
from tests.test_merge_card import (  # noqa: F401 — fixtures
    _done_card, _git, daemon, repo)


def _main_moves(repo):
    with open(os.path.join(repo, "main.txt"), "w") as handle:
        handle.write("main moved\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main moves")


@pytest.mark.asyncio
async def test_a_fixed_branch_settles_back_to_review_and_merge(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _main_moves(repo)
    store.record_merge(card["id"], "conflict", merges.CONFLICT_NOTE.format(
        "main", "c.txt"))
    # Not yet: main is not in the branch, the stop stands.
    d._consider_settled_fixes(store.cards())
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    assert [q["id"] for q in queue] == [card["id"]]
    await d._check_pending_merges(queue)
    assert store.get(card["id"])["merge_state"] == "conflict"
    # The helper (or a person) brings main into the branch and commits.
    path = store.get(card["id"])["worktree_path"]
    _git(path, "merge", "-q", "--no-edit", "main")
    d._merge_pending_looked = {}
    d._consider_settled_fixes(store.cards())
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    await d._check_pending_merges(queue)
    assert store.get(card["id"])["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_helper_at_work_reads_fixing_and_offers_nothing(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "conflict", "Merge needs you.")
    monkeypatch.setattr(d, "_merge_hold", lambda cid: cid == card["id"])
    out = dict(store.get(card["id"]))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    assert out["merge_offered"] is False
    assert out["review_merge_offered"] is False
    # And no settle look while it works.
    d._consider_settled_fixes(store.cards())
    assert d._merge_pending_queue == []


@pytest.mark.asyncio
async def test_a_helper_done_inside_the_bind_window_settles_at_once(
        daemon, repo, monkeypatch):
    """The 30 Nov stall: a Fix helper merged main in, finished and closed
    34 seconds after it started, yet the card read "An assistant is
    working on it", hid FIX and skipped the settle look until its two-minute
    spawn receipt ran out. Once the helper's session has been seen in the
    folder the receipt lets go, so its end settles the card straight away."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _main_moves(repo)
    store.record_merge(cid, "conflict", merges.CONFLICT_NOTE.format(
        "main", "c.txt"))
    d._hold_folder(cid, repo, "p", "fix")
    path = store.get(cid)["worktree_path"]
    inside = {"live": False}
    monkeypatch.setattr(d, "_session_inside",
                        lambda p: inside["live"] and p == path)
    # Spawned, not yet seen: the receipt holds the folder.
    d._bind_merge_helpers(store.cards())
    assert d._merge_hold(cid) is True
    # The helper's session appears in the folder: bound; it is what holds.
    inside["live"] = True
    d._bind_merge_helpers(store.cards())
    assert d._merge_hold(cid) is False
    out = dict(store.get(cid))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    # It merges main in, commits and closes — well inside the window.
    _git(path, "merge", "-q", "--no-edit", "main")
    inside["live"] = False
    out = dict(store.get(cid))
    d._decorate_merge(out)
    assert "merge_fix_running" not in out
    d._bind_merge_helpers(store.cards())
    d._consider_settled_fixes(store.cards())
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    assert [q["id"] for q in queue] == [cid]
    await d._check_pending_merges(queue)
    assert store.get(cid)["merge_state"] == ""


def test_an_unseen_helper_still_holds_for_the_bind_window(daemon):
    d, _store = daemon
    d._hold_folder("c1", "/r", "p", "fix")
    assert d._merge_hold("c1") is True
    d._merge_helpers = {"c1": {**d._merge_helpers["c1"], "since": 0.0}}
    assert d._merge_hold("c1") is False


@pytest.mark.asyncio
async def test_failed_checks_stay_stopped_until_the_branch_moves(daemon, repo):
    """Failed checks leave the branch as it was, so main is often inside it
    already; that alone must not clear the stop. A new commit does."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "checks_failed", "the checks failed")

    async def look():
        d._merge_pending_looked = {}
        d._consider_settled_fixes(store.cards())
        queue, d._merge_pending_queue = d._merge_pending_queue, []
        await d._check_pending_merges(queue)

    await look()
    await look()
    assert store.get(card["id"])["merge_state"] == "checks_failed"
    path = store.get(card["id"])["worktree_path"]
    with open(os.path.join(path, "fix.txt"), "w") as handle:
        handle.write("fixed\n")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "fix the checks")
    await look()
    assert store.get(card["id"])["merge_state"] == ""
