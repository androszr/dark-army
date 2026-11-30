"""The Files view's read (`project_git`): a project checkout's own branch,
changed files with counts, the last commits and one file's diff by index —
over a real git repository and a real `BoardStore`-less daemon."""

import os
import subprocess

import pytest

from dark_army_daemon import enrollment, merges, project_git
from dark_army_daemon.daemon import BobDaemon


def _git(root, *args):
    done = subprocess.run(["git", *args], cwd=str(root), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=merges.merge_env())
    assert done.returncode == 0, done.stderr
    return done.stdout.decode()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "trains"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    (root / "a.txt").write_text("one\ntwo\n")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "first commit")
    real = os.path.realpath(root)
    monkeypatch.setattr(enrollment, "enrolled_roots", lambda: {real})
    return real


@pytest.fixture
def daemon(tmp_path):
    return BobDaemon(sessions_path=tmp_path / "sessions.json")


def test_a_clean_checkout_reads_its_branch_and_commits(daemon, repo):
    page = daemon._project_git_sync(repo)
    assert set(page) == set(project_git.PAGE_KEYS)
    assert page["available"] and page["branch"] == "main"
    assert page["clean"] and page["files"] == []
    assert page["commits"][0]["subject"] == "first commit"
    assert page["project"] == "trains"


def test_changes_are_listed_and_a_diff_is_read_by_index(daemon, repo):
    with open(os.path.join(repo, "a.txt"), "a") as handle:
        handle.write("three\n")
    with open(os.path.join(repo, "new.md"), "w") as handle:
        handle.write("hello\n")
    page = daemon._project_git_sync(repo)
    by_path = {f["path"]: f for f in page["files"]}
    assert by_path["a.txt"]["word"] == "modified"
    assert (by_path["a.txt"]["added"], by_path["a.txt"]["removed"]) == (1, 0)
    assert by_path["new.md"]["word"] == "untracked"
    diff = daemon._project_git_diff_sync(repo, by_path["a.txt"]["index"])
    assert set(diff) == set(project_git.DIFF_KEYS)
    assert diff["available"] and "+three" in diff["text"]
    new = daemon._project_git_diff_sync(repo, by_path["new.md"]["index"])
    assert new["available"] and "+hello" in new["text"]
    gone = daemon._project_git_diff_sync(repo, 99)
    assert not gone["available"] and gone["reason"] == project_git.NO_SUCH_FILE_REASON


def test_a_folder_that_is_not_enrolled_is_refused(daemon, repo, tmp_path):
    page = daemon._project_git_sync(str(tmp_path))
    assert not page["available"]
    assert page["reason"] == project_git.NOT_ENROLLED_REASON


def test_the_branch_header_parses_upstream_counts():
    info = project_git.parse_branch("## main...origin/main [ahead 2, behind 1]")
    assert info == {"branch": "main", "detached": False,
                    "upstream": "origin/main", "ahead": 2, "behind": 1}
    assert project_git.parse_branch("## HEAD (no branch)")["detached"]
    assert project_git.word("U", "U") == "conflict"


def test_the_rules_file_is_byte_equal_on_both_clients_and_compiled():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    mac = root / "panel" / "Sources" / "BobPanel" / "ProjectGitRules.swift"
    phone = root / "ios" / "BobPhone" / "ProjectGitRules.swift"
    assert mac.read_bytes() == phone.read_bytes()
    project = (root / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    for name in ("ProjectGitRules.swift", "ProjectGitModels.swift",
                 "ProjectGitView.swift"):
        assert project.count(f"/* {name} in Sources */") == 2, name
