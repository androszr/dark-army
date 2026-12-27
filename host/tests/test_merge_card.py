"""Review and merge on a Done card, through the daemon.

`test_dispatch_worktree.py`'s seams: a real `BoardStore` on a temp file,
`dispatch.spawn_local` stubbed to record where a helper would open and what it was
told, `_known_project_roots` monkeypatched, and a real git repository under
`tmp_path`, so every `git` call Dark Army makes is a real one. Each merge case
starts from a Done card with a real worktree and real commits, presses
`merge_card` and awaits the detached task (`docs/card-worktrees.md`, *Review
and merge*).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time

import pytest

from dark_army_daemon import (daemon_board, dispatch, enrollment, merges,
                              trust_marks, work_record, worktrees)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests import slow_tier

STEPS = "1. Open the menu bar.\nWhy not automated: a real screen."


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


def _git(root, *args, check=True) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=merges.merge_env())
    if check:
        assert done.returncode == 0, done.stderr
    return done.stdout.decode()


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory):
    """The project every `repo` starts from, built once per module and
    copied per test. `core.trustctime=false` and `core.checkStat=minimal`
    because a copy keeps mtimes (`copy2`) but not inodes or ctimes, and
    without them git's stat cache could read the copy as modified."""
    slow_tier.note("git_template")
    root = tmp_path_factory.mktemp("merge-card-template") / "proj"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "core.trustctime", "false")
    _git(root, "config", "core.checkStat", "minimal")
    # A commit otherwise starts a detached `git maintenance run`, whose lock
    # file comes and goes under the copy of this template.
    _git(root, "config", "maintenance.auto", "false")
    (root / "a.txt").write_text("one\n")
    (root / "b.txt").write_text("keep\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path, monkeypatch, _template_repo):
    root = tmp_path / "proj"
    shutil.copytree(_template_repo, root, symlinks=True)
    real = os.path.realpath(root)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {real})
    return real


def _trust(monkeypatch, tmp_path, root, *, claude=True):
    path = tmp_path / "claude.json"
    path.write_text(json.dumps({"projects": {
        str(root): {"hasTrustDialogAccepted": bool(claude)}}}))
    monkeypatch.setattr(trust_marks, "CLAUDE_CONFIG_PATH", path)
    monkeypatch.setattr(trust_marks, "CODEX_CONFIG_PATH",
                        tmp_path / "no-codex.toml")


def _check_script(root, body: str, mode: int = 0o644) -> str:
    script = os.path.join(root, merges.MERGE_CHECK_SCRIPT)
    os.makedirs(os.path.dirname(script), exist_ok=True)
    with open(script, "w") as handle:
        handle.write(body)
    os.chmod(script, mode)
    return script


def _make(store, root, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": str(root),
              "prompt": "go", "tool": "claude", "column_name": "done"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    time.sleep(0.002)
    return card


def _check_text(status="open") -> str:
    return ("# The strip fits\n\n- **Card:** Fit the strip\n"
            "- **Project:** proj\n- **Check:** the strip fits\n"
            "- **Created:** 2026-09-25T14:32:00+02:00\n"
            f"- **Status:** {status}\n- **Outcome:** none\n"
            "- **Checked at:** none\n\n## Steps\n\n1. Open the menu bar.\n\n"
            "## Why not automated\n\nA real screen.\n")


async def _settle_checks(d, store, card_id, root, *, outcome="passed",
                         folder="2026-10-03-x"):
    """Flag a hand-check on the card and record its outcome through the
    daemon's own verb, on a real file."""
    target = os.path.join(root, "manual-check", folder)
    os.makedirs(target, exist_ok=True)
    path = os.path.realpath(os.path.join(target, "check.md"))
    with open(path, "w") as handle:
        handle.write(_check_text())
    store.update(card_id, {"column_name": "in_progress"}, bump=False)
    store.bind_session(card_id, "s1")
    got, detail = store.flag_manual(card_id, "s1", STEPS, path)
    assert got is not None, detail
    # The run is over: a Done card whose assistant has gone.
    store.update(card_id, {"column_name": "done", "link_state": "ended"},
                 bump=False)
    ok, detail = await d.record_manual_outcome(path, outcome, "")
    assert ok, detail
    return path


async def _done_card(d, store, repo, title="do the thing", *, file="c.txt",
                     text="card\n", tool="claude", check=True, **extra):
    """A Done card whose branch has one commit in its own real folder."""
    card = _make(store, repo, title=title, tool=tool, **extra)
    path, branch, error = await d._prepare_worktree(card, repo)
    assert not error, error
    store.record_worktree(card["id"], path, branch)
    with open(os.path.join(path, file), "w") as handle:
        handle.write(text)
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", f"work on {title}")
    if check:
        await _settle_checks(d, store, card["id"], repo,
                             folder=f"2026-10-03-{card['id'][:8]}")
    return store.get(card["id"])


async def _merge(d, card_id, **kw):
    ok, detail = await d.merge_card(card_id, **kw)
    if ok:
        await _settle(d)
    return ok, detail


async def _settle(d):
    for _ in range(20):
        tasks = [t for t in list(d._merge_tasks) if not t.done()]
        tasks += [t for t in (getattr(d, "_worktree_tasks", None) or set())
                  if not t.done()]
        tasks += [t for t in (getattr(d, "_cleanup_card_tasks", None) or set())
                  if not t.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)


def _stub_spawn(d, monkeypatch, root, opened):
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: f"/bin/{tool}")

    async def accept(spawn_root, argv, name, **kw):
        opened.append({"root": spawn_root, "argv": list(argv), "name": name,
                       "kw": dict(kw)})
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)


def _git_calls(d, monkeypatch):
    calls: list = []
    real = d._run_git

    async def spy(argv, root, **kw):
        calls.append(list(argv))
        return await real(argv, root, **kw)

    monkeypatch.setattr(d, "_run_git", spy)
    return calls


def _id8(card):
    return worktrees.short_id(card["id"])


def _inside_row(path, sid="s-inside"):
    return {"running": [{"session_id": sid, "provider": "claude",
                         "kind": "interactive", "project": "bob",
                         "cwd": path, "started_at": time.time()}]}


def _rev(root, ref="main"):
    return _git(root, "rev-parse", ref).strip()


@pytest.mark.asyncio
async def test_a_waiter_starts_when_the_merge_lands_and_its_branch_holds_the_work(
        daemon, repo, tmp_path, monkeypatch):
    """A waits unmerged in Done, so B stays queued naming the merge; once the
    real merge lands the drain names B, and B's own branch, cut after the
    merge, contains A's commit."""
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    a = await _done_card(d, store, repo, "the foundation")
    b = _make(store, repo, title="the waiter", column_name="backlog",
              blocked_by=a["id"])

    ok, detail = await d.dispatch_card(b["id"], allow_unplanned=True)
    assert not ok
    assert "merged into main" in detail and "Review & merge" in detail
    assert store.get(b["id"])["queue_state"] == "queued"
    assert opened == []
    d._decide_queue_dispatches(store.cards())
    assert d._queue_candidates == []

    tip = _git(repo, "rev-parse",
               f"refs/heads/{store.get(a['id'])['worktree_branch']}").strip()
    ok, detail = await _merge(d, a["id"])
    assert ok, detail
    # The landed merge drained the queue itself: B starts through the real
    # worktree preparation, with no unrelated agents push in between.
    await _settle(d)
    got = store.get(b["id"])
    assert got["queue_state"] == ""
    assert [o["name"] for o in opened] == ["the waiter"]
    branch, path = got["worktree_branch"], got["worktree_path"]
    assert branch and path
    done = subprocess.run(
        ["git", "merge-base", "--is-ancestor", tip, f"refs/heads/{branch}"],
        cwd=str(repo), env=merges.merge_env())
    assert done.returncode == 0
    assert os.path.exists(os.path.join(path, "c.txt"))


# --- the success criterion ---------------------------------------------------------


@pytest.mark.asyncio
async def test_two_done_cards_land_one_at_a_time_over_a_dirty_root(
        daemon, repo, monkeypatch):
    d, store = daemon
    first = await _done_card(d, store, repo, "first card", file="c1.txt")
    second = await _done_card(d, store, repo, "second card", file="c2.txt")
    # Main moves meanwhile, the root is dirty in a file the branches do not
    # touch and holds one untracked file.
    with open(os.path.join(repo, "main.txt"), "w") as handle:
        handle.write("moved\n")
    _git(repo, "add", "main.txt")
    _git(repo, "commit", "-q", "-m", "main moved")
    old_main = _rev(repo)
    with open(os.path.join(repo, "b.txt"), "w") as handle:
        handle.write("unsaved edit\n")
    with open(os.path.join(repo, "loose.txt"), "w") as handle:
        handle.write("never added\n")
    branch_tip = _rev(repo, first["worktree_branch"])

    ok, detail = await d.merge_card(first["id"])
    assert (ok, detail) == (True, merges.MERGING_NOTE)
    assert first["id"] in d._merging
    await _settle(d)

    subject = f"Merge card/{_id8(first)}: first card"
    assert _git(repo, "log", "-1", "--format=%s", "main").strip() == subject
    assert _git(repo, "rev-list", "--parents", "-1", "main").split()[1:] \
        == [old_main, branch_tip]
    assert open(os.path.join(repo, "b.txt")).read() == "unsaved edit\n"
    assert open(os.path.join(repo, "loose.txt")).read() == "never added\n"
    assert open(os.path.join(repo, "c1.txt")).read() == "card\n"
    assert first["worktree_branch"] not in _git(repo, "branch", "--list")
    assert not os.path.exists(first["worktree_path"])
    got = store.get(first["id"])
    assert got["merge_state"] == "merged"
    assert got["merge_note"].startswith("Merged into main as ")
    assert got["worktree_branch"] == "" and got["worktree_path"] == ""
    assert first["id"] not in d._merging
    # No check script: the card says no checks ran.
    assert merges.MERGED_UNCHECKED_NOTE in got["merge_note"]

    # The second card keeps its branch and no state, and is still offered.
    other = store.get(second["id"])
    assert other["worktree_branch"] == second["worktree_branch"]
    assert other["merge_state"] == ""
    refusal, _r, _b, _p = d._merge_gate_sync(other)
    assert refusal == ""
    ok, _ = await _merge(d, second["id"])
    assert ok
    assert store.get(second["id"])["merge_state"] == "merged"
    assert _git(repo, "log", "-1", "--format=%s", "main").strip() \
        == f"Merge card/{_id8(second)}: second card"
    assert open(os.path.join(repo, "b.txt")).read() == "unsaved edit\n"


@pytest.mark.asyncio
async def test_the_gate_reads_the_check_file(daemon, repo, monkeypatch):
    d, store = daemon
    failed = await _done_card(d, store, repo, "failed", file="f.txt",
                              check=False)
    await _settle_checks(d, store, failed["id"], repo, outcome="failed",
                         folder="2026-10-03-failed")
    ok, detail = await d.merge_card(failed["id"])
    assert (ok, detail) == (False, merges.MANUAL_FAILED_REFUSAL)
    # The Changes page says the same thing, in the same words.
    page = d._card_changes_sync(failed["id"])
    assert page["merge_offered"] is False
    assert page["merge_refusal"] == merges.MANUAL_FAILED_REFUSAL

    # An open check: the steps are set, nothing recorded.
    openc = await _done_card(d, store, repo, "open", file="o.txt", check=False)
    store.update(openc["id"], {"column_name": "in_progress"}, bump=False)
    store.bind_session(openc["id"], "s2")
    path = os.path.join(repo, "manual-check", "2026-10-03-open", "check.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(_check_text())
    got, detail = store.flag_manual(openc["id"], "s2", STEPS,
                                    os.path.realpath(path))
    assert got is not None, detail
    store.update(openc["id"], {"column_name": "done", "link_state": "ended"},
                 bump=False)
    ok, detail = await d.merge_card(openc["id"])
    assert (ok, detail) == (False, merges.MANUAL_OPEN_REFUSAL)
    assert d._card_changes_sync(openc["id"])["merge_offered"] is False

    # Marked checked (no outcome written): settled, and it merges.
    ok, detail = await d.clear_manual_check(openc["id"])
    assert ok, detail
    ok, detail = await _merge(d, openc["id"])
    assert (ok, detail) == (True, merges.MERGING_NOTE)
    assert store.get(openc["id"])["merge_state"] == "merged"
    # The failed card was never touched.
    assert store.get(failed["id"])["merge_state"] == ""
    assert failed["worktree_branch"] in _git(repo, "branch", "--list")


@pytest.mark.asyncio
async def test_the_gate_refuses_in_order(daemon, repo, monkeypatch):
    d, store = daemon
    # Not in Done.
    card = _make(store, repo, column_name="backlog")
    assert (await d.merge_card(card["id"]))[1] == merges.NOT_DONE_REFUSAL
    # Done with no branch on record.
    card = _make(store, repo)
    assert (await d.merge_card(card["id"]))[1] == merges.NO_BRANCH_REFUSAL
    assert (await d.merge_card("gone"))[1] == merges.NO_CARD_REFUSAL
    # Already merged.
    store.record_worktree(card["id"], "", "card/zzz-x")
    store.record_merge(card["id"], "merged", "Merged")
    assert (await d.merge_card(card["id"]))[1] == merges.ALREADY_MERGED_REFUSAL
    # Not enrolled / not a checkout.
    store.record_merge(card["id"], "", "")
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: "")
    assert (await d.merge_card(card["id"]))[1] == merges.NOT_ENROLLED_REFUSAL
    monkeypatch.setattr(enrollment, "root_enrolled", lambda cwd: str(cwd))
    plain = os.path.join(os.path.dirname(repo), "plain")
    os.makedirs(plain)
    other = _make(store, plain)
    store.record_worktree(other["id"], "", "card/yyy-x")
    assert (await d.merge_card(other["id"]))[1] == merges.NOT_A_CHECKOUT_REFUSAL


# --- the root and the trunk ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_root_dirty_in_a_file_the_branch_changes_is_refused(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    old = _rev(repo)
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("unsaved\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert "a.txt" in got["merge_note"]
    assert got["merge_note"].startswith("The merge would change files you")
    assert _rev(repo) == old
    assert open(os.path.join(repo, "a.txt")).read() == "unsaved\n"
    # The folder is back on its branch and clean; the branch is still there.
    assert _git(got["worktree_path"], "rev-parse", "--abbrev-ref",
                "HEAD").strip() == card["worktree_branch"]
    assert _git(got["worktree_path"], "status", "--porcelain") == ""
    assert card["worktree_branch"] in _git(repo, "branch", "--list")


@pytest.mark.asyncio
async def test_unsaved_edits_on_other_lines_of_a_merged_file_are_carried(
        daemon, repo, monkeypatch):
    """The model-trains stop of 1 Dec 2026: the main checkout held unsaved
    edits to files every card also changed (`docs/context.md`), on other
    lines. The merge lands and the edits stay on top, unsaved."""
    d, store = daemon
    base = "".join(f"line {i}\n" for i in range(1, 11))
    with open(os.path.join(repo, "doc.txt"), "w") as handle:
        handle.write(base)
    _git(repo, "add", "doc.txt")
    _git(repo, "commit", "-q", "-m", "doc")
    card = await _done_card(d, store, repo, file="doc.txt",
                            text=base.replace("line 1\n", "line 1 card\n"))
    with open(os.path.join(repo, "doc.txt"), "w") as handle:
        handle.write(base.replace("line 10\n", "line 10 local\n"))
    stashes = _git(repo, "stash", "list")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert merges.CARRIED_SUFFIX.format("doc.txt") in got["merge_note"]
    assert _git(repo, "show", "main:doc.txt") == base.replace(
        "line 1\n", "line 1 card\n")
    assert open(os.path.join(repo, "doc.txt")).read() == base.replace(
        "line 1\n", "line 1 card\n").replace("line 10\n", "line 10 local\n")
    # Still the person's unsaved edit, and no stash entry left behind.
    assert _git(repo, "status", "--porcelain", "--", "doc.txt") \
        == " M doc.txt\n"
    assert _git(repo, "stash", "list") == stashes


@pytest.mark.asyncio
async def test_an_untracked_file_where_the_merge_adds_one_is_refused(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo, file="new.txt", text="branch\n")
    old = _rev(repo)
    with open(os.path.join(repo, "new.txt"), "w") as handle:
        handle.write("mine\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.OVERLAP_REFUSAL.format("new.txt")
    assert _rev(repo) == old
    assert open(os.path.join(repo, "new.txt")).read() == "mine\n"


def test_the_carry_argv_touch_nothing_but_the_object_store():
    check = merges.argv_carry_check("/r", "b" * 40, "t" * 40, "l" * 40)
    assert check[-3:] == [f"--merge-base={'b' * 40}", "t" * 40, "l" * 40]
    assert "merge-tree" in check and "--write-tree" in check
    assert merges.argv_stash_create("/r")[-2:] == ["stash", "create"]
    assert "--autostash" in merges.argv_ff("/r", "t", autostash=True)
    assert "--autostash" not in merges.argv_ff("/r", "t")
    assert merges.parse_status_untracked(
        b" M a.txt\0?? n.txt\0R  x\0y\0") == ["n.txt"]
    assert merges.is_sha("a" * 40) and not merges.is_sha("")


@pytest.mark.asyncio
async def test_a_root_on_a_feature_branch_moves_only_the_pointer(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _git(repo, "checkout", "-q", "-b", "feature")
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("dirty on feature\n")
    old_main = _rev(repo, "main")
    feature = _rev(repo, "feature")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert _rev(repo, "main") != old_main
    assert _git(repo, "log", "-1", "--format=%s", "main").strip().startswith(
        f"Merge card/{_id8(card)}")
    # The main checkout is byte-identical: same branch, same file, same HEAD.
    assert _rev(repo, "feature") == feature
    assert _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature"
    assert open(os.path.join(repo, "a.txt")).read() == "dirty on feature\n"
    assert not os.path.exists(os.path.join(repo, "c.txt"))
    got = store.get(card["id"])
    assert got["merge_state"] == "merged"
    # `branch -d` would refuse here (the checked-out HEAD is not main); the
    # ref is deleted by `update-ref -d`, guarded by the tip that was merged.
    assert merges.BRANCH_KEPT_SUFFIX not in got["merge_note"]
    assert got["worktree_branch"] == ""
    assert card["worktree_branch"] not in _git(repo, "branch", "--list")


@pytest.mark.asyncio
async def test_main_checked_out_in_another_folder_is_refused(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _git(repo, "checkout", "-q", "-b", "feature")
    elsewhere = str(tmp_path / "elsewhere")
    _git(repo, "worktree", "add", "-q", elsewhere, "main")
    old = _rev(repo, "main")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert "main is checked out in another folder" in got["merge_note"]
    assert _rev(repo, "main") == old


@pytest.mark.asyncio
async def test_a_main_checkout_mid_merge_is_refused(daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    old = _rev(repo)
    git_dir = os.path.join(repo, ".git")
    with open(os.path.join(git_dir, "MERGE_HEAD"), "w") as handle:
        handle.write(old + "\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.ROOT_BUSY_REFUSAL
    assert _rev(repo) == old


@pytest.mark.asyncio
async def test_main_moving_during_the_checks_is_refused(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, 'git -C "$DARK_ARMY_ROOT" commit -q --allow-empty '
                        '-m "main moved during the checks"\n')
    card = await _done_card(d, store, repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.TRUNK_MOVED_REFUSAL.format("main")
    assert _git(repo, "log", "-1", "--format=%s", "main").strip() \
        == "main moved during the checks"
    # Nothing was moved onto main and the folder is back on the branch.
    assert _git(got["worktree_path"], "rev-parse", "--abbrev-ref",
                "HEAD").strip() == card["worktree_branch"]
    # A second press rebuilds the merge on the new tip and lands it.
    _check_script(repo, "exit 0\n")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"


# --- a second press while the project merges --------------------------------------


@pytest.mark.asyncio
async def test_a_second_press_and_a_second_card_of_the_project_wait(
        daemon, repo, monkeypatch):
    d, store = daemon
    first = await _done_card(d, store, repo, "one", file="c1.txt")
    second = await _done_card(d, store, repo, "two", file="c2.txt")
    # The merge runs detached; on a fast run it finished before the second
    # press. Hold it at a gate the test releases once the refusals are seen.
    gate = asyncio.Event()
    real = d._merge_card_task

    async def held(*a, **k):
        await asyncio.wait_for(gate.wait(), 30)
        return await real(*a, **k)

    monkeypatch.setattr(d, "_merge_card_task", held)
    ok, _ = await d.merge_card(first["id"])
    assert ok
    ok, detail = await d.merge_card(first["id"])
    assert (ok, detail) == (False, merges.MERGE_RUNNING_REFUSAL)
    ok, detail = await d.merge_card(second["id"])
    assert (ok, detail) == (False, merges.PROJECT_MERGING_REFUSAL)
    assert d._card_changes_sync(first["id"])["merge_refusal"] \
        == merges.MERGE_RUNNING_REFUSAL
    # The snapshot says so while it runs.
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(first["id"])), {})
    assert snap["merge_state"] == "merging"
    assert snap["merge_line"] == merges.MERGING_NOTE
    gate.set()
    await _settle(d)
    assert d._merging == {}
    ok, _ = await _merge(d, second["id"])
    assert ok



# --- Run review ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_review_spawns_claude_in_the_folder_and_records_the_verdict(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo, tool="codex")
    tip = _rev(repo, card["worktree_branch"])
    ok, detail = await d.run_card_review(card["id"])
    assert ok, detail
    assert len(opened) == 1
    spawn = opened[0]
    assert spawn["kw"]["cwd"] == card["worktree_path"]
    assert spawn["kw"]["stamp"].startswith("card-review|")
    assert spawn["argv"][0] == "/bin/claude"
    prompt = spawn["argv"][-1]
    assert prompt.startswith(dispatch.REVIEW_PREAMBLE.strip())
    assert f"/review {card['worktree_branch']}" in prompt
    assert dispatch.CONSULT_ANSWER_TOOL in prompt
    entry = d._consults[card["id"]]
    assert entry["purpose"] == "review" and entry["tip"] == tip
    assert d._review_running(card["id"])
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(card["id"])), {})
    assert snap["review_running"] is True
    # A second press and a merge wait for it.
    assert (await d.run_card_review(card["id"]))[1] \
        == merges.REVIEW_RUNNING_REFUSAL
    assert (await d.merge_card(card["id"]))[1] == merges.REVIEW_RUNNING_REFUSAL
    assert len(opened) == 1

    # The helper answers; the first line is the verdict.
    d._consults[card["id"]]["session_id"] = "rev-1"
    got, detail = await d.answer_card_by_session(
        "rev-1", "VERDICT: STOP — it deletes the data\n\nDetails.")
    assert detail == "answered"
    row = store.get(card["id"])
    assert row["review_verdict"] == "stop" and row["review_tip"] == tip
    assert card["id"] not in d._consults
    # The full review is on the card's thread, as the consultant's answer.
    thread = store.messages(card["id"])
    assert thread and thread[-1]["text"].startswith("VERDICT: STOP")
    assert thread[-1]["via"] == "consultant"
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(row), {})
    assert snap["review_verdict"] == "stop"
    assert "review_running" not in snap and "review_tip" not in snap
    # The version judged ages with a later commit.
    page = d._card_changes_sync(card["id"])
    assert page["review"] == {"verdict": "stop", "tip": tip[:8],
                              "current": True, "rubric_lines": []}
    with open(os.path.join(card["worktree_path"], "later.txt"), "w") as fh:
        fh.write("later\n")
    _git(card["worktree_path"], "add", ".")
    _git(card["worktree_path"], "commit", "-q", "-m", "later")
    assert d._card_changes_sync(card["id"])["review"]["current"] is False


@pytest.mark.asyncio
async def test_an_answer_with_no_verdict_line_leaves_the_columns_empty(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    ok, _ = await d.run_card_review(card["id"])
    assert ok
    d._consults[card["id"]]["session_id"] = "rev-2"
    await d.answer_card_by_session("rev-2", "Looks fine to me.\nVERDICT: SHIP")
    row = store.get(card["id"])
    assert row["review_verdict"] == "" and row["review_tip"] == ""
    assert card["id"] not in d._consults


@pytest.mark.asyncio
async def test_run_review_is_gated_like_merge(daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    failed = await _done_card(d, store, repo, check=False)
    await _settle_checks(d, store, failed["id"], repo, outcome="failed",
                         folder="2026-10-03-bad")
    assert (await d.run_card_review(failed["id"]))[1] \
        == merges.MANUAL_FAILED_REFUSAL
    backlog = _make(store, repo, column_name="backlog")
    assert (await d.run_card_review(backlog["id"]))[1] \
        == merges.NOT_DONE_REFUSAL
    ok_card = await _done_card(d, store, repo, "fine", file="z.txt")
    d.board_dispatch_enabled = False
    assert (await d.run_card_review(ok_card["id"]))[1] \
        == merges.DISPATCH_OFF_REFUSAL
    assert opened == []


# --- leaving Done and the snapshot -----------------------------------------------------


@pytest.mark.asyncio
async def test_dragged_out_of_done_empties_the_merge_pair_and_keeps_the_review(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "blocked", "words")
    store.record_review_verdict(card["id"], "ship", "a" * 40)
    store.update(card["id"], {"column_name": "backlog"})
    got = store.get(card["id"])
    assert got["merge_state"] == "" and got["merge_note"] == ""
    assert got["review_verdict"] == "ship"


@pytest.mark.asyncio
async def test_a_plain_card_publishes_none_of_the_four_keys(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = _make(store, repo, column_name="backlog")
    snap = d._decorate_card_for_snapshot(d._trim_card_for_snapshot(card), {})
    for key in ("merge_state", "merge_line", "review_verdict",
                "review_running", "merge_note", "review_tip"):
        assert key not in snap, key


def test_the_writable_markers_are_published(daemon):
    d, _store = daemon
    writable = d._pipeline_writable()
    for key in ("card_changes_supported", "merge_writable",
                "review_run_writable"):
        assert writable[key] is True


def test_the_helper_guard_is_consult_guards_generalisation():
    card = {"id": "c1", "project": "p", "root": "/tmp"}
    kw = dict(roots=["/tmp"], in_flight=[{"id": "merge-fix:c1", "project": "p"}],
              now=time.time())
    ok, detail = dispatch.helper_guard(card, key="merge-fix", tool="codex",
                                       prompt="You are fixing.", **kw)
    assert not ok and detail == "a helper is already looking at this card"
    # The same entry under another key does not block this one.
    ok, detail = dispatch.helper_guard(card, key="consult", tool="claude",
                                       prompt="You are asking.", **kw)
    assert not ok and detail == dispatch.PROJECT_BUSY_REFUSAL
    ok, detail = dispatch.helper_guard(card, key="consult", tool="claude",
                                       prompt="-leading dash", roots=["/tmp"],
                                       in_flight=[], now=time.time())
    assert not ok and "cannot start with '-'" in detail
    ok, detail = dispatch.consult_guard(card, roots=["/tmp"], in_flight=[],
                                        now=time.time(), question="why?")
    assert ok, detail


def test_the_two_prompts_lead_with_their_preambles_and_never_a_dash():
    card = {"title": "-sneaky title", "id": "c1"}
    fix = dispatch.merge_fix_prompt(card, branch="card/x", worktree="/w",
                                    trunk="main", state="checks_failed",
                                    detail="note", log="/w.log")
    assert fix.startswith(dispatch.MERGE_FIX_PREAMBLE.strip())
    assert not fix.startswith("-") and "/w.log" in fix
    assert "## Merge ready" in fix and "never push" in fix
    root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
    for folder, told in ((root, True), ("/w", False)):  # Dark Army's own code
        assert (merges.TEST_LIMIT_CONFLICT_ORDERS in dispatch.merge_fix_prompt(
            card, branch="card/x", worktree=folder, trunk="main",
            state="conflict", detail="note")) is told
    review = dispatch.review_prompt(card, branch="card/x", trunk="main",
                                    worktree="/w")
    assert review.startswith(dispatch.REVIEW_PREAMBLE.strip())
    assert "VERDICT: SHIP" in review and "VERDICT: STOP" in review
    assert dispatch.prompt_refusal("claude", fix) is None
    assert dispatch.prompt_refusal("codex", review) is None


def test_every_git_call_in_the_daemon_goes_through_the_three_pure_modules():
    root = os.path.dirname(os.path.dirname(daemon_board.__file__))
    pkg = os.path.join(root, "dark_army_daemon")
    allowed = {"work_record.py", "worktrees.py", "merges.py"}
    # `procedure_check.py` names `git` only to classify a run's recorded
    # commands as text (`git commit`); it runs nothing, which is pinned here.
    readers = {"procedure_check.py"}
    for name in readers:
        with open(os.path.join(pkg, name)) as handle:
            assert "subprocess" not in handle.read(), name
    allowed |= readers
    offenders = []
    for name in sorted(os.listdir(pkg)):
        if not name.endswith(".py") or name in allowed:
            continue
        with open(os.path.join(pkg, name)) as handle:
            for number, line in enumerate(handle, 1):
                if '"git"' in line:
                    offenders.append(f"{name}:{number}")
    assert offenders == []
    assert work_record is not None


# --- the audit's gaps (dispatch 2) --------------------------------------------------
# The helpers stay here; their tests are in test_merge_card_carry.py.


def _write(root, rel, text):
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as handle:
        handle.write(text)
    return full


def _carry(d, monkeypatch, repo, path):
    """The real carry (`_sync_pack_copies`): the main checkout's uncommitted
    pack update copied into the folder, marked and recorded."""
    from dark_army_menubar import pack_ledger
    monkeypatch.setattr(pack_ledger, "entry", lambda root: {"files": {}})
    note = d._sync_pack_copies(repo, path, d._pack_card_id(path))
    assert note == "", note
    return worktrees.pack_manifest_path(repo, d._pack_card_id(path))


def _tags(path, rel):
    return _git(path, "ls-files", "-t", "--", rel).split()[0:1]


NEW = ".claude/agents/zz-new.md"
TRACKED = ".claude/agents/zz-tracked.md"


def _fixer_row(sid, cid, path, text, **kw):
    row = {"session_id": sid, "cwd": path, "origin_by": "card-merge-fix",
           "origin_card": cid, "last_text": text, "questions": [],
           "question": {}}
    row.update(kw)
    return row


# --- the review's rubric rides the merge commit ------------------------------------


_RUBRIC_ANSWER = ("VERDICT: SHIP\n"
                  "Intent: the merge carries the review\n"
                  "Door: two-way\n"
                  "Cleanup: needed\n"
                  "What to delete: the old flag in /Users/someone/x.py\n"
                  "System recap: daemon, board\n"
                  "Risk: low\n\nThe review itself.")


def _record_rubric(store, card, tip, answer=_RUBRIC_ANSWER):
    rubric, missing = merges.parse_rubric(answer)
    assert missing == ()
    got, detail = store.record_review_verdict(
        card["id"], merges.parse_verdict(answer), tip,
        merges.rubric_json(rubric, tip, ""))
    assert got is not None, detail


def _trailer(root, ref, key):
    return _git(root, "log", "-1",
                f"--format=%(trailers:key={key},valueonly)", ref).strip()


@pytest.mark.asyncio
async def test_a_reviewed_merge_carries_the_rubric_trailers_and_survives_a_push(
        daemon, repo, tmp_path, monkeypatch):
    """The success criterion: the merge on main names the verdict, intent,
    door, cleanup and recap — and so does the same commit read back from a
    repository it was pushed to."""
    from dark_army_daemon import deploys
    d, store = daemon
    card = await _done_card(d, store, repo)
    tip = _rev(repo, card["worktree_branch"])
    _record_rubric(store, card, tip)
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    assert store.get(card["id"])["merge_state"] == "merged"
    subject = _git(repo, "log", "-1", "--format=%s", "main").strip()
    assert subject == merges.merge_subject(card)
    assert _trailer(repo, "main", "Review") == "SHIP"
    assert _trailer(repo, "main", "Door") == "two-way"
    assert _trailer(repo, "main", "Cleanup") == "needed"
    assert _trailer(repo, "main", "Reviewed-Tip") == tip
    body = _git(repo, "log", "-1", "--format=%b", "main")
    assert body.startswith("the merge carries the review\n\ndaemon, board")
    assert "/Users" not in body and "<path>" in body
    # Deploy still names the card off the subject, body or not.
    log = _git(repo, *deploys.argv_unpushed(repo, "origin", "main", False)[
        len(work_record._git(repo)):])
    assert [deploys.card_short_id(r["subject"])
            for r in deploys.parse_log(log)][0] == _id8(card)
    # Pushed to a bare repository, the message reads back unchanged.
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(bare))
    _git(repo, "push", "-q", str(bare), "main")
    assert _git(bare, "log", "-1", "--format=%s", "main").strip() == subject
    assert _trailer(bare, "main", "Review") == "SHIP"
    assert _trailer(bare, "main", "Door") == "two-way"
    assert _trailer(bare, "main", "Cleanup") == "needed"
    assert _git(bare, "log", "-1", "--format=%b", "main").startswith(
        "the merge carries the review")


@pytest.mark.asyncio
async def test_a_merge_with_no_review_has_a_review_none_body(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    body = _git(repo, "log", "-1", "--format=%b", "main").strip()
    assert body == f"Card: {card['id']}\nReview: none"
    assert _trailer(repo, "main", "Review") == "none"


@pytest.mark.asyncio
async def test_a_merge_reviewed_at_an_older_tip_has_a_review_none_body(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    old = _rev(repo, card["worktree_branch"])
    _record_rubric(store, card, old)
    with open(os.path.join(card["worktree_path"], "later.txt"), "w") as fh:
        fh.write("later\n")
    _git(card["worktree_path"], "add", ".")
    _git(card["worktree_path"], "commit", "-q", "-m", "later")
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    assert _trailer(repo, "main", "Review") == "none"
    assert _trailer(repo, "main", "Door") == ""


@pytest.mark.asyncio
async def test_run_review_stores_a_complete_rubric_and_the_changes_lines(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    ok, detail = await d.run_card_review(card["id"])
    assert ok, detail
    assert dispatch.RUBRIC_ORDERS in opened[0]["argv"][-1]
    assert d._consults[card["id"]]["plan_door"] == ""
    d._consults[card["id"]]["session_id"] = "rev-r"
    await d.answer_card_by_session("rev-r", _RUBRIC_ANSWER)
    row = store.get(card["id"])
    assert row["review_verdict"] == "ship"
    stored = merges.load_rubric(row["review_rubric"], row["review_tip"])
    assert stored["door"] == "two-way" and stored["cleanup"] == "needed"
    page = d._card_changes_sync(card["id"])
    assert set(page["review"]) == set(merges.REVIEW_KEYS)
    assert page["review"]["rubric_lines"][0] == \
        "Intent: the merge carries the review"


@pytest.mark.asyncio
async def test_run_review_with_an_incomplete_rubric_records_only_the_verdict(
        daemon, repo, monkeypatch):
    """A plain review never gates: an incomplete block records the verdict
    and no rubric."""
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    ok, detail = await d.run_card_review(card["id"])
    assert ok, detail
    d._consults[card["id"]]["session_id"] = "rev-s"
    await d.answer_card_by_session("rev-s", "VERDICT: SHIP\nIntent: x")
    row = store.get(card["id"])
    assert row["review_verdict"] == "ship" and row["review_rubric"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("extra, step, mode", [
    ({"goal_id": "g1"}, "3", "goal_route"),
    ({"goal_id": "g1"}, "", "goal_cards"),
    ({}, "", None),
])
async def test_the_merge_log_names_a_goal_childs_walk(
        daemon, repo, tmp_path, monkeypatch, extra, step, mode):
    """`card_merged` carries `mode` for a goal's card (route step or not) and
    nothing for an ordinary one — the split the wakes-per-merge figure needs."""
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    logged: list = []
    monkeypatch.setattr(d, "_log_card_event",
                        lambda card, kind, session_id="", **detail:
                        logged.append((kind, detail)))
    card = await _done_card(d, store, repo, "walked", **extra)
    if step:
        with store._lock, store._conn:
            store._conn.execute(
                "UPDATE cards SET route_step = ? WHERE id = ?",
                (step, card["id"]))
    ok, detail = await _merge(d, card["id"])
    assert ok, detail
    merged = [det for kind, det in logged if kind == "card_merged"]
    assert len(merged) == 1
    assert merged[0].get("mode") == mode
