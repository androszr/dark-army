"""The agent pack's new files are committed where they land.

19 Dec 2026, magpie: the pack was written into a fresh project after its first
commit and never committed, so the first card that also wrote a pack file
(`docs/context.md`) could not merge — git will not overwrite an untracked
file, and the Fix commits only tracked edits. `enrollment.commit_new_files`
commits exactly the pack's own new files; `pack_install` calls it after an
install and after every launch resync.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from dark_army_daemon import enrollment
from dark_army_menubar import pack_install, pack_ledger, pack_render


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout


def _repo(root: Path, identity: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "commit.gpgsign", "false")
    if identity:
        _git(root, "config", "user.name", "Test")
        _git(root, "config", "user.email", "test@example.invalid")
    (root / ".gitignore").write_text(".dark-army/\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    if identity:
        _git(root, "commit", "-q", "-m", "Initial commit")
    return root


def _tracked(root: Path) -> set:
    return set(_git(root, "ls-files").split())


def _admit(monkeypatch, root: Path) -> str:
    folder = enrollment.normalise(str(root))
    monkeypatch.setattr(
        enrollment, "root_enrolled",
        lambda cwd: folder if cwd and enrollment.normalise(cwd) == folder else "")
    return folder


def test_only_the_named_untracked_files_are_committed(tmp_path):
    root = _repo(tmp_path / "proj")
    (root / "CLAUDE.md").write_text("pack\n", encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs" / "context.md").write_text("pack\n", encoding="utf-8")
    (root / "notes.txt").write_text("the person's own\n", encoding="utf-8")
    (root / "staged.txt").write_text("staged by the person\n", encoding="utf-8")
    _git(root, "add", "staged.txt")

    note = enrollment.commit_new_files(
        str(root), ["CLAUDE.md", "docs/context.md", "missing.md"])

    assert note == "committed 2 pack file(s)"
    last = set(_git(root, "show", "--name-only", "--format=", "HEAD").split())
    assert last == {"CLAUDE.md", "docs/context.md"}
    assert _git(root, "log", "-1", "--format=%s").strip() == \
        enrollment.PACK_COMMIT_MESSAGE
    status = _git(root, "status", "--porcelain")
    assert "?? notes.txt" in status
    assert "A  staged.txt" in status


def test_nothing_new_is_no_commit_and_no_note(tmp_path):
    root = _repo(tmp_path / "proj")
    head = _git(root, "rev-parse", "HEAD")
    assert enrollment.commit_new_files(str(root), ["CLAUDE.md"]) == ""
    assert _git(root, "rev-parse", "HEAD") == head


def test_gitignore_rides_only_when_asked_and_changed(tmp_path):
    root = _repo(tmp_path / "proj")
    (root / "AGENTS.md").write_text("pack\n", encoding="utf-8")
    with open(root / ".gitignore", "a", encoding="utf-8") as fh:
        fh.write("# managed by Dark Army\n.env\n")

    enrollment.commit_new_files(str(root), ["AGENTS.md"])
    assert " M .gitignore" in _git(root, "status", "--porcelain")

    (root / "GEMINI.md").write_text("pack\n", encoding="utf-8")
    enrollment.commit_new_files(str(root), ["GEMINI.md"], also=(".gitignore",))
    assert _git(root, "status", "--porcelain") == ""


def test_uncommitted_additions_tells_adding_from_changing(tmp_path):
    root = _repo(tmp_path / "proj")
    assert enrollment.uncommitted_additions(str(root), ".gitignore") == []
    with open(root / ".gitignore", "a", encoding="utf-8") as fh:
        fh.write("\n# managed by Dark Army\n.env\n")
    assert enrollment.uncommitted_additions(str(root), ".gitignore") == [
        "", "# managed by Dark Army", ".env"]
    (root / ".gitignore").write_text("changed\n", encoding="utf-8")
    assert enrollment.uncommitted_additions(str(root), ".gitignore") is None


def test_a_line_the_person_added_keeps_gitignore_out(tmp_path):
    root = _repo(tmp_path / "proj")
    with open(root / ".gitignore", "a", encoding="utf-8") as fh:
        fh.write("# managed by Dark Army\n.env\nmy-own-thing/\n")
    assert not pack_install._gitignore_change_is_the_packs(str(root), [".env"])
    (root / ".gitignore").write_text(
        ".dark-army/\n\n# managed by Dark Army\n.env\n", encoding="utf-8")
    assert pack_install._gitignore_change_is_the_packs(str(root), [".env"])


def test_no_identity_commits_nothing_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    root = _repo(tmp_path / "proj", identity=False)
    (root / "CLAUDE.md").write_text("pack\n", encoding="utf-8")
    note = enrollment.commit_new_files(str(root), ["CLAUDE.md"])
    assert "no name and email" in note
    assert "CLAUDE.md" not in _tracked(root)


def test_a_merge_under_way_commits_nothing(tmp_path):
    root = _repo(tmp_path / "proj")
    (root / ".git" / "MERGE_HEAD").write_text(
        _git(root, "rev-parse", "HEAD"), encoding="utf-8")
    (root / "CLAUDE.md").write_text("pack\n", encoding="utf-8")
    note = enrollment.commit_new_files(str(root), ["CLAUDE.md"])
    assert "merge or rebase" in note
    assert "CLAUDE.md" not in _tracked(root)


def test_a_folder_inside_another_repository_is_left_alone(tmp_path):
    outer = _repo(tmp_path / "outer")
    inner = outer / "sub"
    inner.mkdir()
    (inner / "CLAUDE.md").write_text("pack\n", encoding="utf-8")
    assert enrollment.commit_new_files(str(inner), ["CLAUDE.md"]) == ""
    assert "sub/CLAUDE.md" not in _tracked(outer)


def test_secret_names_and_links_are_never_committed(tmp_path):
    root = _repo(tmp_path / "proj")
    (root / "deploy.pem").write_text("secret\n", encoding="utf-8")
    (root / "link.md").symlink_to(tmp_path)
    note = enrollment.commit_new_files(str(root), ["deploy.pem", "link.md"])
    assert note == ""
    assert not {"deploy.pem", "link.md"} & _tracked(root)


def test_an_install_commits_the_pack_it_wrote(tmp_path, monkeypatch):
    root = _repo(tmp_path / "proj")
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    (root / "mine.txt").write_text("the person's\n", encoding="utf-8")

    ok, detail, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")

    assert ok, detail
    assert "pack file(s)" in detail
    tracked = _tracked(root)
    rendered = set(pack_render.render("web", "xx", "sample-app"))
    ignored = set(_git(root, "ls-files", "-o", "-i", "--exclude-standard")
                  .split())
    assert rendered - ignored <= tracked
    assert ".gitignore" in _git(root, "show", "--name-only", "--format=",
                                "HEAD").split()
    assert _git(root, "status", "--porcelain").splitlines() == ["?? mine.txt"]


def test_a_launch_resync_heals_a_pack_left_uncommitted(tmp_path, monkeypatch):
    root = _repo(tmp_path / "proj")
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    # What an earlier build left: the pack written, nothing committed.
    monkeypatch.setattr(pack_install, "_commit_new_pack_files",
                        lambda *a, **k: "")
    ok, detail, owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")
    assert ok, detail
    assert "CLAUDE.md" not in _tracked(root)
    monkeypatch.undo()
    folder = _admit(monkeypatch, root)
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    pack_ledger.remember(folder, profile="web", prefix="xx",
                         project="sample-app", settings_allow_owned=owned,
                         last_result="ok")

    pack_install.resync_all()

    assert "CLAUDE.md" in _tracked(root)
    assert _git(root, "status", "--porcelain") == ""


def test_a_pack_file_the_project_deleted_in_a_commit_stays_deleted(
        tmp_path, monkeypatch):
    """20 Dec 2026, magpie: it dropped the web preflight profile and the
    web-app workflows in a commit, and each resync wrote them back and
    committed them on main. A committed deletion is the project's decision;
    an uncommitted one still gets a fresh copy."""
    root = _repo(tmp_path / "proj")
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    ok, detail, owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")
    assert ok, detail
    dropped = ".claude/skills/buildidea/PREFLIGHT-web.md"
    workflow = ".github/workflows/ci.yml"
    fresh = "CLAUDE.md"
    assert {dropped, workflow, fresh} <= _tracked(root)
    _git(root, "rm", "-q", dropped, workflow)
    _git(root, "commit", "-q", "-m", "Drop the web leftovers")
    (root / fresh).unlink()  # deleted, not committed: re-seeded
    head = _git(root, "rev-parse", "HEAD")
    pack_ledger.remember(folder, profile="web", prefix="xx",
                         project="sample-app", settings_allow_owned=owned,
                         last_result="ok")

    pack_install.resync_all()

    assert not (root / dropped).exists()
    assert not (root / workflow).exists()
    assert (root / fresh).is_file()
    assert _git(root, "rev-parse", "HEAD") == head
    assert _git(root, "status", "--porcelain") == ""


def test_a_file_deleted_once_and_added_again_comes_back(tmp_path, monkeypatch):
    """History names a deletion that was later undone; only a file gone from
    HEAD is still the project's decision."""
    root = _repo(tmp_path / "proj")
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    ok, detail, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")
    assert ok, detail
    key = ".claude/skills/buildidea/gate.sh"
    shipped = (root / key).read_bytes()
    _git(root, "rm", "-q", key)
    _git(root, "commit", "-q", "-m", "Drop it")
    (root / key).parent.mkdir(parents=True, exist_ok=True)
    (root / key).write_bytes(shipped)
    _git(root, "add", key)
    _git(root, "commit", "-q", "-m", "Have it again")
    (root / key).unlink()

    pack_install.resync_all()

    assert (root / key).read_bytes() == shipped


def test_a_kept_untracked_file_is_not_committed(tmp_path, monkeypatch):
    root = _repo(tmp_path / "proj")
    monkeypatch.setattr("dark_army_daemon.paths.AGENT_PACK_PATH",
                        tmp_path / "agent-pack.json")
    folder = _admit(monkeypatch, root)
    key = ".claude/skills/buildidea/gate.sh"
    (root / key).parent.mkdir(parents=True)
    (root / key).write_bytes(b"the person's own, unsaved\n")

    ok, detail, _owned = pack_install.install_pack(
        folder, "web", "xx", "sample-app")

    assert ok, detail
    assert key not in _tracked(root)
    assert (root / key).read_bytes() == b"the person's own, unsaved\n"
    assert "CLAUDE.md" in _tracked(root)
