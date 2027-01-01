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
    _done_card, _git, _template_repo, daemon, repo)
from tests.test_review_merge import _lead_tab


def _main_moves(repo, file="main.txt"):
    with open(os.path.join(repo, file), "w") as handle:
        handle.write("main moved\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main moves")


@pytest.mark.asyncio
async def test_a_fixed_branch_settles_back_to_review_and_merge(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _main_moves(repo, "c.txt")   # the branch's own file: a real clash
    store.record_merge(card["id"], "conflict", merges.CONFLICT_NOTE.format(
        "main", "c.txt"))
    # Not yet: main is not in the branch and still clashes; the stop stands.
    d._consider_settled_fixes(store.cards())
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    assert [q["id"] for q in queue] == [card["id"]]
    await d._check_pending_merges(queue)
    assert store.get(card["id"])["merge_state"] == "conflict"
    # The helper (or a person) brings main into the branch and commits.
    path = store.get(card["id"])["worktree_path"]
    _git(path, "merge", "-q", "--no-edit", "main", check=False)
    with open(os.path.join(path, "c.txt"), "w") as handle:
        handle.write("card\nmain moved\n")
    _git(path, "add", "c.txt")
    _git(path, "commit", "-q", "--no-edit")
    # A Lead's tab at rest in the folder does not put the look off.
    _lead_tab(d, path, monkeypatch)
    d._merge_pending_looked = {}
    d._consider_settled_fixes(store.cards())
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    assert [q["id"] for q in queue] == [card["id"]]
    await d._check_pending_merges(queue)
    assert store.get(card["id"])["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_helper_at_work_reads_fixing_and_offers_nothing(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "conflict", "Merge needs you.")
    d._hold_folder(card["id"], repo, "p", "fix")
    out = dict(store.get(card["id"]))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    assert out["merge_offered"] is False
    assert out["review_merge_offered"] is False
    # And no settle look while it works.
    d._consider_settled_fixes(store.cards())
    assert d._merge_pending_queue == []


def _unsaved_stop(store, cid):
    store.record_merge(cid, "blocked", merges.OVERLAP_REFUSAL.format("a.txt"))


@pytest.mark.asyncio
async def test_an_unsaved_stop_settles_after_fix_though_main_moved_on(
        daemon, repo):
    """1 Dec, "Build an in-browser layout editor": Fix committed the edits on
    main and brought main into the branch, then two other cards landed on
    main and Dark Army restarted. The stop read "unsaved" for good — the
    tip rule's note was taken after the helper, and main was no longer
    inside the branch. The stop's own cause is what is read now."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    path = store.get(cid)["worktree_path"]
    _unsaved_stop(store, cid)
    item = {"id": cid, "root": repo, "branch": card["worktree_branch"],
            "kind": "fix", "state": merges.SNAPSHOT_UNSAVED}
    # Edits that meet the branch's files are still sitting on main: stands.
    branch_files = _git(path, "diff", "--name-only", "main", "HEAD").split()
    assert branch_files
    with open(os.path.join(repo, branch_files[0]), "w") as handle:
        handle.write("unsaved on main\n")
    await d._check_pending_merges([dict(item)])
    assert store.get(cid)["merge_state"] == "blocked"
    # The helper commits them on main and brings main into the branch.
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "the person's edits")
    _git(path, "merge", "-q", "-X", "theirs", "--no-edit", "main")
    # Another card lands on main; Dark Army restarts.
    _main_moves(repo)
    d._fix_stop_tips = {}
    # An unrelated unsaved file on main does not keep it stopped either.
    with open(os.path.join(repo, "notes-elsewhere.txt"), "w") as handle:
        handle.write("scratch\n")
    await d._check_pending_merges([dict(item)])
    assert store.get(cid)["merge_state"] == ""


@pytest.mark.asyncio
async def test_a_conflict_settles_once_it_merges_cleanly_though_main_moved_on(
        daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    path = store.get(cid)["worktree_path"]
    _main_moves(repo)
    store.record_merge(cid, "conflict", merges.CONFLICT_NOTE.format(
        "main", "c.txt"))
    _git(path, "merge", "-q", "--no-edit", "main")
    # Main moves on after the helper's merge: not inside, but clean.
    with open(os.path.join(repo, "later.txt"), "w") as handle:
        handle.write("later\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "another card lands")
    item = {"id": cid, "root": repo, "branch": card["worktree_branch"],
            "kind": "fix", "state": "conflict"}
    await d._check_pending_merges([dict(item)])
    assert store.get(cid)["merge_state"] == ""


@pytest.mark.asyncio
async def test_failed_checks_note_the_tip_at_the_fix_press(
        daemon, repo, monkeypatch):
    """The failed-checks baseline is the tip as Fix is pressed, so a helper
    that commits its repair before the first look still settles."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    store.record_merge(cid, "checks_failed",
                       merges.CHECKS_FAILED_NOTE.format(1, "log"))

    async def no_spawn(*_a, **_k):
        return False, "no terminal in tests", None
    monkeypatch.setattr("dark_army_daemon.dispatch.spawner",
                        lambda _launcher: no_spawn)
    await d.fix_merge_card(cid)
    before = _git(repo, "rev-parse", card["worktree_branch"]).strip()
    assert d._fix_stop_tips.get(cid) == before


@pytest.mark.asyncio
async def test_fixing_names_the_helper_so_the_line_can_jump_to_it(daemon, repo):
    """FIXING… offers the jump arrow REVIEWING… has: the card carries the
    live session working in its folder as `merge_fix_session_id`, and
    nothing — never a guess — before that session is seen there."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    store.record_merge(cid, "conflict", "Merge needs you.")
    path = store.get(cid)["worktree_path"]
    d._hold_folder(cid, repo, "p", "fix")
    d._agents_snapshot_cache = {"running": []}
    out = dict(store.get(cid))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    assert "merge_fix_session_id" not in out
    d._agents_snapshot_cache = {"running": [
        {"session_id": "elsewhere", "cwd": path},
        {"session_id": "fixer-1", "cwd": os.path.join(path, "sub"),
         "origin_by": "card-merge-fix", "origin_card": cid},
    ]}
    out = dict(store.get(cid))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    assert out["merge_fix_session_id"] == "fixer-1"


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

    def seen():
        d._agents_snapshot_cache = {"running": [
            {"session_id": "s-h", "cwd": path}] if inside["live"] else []}

    seen()
    # Spawned, not yet seen: the receipt holds the folder.
    d._bind_merge_helpers(store.cards())
    assert d._merge_hold(cid) is True
    # The helper's session appears in the folder: bound; it is what holds.
    inside["live"] = True
    seen()
    d._bind_merge_helpers(store.cards())
    assert d._merge_hold(cid) is False
    out = dict(store.get(cid))
    d._decorate_merge(out)
    assert out["merge_fix_running"] is True
    # It merges main in, commits and closes — well inside the window.
    _git(path, "merge", "-q", "--no-edit", "main")
    inside["live"] = False
    seen()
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


@pytest.mark.asyncio
async def test_queued_dependents_never_starve_the_settle_look(daemon, repo):
    """1 Dec, "Build an in-browser layout editor": three queued cards waited
    on its branch, so the dependents' containment look took the card's slot
    every minute — same queue key, same clock — and the Fix settle look
    never ran. Fix stayed on a card already fixed. Each look kind keeps its
    own slot now."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    cid = card["id"]
    _unsaved_stop(store, cid)
    branch = card["worktree_branch"]
    contained = {"id": cid, "root": repo, "branch": branch}
    # The dependents' look ran a moment ago and another is waiting its turn.
    d._merge_pending_looked = {d._pending_look_key(contained): 10**9}
    d._merge_pending_queue = [dict(contained)]
    d._consider_settled_fixes(store.cards())
    fix = [q for q in d._merge_pending_queue if q.get("kind") == "fix"]
    assert [q["id"] for q in fix] == [cid]
    # And the look itself stamps only its own slot.
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    await d._check_pending_merges(queue)
    assert store.get(cid)["merge_state"] == ""
    assert set(d._merge_pending_looked) == {
        d._pending_look_key(contained), d._pending_look_key(fix[0])}


def test_every_look_kind_has_its_own_slot(daemon):
    d, _store = daemon
    keys = {d._pending_look_key({"id": "c1"}),
            d._pending_look_key({"id": "c1", "kind": "fix"}),
            d._pending_look_key({"id": "c1", "kind": "something-new"})}
    assert len(keys) == 3
