"""Fix on a merge stopped by edits nobody committed.

Two stops, one press (`plans/2026-12-05-fix-button-on-unsaved-merge-stop.md`):

- the main checkout's unsaved edits clash with the merge (`OVERLAP_REFUSAL`,
  read as `unsaved`) — pinned here with the exact words of the 1 Dec 2026
  model-trains report, which predates the Fix that answers it;
- the card's own folder holds work its assistant never committed
  (`DIRTY_FOLDER_REFUSAL`, read as `folder_dirty`): Fix has the card's
  assistant commit it on the card's branch, and — when the main checkout
  clashes as well — handle that too, in one press.

`test_merge_card.py`'s seams: a real `BoardStore` on a temp file, a real git
repository under `tmp_path`, `dispatch.spawn_local` stubbed by `_stub_spawn`
to record where the helper would open and what it was told.
"""

import os

import pytest

from dark_army_daemon import dispatch, merges, work_record
from tests.test_merge_card import (  # noqa: F401 — fixtures
    NEW, _carry, _check_script, _done_card, _git, _merge, _rev, _stub_spawn,
    _trust, _write, _template_repo, daemon, repo)

#: The stop the person saw on card 71e6a619, byte for byte.
REPORTED = ("The merge would change files you have not saved in the main "
            "checkout: docs/context.md, src/app.ts. Commit or stash them, "
            "then press MERGE again. Nothing was changed.")


def _snap(d, card):
    return d._decorate_card_for_snapshot(d._trim_card_for_snapshot(card), {})


def _stray(card, name="stray.txt", text="left behind\n"):
    with open(os.path.join(card["worktree_path"], name), "w") as handle:
        handle.write(text)


# --- the reported stop -----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_reported_stop_offers_fix_with_its_folder_kept(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    note = merges.OVERLAP_REFUSAL.format(
        merges.listed(["docs/context.md", "src/app.ts"]))
    assert note == REPORTED
    store.record_merge(card["id"], "blocked", note)
    got = store.get(card["id"])
    assert got["merge_note"] == REPORTED
    # The folder is kept — the report's screen showed the kept-folder note.
    assert os.path.isdir(got["worktree_path"])
    snap = _snap(d, got)
    assert snap["merge_state"] == merges.SNAPSHOT_UNSAVED
    assert snap["merge_line"] == REPORTED + merges.PRESS_FIX_UNSAVED_SUFFIX
    assert snap["merge_offered"] is True
    assert "merge_fix_running" not in snap
    assert d._worktree_note(got) == ""


# --- uncommitted work in the card's folder -------------------------------------


@pytest.mark.asyncio
async def test_an_uncommitted_file_in_the_folder_reads_folder_dirty_and_offers_fix(
        daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _stray(card)
    old = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    # Stored as before, so an older build reads it unchanged.
    assert (got["merge_state"], got["merge_note"]) \
        == ("blocked", merges.DIRTY_FOLDER_REFUSAL)
    assert _rev(repo) == old
    snap = _snap(d, got)
    assert snap["merge_state"] == merges.SNAPSHOT_FOLDER_DIRTY
    assert snap["merge_line"] \
        == merges.DIRTY_FOLDER_REFUSAL + merges.PRESS_FIX_FOLDER_SUFFIX
    assert snap["merge_offered"] is True
    assert "merge_fix_running" not in snap
    assert d._worktree_note(got) == ""
    assert merges.SNAPSHOT_FOLDER_DIRTY not in merges.STATES
    assert merges.SNAPSHOT_FOLDER_DIRTY in merges.FIXABLE_STATES


@pytest.mark.asyncio
async def test_the_folder_fix_opens_in_the_folder_with_folder_orders(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    manifest = _carry(d, monkeypatch, repo, path)
    _stray(card)
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_note"] == merges.DIRTY_FOLDER_REFUSAL

    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    assert len(opened) == 1
    assert opened[0]["kw"]["cwd"] == path
    assert opened[0]["kw"]["stamp"].startswith("card-merge-fix|")
    prompt = opened[0]["argv"][-1]
    assert prompt.startswith(dispatch.MERGE_FIX_FOLDER_PREAMBLE.strip())
    assert "Card branch: " + card["worktree_branch"] in prompt
    assert "Folder: " + path in prompt
    for words in ("never `git add -A`", "Never delete, stash",
                  "`git reset --hard`", "never touch the main checkout",
                  "never merge into main", "never push",
                  "## Merge ready", "## Merge needs you"):
        assert words in prompt, words
    assert "Main checkout:" not in prompt
    assert dispatch.prompt_refusal("claude", prompt) is None
    # Nothing clashes on main, so the carry stays as Start left it: the
    # helper merges nothing, and git status cannot see a carried copy.
    assert os.path.exists(manifest)
    assert _git(path, "ls-files", "-t", "--", NEW).split()[:1] == ["S"]
    snap = _snap(d, store.get(card["id"]))
    assert snap["merge_fix_running"] is True
    assert snap["merge_line"].endswith(merges.HELPER_AT_WORK_SUFFIX)


@pytest.mark.asyncio
async def test_a_folder_fix_with_a_clash_on_main_carries_both_orders(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    _stray(card)
    # The person's own unsaved edit, on main, to a file the branch changes.
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("unsaved\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    # The folder is read first, so the stop is the folder's.
    assert store.get(card["id"])["merge_note"] == merges.DIRTY_FOLDER_REFUSAL

    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    prompt = opened[0]["argv"][-1]
    assert prompt.startswith(dispatch.MERGE_FIX_FOLDER_PREAMBLE.strip())
    assert "Main checkout: " + repo in prompt
    assert "Files that clash on main: a.txt" in prompt
    folder = prompt.index("(0) In this folder")
    main = prompt.index("(1) In the main checkout")
    assert folder < main
    assert prompt.rstrip().endswith(dispatch._merge_fix_unsaved_orders(
        branch=card["worktree_branch"], trunk="main", main_checkout=repo))
    assert "never touch the main checkout" not in prompt
    assert dispatch.prompt_refusal("claude", prompt) is None
    # The person's edit is still theirs: Dark Army touched nothing on main.
    assert open(os.path.join(repo, "a.txt")).read() == "unsaved\n"


@pytest.mark.asyncio
async def test_a_folder_stop_settles_once_the_folder_is_clean(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _stray(card)
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_note"] == merges.DIRTY_FOLDER_REFUSAL

    # No helper at work, and the leftover still uncommitted: the stop stands.
    d._merge_helpers = {}
    d._merge_pending_looked = {}
    d._merge_pending_queue = []
    d._consider_settled_fixes([store.get(card["id"])])
    queue, d._merge_pending_queue = d._merge_pending_queue, []
    assert [(q["state"], q["path"]) for q in queue] \
        == [(merges.SNAPSHOT_FOLDER_DIRTY, path)]
    await d._check_pending_merges(queue)
    got = store.get(card["id"])
    assert (got["merge_state"], got["merge_note"]) \
        == ("blocked", merges.DIRTY_FOLDER_REFUSAL)

    # What the helper's orders say: commit the card's own leftover on the
    # card's branch, in its folder.
    _git(path, "add", "stray.txt")
    _git(path, "commit", "-q", "-m", "the card's leftover work")
    d._merge_pending_looked = {}
    d._consider_settled_fixes([store.get(card["id"])])
    assert [q["state"] for q in d._merge_pending_queue] \
        == [merges.SNAPSHOT_FOLDER_DIRTY]
    await d._check_pending_merges(d._merge_pending_queue)
    got = store.get(card["id"])
    assert got["merge_state"] == ""
    snap = _snap(d, got)
    assert snap["merge_offered"] is True
    assert snap.get("merge_state", "") == ""

    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    assert _snap(d, store.get(card["id"]))["merge_state"] == "merged"
    assert open(os.path.join(repo, "stray.txt")).read() == "left behind\n"


@pytest.mark.asyncio
async def test_a_folder_stop_never_settles_while_a_helper_holds_it(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _stray(card)
    ok, _ = await _merge(d, card["id"])
    assert ok
    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    # The helper committed already, but still holds the folder.
    _git(path, "add", "stray.txt")
    _git(path, "commit", "-q", "-m", "leftover")
    d._merge_pending_looked = {}
    d._merge_pending_queue = []
    d._consider_settled_fixes([store.get(card["id"])])
    assert d._merge_pending_queue == []
    got = store.get(card["id"])
    assert got["merge_note"] == merges.DIRTY_FOLDER_REFUSAL
    snap = _snap(d, got)
    assert snap["merge_fix_running"] is True
    assert snap["merge_state"] == merges.SNAPSHOT_FOLDER_DIRTY


@pytest.mark.asyncio
async def test_an_edited_carried_copy_is_its_own_stop_with_no_fix(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    _carry(d, monkeypatch, repo, path)
    _write(path, NEW, "edited by the agent\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert (got["merge_state"], got["merge_note"]) \
        == ("blocked", merges.CARRIED_COPY_EDITED_REFUSAL)
    assert merges.fix_state(got["merge_state"], got["merge_note"]) == "blocked"
    snap = _snap(d, got)
    assert snap["merge_state"] == "blocked"
    assert snap["merge_line"] == merges.CARRIED_COPY_EDITED_REFUSAL
    ok, detail = await d.fix_merge_card(card["id"])
    assert (ok, detail) == (False, merges.FIX_NOT_NEEDED_REFUSAL)
    assert opened == []
    # Exact equality only: no other wording reads as the fixable stop.
    assert merges.folder_dirty_stop(merges.DIRTY_FOLDER_REFUSAL)
    assert not merges.folder_dirty_stop(merges.DIRTY_FOLDER_REFUSAL + " ")
    assert not merges.folder_dirty_stop(merges.CARRIED_COPY_EDITED_REFUSAL)
    assert merges.fix_state("conflict", merges.DIRTY_FOLDER_REFUSAL) \
        == "conflict"


# --- the other prompts, byte for byte ------------------------------------------------

_CARD = {"title": "horn", "id": "c1"}
_HEAD = ("Card title: horn\nCard branch: card/x\nFolder: /w\nMain line: main\n")
_PLAIN_ORDERS = (
    "Orders: in this folder run `git merge main` into the card branch. "
    "Resolve every conflict, `git add` the files and commit with a real "
    "message. If the checks failed, run the project's check script "
    "(.dark-army/merge-check.sh in the main checkout) if there is one and "
    "repair the branch until it passes. Commit on the card branch (card/x) "
    "only. Never switch to main, never `git reset --hard`, never touch the "
    "main checkout, never merge into main, never push, tag, install, release "
    "or delete a branch. Use no bob-tldr or bob-actions blocks. End your last "
    "message with the heading `## Merge ready` when the branch is ready for "
    "the person to press MERGE again, or `## Merge needs you` with what is "
    "left.")
_UNSAVED_ORDERS = (
    "Orders, in this order. (1) In the main checkout (/proj): run "
    "`git -C /proj status`. Stop with `## Merge needs you` and commit nothing "
    "if it is not on main, is in the middle of a merge or a rebase, or the "
    "files keep changing while you look (another assistant is still editing "
    "them). Otherwise `git -C /proj add` the files Dark Army's note names, "
    "plus any other edited file that plainly belongs to the same piece of "
    "work — never `git add -A` or `git add .`, and leave unrelated and "
    "untracked files alone — and `git -C /proj commit` with a real message "
    "describing those edits. (2) In this folder: run `git merge main` into "
    "the card branch, resolve every conflict keeping both the person's edit "
    "and the card's change, `git add` the files and commit with a real "
    "message. Commit on the card branch (card/x) here, and on main only the "
    "one commit of step 1. Never stash, never `git reset --hard`, never "
    "`git checkout` or restore a file in the main checkout, never merge into "
    "main, never push, tag, install, release or delete a branch. Use no "
    "bob-tldr or bob-actions blocks. End your last message with the heading "
    "`## Merge ready` when the branch is ready for the person to press MERGE "
    "again, or `## Merge needs you` with what is left.")


def test_the_other_fix_prompts_are_unchanged():
    plain = dispatch.MERGE_FIX_PREAMBLE
    assert dispatch.merge_fix_prompt(
        _CARD, branch="card/x", worktree="/w", trunk="main", state="conflict",
        detail="Merge needs you: x.") == (
        plain + _HEAD + "What happened: merging the main line into this "
        "branch stopped on conflicts.\nDark Army's note: Merge needs you: "
        "x.\n\n" + _PLAIN_ORDERS)
    assert dispatch.merge_fix_prompt(
        _CARD, branch="card/x", worktree="/w", trunk="main",
        state="checks_failed", detail="Merge needs you: checks.",
        log="/l.log") == (
        plain + _HEAD + "What happened: the project's merge checks failed.\n"
        "The checks' log: /l.log\nDark Army's note: Merge needs you: "
        "checks.\n\n" + _PLAIN_ORDERS)
    assert dispatch.merge_fix_prompt(
        _CARD, branch="card/x", worktree="/w", trunk="main", state="unsaved",
        detail="The note.", main_checkout="/proj") == (
        dispatch.MERGE_FIX_UNSAVED_PREAMBLE + _HEAD
        + "Main checkout: /proj\nWhat happened: the merge would change files "
        "that have edits nobody committed in the main checkout, and those "
        "edits do not sit cleanly on top of the merge.\nDark Army's note: "
        "The note.\n\n" + _UNSAVED_ORDERS)
    # `unsaved_files` reaches the folder prompt alone.
    assert dispatch.merge_fix_prompt(
        _CARD, branch="card/x", worktree="/w", trunk="main", state="unsaved",
        detail="The note.", main_checkout="/proj",
        unsaved_files=["a.txt"]) == dispatch.merge_fix_prompt(
        _CARD, branch="card/x", worktree="/w", trunk="main", state="unsaved",
        detail="The note.", main_checkout="/proj")


# --- the clash look ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unsaved_settled_reads_the_clash_helper(daemon, repo, tmp_path):
    d, store = daemon
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    branch = card["worktree_branch"]
    assert d._unsaved_clash_sync(repo, branch) == []
    assert d._unsaved_settled_sync(repo, branch) is True
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("unsaved\n")
    with open(os.path.join(repo, "b.txt"), "w") as handle:
        handle.write("not the branch's file\n")
    assert d._unsaved_clash_sync(repo, branch) == ["a.txt"]
    assert d._unsaved_settled_sync(repo, branch) is False
    # An unreadable answer keeps the stop: no checkout, no branch.
    elsewhere = tmp_path / "not-a-repo"
    elsewhere.mkdir()
    assert d._unsaved_clash_sync(str(elsewhere), branch) is None
    assert d._unsaved_settled_sync(str(elsewhere), branch) is False
    assert d._unsaved_clash_sync(repo, "") is None
    assert d._unsaved_settled_sync(repo, "") is False


# --- the audit's repairs (dispatch 2) ------------------------------------------------


def _detach(path):
    _git(path, "checkout", "-q", "--detach", "HEAD")


@pytest.mark.asyncio
async def test_a_dirty_detached_folder_reads_detached_and_offers_no_fix(
        daemon, repo, monkeypatch):
    """A Fix helper in a detached folder would commit on a bare commit the
    next MERGE never reads, so a dirty detached folder is never the fixable
    dirty-folder stop."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _detach(path)
    _stray(card)
    old = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert (got["merge_state"], got["merge_note"]) \
        == ("blocked", merges.DETACHED_NOTE.format(path))
    assert _rev(repo) == old
    snap = _snap(d, got)
    assert snap["merge_state"] == "blocked"
    ok, detail = await d.fix_merge_card(card["id"])
    assert (ok, detail) == (False, merges.FIX_NOT_NEEDED_REFUSAL)
    assert opened == []


@pytest.mark.asyncio
async def test_a_fix_on_a_stored_folder_stop_with_a_detached_folder_starts_nothing(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    # Stored by an earlier build, or the folder detached after the stop.
    store.record_merge(card["id"], "blocked", merges.DIRTY_FOLDER_REFUSAL)
    _detach(path)
    _stray(card)
    ok, detail = await d.fix_merge_card(card["id"])
    assert (ok, detail) \
        == (False, merges.FOLDER_OFF_BRANCH_REFUSAL.format(path))
    assert opened == []
    # The hold is let go, so the card is not left reading FIXING….
    assert not d._merge_hold(card["id"])
    assert "merge_fix_running" not in _snap(d, store.get(card["id"]))


@pytest.mark.asyncio
async def test_a_failed_status_read_is_a_git_failure_not_a_fixable_stop(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    real = d._run_git

    async def failing_status(argv, root, **kw):
        if "status" in argv and root == path:
            return False, b"", "git failed"
        return await real(argv, root, **kw)

    monkeypatch.setattr(d, "_run_git", failing_status)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    note = merges.GIT_FAILED_REFUSAL.format(work_record.GIT_FAILED_REASON)
    assert (got["merge_state"], got["merge_note"]) == ("blocked", note)
    assert merges.fix_state(got["merge_state"], got["merge_note"]) == "blocked"


@pytest.mark.asyncio
async def test_a_failed_status_read_after_the_checks_is_not_a_fixable_stop(
        daemon, repo, tmp_path, monkeypatch):
    # The read after the project's checks keeps the same rule as the one
    # before the merge: git that cannot answer is never `folder_dirty`.
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, "exit 0\n")
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    real = d._run_git
    reads = []

    async def second_status_fails(argv, root, **kw):
        if "status" in argv and root == path:
            reads.append(argv)
            if len(reads) == 2:
                return False, b"", "git failed"
        return await real(argv, root, **kw)

    monkeypatch.setattr(d, "_run_git", second_status_fails)
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert len(reads) >= 2
    got = store.get(card["id"])
    note = merges.GIT_FAILED_REFUSAL.format(work_record.GIT_FAILED_REASON)
    assert (got["merge_state"], got["merge_note"]) == ("blocked", note)
    assert merges.fix_state(got["merge_state"], got["merge_note"]) == "blocked"


@pytest.mark.asyncio
async def test_leftovers_from_the_checks_read_folder_dirty_on_the_branch(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, 'echo built > "$DARK_ARMY_WORKTREE/build.out"\n')
    card = await _done_card(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert (got["merge_state"], got["merge_note"]) == (
        "blocked", merges.DIRTY_FOLDER_REFUSAL)
    # Put back on the card's branch, so Fix commits where MERGE looks.
    assert await d._folder_on_branch(got["worktree_path"],
                                     got["worktree_branch"])
    assert _snap(d, got)["merge_state"] == merges.SNAPSHOT_FOLDER_DIRTY


def test_the_folder_offer_says_a_main_clash_is_committed_too():
    words = merges.PRESS_FIX_FOLDER_SUFFIX
    assert "card's branch" in words
    assert "unsaved edits on main" in words and "commits those on main" in words
