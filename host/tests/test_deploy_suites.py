"""`tools/deploy_suites.py`: a deploy's test work in one command.

Two seams. A stub `gate.sh` and `ruff` in a temp checkout show what is run for
each answer; the real `gate.sh` in a temp git repository, with a stub pytest,
shows that only exactly the same code is reused. No test starts a real suite.
"""

import importlib.util
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "deploy_suites", ROOT / "tools" / "deploy_suites.py")
deploy_suites = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(deploy_suites)

FULL = "run pytest-full 7 --closing -- .venv/bin/pytest -q -n 8 -p no:cacheprovider"
SWIFT = "run swift 7 -- sh -c swift build --build-tests && python3 ../tools/panel_tests.py"
GUARD = "run pytest-guard 7"

pytestmark = pytest.mark.slow  # a shell and git

STUB_GATE = """#!/usr/bin/env bash
here="$(cd "$(dirname "$0")" && pwd)"
echo "$*" >> "$here/calls"
if [ "$1" = reuse ]; then
    [ -f "$here/reuse-$2" ] || { echo "RERUN no run recorded"; exit 1; }
    cat "$here/reuse-$2"
    exit "$(cat "$here/reuse-rc" 2>/dev/null || echo 0)"
fi
[ -f "$here/out-$2" ] && cat "$here/out-$2"
exit "$(cat "$here/rc-$2" 2>/dev/null || echo 0)"
"""


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def checkout(tmp_path):
    root = tmp_path / "repo"
    _script(root / deploy_suites.GATE, STUB_GATE)
    _script(root / "host/.venv/bin/ruff",
            '#!/usr/bin/env bash\necho "$*" >> "$(dirname "$0")/ruff-calls"\n'
            'exit "$(cat "$(dirname "$0")/ruff-rc" 2>/dev/null || echo 0)"\n')
    _git(root, "init", "-q")
    _git(root, "commit", "-q", "--allow-empty", "-m", "base")
    return root


def _run(root, scratch, *argv, number=7):
    return deploy_suites.main(list(argv), root=root, scratch=scratch,
                              number=number)


def _calls(root):
    path = root / deploy_suites.GATE
    calls = path.with_name("calls")
    return calls.read_text().splitlines() if calls.exists() else []


def _answer(root, name, text):
    (root / deploy_suites.GATE).with_name(name).write_text(text)


def _reusable(root, tmp_path, gate="pytest-full", head=None):
    log = tmp_path / ("old-%s.log" % gate)
    head = head or subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
        capture_output=True, text=True).stdout.strip()
    log.write_text("head: %s\n" % head)
    _answer(root, "reuse-" + gate, "REUSE %s\nexit: 0\npassed: 42\n" % log)


def test_nothing_recorded_runs_both_suites_and_lint(checkout, tmp_path, capsys):
    scratch = tmp_path / "s"
    _answer(checkout, "out-pytest-full",
            "suite lock: acquired (pytest-full) after 2m 3s\n"
            "===== 25000 passed, 3 skipped in 180.00s =====\n")
    assert _run(checkout, scratch) == 0
    out = capsys.readouterr().out
    assert _calls(checkout) == [
        "reuse pytest-full", FULL, "reuse swift", SWIFT]
    assert ("PASSED host — 8 helpers in the queue, waited 2m 3s, "
            "25000 tests") in out
    assert "PASSED lint" in out and "PASSED panel" in out
    assert (checkout / "host/.venv/bin/ruff-calls").read_text() == "check .\n"
    assert scratch.stat().st_mode & 0o777 == 0o700


def test_a_reused_result_runs_the_guard_set_and_lint(checkout, tmp_path, capsys):
    _reusable(checkout, tmp_path)
    _reusable(checkout, tmp_path, "swift")
    assert _run(checkout, tmp_path / "s") == 0
    out = capsys.readouterr().out
    assert _calls(checkout) == ["reuse pytest-full", GUARD, "reuse swift"]
    assert "REUSED host — passed 2" in out and "42 tests, same code" in out
    assert "REUSED panel" in out and "PASSED lint" in out
    assert (checkout / "host/.venv/bin/ruff-calls").exists()


def test_main_over_its_test_limit_is_red_though_a_run_could_be_reused(
        checkout, tmp_path, capsys):
    _reusable(checkout, tmp_path)
    _script(checkout / "tools/suite_budget.py",
            "import sys\nsys.exit(sys.argv[1:] == ['check'])\n")
    assert _run(checkout, tmp_path / "s", "--suite", "host") == 1
    assert "RED host" in capsys.readouterr().out and not _calls(checkout)


def test_a_run_from_another_commit_reruns(checkout, tmp_path):
    _reusable(checkout, tmp_path, head="0" * 40)
    assert _run(checkout, tmp_path / "s", "--suite", "host") == 0
    assert _calls(checkout) == ["reuse pytest-full", FULL]


def test_a_red_guard_set_blocks_a_reused_result(checkout, tmp_path, capsys):
    _reusable(checkout, tmp_path)
    _answer(checkout, "rc-pytest-guard", "1")
    _answer(checkout, "out-pytest-guard", "FAILED tests/test_x.py::t - no\n")
    assert _run(checkout, tmp_path / "s", "--suite", "host") == 1
    out = capsys.readouterr().out
    assert "RED host — the guard set" in out
    assert "FAILED tests/test_x.py::t" in out


@pytest.mark.parametrize("answer,code", [
    ("RERUN files changed since the run\n", "1"),
    ("REUSE /nowhere/gate.log\npassed: 3\n", "1"),
    ("REUSE /nowhere/gate.log\npassed: 3\n", "0"),
    ("Traceback (most recent call last):\n", "2"),
    ("REUSE\n", "0"),
    ("", "0"),
])
def test_an_odd_or_failing_answer_reruns(checkout, tmp_path, answer, code):
    _answer(checkout, "reuse-pytest-full", answer)
    _answer(checkout, "reuse-rc", code)
    assert _run(checkout, tmp_path / "s", "--suite", "host") == 0
    assert _calls(checkout) == ["reuse pytest-full", FULL]


@pytest.mark.parametrize("rc,exit_code,words", [
    ({"rc-pytest-full": "1"}, 1, "RED host"),
    ({"rc-swift": "3"}, 1, "RED panel"),
    ({"rc-pytest-full": "75"}, 75, "WAITED OUT host"),
    ({"rc-pytest-full": "76"}, 76, "STUCK host"),
    ({"rc-pytest-full": "75", "rc-swift": "1"}, 1, "RED panel"),
])
def test_anything_not_green_exits_non_zero(
        checkout, tmp_path, capsys, rc, exit_code, words):
    for name, value in rc.items():
        _answer(checkout, name, value)
    assert _run(checkout, tmp_path / "s") == exit_code
    assert words in capsys.readouterr().out
    assert not any("classify" in call for call in _calls(checkout))


def test_a_lint_failure_exits_non_zero(checkout, tmp_path, capsys):
    (checkout / "host/.venv/bin/ruff-rc").write_text("1")
    assert _run(checkout, tmp_path / "s", "--suite", "lint") == 1
    assert "RED lint" in capsys.readouterr().out
    assert _calls(checkout) == []


def test_pruning_keeps_ten_calls_and_the_newest_ledger_rows(tmp_path):
    scratch = tmp_path / "s"
    scratch.mkdir()
    for number in range(1, 16):
        (scratch / ("gate-pytest-guard-d%d-a0.log" % number)).write_text("x")
    (scratch / "gate-pytest-full-d1-a0.log").write_text("x")
    (scratch / "gate-pytest-full-d2-a0.stuck1.log").write_text("x")
    (scratch / "notes.log").write_text("x")
    (scratch / "gate-keep-d1-a0.txt").write_text("x")
    (scratch / "gate-folder-d1-a0.log").mkdir()
    outside = tmp_path / "outside.log"
    outside.write_text("x")
    (scratch / "gate-link-d1-a0.log").symlink_to(outside)
    (scratch / "ship-attempts.json").write_text(json.dumps(
        {"gate": "pytest-full", "dispatch": 1, "attempt": 0}) + "\n")
    deploy_suites.prune(scratch)
    left = {p.name for p in scratch.iterdir()}
    assert left == {"gate-pytest-guard-d%d-a0.log" % n for n in range(6, 16)} | {
        "gate-pytest-full-d1-a0.log", "notes.log", "gate-keep-d1-a0.txt",
        "gate-folder-d1-a0.log", "gate-link-d1-a0.log", "ship-attempts.json"}
    assert outside.exists()


def test_pruning_refuses_a_linked_folder(tmp_path, capsys):
    real = tmp_path / "real"
    real.mkdir()
    for number in range(1, 16):
        (real / ("gate-swift-d%d-a0.log" % number)).write_text("x")
    link = tmp_path / "link"
    link.symlink_to(real)
    deploy_suites.prune(link)
    assert len(list(real.iterdir())) == 15
    assert "linked folder" in capsys.readouterr().out


# --- the real gate.sh: only exactly the same code is reused ----------------------


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.invalid",
                    "-c", "user.name=t", "-c", "commit.gpgsign=false",
                    "-c", "core.hooksPath=/dev/null", *args],
                   check=True, capture_output=True)


@pytest.fixture
def real_gate(tmp_path):
    root = tmp_path / "repo"
    (root / ".claude/skills/buildidea").mkdir(parents=True)
    for name in ("gate.sh", "low-priority.sh"):
        shutil.copy2(ROOT / ".claude/skills/buildidea" / name,
                     root / ".claude/skills/buildidea" / name)
    _script(root / "host/.venv/bin/pytest",
            '#!/usr/bin/env bash\necho "$*" >> ../../pytest-calls\n'
            'echo "5 passed in 0.10s"\n')
    _script(root / "host/.venv/bin/ruff", "#!/usr/bin/env bash\nexit 0\n")
    (root / "tools").mkdir()
    (root / "tools/touched_tests.py").write_text(
        "print('GUARD: 1 files')\n"
        "print('argv: .venv/bin/pytest -q tests/test_guard.py')\n")
    (root / "host/code.py").write_text("x = 1\n")
    (root / ".gitignore").write_text("host/.venv/\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _full_runs(tmp_path):
    calls = (tmp_path / "pytest-calls").read_text().splitlines()
    return sum("-n 8" in line for line in calls), sum(
        "test_guard" in line for line in calls)


def _commit(root, scratch):
    _git(root, "commit", "-q", "--allow-empty", "-m", "next")


def _change(root, scratch):
    (root / "host/code.py").write_text("x = 2\n")


def _new_file(root, scratch):
    (root / "host/new.py").write_text("y = 1\n")


def _lose_the_log(root, scratch):
    for log in scratch.glob("gate-pytest-full-*.log"):
        log.unlink()


@pytest.mark.parametrize("change", [_change, _new_file, _commit, _lose_the_log])
def test_anything_but_the_same_code_reruns(real_gate, tmp_path, capsys, change):
    scratch = tmp_path / "s"
    assert _run(real_gate, scratch, "--suite", "host", number=1) == 0
    assert _run(real_gate, scratch, "--suite", "host", number=2) == 0
    assert _full_runs(tmp_path) == (1, 1)
    assert "REUSED host" in capsys.readouterr().out
    change(real_gate, scratch)
    assert _run(real_gate, scratch, "--suite", "host", number=3) == 0
    assert _full_runs(tmp_path) == (2, 1)
    assert "PASSED host — 8 helpers" in capsys.readouterr().out
