"""DELETE on the Worktrees screen must not dead-end on Dark Army's own
ignore block.

A card folder's carried `.gitignore` can stop matching its pack record; the
release then un-marks it and `git worktree remove` (never `--force`) refuses
with nothing the person can do from the screen. When the only difference
from the committed copy is Dark Army's managed block, the committed copy is
put back first; any other difference is still left for git to refuse.
"""

import subprocess
from types import SimpleNamespace

import pytest

from dark_army_daemon import worktrees
from dark_army_daemon.daemon_board import BoardVerbsMixin
from dark_army_menubar import pack_gitignore

COMMITTED = "node_modules/\n*.log\n"
BLOCK = "\n# managed by Dark Army\n.env.*\n!.env.example\n/.worktrees/\n"


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@pytest.fixture
def card_folder(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / ".gitignore").write_text(COMMITTED)
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "first")
    folder = root / ".worktrees" / "card-0a854ab4"
    _git(root, "worktree", "add", "-q", "-b", "card/0a854ab4", str(folder))
    return root, folder


def _daemon():
    stub = SimpleNamespace()
    stub._git_blocking = (
        lambda *a, **k: BoardVerbsMixin._git_blocking(stub, *a, **k))
    return stub


def _remove(root, folder):
    return subprocess.run(
        worktrees.argv_worktree_remove(str(root), str(folder)), cwd=root,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def test_header_matches_the_pack_writer():
    assert worktrees.MANAGED_IGNORE_HEADER == pack_gitignore.HEADER


def test_only_the_block_is_ours():
    assert worktrees.only_managed_ignore_block(COMMITTED + BLOCK, COMMITTED)
    assert not worktrees.only_managed_ignore_block(COMMITTED, COMMITTED)
    assert not worktrees.only_managed_ignore_block(
        COMMITTED + "secret.txt\n", COMMITTED)
    assert not worktrees.only_managed_ignore_block(
        COMMITTED + BLOCK + "\nsecret.txt\n", COMMITTED)
    assert not worktrees.only_managed_ignore_block(
        COMMITTED.replace("*.log", "*.tmp") + BLOCK, COMMITTED)


def test_dark_army_block_alone_no_longer_blocks_delete(card_folder):
    root, folder = card_folder
    (folder / ".gitignore").write_text(COMMITTED + BLOCK)
    assert not _remove(root, folder), "the dead end this test guards"
    assert BoardVerbsMixin._restore_managed_ignore(_daemon(), str(folder))
    assert (folder / ".gitignore").read_text() == COMMITTED
    assert _remove(root, folder)
    assert not folder.exists()


def test_an_agents_edit_still_keeps_the_folder(card_folder):
    root, folder = card_folder
    edited = COMMITTED + "secret.txt\n" + BLOCK
    (folder / ".gitignore").write_text(edited)
    assert not BoardVerbsMixin._restore_managed_ignore(_daemon(), str(folder))
    assert (folder / ".gitignore").read_text() == edited
    assert not _remove(root, folder)


def test_a_linked_gitignore_is_never_touched(card_folder, tmp_path):
    root, folder = card_folder
    outside = tmp_path / "elsewhere"
    outside.write_text(COMMITTED + BLOCK)
    (folder / ".gitignore").unlink()
    (folder / ".gitignore").symlink_to(outside)
    assert not BoardVerbsMixin._restore_managed_ignore(_daemon(), str(folder))
    assert outside.read_text() == COMMITTED + BLOCK
