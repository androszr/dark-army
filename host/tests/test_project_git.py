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


@pytest.mark.asyncio
async def test_the_loopback_query_string_reaches_the_read(repo, daemon):
    """30 Nov 2026: the loopback route passes `request.query`, a raw string.
    It was ignored, so every panel read was a 400 and the git view showed no
    file in any project. The string and the sealed dict both reach the read."""
    from urllib.parse import quote
    from dark_army_daemon.api_server import ApiServer
    (open(os.path.join(repo, "a.txt"), "a")).write("three\n")
    api = ApiServer.__new__(ApiServer)
    api._daemon = daemon
    status, _, body = await api._project_git_for("root=" + quote(repo, safe=""))
    assert status == 200, body
    import json
    page = json.loads(body)
    assert page["available"], page
    assert [f["path"] for f in page["files"]] == ["a.txt"]
    status, _, body = await api._project_git_for(
        "root=" + quote(repo, safe="") + "&file=" + str(page["files"][0]["index"]))
    assert status == 200 and json.loads(body)["available"], body
    status, _, _ = await api._project_git_for({"root": repo})
    assert status == 200
    status, _, _ = await api._project_git_for("")
    assert status == 400


def test_terminals_and_git_is_a_switch_with_both_sides_drawn():
    """30 Nov 2026: one button naming the *other* view hid which one was on.
    The strip draws both sides, the shown one marked selected."""
    from pathlib import Path
    pane = (Path(__file__).resolve().parents[2] / "panel" / "Sources" / "BobPanel"
            / "TerminalsPane.swift").read_text()
    assert 'Button(showGit ? "terminals" : "git")' not in pane
    assert 'modeSegment("terminals", on: !showGit' in pane
    assert 'modeSegment("git", on: showGit' in pane
    assert ".accessibilityAddTraits(on ? .isSelected : [])" in pane


def test_commits_split_into_local_and_pushed_against_the_upstream(
        daemon, repo, tmp_path):
    """Every commit not pushed yet is listed and marked local; after them
    only the last three the upstream holds, marked pushed."""
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", str(remote))
    for n in range(2, 7):
        _git(repo, "commit", "-q", "--allow-empty", "-m", f"pushed {n}")
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "-q", "-u", "origin", "main")
    for n in range(1, 5):
        _git(repo, "commit", "-q", "--allow-empty", "-m", f"local {n}")
    page = daemon._project_git_sync(repo)
    assert page["upstream"] == "origin/main" and page["ahead"] == 4
    assert [(c["subject"], c["pushed"]) for c in page["commits"]] == [
        ("local 4", False), ("local 3", False), ("local 2", False),
        ("local 1", False), ("pushed 6", True), ("pushed 5", True),
        ("pushed 4", True)]


def test_without_an_upstream_commits_carry_no_pushed_mark(daemon, repo):
    page = daemon._project_git_sync(repo)
    assert page["commits"] and "pushed" not in page["commits"][0]
