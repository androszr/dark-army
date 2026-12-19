"""`_main_checkout` agrees with git itself, in a real linked worktree.

The file-only cases live in `test_docs_current.py`; this one spawns `git`, so
the whole module is in the slow tier (`slow_tier.SLOW_MODULES`).
"""

import subprocess
from pathlib import Path

import pytest

from tests.test_docs_current import _main_checkout


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        cwd=cwd, capture_output=True, text=True,
    )


@pytest.fixture
def main_repo(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    assert _git(main, "init", "-q").returncode == 0
    (main / "f.txt").write_text("x")
    _git(main, "add", "f.txt")
    assert _git(main, "commit", "-qm", "c").returncode == 0
    return main


def test_a_linked_worktree_resolves_to_the_main_tree(main_repo, tmp_path):
    wt = tmp_path / "wt"
    assert _git(main_repo, "worktree", "add", "-q", "--detach", str(wt)).returncode == 0
    assert _main_checkout(wt) == main_repo.resolve()
    assert _main_checkout(main_repo) == main_repo


def test_a_relative_gitdir_resolves_to_the_main_tree(main_repo, tmp_path):
    wt = tmp_path / "wt-rel"
    out = _git(main_repo, "-c", "worktree.useRelativePaths=true",
               "worktree", "add", "-q", "--detach", str(wt))
    if out.returncode != 0:
        pytest.skip(f"this git rejects worktree.useRelativePaths: {out.stderr.strip()}")
    assert _main_checkout(wt) == main_repo.resolve()
