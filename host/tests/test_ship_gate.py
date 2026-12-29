"""The buildidea run's gate helper, `.claude/skills/buildidea/gate.sh`, and the briefs
that route their gates through it.

The 21 Sep 2026 audit of four implement runs found the full host suite —
nine to ten minutes single-process under fleet load — run four to six times
per card, a baseline that was never green, every helper retyping the ledger
row and the worktree recipe by hand, and every phone card sent through a
security review by a blanket `ios/BobPhone/` match. These tests pin the
helper's behaviour on a throwaway repository and the words in the briefs
that make the helper the route.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.gate_setup import quick_toolchain  # noqa: F401  (a fixture)

pytestmark = pytest.mark.usefixtures("quick_toolchain")

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / ".claude/skills/buildidea/gate.sh"
PYTEST = Path(sys.executable).with_name("pytest")


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
        cwd=cwd, check=True, capture_output=True, text=True,
    ).stdout


def _gate(repo: Path, scratch: Path, *args: str, cwd: Path | None = None,
          extra_env: dict[str, str] | None = None,
          script: Path = GATE) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(script), *args], cwd=cwd or repo,
                          env=_gate_env(scratch, extra_env), capture_output=True, text=True)


def _gate_env(scratch: Path, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    # The helper's pytest boots carry no plugin autoload: the throwaway repo
    # needs none, and each boot was 1.5 s of xdist/asyncio/timeout imports.
    # The suite lock is a scratch file and the re-entry variable is dropped, so
    # a run of this file never queues behind (or ahead of) a real agent's suite.
    env = {k: v for k, v in os.environ.items() if k not in (
        "DARK_ARMY_SUITE_LOCK_HELD", "DARK_ARMY_SIMULATOR_LOCK_HELD",
        "DARK_ARMY_SIMULATOR_LOCK_TIMEOUT")}
    # A phone case names a real iPhone: its lock is a scratch file too.
    env.update(SCRATCH=str(scratch), SHIP_PYTEST=str(PYTEST),
               DARK_ARMY_SIMULATOR_LOCK_DIR=str(scratch / "simulator-locks"),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
               DARK_ARMY_SUITE_LOCK=str(scratch / "suite.lock"),
               # Never the Mac's own crash reports.
               DARK_ARMY_CRASH_DIR=str(scratch / "crashes"),
               DARK_ARMY_CRASH_WAIT="0")
    env.update(extra_env or {})
    return env


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory) -> tuple[Path, str]:
    """The committed repository `run` copies, built once per module, and its
    HEAD. `core.trustctime=false` and `core.checkStat=minimal` because a copy
    keeps mtimes but not inodes or ctimes (`test_merge_card._template_repo`)."""
    repo = tmp_path_factory.mktemp("ship-gate-template") / "repo"
    (repo / "host" / "tests").mkdir(parents=True)
    (repo / "host/tests/test_thing.py").write_text(
        "def test_a():\n    assert True\n\n\ndef test_b():\n    assert False\n", encoding="utf-8")
    _git(repo, "init", "-q", "--template=", ".")
    _git(repo, "config", "core.trustctime", "false")
    _git(repo, "config", "core.checkStat", "minimal")
    # No detached `git maintenance run` racing the copy (`test_merge_card`).
    _git(repo, "config", "maintenance.auto", "false")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo, _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def run(tmp_path: Path, _template_repo):
    """A committed repository with one test file — one green test, one red —
    and a scratch directory outside it holding the Phase 0 baseline."""
    template, head = _template_repo
    repo = tmp_path / "repo"
    shutil.copytree(template, repo, symlinks=True)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "pre-ship-head.txt").write_text(head, encoding="utf-8")
    (scratch / "pre-ship.patch").write_text("", encoding="utf-8")
    (scratch / "pre-ship-staged.patch").write_text("", encoding="utf-8")
    (scratch / "pre-ship-status.txt").write_text("", encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text("host/dark_army_daemon/other.py\n", encoding="utf-8")
    (scratch / "ship-delta.patch").write_text("+one\n+two\n-three\n", encoding="utf-8")
    # A baseline worktree a test leaves lives in `tmp_path` like all the rest,
    # so nothing is run to take it down.
    return repo, scratch


def _ledger(scratch: Path) -> list[dict]:
    return [json.loads(line) for line in (scratch / "ship-attempts.json").read_text(encoding="utf-8").splitlines() if line]


def test_the_helper_refuses_to_run_without_a_scratch_directory(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
    done = subprocess.run(["bash", str(GATE), "lane"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert done.returncode == 2 and "SCRATCH" in done.stderr


def test_a_repair_dispatch_prints_the_report_line_and_the_first_does_not(run):
    repo, scratch = run
    first = _gate(repo, scratch, "dispatch", "1", "initial")
    assert first.returncode == 0 and "REPORT:" not in first.stdout
    repair = _gate(repo, scratch, "dispatch", "2", "audit")
    assert repair.returncode == 0
    assert ("REPORT: dark_army_report_step step=repair round=1 cause=audit"
            in repair.stdout.splitlines())


def test_dispatch_writes_the_orchestrator_row_the_briefs_describe(run):
    repo, scratch = run
    assert _gate(repo, scratch, "dispatch", "1", "initial").returncode == 0
    (row,) = _ledger(scratch)
    assert row == {"gate": "dispatch", "attempt": None, "failing_ids": [], "delta_digest": "",
                   "exit": None, "dispatch": 1, "reason": "initial"}


def test_run_logs_counts_and_stops_on_the_same_failure_twice(run):
    """Attempt 0 is the first run; the same ids red on the next attempt exit 4
    — the same-failure stop — and a spent budget exits 3 without running."""
    repo, scratch = run
    red = ["sh", "-c", 'echo "FAILED tests/test_thing.py::test_b - boom"; exit 1']
    first = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert first.returncode == 1
    assert (scratch / "gate-pytest-targeted-d1-a0.log").exists()
    second = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert second.returncode == 4 and "SAME FAILURE TWICE" in second.stdout
    rows = _ledger(scratch)
    assert [r["attempt"] for r in rows] == [0, 1]
    assert all(r["failing_ids"] == ["tests/test_thing.py::test_b"] and r["exit"] == 1 and r["dispatch"] == 1 for r in rows)
    assert all(len(r["delta_digest"]) == 16 for r in rows)
    third = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert third.returncode == 4  # attempt 2 of 3 runs, and the ids are the same again
    fourth = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert fourth.returncode == 3 and "BUDGET SPENT" in fourth.stdout
    assert len(_ledger(scratch)) == 3, "a refused run writes no row"


def _say(*lines: str) -> list[str]:
    """A fake gate command printing each line byte-for-byte (lines travel as
    positional arguments, never interpolated into the -c string)."""
    return ["sh", "-c", 'for l in "$@"; do printf "%s\\n" "$l"; done; exit 1', "sh", *lines]


def test_an_id_with_a_space_is_read_whole_and_counted_once(run):
    repo, scratch = run
    a = "tests/test_x.py::test_y[ /clear]"
    b = "tests/test_x.py::test_y[# comment]"
    c = "tests/test_x.py::test_z[a - b]"
    d = "tests/test_x.py::test_plain"
    done = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *_say(
        f"FAILED {a} - AssertionError: boom [with] - dash",
        f"FAILED {a} - AssertionError: boom [with] - dash",
        f"FAILED {b} - AssertionError",
        f"ERROR {c} - RuntimeError: setup - [fail]",
        f"FAILED {d} - RuntimeError: no - msg]"))
    assert done.returncode == 1
    assert "4 failing id(s) counted" in done.stdout
    assert _ledger(scratch)[-1]["failing_ids"] == sorted([a, b, c, d])


@pytest.mark.parametrize("line, expected", [
    ("FAILED tests/t.py::test_y[x]y] - E", "tests/t.py::test_y[x]y]"),
    ("FAILED tests/t.py::test_y[p[q] - E: a - b", "tests/t.py::test_y[p[q]"),
    ("FAILED tests/t.py::test_y[this is not [toml] - E", "tests/t.py::test_y[this is not [toml]"),
    ("FAILED tests/t.py::test_y[whole-\x1b[31;42m-1-2] - E", "tests/t.py::test_y[whole-\x1b[31;42m-1-2]"),
    ("FAILED tests/t.py::test_y[Nothing - every check above ran.] - AssertionErr...",
     "tests/t.py::test_y[Nothing - every check above ran.]"),
    ("FAILED tests/t.py::test_y[" + "x" * 300 + "]", "tests/t.py::test_y[" + "x" * 300 + "]"),
    ("FAILED tests/t.py::test_plain - RuntimeError: no - msg]", "tests/t.py::test_plain"),
    ("FAILED tests/t.py::test_a - boom [with] - dash", "tests/t.py::test_a"),
    ("FAILED tests/t.py::test_y[whole-\x1b[31;42m-1-2] - KeyError: ends]", "tests/t.py::test_y[whole-\x1b[31;42m-1-2]"),
    ("FAILED tests/t.py::test_y[this is not [toml] - E: bad [x]", "tests/t.py::test_y[this is not [toml]"),
    ("FAILED tests/t.py::test_y[p[q] - E: ends]", "tests/t.py::test_y[p[q]"),
], ids=["closes-early", "never-closes", "toml", "sgr", "dash-in-param", "long-no-msg",
        "plain-msg-bracket", "plain-msg-dash", "sgr-msg-ends-bracket", "toml-msg-ends-bracket",
        "never-closes-msg-ends-bracket"])
def test_the_extraction_rule_keeps_every_id_shape(run, line, expected):
    repo, scratch = run
    _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *_say(line))
    assert _ledger(scratch)[-1]["failing_ids"] == [expected]


def test_a_space_id_on_the_pre_existing_list_stays_out_of_the_row(run):
    """The success criterion: old failures with a space count as zero."""
    repo, scratch = run
    base = "tests/test_vscode_extension.py::test_native_reply_rejects_non_plain_input_before_any_probe"
    (scratch / "pre-existing.txt").write_text(f"{base}[ /clear]\n{base}[# comment]\n", encoding="utf-8")
    done = _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *_say(
        f"FAILED {base}[ /clear] - AssertionError: boom",
        f"FAILED {base}[# comment] - AssertionError: boom"))
    assert done.returncode == 1
    assert "0 failing id(s) counted" in done.stdout
    assert _ledger(scratch)[-1]["failing_ids"] == []


def test_the_same_space_id_twice_stops_the_run(run):
    repo, scratch = run
    line = "FAILED tests/test_x.py::test_y[ /clear] - boom"
    first = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *_say(line))
    second = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *_say(line))
    assert first.returncode == 1
    assert second.returncode == 4 and "SAME FAILURE TWICE" in second.stdout
    assert all(r["failing_ids"] == ["tests/test_x.py::test_y[ /clear]"] for r in _ledger(scratch))


def test_classify_takes_a_space_id_as_one_argument(run):
    repo, scratch = run
    (repo / "host/tests/test_param.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('text', [' /clear', '# comment'])\n"
        "def test_p(text):\n    assert False\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "param")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    ident = "tests/test_param.py::test_p[ /clear]"
    done = _gate(repo, scratch, "classify", ident)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"PRE-EXISTING {ident}"), done.stdout
    assert (scratch / "pre-existing.txt").read_text(encoding="utf-8") == ident + "\n"
    assert (scratch / "baseline-0.log").read_text(encoding="utf-8").count(f"=== {ident}") == 1


def test_the_fast_tier_gate_has_three_attempts(run):
    repo, scratch = run
    green = ["sh", "-c", "echo ok"]
    for _ in range(3):
        assert _gate(repo, scratch, "run", "pytest-fast", "1", "--", *green).returncode == 0
    assert _gate(repo, scratch, "run", "pytest-fast", "1", "--", *green).returncode == 3
    assert _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *green).returncode == 0
    assert "tools/suite_lock.py --label pytest-fast --" in (
        scratch / "gate-pytest-fast-d1-a0.log").read_text(encoding="utf-8").splitlines()[0]


def test_whole_suite_gates_queue_on_the_suite_lock_and_targeted_ones_do_not(run):
    repo, scratch = run
    green = ["sh", "-c", "echo ok"]
    _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *green)
    _gate(repo, scratch, "run", "swift", "1", "--", *green)
    _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *green)
    full = (scratch / "gate-pytest-full-d1-a0.log").read_text(encoding="utf-8")
    swift = (scratch / "gate-swift-d1-a0.log").read_text(encoding="utf-8")
    targeted = (scratch / "gate-pytest-targeted-d1-a0.log").read_text(encoding="utf-8")
    assert "tools/suite_lock.py --label pytest-full --" in full.splitlines()[0]
    assert "tools/suite_lock.py --label swift --" in swift.splitlines()[0]
    assert "suite_lock" not in targeted
    assert (scratch / "suite.lock").exists()


def test_an_argv_already_through_the_wrapper_is_not_wrapped_twice(run):
    repo, scratch = run
    lock = REPO / "tools/suite_lock.py"
    done = _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--",
                 sys.executable, str(lock), "--", "sh", "-c", "echo ok")
    assert done.returncode == 0, done.stdout + done.stderr
    argv = (scratch / "gate-pytest-full-d1-a0.log").read_text(encoding="utf-8").splitlines()[0]
    assert argv.count("suite_lock.py") == 1


def test_a_lock_timeout_is_not_an_attempt(run):
    repo, scratch = run
    held = open(scratch / "suite.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        done = _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", "sh", "-c", "echo ran",
                     extra_env={"DARK_ARMY_SUITE_LOCK_TIMEOUT": "1"})
    finally:
        held.close()
    assert done.returncode == 75, done.stdout + done.stderr
    assert "LOCK TIMEOUT" in done.stdout and "not an attempt" in done.stdout
    assert not (scratch / "ship-attempts.json").exists() or _ledger(scratch) == []
    green = _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", "sh", "-c", "echo ran")
    assert green.returncode == 0 and "attempt 0" in green.stdout


def test_a_still_waiting_run_is_said_as_such_and_is_no_attempt(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "swift", "1", "--", "sh", "-c",
                 "echo 'suite lock: STILL WAITING: 3h 2m since it joined and nothing ran.'; exit 75")
    assert done.returncode == 75, done.stdout + done.stderr
    assert "\nSTILL WAITING: " in done.stdout and "LOCK TIMEOUT" not in done.stdout
    assert "a build stops and reports STATUS: partial" in done.stdout
    assert "a review answers VERDICT: WAIT" in done.stdout
    assert not (scratch / "ship-attempts.json").exists() or _ledger(scratch) == []


def test_an_exit_75_with_no_ids_is_not_an_attempt_either(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "swift", "1", "--", "sh", "-c", "exit 75")
    assert done.returncode == 75 and "LOCK TIMEOUT" in done.stdout
    assert not (scratch / "ship-attempts.json").exists() or _ledger(scratch) == []


@pytest.mark.parametrize("first", [
    "CARD RUNS USED: 20 of 20 test runs; the build stops",
    "STUCK TWICE ON THIS CARD: the queue ended two phone test runs",
    "suite lock: CARD RUNS USED: 20 of 20 test runs; the build stops",
], ids=["used", "stuck-twice", "prefixed"])
@pytest.mark.parametrize("gate", ["pytest-targeted", "swift", "phone-targeted"])
def test_card_runs_refusal_is_no_attempt_and_stops_the_dispatch(run, gate, first):
    """Exit 77 from the card's run allowance: the log's pytest-like lines are
    never read, no row is written, and the dispatch ends."""
    repo, scratch = run
    refused = ["sh", "-c", f'echo "card runs: 20 of 20"; echo "{first}"; '
               'echo "FAILED tests/t.py::test_x - no"; exit 77']
    words = ["AClass"] if gate == "phone-targeted" else refused
    if gate == "phone-targeted":
        # Its command is composed by the helper: stand in for the queue tool.
        bin_dir = scratch / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").write_text(
            f'#!/bin/sh\ncase "$1" in *suite_lock.py) echo "{first}"; exit 77 ;; esac\n'
            f'exec "{sys.executable}" "$@"\n', encoding="utf-8")
        (bin_dir / "python3").chmod(0o755)
        (repo / "ios/BobPhoneTests").mkdir(parents=True)
        (repo / "ios/BobPhone.xcodeproj").mkdir()
        (repo / "ios/BobPhone.xcodeproj/project.pbxproj").write_text(
            "A = {isa = PBXNativeTarget; name = BobPhoneTests; };\n", encoding="utf-8")
        (repo / "ios/BobPhoneTests/AClass.swift").write_text(
            "final class AClass: XCTestCase {\n  func testA() {}\n}\n", encoding="utf-8")
        done = _gate(repo, scratch, "run", gate, "1", "--on", "iPhone 17", "--", *words,
                     extra_env={"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    else:
        done = _gate(repo, scratch, "run", gate, "1", "--", *words)
    assert done.returncode == 3, done.stdout + done.stderr
    lines = done.stdout.splitlines()
    assert lines.count(first) == 2, "the tool's own line, then the helper's repeat"
    assert "not an attempt" in lines[-1]
    assert not (scratch / "ship-attempts.json").exists()


def test_card_runs_leaves_a_not_queued_77_as_it_was(run):
    repo, scratch = run
    turned = ["sh", "-c", 'echo "suite lock: not queued: no such simulator; nothing ran — '
              'not a test failure"; exit 77']
    done = _gate(repo, scratch, "run", "swift", "1", "--", *turned)
    assert done.returncode == 77, done.stdout + done.stderr
    assert done.stdout.splitlines()[-1] == "NOT QUEUED: no such simulator; not an attempt"
    assert not (scratch / "ship-attempts.json").exists()


def test_a_non_pytest_gate_records_its_first_error_line(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "swift", "1", "--", "sh", "-c", 'echo "error: thing.swift:3: no"; exit 1')
    assert done.returncode == 1
    (row,) = _ledger(scratch)
    assert row["gate"] == "swift" and row["failing_ids"] == ["error: thing.swift:3: no"]


def test_classify_names_the_three_classes_and_replays_by_id(run):
    """`test_b` was red at the baseline: PRE-EXISTING. `test_a` and a new
    `test_c` are green or absent there, in a file dirty now, clean at the
    baseline and outside the delta: IN-FLIGHT — another run's work. An id
    whose module the delta touches is YOURS without any replay."""
    repo, scratch = run
    (repo / "host/tests/test_thing.py").write_text(
        "def test_a():\n    assert True\n\n\ndef test_b():\n    assert False\n\n\ndef test_c():\n    assert False\n",
        encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_thing.py::test_b", "tests/test_thing.py::test_a",
                 "tests/test_thing.py::test_c", "tests/test_other.py::test_x")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert any(line.startswith("YOURS tests/test_other.py::test_x (the delta touches host/dark_army_daemon/other.py)") for line in lines)
    assert any(line.startswith("PRE-EXISTING tests/test_thing.py::test_b") for line in lines)
    assert any(line.startswith("IN-FLIGHT tests/test_thing.py::test_a") for line in lines)
    assert any(line.startswith("IN-FLIGHT tests/test_thing.py::test_c") for line in lines)
    assert (scratch / "pre-existing.txt").read_text(encoding="utf-8").split() == ["tests/test_thing.py::test_b"]
    assert set((scratch / "in-flight.txt").read_text(encoding="utf-8").split()) == {
        "tests/test_thing.py::test_a", "tests/test_thing.py::test_c"}
    log = (scratch / "baseline-0.log").read_text(encoding="utf-8")
    assert log.count("=== tests/test_thing.py::") == 3, "one pytest run per id, never the whole suite"
    assert "=== tests/test_other.py" not in log, "an exact owner is never replayed"
    assert (scratch / "baseline" / ".git").exists(), "the worktree lives under the scratch directory"
    assert _git(repo, "status", "--porcelain").rstrip() == " M host/tests/test_thing.py", "the tree itself is untouched"


def test_a_classed_id_stays_out_of_the_ledger_row(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text("tests/test_thing.py::test_b\n", encoding="utf-8")
    red = ["sh", "-c", 'echo "FAILED tests/test_thing.py::test_b - boom"; echo "FAILED tests/test_thing.py::test_z - x"; exit 1']
    _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *red)
    (row,) = _ledger(scratch)
    assert row["failing_ids"] == ["tests/test_thing.py::test_z"]


def test_an_unbuildable_baseline_reports_unavailable_and_treats_the_id_as_yours(run):
    repo, scratch = run
    (scratch / "pre-ship.patch").write_text("--- a/nope\n+++ b/nope\n@@ -1 +1 @@\n-x\n+y\n", encoding="utf-8")
    done = _gate(repo, scratch, "baseline", "tests/test_thing.py::test_b")
    assert done.stdout.startswith("UNAVAILABLE tests/test_thing.py::test_b")
    classified = _gate(repo, scratch, "classify", "tests/test_thing.py::test_b")
    assert classified.stdout.startswith("YOURS tests/test_thing.py::test_b")


def test_snapshot_omits_binary_artifacts(run):
    """A dirty .vsix is the hunk `git apply` cannot replay. Snapshot drops
    it; a text change next to it still lands in the patch."""
    repo, scratch = run
    vsix = repo / "pack.vsix"
    vsix.write_bytes(b"PK\x03\x04old")
    (repo / "host/tests/note.py").write_text("a = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "bin")
    vsix.write_bytes(b"PK\x03\x04new")
    (repo / "host/tests/note.py").write_text("a = 2\n", encoding="utf-8")
    done = _gate(repo, scratch, "snapshot")
    assert done.returncode == 0, done.stderr
    patch = (scratch / "pre-ship.patch").read_text(encoding="utf-8", errors="replace")
    assert "pack.vsix" not in patch
    assert "Binary files" not in patch
    assert "note.py" in patch and "+a = 2" in patch


def test_a_binary_hunk_does_not_make_the_baseline_unbuildable(run):
    """A leftover vsix hunk in a hand-rolled patch is stripped on apply."""
    repo, scratch = run
    (scratch / "pre-ship.patch").write_text(
        "diff --git a/pack.vsix b/pack.vsix\n"
        "index 111..222\n"
        "Binary files a/pack.vsix and b/pack.vsix differ\n",
        encoding="utf-8")
    done = _gate(repo, scratch, "classify", "tests/test_thing.py::test_b")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith("PRE-EXISTING tests/test_thing.py::test_b"), done.stdout


def test_classify_phone_grep_is_yours_when_the_delta_touches_ios(run):
    repo, scratch = run
    (repo / "host/tests/test_phone_terminal.py").write_text(
        "def test_x():\n    assert True\n", encoding="utf-8")
    swift = repo / "ios" / "BobPhone" / "AgentDetailView.swift"
    swift.parent.mkdir(parents=True)
    swift.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "phone")
    (scratch / "pre-ship-head.txt").write_text(
        _git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(
        "ios/BobPhone/AgentDetailView.swift\n", encoding="utf-8")
    swift.write_text("new\n", encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_phone_terminal.py::test_x")
    assert done.returncode == 0, done.stderr + done.stdout
    assert "YOURS tests/test_phone_terminal.py::test_x (the delta touches ios/BobPhone/) — green at baseline" in done.stdout


def test_classify_phone_grep_is_in_flight_when_a_sibling_is_dirty(run):
    """Delta touches one phone file; another phone file is dirty outside
    the delta. A tree-wide grep is IN-FLIGHT on the sibling, not YOURS
    on the prefix — otherwise a concurrent CardDetailView edit makes
    every phone card FAIL verify."""
    repo, scratch = run
    (repo / "host/tests/test_phone_card_write_feedback.py").write_text(
        "def test_dims():\n    assert True\n", encoding="utf-8")
    conv = repo / "ios" / "BobPhone" / "ConversationView.swift"
    card = repo / "ios" / "BobPhone" / "CardDetailView.swift"
    conv.parent.mkdir(parents=True)
    conv.write_text("old-conv\n", encoding="utf-8")
    card.write_text("old-card\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "phone")
    (scratch / "pre-ship-head.txt").write_text(
        _git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(
        "ios/BobPhone/ConversationView.swift\n", encoding="utf-8")
    conv.write_text("new-conv\n", encoding="utf-8")
    card.write_text("new-card\n", encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_phone_card_write_feedback.py::test_dims")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(
        "IN-FLIGHT tests/test_phone_card_write_feedback.py::test_dims"), done.stdout
    assert "ios/BobPhone/CardDetailView.swift" in done.stdout


def test_classify_inventory_grep_is_in_flight_when_a_docs_sibling_is_dirty(run):
    """Inventory tests grep docs/. Delta touches one subject document;
    another is dirty outside the delta. A tree-wide load check is
    IN-FLIGHT on the sibling, not YOURS on the prefix — otherwise a
    concurrent context-panel edit makes every docs card FAIL verify."""
    repo, scratch = run
    (repo / "host/tests/test_ship_context.py").write_text(
        "def test_inventory_check_passes_on_this_tree():\n    assert True\n",
        encoding="utf-8")
    host_doc = repo / "docs" / "context-host.md"
    panel_doc = repo / "docs" / "context-panel.md"
    host_doc.parent.mkdir(parents=True)
    host_doc.write_text("old-host\n", encoding="utf-8")
    panel_doc.write_text("old-panel\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "docs")
    (scratch / "pre-ship-head.txt").write_text(
        _git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(
        "docs/context-host.md\n", encoding="utf-8")
    host_doc.write_text("new-host\n", encoding="utf-8")
    panel_doc.write_text("new-panel\n", encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_ship_context.py::test_inventory_check_passes_on_this_tree")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(
        "IN-FLIGHT tests/test_ship_context.py::test_inventory_check_passes_on_this_tree"
    ), done.stdout
    assert "docs/context-panel.md" in done.stdout


def test_classify_inventory_grep_is_yours_when_only_the_delta_docs_moved(run):
    repo, scratch = run
    (repo / "host/tests/test_ship_context.py").write_text(
        "def test_inventory_check_passes_on_this_tree():\n    assert True\n",
        encoding="utf-8")
    host_doc = repo / "docs" / "context-host.md"
    host_doc.parent.mkdir(parents=True)
    host_doc.write_text("old-host\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "docs")
    (scratch / "pre-ship-head.txt").write_text(
        _git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(
        "docs/context-host.md\n", encoding="utf-8")
    host_doc.write_text("new-host\n", encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_ship_context.py::test_inventory_check_passes_on_this_tree")
    assert done.returncode == 0, done.stderr + done.stdout
    assert "YOURS tests/test_ship_context.py::test_inventory_check_passes_on_this_tree (the delta touches docs/) — green at baseline" in done.stdout


def _broad_red_at_baseline(repo: Path, scratch: Path, test_rel: str, owner_rel: str,
                           id_: str, delta: str) -> subprocess.CompletedProcess[str]:
    """Commit a test that is red and a file under the broad owner, refresh the
    baseline head, edit the owner, and classify the id."""
    test = repo / test_rel
    test.write_text("def test_x():\n    assert False\n", encoding="utf-8")
    owner = repo / owner_rel
    owner.parent.mkdir(parents=True, exist_ok=True)
    owner.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "red at baseline")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(delta, encoding="utf-8")
    owner.write_text("new\n", encoding="utf-8")
    return _gate(repo, scratch, "classify", id_)


def test_classify_inventory_grep_red_at_baseline_is_pre_existing_though_the_delta_touches_docs(run):
    repo, scratch = run
    id_ = "tests/test_ship_context.py::test_x"
    done = _broad_red_at_baseline(repo, scratch, "host/tests/test_ship_context.py",
                                  "docs/context-host.md", id_, "docs/context-host.md\n")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"PRE-EXISTING {id_}"), done.stdout
    assert (scratch / "pre-existing.txt").read_text(encoding="utf-8").split() == [id_]
    assert f"=== {id_}" in (scratch / "baseline-0.log").read_text(encoding="utf-8")


def test_classify_load_set_red_at_baseline_is_pre_existing(run):
    repo, scratch = run
    id_ = "tests/test_ship_context.py::test_x"
    done = _broad_red_at_baseline(repo, scratch, "host/tests/test_ship_context.py",
                                  "CLAUDE.md", id_, "CLAUDE.md\n")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"PRE-EXISTING {id_}"), done.stdout
    assert (scratch / "pre-existing.txt").read_text(encoding="utf-8").split() == [id_]


def test_classify_an_owned_test_file_is_yours_without_replay_even_beside_docs(run):
    repo, scratch = run
    id_ = "tests/test_ship_context.py::test_x"
    done = _broad_red_at_baseline(
        repo, scratch, "host/tests/test_ship_context.py", "docs/context-host.md", id_,
        "host/tests/test_ship_context.py\ndocs/context-host.md\n")
    assert done.returncode == 0, done.stderr + done.stdout
    assert f"YOURS {id_} (the delta touches host/tests/test_ship_context.py)" in done.stdout
    assert "green at baseline" not in done.stdout
    assert not list(scratch.glob("baseline-*.log")), "an exact owner is never replayed"


def test_classify_shim_policy_is_in_flight_when_a_sibling_shim_is_dirty(run):
    repo, scratch = run
    test = repo / "host/tests/test_agent_models_own_checkout.py"
    test.write_text("def test_repo_codex_shims_match_the_shipped_role_policy():\n    assert True\n", encoding="utf-8")
    shims = repo / ".codex/agents"
    shims.mkdir(parents=True)
    implementer = shims / "bc-implementer.toml"
    verifier = shims / "bc-verifier.toml"
    implementer.write_text('model = "old"\n', encoding="utf-8")
    verifier.write_text('model = "old"\n', encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "shim policy")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(".codex/agents/bc-implementer.toml\n", encoding="utf-8")
    implementer.write_text('model = "ours"\n', encoding="utf-8")
    verifier.write_text('model = "theirs"\n', encoding="utf-8")
    id = "tests/test_agent_models_own_checkout.py::test_repo_codex_shims_match_the_shipped_role_policy"
    done = _gate(repo, scratch, "classify", id)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"IN-FLIGHT {id}"), done.stdout
    assert ".codex/agents/bc-verifier.toml" in done.stdout


def test_classify_shim_policy_is_yours_when_the_delta_touches_the_shim(run):
    repo, scratch = run
    (repo / "host/tests/test_agent_models_own_checkout.py").write_text(
        "def test_repo_codex_shims_match_the_shipped_role_policy():\n    assert True\n", encoding="utf-8")
    shim = repo / ".codex/agents/bc-verifier.toml"
    shim.parent.mkdir(parents=True)
    shim.write_text('model = "old"\n', encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "shim policy")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(".codex/agents/bc-verifier.toml\n", encoding="utf-8")
    shim.write_text('model = "ours"\n', encoding="utf-8")
    id = "tests/test_agent_models_own_checkout.py::test_repo_codex_shims_match_the_shipped_role_policy"
    done = _gate(repo, scratch, "classify", id)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"YOURS {id} (the delta touches .codex/agents/)"), done.stdout


def test_classify_shim_policy_is_yours_when_the_delta_touches_agent_models(run):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text("host/dark_army_daemon/agent_models.py\n", encoding="utf-8")
    id = "tests/test_agent_models_own_checkout.py::test_repo_codex_shims_match_the_shipped_role_policy"
    done = _gate(repo, scratch, "classify", id)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"YOURS {id} (the delta touches host/dark_army_daemon/agent_models.py)"), done.stdout


@pytest.mark.parametrize("path", [
    ".claude/agents/bc-planner.md",
    ".codex/agents/bc-planner.toml",
    ".grok/agents/bc-planner.md",
])
def test_classify_brief_readers_are_in_flight_on_any_dirty_agent_tree(run, path):
    repo, scratch = run
    (repo / "host/tests/test_agent_briefs.py").write_text("def test_x():\n    assert True\n", encoding="utf-8")
    brief = repo / path
    brief.parent.mkdir(parents=True)
    brief.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "agent brief")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    brief.write_text("new\n", encoding="utf-8")
    id = "tests/test_agent_briefs.py::test_x"
    done = _gate(repo, scratch, "classify", id)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"IN-FLIGHT {id}"), done.stdout
    assert path in done.stdout


def test_classify_dirty_agent_sibling_wins_over_owned_brief_reader_test(run):
    repo, scratch = run
    test = repo / "host/tests/test_ship_gate.py"
    source = (
        "from pathlib import Path\n"
        "def test_x():\n"
        "    brief = Path(__file__).resolve().parents[2] / '.claude/agents/bc-verifier.md'\n"
        "    assert brief.read_text() == 'old\\n'\n"
    )
    test.write_text(source, encoding="utf-8")
    brief = repo / ".claude/agents/bc-verifier.md"
    brief.parent.mkdir(parents=True)
    brief.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "brief reader")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text("host/tests/test_ship_gate.py\n", encoding="utf-8")
    test.write_text(source + "\n# This run edited the test without changing its result.\n", encoding="utf-8")
    brief.write_text("new\n", encoding="utf-8")
    id = "tests/test_ship_gate.py::test_x"
    done = _gate(repo, scratch, "classify", id)
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(f"IN-FLIGHT {id}"), done.stdout
    assert ".claude/agents/bc-verifier.md" in done.stdout
    assert (scratch / "in-flight.txt").read_text(encoding="utf-8").splitlines() == [id]
    assert not (scratch / "pre-existing.txt").exists()


@pytest.mark.parametrize("delta, verdict, code, named", [
    ("ios/BobPhone/CardDetailView.swift\n", "PHONE: run", 0, "ios/BobPhone/CardDetailView.swift"),
    ("panel/Sources/BobPanel/Settings.swift\n", "PHONE: skip", 1, None),
    (".github/workflows/phone-tests.yml\n", "PHONE: skip", 1, None),
    ("host/dark_army_daemon/board.py\nios/BobPhoneWidget/Widget.swift\n", "PHONE: run", 0,
     "ios/BobPhoneWidget/Widget.swift"),
])
def test_the_phone_gate_is_read_off_the_delta(run, delta, verdict, code, named):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text(delta, encoding="utf-8")
    done = _gate(repo, scratch, "phone")
    assert done.returncode == code, done.stdout + done.stderr
    assert done.stdout.startswith(verdict), done.stdout
    if named:
        assert f"phone: {named}" in done.stdout.splitlines()
        assert "host/" not in done.stdout


def test_the_phone_gate_without_a_delta_reads_the_tree_and_the_snapshot(run):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").unlink()
    (scratch / "pre-ship-status.txt").unlink()
    x = repo / "ios" / "BobPhone" / "X.swift"
    x.parent.mkdir(parents=True)
    x.write_text("x\n", encoding="utf-8")
    done = _gate(repo, scratch, "phone")
    assert done.returncode == 0 and "phone: ios/BobPhone/X.swift" in done.stdout, done.stdout
    assert _gate(repo, scratch, "snapshot").returncode == 0
    done = _gate(repo, scratch, "phone")
    assert done.returncode == 1 and done.stdout.startswith("PHONE: skip"), done.stdout
    (repo / "ios" / "BobPhone" / "Y.swift").write_text("y\n", encoding="utf-8")
    done = _gate(repo, scratch, "phone")
    assert done.returncode == 0, done.stdout
    assert "phone: ios/BobPhone/Y.swift" in done.stdout.splitlines()
    assert "X.swift" not in done.stdout


def test_a_missing_pytest_is_not_an_attempt(run):
    """Exit 127/4/5 with no parsed ids is cwd/argv, not a test failure."""
    repo, scratch = run
    done = _gate(repo, scratch, "run", "pytest-targeted", "1", "--",
                 "sh", "-c", "exit 127")
    assert done.returncode == 127
    assert "OPERATOR" in done.stdout
    assert not (scratch / "ship-attempts.json").exists()
    red = ["sh", "-c", 'echo "FAILED tests/test_thing.py::test_b - boom"; exit 1']
    second = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert second.returncode == 1
    (row,) = _ledger(scratch)
    assert row["attempt"] == 0 and row["failing_ids"] == ["tests/test_thing.py::test_b"]


def test_pytest_gates_run_from_host(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "pytest-targeted", "1", "--",
                 "sh", "-c", "echo ok")
    assert done.returncode == 0, done.stderr + done.stdout
    log = (scratch / "gate-pytest-targeted-d1-a0.log").read_text(encoding="utf-8")
    assert f"cwd: {repo / 'host'}" in log


@pytest.mark.parametrize("gate, ran_in", [
    ("pytest-targeted", "host"), ("swift", "panel"), ("compileall", "host"), ("bundle", "host"),
    ("node", "ios"),
])
def test_the_gates_with_a_home_move_there_by_themselves(run, gate, ran_in):
    repo, scratch = run
    (repo / "ios").mkdir()
    (repo / "panel").mkdir()
    (repo / "panel/Package.swift").write_text("// pkg\n", encoding="utf-8")
    done = _gate(repo, scratch, "run", gate, "1", "--", "sh", "-c", "echo ok", cwd=repo / "ios")
    assert done.returncode == 0, done.stderr + done.stdout
    log = (scratch / f"gate-{gate}-d1-a0.log").read_text(encoding="utf-8")
    assert f"cwd: {repo / ran_in}\n" in log


@pytest.mark.parametrize("gate, words, ran", [
    ("compileall", ["sh", "-c", "cd host && echo ok"], "argv: sh -c echo ok"),
    ("pytest-targeted", ["sh", "-c", "cd host && echo ok"], "argv: sh -c echo ok"),
    ("swift", ["sh", "-c", "cd panel && echo ok"], "-- sh -c echo ok"),
])
def test_a_leading_cd_to_the_gates_own_folder_is_dropped(run, gate, words, ran):
    repo, scratch = run
    (repo / "panel").mkdir()
    done = _gate(repo, scratch, "run", gate, "1", "--", *words)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _argv_line(scratch, f"gate-{gate}-d1-a0.log").endswith(ran)


def test_a_dispatch_that_is_no_number_is_refused_before_anything_runs(run):
    repo, scratch = run
    for words in (("run", "pytest-targeted", "v1", "--", "sh", "-c", "touch ran"),
                  ("dispatch", "v1", "initial")):
        done = _gate(repo, scratch, *words)
        assert done.returncode == 2 and "not 'v1'" in done.stderr
    assert not (repo / "host/ran").exists()
    assert not (scratch / "ship-attempts.json").exists()


def test_two_different_lint_failures_are_not_the_same_one(run):
    repo, scratch = run
    for row, code in (("a.py:1:1: F401 unused", 1), ("b.py:9:1: E741 name", 1)):
        done = _gate(repo, scratch, "run", "ruff", "1", "--", "sh", "-c",
                     f"echo '{row}'; echo 'Found 1 error.'; exit 1")
        assert done.returncode == code, done.stdout
    assert [r["failing_ids"] for r in _ledger(scratch)] == [
        ["a.py:1:1: F401 unused"], ["b.py:9:1: E741 name"]]


def test_the_usage_text_says_where_a_gate_runs_and_ends_at_the_header(tmp_path):
    env = dict(os.environ, SCRATCH=str(tmp_path))
    done = subprocess.run(["bash", str(GATE)], cwd=tmp_path, env=env,
                          capture_output=True, text=True)
    text = done.stdout + done.stderr
    assert "goes into host/ by itself" in text
    assert "end the dispatch (3)." in text
    assert "set -u" not in text


def test_unbuildable_baseline_with_dirty_ios_is_in_flight(run):
    repo, scratch = run
    (repo / "host/tests/test_agent_chatter.py").write_text(
        "def test_sites():\n    assert True\n", encoding="utf-8")
    swift = repo / "ios" / "BobPhone" / "ConversationView.swift"
    swift.parent.mkdir(parents=True)
    swift.write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "chatter")
    (scratch / "pre-ship-head.txt").write_text(
        _git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    (scratch / "pre-ship.patch").write_text(
        "--- a/nope\n+++ b/nope\n@@ -1 +1 @@\n-x\n+y\n", encoding="utf-8")
    swift.write_text("new\n", encoding="utf-8")
    done = _gate(repo, scratch, "classify",
                 "tests/test_agent_chatter.py::test_sites")
    assert done.returncode == 0, done.stderr + done.stdout
    assert done.stdout.startswith(
        "IN-FLIGHT tests/test_agent_chatter.py::test_sites"), done.stdout


@pytest.mark.parametrize("paths, patch_lines, lane, why", [
    ("host/dark_army_daemon/other.py\n", 3, "fast", "lines: 3"),
    ("host/dark_army_daemon/other.py\n", 151, "full", "lines: 151"),
    ("host/setup.py\n", 3, "full", "integration: host/setup.py"),
    # Read by the fast lane's own list, not by the integration review.
    ("panel/Sources/BobPanel/BoardModels.swift\n", 3, "full", "integration: no"),
    ("panel/Sources/BobPanel/Settings.swift\n", 3, "fast", "integration: no"),
    ("ios/BobPhone/Client.swift\n", 3, "full", "security: ios/BobPhone/Client.swift"),
    ("ios/BobPhone/CardDetailView.swift\n", 3, "fast", "security: no"),
    ("panel/Sources/BobPanel/Foo.swift\n", 3, "full", "content: X-Bob-Token"),
])
def test_the_lane_is_read_off_the_delta_alone(run, paths, patch_lines, lane, why):
    """Fast at or under 150 changed lines with no integration path and no
    security floor matched; a phone screen that draws a card is not a door,
    a header in the diff's content is wherever it lives."""
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text(paths, encoding="utf-8")
    body = "".join(f"+line {i}\n" for i in range(patch_lines))
    if why.startswith("content"):
        body = body.replace("+line 0\n", '+    request.setValue(token, forHTTPHeaderField: "X-Bob-Token")\n')
    (scratch / "ship-delta.patch").write_text(body, encoding="utf-8")
    done = _gate(repo, scratch, "lane")
    assert done.stdout.splitlines()[0] == f"LANE: {lane}", done.stdout
    assert why in done.stdout, done.stdout


def test_a_missing_delta_identity_is_the_full_lane(run):
    repo, scratch = run
    (scratch / "ship-delta.patch").unlink()
    assert _gate(repo, scratch, "lane").stdout.startswith("LANE: full (no delta identity")


# The briefs' own words are `test_ship_gate_briefs.py`.
VERIFIER = REPO / ".claude/agents/bc-verifier.md"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


# --- dead worktree registrations ---------------------------------------------------

def _porcelain(repo: Path) -> str:
    return _git(repo, "worktree", "list", "--porcelain")


def _detached(repo: Path, where: Path) -> Path:
    _git(repo, "worktree", "add", "--detach", str(where), "HEAD")
    return where


def test_baseline_remove_forgets_a_registration_whose_folder_is_gone(run):
    import shutil
    repo, scratch = run
    assert _gate(repo, scratch, "baseline", "tests/test_thing.py::test_b").returncode == 0
    base = scratch / "baseline"
    assert str(base.resolve()) in _porcelain(repo)
    shutil.rmtree(base)
    assert "prunable" in _porcelain(repo)
    done = _gate(repo, scratch, "baseline", "--remove")
    assert done.returncode == 0 and "baseline worktree removed" in done.stdout
    assert str(scratch.resolve() / "baseline") not in _porcelain(repo)


def test_snapshot_forgets_dead_registrations_and_keeps_a_present_tree(run):
    import shutil
    repo, scratch = run
    dead = _detached(repo, scratch.parent / "dead")
    live = _detached(repo, scratch.parent / "live")
    shutil.rmtree(dead)
    done = _gate(repo, scratch, "snapshot")
    assert done.returncode == 0 and done.stderr == ""
    listed = _porcelain(repo)
    assert str(dead.resolve()) not in listed
    assert str(live.resolve()) in listed and live.is_dir()
    _git(repo, "worktree", "remove", "--force", str(live))


def test_baseline_remove_still_removes_a_dirty_baseline(run):
    repo, scratch = run
    assert _gate(repo, scratch, "baseline", "tests/test_thing.py::test_b").returncode == 0
    (scratch / "baseline" / "scribble.txt").write_text("dirty\n", encoding="utf-8")
    done = _gate(repo, scratch, "baseline", "--remove")
    assert "baseline worktree removed" in done.stdout
    assert not (scratch / "baseline").exists()
    assert str(scratch.resolve() / "baseline") not in _porcelain(repo)


def test_baseline_remove_never_names_a_plain_folder_to_git(run):
    repo, scratch = run
    (scratch / "baseline").mkdir()
    (scratch / "baseline" / "mine.txt").write_text("keep\n", encoding="utf-8")
    done = _gate(repo, scratch, "baseline", "--remove")
    assert "no baseline worktree to remove" in done.stdout
    assert (scratch / "baseline" / "mine.txt").exists()


def test_snapshot_refuses_the_prune_when_git_would_forget_a_present_folder(run):
    import shutil
    repo, scratch = run
    hollow = _detached(repo, scratch.parent / "hollow")
    (hollow / ".git").unlink()
    dead = _detached(repo, scratch.parent / "dead")
    shutil.rmtree(dead)
    done = _gate(repo, scratch, "snapshot")
    assert done.returncode == 0
    assert "not pruning" in done.stderr and str(hollow.resolve()) in done.stderr
    assert hollow.is_dir()
    assert str(dead.resolve()) in _porcelain(repo)


# --- agent suites run at low priority -------------------------------------

LOW_PRIORITY_SCRIPT = REPO / ".claude/skills/buildidea/low-priority.sh"
def _logged_niceness(scratch: Path, gate: str = "lint", attempt: int = 0) -> int:
    log = (scratch / f"gate-{gate}-d1-a{attempt}.log").read_text(encoding="utf-8").splitlines()
    return int(log[2].strip())


def _caller_niceness() -> int:
    """This process's own, read and never changed: `os.nice(0)` raises EPERM
    for a run that starts at 20."""
    return os.getpriority(os.PRIO_PROCESS, 0)


def test_a_gate_runs_at_low_priority(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "lint", "1", "--", "sh", "-c", "ps -o nice= -p $$")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _logged_niceness(scratch) == max(_caller_niceness(), 10)
    assert (scratch / "gate-lint-d1-a0.log").read_text(encoding="utf-8").splitlines()[-1] == "priority: low"


def test_the_normal_switch_runs_at_the_callers_priority(run, monkeypatch):
    repo, scratch = run
    monkeypatch.setenv("SHIP_PRIORITY", "normal")
    done = _gate(repo, scratch, "run", "lint", "1", "--", "sh", "-c", "ps -o nice= -p $$")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _logged_niceness(scratch) == _caller_niceness()
    assert (scratch / "gate-lint-d1-a0.log").read_text(encoding="utf-8").splitlines()[-1] == "priority: normal"


def test_an_unknown_priority_value_is_refused(run, monkeypatch):
    repo, scratch = run
    monkeypatch.setenv("SHIP_PRIORITY", "fast")
    done = _gate(repo, scratch, "run", "lint", "1", "--", "sh", "-c", "echo MARKER-RAN")
    assert done.returncode == 2
    assert "MARKER-RAN" not in done.stdout
    assert all(row["exit"] != 0 for row in _ledger(scratch) if row["gate"] == "lint")


def test_the_baseline_replay_runs_at_low_priority(run, tmp_path):
    repo, scratch = run
    out = tmp_path / "nice.txt"
    stub = tmp_path / "stub-pytest"
    stub.write_text(f'#!/bin/sh\nps -o nice= -p $$ > "{out}"\necho "$4 PASSED"\n', encoding="utf-8")
    stub.chmod(0o755)
    env = dict(os.environ, SCRATCH=str(scratch), SHIP_PYTEST=str(stub))
    done = subprocess.run(["bash", str(GATE), "classify", "tests/test_thing.py::test_a"], cwd=repo,
                          env=env, capture_output=True, text=True)
    assert "YOURS tests/test_thing.py::test_a" in done.stdout, done.stdout + done.stderr
    nice = int(out.read_text(encoding="utf-8").strip())
    assert nice == max(_caller_niceness(), 10)


def test_a_wrapped_command_inside_another_stays_at_ten(monkeypatch):
    monkeypatch.delenv("SHIP_PRIORITY", raising=False)
    done = subprocess.run(
        ["bash", str(LOW_PRIORITY_SCRIPT), "bash", str(LOW_PRIORITY_SCRIPT),
         "sh", "-c", "ps -o nice= -p $$"], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert int(done.stdout.strip()) == max(_caller_niceness(), 10)


@pytest.mark.parametrize("current, asked", [
    ("0", "10"), ("4", "6"), ("10", None), ("15", None), ("", "10")])
def test_the_helper_asks_nice_for_exactly_what_is_missing(tmp_path, monkeypatch,
                                                          current, asked):
    """Stand-in `ps` and `nice`, so a missing `nice` shows even from a caller
    that is already at 10."""
    monkeypatch.delenv("SHIP_PRIORITY", raising=False)
    record = tmp_path / "nice.args"
    for name, body in (("ps", f"echo '{current}'"),
                       ("nice", f'echo "$2" > "{record}"; shift 2; exec "$@"')):
        stub = tmp_path / name
        stub.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        stub.chmod(0o755)
    env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", str(LOW_PRIORITY_SCRIPT), "echo", "ran"],
                          env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (0, "ran\n"), done.stderr
    assert (record.read_text().strip() if record.exists() else None) == asked


def test_a_missing_command_is_still_an_operator_error(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", "/nonexistent/pytest")
    assert done.returncode == 127
    assert "OPERATOR" in done.stdout
    assert not (scratch / "ship-attempts.json").exists() or not _ledger(scratch)


# --- the verifier reuses a re-proved green full run ------------------------------
#
# `gate.sh fingerprint` / `gate.sh reuse`: the builder's `gate.sh run` stamps a
# fingerprint before and after a full run; the verifier recomputes it itself and
# either accepts the log (`REUSE`) or runs the suite again (`RERUN <reason>`).

PYTEST_CANON = [".venv/bin/pytest", "-q", "-n", "8", "-p", "no:cacheprovider"]
SWIFT_CANON = ["sh", "-c", "swift build --build-tests && python3 ../tools/panel_tests.py"]
STUB_PYTEST = (
    "#!/bin/sh\n"
    'printf "%s\\n" "${STUB_SUMMARY:-5 passed in 0.10s}"\n'
    '[ -n "${STUB_TOUCH:-}" ] && echo moved >> "$STUB_TOUCH"\n'
    "exit ${STUB_EXIT:-0}\n"
)
STUB_SWIFT = (
    "#!/bin/sh\n"
    '[ "$1" = "--version" ] && { echo "stub swift 1.0"; exit 0; }\n'
    "exit 0\n"
)
#: Stands in for `tools/panel_tests.py`, which prints this one line last.
STUB_PANEL_TESTS = (
    "import os\n"
    "print(os.environ.get('STUB_SWIFT_SUMMARY')\n"
    "      or 'Executed 12 tests, with 0 tests skipped and 0 failures in 1.0 seconds')\n"
)


@pytest.fixture
def reuse_env(run, tmp_path):
    """The `run` repository with a git-ignored stub pytest, a committed
    `panel/` and a stub `swift` first on PATH."""
    repo, scratch = run
    stub = repo / "host/.venv/bin/pytest"
    stub.parent.mkdir(parents=True)
    stub.write_text(STUB_PYTEST, encoding="utf-8")
    stub.chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "swift").write_text(STUB_SWIFT, encoding="utf-8")
    (bin_dir / "swift").chmod(0o755)
    (repo / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    (repo / "panel").mkdir()
    (repo / "panel/Package.swift").write_text("// pkg\n", encoding="utf-8")
    (repo / "tools").mkdir(exist_ok=True)
    (repo / "tools/panel_tests.py").write_text(STUB_PANEL_TESTS, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "stubs")
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return repo, scratch, env


def _full(repo, scratch, env, cmd=PYTEST_CANON, gate="pytest-full", **more):
    closing = ["--closing"] if gate == "pytest-full" else []
    return _gate(repo, scratch, "run", gate, "1", *closing, "--", *cmd,
                 extra_env={**env, **more})


def _reuse(repo, scratch, env, gate="pytest-full"):
    return _gate(repo, scratch, "reuse", gate, extra_env=env)


def _first(done) -> str:
    return done.stdout.splitlines()[0]


def test_reuse_accepts_an_unchanged_green_full_run(reuse_env):
    repo, scratch, env = reuse_env
    assert _full(repo, scratch, env).returncode == 0
    done = _reuse(repo, scratch, env)
    assert done.returncode == 0, done.stdout
    assert _first(done).startswith("REUSE ") and _first(done).endswith("gate-pytest-full-d1-a0.log")
    assert "passed: 5" in done.stdout and "exit: 0" in done.stdout
    assert "fingerprint: " in done.stdout


def test_reuse_strips_the_lock_wrapper_it_is_given(reuse_env):
    """The logged argv is `python3 …/suite_lock.py --label … -- <canonical>`."""
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    argv = (scratch / "gate-pytest-full-d1-a0.log").read_text(encoding="utf-8").splitlines()[0]
    assert "suite_lock.py --label pytest-full -- .venv/bin/pytest" in argv
    assert _first(_reuse(repo, scratch, env)).startswith("REUSE ")


def test_reuse_refuses_after_one_changed_byte(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    with open(repo / "host/tests/test_thing.py", "a", encoding="utf-8") as fh:
        fh.write("\n")
    done = _reuse(repo, scratch, env)
    assert done.returncode == 1 and _first(done) == "RERUN files changed since the run"


def test_reuse_refuses_a_new_untracked_file(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    (repo / "new.txt").write_text("x", encoding="utf-8")
    assert _first(_reuse(repo, scratch, env)) == "RERUN files changed since the run"


def test_reuse_refuses_a_renamed_untracked_file(reuse_env):
    """The case `delta_digest` misses: the bytes are the same, the name is not."""
    repo, scratch, env = reuse_env
    (repo / "a.txt").write_text("same", encoding="utf-8")
    _full(repo, scratch, env)
    (repo / "a.txt").rename(repo / "b.txt")
    assert _first(_reuse(repo, scratch, env)) == "RERUN files changed since the run"


def _commit_all(repo, message="later"):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message, "--allow-empty")


@pytest.mark.parametrize("gate, cmd", [("pytest-full", PYTEST_CANON), ("swift", SWIFT_CANON)])
def test_reuse_survives_a_commit_of_the_same_tracked_files(reuse_env, gate, cmd):
    repo, scratch, env = reuse_env
    (repo / "host/tests/test_thing.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    assert _full(repo, scratch, env, cmd=cmd, gate=gate).returncode == 0
    _commit_all(repo)
    done = _reuse(repo, scratch, env, gate=gate)
    assert done.returncode == 0 and _first(done).startswith("REUSE "), done.stdout


def test_reuse_log_names_the_commit_of_its_run(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    log = (scratch / "gate-pytest-full-d1-a0.log").read_text(encoding="utf-8")
    assert f"head: {_git(repo, 'rev-parse', 'HEAD').strip()}" in log.splitlines()


def test_reuse_refuses_a_log_that_names_no_commit(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    log = scratch / "gate-pytest-full-d1-a0.log"
    text = log.read_text(encoding="utf-8")
    log.write_text("".join(l + "\n" for l in text.splitlines() if not l.startswith("head: ")),
                   encoding="utf-8")
    assert _first(_reuse(repo, scratch, env)) == "RERUN log incomplete"


@pytest.mark.parametrize("name", ["new.txt", "host/tests/test_thing.py"],
                         ids=["adds-a-file", "changes-a-byte"])
def test_reuse_refuses_a_commit_that_is_not_the_same_files(reuse_env, name):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    with open(repo / name, "a", encoding="utf-8") as fh:
        fh.write("\n")
    _commit_all(repo)
    assert _first(_reuse(repo, scratch, env)) == "RERUN files changed since the run"


def test_reuse_refuses_a_file_that_became_tracked(reuse_env):
    """The bytes never move: only what `git ls-files` answers does."""
    repo, scratch, env = reuse_env
    (repo / "new.txt").write_text("x", encoding="utf-8")
    _full(repo, scratch, env)
    assert _first(_reuse(repo, scratch, env)).startswith("REUSE ")
    _commit_all(repo)
    assert _first(_reuse(repo, scratch, env)) == "RERUN files changed since the run"


def test_reuse_refuses_a_commit_that_is_no_descendant(reuse_env):
    """A sibling commit with the very same files."""
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    side = _git(repo, "commit-tree", "HEAD^{tree}", "-p", "HEAD~1", "-m", "side").strip()
    _git(repo, "checkout", "-q", "--detach", side)
    done = _reuse(repo, scratch, env)
    assert done.returncode == 1
    assert _first(done) == "RERUN the run's commit is not in HEAD's history"


def test_a_fingerprint_of_any_other_name_keeps_the_commit(reuse_env):
    repo, scratch, env = reuse_env

    def print_of():
        return _gate(repo, scratch, "fingerprint", "other", extra_env=env).stdout.strip()

    before = print_of()
    _commit_all(repo)
    assert print_of() != before


def test_reuse_refuses_a_red_last_run_even_after_an_older_green_one(reuse_env):
    repo, scratch, env = reuse_env
    assert _full(repo, scratch, env).returncode == 0
    _full(repo, scratch, env, STUB_EXIT="1", STUB_SUMMARY="1 failed, 4 passed in 0.1s")
    assert _first(_reuse(repo, scratch, env)) == "RERUN last run was red"


def test_reuse_refuses_when_nothing_was_recorded(reuse_env):
    repo, scratch, env = reuse_env
    assert _first(_reuse(repo, scratch, env)) == "RERUN no run recorded"


def test_reuse_refuses_a_missing_or_old_format_log(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    log = scratch / "gate-pytest-full-d1-a0.log"
    text = log.read_text(encoding="utf-8")
    log.write_text("".join(l + "\n" for l in text.splitlines() if not l.startswith(("fingerprint-", "exit:"))),
                   encoding="utf-8")
    assert _first(_reuse(repo, scratch, env)) == "RERUN log incomplete"
    log.unlink()
    assert _first(_reuse(repo, scratch, env)) == "RERUN log missing"


def test_reuse_refuses_a_run_whose_files_moved(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env, STUB_TOUCH=str(repo / "host/tests/test_thing.py"))
    assert _first(_reuse(repo, scratch, env)) == "RERUN files moved during the run"


def test_reuse_refuses_a_non_canonical_command(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env, cmd=[*PYTEST_CANON, "-k", "thing"])
    assert _first(_reuse(repo, scratch, env)) == "RERUN not the canonical command"


@pytest.mark.parametrize("summary", ["0 passed in 0.1s", "1 failed, 4 passed in 0.1s", "collected nothing"])
def test_reuse_refuses_no_passing_summary(reuse_env, summary):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env, STUB_SUMMARY=summary)
    assert _first(_reuse(repo, scratch, env)) == "RERUN no passing summary"


def test_reuse_refuses_when_ledger_and_log_disagree(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    log = scratch / "gate-pytest-full-d1-a0.log"
    log.write_text(log.read_text(encoding="utf-8").replace("exit: 0", "exit: 1"), encoding="utf-8")
    assert _first(_reuse(repo, scratch, env)) == "RERUN log and ledger disagree"


def test_reuse_refuses_a_changed_toolchain(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)
    done = _reuse(repo, scratch, {**env, "PYTEST_ADDOPTS": "-x"})
    assert _first(done) == "RERUN files changed since the run"


def test_reuse_refuses_when_the_helper_itself_changed(reuse_env):
    repo, scratch, env = reuse_env
    helper = repo / ".claude/skills/buildidea/gate.sh"
    helper.parent.mkdir(parents=True)
    helper.write_text("#!/bin/bash\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "helper")
    _full(repo, scratch, env)
    assert _first(_reuse(repo, scratch, env)).startswith("REUSE ")
    helper.write_text("#!/bin/bash\n# edited\n", encoding="utf-8")
    assert _first(_reuse(repo, scratch, env)) == "RERUN the gate helper itself changed"


def test_reuse_refuses_a_gate_it_does_not_cover(reuse_env):
    repo, scratch, env = reuse_env
    done = _reuse(repo, scratch, env, gate="pytest-targeted")
    assert done.returncode == 1 and _first(done) == "RERUN not a reusable gate"


def test_reuse_swift_green_and_red(reuse_env):
    repo, scratch, env = reuse_env
    assert _full(repo, scratch, env, cmd=SWIFT_CANON, gate="swift").returncode == 0
    log = (scratch / "gate-swift-d1-a0.log").read_text(encoding="utf-8")
    assert f"cwd: {(repo / 'panel').resolve()}" in log or f"cwd: {repo / 'panel'}" in log
    done = _reuse(repo, scratch, env, gate="swift")
    assert _first(done).startswith("REUSE ") and "passed: 12" in done.stdout
    for summary in ("Executed 0 tests, with 0 failures (0 unexpected)", "Executed 3 tests, with 2 failures (2 unexpected)"):
        _full(repo, scratch, env, cmd=SWIFT_CANON, gate="swift", STUB_SWIFT_SUMMARY=summary)
        last = _reuse(repo, scratch, env, gate="swift")
        assert _first(last) in ("RERUN no passing summary", "RERUN last run was red")
    _gate(repo, scratch, "run", "swift", "2", "--", *SWIFT_CANON,
          extra_env={**env, "STUB_SWIFT_SUMMARY": "Executed 0 tests, with 0 failures (0 unexpected)"})
    assert _first(_reuse(repo, scratch, env, gate="swift")) == "RERUN no passing summary"


def test_reuse_writes_nothing(reuse_env):
    repo, scratch, env = reuse_env
    _full(repo, scratch, env)

    def snapshot():
        return ((scratch / "ship-attempts.json").read_bytes(), sorted(p.name for p in scratch.iterdir()))

    before = snapshot()
    _reuse(repo, scratch, env)
    (repo / "x.txt").write_text("x", encoding="utf-8")
    _reuse(repo, scratch, env)
    assert snapshot() == before


def test_gate_rows_carry_a_fingerprint_and_dispatch_rows_do_not(reuse_env):
    repo, scratch, env = reuse_env
    _gate(repo, scratch, "dispatch", "1", "initial")
    _full(repo, scratch, env)
    dispatch_row, row = _ledger(scratch)
    assert "fingerprint" not in dispatch_row
    assert len(row["fingerprint"]) == 16 and int(row["fingerprint"], 16) >= 0
    log = (scratch / "gate-pytest-full-d1-a0.log").read_text(encoding="utf-8")
    assert f"fingerprint-start: {row['fingerprint']}" in log and f"fingerprint-end: {row['fingerprint']}" in log
    assert "exit: 0" in log.splitlines()[-1]


def test_a_red_non_pytest_gate_still_reports_its_error_line_not_a_header(run):
    repo, scratch = run
    _gate(repo, scratch, "run", "compileall", "1", "--", "sh", "-c", 'echo "boom: error here"; exit 1')
    assert "error here" in _ledger(scratch)[-1]["failing_ids"][0]


# --- a card folder's test environment ---------------------------------------

_LINKED = "this card folder had no host/.venv"


def _card_main(repo: Path, tmp_path: Path, *, venv: bool = True,
               ignore: str = "host/.venv") -> Path:
    """Turn the `run` repository into a main checkout whose committed
    .gitignore hides `.worktrees/` and `ignore`, with a fake main environment
    whose bin/pytest is this test's pytest, and a card folder beside it. The
    person's global ignore file can never hide a link: repo-local
    `core.excludesFile` points at an empty file."""
    empty = tmp_path / "empty-excludes"
    empty.write_text("", encoding="utf-8")
    _git(repo, "config", "core.excludesFile", str(empty))
    (repo / ".gitignore").write_text(f".worktrees/\n{ignore}\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "ignore")
    if venv:
        bin_dir = repo / "host/.venv/bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "pytest").symlink_to(PYTEST)
        (repo / "host/.venv/lib/python3.12/site-packages").mkdir(parents=True)
    _git(repo, "worktree", "add", "-q", "-b", "card/x", ".worktrees/card-x")
    return repo / ".worktrees/card-x"


def _card_status(card: Path) -> str:
    return _git(card, "status", "--porcelain", "--untracked-files=all")


def test_card_folder_venv_links_when_absent(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    link = card / "host/.venv"
    assert link.is_symlink()
    assert Path(os.readlink(link)).resolve() == (repo / "host/.venv").resolve()
    assert _LINKED in done.stdout
    assert _card_status(card) == ""
    assert "host/.venv" not in (scratch / "pre-ship-status.txt").read_text(encoding="utf-8")
    assert _git(card, "ls-files", "--others", "--exclude-standard") == ""
    assert "INHERITED:" not in done.stdout
    assert [(scratch / n).read_text(encoding="utf-8") for n in _ARTIFACTS] == [
        "", "", "", _git(card, "rev-parse", "HEAD")]


def test_card_folder_venv_tests_run_the_card_code(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    (card / "host/tests/test_only_here.py").write_text(
        "def test_here():\n    assert True\n", encoding="utf-8")
    _git(card, "add", "-A")
    _git(card, "commit", "-qm", "card only")
    assert not (repo / "host/tests/test_only_here.py").exists()
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    env = {**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    ran = subprocess.run(
        [str(card / "host/.venv/bin/pytest"), "-q", "-p", "no:cacheprovider",
         "tests/test_only_here.py"],
        cwd=card / "host", env=env, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert "1 passed" in ran.stdout


def test_card_folder_venv_leaves_a_real_folder_alone(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    (card / "host/.venv").mkdir()
    (card / "host/.venv/mine.txt").write_text("x", encoding="utf-8")
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    assert not (card / "host/.venv").is_symlink()
    assert (card / "host/.venv/mine.txt").read_text(encoding="utf-8") == "x"
    assert _LINKED not in done.stdout


@pytest.mark.parametrize("working", [True, False])
def test_card_folder_venv_leaves_an_existing_link_alone(run, tmp_path, working):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    target = tmp_path / "elsewhere"
    if working:
        target.mkdir()
    (card / "host/.venv").symlink_to(target)
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    assert os.readlink(card / "host/.venv") == str(target)
    assert _LINKED not in done.stdout
    assert ("leads nowhere" in done.stderr) is (not working)


@pytest.mark.parametrize("kind", ["editable_pth", "plain_pth", "direct_url"])
def test_card_folder_venv_refuses_an_editable_install(run, tmp_path, kind):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    site = repo / "host/.venv/lib/python3.12/site-packages"
    if kind == "editable_pth":
        name = "__editable__.dark_army-1.pth"
        (site / name).write_text(f"{repo}/host\n", encoding="utf-8")
    elif kind == "plain_pth":
        name = "mine.pth"
        (site / name).write_text(f"{repo}/host\n", encoding="utf-8")
    else:
        name = "direct_url.json"
        dist = site / "dark_army-1.dist-info"
        dist.mkdir()
        (dist / name).write_text(
            json.dumps({"url": f"file://{repo}/host", "dir_info": {"editable": True}}),
            encoding="utf-8")
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    assert not (card / "host/.venv").exists() and not (card / "host/.venv").is_symlink()
    assert name in done.stderr
    assert _LINKED not in done.stdout


def test_card_folder_venv_refuses_when_the_link_would_not_be_ignored(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path, ignore="host/.venv/")
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    assert not (card / "host/.venv").is_symlink()
    assert "ignore rules" in done.stderr
    assert _card_status(card) == ""


def test_card_folder_venv_says_so_when_main_has_no_environment(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path, venv=False)
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert done.returncode == 0, done.stderr
    assert not (card / "host/.venv").is_symlink()
    assert "no host/.venv/bin/pytest to share" in done.stderr


def test_card_folder_venv_release_keeps_main_environment(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path)
    done = _gate(repo, scratch, "snapshot", cwd=card)
    assert _LINKED in done.stdout
    removed = subprocess.run(["git", "worktree", "remove", str(card)], cwd=repo,
                             capture_output=True, text=True)
    assert removed.returncode == 0, removed.stderr
    assert (repo / "host/.venv/bin/pytest").exists()


def test_card_folder_venv_repo_gitignore_hides_the_link(tmp_path):
    fresh = tmp_path / "fresh"
    (fresh / "host").mkdir(parents=True)
    empty = tmp_path / "empty-excludes"
    empty.write_text("", encoding="utf-8")
    _git(fresh, "init", "-q", ".")
    _git(fresh, "config", "core.excludesFile", str(empty))
    shutil.copy(REPO / ".gitignore", fresh / ".gitignore")
    _git(fresh, "add", "-A")
    _git(fresh, "commit", "-qm", "ignore")
    (fresh / "host/.venv").symlink_to(tmp_path)
    assert _git(fresh, "status", "--porcelain", "--untracked-files=all") == ""


# --- a restarted card: the earlier run's work is this card's -----------------------

_ARTIFACTS = ("pre-ship.patch", "pre-ship-staged.patch", "pre-ship-status.txt", "pre-ship-head.txt")


def _write(root: Path, rel: str, text: str = "x\n") -> None:
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text, encoding="utf-8")


def _named_plan(tmp_path: Path, *files: str, name: str = "plan.md") -> Path:
    plan = tmp_path / "plans" / name
    _write(tmp_path, f"plans/{name}",
           "# P\n\n## Files to change\n\n" + "".join(f"- `{f}`\n" for f in files))
    return plan


def _inherited_names(scratch: Path) -> set[str]:
    text = (scratch / "pre-ship-inherited.txt").read_text(encoding="utf-8")
    return {line.split("  ", 1)[1] for line in text.splitlines()}


def test_a_restarted_card_folder_hands_over_all_it_holds(run, tmp_path):
    repo, scratch = run
    _git(repo, "branch", "-M", "main")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    _git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    card = _card_main(repo, tmp_path, venv=False)
    # The first run: a commit, an edit, an untracked phone file and a broken test.
    _write(card, "host/done.py")
    _git(card, "add", "-A")
    _git(card, "commit", "-qm", "first run")
    _write(card, "host/tests/test_thing.py", "def test_a():\n    assert True\n")
    _write(card, "ios/BobPhone/X.swift")
    _write(card, "host/tests/test_broken.py", "def test_x():\n    assert False\n")
    # Main moved on, and the card took it in.
    _write(repo, "host/theirs.py")
    _git(repo, "add", "host/theirs.py")
    _git(repo, "commit", "-qm", "main moved")
    _git(card, "merge", "-q", "--no-edit", "main")
    split = _git(repo, "rev-parse", "main")
    plan = _named_plan(tmp_path, "host/done.py")

    done = _gate(repo, scratch, "snapshot", "--plan", str(plan), cwd=card)
    assert done.returncode == 0, done.stderr
    assert "INHERITED: 4 file(s)" in done.stdout and split[:8] in done.stdout, done.stdout
    assert [(scratch / n).read_text(encoding="utf-8") for n in _ARTIFACTS] == ["", "", "", split]
    assert _inherited_names(scratch) == {
        "host/done.py", "host/tests/test_thing.py", "ios/BobPhone/X.swift",
        "host/tests/test_broken.py"}

    names = (*_ARTIFACTS, "pre-ship-inherited.txt", "pre-ship-scope.txt")
    kept = [(scratch / n).read_bytes() for n in names]
    _write(card, "host/later.py")
    again = _gate(repo, scratch, "snapshot", cwd=card)
    assert again.stdout.startswith("snapshot kept"), again.stdout
    assert [(scratch / n).read_bytes() for n in names] == kept

    (scratch / "ship-delta-paths.txt").unlink()
    phone = _gate(repo, scratch, "phone", cwd=card)
    assert phone.stdout.startswith("PHONE: run"), phone.stdout
    verdict = _gate(repo, scratch, "classify", "tests/test_broken.py::test_x", cwd=card)
    assert verdict.stdout.startswith("YOURS "), verdict.stdout + verdict.stderr


def test_a_restarted_card_in_the_main_folder_takes_back_only_its_own(run, tmp_path):
    repo, scratch = run
    _card_main(repo, tmp_path, venv=False)
    _write(repo, "host/a.py", "0\n")
    _write(repo, "host/b.py", "0\n")
    _write(repo, "host/c.py", "0\n")
    _write(repo, "host/stranger.py", "0\n")
    _write(repo, "host/d.py", "0\n")
    _git(repo, "add", "host")
    _git(repo, "commit", "-qm", "files")
    plan = _named_plan(tmp_path, "host/a.py", "host/b.py", "host/c.py", "host/d.py")
    record = plan.with_suffix(".run.json")
    _write(repo, "host/stranger.py", "theirs\n")

    done = _gate(repo, scratch, "snapshot", "--plan", str(plan))
    assert done.returncode == 0
    assert not (repo / "host/.venv").exists()
    assert done.stdout.strip().startswith("snapshot ")
    assert len(done.stdout.strip().splitlines()) == 1
    assert done.stderr == ""
    assert _gate(repo, scratch, "dispatch", "1", "initial").returncode == 0
    assert json.loads(record.read_text(encoding="utf-8"))["files"] == {}
    _write(repo, "host/a.py", "run\n")
    _write(repo, "host/b.py", "run\n")
    _write(repo, "host/c.py", "run\n")
    # A close-out before any gate keeps the empty record, the proof of a run.
    assert _gate(repo, scratch, "baseline", "--remove").returncode == 0
    assert record.exists()
    assert _gate(repo, scratch, "run", "lint", "1", "--", "true").returncode == 0
    assert set(json.loads(record.read_text(encoding="utf-8"))["files"]) == {
        "host/a.py", "host/b.py", "host/c.py"}

    # Somebody edits one and commits another version of a second.
    _write(repo, "host/b.py", "run\ntheirs\n")
    _write(repo, "host/c.py", "theirs\n")
    _git(repo, "commit", "-qm", "theirs", "host/c.py")
    _write(repo, "host/c.py", "run\n")
    # And a planned file the run never touched; the close-out must claim neither.
    _write(repo, "host/d.py", "theirs\n")
    assert _gate(repo, scratch, "baseline", "--remove").returncode == 0

    second = tmp_path / "second"
    done = _gate(repo, second, "snapshot", "--plan", str(plan))
    assert done.returncode == 0, done.stderr
    assert "INHERITED: 1 file(s)" in done.stdout, done.stdout
    assert _inherited_names(second) == {"host/a.py"}
    assert "UNSURE: host/b.py " in done.stdout, done.stdout
    assert "UNSURE: host/c.py " in done.stdout, done.stdout
    assert "UNSURE: host/d.py " in done.stdout, done.stdout
    patch = (second / "pre-ship.patch").read_text(encoding="utf-8")
    assert "host/stranger.py" in patch and "host/b.py" in patch and "host/a.py" not in patch
    assert "host/a.py" not in (second / "pre-ship-status.txt").read_text(encoding="utf-8")

    assert _gate(repo, second, "baseline", "--remove").returncode == 0
    assert record.exists()
    _git(repo, "commit", "-qm", "closed", "host/a.py", "host/b.py", "host/c.py")
    assert _gate(repo, second, "baseline", "--remove").returncode == 0
    assert not record.exists()


def test_a_restarted_card_without_a_usable_record_takes_nothing(run, tmp_path):
    repo, scratch = run
    card = _card_main(repo, tmp_path, venv=False)
    _write(repo, "host/a.py")
    plan = _named_plan(tmp_path, "host/a.py")
    record = plan.with_suffix(".run.json")
    other = {"v": 1, "root": str(tmp_path / "elsewhere"),
             "files": {"host/a.py": {"digest": "0", "base": ""}}}
    def restart(name: str) -> str:
        done = _gate(repo, tmp_path / name, "snapshot", "--plan", str(plan))
        assert done.returncode == 0, done.stderr
        assert "INHERITED:" not in done.stdout
        assert "host/a.py" in (tmp_path / name / "pre-ship-status.txt").read_text(encoding="utf-8")
        return done.stdout

    assert "UNSURE:" not in restart("none")
    record.write_text(json.dumps(other), encoding="utf-8")
    assert "UNSURE:" not in restart("other")
    record.write_text("{", encoding="utf-8")
    assert "UNSURE: host/a.py " in restart("bad")

    # A batch in a card folder: card 1's commit and leftover are not card 2's.
    _write(card, "host/one.py")
    _git(card, "add", "-A")
    _git(card, "commit", "-qm", "card one")
    _write(card, "host/left.py")
    done = _gate(repo, scratch, "snapshot", "--plan", str(plan), "--shared", cwd=card)
    assert done.returncode == 0, done.stderr
    assert "INHERITED:" not in done.stdout
    assert (scratch / "pre-ship-head.txt").read_text(encoding="utf-8") == _git(card, "rev-parse", "HEAD")
    assert "?? host/left.py" in (scratch / "pre-ship-status.txt").read_text(encoding="utf-8")

    # A lone copy of the helper still snapshots.
    lone = tmp_path / "lone" / "gate.sh"
    lone.parent.mkdir()
    shutil.copy(GATE, lone)
    done = _gate(repo, tmp_path / "alone", "snapshot", "--plan", str(plan), cwd=card, script=lone)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("snapshot ") and done.stderr
    assert "?? host/left.py" in (tmp_path / "alone/pre-ship-status.txt").read_text(encoding="utf-8")


# --- a run red only on PRE-EXISTING ids is not counted ---------------------------

def _red_on(repo, scratch, *ids, gate="pytest-fast", dispatch="1", code=1):
    """A gate run printing a pytest `FAILED` line per id and exiting `code`."""
    lines = " ".join(f'"FAILED {i} - boom"' for i in ids)
    return _gate(repo, scratch, "run", gate, dispatch, "--budget", "2", "--", "sh", "-c",
                 f'for l in {lines}; do echo "$l"; done; exit {code}')


def _green(repo, scratch, gate="pytest-fast", dispatch="1"):
    return _gate(repo, scratch, "run", gate, dispatch, "--budget", "2", "--", "sh", "-c", "echo ok")


B = "tests/test_thing.py::test_b"
Z = "tests/test_thing.py::test_z"


def test_a_run_red_only_on_pre_existing_ids_is_not_counted(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    for _ in range(2):
        done = _red_on(repo, scratch, B)
        assert done.returncode == 1 and "PRE-EXISTING ONLY" in done.stdout
        assert "is not counted" in done.stdout
    assert _green(repo, scratch).returncode == 0
    assert _green(repo, scratch).returncode == 0
    assert _green(repo, scratch).returncode == 3, "two counted runs spent the budget"


def test_a_classified_pre_existing_red_refunds_its_attempt_and_never_asks(run):
    """The friction run's shape: red, classify, red again, then green."""
    repo, scratch = run
    first = _red_on(repo, scratch, B)
    assert first.returncode == 1
    assert _gate(repo, scratch, "classify", B).stdout.startswith("PRE-EXISTING")
    second = _red_on(repo, scratch, B)
    assert second.returncode == 1 and "PRE-EXISTING ONLY" in second.stdout
    assert "SAME FAILURE TWICE" not in second.stdout
    assert _green(repo, scratch).returncode == 0
    rows = _ledger(scratch)
    assert [r["attempt"] for r in rows] == [0, 1, 2]
    assert rows[0]["all_failing_ids"] == [B]


def test_free_runs_are_capped_at_two_per_gate_per_dispatch(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    _red_on(repo, scratch, B)
    _red_on(repo, scratch, B)
    third = _red_on(repo, scratch, B)
    assert third.returncode == 1 and "this run is counted" in third.stdout
    assert _red_on(repo, scratch, B).returncode == 1
    assert _red_on(repo, scratch, B).returncode == 3


def test_a_mixed_red_still_spends_an_attempt(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    first = _red_on(repo, scratch, B, Z)
    assert first.returncode == 1 and "PRE-EXISTING ONLY" not in first.stdout
    row = _ledger(scratch)[-1]
    assert row["failing_ids"] == [Z] and sorted(row["all_failing_ids"]) == [B, Z]
    assert _red_on(repo, scratch, B, Z).returncode == 4


def test_the_same_failure_stop_ignores_ids_classified_after_the_first_run(run):
    repo, scratch = run
    _red_on(repo, scratch, B, Z)
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    assert _red_on(repo, scratch, B, Z).returncode == 4, "z repeated"
    # Inverse, on a fresh dispatch: only the id classed later was red.
    _red_on(repo, scratch, B, dispatch="2")
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    assert _red_on(repo, scratch, B, dispatch="2").returncode == 1


def test_a_pre_existing_only_run_with_another_exit_code_still_counts(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    done = _red_on(repo, scratch, B, code=2)
    assert done.returncode == 2 and "PRE-EXISTING ONLY" not in done.stdout
    _red_on(repo, scratch, Z)
    assert _green(repo, scratch).returncode == 3


def test_an_in_flight_only_red_still_counts(run):
    repo, scratch = run
    (scratch / "in-flight.txt").write_text(B + "\n", encoding="utf-8")
    done = _red_on(repo, scratch, B)
    assert done.returncode == 1 and "PRE-EXISTING ONLY" not in done.stdout
    _red_on(repo, scratch, B)
    assert _green(repo, scratch).returncode == 3


def test_a_ledger_row_from_an_older_helper_still_counts(run):
    repo, scratch = run
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    old = {"gate": "pytest-fast", "attempt": 0, "failing_ids": [], "delta_digest": "x" * 16,
           "exit": 1, "dispatch": 1}
    (scratch / "ship-attempts.json").write_text(json.dumps(old) + "\n" + json.dumps({**old, "attempt": 1}) + "\n",
                                                encoding="utf-8")
    assert _green(repo, scratch).returncode == 3


def test_reuse_finds_the_green_log_after_a_free_run(reuse_env):
    repo, scratch, env = reuse_env
    (scratch / "pre-existing.txt").write_text(B + "\n", encoding="utf-8")
    red = _full(repo, scratch, env, STUB_EXIT="1", STUB_SUMMARY=f"FAILED {B} - boom")
    assert red.returncode == 1 and "PRE-EXISTING ONLY" in red.stdout
    assert _full(repo, scratch, env).returncode == 0
    done = _reuse(repo, scratch, env)
    assert _first(done).startswith("REUSE ") and _first(done).endswith("gate-pytest-full-d1-a1.log")


# --- the touched run ---------------------------------------------------------
#
# `gate.sh touched` / `run pytest-touched` / `run pytest-guard`: the pick
# (tools/touched_tests.py) in place of a full run while a card is built.

_STUB_GUARD = (
    'def guard_entries():\n'
    '    return ["tests/test_wide.py"]\n'
)


@pytest.fixture
def touched_env(reuse_env):
    """The `reuse_env` repository with a guard registry, a daemon module with
    its own test and enough other test files that a pick is under half."""
    repo, scratch, env = reuse_env
    tests = repo / "host/tests"
    (tests / "__init__.py").write_text("", encoding="utf-8")
    (tests / "guard_tier.py").write_text(_STUB_GUARD, encoding="utf-8")
    for name in ("wide", "mod", "a", "b", "c", "d", "e"):
        (tests / f"test_{name}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    module = repo / "host/dark_army_daemon/mod.py"
    module.parent.mkdir(parents=True)
    module.write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "touched")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    module.write_text("x = 2\n", encoding="utf-8")
    return repo, scratch, env


def _touched(repo, scratch, env, gate="pytest-touched", dispatch="1", **more):
    return _gate(repo, scratch, "run", gate, dispatch, extra_env={**env, **more})


def _break_picker(scratch: Path) -> None:
    """No readable baseline: the one way a pick is still the whole suite."""
    (scratch / "pre-ship-head.txt").write_text("0" * 40, encoding="utf-8")


def _argv_line(scratch: Path, name: str) -> str:
    return (scratch / name).read_text(encoding="utf-8").splitlines()[0]


def test_touched_prints_the_pick_and_runs_nothing(touched_env):
    repo, scratch, env = touched_env
    done = _gate(repo, scratch, "touched", extra_env=env)
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("TOUCHED: 1 files + guard")
    assert "argv: .venv/bin/pytest -q -n 4 -p no:cacheprovider tests/test_mod.py tests/test_wide.py" \
        in done.stdout.splitlines()
    assert not (scratch / "ship-attempts.json").exists()


def test_a_touched_run_takes_no_lock_and_computes_its_own_command(touched_env):
    repo, scratch, env = touched_env
    done = _touched(repo, scratch, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _argv_line(scratch, "gate-pytest-touched-d1-a0.log") == (
        "argv: .venv/bin/pytest -q -n 4 -p no:cacheprovider tests/test_mod.py tests/test_wide.py")
    assert not (scratch / "suite.lock").exists()
    (row,) = _ledger(scratch)
    assert row["gate"] == "pytest-touched" and len(row["fingerprint"]) == 16


@pytest.mark.parametrize("gate", ["pytest-touched", "pytest-guard"])
def test_a_computed_gate_refuses_a_command_of_your_own(touched_env, gate):
    repo, scratch, env = touched_env
    done = _gate(repo, scratch, "run", gate, "1", "--", "echo", "mine", extra_env=env)
    assert done.returncode == 2 and "computes its own command" in done.stderr
    assert not (scratch / "ship-attempts.json").exists()


def test_the_guard_run_is_the_guard_entries_alone(touched_env):
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env, gate="pytest-guard").returncode == 0
    assert _argv_line(scratch, "gate-pytest-guard-d1-a0.log") == (
        "argv: .venv/bin/pytest -q -n 4 -p no:cacheprovider tests/test_wide.py")


@pytest.mark.parametrize("gate", ["pytest-touched", "pytest-guard"])
def test_a_full_pick_is_recorded_as_the_full_suite(touched_env, gate):
    repo, scratch, env = touched_env
    _break_picker(scratch)
    done = _touched(repo, scratch, env, gate=gate)
    if gate == "pytest-guard":
        # The guard run does not depend on the change.
        assert [r["gate"] for r in _ledger(scratch)] == ["pytest-guard"]
        return
    assert done.returncode == 0, done.stdout + done.stderr
    assert "TOUCHED: full — " in done.stdout
    (row,) = _ledger(scratch)
    assert row["gate"] == "pytest-full"
    line = _argv_line(scratch, "gate-pytest-full-d1-a0.log")
    assert "tools/suite_lock.py --label pytest-full -- .venv/bin/pytest -q -n 8 -p no:cacheprovider" in line
    assert _touched(repo, scratch, env).returncode == 0
    third = _touched(repo, scratch, env)
    assert third.returncode == 3 and "BUDGET SPENT: pytest-full" in third.stdout


@pytest.mark.parametrize("gate", ["pytest-touched", "pytest-guard"])
def test_a_missing_picker_means_the_full_suite(touched_env, tmp_path, gate):
    repo, scratch, env = touched_env
    lone = tmp_path / "lone/a/b/c"
    lone.mkdir(parents=True)
    for name in ("gate.sh", "low-priority.sh"):
        shutil.copy(GATE.parent / name, lone / name)
    full_env = dict(os.environ, SCRATCH=str(scratch), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                    DARK_ARMY_SUITE_LOCK=str(scratch / "suite.lock"), **env)
    full_env.pop("DARK_ARMY_SUITE_LOCK_HELD", None)
    done = subprocess.run(["bash", str(lone / "gate.sh"), "run", gate, "1"],
                          cwd=repo, env=full_env, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "TOUCHED: full — " in done.stdout
    assert [r["gate"] for r in _ledger(scratch)] == ["pytest-full"]


def test_reuse_touched_accepts_an_unchanged_green_run(touched_env):
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env).returncode == 0
    done = _reuse(repo, scratch, env, gate="pytest-touched")
    assert done.returncode == 0, done.stdout + done.stderr
    assert _first(done).startswith("REUSE ") and _first(done).endswith("gate-pytest-touched-d1-a0.log")


def _one_byte(repo):
    (repo / "host/dark_army_daemon/mod.py").write_text("x = 3\n", encoding="utf-8")


def _new_file(repo):
    (repo / "host/tests/test_f.py").write_text("def test_x():\n    pass\n", encoding="utf-8")


def _new_commit(repo):
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "later")


def test_reuse_touched_survives_a_commit_of_the_same_files(touched_env):
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env).returncode == 0
    _new_commit(repo)
    done = _reuse(repo, scratch, env, gate="pytest-touched")
    assert done.returncode == 0 and _first(done).startswith("REUSE "), done.stdout


@pytest.mark.parametrize("change", [_one_byte, _new_file], ids=["one-byte", "new-file"])
def test_reuse_touched_refuses_after_a_change(touched_env, change):
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env).returncode == 0
    change(repo)
    done = _reuse(repo, scratch, env, gate="pytest-touched")
    assert done.returncode == 1 and _first(done).startswith("RERUN "), done.stdout


def test_reuse_touched_refuses_when_the_pick_changed(touched_env):
    """The tree is byte for byte the same; a red row written since adds a
    file to the pick, so the logged command is no longer the one to run."""
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env).returncode == 0
    row = {"gate": "pytest-targeted", "attempt": 0, "dispatch": 1, "exit": 1,
           "failing_ids": ["tests/test_a.py::test_x"]}
    with open(scratch / "ship-attempts.json", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    done = _reuse(repo, scratch, env, gate="pytest-touched")
    assert done.returncode == 1 and _first(done) == "RERUN not the canonical command"


def test_reuse_touched_refuses_a_full_pick(touched_env):
    repo, scratch, env = touched_env
    assert _touched(repo, scratch, env).returncode == 0
    _break_picker(scratch)
    done = _reuse(repo, scratch, env, gate="pytest-touched")
    assert done.returncode == 1 and "reuse pytest-full" in _first(done)


def test_every_gate_row_carries_its_processor_and_wall_seconds(touched_env):
    repo, scratch, env = touched_env
    burn = ["sh", "-c", "i=0; while [ $i -lt 200000 ]; do i=$((i+1)); done; sleep 1"]
    assert _gate(repo, scratch, "run", "compileall", "1", "--", *burn, extra_env=env).returncode == 0
    assert _touched(repo, scratch, env).returncode == 0
    for row in _ledger(scratch):
        assert row["cpu_s"] >= 0 and row["wall_s"] >= 0, row
    first = _ledger(scratch)[0]
    assert first["wall_s"] >= 1 and first["cpu_s"] > 0


def test_the_wait_for_the_suite_lock_is_not_wall_time(run):
    repo, scratch = run
    waited = ["sh", "-c", 'echo "suite lock: acquired (pytest-full) after 5m 3s"']
    _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *waited)
    assert _ledger(scratch)[-1]["wall_s"] == 0


def test_one_full_run_on_the_final_code(touched_env):
    """A scripted card: built, repaired after the checker, repaired after a
    reviewer, then run in full once. The record holds one full run, and it was
    made on exactly the code in the tree."""
    repo, scratch, env = touched_env
    module = repo / "host/dark_army_daemon/mod.py"
    targeted = [".venv/bin/pytest", "-q", "tests/test_mod.py"]
    for dispatch, value in (("1", 2), ("2", 3), ("3", 4)):  # build, checker, reviewer
        module.write_text(f"x = {value}\n", encoding="utf-8")
        assert _gate(repo, scratch, "run", "pytest-targeted", dispatch, "--", *targeted,
                     extra_env=env).returncode == 0
        assert _touched(repo, scratch, env, dispatch=dispatch).returncode == 0
        assert _reuse(repo, scratch, env, gate="pytest-touched").returncode == 0
    assert _first(_reuse(repo, scratch, env)) == "RERUN no run recorded"
    assert _gate(repo, scratch, "run", "pytest-full", "3", "--closing", "--", *PYTEST_CANON,
                 extra_env=env).returncode == 0
    assert _reuse(repo, scratch, env).returncode == 0
    (full,) = [r for r in _ledger(scratch) if r["gate"] == "pytest-full"]
    now = _gate(repo, scratch, "fingerprint", "pytest-full", extra_env=env).stdout.strip()
    assert full["fingerprint"] == now
    module.write_text("x = 5\n", encoding="utf-8")
    assert _reuse(repo, scratch, env).returncode == 1


# --- the closing run has a budget of its own ---------------------------------

def _closing(repo, scratch, env, **more):
    return _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", *PYTEST_CANON,
                 extra_env={**env, **more})


def _builder_full(repo, scratch, env, **more):
    """The builder's own full run: a picker failure makes `pytest-touched` one."""
    _break_picker(scratch)
    return _gate(repo, scratch, "run", "pytest-touched", "1", extra_env={**env, **more})


def _red_stub(test: str) -> dict:
    return {"STUB_EXIT": "1", "STUB_SUMMARY": f"FAILED tests/test_thing.py::{test} - boom"}


def test_the_closing_run_still_runs_after_the_builder_spent_the_full_budget(reuse_env):
    """A full pick, red then green, spends both of the builder's attempts; a
    tree that moved afterwards must still be able to get its one full run."""
    repo, scratch, env = reuse_env
    assert _builder_full(repo, scratch, env, **_red_stub("test_a")).returncode == 1
    assert _builder_full(repo, scratch, env).returncode == 0
    (repo / "host/tests/test_thing.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    assert _reuse(repo, scratch, env).returncode == 1
    done = _closing(repo, scratch, env)
    assert done.returncode == 0, done.stdout
    assert _reuse(repo, scratch, env).returncode == 0
    assert _ledger(scratch)[-1]["closing"] is True
    spent = _builder_full(repo, scratch, env)
    assert spent.returncode == 3, "the builder's budget is unchanged"


def test_a_green_closing_run_costs_nothing_and_two_red_ones_stop(reuse_env):
    repo, scratch, env = reuse_env
    for _ in range(3):
        assert _closing(repo, scratch, env).returncode == 0
    assert _closing(repo, scratch, env, **_red_stub("test_a")).returncode == 1
    assert _closing(repo, scratch, env, **_red_stub("test_b")).returncode == 1
    assert _closing(repo, scratch, env).returncode == 3
    assert _builder_full(repo, scratch, env).returncode == 0, "closing runs never spend the builder's"
    logs = sorted(scratch.glob("gate-pytest-full-d1-a*.log"))
    assert len(logs) == 7 - 1, "every run keeps its own log"


def test_a_builders_red_is_not_the_closing_runs_first_red(reuse_env):
    repo, scratch, env = reuse_env
    assert _builder_full(repo, scratch, env, **_red_stub("test_a")).returncode == 1
    assert _closing(repo, scratch, env, **_red_stub("test_a")).returncode == 1
    assert _closing(repo, scratch, env, **_red_stub("test_a")).returncode == 4


def test_only_the_full_suite_has_a_closing_run(run):
    repo, scratch = run
    done = _gate(repo, scratch, "run", "pytest-targeted", "1", "--closing", "--", "true")
    assert done.returncode == 2 and "--closing" in done.stderr
    assert not (scratch / "ship-attempts.json").exists()


# --- the phone: queued, reused for the same code, deferred to the end --------

PHONE_SCRIPT = (
    'cd ios && xcodebuild test -project BobPhone.xcodeproj -scheme BobPhone '
    '-destination "platform=iOS Simulator,name={name}" -skipPackagePluginValidation '
    '-derivedDataPath "$SCRATCH/build/phone"'
)

# The totals nest, as xcodebuild prints them: a class, its bundle, "All tests".
PHONE_LOG = "\n".join((
    "Test Suite 'ATests' passed at 2026-12-22.",
    "\t Executed 12 tests, with 0 failures (0 unexpected) in 1.0 (1.0) seconds",
    "Test Suite 'BobPhoneTests.xctest' passed at 2026-12-22.",
    "\t Executed 12 tests, with 0 failures (0 unexpected) in 1.0 (1.0) seconds",
    "Test Suite 'All tests' passed at 2026-12-22.",
    "\t Executed 12 tests, with 0 failures (0 unexpected) in 1.0 (1.0) seconds",
    "Test Suite 'All tests' passed at 2026-12-22.",
    "\t Executed 5 tests, with 1 test skipped and 0 failures (0 unexpected) in 1.0 (1.0) seconds",
    "** TEST SUCCEEDED **",
))

# What it prints instead when it tests on several copies of the phone at once.
PHONE_LOG_COPIES = "\n".join((
    "Test suite 'ATests' started on 'Clone 1 of iPhone Air - BobPhone (101)'",
    "Test case 'ATests.testOne()' passed on 'Clone 1 of iPhone Air - BobPhone (101)' (0.012 seconds)",
    "Test case 'BTests.testTwo()' passed on 'Clone 2 of iPhone Air - BobPhone (102)' (0.200 seconds)",
    "Test case 'BTests.testOff()' skipped on 'Clone 2 of iPhone Air - BobPhone (102)' (0.001 seconds)",
    "** TEST SUCCEEDED **",
))

# No test starts a simulator or the real xcodebuild: these three are first on PATH.
PHONE_STUBS = {
    "xcodebuild": (
        "#!/bin/sh\n"
        'if [ "$1" = "-version" ]; then echo "${STUB_XCODE:-Xcode 27.0}"; exit "${STUB_XCODE_EXIT:-0}"; fi\n'
        '[ -n "$STUB_REPORTS" ] && mkdir -p "$DARK_ARMY_CRASH_DIR" && cp "$STUB_REPORTS"/*.ips "$DARK_ARMY_CRASH_DIR"/\n'
        'printf "%s\\n" "$STUB_PHONE_LOG"\n'
        'exit "${STUB_PHONE_EXIT:-0}"\n'
    ),
    "xcode-select": (
        "#!/bin/sh\n"
        'echo "${STUB_XCODE_PATH:-/Applications/Xcode.app/Contents/Developer}"\n'
        'exit "${STUB_SELECT_EXIT:-0}"\n'
    ),
    "xcrun": (
        "#!/bin/sh\n"
        '[ "$2 $3" = "list devices" ] && [ -n "$STUB_DEVICES" ] && { cat "$STUB_DEVICES"; exit 0; }\n'
        'echo "${STUB_RUNTIMES:-iOS 27.0}"\n'
        'exit "${STUB_XCRUN_EXIT:-0}"\n'
    ),
}


@pytest.fixture
def phone_env(run, tmp_path):
    repo, scratch = run
    bin_dir = tmp_path / "phone-bin"
    bin_dir.mkdir()
    for name, body in PHONE_STUBS.items():
        (bin_dir / name).write_text(body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    (repo / "ios/BobPhone").mkdir(parents=True)
    (repo / "ios/BobPhone/A.swift").write_text("let a = 1\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "phone")
    (scratch / "ship-delta-paths.txt").write_text("ios/BobPhone/A.swift\n", encoding="utf-8")
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "STUB_PHONE_LOG": PHONE_LOG}
    return repo, scratch, env


def _phone_run(repo, scratch, env, name="iPhone 18 Pro", dispatch="1", script=None, **more):
    script = script or PHONE_SCRIPT.format(name=name)
    return _gate(repo, scratch, "run", "phone", dispatch, "--", "bash", "-c", script,
                 extra_env={**env, **more})


def _phone_reuse(repo, scratch, env, **more):
    return _gate(repo, scratch, "reuse", "phone", extra_env={**env, **more})


def _phone_ask(repo, scratch, env, *args):
    return _gate(repo, scratch, "phone", *args, extra_env=env)


def test_a_phone_run_takes_the_suite_lock(phone_env):
    repo, scratch, env = phone_env
    done = _phone_run(repo, scratch, env)
    assert done.returncode == 0, done.stdout + done.stderr
    argv = _argv_line(scratch, "gate-phone-d1-a0.log")
    assert "tools/suite_lock.py --label phone -- bash -c cd ios && xcodebuild test" in argv
    assert (scratch / "suite.lock").exists()


def test_a_phone_lock_timeout_is_not_an_attempt(phone_env):
    repo, scratch, env = phone_env
    held = open(scratch / "suite.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        done = _phone_run(repo, scratch, env, DARK_ARMY_SUITE_LOCK_TIMEOUT="1")
    finally:
        held.close()
    assert done.returncode == 75, done.stdout + done.stderr
    assert "LOCK TIMEOUT" in done.stdout
    assert not (scratch / "ship-attempts.json").exists()


@pytest.mark.parametrize("name", ["iPhone SE (3rd generation)", "iPhone-16.1"])
def test_reuse_phone_accepts_an_unchanged_green_run_on_any_iphone(phone_env, name):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env, name=name).returncode == 0
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert _first(done).startswith("REUSE ") and _first(done).endswith("gate-phone-d1-a0.log")
    assert "passed: 16" in done.stdout.splitlines()


@pytest.mark.parametrize("output, first", [
    (PHONE_LOG_COPIES, "REUSE "),
    (PHONE_LOG_COPIES.replace("testTwo()' passed", "testTwo()' failed"), "RERUN no passing summary"),
], ids=["green", "red"])
def test_reuse_phone_reads_a_run_on_several_copies_of_the_phone(phone_env, output, first):
    repo, scratch, env = phone_env
    _phone_run(repo, scratch, env, STUB_PHONE_LOG=output)
    done = _phone_reuse(repo, scratch, env)
    assert _first(done).startswith(first), done.stdout
    assert ("passed: 2" in done.stdout.splitlines()) is (first == "REUSE ")


def _ios_byte(repo):
    (repo / "ios/BobPhone/A.swift").write_text("let a = 2\n", encoding="utf-8")


def _host_byte(repo):
    with open(repo / "host/tests/test_thing.py", "a", encoding="utf-8") as fh:
        fh.write("\n")


def test_reuse_phone_survives_a_commit_of_the_same_files(phone_env):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    _git(repo, "commit", "-q", "--allow-empty", "-m", "later")
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 0 and _first(done).startswith("REUSE "), done.stdout


@pytest.mark.parametrize("change", [_ios_byte, _host_byte, _new_file],
                         ids=["ios-byte", "host-byte", "new-file"])
def test_reuse_phone_refuses_after_a_change(phone_env, change):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    change(repo)
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 1 and _first(done) == "RERUN files changed since the run", done.stdout


@pytest.mark.parametrize("key, value", [("STUB_XCODE", "Xcode 28.0"), ("STUB_XCODE_PATH", "/other/Xcode"),
                                        ("STUB_RUNTIMES", "iOS 28.0")])
def test_reuse_phone_refuses_another_toolchain(phone_env, key, value):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    done = _phone_reuse(repo, scratch, env, **{key: value})
    assert _first(done) == "RERUN files changed since the run", done.stdout


@pytest.mark.parametrize("broken", ["STUB_XCODE_EXIT", "STUB_SELECT_EXIT", "STUB_XCRUN_EXIT"])
@pytest.mark.parametrize("when", ["at-the-run", "at-the-reuse"])
def test_reuse_phone_refuses_an_unreadable_toolchain(phone_env, broken, when):
    repo, scratch, env = phone_env
    failing = {broken: "1"}
    _phone_run(repo, scratch, env, **(failing if when == "at-the-run" else {}))
    done = _phone_reuse(repo, scratch, env, **(failing if when == "at-the-reuse" else {}))
    assert done.returncode == 1 and _first(done) == "RERUN toolchain unreadable", done.stdout


@pytest.mark.parametrize("script", [
    PHONE_SCRIPT.format(name="iPhone 18 Pro") + " -only-testing:BobPhoneTests",
    PHONE_SCRIPT.format(name="iPhone 18 Pro") + " || true",
], ids=["only-testing", "or-true"])
def test_reuse_phone_refuses_a_non_canonical_command(phone_env, script):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env, script=script).returncode == 0
    assert _first(_phone_reuse(repo, scratch, env)) == "RERUN not the canonical command"


def test_reuse_phone_refuses_a_run_from_another_folder(phone_env):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    log = scratch / "gate-phone-d1-a0.log"
    text = "".join(("cwd: " + str(repo / "host") if l.startswith("cwd: ") else l) + "\n"
                   for l in log.read_text(encoding="utf-8").splitlines())
    log.write_text(text, encoding="utf-8")
    assert _first(_phone_reuse(repo, scratch, env)) == "RERUN not the canonical command"


@pytest.mark.parametrize("output", [
    "Executed 3 tests, with 2 failures (0 unexpected)\n" + PHONE_LOG,
    PHONE_LOG + "\n** TEST FAILED **",
    PHONE_LOG.replace("** TEST SUCCEEDED **", ""),
    "** TEST SUCCEEDED **",
    "Test Suite 'All tests' passed at 2026-12-22.\n"
    "Executed 0 tests, with 0 failures (0 unexpected)\n** TEST SUCCEEDED **",
    "Test Suite 'All tests' passed at 2026-12-22.\n"
    "Executed 2 tests, with 2 tests skipped and 0 failures (0 unexpected)\n** TEST SUCCEEDED **",
], ids=["failed-bundle", "test-failed", "no-banner", "no-summary", "no-tests", "all-skipped"])
def test_reuse_phone_refuses_no_passing_summary(phone_env, output):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env, STUB_PHONE_LOG=output).returncode == 0
    assert _first(_phone_reuse(repo, scratch, env)) == "RERUN no passing summary"


def test_phone_answers_later_only_while_ios_is_unchanged(phone_env):
    repo, scratch, env = phone_env
    assert _first(_phone_ask(repo, scratch, env)) == "PHONE: run"
    assert _phone_run(repo, scratch, env).returncode == 0
    _host_byte(repo)
    done = _phone_ask(repo, scratch, env)
    assert done.returncode == 1
    assert _first(done) == ("PHONE: later — ios/ is unchanged since the green run of dispatch 1; "
                            "the final run settles it")
    final = _phone_ask(repo, scratch, env, "--final")
    assert final.returncode == 0 and _first(final) == "PHONE: run"
    _ios_byte(repo)
    assert _first(_phone_ask(repo, scratch, env)) == "PHONE: run"


def test_phone_never_answers_later_after_a_red_run(phone_env):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    assert _phone_run(repo, scratch, env, STUB_PHONE_EXIT="1").returncode == 1
    assert _first(_phone_ask(repo, scratch, env)) == "PHONE: run"


def test_phone_final_still_skips_without_an_ios_change(phone_env):
    repo, scratch, env = phone_env
    (scratch / "ship-delta-paths.txt").write_text("host/x.py\n", encoding="utf-8")
    done = _phone_ask(repo, scratch, env, "--final")
    assert done.returncode == 1 and _first(done).startswith("PHONE: skip")


@pytest.mark.parametrize("break_it", ["garbled-ledger", "unreadable-ledger", "unreadable-digest"])
def test_phone_is_built_when_something_is_unreadable(phone_env, break_it):
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    assert _phone_ask(repo, scratch, env).returncode == 1
    ledger = scratch / "ship-attempts.json"
    target = {"unreadable-ledger": ledger, "unreadable-digest": repo / "ios/BobPhone/A.swift"}.get(break_it)
    if target is None:
        with open(ledger, "a", encoding="utf-8") as fh:
            fh.write("{half a row\n")
    else:
        target.chmod(0)
    try:
        done = _phone_ask(repo, scratch, env)
    finally:
        if target is not None:
            target.chmod(0o644)
    assert done.returncode == 0 and _first(done) == "PHONE: run", done.stdout + done.stderr


def test_phone_once_per_card(phone_env):
    """A phone card with no repair: the builder builds, the checker's first
    pass, the final run and the closing pass all reuse that one build."""
    repo, scratch, env = phone_env
    assert _gate(repo, scratch, "dispatch", "1", "initial").returncode == 0
    assert _phone_ask(repo, scratch, env).returncode == 0
    assert _phone_run(repo, scratch, env).returncode == 0
    assert _phone_reuse(repo, scratch, env).returncode == 0       # first pass
    assert _phone_ask(repo, scratch, env, "--final").returncode == 0
    assert _phone_reuse(repo, scratch, env).returncode == 0       # final run
    assert _phone_reuse(repo, scratch, env).returncode == 0       # closing pass
    (row,) = [r for r in _ledger(scratch) if r["gate"] == "phone"]
    assert row["exit"] == 0 and len(row["ios_digest"]) == 16
    assert "suite_lock.py --label phone" in _argv_line(scratch, "gate-phone-d1-a0.log")


@pytest.mark.parametrize("script", [
    PHONE_SCRIPT.format(name="iPhone 18 Pro").replace("name=iPhone 18 Pro", "id=00008150-000A11112222333C"),
    PHONE_SCRIPT.format(name="iPad Pro"),
    PHONE_SCRIPT.format(name="iPhone 18 Pro -only-testing:BobPhoneTests"),
], ids=["id", "ipad", "flag-in-the-name"])
def test_a_phone_run_with_another_destination_is_refused_before_building(phone_env, script):
    repo, scratch, env = phone_env
    done = _phone_run(repo, scratch, env, script=script)
    assert done.returncode == 2 and "never id=" in done.stderr, done.stdout + done.stderr
    assert not (scratch / "ship-attempts.json").exists()
    assert not list(scratch.glob("gate-phone-*"))
    assert _first(_phone_reuse(repo, scratch, env)) == "RERUN no run recorded"


def test_reuse_phone_is_reached_by_the_checkers_first_pass_chain(phone_env):
    """The chain as the verifier's brief spells it, run after a green build."""
    repo, scratch, env = phone_env
    assert _phone_run(repo, scratch, env).returncode == 0
    chain = next(part for part in _flat(VERIFIER).split("`")
                 if part.startswith("SCRATCH=<scratch>") and " reuse phone" in part)
    chain = chain.replace("<scratch>", str(scratch)).replace(".claude/skills/buildidea/gate.sh", str(GATE))
    done = subprocess.run(["bash", "-c", chain], cwd=repo, env={**os.environ, **env},
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert any(line.startswith("REUSE ") for line in done.stdout.splitlines()), done.stdout


# --- exit 76: a run the test line ended is not an attempt ------------------------

ENDED = 'echo "error: something in a build setting"; echo "suite lock: ended a stuck run"; exit 76'


@pytest.mark.parametrize("gate", ["pytest-full"])
def test_an_ended_run_is_not_an_attempt_and_keeps_its_log_aside(run, gate):
    repo, scratch = run
    closing = ["--closing"] if gate == "pytest-full" else []
    done = _gate(repo, scratch, "run", gate, "1", *closing, "--", "sh", "-c", ENDED)
    assert done.returncode == 76, done.stdout + done.stderr
    assert "STUCK: the run was ended by the test line" in done.stdout
    assert "not an attempt" in done.stdout
    assert not (scratch / "ship-attempts.json").exists() or _ledger(scratch) == []
    assert (scratch / f"gate-{gate}-d1-a0.stuck1.log").exists()
    assert not (scratch / f"gate-{gate}-d1-a0.log").exists()
    green = _gate(repo, scratch, "run", gate, "1", *closing, "--", "sh", "-c", "echo ok")
    assert green.returncode == 0 and "attempt 0" in green.stdout


def test_two_ended_runs_of_a_gate_stop_the_dispatch(run):
    repo, scratch = run
    ended = ["run", "swift", "1", "--", "sh", "-c", ENDED]
    assert _gate(repo, scratch, *ended).returncode == 76
    second = _gate(repo, scratch, *ended)
    assert second.returncode == 3 and "STUCK TWICE" in second.stdout
    assert "STATUS: partial" in second.stdout
    marker = scratch / "ran"
    third = _gate(repo, scratch, "run", "swift", "1", "--", "sh", "-c", f"touch {marker}")
    assert third.returncode == 3 and "STUCK TWICE" in third.stdout and not marker.exists()
    # another dispatch, and another gate, start clean
    assert _gate(repo, scratch, "run", "swift", "2", "--", "sh", "-c", "echo ok").returncode == 0
    assert _gate(repo, scratch, "run", "pytest-full", "1", "--closing", "--", "sh", "-c", "echo ok").returncode == 0


def test_reuse_phone_accepts_a_frozen_then_green_log(phone_env):
    repo, scratch, env = phone_env
    frozen_then_green = ("suite lock: ended a stuck run (phone, pid 1) after 5m 0s: x — not a test failure\n"
                         "suite lock: trying once more on iPhone 18 instead of iPhone 18 Pro\n" + PHONE_LOG)
    assert _phone_run(repo, scratch, env, STUB_PHONE_LOG=frozen_then_green).returncode == 0
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 0 and _first(done).startswith("REUSE "), done.stdout


def test_reuse_phone_refuses_a_run_the_line_ended(phone_env):
    repo, scratch, env = phone_env
    ended = _phone_run(repo, scratch, env, STUB_PHONE_EXIT="76")
    assert ended.returncode == 76 and "STUCK:" in ended.stdout
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 1 and _first(done).startswith("RERUN "), done.stdout


# --- called by the relative path, as the briefs write it -------------------------


def _own_helper(repo: Path, *tools: str) -> None:
    """A copy of the helper inside the throwaway repo, with the named tools."""
    skill = repo / ".claude/skills/buildidea"
    skill.mkdir(parents=True)
    for name in ("gate.sh", "low-priority.sh"):
        shutil.copy2(GATE.parent / name, skill / name)
    (repo / "tools").mkdir()
    for name in tools:
        shutil.copy2(REPO / "tools" / name, repo / "tools" / name)


def _relative_run(repo: Path, scratch: Path, gate: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "DARK_ARMY_SUITE_LOCK_HELD"}
    env.update(SCRATCH=str(scratch), SHIP_PYTEST=str(PYTEST),
               DARK_ARMY_SUITE_LOCK=str(scratch / "suite.lock"))
    closing = ["--closing"] if gate == "pytest-full" else []
    return subprocess.run(["bash", ".claude/skills/buildidea/gate.sh", "run", gate, "1", *closing, "--",
                           "sh", "-c", "echo ok"], cwd=repo, env=env, capture_output=True, text=True)


@pytest.mark.parametrize("gate", ["pytest-full", "swift"])
def test_a_relative_path_call_still_takes_the_suite_lock(run, gate):
    repo, scratch = run
    _own_helper(repo, "suite_lock.py")
    (repo / "panel").mkdir()
    done = _relative_run(repo, scratch, gate)
    assert done.returncode == 0, done.stdout + done.stderr
    argv = _argv_line(scratch, f"gate-{gate}-d1-a0.log")
    assert f"tools/suite_lock.py --label {gate} --" in argv
    assert (scratch / "suite.lock").exists()
    assert "WARNING" not in done.stdout + done.stderr


def test_a_relative_path_call_warns_when_the_lock_tool_is_missing(run):
    repo, scratch = run
    _own_helper(repo)
    done = _relative_run(repo, scratch, "pytest-full")
    assert done.returncode == 0, done.stdout + done.stderr
    warned = [l for l in (done.stdout + done.stderr).splitlines() if l.startswith("WARNING:")]
    assert len(warned) == 1 and "suite_lock.py" in warned[0] and "without" in warned[0]


# --- the one confirming run for a fix already written -----------------------------

_GREEN = ["sh", "-c", "echo ok"]


def _red(name: str) -> list[str]:
    return ["sh", "-c", f'echo "FAILED tests/test_thing.py::{name} - boom"; exit 1']


def _change(repo: Path) -> None:
    """A fix lands: the tree, and so the delta digest, changes."""
    with open(repo / "fix.py", "a", encoding="utf-8") as fh:
        fh.write("x = 1\n")


def _run_gate(repo: Path, scratch: Path, gate: str, cmd: list[str], dispatch: str = "1"):
    closing = ["--closing"] if gate == "pytest-full" else []
    return _gate(repo, scratch, "run", gate, dispatch, *closing, "--", *cmd)


def _spend(repo: Path, scratch: Path, gate: str, dispatch: str = "1") -> None:
    """Three red runs, each with its own id, so only the budget stops it."""
    for name in ("one", "two", "three"):
        assert _run_gate(repo, scratch, gate, _red(name), dispatch).returncode == 1


def test_green_quick_runs_leave_the_confirming_allowance_alone(run):
    repo, scratch = run
    for cmd, code in ((_red("one"), 1), (_red("two"), 1), (_GREEN, 0), (_red("three"), 1)):
        done = _run_gate(repo, scratch, "pytest-targeted", cmd)
        assert done.returncode == code, done.stdout
        assert "CONFIRMING" not in done.stdout
    assert not any(r.get("confirm") for r in _ledger(scratch))


# `pytest-targeted` does the same in `test_a_new_dispatch_has_its_own_confirming_run`.
@pytest.mark.parametrize("gate", ["pytest-touched", "swift", "phone"])
def test_a_spent_gate_gets_one_confirming_run_on_a_changed_tree(run, gate):
    repo, scratch = run
    if gate == "pytest-touched":
        _stub_small_pick(repo)
    cmds = [_red("one"), _red("two"), _red("three")]
    for cmd in cmds:
        _confirm_run(repo, scratch, gate, cmd)
    _change(repo)
    done = _confirm_run(repo, scratch, gate, _GREEN)
    assert done.returncode == 0, done.stdout + done.stderr
    assert ("CONFIRMING RUN: the tree changed since the red run — one run, then stop"
            in done.stdout)
    assert [bool(r.get("confirm")) for r in _ledger(scratch)] == [False, False, False, True]


def test_a_spent_gate_on_the_same_tree_gets_no_confirming_run(run):
    repo, scratch = run
    _spend(repo, scratch, "pytest-targeted")
    marker = scratch / "ran"
    done = _run_gate(repo, scratch, "pytest-targeted", ["sh", "-c", f"touch {marker}"])
    assert done.returncode == 3 and "BUDGET SPENT" in done.stdout and not marker.exists()
    assert len(_ledger(scratch)) == 3


def test_a_red_confirming_run_ends_the_gate_for_the_dispatch(run):
    repo, scratch = run
    _spend(repo, scratch, "pytest-targeted")
    _change(repo)
    done = _run_gate(repo, scratch, "pytest-targeted", _red("four"))
    assert done.returncode == 3, done.stdout
    assert "CONFIRMING RUN RED" in done.stdout and "STATUS: partial" in done.stdout
    assert _ledger(scratch)[-1]["confirm"] is True
    _change(repo)
    marker = scratch / "ran"
    again = _run_gate(repo, scratch, "pytest-targeted", ["sh", "-c", f"touch {marker}"])
    assert again.returncode == 3 and not marker.exists(), again.stdout
    assert len(_ledger(scratch)) == 4


def test_a_confirming_run_red_only_on_pre_existing_ids_proves_the_fix(run):
    repo, scratch = run
    _spend(repo, scratch, "pytest-targeted")
    _change(repo)
    (scratch / "pre-existing.txt").write_text("tests/test_thing.py::old\n", encoding="utf-8")
    done = _run_gate(repo, scratch, "pytest-targeted", _red("old"))
    assert done.returncode == 1 and "PRE-EXISTING ONLY" in done.stdout, done.stdout
    assert "CONFIRMING RUN RED" not in done.stdout
    assert _ledger(scratch)[-1]["confirm"] is True
    # Still one confirming run, and the refusal does not call it red.
    _change(repo)
    again = _run_gate(repo, scratch, "pytest-targeted", _GREEN)
    assert again.returncode == 3 and "BUDGET SPENT" in again.stdout, again.stdout
    assert len(_ledger(scratch)) == 4


def test_the_same_ids_twice_then_a_fix_gets_one_confirming_run(run):
    repo, scratch = run
    assert _run_gate(repo, scratch, "pytest-targeted", _red("one")).returncode == 1
    assert _run_gate(repo, scratch, "pytest-targeted", _red("one")).returncode == 4
    _change(repo)
    done = _run_gate(repo, scratch, "pytest-targeted", _red("one"))
    assert done.returncode == 3 and "CONFIRMING RUN RED" in done.stdout, done.stdout
    assert [bool(r.get("confirm")) for r in _ledger(scratch)] == [False, False, True]


def test_the_full_suite_never_gets_a_confirming_run(run):
    repo, scratch = run
    for name in ("one", "two"):
        assert _run_gate(repo, scratch, "pytest-full", _red(name)).returncode == 1
    _change(repo)
    done = _run_gate(repo, scratch, "pytest-full", _GREEN)
    assert done.returncode == 3 and "CONFIRMING" not in done.stdout


def test_a_new_dispatch_has_its_own_confirming_run(run):
    repo, scratch = run
    for dispatch in ("1", "2"):
        _spend(repo, scratch, "pytest-targeted", dispatch)
        _change(repo)
        done = _run_gate(repo, scratch, "pytest-targeted", _GREEN, dispatch)
        assert done.returncode == 0, done.stdout + done.stderr
        assert ("CONFIRMING RUN: the tree changed since the red run — one run, then stop"
                in done.stdout)
        assert [bool(r.get("confirm")) for r in _ledger(scratch)][-4:] == [False, False, False, True]


def test_an_ended_run_does_not_use_up_the_confirming_run(run):
    repo, scratch = run
    _spend(repo, scratch, "swift")
    _change(repo)
    ended = _run_gate(repo, scratch, "swift", ["sh", "-c", ENDED])
    assert ended.returncode == 76, ended.stdout
    done = _run_gate(repo, scratch, "swift", _GREEN)
    assert done.returncode == 0 and "CONFIRMING RUN:" in done.stdout, done.stdout
    assert _ledger(scratch)[-1]["confirm"] is True


def _stub_small_pick(repo: Path) -> None:
    """`pytest-touched` computes its command; the throwaway repo gets its own
    copy of the helper with a stub picker that runs `<scratch>/cmd.sh`."""
    _own_helper(repo)
    (repo / "tools/touched_tests.py").write_text(
        "import sys\n"
        "print('TOUCHED: 1 files + guard')\n"
        "print('argv: sh %s/cmd.sh' % sys.argv[sys.argv.index('--scratch') + 1])\n",
        encoding="utf-8")


def _confirm_run(repo: Path, scratch: Path, gate: str, cmd: list[str]):
    """One run of `gate` doing what `cmd` does; `pytest-touched` takes no
    command, so its stub pick reads the script it is to run."""
    if gate != "pytest-touched":
        return _run_gate(repo, scratch, gate, cmd)
    (scratch / "cmd.sh").write_text(cmd[2] + "\n", encoding="utf-8")
    env = {**os.environ, "SCRATCH": str(scratch), "SHIP_PYTEST": str(PYTEST),
           "DARK_ARMY_SUITE_LOCK": str(scratch / "suite.lock")}
    env.pop("DARK_ARMY_SUITE_LOCK_HELD", None)
    return subprocess.run(
        ["bash", str(repo / ".claude/skills/buildidea/gate.sh"), "run", gate, "1"],
        cwd=repo, env=env, capture_output=True, text=True)


# --- a run the simulator's own home screen spoiled ----------------------------

SIM_18_PRO, SIM_18 = "UDID-18-PRO", "UDID-18"
RED_PHONE = {"STUB_PHONE_EXIT": "65"}


def _report(folder: Path, proc: str, bundle: str, udid: str = "", asi: str = "",
            stem: str = "", path: str = "") -> None:
    body = {"procName": proc, "bundleInfo": {"CFBundleIdentifier": bundle},
            "coalitionName": (f"com.apple.CoreSimulator.SimDevice.{udid}"
                              if udid else "com.bob-companion.menubar"),
            "termination": {"indicator": "Abort trap: 6"}}
    if asi:
        body["asi"] = {"libsystem_c.dylib": [asi]}
    if path:
        body["procPath"] = path
    folder.mkdir(exist_ok=True)
    (folder / f"{stem or proc}-2026-12-22-083000.ips").write_text(
        json.dumps({"app_name": proc, "bundleID": bundle}) + "\n" + json.dumps(body, indent=2))


def _home_screen(folder: Path, udid: str = SIM_18_PRO) -> None:
    _report(folder, "SpringBoard", "com.apple.springboard", udid)


@pytest.fixture
def sim(phone_env, tmp_path):
    repo, scratch, env = phone_env
    devices = tmp_path / "devices.json"
    devices.write_text(json.dumps({"devices": {
        "com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
            {"name": "iPhone 18 Pro", "udid": SIM_18_PRO, "state": "Booted"},
            {"name": "iPhone 18", "udid": SIM_18, "state": "Booted"}]}}))
    reports = tmp_path / "reports"
    reports.mkdir()
    env.update(STUB_DEVICES=str(devices), STUB_REPORTS=str(reports))
    return repo, scratch, env, reports


def _rows_of(scratch: Path, gate: str = "phone") -> list[dict]:
    path = scratch / "ship-attempts.json"
    return [r for r in _ledger(scratch) if r["gate"] == gate] if path.exists() else []


def test_a_simulator_crash_is_not_an_attempt_and_says_so(sim):
    repo, scratch, env, reports = sim
    _home_screen(reports)
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 75, done.stdout + done.stderr
    assert ("SIMULATOR CRASHED: Apple's home screen on iPhone 18 Pro crashed during "
            "this run \u2014 not an attempt; run it again") in done.stdout
    assert _rows_of(scratch) == []


def test_a_second_simulator_crash_in_the_dispatch_is_counted(sim):
    repo, scratch, env, reports = sim
    _home_screen(reports)
    assert _phone_run(repo, scratch, env, **RED_PHONE).returncode == 75
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 65, done.stdout + done.stderr
    assert "crashed again" in done.stdout.lower()
    assert [r["exit"] for r in _rows_of(scratch)] == [65]
    # A new dispatch has its one free repeat again.
    assert _phone_run(repo, scratch, env, dispatch="2", **RED_PHONE).returncode == 75


@pytest.mark.parametrize("beside", ["our-app", "test-runner", "another-device",
                                    "unreadable"])
def test_a_red_run_is_counted_when_the_simulator_crash_is_not_the_whole_story(sim, beside):
    repo, scratch, env, reports = sim
    if beside == "another-device":
        _home_screen(reports, SIM_18)
    else:
        _home_screen(reports)
    if beside == "our-app":
        _report(reports, "BobPhone", "com.robertandrosz.bobphone", SIM_18_PRO)
    elif beside == "test-runner":
        _report(reports, "xctest", "com.apple.dt.xctest.tool", SIM_18_PRO)
    elif beside == "unreadable":
        (reports / "BobPhone-2026-12-22-083001.ips").write_text("{half a rep")
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 65, done.stdout + done.stderr
    assert "SIMULATOR CRASHED" not in done.stdout
    assert len(_rows_of(scratch)) == 1


def _poster_twice(folder: Path, udid: str = SIM_18_PRO) -> None:
    for stem in ("PosterBoard", "PosterBoard-again"):
        _report(folder, "PosterBoard", "com.apple.PosterBoard", udid, stem=stem,
                path="/x/PosterBoard.app/PosterBoard")


def test_a_looping_run_is_not_an_attempt_and_the_second_is_counted(sim):
    repo, scratch, env, reports = sim
    _poster_twice(reports)
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 75, done.stdout + done.stderr
    assert "SIMULATOR LOOPING: Apple's PosterBoard on iPhone 18 Pro" in done.stdout
    assert ("SIMULATOR CRASHED: Apple's PosterBoard on iPhone 18 Pro crashed during "
            "this run") in done.stdout
    assert _rows_of(scratch) == []
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 70, done.stdout + done.stderr
    assert "SIMULATOR CRASHED AGAIN" in done.stdout
    assert [r["exit"] for r in _rows_of(scratch)] == [70]
    assert "exit: 70" in (scratch / "gate-phone-d1-a0.log").read_text()


def test_a_looping_run_beside_our_own_crash_is_counted_at_once(sim):
    repo, scratch, env, reports = sim
    _poster_twice(reports)
    _report(reports, "BobPhone", "com.robertandrosz.bobphone", SIM_18_PRO)
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 70, done.stdout + done.stderr
    assert "SIMULATOR CRASHED" not in done.stdout
    assert len(_rows_of(scratch)) == 1


def test_a_home_screen_crash_and_then_a_looping_run_share_one_free_repeat(sim):
    repo, scratch, env, reports = sim
    _home_screen(reports)
    assert _phone_run(repo, scratch, env, **RED_PHONE).returncode == 75
    (reports / "SpringBoard-2026-12-22-083000.ips").unlink()
    _poster_twice(reports)
    done = _phone_run(repo, scratch, env, **RED_PHONE)
    assert done.returncode == 70, done.stdout + done.stderr
    assert len(_rows_of(scratch)) == 1


def test_a_green_run_beside_a_simulator_crash_is_untouched(sim):
    repo, scratch, env, reports = sim
    _home_screen(reports)
    done = _phone_run(repo, scratch, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "SIMULATOR CRASHED" not in done.stdout
    assert "CRASH REPORT: SpringBoard \u00d71" in done.stdout
    assert len(_rows_of(scratch)) == 1


def test_a_forked_python_crash_prints_a_notice_and_leaves_the_simulator_crash_rules_alone(run, tmp_path):
    repo, scratch = run
    reports = tmp_path / "reports"
    _report(reports, "Python", "com.apple.python3",
            asi="crashed on child side of fork pre-exec", stem="Python")
    # A service inside a simulator that is not the home screen is not listed.
    _report(reports, "tccd", "com.apple.tccd", SIM_18)
    script = (f'mkdir -p "$DARK_ARMY_CRASH_DIR"; cp {reports}/*.ips '
              '"$DARK_ARMY_CRASH_DIR"/; exit 0')
    done = _gate(repo, scratch, "run", "bundle", "1", "--", "sh", "-c", script)
    assert done.returncode == 0, done.stdout + done.stderr
    assert ("CRASH REPORT: Python \u00d71 \u2014 Abort trap: 6; a forked child; start a "
            "fresh interpreter instead (may belong to another run on this Mac)") in done.stdout
    assert "tccd" not in done.stdout
    assert "CRASH REPORT" not in (scratch / "gate-bundle-d1-a0.log").read_text()


@pytest.mark.parametrize("crashed,code", [(SIM_18, 75), (SIM_18_PRO, 65)],
                         ids=["the-new-iphone", "the-old-iphone"])
def test_a_simulator_crash_is_asked_of_the_iphone_the_retry_used(sim, crashed, code):
    repo, scratch, env, reports = sim
    _home_screen(reports, crashed)
    done = _phone_run(repo, scratch, env, **RED_PHONE, STUB_PHONE_LOG=(
        "suite lock: trying once more on iPhone 18 instead of iPhone 18 Pro\n" + PHONE_LOG))
    assert done.returncode == code, done.stdout + done.stderr


def test_an_ended_run_is_never_called_a_simulator_crash(sim):
    repo, scratch, env, reports = sim
    _home_screen(reports)
    done = _phone_run(repo, scratch, env, STUB_PHONE_EXIT="76")
    assert done.returncode == 76 and "STUCK" in done.stdout, done.stdout
    assert "SIMULATOR CRASHED" not in done.stdout


def test_a_simulator_crash_from_an_earlier_run_in_the_line_is_not_this_runs(sim):
    """The report lands while this run is still waiting its turn."""
    repo, scratch, env, reports = sim
    held = open(scratch / "suite.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    log = scratch / "gate-phone-d1-a0.log"
    with ThreadPoolExecutor(1) as pool:
        try:
            waiting = pool.submit(_phone_run, repo, scratch, env, **RED_PHONE)
            deadline = time.time() + 30
            while not (log.exists() and "suite lock: waiting" in log.read_text()):
                assert time.time() < deadline, "the run never stood in the line"
                time.sleep(0.05)
            _home_screen(scratch / "crashes")
            time.sleep(1.1)     # the clock the run reads is whole seconds
        finally:
            held.close()
        done = waiting.result()
    assert "simulator-since: " in log.read_text()
    assert done.returncode == 65, done.stdout + done.stderr
    assert "SIMULATOR CRASHED" not in done.stdout
    assert "CRASH REPORT" not in done.stdout
    assert len(_rows_of(scratch)) == 1


# --- one whole run a stage, the floors and the two fast doors -----------------


def test_unsure_rounds_still_make_one_full_run(touched_env):
    """A card that edits `conftest.py` in each of three rounds: the quick run
    stays quick every time, and the closing run is the only whole one."""
    repo, scratch, env = touched_env
    conftest = repo / "host/tests/conftest.py"
    for dispatch in ("1", "2", "3"):
        conftest.write_text(f"x = {dispatch}\n", encoding="utf-8")
        done = _touched(repo, scratch, env, dispatch=dispatch)
        assert done.returncode == 0 and "unsure: host/tests/conftest.py" in done.stdout, done.stdout
    assert _closing(repo, scratch, env).returncode == 0
    (full,) = [r for r in _ledger(scratch) if r["gate"] == "pytest-full"]
    assert full["closing"] is True
    assert [r["gate"] for r in _ledger(scratch)].count("pytest-touched") == 3


def test_a_full_run_without_closing_is_refused(touched_env):
    repo, scratch, env = touched_env
    done = _gate(repo, scratch, "run", "pytest-full", "1", "--", *PYTEST_CANON, extra_env=env)
    assert done.returncode == 2, done.stdout + done.stderr
    said = done.stdout + done.stderr
    assert "once, after the reviews" in said and "gate.sh run pytest-touched" in said
    assert not (scratch / "ship-attempts.json").exists()
    assert not list(scratch.glob("gate-*.log"))
    _break_picker(scratch)
    failed = _touched(repo, scratch, env)
    assert failed.returncode == 0, failed.stdout + failed.stderr
    assert [r["gate"] for r in _ledger(scratch)] == ["pytest-full"]


# `gate.sh lane` reads two files of its scratch folder and nothing else, so one
# start of the helper answers every row of a table: each in a subshell and a
# folder of its own. The first row is also asked the ordinary way, and a table
# whose two answers differ is not believed. A row with no clean answer (it
# failed, ended the shell or hung) is asked again alone, as every row once was.
_LANES_IN_ONE_START = """
set -- lane
SCRATCH="$ROWS/000"
. "$0" >"$ROWS/start" 2>&1
for row in "$ROWS"/*/; do
    row="${row%/}"
    (SCRATCH="$row"; cmd_lane) >"$row/out" 2>"$row/err" </dev/null
    echo "$?" >"$row/code"
done
"""
_LANES: dict[str, dict] = {}


def _write_delta(folder: Path, paths: str, patch: str) -> None:
    (folder / "ship-delta-paths.txt").write_text(paths, encoding="utf-8")
    (folder / "ship-delta.patch").write_text(patch, encoding="utf-8")


def _read_lanes(folder: Path, repo: Path, deltas: list[tuple[str, str]],
                script: Path = GATE, limit: float = 120) -> dict[tuple[str, str], list[str]]:
    """{(paths, patch): the lines the helper prints}, for the rows it answered."""
    for number, delta in enumerate(deltas):
        (folder / f"{number:03}").mkdir()
        _write_delta(folder / f"{number:03}", *delta)
    started = subprocess.Popen(["bash", "-c", _LANES_IN_ONE_START, str(script)], cwd=repo,
                               env={**_gate_env(folder / "000"), "ROWS": str(folder)},
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        started.wait(limit)
    except subprocess.TimeoutExpired:
        os.killpg(started.pid, signal.SIGKILL)
        started.wait()
    answers = {}
    for number, delta in enumerate(deltas):
        row = folder / f"{number:03}"
        if (row / "code").exists() and (row / "code").read_text() == "0\n":
            answers[delta] = (row / "out").read_text(encoding="utf-8")
    if not deltas or answers.get(deltas[0]) != (folder / "start").read_text(encoding="utf-8"):
        return {}
    return {delta: text.splitlines() for delta, text in answers.items()}


def _deltas(of_row):
    """Marks a table: `of_row(**row)` gives the (paths, patch) pairs it asks about."""
    def mark(test):
        test.deltas = lambda row: [("".join(p + "\n" for p in paths), patch)
                                   for paths, patch in of_row(**row)]
        return test
    return mark


@pytest.fixture
def lanes(request, tmp_path_factory, _template_repo):
    """What `gate.sh lane` prints for each of this row's deltas, once called:
    a helper that is broken fails the test, not its set-up."""
    def read() -> list[list[str]]:
        table, asked = request.node.originalname, request.function.deltas
        if table not in _LANES:
            rows = [item.callspec.params for item in request.session.items
                    if item.path == request.node.path and item.originalname == table]
            deltas = list(dict.fromkeys(delta for row in rows for delta in asked(row)))
            _LANES[table] = _read_lanes(tmp_path_factory.mktemp("lanes"), _template_repo[0],
                                        deltas) if len(deltas) > 1 else {}
        out = []
        for delta in asked(request.node.callspec.params):
            if delta not in _LANES[table]:
                repo, scratch = request.getfixturevalue("run")
                _write_delta(scratch, *delta)
                done = _gate(repo, scratch, "lane")
                assert done.returncode == 0, done.stderr
                _LANES[table][delta] = done.stdout.splitlines()
            out.append(_LANES[table][delta])
        return out
    return read


def _lane(repo, scratch, paths: list[str], patch: str) -> list[str]:
    (scratch / "ship-delta-paths.txt").write_text("".join(p + "\n" for p in paths), encoding="utf-8")
    (scratch / "ship-delta.patch").write_text(patch, encoding="utf-8")
    done = _gate(repo, scratch, "lane")
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def _hunk(path: str, *lines: str) -> str:
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n"
            + "".join(line + "\n" for line in lines))


def _field(out: list[str], name: str) -> str:
    (line,) = [l for l in out if l.startswith(name + ": ")]
    return line[len(name) + 2:].strip()


_KINDS = [
    # installed copy differs from the source
    ("bd615eba", "host/dark_army_menubar/notifier.py", "+x = 1"),
    ("a5036d5b", "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/gate.sh", "+echo"),
    ("d092a693", "host/dark_army_menubar/agent_pack/template/.claude/skills/taste/taste_measure.py", "+x = 1"),
    ("2a1c849d", "host/dark_army_menubar/hooks.py", "+x = 1"),
    # saved data, and what comes back after a restart
    ("c4dd3055", "host/dark_army_daemon/chief_waiting.py", "+    os.replace(tmp, path)"),
    ("959e81eb", "host/dark_army_daemon/paths.py", "+x = 1"),
    ("2aa6b4e4", "host/dark_army_daemon/board_run_steps_store.py", "+x = 1"),
    ("7a0711af", "ios/BobPhone/Receipts.swift", "+let x = 1"),
    ("37dedbed", "panel/Sources/BobPanel/ChiefQueue.swift", "+    UserDefaults.standard.set(x, forKey: k)"),
    # a press that ends or deletes something
    ("d32edbde", "host/dark_army_daemon/daemon_board.py", "+        await self.stop_session(sid)"),
]


@pytest.mark.parametrize("card, path, line", _KINDS, ids=[k[0] for k in _KINDS])
@_deltas(lambda card, path, line: [([path], _hunk(path, line))])
def test_the_integration_floor_keeps_each_kind_it_found(lanes, card, path, line):
    (out,) = lanes()
    assert _field(out, "integration") != "no", (card, out)
    assert _field(out, "integration") != "", (card, out)
    assert out[0] == "LANE: full"


@pytest.mark.parametrize("path, line", [
    ("panel/Sources/BobPanel/Settings.swift", '+    Text("Saved")'),
    ("host/dark_army_daemon/api_server.py", "+    return body"),
    ("host/dark_army_daemon/signals.py", "+    skill = 1"),
    ("host/tests/test_store.py", "+    os.replace(a, b)"),
    ("panel/Tests/BobPanelTests/FooTests.swift", "+    UserDefaults.standard.removeObject(forKey: k)"),
    ("docs/note.md", "+It calls stop_session and save_all(."),
    ("CLAUDE.md", "+`delete_card` then `kill(`"),
], ids=["ordinary-screen", "api-server", "signals", "in-tests", "in-swift-tests", "in-docs", "in-md"])
@_deltas(lambda path, line: [([path], _hunk(path, line))])
def test_the_integration_floor_keeps_quiet_about_the_rest(lanes, path, line):
    (out,) = lanes()
    assert _field(out, "integration") == "no", out


def test_the_integration_floor_keeps_reading_a_patch_with_no_headers(run):
    repo, scratch = run
    out = _lane(repo, scratch, ["panel/Sources/BobPanel/Foo.swift"], "+    try? FileManager.default.removeItem(at: url)\n")
    assert _field(out, "integration") != "no" and "removeItem" in _field(out, "integration"), out


@pytest.mark.parametrize("word", [
    "atomic_write(", "os.replace(", "CREATE TABLE x", "ALTER TABLE x", "_PRIVATE_FILES",
    "save_devices(", "_ledger_save(", ".save(", "restoreHeld", "UserDefaults", "@AppStorage",
    "close_terminal", "stop_session", "delete_card", "board_delete", "clear_done", "pressDone",
    "pressStop", "pressClose", "pressDelete", "rmtree", "unlink(", "removeItem", "SIGTERM",
    "SIGKILL", "os.kill(pid, 0)", "    kill(pid, 0)",
])
@_deltas(lambda word: [(["host/dark_army_daemon/other.py"],
                        _hunk("host/dark_army_daemon/other.py", "+    " + word))])
def test_the_integration_floor_keeps_every_named_word(lanes, word):
    (out,) = lanes()
    assert _field(out, "integration").startswith("content: "), out


def test_the_integration_floor_keeps_whole_words_only_for_kill(run):
    repo, scratch = run
    out = _lane(repo, scratch, ["host/dark_army_daemon/other.py"],
                _hunk("host/dark_army_daemon/other.py", "+    skill(1)", "+    overkill(2)"))
    assert _field(out, "integration") == "no", out


def _view(n: int, extra: str = "") -> str:
    path = "panel/Sources/BobPanel/SettingsView.swift"
    lines = [f"+line {i}" for i in range(n - (1 if extra else 0))]
    if extra:
        lines.append(extra)
    return _hunk(path, *lines)


_VIEW = ["panel/Sources/BobPanel/SettingsView.swift"]
_SETTINGS = "panel/Sources/BobPanel/Settings.swift"


@pytest.mark.parametrize("paths, patch, lane, door", [
    (_VIEW, _view(300), "fast", "looks"),
    (_VIEW, _view(301), "full", "none"),
    (_VIEW + ["host/tests/test_view.py"],
     _view(200) + _hunk("host/tests/test_view.py", *[f"+t {i}" for i in range(400)]), "fast", "looks"),
    (_VIEW + ["host/tests/test_view.py", "docs/x.md", "panel/Tests/BobPanelTests/T.swift",
              "ios/BobPhoneTests/T.swift", "host/tests/ui_counts.py"],
     _view(200), "fast", "looks"),
    (_VIEW, _view(200, "+    client.send(.stop)"), "full", "none"),
    (_VIEW, _view(200, "+    store.postAction(x)"), "full", "none"),
    (_VIEW, _view(200, "+    UserDefaults.standard.set(1, forKey: k)"), "full", "none"),
    (_VIEW, _view(200, "+    pressDelete(card)"), "full", "none"),
    (_VIEW, _view(200, '+    r.setValue(t, forHTTPHeaderField: "X-Bob-Token")'), "full", "none"),
    (["panel/Sources/BobPanel/CardModels.swift"],
     _hunk("panel/Sources/BobPanel/CardModels.swift", *[f"+l {i}" for i in range(200)]), "full", "none"),
    (["ios/BobPhone/RunStore.swift"],
     _hunk("ios/BobPhone/RunStore.swift", *[f"+l {i}" for i in range(200)]), "full", "none"),
    (["ios/BobPhone/CardDetailView.swift"],
     _hunk("ios/BobPhone/CardDetailView.swift", *[f"+l {i}" for i in range(200)]), "fast", "looks"),
    (_VIEW + [".claude/agents/x.md"], _view(200), "full", "none"),
    (_VIEW + ["tools/x.py"], _view(200), "full", "none"),
    (_VIEW + ["analytics/events.md"], _view(200), "full", "none"),
    (_VIEW + ["CLAUDE.md"], _view(200), "full", "none"),
    (["host/tests/test_view.py", "docs/x.md"],
     _hunk("host/tests/test_view.py", *[f"+t {i}" for i in range(200)]), "full", "none"),
], ids=["at-300", "at-301", "many-test-lines", "tests-and-docs-beside", "sending", "posting",
        "saved-data", "destructive", "security", "models-file", "store-file", "phone-screen",
        "agent-brief", "tools", "analytics", "root-md", "no-drawing-file"])
@_deltas(lambda paths, patch, lane, door: [(paths, patch)])
def test_the_looks_door(lanes, paths, patch, lane, door):
    (out,) = lanes()
    assert out[0] == f"LANE: {lane}", out
    assert _field(out, "door").startswith(door), out


def test_the_looks_door_reads_a_state_name_as_drawing(run):
    repo, scratch = run
    out = _lane(repo, scratch, _VIEW, _view(200, "+    if state != .unpaired { line(x) }"))
    assert _field(out, "door").startswith("looks"), out


@pytest.mark.parametrize("line", [
    "TerminalPane(card: card, client: client)",
    "static func deployRail(run: DeployRun) -> RunRail {",
    "static func mergeHeading(_ count: Int) -> String {",
    "private func startButton(_ live: BoardCard) -> some View {",
    "rail.restart(0)",
])
@_deltas(lambda line: [(_VIEW, _view(200, "+    " + line))])
def test_the_looks_door_leaves_ordinary_drawing_alone(lanes, line):
    (out,) = lanes()
    assert _field(out, "door").startswith("looks"), out


def test_the_looks_door_is_not_the_small_door(run):
    repo, scratch = run
    out = _lane(repo, scratch, _VIEW, _view(100))
    assert _field(out, "door") == "small (product lines: 100)", out


def test_the_looks_door_counts_product_lines_not_tests(run):
    repo, scratch = run
    patch = _view(200) + _hunk("docs/x.md", "+words", "+more")
    out = _lane(repo, scratch, _VIEW + ["docs/x.md"], patch)
    assert "product lines: 200" in _field(out, "door"), out


_SENDS = [
    "client.boardReviewMerge(card)", "client.boardDelete(card)", "client.boardUpdate(card, f)",
    "client.boardReorder(f)", "client.boardReset(root)", "client.setAwayDays(3)",
    "client.enrollProject(root)", "client.terminalInput(id, bytes)", "client.enqueue(body)",
    "client.stop(id)", "self.client?.stop(id)", "client!.chiefOpen()", "home.request(path)",
    "outbox.retryNow(id)", "transport.conversationPage(id)", "PhoneActions.enqueue(x)",
    "enqueue(receipt)", "phoneClient.refresh()", "actions.sendToggle(action: a, wanted: w)",
    "state.sendVerb(card)", "shared.sendAction(name)", "board.startCard(card)",
    "post(\"/api/x\")", "answerQuestion(id, text)", "pressReviewMerge(card)",
    "Button(\"x\", action: client.refresh)", "client\n+        .boardReviewMerge(card)",
    "URLSession.shared.dataTask(with: request).resume()",
    # the client handed to another object's method
    "state.moveCard(card, to: .done, client: client)", "state.retry(card, client: client)",
    "state.refineCard(card, client: client)",
    "state.moveCardToEpic(card.id, epicId: e, client: client)",
    "other.anything(card, client: self.client)",
    "state.moveCardToEpic(\n+        card.id, epicId: e, client: client)",
    # a view's own bare sending helpers
    "deployAll()", "deploy(root)", "endHeld(project)", "merge(live)", "mergeAll(root)",
    "mergeAllStop(root)", "reviewAndMerge()", "runReview()", "fixMerge(live)", "unqueue(id)",
    "promote()", "start(skipPlanGate: true)", "delete()", "self.merge(live)",
    "Button(\"Go\", action: reviewAndMerge)",
]


@pytest.mark.parametrize("call", _SENDS, ids=[c.split("\n")[0] for c in _SENDS])
@_deltas(lambda call: [(_VIEW, _view(200, "+    " + call))])
def test_the_looks_door_refuses_every_line_that_sends(lanes, call):
    (out,) = lanes()
    assert out[0] == "LANE: full" and _field(out, "door").startswith("none"), out


@pytest.mark.parametrize("path", [
    "ios/BobPhone/SRP.swift", "ios/BobPhone/IntentWrite.swift", "ios/BobPhone/BigUInt.swift",
    "ios/BobPhone/LockScreenActions.swift", "ios/BobPhone/VoiceIntents.swift",
    "ios/BobPhone/RelayPass.swift", "ios/BobPhone/BotAccess.swift", "ios/BobPhone/Actions.swift",
    "ios/BobPhone/Verbs.swift", "ios/BobPhone/ParityVerbs.swift",
    "panel/Sources/BobPanel/StateDirectory.swift", "panel/Sources/BobPanel/SettingsActions.swift",
    "panel/Sources/BobPanel/StdinCommands.swift", "panel/Sources/BobPanel/main.swift",
    "panel/Sources/BobPanel/Verbs.swift",
])
@_deltas(lambda path: [([path], _hunk(path, *[f"+l {i}" for i in range(200)])),
                       (_VIEW + [path], _view(100) + _hunk(path, *[f"+l {i}" for i in range(200)]))])
def test_the_looks_door_counts_only_drawing_files(lanes, path):
    out, beside = lanes()
    assert out[0] == "LANE: full", out
    assert beside[0] == "LANE: full", beside


@pytest.mark.parametrize("word", [
    "client.boardDelete(c)", "client.boardClearDone()", "client.boardReset(r)",
    "client.boardEpicDelete(c)", "client.scoutingDelete(id)", "deleteCard(card)",
    "state.deleteEpic(e)", "client.flagDelete(id)", "closeTerminal(id)", "stopSession(id)",
    "client.stop(id)", "client.unpairDevice(id)", "client.unenrollProject(r)", "unenrol(r)",
    "forgetPairing()", "clearAllDone()", "boardManualClear(c)", "missionEnd(id)",
    "closeTab(t)", "sendSwipeDelete(c)", "outbox.remove(id)", "dismissTerminal(id)",
    "client.enqueue(action: PhoneActions.boardDelete, fields: f)",
    "send(PhoneActions.boardClearDone)", "send(PhoneActions.scoutingDelete)",
    "send(PhoneActions.reviewEnd)", "send(PhoneActions.boardSpeedUpStop)",
    "send(PhoneActions.missionTabClose)", "send(PhoneActions.deleteAgent)",
])
@_deltas(lambda word: [([_SETTINGS], _hunk(_SETTINGS, "+    " + word))])
def test_the_integration_floor_keeps_the_apps_end_and_delete_verbs(lanes, word):
    (out,) = lanes()
    assert _field(out, "integration").startswith("content: "), out


@pytest.mark.parametrize("word", ["engine.stop()", "stops: [Gradient.Stop]", "isDeleted", "closeButton(x)"])
@_deltas(lambda word: [([_SETTINGS], _hunk(_SETTINGS, "+    " + word))])
def test_the_integration_floor_keeps_quiet_about_drawing_words(lanes, word):
    (out,) = lanes()
    assert _field(out, "integration") == "no", out


def test_the_lane_reads_past_a_byte_that_is_not_utf8(run):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text(_VIEW[0] + "\n", encoding="utf-8")
    (scratch / "ship-delta.patch").write_bytes(
        _view(200).encode() + b"+    // \xff\n+    client.boardDelete(card)\n+    X-Bob-Token \xff\n")
    done = _gate(repo, scratch, "lane", extra_env={"LC_ALL": "en_US.UTF-8"})
    out = done.stdout.splitlines()
    assert out[0] == "LANE: full", done.stdout + done.stderr
    assert "boardDelete" in _field(out, "integration"), out
    assert "X-Bob-Token" in _field(out, "security"), out
    assert "multibyte" not in done.stderr, done.stderr


def test_the_lane_is_full_when_the_patch_cannot_be_read(run):
    repo, scratch = run
    patch = scratch / "ship-delta.patch"
    patch.chmod(0)
    try:
        done = _gate(repo, scratch, "lane")
    finally:
        patch.chmod(0o644)
    assert done.stdout.startswith("LANE: full"), done.stdout + done.stderr


def test_the_lane_reads_a_hunk_line_that_looks_like_a_header(run):
    """A removed `-- comment` line reads `--- comment` inside a hunk."""
    repo, scratch = run
    path = "host/dark_army_daemon/other.py"
    out = _lane(repo, scratch, [path], _hunk(path, "--- UserDefaults", "+++ stop_session"))
    words = _field(out, "integration")
    assert "UserDefaults" in words and "stop_session" in words, out


def test_the_ledger_row_is_written_under_a_comma_decimal_locale(run):
    """A Mac set to Polish prints `0,1`; the row was lost, and with it every
    attempt, free run and stop. Where the locale is missing, C is used and the
    case holds trivially."""
    repo, scratch = run
    done = _gate(repo, scratch, "run", "lint", "1", "--", "true",
                 extra_env={"LC_ALL": "pl_PL.UTF-8"})
    assert done.returncode == 0 and "Traceback" not in done.stderr, done.stderr
    assert [row["gate"] for row in _ledger(scratch)] == ["lint"]


# --- an unowned red is the change's own --------------------------------------

def test_an_unowned_id_green_at_the_baseline_is_yours_every_time(run):
    """No answer excuses it: not a first look, and not an excuse an older run
    left in the scratch folder."""
    repo, scratch = run
    (repo / "host/tests/test_two.py").write_text(
        "import pytest\n\n\n@pytest.mark.parametrize('n', range(2))\n"
        "def test_n(n):\n    pass\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "two")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"), encoding="utf-8")
    ids = ["tests/test_thing.py::test_a", "tests/test_two.py::test_n[0]",
           "tests/test_two.py::test_n[1]"]
    key = _gate(repo, scratch, "fingerprint", "flaky").stdout.strip()
    (scratch / "flaky.txt").write_text("".join(f"{key}\t{i}\n" for i in ids), encoding="utf-8")

    done = _gate(repo, scratch, "classify", *ids)
    assert done.stdout.splitlines() == [f"YOURS {i} (green at baseline)" for i in ids], (
        done.stdout + done.stderr)

    red = ["sh", "-c", 'echo "FAILED tests/test_thing.py::test_a - boom"; exit 1']
    first = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    second = _gate(repo, scratch, "run", "pytest-targeted", "1", "--", *red)
    assert first.returncode == 1 and "not counted" not in first.stdout, first.stdout
    assert second.returncode == 4 and "SAME FAILURE TWICE" in second.stdout, second.stdout
    assert "not counted" not in second.stdout, second.stdout
    assert [row["failing_ids"] for row in _ledger(scratch)] == [[ids[0]], [ids[0]]]
    assert not list(scratch.glob("clean-head*")), "HEAD never moved: no second tree, no log"


# --- a commit that landed mid-run -------------------------------------------------

FLAG_TEST = ("from pathlib import Path\n\n\ndef test_x():\n"
             "    flag = Path(__file__).resolve().parents[2] / 'flags/flag.txt'\n"
             "    assert flag.read_text() == 'ok'\n")


def _break_the_flag_mid_run(repo: Path, scratch: Path, *tests: str) -> tuple[str, str]:
    """Commit tests that want `flags/flag.txt` to read ok, take the baseline there,
    then land a commit that breaks it. Returns (baseline7, head7)."""
    for name in tests:
        (repo / "host/tests" / name).write_text(FLAG_TEST, encoding="utf-8")
    (repo / "flags").mkdir()
    (repo / "flags/flag.txt").write_text("ok", encoding="utf-8")
    (repo / "docs").mkdir()
    (repo / "docs/context-host.md").write_text("old\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "green")
    base = _git(repo, "rev-parse", "HEAD")
    (scratch / "pre-ship-head.txt").write_text(base, encoding="utf-8")
    (repo / "flags/flag.txt").write_text("broken", encoding="utf-8")
    _git(repo, "commit", "-qam", "landed")
    return base[:7], _git(repo, "rev-parse", "HEAD")[:7]


def test_clean_head_names_the_commit_that_landed_and_broke_it(run):
    repo, scratch = run
    base, head = _break_the_flag_mid_run(repo, scratch, "test_landed.py", "test_ship_context.py")
    (repo / "docs/context-host.md").write_text("ours\n", encoding="utf-8")
    (repo / "host/tests/test_own.py").write_text("def test_x():\n    assert False\n", encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text(
        "docs/context-host.md\nhost/tests/test_own.py\n", encoding="utf-8")
    landed = ["tests/test_landed.py::test_x", "tests/test_ship_context.py::test_x"]
    done = _gate(repo, scratch, "classify", *landed,
                 "tests/test_thing.py::test_b", "tests/test_own.py::test_x")
    said = done.stdout.splitlines()
    why = f" (red at clean HEAD {head}: landed after this run's baseline {base} in {head} "
    assert done.stdout.count(why) == 2, done.stdout + done.stderr
    assert any(ln.startswith(f"IN-FLIGHT {landed[0]}{why}") for ln in said), done.stdout
    assert any(ln.startswith(f"IN-FLIGHT {landed[1]}{why}") for ln in said), done.stdout
    assert any(ln.startswith("PRE-EXISTING tests/test_thing.py::test_b ") for ln in said), done.stdout
    assert any(ln.startswith("YOURS tests/test_own.py::test_x (the delta touches ") for ln in said), done.stdout
    assert sorted((scratch / "in-flight.txt").read_text(encoding="utf-8").splitlines()) == landed
    log = (scratch / "clean-head-0.log").read_text(encoding="utf-8")
    assert "test_thing.py" not in log and "test_own.py" not in log
    removed = _gate(repo, scratch, "baseline", "--remove")
    assert removed.stdout.splitlines() == ["baseline worktree removed", "clean-HEAD worktree removed"]
    trees = _porcelain(repo)
    assert str(scratch.resolve() / "baseline") not in trees
    assert str(scratch.resolve() / "clean-head") not in trees


def test_clean_head_in_doubt_stays_yours_and_says_why(run):
    repo, scratch = run
    (repo / "host/tests/test_needs.py").write_text(
        FLAG_TEST.replace("flags/flag.txt", "need.txt"), encoding="utf-8")
    (repo / "need.txt").write_text("no", encoding="utf-8")
    base, head = _break_the_flag_mid_run(repo, scratch, "test_landed.py")
    ident = "tests/test_landed.py::test_x"
    held = f"YOURS {ident} (green at baseline)"
    (scratch / "clean-head").mkdir()
    (scratch / "clean-head/mine.txt").write_text("keep\n", encoding="utf-8")
    plain = _gate(repo, scratch, "classify", ident)
    assert plain.stdout.splitlines() == [
        f"{held} — clean HEAD {head} could not be replayed: treat as yours"], plain.stdout + plain.stderr
    assert (scratch / "clean-head/mine.txt").exists()
    delta = scratch / "ship-delta-paths.txt"
    before = delta.read_text(encoding="utf-8")
    said = f"{held} — a commit since this run's baseline touches flags/flag.txt in its delta: "
    delta.write_text("flags/flag.txt\n", encoding="utf-8")
    touched = _gate(repo, scratch, "classify", ident)
    assert touched.stdout.startswith(said), touched.stdout
    delta.write_text("flags/\n", encoding="utf-8")  # a new folder is one line of the delta
    folder = _gate(repo, scratch, "classify", ident)
    assert folder.stdout.startswith(said), folder.stdout
    assert not list(scratch.glob("clean-head-*.log"))
    delta.write_text(before, encoding="utf-8")
    _git(repo, "switch", "-qc", "card/abc")
    card = _gate(repo, scratch, "classify", ident)
    assert card.stdout.splitlines() == [held], card.stdout + card.stderr
    # Green at the baseline only through work nobody committed: clean HEAD
    # lacks it too, so red there says nothing about the landed commit.
    _git(repo, "switch", "-q", "-")
    shutil.rmtree(scratch / "clean-head")
    _gate(repo, scratch, "baseline", "--remove")
    (repo / "need.txt").write_text("ok", encoding="utf-8")
    (scratch / "pre-ship.patch").write_text(_git(repo, "diff"), encoding="utf-8")
    (scratch / "pre-ship-status.txt").write_text(" M need.txt\n", encoding="utf-8")
    (repo / "need.txt").write_text("broken by the run", encoding="utf-8")
    delta.write_text(before + "need.txt\n", encoding="utf-8")
    needs = _gate(repo, scratch, "classify", "tests/test_needs.py::test_x")
    assert needs.stdout.splitlines() == [
        f"YOURS tests/test_needs.py::test_x (green at baseline) — red at clean HEAD {head}, "
        f"but red at a clean baseline {base} too: treat as yours"], needs.stdout + needs.stderr
    assert not (scratch / "in-flight.txt").exists()


# --- the short command for a few phone tests -------------------------------------


@pytest.fixture
def targeted(phone_env):
    repo, scratch, env = phone_env
    ios = repo / "ios"
    (ios / "BobPhone.xcodeproj").mkdir()
    (ios / "BobPhone.xcodeproj/project.pbxproj").write_text(
        "A = {isa = PBXNativeTarget; name = BobPhoneTests; };\n", encoding="utf-8")
    (ios / "BobPhoneTests").mkdir()
    (ios / "BobPhoneTests/ActionReplyTests.swift").write_text(
        "final class ActionReplyTests: XCTestCase {\n  func testReply() {}\n}\n",
        encoding="utf-8")
    # No simulator folder: the check cannot judge a phone's name, on any Mac.
    env = {**env, "HOME": str(scratch / "home")}
    return repo, scratch, env


def _targeted(repo, scratch, env, *words, on="iPhone 18 Pro", **more):
    flags = ["--on", on] if on else []
    return _gate(repo, scratch, "run", "phone-targeted", "1", *flags, "--", *words,
                 extra_env={**env, **more})


def test_phone_targeted_composes_queues_and_takes_the_iphones_lock(targeted):
    repo, scratch, env = targeted
    done = _targeted(repo, scratch, env, "ActionReplyTests")
    assert done.returncode == 0, done.stdout + done.stderr
    argv = _argv_line(scratch, "gate-phone-targeted-d1-a0.log")
    assert "tools/suite_lock.py --label phone-targeted -- bash -c cd ios && xcodebuild test" in argv
    assert '-destination "platform=iOS Simulator,name=iPhone 18 Pro"' in argv
    assert '-derivedDataPath "$SCRATCH/build/phone"' in argv
    assert "-only-testing:BobPhoneTests/ActionReplyTests" in argv
    assert "-parallel-testing-enabled NO" in argv
    log = (scratch / "gate-phone-targeted-d1-a0.log").read_text(encoding="utf-8")
    assert "simulator-lock: iPhone 18 Pro " in log
    (row,) = [r for r in _ledger(scratch) if r["gate"] == "phone-targeted"]
    assert row["exit"] == 0 and "ios_digest" not in row


def test_phone_targeted_never_satisfies_reuse_phone(targeted):
    repo, scratch, env = targeted
    assert _targeted(repo, scratch, env, "ActionReplyTests").returncode == 0
    done = _phone_reuse(repo, scratch, env)
    assert done.returncode == 1 and _first(done).startswith("RERUN"), done.stdout


def test_phone_targeted_green_runs_are_free(targeted):
    repo, scratch, env = targeted
    for _ in range(4):
        done = _targeted(repo, scratch, env, "ActionReplyTests")
        assert done.returncode == 0, done.stdout + done.stderr


def test_phone_targeted_refuses_an_unknown_class_without_an_attempt(targeted):
    repo, scratch, env = targeted
    done = _targeted(repo, scratch, env, "ActionReplyTest")
    assert done.returncode == 2, done.stdout + done.stderr
    assert "ActionReplyTests" in done.stdout + done.stderr
    assert not (scratch / "ship-attempts.json").exists()


def test_a_run_turned_away_before_the_line_is_not_an_attempt(targeted):
    repo, scratch, env = targeted
    said = 'echo "suite lock: not queued: no such thing; nothing ran — not a test failure"; exit 77'
    done = _gate(repo, scratch, "run", "phone", "1", "--", "sh", "-c", said, extra_env=env)
    assert done.returncode == 77, done.stdout + done.stderr
    assert "NOT QUEUED: no such thing; not an attempt" in done.stdout
    assert not (scratch / "ship-attempts.json").exists()


def test_a_77_of_the_tests_own_is_counted(targeted):
    repo, scratch, env = targeted
    done = _gate(repo, scratch, "run", "phone", "1", "--", "sh", "-c", "exit 77", extra_env=env)
    assert done.returncode == 77 and "NOT QUEUED" not in done.stdout
    assert len(_ledger(scratch)) == 1


# --- the short command for a few panel test classes ---------------------------


@pytest.fixture
def panel_targeted(run):
    repo, scratch = run
    tests = repo / "panel/Tests/BobPanelTests"
    tests.mkdir(parents=True)
    (tests / "InboxTests.swift").write_text(
        "final class InboxTests: XCTestCase {}\n", encoding="utf-8")
    bin_dir = scratch / "bin"
    bin_dir.mkdir()
    (bin_dir / "swift").write_text("#!/bin/sh\nexit ${STUB_EXIT:-0}\n", encoding="utf-8")
    (bin_dir / "swift").chmod(0o755)
    (repo / "tools").mkdir(exist_ok=True)
    (repo / "tools/panel_tests.py").write_text(
        "import sys\nprint('only', sys.argv[1:])\n", encoding="utf-8")
    return repo, scratch, {"PATH": f"{bin_dir}:{os.environ['PATH']}"}


def _panel(repo, scratch, env, *words, **more):
    return _gate(repo, scratch, "run", "swift-targeted", "1", "--", *words,
                 extra_env={**env, **more})


def test_swift_targeted_runs_the_named_classes_in_the_queue_and_green_is_free(panel_targeted):
    repo, scratch, env = panel_targeted
    for _ in range(4):
        done = _panel(repo, scratch, env, "InboxTests")
        assert done.returncode == 0, done.stdout + done.stderr
    assert "only ['--only', 'InboxTests']" in done.stdout
    assert "tools/suite_lock.py --label swift-targeted -- sh -c swift build" in _argv_line(
        scratch, "gate-swift-targeted-d1-a0.log")


@pytest.mark.parametrize("words", [(), ("InboxTest",), ("InboxTests; rm x",), ("--all",)])
def test_swift_targeted_refuses_what_is_no_test_class_without_an_attempt(panel_targeted, words):
    repo, scratch, env = panel_targeted
    done = _panel(repo, scratch, env, *words)
    assert done.returncode == 2 and "not an attempt" in done.stderr, done.stdout + done.stderr
    assert not (scratch / "ship-attempts.json").exists()


def test_swift_targeted_never_stands_in_for_the_whole_panel_suite(panel_targeted):
    repo, scratch, env = panel_targeted
    assert _panel(repo, scratch, env, "InboxTests").returncode == 0
    done = _gate(repo, scratch, "reuse", "swift", extra_env=env)
    assert done.returncode == 1 and _first(done) == "RERUN no run recorded"


# --- phone tests before any checker ------------------------------------------

def _phone_rows(scratch: Path, *rows: dict) -> None:
    with open(scratch / "ship-attempts.json", "w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps({"gate": "phone", "attempt": 0, "dispatch": 1, **row}) + "\n")


_PHONE_RED = {"exit": 65, "failing_ids": ["testA()"], "all_failing_ids": ["testA()"]}
_PHONE_GREEN = {"exit": 0, "failing_ids": []}


def _ran(repo, scratch):
    done = _gate(repo, scratch, "phone", "--ran")
    return done.returncode, done.stdout.splitlines()[0]


def test_phone_ran_skips_a_delta_with_no_ios_path(run):
    repo, scratch = run
    code, line = _ran(repo, scratch)
    assert code == 0 and line.startswith("PHONE: skip")


@pytest.mark.parametrize("rows, verdict", [
    ([], (1, "PHONE: not run")),
    ([{"gate": "phone-targeted", **_PHONE_GREEN}], (0, "PHONE: ran")),
    ([_PHONE_GREEN, {"gate": "phone-targeted", **_PHONE_RED}], (1, "PHONE: red")),
    ([_PHONE_GREEN], (0, "PHONE: ran")),
    ([_PHONE_GREEN, _PHONE_RED], (1, "PHONE: red")),
    ([_PHONE_RED, {**_PHONE_GREEN, "dispatch": 2}], (0, "PHONE: ran")),
    ([{"exit": 65, "failing_ids": []}], (1, "PHONE: red")),
], ids=["no-run", "targeted-only", "targeted-red", "green", "newest-red", "newest-green", "red-unread"])
def test_phone_ran_reads_the_newest_phone_row(run, rows, verdict):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text("ios/BobPhone/X.swift\n", encoding="utf-8")
    if rows:
        _phone_rows(scratch, *rows)
    assert _ran(repo, scratch) == verdict


@pytest.mark.parametrize("listed", ["pre-existing.txt", "in-flight.txt"])
def test_phone_ran_accepts_a_red_only_on_excluded_ids(run, listed):
    repo, scratch = run
    (scratch / "ship-delta-paths.txt").write_text("ios/BobPhone/X.swift\n", encoding="utf-8")
    _phone_rows(scratch, {"exit": 65, "failing_ids": [], "all_failing_ids": ["testA()", "testB()"]})
    (scratch / listed).write_text("testA()\n", encoding="utf-8")
    assert _ran(repo, scratch) == (1, "PHONE: red")
    (scratch / listed).write_text("testA()\ntestB()\n", encoding="utf-8")
    assert _ran(repo, scratch) == (0, "PHONE: ran")
