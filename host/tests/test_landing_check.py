"""`tools/landing_check.py`: which suites a landing runs and how it exits, with
stub commands. No real suite, build or simulator runs here."""
from __future__ import annotations

import importlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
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
def tree(tmp_path, monkeypatch):
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "queue" / "l"))
    (tmp_path / "queue").mkdir()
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


ENV = {"PATH": "/usr/bin:/bin", "DARK_ARMY_BRANCH": "card"}


class Runner:
    def __init__(self, codes=()):
        self.codes = dict(codes)
        self.ran: list = []

    def __call__(self, argv, cwd, env):
        key = ("phone_tests" if "xcodebuild" in argv else
               "panel_tests" if cwd.name == "panel" else "host_tests")
        self.ran.append((key, argv, cwd, env))
        code, queue_ended, *spent = self.codes.get(key, (0, False))
        return (code, queue_ended, *(spent or (0.0, 0.0)))


def _run(root, monkeypatch, capsys, codes=(), env=None):
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    runner = Runner(codes)
    code = lc.main(root, env or ENV, runner)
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


@pytest.mark.parametrize("branch_file, asleep", [
    ("host/x.py", "test_tool.py"),          # nothing the tool's test reads
    ("tools/tool.py", None),                # the tool itself
    ("host/tests/conftest.py", None),       # any run at all
])
def test_the_test_tools_own_tests_sleep_until_something_they_read_changes(
        tree, monkeypatch, capsys, branch_file, asleep):
    real = (Path(lc.__file__).parents[1] / "host/tests/tooling_tier.py").read_text()
    head, _, rest = real.partition("TOOLING: dict")
    _commit(tree, "host/tests/tooling_tier.py", head + 'TOOLING = {"test_tool.py": '
            '("tools/tool.py",)}\n' + rest[rest.index("\ndef _wakes"):])
    _merge(tree, branch_file)
    code, _keys, out, runner = _run(tree, monkeypatch, capsys)
    assert code == 0
    assert runner.ran[0][3].get("DARK_ARMY_TOOLING_ASLEEP") == asleep
    assert ("1 test file(s) of the test tools left out" in out) == bool(asleep)
    # A merge train is judged against the main line under all of its merges.
    first = subprocess.run(["git", "-C", str(tree), "rev-list", "--max-parents=0", "HEAD"],
                           capture_output=True, text=True).stdout.strip()
    _code, _keys, _out, runner = _run(tree, monkeypatch, capsys,
                                      env={"PATH": ENV["PATH"],
                                           "DARK_ARMY_LANDS_ON": first})
    assert "DARK_ARMY_TOOLING_ASLEEP" not in runner.ran[0][3]
    # No merge to compare: everything runs.
    _git(tree, "checkout", "-q", "--detach", "card")
    _code, _keys, _out, runner = _run(tree, monkeypatch, capsys)
    assert "DARK_ARMY_TOOLING_ASLEEP" not in runner.ran[0][3]


@pytest.mark.parametrize("branch_file, main_file, expected", [
    ("panel/a.swift", "b.txt", ["host_tests", "panel_tests"]),
    ("host/x.py", "ios/b.swift", ["host_tests"]),
    ("ios/a.swift", "b.txt", ["host_tests", "panel_tests", "phone_tests"]),
])
def test_the_apps_run_whenever_the_card_changed_them(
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
    assert not [word for word in argv if "parallel-testing" in word]  # the scheme's say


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
    code, queue, *_ = lc.run(
        ["/bin/sh", "-c",
         "echo 'suite lock: gave up after 1m waiting' >&2; exit 75"],
        tmp_path, {})
    assert (code, queue) == (75, True)
    assert b"gave up" in capfdbinary.readouterr().out
    assert lc.run(["/bin/sh", "-c", "exit 75"], tmp_path, {})[:2] == (75, False)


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
        assert lc.run(argv, tmp_path, env)[:2] == (75, True)
    assert lc.run(argv, tmp_path, env)[:2] == (0, False)
    assert b"already locked" in capfdbinary.readouterr().out


@pytest.mark.parametrize("line, queue", [
    ("SIMULATOR LOOPING: Apple's PosterBoard on iPhone 99 crashed", True),
    ("Test run failed", False),
], ids=["looping", "its-own-75"])
def test_a_looping_phone_proves_nothing(tmp_path, capfdbinary, line, queue):
    argv = ["/bin/sh", "-c", f'echo "{line}" >&2; exit 75']
    assert lc.run(argv, tmp_path, {})[:2] == (75, queue)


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


# -- waiting and testing are two budgets --

def _flags(argv):
    """The queue's own options, as the landing passed them."""
    return {name: argv[argv.index(name) + 1]
            for name in ("--timeout", "--run-limit")}


_NEW_DAEMON = {"PATH": "/usr/bin:/bin", "DARK_ARMY_CHECK_SECONDS": "6000"}


@pytest.mark.parametrize("told, wait", [
    (None, "900"), ("5399", "900"), ("junk", "900"), ("5400", "3000"),
], ids=["old-app", "too-short-a-limit", "nonsense-limit", "just-enough-wait"])
def test_the_wait_is_long_only_under_a_long_enough_daemon_limit(
        tree, monkeypatch, capsys, told, wait):
    _merge(tree, "x.txt")
    env = {"PATH": "/usr/bin:/bin"}
    if told is not None:
        env["DARK_ARMY_CHECK_SECONDS"] = told
    _code, _keys, _out, runner = _run(tree, monkeypatch, capsys, env=env)
    argv = runner.ran[0][1]
    assert "--front" in argv
    assert _flags(argv) == {"--timeout": wait, "--run-limit": "1800"}
    assert "DARK_ARMY_CHECK_SECONDS" not in runner.ran[0][3]


def test_the_wait_and_testing_budgets_shrink_from_suite_to_suite(
        tree, monkeypatch, capsys):
    _code, _keys, _out, runner = _run(
        tree, monkeypatch, capsys, env=_NEW_DAEMON,
        codes={"host_tests": (0, False, 100.0, 1000.0),
               "panel_tests": (0, False, 50.0, 790.0)})
    assert [_flags(r[1]) for r in runner.ran] == [
        {"--timeout": "3000", "--run-limit": "1800"},
        {"--timeout": "2900", "--run-limit": "1200"},
        {"--timeout": "2850", "--run-limit": "610"}]


def test_a_long_wait_and_then_passing_tests_is_a_pass(tree, monkeypatch, capsys):
    _merge(tree, "x.txt")
    code, _keys, _out, _runner = _run(
        tree, monkeypatch, capsys, env=_NEW_DAEMON,
        codes={"host_tests": (0, False, 1200.0, 300.0)})
    assert code == 0


def test_the_wait_ceiling_is_nothing_tested(tree, monkeypatch, capsys):
    code, keys, _out, runner = _run(
        tree, monkeypatch, capsys, env=_NEW_DAEMON,
        codes={"host_tests": (75, True, 3000.0, 0.0),
               "panel_tests": (75, True, 1.0, 0.0),
               "phone_tests": (75, True, 1.0, 0.0)})
    assert code == 75 and len(keys) == 3
    assert [_flags(r[1])["--timeout"] for r in runner.ran] == ["3000", "1", "1"]


@pytest.mark.parametrize("tested, expected", [(2400.0, 1), (300.0, 75)],
                         ids=["over-long-tests", "stuck-early"])
def test_tests_past_their_testing_timeout_are_red(
        tree, monkeypatch, capsys, tested, expected):
    _merge(tree, "x.txt")
    code, _keys, out, _runner = _run(
        tree, monkeypatch, capsys, env=_NEW_DAEMON,
        codes={"host_tests": (76, True, 40.0, tested)})
    assert code == expected
    assert ("merge check: host_tests failed (exit 76)" in out) == (expected == 1)
    assert ("the tests ran past 40 minutes" in out) == (expected == 1)


def _split(tmp_path, script):
    code, queue, waited, tested, _proof = lc.run(["/bin/sh", "-c", script], tmp_path, {})
    return code, waited, tested


def test_the_runner_splits_the_wait_from_the_testing(tmp_path, capfdbinary):
    code, waited, tested = _split(
        tmp_path, "sleep 0.6; echo 'suite lock: acquired (x) after 0m 0s' >&2; sleep 3")
    # The margins leave a busy machine room to be late.
    assert code == 0 and 0.5 <= waited < 2.9 and tested >= 1.0


def test_a_run_that_gave_up_was_all_wait(tmp_path, capfdbinary):
    code, waited, tested = _split(
        tmp_path, "sleep 0.4; echo 'suite lock: gave up after 1s' >&2; exit 75")
    assert code == 75 and waited >= 0.35 and tested == 0.0


def test_a_run_with_no_turn_line_was_all_testing_and_no_wait(tmp_path, capfdbinary):
    _code, waited, tested = _split(tmp_path, "sleep 0.4")
    assert waited == 0.0 and tested >= 0.35


def test_a_later_acquired_line_does_not_restart_the_wait(tmp_path, capfdbinary):
    _code, waited, tested = _split(
        tmp_path, "echo 'suite lock: acquired (x) after 0m 0s'; sleep 3; "
        "echo 'suite lock: acquired (y) after 9m 0s'")
    assert waited < 2.0 and tested >= 1.0


def test_the_daemons_backstop_timeout_outlasts_both_budgets():
    assert merges.LANDING_CHECK_TIMEOUT_SECONDS >= (
        lc.WAIT_SECONDS + lc.TEST_SECONDS + 600)
    assert merges.MERGE_CHECK_TIMEOUT_SECONDS == 1800.0


def test_the_merge_check_runs_at_normal_priority(tree):
    low = tree / ".claude/skills/buildidea/low-priority.sh"
    low.parent.mkdir(parents=True, exist_ok=True)
    low.write_text("")
    argv = lc.queued(tree, "", ["true"], (60.0, 60.0))
    assert argv[1] == str(tree / "tools/suite_lock.py") and argv[2] == "--front"
    assert str(low) not in argv


def test_the_front_flag_is_the_landing_checks_alone():
    found = subprocess.run(
        ["git", "-C", str(REPO), "grep", "-l", "--untracked", "-e", "--front", "--",
         ".", ":!docs", ":!host/tests", ":!plans"],
        capture_output=True, text=True, env=merges.merge_env()).stdout.split()
    assert found == ["tools/landing_check.py", "tools/suite_lock.py"]


# -- a fast track's scope (`DARK_ARMY_CHECK_SCOPE=fast`) -----------------------

def _single(root, *files):
    for rel in files:
        _commit(root, rel)
    venv = root / "host/.venv/bin"
    (venv / "ruff").write_text("#!/bin/sh\n")


class FastRunner(Runner):
    def __call__(self, argv, cwd, env):
        if argv[0].endswith("/ruff"):
            self.ran.append(("ruff", argv, cwd, env))
            code, queue_ended, *spent = self.codes.get("ruff", (0, False))
            return (code, queue_ended, *(spent or (0.0, 0.0)))
        return super().__call__(argv, cwd, env)


def _fast(root, monkeypatch, capsys, scope="fast", codes=(),
          picked=("TOUCHED: 1 files + guard", [],
                  ".venv/bin/pytest -q -n 4 -p no:cacheprovider tests/t.py")):
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    seen = {}

    def pick(where, scratch):
        seen["head"] = (scratch / "pre-ship-head.txt").read_text().strip()
        return picked

    monkeypatch.setattr(importlib.import_module("touched_tests"), "pick", pick)
    runner = FastRunner(codes)
    code = lc.main(root, {"PATH": "/usr/bin:/bin",
                          "DARK_ARMY_CHECK_SCOPE": scope}, runner)
    capsys.readouterr()
    return code, [r[0] for r in runner.ran], runner, seen


def _parent(root):
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD^"],
                          capture_output=True, text=True,
                          check=True).stdout.strip()


def test_fast_scope_for_a_test_only_change_runs_lint_and_the_pick(
        tree, monkeypatch, capsys):
    _single(tree, "host/tests/test_x.py")
    code, keys, runner, seen = _fast(tree, monkeypatch, capsys)
    assert (code, keys) == (0, ["ruff", "host_tests"])
    argv = runner.ran[1][1]
    assert argv[-1] == "tests/t.py" and "--front" in argv
    assert seen["head"] == _parent(tree)
    assert "DARK_ARMY_CHECK_SCOPE" not in runner.ran[1][3]


def test_fast_scope_adds_the_mac_suite_for_a_panel_change(
        tree, monkeypatch, capsys):
    _single(tree, "panel/a.swift")
    code, keys, _runner, _seen = _fast(tree, monkeypatch, capsys)
    assert keys == ["ruff", "host_tests", "panel_tests"]


def test_fast_scope_adds_both_apps_for_an_iphone_change(
        tree, monkeypatch, capsys):
    _single(tree, "ios/a.swift")
    code, keys, _runner, _seen = _fast(tree, monkeypatch, capsys)
    assert keys == ["ruff", "host_tests", "panel_tests", "phone_tests"]


def test_a_full_pick_runs_the_whole_host_suite(tree, monkeypatch, capsys):
    _single(tree, "host/tests/test_x.py")
    _code, _keys, runner, _seen = _fast(
        tree, monkeypatch, capsys,
        picked=("TOUCHED: full — no baseline", [], "x tests/t.py"))
    argv = runner.ran[1][1]
    assert argv[argv.index("-n") + 1] == "8" and "tests/t.py" not in argv


def test_red_lint_is_red(tree, monkeypatch, capsys):
    _single(tree, "host/tests/test_x.py")
    code, _keys, _runner, _seen = _fast(tree, monkeypatch, capsys,
                                        codes={"ruff": (1, False)})
    assert code == lc.EXIT_RED


def test_an_unknown_scope_runs_everything(tree, monkeypatch, capsys):
    _single(tree, "host/tests/test_x.py")
    code, keys, runner, _seen = _fast(tree, monkeypatch, capsys, scope="quick")
    assert keys == ["host_tests", "panel_tests", "phone_tests"]


# -- a test that failed on an overloaded Mac --

class Again(Runner):
    """The first host run is red with `lines`; `later` are the next exits."""

    def __init__(self, load, lines, later=(0, 0, 0)):
        super().__init__()
        self.proof = lc.Proof()
        self.proof.load = load
        for line in lines:
            self.proof.hear(line.encode() + b"\n")
        self.later = list(later)

    def __call__(self, argv, cwd, env):
        super().__call__(argv, cwd, env)
        code = 1 if len(self.ran) == 1 else self.later.pop(0)
        return code, False, 0.0, 1.0, self.proof


RED = ["FAILED tests/test_slow.py::test_a[x y] - assert 0 == 76",
       "1 failed, 99 passed in 5.00s"]


def _busy():
    return lc.OVERLOAD_PER_CORE * (lc.os.cpu_count() or 1) + 1


def _second(tree, monkeypatch, tmp_path, capsys, runner, changed="host/x.py",
            text="def test_a(): pass\n"):
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "l"))
    _commit(tree, "host/tests/test_slow.py", text)
    _merge(tree, changed)
    code = lc.main(tree, {"PATH": "/usr/bin:/bin"}, runner)
    return code, capsys.readouterr().out


def test_a_test_that_failed_under_load_passes_three_times_alone(
        tree, monkeypatch, tmp_path, capsys):
    runner = Again(_busy(), RED)
    code, out = _second(tree, monkeypatch, tmp_path, capsys, runner)
    assert code == 0 and len(runner.ran) == 4
    for _key, argv, _cwd, _env in runner.ran[1:]:
        assert argv[-1] == "tests/test_slow.py::test_a[x y]" and "-n" not in argv
        assert not [word for word in argv if "suite_lock" in word]  # no turn each
    assert "merge check: passed on rerun: tests/test_slow.py::test_a[x y]" in out
    assert "needs its own card" not in out
    (row,) = (tmp_path / lc.RERUN_NAME).read_text().splitlines()
    assert len(json.loads(row)["commit"]) == 40  # the tree that ran it


@pytest.mark.parametrize("later", [(1,), (0, 0, 1)])
def test_one_red_in_the_three_stops_the_merge(
        tree, monkeypatch, tmp_path, capsys, later):
    runner = Again(_busy(), RED, later)
    code, out = _second(tree, monkeypatch, tmp_path, capsys, runner)
    assert code == lc.EXIT_RED and "merge check: failed again" in out
    assert "merge check: host_tests failed (exit 1)" in out
    (row,) = (tmp_path / lc.STOPS_NAME).read_text().splitlines()
    assert json.loads(row)["tests"] == [
        {"test": "tests/test_slow.py::test_a[x y]", "own": False}]


TIMED = "tests/test_simulator_lock.py::test_a_lock_timeout_under_run_is_not_an_attempt[local]"


@pytest.mark.parametrize("others, code, runs", [([], 0, 1), (RED[:1], 0, 4)])
def test_a_red_timing_test_is_told_and_never_counted(
        tree, monkeypatch, tmp_path, capsys, others, code, runs):
    monkeypatch.setattr(lc, "TIMING", {TIMED.split("[")[0]: "a stopwatch"})
    runner = Again(_busy(), ["FAILED %s - late" % TIMED, *others,
                             "%d failed, 9 passed in 5.00s" % (1 + len(others))])
    got, out = _second(tree, monkeypatch, tmp_path, capsys, runner)
    assert (got, len(runner.ran)) == (code, runs)
    assert "merge check: timing test failed, not counted: " + TIMED in out
    assert not any(TIMED in argv for _k, argv, _c, _e in runner.ran[1:])


def test_a_calm_mac_gives_no_second_chance(tree, monkeypatch, tmp_path, capsys):
    runner = Again(1.0, RED)
    code, _out = _second(tree, monkeypatch, tmp_path, capsys, runner)
    assert code == lc.EXIT_RED and len(runner.ran) == 1


@pytest.mark.parametrize("changed, text", [
    ("host/tests/test_slow.py", "def test_a(): return 1\n"),
    ("host/queue_rules.py", "import queue_rules\ndef test_a(): pass\n")])
def test_what_the_card_changed_is_never_run_again(
        tree, monkeypatch, tmp_path, capsys, changed, text):
    if changed.endswith("test_slow.py"):
        monkeypatch.setattr(lc, "card_changes",
                            lambda root, _base, own=changed: [own])
        changed = "host/x.py"
    runner = Again(_busy(), RED)
    code, out = _second(tree, monkeypatch, tmp_path, capsys, runner, changed, text)
    assert code == lc.EXIT_RED and len(runner.ran) == 1
    assert "covers what the card changed" in out


@pytest.mark.parametrize("lines", [
    ["FAILED tests/test_slow.py::t%d - x" % n for n in range(6)]
    + ["6 failed, 1 passed in 1.00s"],
    ["FAILED tests/test_slow.py::t - x", "2 failed in 1.00s"],
    ["FAILED tests/test_slow.py::t - x"],
    []], ids=["too many", "one unnamed", "no total", "a crash"])
def test_a_red_that_is_not_a_few_named_tests_stands(
        tree, monkeypatch, tmp_path, capsys, lines):
    runner = Again(_busy(), lines)
    code, _out = _second(tree, monkeypatch, tmp_path, capsys, runner)
    assert code == lc.EXIT_RED and len(runner.ran) == 1


def test_the_third_time_in_a_week_asks_for_a_card(tmp_path, monkeypatch):
    monkeypatch.setenv("DARK_ARMY_SUITE_LOCK", str(tmp_path / "l"))
    assert [lc.write_down(["a", "b"][:n], 90.0) for n in (2, 1, 1)] == [
        {"a": 1, "b": 1}, {"a": 2}, {"a": 3}]
    path = tmp_path / lc.RERUN_NAME
    assert path.stat().st_mode & 0o777 == 0o600
    monkeypatch.setattr(lc.time, "time", lambda at=lc.time.time(): at + 8 * 86400)
    assert lc.write_down(["a"], 90.0) == {"a": 1}


def test_the_apps_failures_are_named():
    panel, phone = lc.Proof(), lc.Proof()
    panel.hear(b"panel tests: failed: BobPanelTests.ChatTests/testOne\n")
    assert lc.failed_tests("panel_tests", panel) == ["BobPanelTests.ChatTests/testOne"]
    panel.hear(b"panel tests: no result: BobPanelTests.ChatTests/testTwo\n")
    assert lc.failed_tests("panel_tests", panel) is None
    assert lc.failed_tests("phone_tests", phone) is None
    phone.phone = ["BobPhoneTests/ChatTests/testOne"]
    assert lc.failed_tests("phone_tests", phone) == phone.phone


def test_the_real_runner_notes_the_load_and_the_failures(tmp_path, capfdbinary, monkeypatch):
    monkeypatch.setattr(lc.os, "getloadavg", lambda: (77.0, 1.0, 1.0))
    script = "echo 'suite lock: acquired'; echo 'FAILED tests/a.py::b - c'; echo '1 failed in 0.1s'; sleep 0.3; exit 1"
    code, _ended, _w, _t, proof = lc.run(["/bin/sh", "-c", script], tmp_path, {"PATH": "/bin"})
    assert code == 1 and proof.load == 77.0
    assert lc.failed_tests("host_tests", proof) == ["tests/a.py::b"]
    # A run the test budget refused is never named test by test, so never
    # turned green by running the flaky ones again.
    proof.hear(b"test budget: red\n")
    assert lc.failed_tests("host_tests", proof) is None


def test_the_phones_reruns_start_cold_on_one_phone(tree, monkeypatch, capsys):
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    runner = Runner()
    lc.check("phone_tests", tree, tree, {"PATH": "/usr/bin:/bin"}, runner,
             (100.0, 100.0), names=["BobPhoneTests/ChatTests/testOne"])
    argv = runner.ran[0][1]
    assert argv[argv.index("-test-iterations") + 1] == "3"
    assert argv[argv.index("-test-repetition-relaunch-enabled") + 1] == "YES"
    assert "-only-testing:BobPhoneTests/ChatTests/testOne" in argv


# -- a suite that already ran whole on this branch --

PICK = ("TOUCHED: 1 files + guard", ["why: host/x.py - named"],
        ".venv/bin/pytest -q -n 4 -p no:cacheprovider tests/test_x.py")


def _again(root, *files, on="card"):
    """More commits on `on`, and the merge built afresh on the main line."""
    _git(root, "checkout", "-q", on)
    for name in files:
        _commit(root, name, "changed\n")
    _git(root, "checkout", "-q", "-B", "land", "main")
    _git(root, "merge", "-q", "--no-ff", "-m", "merge", "card")


def _start(root, *files):
    _git(root, "checkout", "-q", "-b", "card")
    for name in files:
        _commit(root, name)
    _git(root, "checkout", "-q", "main")
    _commit(root, "b.txt")
    _again(root)


def _picks(monkeypatch, answer=PICK):
    import touched_tests
    monkeypatch.setattr(touched_tests, "pick", lambda *a: answer)


def _host_args(runner):
    return next(argv for key, argv, *_ in runner.ran if key == "host_tests")


def test_a_repair_runs_only_what_it_can_affect(tree, monkeypatch, capsys):
    _picks(monkeypatch)
    _start(tree, "ios/a.swift", "host/x.py")
    code, keys, *_ = _run(tree, monkeypatch, capsys, {"phone_tests": (1, False)})
    assert code == 1 and keys == ["host_tests", "panel_tests", "phone_tests"]
    _again(tree, "ios/a.swift")
    code, keys, out, runner = _run(tree, monkeypatch, capsys)
    assert code == 0 and keys == ["host_tests", "panel_tests", "phone_tests"]
    assert _host_args(runner)[-1] == "tests/test_x.py"
    assert "merge check: carried host_tests" in out


def test_main_moving_elsewhere_leaves_the_apps_out(tree, monkeypatch, capsys):
    _picks(monkeypatch)
    _start(tree, "ios/a.swift")
    assert _run(tree, monkeypatch, capsys)[0] == 0
    _again(tree, "host/y.py", on="main")
    code, keys, out, _r = _run(tree, monkeypatch, capsys)
    assert code == 0 and keys == ["host_tests"]
    assert "merge check: skipped panel_tests" in out
    assert "merge check: skipped phone_tests" in out
    assert merges.CheckProgress().feed(out.encode())


def test_the_red_host_tests_run_again_beside_the_pick(
        tree, monkeypatch, tmp_path, capsys):
    _picks(monkeypatch)
    _start(tree, "host/x.py", "host/tests/test_slow.py")
    assert lc.main(tree, ENV, Again(0, RED)) == 1
    _again(tree, "host/x.py")
    _code, _keys, _out, runner = _run(tree, monkeypatch, capsys)
    assert _host_args(runner)[-2:] == [
        "tests/test_x.py", "tests/test_slow.py::test_a[x y]"]


def test_a_carried_run_is_never_built_on(tree, monkeypatch, capsys):
    _picks(monkeypatch)
    _start(tree, "host/x.py")
    _run(tree, monkeypatch, capsys)
    first = [r["commit"] for r in lc._carry_rows()]
    _again(tree, "host/x.py")
    _run(tree, monkeypatch, capsys)
    assert [r["commit"] for r in lc._carry_rows()] == first


@pytest.mark.parametrize("files, answer", [
    (("host/x.py",), ("TOUCHED: full - no", [], "pytest -q")),
    (("host/x.py",), (PICK[0], ["unsure: host/x.py - no test names it"], PICK[2])),
    (("tools/x.py",), PICK),
    (("host/tests/conftest.py",), PICK),
    (tuple("host/%d.py" % n for n in range(26)), PICK),
], ids=["picker-says-all", "picker-unsure", "the-checks-own-tools",
        "shared-test-setup", "a-big-change"])
def test_a_doubt_runs_the_whole_suite(tree, monkeypatch, capsys, files, answer):
    _picks(monkeypatch, answer)
    _start(tree, "host/a.py")
    _run(tree, monkeypatch, capsys)
    _again(tree, *files)
    _c, _k, _o, runner = _run(tree, monkeypatch, capsys)
    assert _host_args(runner)[-5:] == ["-q", "-n", "8", "-p", "no:cacheprovider"]


@pytest.mark.parametrize("spoil", ["another branch", "old", "damaged"])
def test_only_this_branchs_fresh_record_counts(tree, monkeypatch, capsys, spoil):
    _picks(monkeypatch)
    _start(tree, "host/x.py")
    _run(tree, monkeypatch, capsys)
    if spoil == "another branch":
        _git(tree, "checkout", "-q", "-B", "card", "main")
        _commit(tree, "host/z.py")
    elif spoil == "old":
        now = lc.time.time()
        monkeypatch.setattr(lc.time, "time", lambda: now + lc.CARRY_SECONDS + 9)
    else:
        (lc.suite_lock.lock_path().parent / lc.CARRY_NAME).write_text("{")
    _again(tree)
    _c, _k, _o, runner = _run(tree, monkeypatch, capsys)
    assert "-n" in _host_args(runner) and "8" in _host_args(runner)


def test_another_card_never_builds_on_one_that_landed(tree, monkeypatch, capsys):
    _picks(monkeypatch)
    _start(tree, "panel/a.swift")
    assert _run(tree, monkeypatch, capsys)[0] == 0
    _git(tree, "checkout", "-q", "main")
    _git(tree, "merge", "-q", "--ff-only", "land")
    for name in ("second", "card"):  # a new card, then new work on the old name
        _git(tree, "checkout", "-q", "-B", name, "main")
        _commit(tree, "host/%s.py" % name)
        _git(tree, "checkout", "-q", "-B", "land", "main")
        _git(tree, "merge", "-q", "--no-ff", "-m", "merge", name)
        assert lc.carried(tree, "host_tests", name) is None
        assert lc.carried(tree, "panel_tests", name) is None


@pytest.mark.parametrize("key", ["host_tests", "panel_tests"])
def test_a_red_that_cannot_be_named_takes_the_green_record_away(
        tree, monkeypatch, capsys, key):
    _picks(monkeypatch)
    _start(tree, "panel/a.swift")
    _run(tree, monkeypatch, capsys)
    assert key in [r["suite"] for r in lc._carry_rows()]
    monkeypatch.setattr(lc, "carried", lambda *a: None)
    _run(tree, monkeypatch, capsys, {key: (1, False)})
    assert key not in [r["suite"] for r in lc._carry_rows()]


def test_never_late_a_shadow_that_hangs_holds_and_turns_nothing(
        tree, monkeypatch, capfd):
    """`docs/testing-machines.md`: another Mac tests the same commit beside
    this one, for a whole host run only, and the check never waits for it."""
    folder = tree.parent / "queue"
    (folder / "test-machines").mkdir()
    (tree / "tools").mkdir()
    (tree / "tools/other_mac.py").write_text(
        "import os, sys, time\nprint(sys.argv[1:], os.getcwd(), flush=True)\n"
        "open(sys.argv[-1] + '.pid', 'w').write(str(os.getpid()))\ntime.sleep(60)\n")
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    monkeypatch.setattr(lc, "queued", lambda root, label, argv, left: [
        "/bin/sh", "-c", "echo '=== 7 passed, 2 skipped in 1.00s ==='"])
    listed = folder / "test-machines.json"

    def land(env=ENV):
        code = lc.main(tree, env)
        return code, [l for l in capfd.readouterr().out.splitlines() if l]
    quiet = land()
    assert os.listdir(folder / "test-machines") == []
    listed.write_text('{"machines": [{"on": true, "kinds": {"merges": false}}]}')
    assert land() == quiet and os.listdir(folder / "test-machines") == []
    listed.write_text('{"machines": [{"on": true, "kinds": {"merges": true}}]}')
    began = time.monotonic()
    assert land() == quiet
    assert time.monotonic() - began < 4  # `run` waits 5 s for a pipe left open
    [verdict] = (folder / "test-machines").glob("verdict-*.json")
    said = json.loads(verdict.read_text())
    assert (said["green"], said["total"], said["passed"], said["skipped"],
            said["commit"]) == (True, 9, 7, 2, lc._git_out(tree, "rev-parse", "HEAD"))
    pid = Path(str(verdict) + ".pid")
    while not (pid.exists() and pid.read_text()):
        assert time.monotonic() - began < 10
        time.sleep(0.01)
    os.kill(int(pid.read_text()), signal.SIGKILL)
    assert "'follow'" in (folder / "test-machines/follow.log").read_text()
    verdict.unlink()
    alone = lc.Proof()  # red on the test budget alone: nothing to compare
    alone.lines = ["test budget: red", "=== 7 passed in 1.00s ==="]
    lc.leave_verdict(verdict, tree, False, alone)
    assert not verdict.exists()
    (tree / "tools/other_mac.py").unlink()  # missing: nothing differs
    assert land() == quiet


# -- the test budget (docs/test-budget.md) --

def test_a_green_swift_log_over_the_time_limit(tree, monkeypatch, capsys):
    """The budget's own gate goes first; a green suite is then timed before it
    is written down, so checking the same merge again is red again."""
    _commit(tree, "host/tests/budget/budget.json", '{"suites": {}}')
    _commit(tree, "tools/suite_budget.py",
            (REPO / "tools/suite_budget.py").read_text())
    ran = []

    def runner(argv, cwd, env):
        ran.append(argv)
        proof = lc.Proof()
        if cwd.name == "panel":
            proof.hear(b"panel time: ATests testNew 2.500\n")
        return 0, False, 0.0, 0.0, proof

    _git(tree, "checkout", "-q", "-b", "card")
    _commit(tree, "panel/Tests/T/ATests.swift",
            "class ATests: XCTestCase {\n    func testNew() {}\n}\n")
    _git(tree, "checkout", "-q", "main")
    _commit(tree, "b.txt")
    _git(tree, "merge", "-q", "--no-ff", "-m", "merge", "card")
    for _ in range(2):
        assert lc.main(tree, ENV, runner) == 1
        said = capsys.readouterr().out
        assert "test_budget failed (more test time" in said
        # What is owed, once more where the app still reads.
        assert said.splitlines()[-1].startswith("test budget: panel is over: ")
    assert ran[0][-3:] == ["landing", "--base", "HEAD^1"]
    slow, base = lc._git_out(tree, "rev-parse", "HEAD", "HEAD^1").split()
    _commit(tree, "c.txt")  # the same slow line, and no test added
    assert lc.main(tree, ENV, runner) == 0
    # Both in one train: judged from the main line, and the slow one is named.
    assert lc.main(tree, dict(ENV, DARK_ARMY_LANDS_ON=base), runner) == 1
    assert "merge check: at fault: %s\n" % slow in capsys.readouterr().out


def test_a_train_is_judged_card_by_card_and_names_who_owes(
        tree, capsys, monkeypatch):
    """The last card owes nothing; the one under it does."""
    _commit(tree, "tools/suite_budget.py", (
        "import subprocess, sys\nsys.exit(subprocess.run(['git', '-C', "
        "sys.argv[2], 'diff', '--quiet', 'HEAD^1', 'HEAD', '--', 'owes'])"
        ".returncode)\n"))
    base = lc._git_out(tree, "rev-parse", "HEAD")
    made = []
    for name in ("first", "owes", "last"):
        _git(tree, "checkout", "-q", "-b", name, base)
        _commit(tree, name)
        _git(tree, "checkout", "-q", "main")
        _git(tree, "merge", "-q", "--no-ff", "-m", name, name)
        made.append(lc._git_out(tree, "rev-parse", "HEAD"))
    ran = []

    def runner(argv, cwd, env):
        ran.append(argv)
        return subprocess.run(argv).returncode, False, 0.0, 0.0

    import train_blame  # the train's own copy, which has no say here
    monkeypatch.setattr(train_blame, "cards", lambda *a: [])
    assert lc.train_over_budget(tree, ENV, runner, made[2]) and not ran
    assert lc.main(tree, dict(ENV, DARK_ARMY_LANDS_ON=base), runner) == 1
    said = [line for line in capsys.readouterr().out.splitlines()
            if "at fault" in line]
    assert said == ["merge check: at fault: " + made[1]] and len(ran) == 3
    assert lc._git_out(tree, "rev-parse", "HEAD") == made[2]


@pytest.mark.parametrize("scope", ["", "fast"])
def test_the_limits_go_first_by_the_main_lines_own_rule(
        tree, monkeypatch, capsys, scope):
    """The card rewrote the rule to say yes: main's copy says no, and no suite
    starts, on an overloaded Mac either."""
    _commit(tree, "tools/suite_budget.py", "raise SystemExit(1)\n")
    _git(tree, "checkout", "-q", "-b", "card")
    _commit(tree, "tools/suite_budget.py", "raise SystemExit(0)\n")
    _git(tree, "checkout", "-q", "main")
    _commit(tree, "b.txt")
    _git(tree, "merge", "-q", "--no-ff", "-m", "merge", "card")
    ran = []

    def runner(argv, cwd, env):
        ran.append(argv)
        return subprocess.run(argv).returncode, False, 0.0, 0.0

    monkeypatch.setattr(lc.os, "getloadavg", lambda: (999.0,) * 3)
    env = dict(ENV, DARK_ARMY_CHECK_SCOPE=scope)
    assert lc.main(tree, env, runner) == lc.EXIT_RED
    assert len(ran) == 1 and "test_budget failed" in capsys.readouterr().out
    assert ran[0][0] == sys.executable
    monkeypatch.setattr(lc, "_git_out", lambda *a: (_ for _ in ()).throw(OSError()))
    assert lc.over_budget(tree, env, runner) and len(ran) == 1  # git failed
    monkeypatch.setattr(lc, "budget_tool", lambda *a: "raise SystemExit(1)")
    for home in (tree, tree.parent / "main"):  # the card's own Python, and main's
        bin_ = home / "host/.venv/bin"
        bin_.mkdir(parents=True, exist_ok=True)
        for name in ("python", "pytest"):
            (bin_ / name).write_text("#!/bin/sh\nexit 0\n")
            (bin_ / name).chmod(0o755)
    assert lc.over_budget(tree, env, runner)  # no say for the card's
    assert not lc.over_budget(tree, env, runner, main_root=str(tree.parent / "main"))


def test_a_full_run_runs_every_suite_at_the_back_and_retries_any_named_red(
        tree, monkeypatch, tmp_path, capsys):
    _commit(tree, "relay/tests/a.test.mjs")
    _commit(tree, "relay-ws/tests/b.test.mjs")
    _commit(tree, "relay-ws/package.json")
    _merge(tree, "host/x.py")                       # no app was touched
    monkeypatch.setattr(lc, "iphone", lambda *args: "iPhone 99")
    monkeypatch.setattr(lc.shutil, "which", lambda *args, **kwargs: "/n/node")
    modules = tmp_path / "main/relay-ws/node_modules"
    modules.mkdir(parents=True)
    result = tmp_path / "result.json"
    env = {"PATH": "/usr/bin:/bin", "DARK_ARMY_CHECK_SCOPE": "full",
           "DARK_ARMY_ROOT": str(tmp_path / "main"),
           "DARK_ARMY_FULL_RESULT": str(result)}

    def told():
        return {k: v["status"]
                for k, v in json.loads(result.read_text())["suites"].items()}

    # A calm Mac, and a timing test: it gets the second try like any other.
    runner = Again(1.0, ["FAILED %s - late" % TIMED,
                         "1 failed, 99 passed in 5.00s"], (0,) * 7)
    assert lc.main(tree, env, runner) == 0
    assert [r[0] for r in runner.ran] == ["host_tests"] * 6 + [
        "panel_tests", "phone_tests"]
    assert TIMED in runner.ran[1][1]
    assert [r[2].name for r in runner.ran[4:6]] == ["relay", "relay-ws"]
    assert not (tree / "relay-ws/node_modules").exists()      # borrowed, given back
    for _key, argv, _cwd, given in runner.ran:
        assert "--front" not in argv
        assert "DARK_ARMY_TOOLING_ASLEEP" not in given
    assert told() == dict.fromkeys(
        ("host_tests", "panel_tests", "phone_tests"), "green")
    assert "merge check: test budget" not in capsys.readouterr().out

    # Without the relay's modules, or an iPhone, nothing is proved.
    modules.rmdir()
    monkeypatch.setattr(lc, "iphone", lambda *args: "")
    assert lc.main(tree, env, Runner()) == lc.EXIT_TIMEOUT
    assert told() == {"host_tests": "not_proved", "panel_tests": "green",
                      "phone_tests": "not_proved"}
