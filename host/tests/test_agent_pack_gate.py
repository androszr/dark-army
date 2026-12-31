"""The pack's generic gate helper — `template/.claude/skills/buildidea/gate.sh`.

The local `gate.sh` (`test_ship_gate.py`) knows pytest and this repo's
layout; the pack's copy must not: the Identity table's command is passed to
it, failing ids are read from whichever runner printed them, the baseline
replay is `SHIP_BASELINE_CMD` with `{id}` substituted, and the lane's reviewer
regexes are arguments. Each subcommand is exercised against a throwaway git
repo with a fake test runner, exactly as an enrolled project would run it.
"""
from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.gate_setup import commit_all, copy_repo

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "host/dark_army_menubar/agent_pack/template/.claude/skills/buildidea/gate.sh"

RUNNER = """#!/bin/bash
# A fake test runner: every id named in `$FAIL_IDS` (space separated) fails.
# It closes with a pytest-style tally: the baseline replay calls an id "ran"
# only on the runner's own summary (`baseline_verdict` in gate.sh).
code=0; passed=0; failed=0
for id in "$@"; do
    case " ${FAIL_IDS:-} " in
        *" $id "*) echo "FAILED $id - assert"; code=1; failed=$((failed+1)) ;;
        *) echo "PASSED $id"; passed=$((passed+1)) ;;
    esac
done
echo "$failed failed, $passed passed in 0.01s"
exit $code
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory):
    repo = tmp_path_factory.mktemp("pack-gate-template")
    (repo / "tests").mkdir(parents=True)
    (repo / "tests/runner.sh").write_text(RUNNER)
    (repo / "tests/runner.sh").chmod(0o755)
    (repo / "tests/thing.test").write_text("test_a\ntest_b\n")
    (repo / "src").mkdir()
    (repo / "src/other.js").write_text("x\n")
    return commit_all(repo)


@pytest.fixture
def run(tmp_path, _template_repo):
    repo = copy_repo(_template_repo, tmp_path / "repo")
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "pre-ship.patch").write_text("")
    (scratch / "pre-ship-staged.patch").write_text("")
    (scratch / "pre-ship-status.txt").write_text("")
    (scratch / "pre-ship-head.txt").write_text(_git(repo, "rev-parse", "HEAD"))

    def _run(*args: str, env: dict | None = None):
        # Never the Mac's own crash reports.
        full = {**os.environ, "SCRATCH": str(scratch),
                "DARK_ARMY_CRASH_DIR": str(scratch / "crashes"),
                "DARK_ARMY_CRASH_WAIT": "0", **(env or {})}
        return subprocess.run(["bash", str(GATE), *args], cwd=repo, env=full,
                              capture_output=True, text=True)

    _run.repo = repo
    _run.scratch = scratch
    return _run


def _rows(scratch: Path) -> list[dict]:
    text = (scratch / "ship-attempts.json").read_text()
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_the_helper_is_executable_and_refuses_without_scratch():
    assert os.access(GATE, os.X_OK)
    env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
    out = subprocess.run(["bash", str(GATE), "digest"], env=env, capture_output=True, text=True)
    assert out.returncode == 2 and "SCRATCH" in out.stderr


def test_dispatch_row_matches_the_briefs_shape(run):
    assert run("dispatch", "1", "initial").returncode == 0
    (row,) = _rows(run.scratch)
    assert row == {"gate": "dispatch", "attempt": None, "failing_ids": [],
                   "delta_digest": "", "exit": None, "dispatch": 1, "reason": "initial"}


def test_run_counts_attempts_and_stops_on_the_same_failure_twice(run):
    cmd = ["--", "tests/runner.sh", "test_a", "test_b"]
    first = run("run", "test_gate-targeted", "1", *cmd, env={"FAIL_IDS": "test_b"})
    assert first.returncode == 1
    second = run("run", "test_gate-targeted", "1", *cmd, env={"FAIL_IDS": "test_b"})
    assert second.returncode == 4 and "SAME FAILURE TWICE" in second.stdout
    third = run("run", "test_gate-targeted", "1", *cmd, env={"FAIL_IDS": "test_a"})
    assert third.returncode == 1
    fourth = run("run", "test_gate-targeted", "1", *cmd)
    assert fourth.returncode == 3 and "BUDGET SPENT" in fourth.stdout
    rows = _rows(run.scratch)
    assert [r["attempt"] for r in rows] == [0, 1, 2]
    assert rows[0]["failing_ids"] == ["test_b"] and rows[2]["failing_ids"] == ["test_a"]
    assert all(r["gate"] == "test_gate-targeted" and r["dispatch"] == 1 for r in rows)


def test_a_full_gate_has_a_budget_of_two(run):
    for _ in range(2):
        run("run", "ios_test_gate-full", "2", "--", "tests/runner.sh", "test_a", env={"FAIL_IDS": "test_a"})
    out = run("run", "ios_test_gate-full", "2", "--", "tests/runner.sh", "test_a")
    assert out.returncode == 3
    assert len(_rows(run.scratch)) == 2


@pytest.mark.parametrize("line,expected", [
    ("FAILED tests/test_x.py::test_a - boom", "tests/test_x.py::test_a"),
    ("Test Case '-[AppTests.LoginTests testEmpty]' failed (0.12 seconds).", "-[AppTests.LoginTests testEmpty]"),
    ("  ✕ renders the header (12 ms)", "renders the header"),
    (" FAIL  src/app.test.ts > App > mounts", "src/app.test.ts > App > mounts"),
])
def test_failing_ids_are_read_from_any_runner(run, line, expected):
    printer = run.repo / "tests/print.sh"
    printer.write_text(f"#!/bin/bash\necho \"{line}\"\nexit 1\n")
    printer.chmod(0o755)
    out = run("run", "test_gate-targeted", "3", "--", "tests/print.sh")
    assert out.returncode == 1
    assert _rows(run.scratch)[-1]["failing_ids"] == [expected]


def test_a_non_test_gate_records_its_first_error_line(run):
    linter = run.repo / "lint.sh"
    linter.write_text("#!/bin/bash\necho 'checking'\necho 'src/other.js:1:1 error no-undef'\nexit 1\n")
    linter.chmod(0o755)
    out = run("run", "lint_gate", "1", "--", "./lint.sh")
    assert out.returncode == 1
    assert _rows(run.scratch)[-1]["failing_ids"] == ["src/other.js:1:1 error no-undef"]


def test_delta_is_the_tree_minus_the_baseline(run):
    (run.scratch / "pre-ship-status.txt").write_text(" M src/other.js\n")
    (run.repo / "src/other.js").write_text("x\ny\n")
    (run.scratch / "pre-ship.patch").write_text(_git(run.repo, "diff", "HEAD"))
    (run.repo / "src/new.js").write_text("a\nb\nc\n")
    (run.repo / "tests/thing.test").write_text("test_a\ntest_b\ntest_c\n")
    assert run("delta").returncode == 0
    paths = (run.scratch / "ship-delta-paths.txt").read_text().split()
    assert paths == ["src/new.js", "tests/thing.test"]
    patch = (run.scratch / "ship-delta.patch").read_text()
    assert "+test_c" in patch and "+a\n+b\n+c\n" in patch and "+y" not in patch
    # A baseline-dirty file edited again since is the run's, toward reviewing.
    (run.repo / "src/other.js").write_text("x\ny\nz\n")
    run("delta")
    assert "src/other.js" in (run.scratch / "ship-delta-paths.txt").read_text().split()


def test_classify_names_the_three_classes(run):
    # test_b is red at the baseline too; test_a's file is another run's edit;
    # test_x lives in a file this run's delta touched.
    (run.scratch / "pre-ship-status.txt").write_text("")
    (run.repo / "tests/thing.test").write_text("test_a\ntest_b\nedited\n")  # dirty now, clean at baseline
    (run.repo / "tests/mine.test").write_text("test_x\n")
    (run.scratch / "ship-delta-paths.txt").write_text("tests/mine.test\n")
    (run.scratch / "ship-delta.patch").write_text("")
    env = {"SHIP_BASELINE_CMD": "FAIL_IDS=tests/thing.test::test_b tests/runner.sh {id}"}
    out = run("classify", "tests/thing.test::test_a", "tests/thing.test::test_b",
              "tests/mine.test::test_x", env=env)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.splitlines()
    assert any(l.startswith("YOURS tests/mine.test::test_x (the delta touches tests/mine.test)") for l in lines)
    assert any(l.startswith("PRE-EXISTING tests/thing.test::test_b") for l in lines)
    assert any(l.startswith("IN-FLIGHT tests/thing.test::test_a") for l in lines)
    assert (run.scratch / "pre-existing.txt").read_text().split() == ["tests/thing.test::test_b"]
    assert (run.scratch / "in-flight.txt").read_text().split() == ["tests/thing.test::test_a"]
    # The worktree is a second tree: the checkout itself is untouched.
    assert _git(run.repo, "status", "--porcelain").rstrip().splitlines() == [
        " M tests/thing.test", "?? tests/mine.test"]
    assert run("baseline", "--remove").stdout.strip() == "baseline worktree removed"
    # A classed id never lands in a later ledger row.
    out = run("run", "test_gate-full", "1", "--", "tests/runner.sh", "tests/thing.test::test_b",
              env={"FAIL_IDS": "tests/thing.test::test_b"})
    assert out.returncode == 1 and _rows(run.scratch)[-1]["failing_ids"] == []


def test_no_baseline_command_means_yours(run):
    (run.scratch / "ship-delta-paths.txt").write_text("")
    (run.scratch / "ship-delta.patch").write_text("")
    out = run("classify", "tests/thing.test::test_b")
    assert out.stdout.startswith("YOURS tests/thing.test::test_b (SHIP_BASELINE_CMD is not set")


@pytest.mark.parametrize("red_at_baseline,baseline_cmd,prefix", [
    (True, "FAIL_IDS={id} tests/runner.sh {id}", "PRE-EXISTING tests/thing.test::test_b"),
    (False, "tests/runner.sh {id}",
     "YOURS tests/thing.test::test_b (the delta touches docs/) — green at baseline"),
    (False, None, "YOURS tests/thing.test::test_b (the delta touches docs/)"),
])
def test_classify_a_tree_owned_id_replays_at_baseline(run, red_at_baseline, baseline_cmd, prefix):
    # The delta touches only a tree the test greps, never the test's own file:
    # that owns the id only after the baseline replay.
    (run.scratch / "ship-delta-paths.txt").write_text("docs/a.md\n")
    (run.scratch / "ship-delta.patch").write_text("")
    env = {"SHIP_SOURCE_TREES": r"tests/thing\.test=docs/"}
    if baseline_cmd:
        env["SHIP_BASELINE_CMD"] = baseline_cmd
    out = run("classify", "tests/thing.test::test_b", env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith(prefix), out.stdout
    if baseline_cmd is None:
        assert "SHIP_BASELINE_CMD is not set" in out.stdout
    pre = run.scratch / "pre-existing.txt"
    assert (pre.exists() and pre.read_text().split() == ["tests/thing.test::test_b"]) == red_at_baseline
    run("baseline", "--remove")


@pytest.mark.parametrize("lines,path,regexes,lane", [
    (3, "src/new.js", ["ios/.*Keychain"], "fast"),
    (3, "src/Auth/Keychain.swift", ["ios/.*Keychain", "src/Auth/"], "full"),
    (200, "src/new.js", [], "full"),
])
def test_lane_reads_lines_and_the_reviewer_regexes(run, lines, path, regexes, lane):
    target = run.repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("".join(f"l{i}\n" for i in range(lines)))
    out = run("lane", *regexes)
    assert out.returncode == 0, out.stderr
    assert out.stdout.splitlines()[0] == f"LANE: {lane}"
    assert f"lines: {lines} (fast at or under 150)" in out.stdout


def test_the_generic_implement_reads_the_plan_where_it_lives():
    template = ROOT / "host/dark_army_menubar/agent_pack/template"
    text = " ".join((template / ".claude/skills/buildidea/references/implement.md")
                    .read_text().split())
    assert "never copied into" in text and "plans/" in text
    assert "test_docs_current" not in text


def test_the_generic_briefs_route_every_gate_through_the_helper():
    template = ROOT / "host/dark_army_menubar/agent_pack/template"
    implementer = (template / ".claude/agents/{{P}}-implementer.md").read_text()
    verifier = (template / ".claude/agents/{{P}}-verifier.md").read_text()
    implement = (template / ".claude/skills/buildidea/references/implement.md").read_text()
    adapter = (template / ".claude/skills/buildidea/SKILL.md").read_text()
    settings = (template / ".claude/settings.json").read_text()
    for text in (implementer, verifier):
        assert "gate.sh classify" in text
        assert "PRE-EXISTING" in text and "IN-FLIGHT" in text and "YOURS" in text
        assert "SHIP_BASELINE_CMD" in text
    assert "gate.sh run" in implementer
    assert "gate.sh simulator" in verifier
    assert "Never write a ledger row by hand" in implementer
    assert 'IN-FLIGHT: <ids or "none">' in implementer
    assert "printf" not in implementer
    assert "not counted" in implementer
    assert "A `YOURS` id is a FAIL" in verifier
    assert "### Phase 6.6: the lane" in implement
    assert "gate.sh lane" in implement and "LANE: fast" in implement
    assert "skip Phase 6.7 and 6.8" in implement
    assert "gate.sh dispatch <n>" in implement
    assert "printf" not in implement and "grep -qE" not in implement
    assert "gate.sh" in adapter
    assert '"Bash(bash .claude/skills/buildidea/gate.sh:*)"' not in settings
    for sub in ("chrome", "simulator-pick", "gitnexus"):
        assert f'"Bash(bash .claude/skills/buildidea/gate.sh {sub}:*)"' in settings


# --- a failed run red only on PRE-EXISTING ids is not counted ----------------------

def _classed(run, *ids):
    (run.scratch / "pre-existing.txt").write_text("".join(i + "\n" for i in ids))


def _full_run(run, fail, gate="test_gate-full", dispatch="1"):
    return run("run", gate, dispatch, "--", "tests/runner.sh", "test_a", "test_b", env={"FAIL_IDS": fail})


def test_a_run_red_only_on_pre_existing_ids_is_not_counted(run):
    _classed(run, "test_b")
    for _ in range(2):
        out = _full_run(run, "test_b")
        assert out.returncode == 1 and "PRE-EXISTING ONLY" in out.stdout
    assert run("run", "test_gate-full", "1", "--", "tests/runner.sh", "test_a").returncode == 0
    assert run("run", "test_gate-full", "1", "--", "tests/runner.sh", "test_a").returncode == 0
    assert run("run", "test_gate-full", "1", "--", "tests/runner.sh", "test_a").returncode == 3


def test_a_pre_existing_only_run_never_trips_the_same_failure_stop(run):
    _classed(run, "test_b")
    assert _full_run(run, "test_b").returncode == 1
    assert _full_run(run, "test_b").returncode == 1
    rows = _rows(run.scratch)
    assert [r["failing_ids"] for r in rows] == [[], []], "no made-up error line"
    assert rows[0]["all_failing_ids"] == ["test_b"]


def test_a_mixed_red_still_counts_and_stops(run):
    _classed(run, "test_b")
    assert _full_run(run, "test_a test_b").returncode == 1
    out = _full_run(run, "test_a test_b")
    assert out.returncode == 4 and "SAME FAILURE TWICE" in out.stdout


def test_free_runs_are_capped_at_two(run):
    _classed(run, "test_b")
    _full_run(run, "test_b")
    _full_run(run, "test_b")
    third = _full_run(run, "test_b")
    assert third.returncode == 1 and "this run is counted" in third.stdout
    assert _full_run(run, "test_b").returncode == 1
    assert _full_run(run, "test_b").returncode == 3


def test_a_failure_with_no_parsed_id_still_records_its_error_line(run):
    boom = run.repo / "boom.sh"
    boom.write_text("#!/bin/bash\necho 'something error here'\nexit 1\n")
    boom.chmod(0o755)
    assert run("run", "build_gate", "1", "--", "./boom.sh").returncode == 1
    assert _rows(run.scratch)[-1]["failing_ids"] == ["something error here"]


# --- dead worktree registrations ---------------------------------------------------

BASELINE_ENV = {"SHIP_BASELINE_CMD": "tests/runner.sh {id}"}


def _porcelain(repo: Path) -> str:
    return _git(repo, "worktree", "list", "--porcelain")


def _detached(repo: Path, where: Path) -> Path:
    _git(repo, "worktree", "add", "--detach", str(where), "HEAD")
    return where


def test_baseline_remove_forgets_a_registration_whose_folder_is_gone(run):
    import shutil
    assert run("baseline", "tests/thing.test::test_a", env=BASELINE_ENV).returncode == 0
    base = run.scratch / "baseline"
    assert str(base.resolve()) in _porcelain(run.repo)
    shutil.rmtree(base)
    assert "prunable" in _porcelain(run.repo)
    out = run("baseline", "--remove")
    assert out.stdout.strip() == "baseline worktree removed"
    assert str(base.resolve()) not in _porcelain(run.repo)


def test_snapshot_forgets_dead_registrations_and_keeps_a_present_tree(run):
    import shutil
    dead = _detached(run.repo, run.scratch.parent / "dead")
    live = _detached(run.repo, run.scratch.parent / "live")
    shutil.rmtree(dead)
    out = run("snapshot")
    assert out.returncode == 0 and out.stderr == ""
    listed = _porcelain(run.repo)
    assert str(dead.resolve()) not in listed
    assert str(live.resolve()) in listed and live.is_dir()


def test_baseline_remove_still_removes_a_dirty_baseline(run):
    assert run("baseline", "tests/thing.test::test_a", env=BASELINE_ENV).returncode == 0
    (run.scratch / "baseline" / "scribble.txt").write_text("dirty\n")
    out = run("baseline", "--remove")
    assert out.stdout.strip() == "baseline worktree removed"
    assert not (run.scratch / "baseline").exists()


def test_snapshot_refuses_the_prune_when_git_would_forget_a_present_folder(run):
    import shutil
    hollow = _detached(run.repo, run.scratch.parent / "hollow")
    (hollow / ".git").unlink()
    dead = _detached(run.repo, run.scratch.parent / "dead")
    shutil.rmtree(dead)
    out = run("snapshot")
    assert out.returncode == 0
    assert "not pruning" in out.stderr and str(hollow.resolve()) in out.stderr
    assert hollow.is_dir()
    assert str(dead.resolve()) in _porcelain(run.repo)


# --- the GitNexus route: a card worktree borrows the main checkout's index ---

LOCAL_GATE = ROOT / ".claude/skills/buildidea/gate.sh"
_ROUTE_OPEN = "# --- gitnexus route (shared with the pack's gate.sh"
_ROUTE_CLOSE = "# --- end gitnexus route ---"


@pytest.fixture
def gx(run, tmp_path):
    repo = run.repo
    runner = repo / ".gitnexus/run.cjs"
    runner.parent.mkdir()
    runner.write_text("")
    meta = repo / ".gitnexus/meta.json"
    meta.write_text(json.dumps({"lastCommit": "0123456789abcdef0123"}))
    (repo / ".gitignore").write_text(".gitnexus/\n")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".gitignore")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "ignore")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "--detach", str(wt))
    marker = tmp_path / "node.out"
    node = tmp_path / "fakenode"
    node.write_text(f'#!/bin/sh\necho "$@" >> "{marker}"\n')
    node.chmod(0o755)

    def _gx(cwd: Path, *args: str, scratch: bool = True):
        env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
        env["SHIP_NODE"] = str(node)
        if scratch:
            env["SCRATCH"] = str(run.scratch)
        return subprocess.run(["bash", str(GATE), "gitnexus", *args], cwd=cwd, env=env,
                              capture_output=True, text=True)

    _gx.main, _gx.wt, _gx.marker, _gx.meta = repo, wt, marker, meta
    _gx.meta_bytes = meta.read_bytes()
    return _gx


def test_gitnexus_worktree_borrows_the_main_runner(gx):
    done = gx(gx.wt, "context", "Foo", "--repo", ".")
    assert done.returncode == 0, done.stderr
    assert gx.marker.read_text().split() == [str(gx.main / ".gitnexus/run.cjs"), "context",
                                             "Foo", "--repo", str(gx.main)]
    lines = [ln for ln in done.stderr.splitlines() if "using the main checkout's index" in ln]
    assert len(lines) == 1 and "0123456789ab" in lines[0]


def test_gitnexus_needs_no_scratch(gx):
    done = gx(gx.wt, "context", "Foo", "--repo", ".", scratch=False)
    assert done.returncode == 0, done.stderr
    assert gx.marker.exists()


def test_gitnexus_list_passes_no_repo(gx):
    assert gx(gx.wt, "list").returncode == 0
    assert gx.marker.read_text().split() == [str(gx.main / ".gitnexus/run.cjs"), "list"]


@pytest.mark.parametrize("args", [("analyze",), ("cypher", "MATCH (n) RETURN n"), ()])
def test_gitnexus_refuses_a_write_from_a_worktree(gx, args):
    done = gx(gx.wt, *args)
    assert done.returncode == 2 and "refused" in done.stderr
    assert not gx.marker.exists()


def test_gitnexus_in_main_passes_through(gx):
    done = gx(gx.main, "context", "Foo", "--repo", ".")
    assert done.returncode == 0, done.stderr
    assert gx.marker.read_text().split() == [str(gx.main / ".gitnexus/run.cjs"), "context",
                                             "Foo", "--repo", "."]


def test_gitnexus_with_no_runner_anywhere_exits_2(gx):
    (gx.main / ".gitnexus/run.cjs").unlink()
    done = gx(gx.wt, "status")
    assert done.returncode == 2 and "npx gitnexus analyze" in done.stderr


def test_gitnexus_leaves_both_folders_untouched(gx):
    gx(gx.wt, "context", "Foo", "--repo", ".")
    gx(gx.wt, "analyze")
    gx(gx.wt, "list")
    assert _git(gx.wt, "status", "--porcelain", "--untracked-files=all") == ""
    assert gx.meta.read_bytes() == gx.meta_bytes


def _route(path: Path) -> str:
    text = path.read_text()
    start = text.index(_ROUTE_OPEN)
    return text[start:text.index(_ROUTE_CLOSE, start) + len(_ROUTE_CLOSE)]


def test_gitnexus_block_matches_the_local_helper():
    assert _route(GATE) == _route(LOCAL_GATE)


_READER_OPEN = "# --- failure reader (shared with the pack's gate.sh;"
_READER_CLOSE = "# --- end failure reader ---"


def _reader(path: Path) -> str:
    text = path.read_text()
    start = text.index(_READER_OPEN)
    return text[start:text.index(_READER_CLOSE, start) + len(_READER_CLOSE)]


def test_failure_reader_matches_the_local_helper():
    assert _reader(GATE) == _reader(LOCAL_GATE)


# --- the keychain check (`gate.sh chrome`, exit 5) ---------------------------

_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
_MOCK = "--use-mock-keychain"
_BASIC = "--password-store=basic"
_PACK = ROOT / "host/dark_army_menubar/agent_pack"


def _launcher(*flags: str) -> str:
    args = ", ".join(f"'{f}'" for f in ("--headless=new", *flags))
    return f"const exe = '{_CHROME}';\nspawn(exe, [{args}]);\n"


def _write(repo: Path, name: str, text: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_run_refuses_an_unflagged_launcher_and_spends_nothing(run):
    _write(run.repo, "tests/lib/chrome.mjs", _launcher())
    out = run("run", "pytest", "1", "--", "touch", "ran.marker")
    assert out.returncode == 5, out.stdout + out.stderr
    assert "CHROME KEYCHAIN: tests/lib/chrome.mjs:2 " in out.stdout
    assert "in scope for any run" in out.stdout
    assert not (run.repo / "ran.marker").exists()
    assert not (run.scratch / "ship-attempts.json").exists()
    _write(run.repo, "tests/lib/chrome.mjs", _launcher(_MOCK, _BASIC))
    done = run("run", "pytest", "1", "--", "touch", "ran.marker")
    assert done.returncode == 0, done.stdout + done.stderr
    assert (run.repo / "ran.marker").exists()


@pytest.mark.parametrize("flag", [_MOCK, _BASIC])
def test_one_flag_alone_is_a_finding(run, flag):
    _write(run.repo, "tests/lib/chrome.mjs", _launcher(flag))
    out = run("chrome")
    assert out.returncode == 1 and "tests/lib/chrome.mjs:2" in out.stdout


def test_untracked_is_found_and_ignored_is_not(run):
    _write(run.repo, ".gitignore", "ignored/\n")
    _write(run.repo, "ignored/chrome.mjs", _launcher())
    _write(run.repo, "node_modules/x/chrome.js", _launcher())
    assert run("chrome").returncode == 0
    _write(run.repo, "new/chrome.mjs", _launcher())
    out = run("chrome")
    assert out.returncode == 1 and "new/chrome.mjs:2" in out.stdout
    assert "ignored/" not in out.stdout and "node_modules" not in out.stdout


def test_a_path_is_read_from_the_callers_folder(run):
    _write(run.repo, "web/chrome.mjs", _launcher())
    _write(run.repo, "other/chrome.mjs", _launcher())
    for args, count in ((["chrome.mjs"], 1), ([], 2)):
        out = subprocess.run(["bash", str(GATE), "chrome", *args],
                             cwd=run.repo / "web", capture_output=True, text=True)
        assert out.returncode == 1, out.stdout + out.stderr
        assert "CHROME KEYCHAIN: web/chrome.mjs:2 " in out.stdout
        assert out.stdout.count("CHROME KEYCHAIN:") == count


def test_playwright_defaults_pass_and_dropping_them_does_not(run):
    body = ("import { chromium } from 'playwright';\n"
            "await chromium.launch({ args: ['--user-data-dir=/x'] });\n")
    _write(run.repo, "e2e.mjs", body)
    assert run("chrome").returncode == 0
    _write(run.repo, "e2e.mjs",
           body + "await chromium.launch({ ignoreDefaultArgs: true });\n")
    out = run("chrome")
    assert out.returncode == 1 and "e2e.mjs:3" in out.stdout


@pytest.mark.parametrize("name, text", [
    ("real.py", "# real-keychain: reads the saved password under test\n"
                f"exe = '{_CHROME}'\nargs = ['--headless']\n"),
    ("fox.sh", "firefox --headless https://example.com\n"),
    ("cookies.py", "BROWSER = 'chrome'  # for cookies\n"),
])
def test_launches_that_are_left_alone(run, name, text):
    _write(run.repo, name, text)
    out = run("chrome")
    assert out.returncode == 0, out.stdout


def test_a_marker_without_a_reason_is_still_a_finding(run):
    _write(run.repo, "real.py", "# real-keychain:\nargs = ['chrome', '--headless']\n")
    assert run("chrome").returncode == 1


_BOXED = f"sandbox-exec -f p.sb '{_CHROME}' about:blank\n"


@pytest.mark.parametrize("head, body, found", [
    ("", _BOXED, True),
    ("# it goes through boxed_browser.py\n", _BOXED, False),
    ("# boxed-browser: a stand-in, never a real browser\n", _BOXED, False),
    ("", "sandbox-exec -f p.sb godot --headless\n", False),
], ids=["box-and-browser", "asks-first", "reasoned-mark", "not-a-browser"])
def test_chrome_in_a_box_is_found(run, head, body, found):
    _write(run.repo, "box.sh", head + body)
    out = run("chrome")
    assert out.returncode == (1 if found else 0), out.stdout
    if found:
        assert "CHROME BOX: box.sh:1 " in out.stdout
        assert "CHROME KEYCHAIN:" not in out.stdout
    elif "boxed-browser:" in head:
        _write(run.repo, "box.sh", "# boxed-browser:\n" + _BOXED)
        assert "CHROME BOX: box.sh:2 " in run("chrome").stdout


def test_chrome_needs_no_scratch_and_fails_open_outside_git(run, tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
    _write(run.repo, "c.mjs", _launcher())
    out = subprocess.run(["bash", str(GATE), "chrome"], cwd=run.repo, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 1 and "c.mjs:2" in out.stdout
    plain = tmp_path / "plain"
    plain.mkdir()
    _write(plain, "c.mjs", _launcher())
    env["GIT_CEILING_DIRECTORIES"] = str(tmp_path)
    out = subprocess.run(["bash", str(GATE), "chrome"], cwd=plain, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == ""


def test_nothing_the_pack_or_the_tools_ship_starts_chrome_without_the_flags():
    env = {k: v for k, v in os.environ.items() if k != "SCRATCH"}
    out = subprocess.run(
        ["bash", str(GATE), "chrome", "host/dark_army_daemon",
         "host/dark_army_menubar/agent_pack", "tools"],
        cwd=ROOT, env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr


def test_the_sweep_catches_the_measuring_script_without_its_flags(run):
    source = (_PACK / "template/.claude/skills/taste/taste_measure.py").read_text()
    line = '             "--use-mock-keychain", "--password-store=basic",\n'
    assert line in source
    _write(run.repo, "taste_measure.py", source.replace(line, ""))
    out = run("chrome")
    assert out.returncode == 1 and "taste_measure.py:" in out.stdout


def test_the_marker_search_stays_quick_on_a_huge_file(run):
    """One line full of `//` and a long run of blank lines: a marker regex that
    rescans from every opener takes minutes here."""
    urls = "// http://a.example/b " * 22000
    _write(run.repo, "big.js", urls + "real-keychain: */\n" + "\n" * 200000
           + "spawn('chrome', ['--headless']);\n")
    _write(run.repo, "blank.js", "\n" * 200000)
    assert (run.repo / "big.js").stat().st_size < 1 << 20
    out = subprocess.run(["bash", str(GATE), "chrome"], cwd=run.repo,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 1 and "big.js:200002 " in out.stdout, out.stdout


def test_a_project_file_shadowing_the_stdlib_does_not_refuse(run):
    _write(run.repo, "selectors.py", "raise ImportError(1)\n")
    out = run("run", "pytest", "1", "--", "true")
    assert out.returncode == 0, out.stdout + out.stderr
    _write(run.repo, "c.mjs", _launcher())
    found = run("chrome")
    assert found.returncode == 1 and "CHROME KEYCHAIN: c.mjs:2 " in found.stdout


# --- a run the simulator's own home screen spoiled ----------------------------


def _ips(folder: Path, proc: str, bundle: str, udid: str) -> None:
    folder.mkdir(exist_ok=True)
    (folder / f"{proc}-2026-12-22-083000.ips").write_text(
        json.dumps({"app_name": proc}) + "\n" + json.dumps({
            "procName": proc, "bundleInfo": {"CFBundleIdentifier": bundle},
            "coalitionName": f"com.apple.CoreSimulator.SimDevice.{udid}"}))


@pytest.fixture
def sim_run(run, tmp_path):
    """A red command naming iPhone 16, leaving the reports of `reports`."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    devices = tmp_path / "devices.json"
    devices.write_text(json.dumps({"devices": {
        "com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
            {"name": "iPhone 16", "udid": "UDID-16", "state": "Booted"},
            {"name": "iPhone 17", "udid": "UDID-17", "state": "Booted"}]}}))
    (stubs / "xcrun").write_text(f"#!/bin/sh\ncat '{devices}'\n")
    (stubs / "xcrun").chmod(0o755)
    reports = tmp_path / "reports"
    reports.mkdir()
    env = {"PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
           "DARK_ARMY_SIMULATOR_LOCK_DIR": str(tmp_path / "sim-locks")}

    def _go(said: str = "", code: int = 1):
        script = (': xcodebuild test -destination "platform=iOS Simulator,name=iPhone 16"\n'
                  f'mkdir -p "$DARK_ARMY_CRASH_DIR"; cp {reports}/*.ips "$DARK_ARMY_CRASH_DIR"/ 2>/dev/null\n'
                  f'echo "{said}"; exit {code}')
        return run("run", "ios_test_gate", "1", "--", "bash", "-c", script, env=env)

    return _go, reports, run.scratch


def test_a_simulator_crash_is_not_an_attempt_the_first_time(sim_run):
    go, reports, scratch = sim_run
    _ips(reports, "SpringBoard", "com.apple.springboard", "UDID-16")
    done = go()
    assert done.returncode == 75, done.stdout + done.stderr
    assert "SIMULATOR CRASHED: Apple's home screen on iPhone 16 crashed" in done.stdout
    assert not (scratch / "ship-attempts.json").exists()
    assert go().returncode == 1 and len(_rows(scratch)) == 1


@pytest.mark.parametrize("beside", ["our-app", "another-device", "unreadable"])
def test_a_simulator_crash_beside_anything_else_is_counted(sim_run, beside):
    go, reports, scratch = sim_run
    udid = "UDID-17" if beside == "another-device" else "UDID-16"
    _ips(reports, "SpringBoard", "com.apple.springboard", udid)
    if beside == "our-app":
        _ips(reports, "MyApp", "com.example.app", "UDID-16")
    elif beside == "unreadable":
        (reports / "MyApp-2026-12-22-083001.ips").write_text("{")
    done = go()
    assert done.returncode == 1, done.stdout + done.stderr
    assert len(_rows(scratch)) == 1


def test_a_simulator_crash_leaves_a_green_run_green(sim_run):
    go, reports, scratch = sim_run
    _ips(reports, "SpringBoard", "com.apple.springboard", "UDID-16")
    done = go(code=0)
    assert done.returncode == 0 and "SIMULATOR CRASHED" not in done.stdout, done.stdout
    assert "CRASH REPORT: SpringBoard" in done.stdout


def test_a_simulator_crash_is_asked_of_the_retried_iphone(sim_run):
    go, reports, scratch = sim_run
    _ips(reports, "SpringBoard", "com.apple.springboard", "UDID-17")
    done = go(said="suite lock: trying once more on iPhone 17 instead of iPhone 16")
    assert done.returncode == 75, done.stdout + done.stderr


def test_a_simulator_crash_from_before_this_runs_turn_is_not_its_own(run, sim_run):
    """The report lands while another run still holds the iPhone."""
    go, reports, scratch = sim_run
    locks = reports.parent / "sim-locks"
    locks.mkdir()
    held = open(locks / "simulator-iphone-16.lock", "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    log = scratch / "gate-ios_test_gate-d1-a0.log"
    with ThreadPoolExecutor(1) as pool:
        try:
            waiting = pool.submit(go)
            deadline = time.time() + 30
            while not (log.exists() and "waiting for another run" in log.read_text()):
                assert time.time() < deadline, "the run never waited for the iPhone"
                time.sleep(0.05)
            _ips(scratch / "crashes", "SpringBoard", "com.apple.springboard", "UDID-16")
            time.sleep(1.1)
        finally:
            held.close()
        done = waiting.result()
    assert done.returncode == 1, done.stdout + done.stderr
    assert "SIMULATOR CRASHED" not in done.stdout and "CRASH REPORT" not in done.stdout


def _poster_twice(folder: Path, udid: str = "UDID-16") -> None:
    folder.mkdir(exist_ok=True)
    for stem in ("a", "b"):
        (folder / f"PosterBoard-{stem}.ips").write_text(
            json.dumps({"app_name": "PosterBoard"}) + "\n" + json.dumps({
                "procName": "PosterBoard",
                "procPath": "/x/PosterBoard.app/PosterBoard",
                "bundleInfo": {"CFBundleIdentifier": "com.apple.PosterBoard"},
                "coalitionName": f"com.apple.CoreSimulator.SimDevice.{udid}"}))


def test_a_looping_run_is_not_an_attempt_and_the_second_is_counted(sim_run):
    go, reports, scratch = sim_run
    _poster_twice(reports)
    done = go()
    assert done.returncode == 75, done.stdout + done.stderr
    assert "SIMULATOR LOOPING: Apple's PosterBoard on iPhone 16" in done.stdout
    assert not (scratch / "ship-attempts.json").exists()
    done = go()
    assert done.returncode == 70, done.stdout + done.stderr
    assert [r["exit"] for r in _rows(scratch)] == [70]


def test_a_looping_run_beside_our_own_crash_is_counted_at_once(sim_run):
    go, reports, scratch = sim_run
    _poster_twice(reports)
    _ips(reports, "BobPhone", "com.robertandrosz.bobphone", "UDID-16")
    done = go()
    assert done.returncode == 70, done.stdout + done.stderr
    assert len(_rows(scratch)) == 1
