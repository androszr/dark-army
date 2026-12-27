"""Review and merge on a Done card, through the daemon: conflicts and Fix, the
check script, the presses and the busy rungs, a release while merging, a card
dragged out during the checks and the branch backfill.

Split out of `test_merge_card.py` so the two run side by side; built on its
seams (a real `BoardStore` on a temp file, a real git repository under
`tmp_path`, `dispatch.spawn_local` stubbed), whose helpers and fixtures stay
there and are imported here.
"""

from __future__ import annotations

import asyncio
import os
import time

import pytest

from dark_army_daemon import dispatch, merges, worktrees
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    _check_script, _done_card, _git, _git_calls, _id8, _inside_row, _make,
    _merge, _rev, _settle, _settle_checks, _stub_spawn, _trust, _template_repo, daemon, repo)


# --- conflict, Fix and the third press ----------------------------------------------


@pytest.mark.asyncio
async def test_conflict_offers_fix_in_the_card_folder(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n",
                            tool="codex")
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("main edit\n")
    _git(repo, "commit", "-q", "-am", "main edit")
    old_main = _rev(repo)
    root_status = _git(repo, "status", "--porcelain")

    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "conflict"
    assert "a.txt" in got["merge_note"] and "main" in got["merge_note"]
    path = got["worktree_path"]
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() \
        == card["worktree_branch"]
    assert _git(path, "status", "--porcelain") == ""
    assert _rev(repo) == old_main
    assert _git(repo, "status", "--porcelain") == root_status
    # The card's line names the next step.
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(got), {})
    assert snap["merge_state"] == "conflict"
    assert snap["merge_line"].endswith(merges.PRESS_AGAIN_SUFFIX)
    assert "merge_note" not in snap and "review_tip" not in snap
    assert "worktree_note" not in snap

    # Fix: one spawn, in the card's folder, the card's own tool.
    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    assert len(opened) == 1
    spawn = opened[0]
    assert spawn["kw"]["cwd"] == path
    assert os.sep + ".worktrees" + os.sep in path
    assert spawn["kw"]["stamp"].startswith("card-merge-fix|")
    assert spawn["argv"][0] == "/bin/codex" and "--" in spawn["argv"]
    prompt = spawn["argv"][-1]
    assert prompt.startswith(dispatch.MERGE_FIX_PREAMBLE.strip())
    for needle in (card["worktree_branch"], path, "main", "a.txt"):
        assert needle in prompt
    assert spawn["name"].startswith("fix: ")
    # An assistant at work in the folder: the line says so.
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["merge_line"].endswith(merges.HELPER_AT_WORK_SUFFIX)
    # MERGE is refused while it is there.
    ok, detail = await d.merge_card(card["id"])
    assert (ok, detail) == (False, merges.SESSION_INSIDE_REFUSAL)
    # A second Fix press hits the helper ladder, not a second spawn.
    ok, detail = await d.fix_merge_card(card["id"])
    assert not ok and len(opened) == 1

    # The helper's work: bring main into the branch, resolve, commit.
    _git(path, "merge", "main", check=False)
    with open(os.path.join(path, "a.txt"), "w") as handle:
        handle.write("resolved\n")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-q", "-m", "resolve")
    d._merge_helpers = {}
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["merge_line"].endswith(merges.PRESS_AGAIN_SUFFIX)
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    parents = _git(repo, "rev-list", "--parents", "-1", "main").split()[1:]
    assert parents[0] == old_main
    assert open(os.path.join(repo, "a.txt")).read() == "resolved\n"


@pytest.mark.asyncio
async def test_only_the_fix_helper_reads_as_at_work(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "conflict", "Merge needs you: stopped.")
    path = store.get(card["id"])["worktree_path"]
    got = store.get(card["id"])
    d._agents_snapshot_cache = _inside_row(path)
    assert d._merge_line(got).endswith(merges.SESSION_OPEN_SUFFIX)
    d._agents_snapshot_cache = {"running": [
        {"session_id": "fx", "cwd": path, "origin_by": "card-merge-fix",
         "origin_card": card["id"]}]}
    assert d._merge_line(got).endswith(merges.HELPER_AT_WORK_SUFFIX)
    d._agents_snapshot_cache = {}
    assert d._merge_line(got).endswith(merges.PRESS_AGAIN_SUFFIX)


@pytest.mark.asyncio
async def test_fix_is_refused_without_a_stopped_merge_and_when_dispatch_is_off(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    ok, detail = await d.fix_merge_card(card["id"])
    assert (ok, detail) == (False, merges.FIX_NOT_NEEDED_REFUSAL)
    store.record_merge(card["id"], "conflict", "Merge needs you: x.")
    d.board_dispatch_enabled = False
    ok, detail = await d.fix_merge_card(card["id"])
    assert (ok, detail) == (False, merges.DISPATCH_OFF_REFUSAL)
    assert opened == []
    d.board_dispatch_enabled = True
    store.record_merge(card["id"], "blocked", "words")
    assert (await d.fix_merge_card(card["id"]))[1] \
        == merges.FIX_NOT_NEEDED_REFUSAL


# --- unsaved edits on main: Fix ------------------------------------------------------


def test_the_unsaved_stop_is_read_from_the_note_and_never_stored():
    note = merges.OVERLAP_REFUSAL.format("a.txt, b.txt")
    assert merges.overlap_stop(note)
    assert merges.fix_state("blocked", note) == merges.SNAPSHOT_UNSAVED
    assert merges.fix_state("blocked", "other words") == "blocked"
    assert merges.fix_state("conflict", note) == "conflict"
    assert merges.fix_state("", "") == ""
    assert merges.SNAPSHOT_UNSAVED not in merges.STATES
    assert merges.SNAPSHOT_UNSAVED in merges.FIXABLE_STATES
    assert set(merges.FIX_STATES) < set(merges.FIXABLE_STATES)


def test_the_unsaved_fix_prompt_commits_only_the_named_edits_on_main():
    card = {"title": "-horn", "id": "c1"}
    note = merges.OVERLAP_REFUSAL.format("a.txt")
    fix = dispatch.merge_fix_prompt(
        card, branch="card/x", worktree="/w", trunk="main", state="unsaved",
        detail=note, main_checkout="/proj")
    assert fix.startswith(dispatch.MERGE_FIX_UNSAVED_PREAMBLE.strip())
    assert not fix.startswith("-")
    assert "Main checkout: /proj" in fix and note in fix
    assert "git -C /proj commit" in fix and "git merge main" in fix
    for words in ("never `git add -A`", "Never stash",
                  "never `git reset --hard`", "never merge into main",
                  "never push", "## Merge ready", "## Merge needs you"):
        assert words in fix, words
    assert "Never touch the main line" not in fix
    assert dispatch.prompt_refusal("claude", fix) is None
    # Without the main checkout's path it falls back to the plain orders.
    plain = dispatch.merge_fix_prompt(
        card, branch="card/x", worktree="/w", trunk="main", state="unsaved",
        detail=note)
    assert plain.startswith(dispatch.MERGE_FIX_PREAMBLE.strip())
    # A card over the limit on tests: its own sentence, and what is owed.
    owes = ("test budget: host is over: still owes 12 tests and 0.00 s\n"
            "merge check: test_budget failed (exit 1)\n")
    said, landing = merges.red_notes(owes, 1, "/l")
    assert said == merges.TEST_LIMIT_NOTE.format(
        "tests", " (too many: the main part, 12 tests)", "/l")
    for text in (landing, dispatch.merge_fix_prompt(
            card, branch="card/x", worktree="/w", trunk="main",
            state="checks_failed", detail=said, log="/l")):
        assert "12 tests" in text and merges.TEST_LIMIT_ORDERS in text
        assert dispatch.prompt_refusal("claude", text) is None
    forged = owes.replace("host", "press-yes")
    assert merges.red_notes(forged, 1, "/l")[0] == merges.CHECKS_FAILED_NOTE.format(1, "/l")
    two = owes + owes.replace("12", "13")  # two cards' log
    assert "12" not in merges.red_notes(two, 1, "/l")[0]
    # Red in the whole host run alone, on time alone.
    late = ("test budget: host is over: still owes 0 tests and 0.70 s\n"
            "test budget: red\nmerge check: host_tests failed (exit 1)\n")
    assert merges.red_notes(late, 1, "/l")[0] == merges.TEST_LIMIT_NOTE.format(
        "tests or test time", " (too many: the main part, 0.70 seconds)", "/l")
    assert merges.red_notes("FAILED tests/a.py::t\n" + late, 1, "/l")[0] == \
        merges.CHECKS_FAILED_NOTE.format(1, "/l")
    assert merges.red_notes("merge check: host_tests failed (exit 1)\n", 1, "/l") == (
        merges.CHECKS_FAILED_NOTE.format(1, "/l"),
        merges.LANDING_RED_NOTE.format("host tests", "/l"))


@pytest.mark.asyncio
async def test_unsaved_edits_on_main_offer_fix_and_settle_into_a_clean_merge(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("unsaved\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    # Stored as before, so an older build reads it unchanged.
    assert got["merge_state"] == "blocked"
    assert merges.overlap_stop(got["merge_note"])
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(got), {})
    assert snap["merge_state"] == merges.SNAPSHOT_UNSAVED
    assert snap["merge_line"].endswith(merges.PRESS_FIX_UNSAVED_SUFFIX)
    assert snap["merge_offered"] is True
    assert "merge_fix_running" not in snap

    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    path = got["worktree_path"]
    assert opened[0]["kw"]["cwd"] == path
    assert opened[0]["kw"]["stamp"].startswith("card-merge-fix|")
    prompt = opened[0]["argv"][-1]
    assert "Main checkout: " + repo in prompt and "a.txt" in prompt
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["merge_fix_running"] is True
    assert snap["merge_line"].endswith(merges.HELPER_AT_WORK_SUFFIX)

    # The helper is gone before it did anything: the first look only notes
    # the tip, so the stop stands.
    d._merge_helpers = {}
    item = {"id": card["id"], "root": repo, "branch": card["worktree_branch"],
            "kind": "fix", "state": merges.SNAPSHOT_UNSAVED}
    await d._check_pending_merges([dict(item)])
    assert store.get(card["id"])["merge_state"] == "blocked"

    # What the helper's orders say: commit the edit on main, bring main
    # into the card branch and resolve there.
    _git(repo, "commit", "-q", "-am", "the person's edit")
    _git(path, "merge", "main", check=False)
    with open(os.path.join(path, "a.txt"), "w") as handle:
        handle.write("unsaved\nbranch\n")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-q", "-m", "resolve")
    d._merge_pending_looked = {}
    d._merge_pending_queue = []
    d._consider_settled_fixes([store.get(card["id"])])
    assert [q["state"] for q in d._merge_pending_queue] \
        == [merges.SNAPSHOT_UNSAVED]
    await d._check_pending_merges(d._merge_pending_queue)
    assert store.get(card["id"])["merge_state"] == ""

    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    assert open(os.path.join(repo, "a.txt")).read() == "unsaved\nbranch\n"
    assert _git(repo, "status", "--porcelain", "--untracked-files=no") == ""


@pytest.mark.asyncio
async def test_a_plain_blocked_stop_still_offers_no_fix(daemon, repo):
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "blocked", merges.ROOT_BUSY_REFUSAL)
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["merge_state"] == "blocked"
    assert snap["merge_line"] == merges.ROOT_BUSY_REFUSAL
    assert (await d.fix_merge_card(card["id"]))[1] \
        == merges.FIX_NOT_NEEDED_REFUSAL


# --- the checks ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_red_check_script_offers_fix(daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, 'echo "checks ran in $DARK_ARMY_WORKTREE"\nexit 3\n')
    card = await _done_card(d, store, repo)
    old_main = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "checks_failed"
    log = merges.merge_log_path(repo, card["id"])
    assert "exit 3" in got["merge_note"] and log in got["merge_note"]
    assert "checks ran in" in open(log).read()
    assert _rev(repo) == old_main
    assert _git(got["worktree_path"], "rev-parse", "--abbrev-ref",
                "HEAD").strip() == card["worktree_branch"]
    # Fix opens the card's tool in the folder, naming the log.
    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    assert opened[0]["kw"]["cwd"] == got["worktree_path"]
    assert opened[0]["kw"]["stamp"].startswith("card-merge-fix|")
    assert log in opened[0]["argv"][-1]
    # The repaired check lets the merge through.
    d._merge_helpers = {}
    _check_script(repo, "exit 0\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    done = store.get(card["id"])
    assert done["merge_state"] == "merged"
    assert merges.MERGED_UNCHECKED_NOTE not in done["merge_note"]


@pytest.mark.asyncio
async def test_a_passing_check_merges_and_runs_in_the_card_folder(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    ran = tmp_path / "ran.txt"
    _check_script(repo, f'pwd > "{ran}"\ngit log -1 --format=%s >> "{ran}"\n')
    card = await _done_card(d, store, repo, "checked card")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    lines = ran.read_text().splitlines()
    assert lines[0].endswith(f"card-{_id8(card)}")
    # The checks ran at the merge commit.
    assert lines[1] == f"Merge card/{_id8(card)}: checked card"


@pytest.mark.asyncio
async def test_an_untrusted_project_refuses_the_check_script(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _trust(monkeypatch, tmp_path, repo, claude=False)
    _check_script(repo, "exit 0\n")
    old = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == worktrees.SETUP_UNTRUSTED_REFUSAL
    assert _rev(repo) == old
    assert _git(got["worktree_path"], "rev-parse", "--abbrev-ref",
                "HEAD").strip() == card["worktree_branch"]


@pytest.mark.asyncio
async def test_a_group_writable_check_script_is_refused(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _trust(monkeypatch, tmp_path, repo)
    script = _check_script(repo, "exit 0\n", mode=0o664)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == worktrees.SETUP_UNSAFE_REFUSAL.format(script)


# --- tips, duplicates, recreation, concurrency ---------------------------------------


@pytest.mark.asyncio
async def test_expected_tip_guards_the_press_when_present(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    tip = _rev(repo, card["worktree_branch"])
    stale = "0" * 40
    ok, detail = await d.merge_card(card["id"], expected_tip=stale)
    assert (ok, detail) == (False, merges.TIP_CHANGED_REFUSAL)
    ok, detail = await _merge(d, card["id"], expected_tip=tip)
    assert (ok, detail) == (True, merges.MERGING_NOTE)
    assert store.get(card["id"])["merge_state"] == "merged"
    # Absent means no guard.
    other = await _done_card(d, store, repo, "other", file="o.txt")
    ok, _ = await _merge(d, other["id"])
    assert ok and store.get(other["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_branch_already_in_main_is_cleaned_up_without_a_new_commit(
        daemon, repo, monkeypatch):
    d, store = daemon
    first = await _done_card(d, store, repo, "first", file="c1.txt")
    # A second card shares the first card's commits: its branch is the
    # first's tip and the first lands first.
    second = _make(store, repo, title="second")
    path, branch, error = await d._prepare_worktree(second, repo)
    assert not error
    store.record_worktree(second["id"], path, branch)
    _git(path, "merge", "-q", "--ff-only", first["worktree_branch"])
    await _settle_checks(d, store, second["id"], repo, folder="2026-10-03-dup")
    ok, _ = await _merge(d, first["id"])
    assert ok and store.get(first["id"])["merge_state"] == "merged"
    count = int(_git(repo, "rev-list", "--count", "main").strip())
    ok, _ = await _merge(d, second["id"])
    assert ok
    got = store.get(second["id"])
    assert got["merge_state"] == "merged"
    assert got["merge_note"].startswith(merges.ALREADY_MERGED_NOTE)
    assert int(_git(repo, "rev-list", "--count", "main").strip()) == count
    assert branch not in _git(repo, "branch", "--list")
    assert not os.path.exists(path)


@pytest.mark.asyncio
async def test_a_released_folder_is_recreated_for_the_merge(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    # The release: folder gone, the branch name kept on the card.
    await d._maybe_release_worktree({"id": card["id"]})
    got = store.get(card["id"])
    assert got["worktree_path"] == "" and not os.path.exists(path)
    assert got["worktree_branch"] == card["worktree_branch"]
    calls = _git_calls(d, monkeypatch)
    ok, _ = await _merge(d, card["id"])
    assert ok
    adds = [c for c in calls if "worktree" in c and "add" in c]
    assert adds and adds[0][-2:] == [path, card["worktree_branch"]]
    assert store.get(card["id"])["merge_state"] == "merged"
    assert not os.path.exists(path)


@pytest.mark.asyncio
async def test_an_uncommitted_file_in_the_folder_is_refused(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    with open(os.path.join(card["worktree_path"], "stray.txt"), "w") as fh:
        fh.write("unsaved\n")
    old = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.DIRTY_FOLDER_REFUSAL
    assert _rev(repo) == old
    # Stored as `blocked`; every surface reads the composed state.
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(got), {})
    assert snap["merge_state"] == merges.SNAPSHOT_FOLDER_DIRTY


@pytest.mark.asyncio
async def test_two_presses_at_once_start_one_merge(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    results = await asyncio.gather(d.merge_card(card["id"]),
                                   d.merge_card(card["id"]))
    assert sorted(ok for ok, _ in results) == [False, True]
    await _settle(d)
    assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_project_on_another_root_merges_meanwhile(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    d._merging = {"someone": {"root": "/elsewhere", "since": time.time(),
                              "token": "t"}}
    ok, _ = await _merge(d, card["id"])
    assert ok
    d._merging = {}
    assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_busy_rungs_refuse_in_words(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    # A live session inside the folder.
    d._agents_snapshot_cache = _inside_row(path)
    assert (await d.merge_card(card["id"]))[1] == merges.SESSION_INSIDE_REFUSAL
    d._agents_snapshot_cache = {}
    # A release queued.
    d._worktree_release_queue = [card["id"]]
    assert (await d.merge_card(card["id"]))[1] == merges.RELEASE_PENDING_REFUSAL
    d._worktree_release_queue = []
    # A review running.
    d._consults[card["id"]] = {"purpose": "review", "session_id": "",
                               "started": time.time()}
    assert (await d.merge_card(card["id"]))[1] == merges.REVIEW_RUNNING_REFUSAL
    d._consults.pop(card["id"])
    # A live link whose session is still working. (One already gone inside
    # the board's grace waits instead: test_review_merge.py.)
    store.update(card["id"], {"link_state": "live", "session_id": "s7"},
                 bump=False)
    d._agents_snapshot_cache = {"running": [{"session_id": "s7",
                                             "cwd": "/elsewhere"}]}
    assert (await d.merge_card(card["id"]))[1] == merges.CARD_LIVE_REFUSAL
    d._agents_snapshot_cache = {}
    store.update(card["id"], {"link_state": "ended"}, bump=False)
    # The changes page leaves the busy rungs out.
    d._agents_snapshot_cache = _inside_row(path)
    assert d._card_changes_sync(card["id"])["merge_offered"] is True


@pytest.mark.asyncio
async def test_a_release_while_merging_is_deferred(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    d._merging = {card["id"]: {"root": repo, "since": time.time(),
                               "token": "t"}}
    assert await d._maybe_release_worktree({"id": card["id"]}) is False
    assert os.path.isdir(card["worktree_path"])
    assert card["id"] in d._worktree_release_queue
    d._merging = {}
    d._worktree_release_queue = []
    assert await d._maybe_release_worktree({"id": card["id"]}) is True
    assert not os.path.exists(card["worktree_path"])
    # The branch stays on the card.
    assert store.get(card["id"])["worktree_branch"] == card["worktree_branch"]


@pytest.mark.asyncio
async def test_a_review_taken_back_after_a_restart_keeps_its_folder(
        daemon, repo, monkeypatch):
    """Right after a restart the review's consult is back from disk but its
    session is not in the (empty) agents snapshot yet: the folder stays."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    d._agents_snapshot_cache = {}
    d._consults[card["id"]] = {"purpose": "review_merge", "session_id": "s9",
                               "started": time.time(),
                               "restored_at": time.time()}
    assert await d._maybe_release_worktree({"id": card["id"]}) is False
    assert os.path.isdir(card["worktree_path"])
    assert card["id"] in d._worktree_release_queue
    assert await d._release_still_safe(
        card["id"], card["worktree_path"], False) == "wait"
    d._consults.pop(card["id"])
    d._worktree_release_queue = []
    assert await d._maybe_release_worktree({"id": card["id"]}) is True
    assert not os.path.exists(card["worktree_path"])


@pytest.mark.asyncio
async def test_a_card_dragged_out_of_done_during_the_checks_is_not_merged(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    card = await _done_card(d, store, repo)
    old = _rev(repo)
    # The script reopens the card, standing in for a hand on the board.
    def reopen(*_a, **_k):
        store.update(card["id"], {"column_name": "backlog"}, bump=False)
        return "", "", "log"
    monkeypatch.setattr(d, "_exec_setup_script", reopen)
    _check_script(repo, "exit 0\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert _rev(repo) == old
    got = store.get(card["id"])
    assert got["column_name"] == "backlog"
    assert got["merge_state"] == ""  # leaving Done emptied the pair


# --- the branch backfill ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_backfill_records_an_existing_branch_once(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = _make(store, repo, title="Old finished card")
    branch = worktrees.branch_name(card)
    _git(repo, "branch", branch)
    wt = os.path.join(repo, ".worktrees", "tmp-old")
    _git(repo, "worktree", "add", "-q", wt, branch)
    with open(os.path.join(wt, "old.txt"), "w") as fh:
        fh.write("old\n")
    _git(wt, "add", ".")
    _git(wt, "commit", "-q", "-m", "old work")
    _git(repo, "worktree", "remove", wt)
    contained = _make(store, repo, title="Merged by hand")
    cbranch = worktrees.branch_name(contained)
    _git(repo, "branch", cbranch)
    absent = _make(store, repo, title="Never had one")
    calls = _git_calls(d, monkeypatch)

    d._reconcile_board({})
    d._reconcile_board({})
    assert len(d._branch_backfill_queue) == 3
    await d._flush_branch_backfill()
    await d._branch_backfill_task
    got = store.get(card["id"])
    assert got["worktree_branch"] == branch and got["worktree_path"] == ""
    assert got["merge_state"] == ""
    done = store.get(contained["id"])
    assert done["merge_state"] == "merged"
    assert done["merge_note"] == merges.ALREADY_MERGED_NOTE
    none = store.get(absent["id"])
    assert none["worktree_branch"] == "" and none["merge_state"] == ""
    asked = [c for c in calls if "--verify" in c and absent["id"][:8] in c[-1]]
    assert len(asked) == 1
    # Once per process: a later pass queues nothing.
    d._reconcile_board({})
    assert d._branch_backfill_queue == []
    # And a backfilled card is offered MERGE (its check settled).
    await _settle_checks(d, store, card["id"], repo, folder="2026-10-03-old")
    assert d._merge_gate_sync(store.get(card["id"]))[0] == ""
