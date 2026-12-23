"""`tools/landing_check.py`: which suites a landing runs and how it exits, with
stub commands. No real suite, build or simulator runs here."""
from __future__ import annotations

import fcntl
import subprocess
import sys
from pathlib import Path

import pytest

from dark_army_daemon import merges

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import landing_check as lc  # noqa: E402  (needs the path above)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True,
                   capture_output=True, env=merges.merge_env())


def _commit(root, rel, text="x\n"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    _git(root, "add", rel)
    _git(root, "commit", "-q", "-m", rel)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "card"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _commit(root, "a.txt")
    venv = root / "host/.venv/bin"
    venv.mkdir(parents=True)
    (venv / "pytest").write_text("#!/bin/sh\n")
    (venv / "pytest").chmod(0o755)
    return root


def _merge(root, branch_file, main_file="b.txt"):
    """A merge commit: `branch_file` on the reviewed side, `main_file` landed
    on the main line meanwhile."""
    _git(root, "checkout", "-q", "-b", "card")
    _commit(root, branch_file)
    _git(root, "checkout", "-q", "main")
    _commit(root, main_file)
    _git(root, "merge", "-q", "--no-ff", "-m", "merge", "card")


class Runner:
    def __init__(self, codes=()):
        self.codes = dict(codes)
        self.ran: list = []

    def __call__(self, argv, cwd, env):
        key = ("phone_tests" if "xcodebuild" in argv else
               "panel_tests" if cwd.name == "panel" else "host_tests")
        self.ran.append((key, argv, cwd, env))
        return self.codes.get(key, (0, False))


def _run(root, monkeypatch, capsys, codes=(), env=None):
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    runner = Runner(codes)
    code = lc.main(root, env or {"PATH": "/usr/bin:/bin"}, runner)
    keys = [r[0] for r in runner.ran]
    return code, keys, capsys.readouterr().out, runner


def test_the_host_suite_runs_always_in_the_queue_with_eight_workers(
        tree, monkeypatch, capsys):
    _merge(tree, "host/x.py")
    code, keys, out, runner = _run(tree, monkeypatch, capsys)
    assert (code, keys) == (0, ["host_tests"])
    argv = runner.ran[0][1]
    assert argv[argv.index("--timeout") + 1] == "900"
    assert argv[argv.index("-n") + 1] == "8"
    assert runner.ran[0][2] == tree / "host"
    assert "merge check: 1 gate(s) passed" in out


@pytest.mark.parametrize("branch_file, main_file, expected", [
    ("panel/a.swift", "b.txt", ["host_tests"]),
    ("host/x.py", "panel/b.swift", ["host_tests", "panel_tests"]),
    ("host/x.py", "ios/b.swift",
     ["host_tests", "panel_tests", "phone_tests"]),
    ("ios/a.swift", "b.txt", ["host_tests"]),
])
def test_the_apps_run_only_when_their_trees_differ_from_the_reviewed_branch(
        tree, monkeypatch, capsys, branch_file, main_file, expected):
    _merge(tree, branch_file, main_file)
    code, keys, _out, _runner = _run(tree, monkeypatch, capsys)
    assert (code, keys) == (0, expected)


def test_a_head_that_is_no_merge_runs_all_three(tree, monkeypatch, capsys):
    code, keys, out, _runner = _run(tree, monkeypatch, capsys)
    assert keys == ["host_tests", "panel_tests", "phone_tests"]
    assert "merge check: 3 gate(s) to check" in out


def test_the_phone_suite_takes_its_simulators_lock_inside_the_queue(
        tree, monkeypatch, capsys):
    gate = tree / ".claude/skills/buildidea/gate.sh"
    gate.parent.mkdir(parents=True)
    gate.write_text("")
    _code, _keys, _out, runner = _run(tree, monkeypatch, capsys)
    argv = next(r[1] for r in runner.ran if r[0] == "phone_tests")
    at = argv.index("xcodebuild")
    assert argv[at - 5:at] == ["--", "/bin/bash", str(gate), "simulator", "--"]
    assert argv.index(str(tree / "tools/suite_lock.py")) < at - 5


def test_the_phone_is_never_started_outside_the_gate_helper(
        tree, monkeypatch, capsys):
    """A phone booted here is "already up" to the helper, which then skips the
    wait for its home screen."""
    _code, keys, _out, runner = _run(tree, monkeypatch, capsys)
    assert "phone_tests" in keys
    assert not [r[1] for r in runner.ran if "simctl" in r[1]]


def test_no_venv_anywhere_fails(tree, monkeypatch, capsys):
    (tree / "host/.venv/bin/pytest").unlink()
    _merge(tree, "x.txt")
    code, keys, out, _runner = _run(tree, monkeypatch, capsys)
    assert code == 1 and keys == []
    assert "no host/.venv" in out


def test_the_main_checkouts_venv_is_used_when_the_folder_has_none(
        tree, tmp_path, monkeypatch, capsys):
    (tree / "host/.venv/bin/pytest").unlink()
    main = tmp_path / "main/host/.venv/bin"
    main.mkdir(parents=True)
    (main / "pytest").write_text("#!/bin/sh\n")
    (main / "pytest").chmod(0o755)
    _merge(tree, "x.txt")
    code, _keys, _out, runner = _run(
        tree, monkeypatch, capsys,
        env={"DARK_ARMY_ROOT": str(tmp_path / "main"), "PATH": "/bin"})
    assert code == 0
    assert str(main / "pytest") in runner.ran[0][1]


@pytest.mark.parametrize("answer, expected", [
    ((75, True), 75),
    ((76, True), 75),
    ((75, False), 1),   # a test's or a tool's own 75 is red
    ((1, False), 1),
])
def test_only_the_queue_makes_a_75(tree, monkeypatch, capsys, answer, expected):
    _merge(tree, "x.txt")
    code, _keys, _out, _runner = _run(
        tree, monkeypatch, capsys, codes={"host_tests": answer})
    assert code == expected


def test_red_wins_over_a_later_75(tree, monkeypatch, capsys):
    code, keys, out, _runner = _run(
        tree, monkeypatch, capsys,
        codes={"host_tests": (1, False), "panel_tests": (75, True)})
    assert code == 1 and keys[1] == "panel_tests"
    assert "merge check: host_tests failed (exit 1)" in out


def test_the_lines_read_as_the_cards_progress(tree, monkeypatch, capsys):
    _code, _keys, out, _runner = _run(tree, monkeypatch, capsys)
    progress = merges.CheckProgress()
    notes = []
    for line in out.splitlines(keepends=True):
        if progress.feed(line.encode()):
            notes.append(progress.note())
    assert notes == [
        "Merging: running check 1 of 3, host tests…",
        "Merging: running check 2 of 3, panel tests…",
        "Merging: running check 3 of 3, phone tests…"]


def test_the_checks_environment_is_the_tests_own(tree):
    env = lc.environment({"DARK_ARMY_ROOT": "/r", "DARK_ARMY_WORKTREE": "/w",
                          "PATH": "/usr/bin"})
    assert not [k for k in env if k.startswith("DARK_ARMY_")]
    assert "/opt/homebrew/bin" in env["PATH"]
    assert env["LANG"] == "en_US.UTF-8"


def test_the_real_runner_hears_the_queue_and_passes_output_on(
        tmp_path, capfdbinary):
    code, queue = lc.run(
        ["/bin/sh", "-c",
         "echo 'suite lock: gave up after 1m waiting' >&2; exit 75"],
        tmp_path, {})
    assert (code, queue) == (75, True)
    assert b"gave up" in capfdbinary.readouterr().out
    assert lc.run(["/bin/sh", "-c", "exit 75"], tmp_path, {}) == (75, False)


def test_a_simulator_another_run_kept_proves_nothing(tmp_path, capfdbinary):
    """The real helper against a lock somebody else holds."""
    if not Path("/usr/bin/lockf").exists():
        pytest.skip("no lockf on this Mac")
    locks = tmp_path / "locks"
    locks.mkdir()
    held = locks / "simulator-iphone-99.lock"
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
           "DARK_ARMY_SIMULATOR_LOCK_DIR": str(locks),
           "DARK_ARMY_SIMULATOR_LOCK_TIMEOUT": "0"}
    argv = lc.on_simulator(REPO, [
        "/bin/echo", "platform=iOS Simulator,name=iPhone 99"])
    with open(held, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert lc.run(argv, tmp_path, env) == (75, True)
    assert lc.run(argv, tmp_path, env) == (0, False)
    assert b"already locked" in capfdbinary.readouterr().out


@pytest.mark.parametrize("line, queue", [
    ("SIMULATOR LOOPING: Apple's PosterBoard on iPhone 99 crashed", True),
    ("Test run failed", False),
], ids=["looping", "its-own-75"])
def test_a_looping_phone_proves_nothing(tmp_path, capfdbinary, line, queue):
    argv = ["/bin/sh", "-c", f'echo "{line}" >&2; exit 75']
    assert lc.run(argv, tmp_path, {}) == (75, queue)


@pytest.mark.parametrize("helper, expected", [
    ("echo 'iPhone 16'", "iPhone 16"),
    ("echo 'simulator-pick: no iPhone is available; 1 left out' >&2; exit 2", ""),
    (None, "iPhone 17"),
], ids=["the-helpers-pick", "every-phone-looping", "no-helper"])
def test_the_phone_is_picked_by_the_gate_helper(tmp_path, helper, expected):
    """A phone that keeps crashing is left out by `simulator-pick`, so a
    listing of our own is only for a tree without the helper."""
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "xcrun").write_text(
        "#!/bin/sh\n"
        "echo '{\"devices\": {\"iOS-27\": [{\"name\": \"iPhone 17\"}]}}'\n")
    (stubs / "xcrun").chmod(0o755)
    if helper is not None:
        gate = tmp_path / ".claude/skills/buildidea/gate.sh"
        gate.parent.mkdir(parents=True)
        gate.write_text('[ "$1" = simulator-pick ] || exit 9\n%s\n' % helper)
    env = {"PATH": f"{stubs}:/usr/bin:/bin"}
    assert lc.iphone(env, tmp_path) == expected
