"""`git_fingerprint`: equal while nothing git records moved, different the
moment a commit, a branch, a tag or a checkout does — against real git."""

import os
import subprocess

from dark_army_daemon import git_fingerprint as gf


def _git(root, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@e.x",
               GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@e.x")
    subprocess.run(["git", *args], cwd=str(root), check=True, env=env,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _repo(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a").write_text("1\n")
    _git(root, "add", "a")
    _git(root, "commit", "-q", "-m", "one")
    return root


def test_unchanged_repo_and_working_tree_edits_keep_the_print(tmp_path):
    root = _repo(tmp_path)
    p = gf.fingerprint(str(root))
    assert p is not None
    assert gf.fingerprint(str(root)) == p
    (root / "a").write_text("edited\n")          # working tree only
    (root / "new").write_text("x\n")
    subprocess.run(["git", "status", "--porcelain"], cwd=root, check=True,
                   env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"),
                   stdout=subprocess.DEVNULL)
    assert gf.fingerprint(str(root)) == p


def test_commit_branch_tag_and_checkout_move_the_print(tmp_path):
    root = _repo(tmp_path)
    steps = [
        lambda: (_git(root, "commit", "-q", "--allow-empty", "-m", "two")),
        lambda: _git(root, "branch", "card/x"),
        lambda: _git(root, "tag", "v1.0.0"),
        lambda: _git(root, "checkout", "-q", "card/x"),
        lambda: _git(root, "remote", "add", "origin", "/nowhere"),
    ]
    p = gf.fingerprint(str(root))
    for step in steps:
        step()
        q = gf.fingerprint(str(root))
        assert q != p
        p = q


def test_a_branch_that_is_not_checked_out_moving_moves_the_print(tmp_path):
    root = _repo(tmp_path)
    _git(root, "branch", "side")
    p = gf.fingerprint(str(root))
    _git(root, "update-ref", "refs/heads/side", "HEAD")   # same hash
    _git(root, "commit", "-q", "--allow-empty", "-m", "two")
    p = gf.fingerprint(str(root))
    _git(root, "update-ref", "refs/heads/side", "HEAD")   # side moves
    assert gf.fingerprint(str(root)) != p


def test_a_linked_worktree_is_read_through_its_gitdir(tmp_path):
    root = _repo(tmp_path)
    wt = tmp_path / "wt"
    _git(root, "worktree", "add", "-q", str(wt), "-b", "card/y")
    p = gf.fingerprint(str(wt))
    assert p is not None
    _git(wt, "commit", "-q", "--allow-empty", "-m", "in worktree")
    assert gf.fingerprint(str(wt)) != p


def test_not_a_repo_is_none(tmp_path):
    assert gf.fingerprint(str(tmp_path)) is None
