"""The copy-on-write copies of a new card folder
(`docs/card-worktrees.md`, *The copy-on-write copies*;
`plans/2026-12-05-clone-copy-heavy-folders.md`).

`test_dispatch_worktree.py`'s seam, its fixtures copied rather than imported:
a real `BoardStore`, `dispatch.spawn_local` stubbed to record where the
terminal would open, and a real git repository under `tmp_path`, so every
`git check-ignore` and `git worktree` call Dark Army makes is a real one.
`clone_path` is real unless a case stubs it.
"""

import asyncio
import errno
import os
import shutil
import subprocess
import time

import pytest

from dark_army_daemon import (daemon_board, dispatch, trust_marks, work_record,
                               worktrees)
from dark_army_daemon.board import BoardStore
from dark_army_daemon.daemon import BobDaemon
from tests import slow_tier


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
                          stderr=subprocess.PIPE, env=work_record.git_env())
    assert done.returncode == 0, done.stderr
    return done.stdout.decode()


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory):
    slow_tier.note("git_template")
    root = tmp_path_factory.mktemp("worktree-copies-template") / "proj"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "core.trustctime", "false")
    _git(root, "config", "core.checkStat", "minimal")
    # No detached `git maintenance run` racing the copy (`test_merge_card`).
    _git(root, "config", "maintenance.auto", "false")
    (root / "a.txt").write_text("one\n")
    (root / ".gitignore").write_text("node_modules/\n.env*\nscout/\n"
                                     "pkgs/*/node_modules/\n.dark-army/\n")
    _git(root, "add", "a.txt", ".gitignore")
    _git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path, _template_repo):
    root = tmp_path / "proj"
    shutil.copytree(_template_repo, root, symlinks=True)
    return os.path.realpath(root)


def _trust(monkeypatch, tmp_path, root):
    import json
    path = tmp_path / "claude.json"
    path.write_text(json.dumps({"projects": {
        str(root): {"hasTrustDialogAccepted": True}}}))
    monkeypatch.setattr(trust_marks, "CLAUDE_CONFIG_PATH", path)
    monkeypatch.setattr(trust_marks, "CODEX_CONFIG_PATH",
                        tmp_path / "no-codex.toml")


def _script(root, body: str) -> str:
    script = os.path.join(root, worktrees.SETUP_SCRIPT)
    os.makedirs(os.path.dirname(script), exist_ok=True)
    with open(script, "w") as handle:
        handle.write(body)
    os.chmod(script, 0o644)
    return script


def _listing(root, text: str, mode: int = 0o600) -> str:
    path = os.path.join(root, worktrees.COPY_LIST)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as handle:
        handle.write(text)
    os.chmod(path, mode)
    return path


def _put(root, rel: str, text: str = "x\n") -> str:
    full = os.path.join(root, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as handle:
        handle.write(text)
    return full


def _make(store, root, **kw):
    fields = {"title": "do the thing", "project": "bob", "root": str(root),
              "prompt": "go", "tool": "claude", "column_name": "backlog"}
    fields.update(kw)
    card, detail = store.create(fields)
    assert card is not None, detail
    time.sleep(0.002)
    return card


def _stub(d, monkeypatch, root, opened):
    monkeypatch.setattr(d, "_known_project_roots", lambda: {str(root)})
    monkeypatch.setattr(dispatch, "resolve_executable",
                        lambda tool: "/bin/claude")

    async def accept(spawn_root, argv, name, **kw):
        opened.append({"root": spawn_root, "argv": list(argv), "kw": dict(kw)})
        return True, "opened", None

    monkeypatch.setattr(dispatch, "spawn_local", accept)


async def _settle(d):
    for _ in range(20):
        tasks = [t for t in (getattr(d, "_worktree_tasks", None) or set())
                 if not t.done()]
        if not tasks:
            return
        await asyncio.gather(*tasks, return_exceptions=True)


async def _release_ended(d, seconds: float = 60.0):
    """Wait for the real end of a release: its task done and nothing of it
    queued again. By the clock, since a round deferred while the card's work
    record is still being read can pass at once (`test_dispatch_worktree`)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        await d._kick_worktree_releases()
        task = getattr(d, "_worktree_release_task", None)
        if task is not None:
            await task
        if not (getattr(d, "_worktree_release_queue", None)
                or getattr(d, "_worktree_orphans", None)):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the release never ended")


def _disk(monkeypatch, kinds):
    def fake(path):
        return kinds.get(str(path), "apfs")

    monkeypatch.setattr(daemon_board, "setup_volume_type", fake)


def _clones(monkeypatch):
    """Record every `clone_path` call and still make it."""
    calls: list = []
    real = daemon_board.clone_path

    def spy(src, dst):
        calls.append((src, dst))
        return real(src, dst)

    monkeypatch.setattr(daemon_board, "clone_path", spy)
    return calls


async def _start(d, store, repo, monkeypatch, **kw):
    """Press Start and wait for the preparation: `(card, opened)`."""
    opened: list = []
    _stub(d, monkeypatch, repo, opened)
    card = _make(store, repo, **kw)
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    assert detail == worktrees.PREPARING_NOTE, detail
    await _settle(d)
    return card, opened


def _log(repo, card) -> str:
    path = worktrees.copy_log_path(repo, card["id"])
    with open(path) as handle:
        return handle.read()


def _wt(repo, card) -> str:
    return worktrees.worktree_dir(repo, card["id"])


# --- the copies ----------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_listed_dependency_folder_is_there_before_the_setup_script_runs(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _put(repo, "node_modules/pkg/index.js", "module.exports = 1\n")
    _listing(repo, "# the packages\nnode_modules\n")
    _script(repo, "test -f node_modules/pkg/index.js || exit 7\n")
    card, opened = await _start(d, store, repo, monkeypatch)
    path = _wt(repo, card)
    assert store.get(card["id"])["dispatch_error"] == ""
    assert len(opened) == 1 and opened[0]["kw"]["cwd"] == path
    with open(os.path.join(path, "node_modules/pkg/index.js")) as handle:
        assert handle.read() == "module.exports = 1\n"
    assert "copied node_modules" in _log(repo, card)


@pytest.mark.asyncio
async def test_a_change_in_the_copy_leaves_the_main_checkout_alone(
        daemon, repo, monkeypatch):
    d, store = daemon
    main_file = _put(repo, "node_modules/pkg/index.js", "main\n")
    _listing(repo, "node_modules\n")
    card, _opened = await _start(d, store, repo, monkeypatch)
    copy = os.path.join(_wt(repo, card), "node_modules/pkg/index.js")
    with open(copy, "w") as handle:
        handle.write("changed in the card\n")
    with open(main_file) as handle:
        assert handle.read() == "main\n"
    assert os.stat(main_file).st_ino != os.stat(copy).st_ino


@pytest.mark.asyncio
async def test_no_list_copies_nothing(daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    clones = _clones(monkeypatch)
    card, opened = await _start(d, store, repo, monkeypatch)
    assert len(opened) == 1
    assert not os.path.exists(os.path.join(_wt(repo, card), "node_modules"))
    assert clones == []
    assert not os.path.exists(worktrees.copy_log_path(repo, card["id"]))


@pytest.mark.asyncio
async def test_an_ignored_env_file_travels_only_when_listed(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, ".env", "SECRET=1\n")
    _put(repo, ".env.local", "SECRET=2\n")
    _listing(repo, ".env\n")
    card, _opened = await _start(d, store, repo, monkeypatch)
    path = _wt(repo, card)
    assert os.path.isfile(os.path.join(path, ".env"))
    assert not os.path.exists(os.path.join(path, ".env.local"))


@pytest.mark.asyncio
async def test_a_tracked_or_unignored_entry_is_skipped_and_the_branch_stays_clean(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "kept/a.txt")
    _git(repo, "add", "kept/a.txt")
    _git(repo, "commit", "-q", "-m", "track kept")
    _put(repo, "notes/n.txt")
    _listing(repo, "kept\nnotes\n")
    card, opened = await _start(d, store, repo, monkeypatch)
    log = _log(repo, card)
    assert "skipped kept: tracked by git" in log
    assert "skipped notes: not ignored by git in the project" in log
    assert len(opened) == 1
    path = _wt(repo, card)
    assert not os.path.exists(os.path.join(path, "notes"))
    assert _git(path, "status", "--porcelain") == ""


@pytest.mark.asyncio
async def test_an_entry_ignored_in_main_but_not_on_the_base_is_skipped(
        daemon, repo, monkeypatch):
    d, store = daemon
    with open(os.path.join(repo, ".gitignore"), "a") as handle:
        handle.write("build/\n")
    _put(repo, "build/out.o")
    _listing(repo, "build\n")
    card, _opened = await _start(d, store, repo, monkeypatch)
    assert "skipped build: not ignored in this card's folder" in _log(repo, card)
    assert not os.path.exists(os.path.join(_wt(repo, card), "build"))


@pytest.mark.asyncio
async def test_links_are_never_cloned_or_followed(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    outside = tmp_path / "outside"
    (outside / "x" / "node_modules").mkdir(parents=True)
    (outside / "x" / "node_modules" / "f.js").write_text("x\n")
    # A listed link, a link above a glob and a folder the base commits as a
    # link while the main checkout holds a real one.
    os.symlink(str(outside / "x" / "node_modules"),
               os.path.join(repo, "node_modules"))
    os.symlink(str(outside), os.path.join(repo, "pkgs"))
    os.makedirs(os.path.join(repo, "libs"))
    _put(repo, "libs/keep.txt")
    os.symlink("libs", os.path.join(repo, "vendor"))
    _git(repo, "add", "libs/keep.txt", "vendor")
    _git(repo, "commit", "-q", "-m", "vendor is a link")
    os.unlink(os.path.join(repo, "vendor"))
    _put(repo, "vendor/cache/c.bin")
    with open(os.path.join(repo, ".gitignore"), "a") as handle:
        handle.write("cache/\n")
    _listing(repo, "node_modules\npkgs/*/node_modules\nvendor/cache\n")
    clones = _clones(monkeypatch)
    card, opened = await _start(d, store, repo, monkeypatch)
    log = _log(repo, card)
    assert not [x for x in log.splitlines() if x.startswith("copied ")]
    assert "skipped node_modules: is a link" in log
    assert clones == []
    assert len(opened) == 1
    path = _wt(repo, card)
    assert not os.path.exists(os.path.join(path, "pkgs"))
    assert not os.path.exists(os.path.join(path, "libs", "cache"))
    assert not os.path.exists(str(tmp_path / "outside" / "libs"))


@pytest.mark.asyncio
async def test_reserved_and_crew_entries_are_refused(daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, ".dark-army/key", "secret\n")
    _put(repo, ".claude/settings.local.json", "{}\n")
    _put(repo, "scout/report.md")
    _listing(repo, ".dark-army/key\n.git\n.claude\nscout\n")
    card, opened = await _start(d, store, repo, monkeypatch)
    log = _log(repo, card)
    for rel in (".dark-army/key", ".git", ".claude", "scout"):
        assert f"skipped {rel}: " in log
    assert not [x for x in log.splitlines() if x.startswith("copied ")]
    path = _wt(repo, card)
    assert not os.path.exists(os.path.join(path, ".dark-army"))
    assert not os.path.exists(os.path.join(path, "scout"))
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_tracked_list_refuses_the_start_before_any_folder_is_made(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n")
    _git(repo, "add", "-f", worktrees.COPY_LIST)
    _git(repo, "commit", "-q", "-m", "track the list")
    card, opened = await _start(d, store, repo, monkeypatch)
    error = store.get(card["id"])["dispatch_error"]
    assert error.startswith("Dark Army will not use ")
    assert worktrees.COPY_LIST in error
    assert opened == []
    assert not os.path.exists(_wt(repo, card))


@pytest.mark.asyncio
async def test_a_group_writable_list_refuses_the_start(daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n", mode=0o664)
    card, opened = await _start(d, store, repo, monkeypatch)
    assert store.get(card["id"])["dispatch_error"].startswith(
        "Dark Army will not use ")
    assert opened == []
    assert not os.path.exists(_wt(repo, card))


@pytest.mark.asyncio
async def test_a_non_apfs_disk_skips_the_copies_and_the_card_starts(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n")
    # Even a tracked list is not refused where it is never read.
    _git(repo, "add", "-f", worktrees.COPY_LIST)
    _git(repo, "commit", "-q", "-m", "track the list")
    _disk(monkeypatch, {repo: "hfs"})
    clones = _clones(monkeypatch)
    card, opened = await _start(d, store, repo, monkeypatch)
    assert store.get(card["id"])["dispatch_error"] == ""
    assert len(opened) == 1
    assert clones == []
    assert "not on an APFS disk" in _log(repo, card)


@pytest.mark.asyncio
async def test_a_failed_clone_never_falls_back_to_a_copy(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n")

    def boom(*_a, **_k):
        raise AssertionError("an ordinary copy was attempted")

    for name in ("copytree", "copy2", "copy", "copyfile"):
        monkeypatch.setattr(shutil, name, boom)
    real_run = subprocess.run

    def guarded(argv, *a, **k):
        assert os.path.basename(str(argv[0])) not in ("cp", "ditto", "rsync")
        return real_run(argv, *a, **k)

    monkeypatch.setattr(daemon_board.subprocess, "run", guarded)

    def partial(src, dst):
        os.makedirs(os.path.join(dst, "half"))
        return errno.ENOTSUP

    monkeypatch.setattr(daemon_board, "clone_path", partial)
    card, opened = await _start(d, store, repo, monkeypatch)
    assert not os.path.exists(os.path.join(_wt(repo, card), "node_modules"))
    assert "skipped node_modules: ENOTSUP" in _log(repo, card)
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_second_press_after_a_failed_setup_script_skips_what_is_already_there(
        daemon, repo, monkeypatch, tmp_path):
    d, store = daemon
    _trust(monkeypatch, tmp_path, repo)
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n")
    flag = tmp_path / "ran-once"
    _script(repo, f'[ -f "{flag}" ] && exit 0\ntouch "{flag}"\nexit 1\n')
    clones = _clones(monkeypatch)
    card, opened = await _start(d, store, repo, monkeypatch)
    assert "exit 1" in store.get(card["id"])["dispatch_error"]
    assert opened == []
    ok, detail = await d.dispatch_card(card["id"], allow_unplanned=True)
    await _settle(d)
    assert len(opened) == 1
    assert len(clones) == 1
    # Run again on the folder as it stands: nothing is cloned twice.
    path = _wt(repo, card)
    assert d._clone_listed_copies(repo, path, card["id"]) == ""
    # Everything was in place: the first report stands, no second diary line.
    assert "copied node_modules" in _log(repo, card)
    assert len(clones) == 1
    seen: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **fields: seen.append(kind))
    assert d._clone_listed_copies(repo, path, card["id"]) == ""
    assert seen == []


@pytest.mark.asyncio
async def test_a_done_card_with_cloned_packages_releases_its_folder(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\n")
    card, _opened = await _start(d, store, repo, monkeypatch)
    got = store.get(card["id"])
    path = got["worktree_path"]
    assert os.path.isfile(os.path.join(path, "node_modules/pkg/index.js"))
    store.update(card["id"], {"session_id": "s1", "link_state": "live",
                              "column_name": "done"}, bump=False)
    d._board_missing_since[card["id"]] = time.time() - 10_000
    d._reconcile_board({})
    await d._flush_work_records()
    await _release_ended(d)
    assert not os.path.exists(path)
    after = store.get(card["id"])
    assert after["worktree_path"] == ""
    assert worktrees.KEPT_NOTE not in str(after)


@pytest.mark.asyncio
async def test_more_than_the_cap_is_reported(daemon, repo, monkeypatch):
    d, store = daemon
    for number in range(70):
        _put(repo, f"pkgs/p{number:02d}/node_modules/f.js")
    _listing(repo, "pkgs/*/node_modules\n")
    card, opened = await _start(d, store, repo, monkeypatch)
    log = _log(repo, card)
    assert len([line for line in log.splitlines()
                if line.startswith("copied ")]) == worktrees.MAX_COPY_ENTRIES
    assert "skipped 6 more: more than 64 entries" in log
    assert len(opened) == 1


@pytest.mark.asyncio
async def test_a_list_that_is_too_long_is_skipped_and_a_bad_line_is_reported(
        daemon, repo, monkeypatch):
    d, store = daemon
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "# " + "x" * worktrees.MAX_COPY_LIST_BYTES + "\nnode_modules\n")
    card, opened = await _start(d, store, repo, monkeypatch)
    assert "skipped: the list is too long" in _log(repo, card)
    assert len(opened) == 1
    assert not os.path.exists(os.path.join(_wt(repo, card), "node_modules"))

    _listing(repo, "../outside\nnode_modules\n")
    other = _make(store, repo, title="second card")
    path = worktrees.worktree_dir(repo, other["id"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _git(repo, "worktree", "add", "-q", "-b", "card/second", path, "main")
    assert d._clone_listed_copies(repo, path, other["id"]) == ""
    log = _log(repo, other)
    assert "skipped '../outside'" in log
    assert "copied node_modules" in log


@pytest.mark.asyncio
async def test_the_diary_line_counts_what_was_copied(daemon, repo, monkeypatch):
    d, store = daemon
    seen: list = []
    monkeypatch.setattr(d, "_log_event",
                        lambda kind, **fields: seen.append((kind, fields)))
    _put(repo, "node_modules/pkg/index.js")
    _listing(repo, "node_modules\nnotes\n")
    await _start(d, store, repo, monkeypatch)
    seeded = [fields for kind, fields in seen if kind == "card_seeded"]
    assert len(seeded) == 1
    assert seeded[0]["detail"] == {"count": 1, "skipped": 1,
                                   "status": "copied"}


def test_clone_path_clones_a_folder_on_this_disk(tmp_path):
    src = tmp_path / "src"
    (src / "inner").mkdir(parents=True)
    (src / "inner" / "f.txt").write_text("hello\n")
    dst = tmp_path / "dst"
    assert daemon_board.clone_path(str(src), str(dst)) == 0
    assert (dst / "inner" / "f.txt").read_text() == "hello\n"
    assert daemon_board.clone_path(str(src), str(dst)) == errno.EEXIST
