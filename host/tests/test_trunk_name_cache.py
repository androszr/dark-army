"""The trunk's name is remembered while the repository's refs stand still.

`BobDaemon._merge_trunk_sync` is asked by fourteen callers — once per card on
a merge and on the worktrees page — and each read is two or three git
processes. It keeps a found name per project under the `.git` fingerprint and
asks git again the moment a ref moves.
"""

from __future__ import annotations

from dark_army_daemon import cpu_watch, dispatch

from tests.test_review_run_api import (  # noqa: F401 — fixtures
    _git, daemon, project)


def _spy_git(daemon, monkeypatch):
    asked = []
    real = daemon._git_blocking

    def spy(argv, root, **kw):
        asked.append(cpu_watch.spawn_label(argv))
        return real(argv, root, **kw)
    monkeypatch.setattr(daemon, "_git_blocking", spy)
    return asked


def test_an_unmoved_repository_answers_the_trunk_without_git(
        daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    asked = _spy_git(daemon, monkeypatch)
    assert daemon._merge_trunk_sync(root) == "main"
    first = len(asked)
    assert first >= 2
    assert daemon._merge_trunk_sync(root) == "main"
    assert daemon._merge_trunk_sync(root) == "main"
    assert len(asked) == first


def test_a_moved_ref_asks_git_again(daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    assert daemon._merge_trunk_sync(root) == "main"
    # The trunk goes away under a new name: the remembered answer must not.
    _git(project, "branch", "-q", "-m", "main", "trunk")
    _git(project, "remote", "set-head", "origin", "-d")
    asked = _spy_git(daemon, monkeypatch)
    # The only branch is the trunk whatever its name.
    assert daemon._merge_trunk_sync(root) == "trunk"
    assert asked


def test_no_trunk_is_never_remembered(daemon, project, monkeypatch):
    root = dispatch.normalise_root(str(project))
    _git(project, "branch", "-q", "-m", "main", "trunk")
    _git(project, "remote", "set-head", "origin", "-d")
    _git(project, "branch", "-q", "other")  # two, and none called main
    assert daemon._merge_trunk_sync(root) == ""
    asked = _spy_git(daemon, monkeypatch)
    assert daemon._merge_trunk_sync(root) == ""
    assert asked


def test_a_folder_that_is_no_repository_is_never_remembered(
        daemon, tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    daemon._merge_trunk_sync(str(plain))
    assert not (getattr(daemon, "_trunk_names", None) or {})
