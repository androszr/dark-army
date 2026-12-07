"""Review and merge on a Done card, through the daemon: the carried pack copies,
a folder left detached, the main checkout's answers, the expected tip and the
fixer that says merge-ready.

Split out of `test_merge_card.py` so the two run side by side; built on its
seams (a real `BoardStore` on a temp file, a real git repository under
`tmp_path`, `dispatch.spawn_local` stubbed), whose helpers and fixtures stay
there and are imported here.
"""

from __future__ import annotations

import hashlib
import os
import time

import pytest

from dark_army_daemon import merges, worktrees
from dark_army_daemon.daemon import BobDaemon
from tests.test_merge_card import (  # noqa: F401  (fixtures and helpers)
    NEW, STEPS, TRACKED, _carry, _check_script, _check_text, _done_card,
    _fixer_row, _git, _inside_row, _make, _merge, _rev, _settle,
    _settle_checks, _stub_spawn, _tags, _trust, _write, _template_repo, daemon, repo)


@pytest.mark.asyncio
async def test_a_carried_new_pack_file_does_not_stop_the_merge(
        daemon, repo, monkeypatch):
    """A folder that carried a new agent-pack file holds it as an
    intent-to-add + skip-worktree entry and git refuses to merge over one
    (`Entry … not uptodate`, exit 128). The merge releases every carried
    file first and the carry comes back by the Start routine."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    manifest = _carry(d, monkeypatch, repo, path)
    assert os.path.exists(manifest)
    assert _git(path, "status", "--porcelain") == ""
    assert _tags(path, NEW) == ["S"]
    _write(repo, "main.txt", "moved\n")
    _git(repo, "add", "main.txt")
    _git(repo, "commit", "-q", "-m", "main moved")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert NEW not in _git(repo, "ls-tree", "-r", "--name-only", "main")
    assert not os.path.exists(path)
    # The main checkout's own copy is untouched.
    assert open(os.path.join(repo, NEW)).read() == "carried\n"


@pytest.mark.asyncio
async def test_the_carry_is_applied_again_after_a_stop(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _check_script(repo, "exit 3\n")
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    _carry(d, monkeypatch, repo, path)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "checks_failed", got["merge_note"]
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() \
        == card["worktree_branch"]
    assert _git(path, "status", "--porcelain") == ""
    assert open(os.path.join(path, NEW)).read() == "carried\n"
    assert _tags(path, NEW) == ["S"]


@pytest.mark.asyncio
async def test_a_carried_tracked_file_the_trunk_changed_does_not_stop_the_merge(
        daemon, repo, monkeypatch):
    """(a) a carried TRACKED file whose trunk version moved since the fork:
    `checkout --detach <trunk>` fails 'local changes would be overwritten'
    over a skip-worktree entry, even with identical bytes."""
    d, store = daemon
    _write(repo, TRACKED, "v1\n")
    _git(repo, "add", TRACKED)
    _git(repo, "commit", "-q", "-m", "pack file")
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, TRACKED, "v2 uncommitted\n")
    _carry(d, monkeypatch, repo, path)
    assert open(os.path.join(path, TRACKED)).read() == "v2 uncommitted\n"
    assert _tags(path, TRACKED) == ["S"]
    # The trunk lands a new version of the same file.
    _write(repo, TRACKED, "v3\n")
    _git(repo, "commit", "-q", "-am", "pack file v3")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert _git(repo, "show", f"main:{TRACKED}") == "v3\n"
    assert not os.path.exists(card["worktree_path"])


@pytest.mark.asyncio
async def test_a_carried_new_file_the_trunk_now_tracks_does_not_stop_the_merge(
        daemon, repo, monkeypatch):
    """(b) the trunk committed the very file the folder carried as new: the
    detach would fail 'untracked working tree files would be overwritten'."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "same bytes\n")
    _carry(d, monkeypatch, repo, path)
    _git(repo, "add", NEW)
    _git(repo, "commit", "-q", "-m", "trunk now tracks the pack file")
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert _git(repo, "show", f"main:{NEW}") == "same bytes\n"


@pytest.mark.asyncio
async def test_a_manifest_path_missing_from_the_index_does_not_undo_the_release(
        daemon, repo, monkeypatch):
    """(c) one manifest `new` path no longer in the folder's index must not
    make the batch `update-index --no-skip-worktree` fail for all the others
    and leave their marks standing."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    other = ".claude/agents/zz-other.md"
    _write(repo, NEW, "one\n")
    _write(repo, other, "two\n")
    _carry(d, monkeypatch, repo, path)
    # `other` leaves the index and the disk behind the carry's back.
    _git(path, "update-index", "--no-skip-worktree", "--", other)
    _git(path, "rm", "--cached", "-q", "--", other)
    os.unlink(os.path.join(path, other))
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert not os.path.exists(path)


@pytest.mark.asyncio
async def test_an_edited_carried_copy_refuses_and_nothing_is_touched(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    manifest = _carry(d, monkeypatch, repo, path)
    _write(path, NEW, "edited by the agent\n")
    old = _rev(repo)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.CARRIED_COPY_EDITED_REFUSAL
    assert _rev(repo) == old
    assert open(os.path.join(path, NEW)).read() == "edited by the agent\n"
    assert os.path.exists(manifest)
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() \
        == card["worktree_branch"]


@pytest.mark.asyncio
async def test_a_carried_copy_the_branch_since_committed_does_not_stop_the_merge(
        daemon, repo, monkeypatch):
    """28 Nov 2026: the card's run edited a carried tracked file, the
    release un-marked it (`_unskip_edited_pack_copies`), and the run then
    committed it. The folder is clean, but the manifest still holds the
    carried bytes: every merge refused as "changes that were not committed"
    and Review & merge was offered again forever."""
    d, store = daemon
    _write(repo, TRACKED, "v1\n")
    _git(repo, "add", TRACKED)
    _git(repo, "commit", "-q", "-m", "pack file")
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, TRACKED, "v2 uncommitted\n")
    manifest = _carry(d, monkeypatch, repo, path)
    _write(path, TRACKED, "the branch's own version\n")
    assert d._unskip_edited_pack_copies(
        repo, path, d._pack_card_id(path)) == [TRACKED]
    _git(path, "commit", "-q", "-am", "branch commits the file")
    assert _git(path, "status", "--porcelain") == ""
    assert os.path.exists(manifest)
    # The main checkout's pack update was committed meanwhile, so only the
    # folder's stale manifest row is left to stand in the way.
    _git(repo, "checkout", "-q", "--", TRACKED)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "merged", got["merge_note"]
    assert _git(repo, "show", f"main:{TRACKED}") \
        == "the branch's own version\n"


@pytest.mark.asyncio
async def test_releasing_the_carry_never_stages_a_deletion_of_a_head_path(
        daemon, repo, monkeypatch):
    """A manifest row marked new whose path this HEAD tracks is a tracked
    path: it goes back to HEAD, it is never `rm --cached`."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(path, NEW, "on the branch\n")
    _git(path, "add", NEW)
    _git(path, "commit", "-q", "-m", "branch tracks it")
    with open(worktrees.pack_manifest_path(repo, d._pack_card_id(path)),
              "w") as handle:
        handle.write(worktrees.manifest_text([{
            "path": NEW, "kind": "new",
            "sha256": hashlib.sha256(b"on the branch\n").hexdigest()}]))
    assert d._merge_uncarry_sync(repo, path) == ""
    assert _git(path, "diff", "--cached", "--name-status") == ""
    assert _git(path, "status", "--porcelain") == ""
    assert open(os.path.join(path, NEW)).read() == "on the branch\n"


@pytest.mark.asyncio
async def test_a_fix_helper_opens_on_a_folder_with_the_carry_released(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _write(repo, NEW, "carried\n")
    _carry(d, monkeypatch, repo, path)
    store.record_merge(card["id"], "conflict", "Merge needs you: x.")
    ok, detail = await d.fix_merge_card(card["id"])
    assert ok, detail
    assert _git(path, "ls-files", "-t", "--", NEW) == ""
    assert not os.path.exists(os.path.join(path, NEW))


@pytest.mark.asyncio
async def test_a_merging_card_cannot_be_started_or_moved_out_of_done(
        daemon, repo, monkeypatch):
    d, store = daemon
    opened: list = []
    _stub_spawn(d, monkeypatch, repo, opened)
    card = await _done_card(d, store, repo)
    d._merging = {card["id"]: {"root": repo, "since": time.time(),
                               "token": "t"}}
    got, detail = await d.update_card(card["id"], {"column_name": "backlog"})
    assert got is None and detail == merges.MOVE_WHILE_MERGING_REFUSAL
    got, detail = await d.reorder_card(card["id"], "in_progress", "")
    assert got is None and detail == merges.MOVE_WHILE_MERGING_REFUSAL
    got, detail = await d.reset_card(card["id"], {"column_name": "backlog"})
    assert got is None and detail == merges.MOVE_WHILE_MERGING_REFUSAL
    assert store.get(card["id"])["column_name"] == "done"
    # A field save that does not leave Done is not a move.
    got, _ = await d.update_card(card["id"], {"title": "renamed"})
    assert got is not None
    # And Start on its folder is refused in words.
    store.update(card["id"], {"column_name": "backlog", "session_id": "",
                              "link_state": ""}, bump=False)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert (ok, detail) == (False, merges.START_WHILE_MERGING_REFUSAL)
    assert opened == []
    d._merging = {}


@pytest.mark.asyncio
async def test_a_folder_left_detached_and_clean_is_put_back_on_its_branch(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _git(path, "checkout", "-q", "--detach")
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"
    assert await d._reusable_worktree(store.get(card["id"])) == path
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() \
        == card["worktree_branch"]
    # A folder a merge is working in is left alone.
    _git(path, "checkout", "-q", "--detach")
    d._merging = {card["id"]: {"root": repo, "since": time.time(),
                               "token": "t"}}
    assert await d._reusable_worktree(store.get(card["id"])) == path
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"
    d._merging = {}
    # And so is a detached folder with uncommitted work.
    with open(os.path.join(path, "stray.txt"), "w") as handle:
        handle.write("x\n")
    assert await d._reusable_worktree(store.get(card["id"])) == path
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"


@pytest.mark.asyncio
async def test_the_main_checkout_answers_must_agree_or_nothing_moves(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    old = _rev(repo)
    real = d._run_git

    async def flaky(argv, root, **kw):
        if "symbolic-ref" in argv and "HEAD" in argv:
            return False, b"", "git failed"
        return await real(argv, root, **kw)

    monkeypatch.setattr(d, "_run_git", flaky)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.ROOT_UNSURE_REFUSAL
    assert _rev(repo) == old
    # A genuinely detached root agrees with the list and takes update-ref.
    monkeypatch.setattr(d, "_run_git", real)
    _git(repo, "checkout", "-q", "--detach")
    ok, _ = await _merge(d, card["id"])
    assert ok
    assert store.get(card["id"])["merge_state"] == "merged"
    assert _rev(repo, "main") != old


@pytest.mark.asyncio
async def test_merge_offered_is_published_from_the_gate_without_the_busy_rungs(
        daemon, repo, monkeypatch):
    d, store = daemon

    def offered(card_id):
        snap = d._decorate_card_for_snapshot(
            d._trim_card_for_snapshot(store.get(card_id)), {})
        return snap.get("merge_offered")

    ok_card = await _done_card(d, store, repo, "fine", file="a1.txt")
    assert offered(ok_card["id"]) is True
    failed = await _done_card(d, store, repo, "failed", file="a2.txt",
                              check=False)
    await _settle_checks(d, store, failed["id"], repo, outcome="failed",
                         folder="2026-10-03-bad")
    assert offered(failed["id"]) is False
    # Cached by the file's mtime: a rewritten file is read again.
    path = store.get(failed["id"])["manual_check_path"]
    with open(path) as handle:
        text = handle.read()
    with open(path, "w") as handle:
        handle.write(text.replace("Status:** failed", "Status:** passed")
                     + "\n<!-- edited -->\n")
    assert offered(failed["id"]) is True
    openc = await _done_card(d, store, repo, "open", file="a3.txt", check=False)
    store.update(openc["id"], {"column_name": "in_progress"}, bump=False)
    store.bind_session(openc["id"], "s3")
    cp = os.path.join(repo, "manual-check", "2026-10-03-o", "check.md")
    os.makedirs(os.path.dirname(cp), exist_ok=True)
    with open(cp, "w") as handle:
        handle.write(_check_text())
    store.flag_manual(openc["id"], "s3", STEPS, os.path.realpath(cp))
    store.update(openc["id"], {"column_name": "done", "link_state": "ended"},
                 bump=False)
    assert offered(openc["id"]) is False
    # Busy rungs do not unpublish it; a merge running does.
    d._agents_snapshot_cache = _inside_row(ok_card["worktree_path"])
    assert offered(ok_card["id"]) is True
    d._merging = {ok_card["id"]: {"root": repo, "since": time.time(),
                                  "token": "t"}}
    assert offered(ok_card["id"]) is False
    d._merging = {}
    # Only a Done card with a branch carries the key at all.
    plain = _make(store, repo, column_name="backlog")
    assert offered(plain["id"]) is None


@pytest.mark.asyncio
async def test_a_folder_that_cannot_go_back_says_detached_and_offers_no_fix(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo, file="a.txt", text="branch\n")
    with open(os.path.join(repo, "a.txt"), "w") as handle:
        handle.write("main edit\n")
    _git(repo, "commit", "-q", "-am", "main edit")

    async def refuse(path, branch):
        return False

    monkeypatch.setattr(d, "_merge_back_to_branch", refuse)
    ok, _ = await _merge(d, card["id"])
    assert ok
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"].startswith(
        "The merge stopped, and Dark Army could not put this card's folder")
    assert not merges.FIX_STATES.count(got["merge_state"])


@pytest.mark.asyncio
async def test_expected_tip_is_checked_again_when_the_task_runs(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    old = _rev(repo)
    await d._merge_run(card["id"], repo, "0" * 40)
    got = store.get(card["id"])
    assert got["merge_state"] == "blocked"
    assert got["merge_note"] == merges.TIP_CHANGED_REFUSAL
    assert _rev(repo) == old
    # The right tip goes through the same door.
    tip = _rev(repo, card["worktree_branch"])
    await d._merge_run(card["id"], repo, tip)
    assert store.get(card["id"])["merge_state"] == "merged"


@pytest.mark.asyncio
async def test_a_present_expected_tip_must_be_a_whole_hash(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    for bad in ("", "abc", "A" * 40, "not a tip", 7):
        ok, detail = await d.merge_card(card["id"], expected_tip=bad)
        assert (ok, detail) == (False, merges.TIP_CHANGED_REFUSAL), bad
    assert d._merging == {}
    ok, detail = await d.merge_card(card["id"], expected_tip=None)
    assert (ok, detail) == (True, merges.MERGING_NOTE)
    await _settle(d)


@pytest.mark.asyncio
async def test_a_branch_checked_out_elsewhere_is_never_deleted(
        daemon, repo, tmp_path, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    _git(repo, "worktree", "add", "-q", "--detach", str(tmp_path / "other"))
    # Keep the card's folder (a stray file) so the branch stays in use there.
    with open(os.path.join(card["worktree_path"], "stray.txt"), "w") as fh:
        fh.write("x\n")
    ok = await d._merge_delete_branch(
        repo, card["worktree_branch"], _rev(repo, card["worktree_branch"]),
        "main")
    assert ok is False
    assert card["worktree_branch"] in _git(repo, "branch", "--list")


@pytest.mark.asyncio
async def test_a_detached_folder_mid_rebase_or_merge_is_left_alone(
        daemon, repo, monkeypatch):
    d, store = daemon
    card = await _done_card(d, store, repo)
    path = card["worktree_path"]
    _git(path, "checkout", "-q", "--detach")
    git_dir = _git(path, "rev-parse", "--git-dir").strip()
    marker = os.path.join(path, git_dir, "rebase-merge")
    os.makedirs(marker)
    assert await d._reusable_worktree(store.get(card["id"])) == path
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"
    os.rmdir(marker)
    assert await d._reusable_worktree(store.get(card["id"])) == path
    assert _git(path, "rev-parse", "--abbrev-ref", "HEAD").strip() \
        == card["worktree_branch"]


@pytest.mark.asyncio
async def test_a_fixer_that_says_merge_ready_is_closed_once(
        daemon, repo, monkeypatch):
    """A Fix helper that ends on `## Merge ready` and sits idle in its
    terminal kept the card on FIXING… for ever: its open terminal is the
    whole of `merge_fix_running`. The agents push closes it, once; a
    running one, a `## Merge needs you` one and one holding a question are
    left alone."""
    d, store = daemon
    card = await _done_card(d, store, repo)
    store.record_merge(card["id"], "conflict", "Merge needs you: stopped.")
    cid = card["id"]
    path = store.get(cid)["worktree_path"]
    closed: list = []

    async def fake_close(sid, **kw):
        closed.append((sid, kw))
        return True, ""

    monkeypatch.setattr(d, "close_session_terminal", fake_close)
    ready = "Resolved and committed.\n\n## Merge ready"
    d._agents_snapshot_cache = {
        "running": [_fixer_row("s-run", cid, path, ready)],
        "waiting": [
            _fixer_row("s-ready", cid, path, ready),
            _fixer_row("s-needs", cid, path, "## Merge needs you\nREADME"),
            _fixer_row("s-asks", cid, path, ready,
                       questions=[{"question": "which?"}]),
            {**_fixer_row("s-other", cid, path, ready),
             "origin_by": "card-review-merge"},
        ],
    }
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(cid)), {})
    assert snap["merge_fix_running"] is True

    await d._close_ready_merge_fixers()
    assert closed == [("s-ready", {"check_stopped": False})]
    # Tried once: a second push does not close it again.
    await d._close_ready_merge_fixers()
    assert len(closed) == 1
    # Once it has gone, FIXING… is over.
    d._agents_snapshot_cache = {}
    snap = d._decorate_card_for_snapshot(
        d._trim_card_for_snapshot(store.get(cid)), {})
    assert "merge_fix_running" not in snap


def test_merge_ready_reads_the_last_heading_only():
    ready = BobDaemon._merge_fix_ready
    assert ready("text\n\n## Merge ready")
    assert ready("## Merge ready\n")
    assert not ready("## Merge ready\nthen\n## Merge needs you\nREADME")
    assert not ready("I will end with ## Merge ready")
    assert not ready("")
