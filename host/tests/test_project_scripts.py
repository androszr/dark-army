"""Dark Army's default setup script and merge check (`project_scripts.py`),
the optional remote, and the one-click private GitHub remote
(`github_remote.py`)."""

import os
import subprocess

import pytest

from dark_army_daemon import github_remote, merges, project_scripts, worktrees


def _project(tmp_path):
    root = tmp_path / "proj"
    folder = root / ".dark-army"
    folder.mkdir(parents=True)
    os.chmod(folder, 0o700)
    (folder / ".gitignore").write_text("*\n")
    return root


def test_paths_match_the_gate_modules():
    assert project_scripts.SETUP_REL == worktrees.SETUP_SCRIPT
    assert project_scripts.MERGE_CHECK_REL == merges.MERGE_CHECK_SCRIPT


def test_ensure_writes_both_private_and_managed(tmp_path):
    root = _project(tmp_path)
    lines = project_scripts.ensure(str(root))
    assert len(lines) == 2
    for rel in (project_scripts.SETUP_REL, project_scripts.MERGE_CHECK_REL):
        path = root / rel
        mode = os.lstat(path).st_mode
        assert not mode & 0o022
        assert project_scripts.managed(str(root), rel)
    assert project_scripts.ensure(str(root)) == []


def test_ensure_never_touches_the_persons_own_script(tmp_path):
    root = _project(tmp_path)
    own = root / project_scripts.SETUP_REL
    own.write_text("#!/bin/bash\necho mine\n")
    project_scripts.ensure(str(root))
    assert own.read_text() == "#!/bin/bash\necho mine\n"
    assert not project_scripts.managed(str(root), project_scripts.SETUP_REL)
    assert project_scripts.managed(str(root), project_scripts.MERGE_CHECK_REL)


def test_an_edited_default_is_no_longer_managed(tmp_path):
    root = _project(tmp_path)
    project_scripts.ensure(str(root))
    path = root / project_scripts.MERGE_CHECK_REL
    path.write_text(path.read_text() + "\necho extra\n")
    assert not project_scripts.managed(str(root), project_scripts.MERGE_CHECK_REL)


def test_ensure_refuses_a_linked_or_open_folder(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / ".gitignore").write_text("*\n")
    root = tmp_path / "proj"
    root.mkdir()
    os.symlink(elsewhere, root / ".dark-army")
    assert project_scripts.ensure(str(root)) == []
    assert not (elsewhere / "worktree-setup.sh").exists()

    other = _project(tmp_path / "b")
    os.chmod(other / ".dark-army", 0o777)
    assert project_scripts.ensure(str(other)) == []


def test_ensure_all_skips_dark_armys_own(tmp_path):
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    project_scripts.ensure_all([str(a), str(b)], skip=(str(b),))
    assert (a / project_scripts.SETUP_REL).exists()
    assert not (b / project_scripts.SETUP_REL).exists()


CONTEXT = """# Project context

| Field | Value |
|---|---|
| `src_dir` | `src/` |
| `build_gate` | `echo built > built.txt` |
| `xcode_gate` | `xcodebuild -project app/App.xcodeproj` |
| `lint_gate` | `<fill me>` |
| `test_gate` | `{fail}` |
"""


def _run_check(tmp_path, context, make_src=True):
    work = tmp_path / "work"
    (work / "docs").mkdir(parents=True)
    (work / "docs" / "context.md").write_text(context)
    if make_src:
        (work / "src").mkdir()
    script = tmp_path / "check.sh"
    script.write_text(project_scripts.MERGE_CHECK_TEXT)
    done = subprocess.run(["/bin/bash", str(script)], cwd=work,
                          capture_output=True, text=True, timeout=60)
    return done, work


def test_merge_check_runs_declared_gates_and_skips_absent_files(tmp_path):
    done, work = _run_check(tmp_path, CONTEXT.format(fail="true"))
    assert done.returncode == 0, done.stdout + done.stderr
    assert (work / "built.txt").exists()
    assert "skipped xcode_gate" in done.stdout
    assert "lint_gate" not in done.stdout
    assert "2 gate(s) passed" in done.stdout


def test_merge_check_fails_on_a_failing_gate(tmp_path):
    done, _work = _run_check(tmp_path, CONTEXT.format(fail="exit 3"))
    assert done.returncode == 1
    assert "test_gate failed" in done.stdout


def test_merge_check_skips_everything_before_the_source_exists(tmp_path):
    done, work = _run_check(tmp_path, CONTEXT.format(fail="exit 3"),
                            make_src=False)
    assert done.returncode == 0
    assert "nothing to check" in done.stdout
    assert not (work / "built.txt").exists()


def test_setup_script_parses():
    done = subprocess.run(["/bin/bash", "-n", "/dev/stdin"],
                          input=project_scripts.SETUP_TEXT, text=True,
                          capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("root,name", [
    ("/x/magpie", "magpie"),
    ("/x/My Project!/", "My-Project"),
    ("/x/..", ""),
])
def test_repo_name(root, name):
    assert github_remote.repo_name(root) == name


def test_github_remote_refuses_an_unenrolled_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(github_remote.enrollment, "enrolled_roots",
                        lambda: set())
    ok, words = github_remote.create_private(str(tmp_path))
    assert not ok and "enrolled" in words


def test_github_remote_refuses_an_existing_origin(tmp_path, monkeypatch):
    root = str(tmp_path)
    monkeypatch.setattr(github_remote.enrollment, "enrolled_roots",
                        lambda: {github_remote.enrollment.normalise(root)})
    calls = []

    def fake(argv, cwd, seconds):
        calls.append(argv)
        return 0, "https://github.com/x/y.git\n", ""
    monkeypatch.setattr(github_remote, "_run", fake)
    ok, words = github_remote.create_private(root)
    assert not ok and "already has an origin" in words
    assert len(calls) == 1


def test_github_remote_makes_a_private_repo_and_pushes_nothing(tmp_path,
                                                               monkeypatch):
    root = str(tmp_path / "magpie")
    os.makedirs(root)
    here = github_remote.enrollment.normalise(root)
    monkeypatch.setattr(github_remote.enrollment, "enrolled_roots",
                        lambda: {here})
    monkeypatch.setattr(github_remote, "_gh", lambda: "/bin/gh")
    calls = []

    def fake(argv, cwd, seconds):
        calls.append(argv)
        if "get-url" in argv:
            return 2, "", "error: No such remote 'origin'"
        return 0, "", ""
    monkeypatch.setattr(github_remote, "_run", fake)
    ok, words = github_remote.create_private(root)
    assert ok, words
    create = calls[-1]
    assert create[:4] == ["/bin/gh", "repo", "create", "magpie"]
    assert "--private" in create and "--push" not in create
    assert "nothing pushed" in words


def test_github_refusal_words_hide_addresses():
    assert "<address>" in github_remote._last_line(
        "fatal: https://token@github.com/x failed")


def test_the_default_script_announces_its_total(tmp_path):
    work = tmp_path / "work"
    (work / "docs").mkdir(parents=True)
    (work / "src").mkdir()
    (work / "docs" / "context.md").write_text(
        "| Field | Value |\n|---|---|\n| `src_dir` | `src/` |\n"
        "| `build_gate` | `true` |\n| `xcode_gate` | `xcodebuild -project a/A.xcodeproj` |\n"
        "| `test_gate` | `true` |\n")
    script = tmp_path / "check.sh"
    script.write_text(project_scripts.MERGE_CHECK_TEXT)
    done = subprocess.run(["/bin/bash", str(script)], cwd=work,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert done.stdout.splitlines()[0] == "merge check: 3 gate(s) to check"
    p = merges.CheckProgress()
    p.feed(done.stdout.encode())
    assert p.total == 3 and p.place == 3


def _private(root):
    folder = root / ".dark-army"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    (folder / ".gitignore").write_text("*\n")
    return folder


def test_ensure_landing_writes_only_where_no_check_is(tmp_path, monkeypatch):
    from dark_army_daemon import enrollment
    root = tmp_path / "own"
    script = _private(root) / "merge-check.sh"
    monkeypatch.setattr(enrollment, "self_root",
                        lambda: enrollment.normalise(str(root)))
    assert project_scripts.ensure_landing(str(root))
    assert script.read_text() == project_scripts.LANDING_TEXT
    assert script.stat().st_mode & 0o777 == 0o700
    assert project_scripts.landing_managed(str(root))
    assert project_scripts.managed(str(root), project_scripts.MERGE_CHECK_REL)
    assert project_scripts.ensure_landing(str(root)) == []
    script.write_text("mine\n")
    assert project_scripts.ensure_landing(str(root)) == []
    assert script.read_text() == "mine\n"
    assert not project_scripts.landing_managed(str(root))


def test_the_landing_check_is_dark_armys_only_in_its_own_checkout(
        tmp_path, monkeypatch):
    from dark_army_daemon import enrollment
    root = tmp_path / "other"
    (_private(root) / "merge-check.sh").write_text(project_scripts.LANDING_TEXT)
    monkeypatch.setattr(enrollment, "self_root", lambda: str(tmp_path / "own"))
    assert not project_scripts.managed(str(root),
                                       project_scripts.MERGE_CHECK_REL)


def test_ensure_landing_with_no_root_or_folder_does_nothing(tmp_path):
    assert project_scripts.ensure_landing("") == []
    assert project_scripts.ensure_landing(str(tmp_path)) == []
    assert list(tmp_path.iterdir()) == []
