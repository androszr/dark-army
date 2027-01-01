"""`promises.py` runs a plan's promises for a build. A doubt is never a pass."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
PROMISES = REPO / ".claude/skills/buildidea/promises.py"
LINES = json.loads(
    (Path(__file__).parent / "fixtures/promises/criteria.json").read_text())

# The gate helper a checkout answers through, reduced to the verbs asked.
GATE = """#!/bin/bash
# stands in for gate.sh; `cmd_reuse` marks it as Dark Army's own
case "$1" in
    digest) { git status --porcelain; git diff; } | shasum | cut -c1-16 ;;
    reuse) [ -f "fake/reuse-$2" ] && { echo "REUSE fake/log"; exit 0; }
           echo "RERUN no run recorded"; exit 1 ;;
    touched) echo "TOUCHED: full" ;;
    classify) shift; for id; do echo "${id##*::} $id (fake)"; done ;;
    venv) echo "$PWD/host/.venv" ;;
esac
"""


def checkout(tmp_path):
    root = tmp_path / "checkout"
    files = {
        "README.md": "hello\n",
        ".gitignore": "fake/\nhost/.venv/\n__pycache__/\n.dark-army/\n",
        ".dark-army/key": "MADE-UP\n",
        "tools/suite_lock.py": "",
        "tests_first.py": "",
        "promises.py": "",
        "proof.py": "",
        "tools/ci_rerun_dropped.py": "",
        "tools/full_run.py": "",
        "tools/landing_check.py": "",
        "say.test.js": "",
        "marker.py": "import os; print(os.path.basename(os.environ['PROMISES_INSIDE']))\n",
        "tools/skill_lint.py": "",
        "tools/ship_efficiency.py": "",
        "tools/panel_tests.py": "",
        "panel/keep": "",
        "scripts/deploy/run.py": "",
        "publish.sh": "echo published >> README.md\n",
        "host/.venv/bin/ruff": "#!/bin/sh\nexit 0\n",
        # a grandchild in its own session, holding the pipe after the timeout
        "orphan.py": "import subprocess, sys, time\n"
                     "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(25)'],\n"
                     "                 start_new_session=True)\n"
                     "time.sleep(60)\n",
        ".claude/skills/buildidea/gate.sh": GATE,
        "say.py": "import sys\n"
                  "a = sys.argv[1:]\n"
                  "code = int(a.pop(1)) if a[:1] == ['--exit'] and a.pop(0) else 0\n"
                  "print(*a)\nsys.exit(code)\n",
        "sleep.py": "import time\ntime.sleep(60)\n",
        "die.py": "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n",
        "move.py": "open('README.md', 'a').write('moved')\n",
        "deploy_site.py": "open('README.md', 'a').write('deployed')\n",
        "host/.venv/bin/pytest": "#!/bin/sh\n"
                                 "echo \"FAILED $2 - boom\"; echo 1 failed in 0.10s; exit 1\n",
        "host/tests/test_a.py": "",
        "fake/keep": "",
    }
    for name, body in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    for name in ("pytest", "ruff"):
        (root / "host/.venv/bin" / name).chmod(0o755)
    (root / "link").symlink_to(".dark-army")
    for argv in (["init", "-q", "-b", "main"], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit",
                  "-qm", "one"]):
        subprocess.run(["git", *argv], cwd=root, check=True)
    return root


def program(root, *argv):
    """The script as a build starts it."""
    return subprocess.run([sys.executable, str(PROMISES), *argv], cwd=root,
                          capture_output=True, text=True, timeout=120)


def promises(root, *argv, timeout="60"):
    """The same entry, called here: one Python less to start each time."""
    said = io.StringIO()
    with (mock.patch.dict(os.environ, PROMISES_TIMEOUT=timeout),
          contextlib.chdir(root), contextlib.redirect_stdout(said)):
        os.environ.pop("SCRATCH", None)
        code = load().main(list(argv))
    return SimpleNamespace(returncode=code, stdout=said.getvalue())


def run(root, lines, *extra, **kw):
    """Run a plan holding `lines`; the plan's own rows by their line."""
    plan = root.parent / "plan.md"
    plan.write_text("## Acceptance criteria\n\n"
                    + "".join("- [ ] %s\n" % line for line in lines)
                    + "\n## Out of scope\n")
    scratch = root.parent / "scratch"
    done = promises(root, "run", "--plan", str(plan), "--scratch",
                    str(scratch), *extra, **kw)
    saved = scratch / "promises/rows.json"
    rows = json.loads(saved.read_text()) if saved.exists() else []
    return done, {row["criterion"]: row for row in rows if row["kind"] == "plan"}


def wrong(rows, table):
    return [(name, rows[line]["verdict"], rows[line]["note"])
            for name, line, verdict in table
            if rows[line]["verdict"] != verdict]


def test_each_expectation_gets_its_verdict(tmp_path):
    table = LINES["verdicts"]
    root = checkout(tmp_path)
    line = "`python3 say.py '2 passed in 0.31s'` — after: the helper speaks"
    done, rows = run(root, [line for _, line, _ in table] + [line])
    assert wrong(rows, table) == []
    assert done.returncode == 1
    assert done.stdout.strip().splitlines()[-1].startswith("PROMISES: ")
    # A second run says a judged row printed what it printed before.
    _, second = run(root, [line])
    assert "unchanged" not in rows[line]["note"]
    assert "unchanged" in second[line]["note"]


def test_what_could_not_be_told_is_never_a_pass(tmp_path):
    root = checkout(tmp_path)
    table = LINES["never_a_pass"]
    started = time.monotonic()
    done, rows = run(root, [line for _, line, _ in table], timeout="0.3")
    assert time.monotonic() - started < 20
    assert wrong(rows, table) == []
    assert done.returncode == 0, done.stdout
    # No section at all, and a tree that moved under the run: no verdicts.
    plan = root.parent / "empty.md"
    plan.write_text("## What this does\n")
    out = program(root, "run", "--plan", str(plan), "--scratch",
                  str(root.parent / "s2"))
    assert out.returncode == 2 and "PROMISES:" not in out.stdout
    moved, _ = run(root, ["`python3 move.py` — after: exits 0"])
    assert moved.returncode == 3 and "TREE MOVED" in moved.stdout
    assert not (root.parent / "scratch/promises.md").exists()


def load():
    spec = importlib.util.spec_from_file_location("promises", PROMISES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def route(module, item, root, scratch):
    """Where `run` sends a line, by the functions `run` asks."""
    if module.is_manual(item):
        return "manual"
    command = module.parts_of(item)[0]
    if command is None:
        return "hand"
    whole = module.whole_run(command)
    if whole is not None:
        return "hand" if whole == "?" else "full"
    try:
        module.plan_of(command, root, scratch)
    except module.Hand:
        return "hand"
    return "run"


def test_real_lines_from_past_plans_take_their_recorded_route(tmp_path):
    module, made = load(), checkout(tmp_path)
    got = [(line, route(module, line, made, tmp_path), want)
           for line, want in LINES["routes"]]
    assert [row for row in got if row[1] != row[2]] == []
    # Only the panel's unfiltered `swift test` has a recorded run to stand on.
    assert [module.whole_run(c) for c in (
        "swift test --package-path panel",
        "cd host && swift test --package-path=../panel",
        "cd panel && swift test", "swift test --package-path app",
    )] == ["swift", "swift", "swift", ""]
    # A crash is never read as a FAIL.
    module.cmd_run = lambda args, root: [][0]
    assert module.main(["run", "--plan", "x", "--scratch", str(tmp_path)]) == 2
    # And a line that could write or reach out is handed on, never run.
    root = checkout(tmp_path / "refused")
    lines = [line + " — after: exits 0" for line in LINES["refused"]]
    done, rows = run(root, lines)
    assert [(l, r["verdict"]) for l, r in rows.items() if r["verdict"] != "HAND"] == []
    assert len(rows) == len(lines) and done.returncode == 0
    assert (root / "README.md").read_text() == "hello\n"
    # A command run here cannot start `run` on the same checkout again.
    os.environ["PROMISES_INSIDE"] = str(root.resolve())
    try:
        nested, _ = run(root, ["`test -f README.md` — after: exits 0"])
    finally:
        del os.environ["PROMISES_INSIDE"]
    assert nested.returncode == 2 and "already running" in nested.stdout
    assert not (root / "pwned").exists() and not (root / "stolen.txt").exists()


def test_a_red_test_fails_only_when_it_is_this_cards(tmp_path):
    root = checkout(tmp_path)
    # The stand-in gate classes a red test by the word it is named after.
    _, rows = run(root, [
        "`cd host && .venv/bin/pytest -q tests/test_a.py::%s` — after: exits 0"
        % word for word in ("YOURS", "PRE-EXISTING", "IN-FLIGHT", "UNAVAILABLE")])
    assert [row["verdict"] for row in rows.values()] == [
        "FAIL", "JUDGE", "JUDGE", "HAND"]


def test_a_whole_suite_waits_unless_its_run_still_stands(tmp_path):
    root = checkout(tmp_path)
    line = ("`cd host && .venv/bin/pytest -q -n 8 -p no:cacheprovider` "
            "— after: exits 0")
    done, rows = run(root, [line])
    assert rows[line]["verdict"] == "AT THE FULL RUN"
    assert "at the full run" in done.stdout.splitlines()[-1]
    (root / "fake/reuse-pytest-full").write_text("")
    # Only one bare suite or build may stand on a recorded run.
    (root / "fake/reuse-swift").write_text("")
    table = LINES["whole_runs"]
    for extra in ((), ("--closing",)):
        _, rows = run(root, [line] + [row for _, row, _ in table], *extra)
        assert rows[line]["verdict"] == "PASS"
        assert wrong(rows, table) == []


def test_a_repair_is_proven_only_by_a_command_seen_red_first(tmp_path):
    root = checkout(tmp_path)
    scratch = str(root.parent / "scratch")

    def proof(command):
        return promises(root, "proof", "--scratch", scratch, "--fault", "1",
                        "--", command)

    never = proof("test -f README.md")
    assert "NOT PROVEN" in never.stdout and never.returncode != 0
    assert proof("test -f fixed.txt").returncode != 0
    (root / "fixed.txt").write_text("ok")
    subprocess.run(["git", "add", "fixed.txt"], cwd=root, check=True)
    green = proof("test -f fixed.txt")
    assert green.returncode == 0 and green.stdout.strip().endswith("PROVEN")
    assert "NOT PROVEN" not in green.stdout
    # Green is no proof without a red of its own.
    assert "NOT PROVEN" in proof("test -f README.md").stdout
    ledger = root.parent / "scratch/promises/proofs.jsonl"
    assert len(ledger.read_text().splitlines()) == 4
    # Nor is a green on the very files that were red: nothing was repaired.
    assert "red" in proof("test -f fake/late").stdout
    (root / "fake/late").write_text("")
    assert "NOT PROVEN" in proof("test -f fake/late").stdout
    # A command that could not look is not red; another red needs a reader.
    for command in ("grep x nope", "python3 -m unittest tmod"):
        assert "did not run" in proof(command).stdout, command
    assert "a reader must judge" in proof("test -f nope").stdout
    # A whole suite is never started: not as a proof, not as the rerun.
    before = ledger.read_text()
    whole = "cd host && .venv/bin/pytest -q"
    assert "whole" in proof(whole).stdout and ledger.read_text() == before
    (tmp_path / "tests_first.py").write_text(
        "print('TESTS-FIRST: red-before')\nprint('RERUN: %s')\n" % whole)
    module = load()
    module.__file__ = str(tmp_path / "promises.py")
    said = module.tests_first(root, Path(scratch), tmp_path / "plan.md")
    assert said.endswith("rerun now: AT THE FULL RUN"), said


def test_a_project_runs_the_gates_its_own_page_names(tmp_path):
    root = checkout(tmp_path)
    (root / ".claude/skills/buildidea/gate.sh").write_text(
        GATE.replace("`cmd_reuse` marks it as Dark Army's own", "a project's"))
    (root / "docs").mkdir()
    (root / "docs/context.md").write_text(
        "## Identity\n\n| Field | Value |\n|---|---|\n"
        "| `lint_gate` | `test -f README.md` |\n"
        "| `test_gate` | `test -f nope` |\n\n## Reviewers\n")
    done, _ = run(root, ["MANUAL: look"])

    def standing():
        rows = json.loads((root.parent / "scratch/promises/rows.json").read_text())
        return {r["criterion"]: r["verdict"] for r in rows if r["kind"] != "plan"}

    assert standing() == {"lint_gate": "PASS", "test_gate": "FAIL"}
    assert done.returncode == 1
    # A row that cannot be read is handed on, in every Identity section.
    (root / "docs/context.md").write_text(
        "## Identity\n\n| `lint_gate` | `test -f README.md` |\n"
        "| `docs_gate` | none |\n| `e2e_gate` | none, plain JavaScript |\n\n## Other\n\n## Identity\n\n"
        "| `test_gate` | `pnpm test` and `pnpm e2e` |\n")
    run(root, ["MANUAL: look"])
    assert standing() == {"lint_gate": "PASS", "test_gate": "HAND"}
    # A note in brackets after the one command leaves it readable.
    (root / "docs/context.md").write_text(
        "## Identity\n\n| `test_gate` | `test -f README.md` (Vitest) |\n")
    run(root, ["MANUAL: look"])
    assert standing() == {"test_gate": "PASS"}
    (root / "docs/context.md").write_text("## Identity\n\nnothing here\n")
    run(root, ["MANUAL: look"])
    assert standing() == {"gates": "HAND"}
