"""A prerequisite that left the board with its work unmerged holds Start.

`daemon_board._stray_dependency_refusal_sync` over a real `BoardStore` and a
real git repository: a card whose `blocked_by` names a card that is gone, or
whose plan's `Depends on:` names a title no card carries, is refused while a
`card/<id8>-<slug>` branch for that prerequisite is not part of main (the
model-trains lane card of 30 Nov 2026, started on a tree without the street
it waited on). A merged branch refuses nothing; a plan title with no card
and no branch refuses (the back-gate card of 4 Dec 2026).
"""

from __future__ import annotations

import os
import subprocess
import time

import pytest

from dark_army_daemon import daemon_board, merges
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon

GONE_TITLE = "Run the station street on to the board edge"
GONE_BRANCH = "card/d486aed7-run-the-station-street-on-to-the-board-e"


@pytest.fixture
def daemon(tmp_path):
    d = BobDaemon(sessions_path=tmp_path / "sessions.json")
    store = BoardStore(tmp_path / "board.db")
    store.connect()
    d._board = store
    try:
        yield d, store
    finally:
        store.close()


def _git(root, *args) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=merges.merge_env())
    assert done.returncode == 0, done.stderr
    return done.stdout.decode()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("one\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return os.path.realpath(root)


def _branch_with_work(root, name):
    _git(root, "checkout", "-q", "-b", name)
    with open(os.path.join(root, "street.txt"), "w") as handle:
        handle.write("north leg\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "north leg")
    _git(root, "checkout", "-q", "main")


def _plan(tmp_path, depends_on):
    path = tmp_path / "plan.md"
    path.write_text("# Lane\n\n- **Date:** 2026-11-29\n"
                    f"- **Depends on:** {depends_on}\n\n## What this does\n\nA lane.\n")
    return str(path)


def _card(store, root, **kw):
    fields = {"title": "Add a lane", "project": "proj", "root": root,
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    time.sleep(0.002)
    return card


def _refusal(d, store, card, plan_path=""):
    # `plan_path` is the store's single-writer `attach_plan` column; the
    # check only reads it, so the row is handed over with it set.
    by_id = {c["id"]: c for c in store.cards()}
    row = dict(store.get(card["id"]))
    if plan_path:
        row["plan_path"] = plan_path
    return d._stray_dependency_refusal_sync(row, by_id)


def test_a_plan_title_with_no_card_and_an_unmerged_branch_refuses(
        daemon, repo, tmp_path):
    d, store = daemon
    _branch_with_work(repo, GONE_BRANCH)
    card = _card(store, repo)
    refusal = _refusal(d, store, card, _plan(tmp_path, GONE_TITLE))
    assert refusal == daemon_board.STRAY_DEPENDENCY_REFUSAL.format(
        title=GONE_TITLE, branch=GONE_BRANCH)


def test_a_merged_branch_refuses_nothing(daemon, repo, tmp_path):
    d, store = daemon
    _branch_with_work(repo, GONE_BRANCH)
    _git(repo, "merge", "-q", "--no-edit", GONE_BRANCH)
    card = _card(store, repo)
    assert _refusal(d, store, card, _plan(tmp_path, GONE_TITLE)) == ""


def test_a_fast_forwarded_branch_refuses_nothing(daemon, repo, tmp_path):
    # Contained like a never-worked branch, but it moved: its reflog has the
    # commit, so it reads as landed.
    d, store = daemon
    _branch_with_work(repo, GONE_BRANCH)
    _git(repo, "merge", "-q", "--ff-only", GONE_BRANCH)
    card = _card(store, repo)
    assert _refusal(d, store, card, _plan(tmp_path, GONE_TITLE)) == ""


def test_a_branch_cut_but_never_worked_on_refuses(daemon, repo, tmp_path):
    # The model-trains fence card of 1 Dec 2026: the fields card's branch sat
    # untouched on an old main commit, contained only because it never moved.
    d, store = daemon
    _git(repo, "branch", GONE_BRANCH, "main")
    with open(os.path.join(repo, "b.txt"), "w") as handle:
        handle.write("later\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main moves on")
    card = _card(store, repo)
    refusal = _refusal(d, store, card, _plan(tmp_path, GONE_TITLE))
    assert refusal == daemon_board.UNDONE_DEPENDENCY_REFUSAL.format(
        title=GONE_TITLE, branch=GONE_BRANCH)


def test_a_linked_id_whose_never_worked_branch_remains_refuses(daemon, repo):
    d, store = daemon
    gone = _card(store, repo, title=GONE_TITLE)
    _git(repo, "branch", f"card/{gone['id'][:8]}-run-the-station", "main")
    card = _card(store, repo, blocked_by=gone["id"])
    store.delete(gone["id"])
    refusal = _refusal(d, store, card)
    assert refusal.startswith("Not started")
    assert "never done" in refusal


def test_a_plan_title_with_no_card_and_no_branch_refuses(daemon, repo, tmp_path):
    # Nothing shows the prerequisite's work was ever done: its card is gone
    # (or was never filed) and no branch of its own landed.
    d, store = daemon
    card = _card(store, repo)
    refusal = _refusal(d, store, card, _plan(tmp_path, GONE_TITLE))
    assert refusal == daemon_board.MISSING_DEPENDENCY_REFUSAL.format(
        title=GONE_TITLE)


def test_one_title_on_the_board_by_its_plan_heading_and_one_missing_refuses(
        daemon, repo, tmp_path):
    # The model-trains back-gate card of 4 Dec 2026: the fence prerequisite
    # is on the board under another title (its plan heading matches), the
    # gate-gap prerequisite was deleted unbuilt with a branch named after its
    # card title, not its plan heading. The second must still hold Start.
    d, store = daemon
    fence_plan = tmp_path / "fence.md"
    fence_plan.write_text("# Garden fences along the back street\n")
    fence = _card(store, repo, title="Add garden fences")
    with store._conn:  # `plan_path` is attach_plan's column; set it plainly
        store._conn.execute("UPDATE cards SET plan_path = ? WHERE id = ?",
                            (str(fence_plan), fence["id"]))
    _git(repo, "branch", "card/0216690e-add-a-gate-and-garden-path", "main")
    card = _card(store, repo)
    plan = _plan(tmp_path, "Garden fences along the back street | "
                           "A gate gap and a garden path")
    refusal = _refusal(d, store, card, plan)
    assert refusal == daemon_board.MISSING_DEPENDENCY_REFUSAL.format(
        title="A gate gap and a garden path")
    # Linking the matched part by hand does not hide the missing part.
    store.update(card["id"], {"blocked_by": fence["id"]})
    assert _refusal(d, store, card, plan) == refusal


def test_a_linked_prerequisite_cleared_from_done_accounts_for_its_title(
        daemon, repo, tmp_path):
    # Linked when it was on the board, finished, then cleared: its gone id
    # stands for the header title that no longer matches, and no branch of
    # its own is left to judge, so Start is not refused.
    d, store = daemon
    gone = _card(store, repo, title=GONE_TITLE, column_name="done")
    card = _card(store, repo, blocked_by=gone["id"])
    store.delete(gone["id"])
    assert _refusal(d, store, card, _plan(tmp_path, GONE_TITLE)) == ""


def test_a_start_links_the_matched_part_of_the_header(daemon, repo, tmp_path):
    d, store = daemon
    dep = _card(store, repo, title="Lay the north stretch")
    card = _card(store, repo)
    row = dict(store.get(card["id"]))
    row["plan_path"] = _plan(tmp_path, "Lay the north stretch | " + GONE_TITLE)
    assert d._plan_dependency_ids_sync(row) == [dep["id"]]
    # The tool's all-or-nothing reading is unchanged.
    ids, refusal = d._resolve_dependency_refs(
        ["Lay the north stretch", GONE_TITLE], repo, card["id"])
    assert ids == [] and GONE_TITLE in refusal


def test_a_plan_title_still_on_the_board_is_the_queue_gates_business(
        daemon, repo, tmp_path):
    d, store = daemon
    _branch_with_work(repo, GONE_BRANCH)
    _card(store, repo, title=GONE_TITLE)
    card = _card(store, repo)
    assert _refusal(d, store, card, _plan(tmp_path, GONE_TITLE)) == ""


def test_a_plan_prerequisite_left_out_of_a_set_list_refuses_until_done(
        daemon, repo, tmp_path):
    # The model-trains gate-gap card, re-filed 19 Dec 2026: three dependents
    # were already linked to the fences card alone, and the prelude seeds an
    # empty list only, so the re-filed prerequisite never joined them.
    d, store = daemon
    fence = _card(store, repo, title="Add garden fences")
    gate = _card(store, repo, title="A gate gap and a garden path")
    card = _card(store, repo, blocked_by=fence["id"])
    plan = _plan(tmp_path, "Add garden fences | A gate gap and a garden path")
    assert _refusal(d, store, card, plan) == (
        daemon_board.UNLINKED_DEPENDENCY_REFUSAL.format(
            title="A gate gap and a garden path"))
    store.update(gate["id"], {"column_name": "done"})
    assert _refusal(d, store, card, plan) == ""


def test_a_linked_id_whose_card_is_gone_is_found_by_its_branch(daemon, repo):
    d, store = daemon
    gone = _card(store, repo, title=GONE_TITLE, column_name="done")
    _branch_with_work(repo, f"card/{gone['id'][:8]}-whatever-it-was-called")
    card = _card(store, repo, blocked_by=gone["id"])
    store.delete(gone["id"])
    refusal = _refusal(d, store, card)
    assert refusal.startswith("Not started")
    assert gone["id"][:8] in refusal


def test_a_linked_card_still_present_refuses_nothing(daemon, repo):
    d, store = daemon
    dep = _card(store, repo, title=GONE_TITLE, column_name="done")
    _branch_with_work(repo, f"card/{dep['id'][:8]}-run-the-station")
    card = _card(store, repo, blocked_by=dep["id"])
    assert _refusal(d, store, card) == ""


def test_a_branch_only_fast_forwarded_to_main_still_reads_never_done(
        daemon, repo, tmp_path):
    # The model-trains farm-track card of 5 Dec 2026: the gates card's branch
    # was cut, then synced onto main by a fast-forward and never committed
    # to. Two reflog entries, no work — it must not read as landed.
    d, store = daemon
    _git(repo, "branch", GONE_BRANCH, "main")
    with open(os.path.join(repo, "b.txt"), "w") as handle:
        handle.write("later\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "main moves on")
    _git(repo, "checkout", "-q", GONE_BRANCH)
    _git(repo, "merge", "-q", "--ff-only", "main")
    _git(repo, "checkout", "-q", "main")
    assert len(_git(repo, "reflog", "show", f"refs/heads/{GONE_BRANCH}",
                    "--").splitlines()) == 2
    card = _card(store, repo)
    refusal = _refusal(d, store, card, _plan(tmp_path, GONE_TITLE))
    assert refusal == daemon_board.UNDONE_DEPENDENCY_REFUSAL.format(
        title=GONE_TITLE, branch=GONE_BRANCH)


@pytest.mark.parametrize("subject, not_work", [
    ("branch: Created from main", True),
    ("merge main: Fast-forward", True),
    ("pull: Fast-forward", True),
    ("commit: north leg", False),
    ("commit (initial): first", False),
    ("merge main: Merge made by the 'ort' strategy.", False),
    ("rebase (finish): refs/heads/x onto abc", False),
    ("reset: moving to HEAD~1", False),
    ("something new", False),
])
def test_which_reflog_entries_are_not_work(subject, not_work):
    assert daemon_board._reflog_entry_is_not_work(subject) is not_work
