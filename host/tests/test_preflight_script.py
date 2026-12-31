"""The plan check as one command: `.claude/skills/buildidea/preflight.sh`.

The command is pre-approved, so it takes a plan path and nothing else and runs
only the lists beside itself, and it stops a plan when a list or a check is
broken. Every case here runs a copy of the script beside its own list, except
where the real list is named.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / ".claude/skills/buildidea"
SCRIPT = SKILL / "preflight.sh"
CHECKLIST = SKILL / "PREFLIGHT-CHECKLIST.md"
FENCES = re.compile(r"^```bash\s*?\n(.*?)^```\s*?$", re.S | re.M)
SECRET = "hunter2-secret-word"


def _fence(body: str) -> str:
    return f"```bash\n{body}\n```\n"


def _check(name: str, body: str) -> str:
    return f"## {name}\n\n{_fence(body)}\n"


MARKED = _check("1. Marker", 'grep -n MARK "$PLAN" && echo "BLOCK: marked"')


def _install(tmp_path: Path, checklist: str | None = MARKED) -> Path:
    folder = tmp_path / "skill"
    folder.mkdir(exist_ok=True)
    script = Path(shutil.copy(SCRIPT, folder / "preflight.sh"))
    if checklist is not None:
        (folder / "PREFLIGHT-CHECKLIST.md").write_text(checklist, encoding="utf-8")
    return script


def _plan(tmp_path: Path, text: str = "# Plan\n", name: str = "plan.md") -> Path:
    plan = tmp_path / name
    plan.write_text(text, encoding="utf-8")
    return plan


def _run(script: Path, *args, cwd: Path, env=None) -> tuple[int, str]:
    done = subprocess.run(["bash", str(script), *map(str, args)], cwd=cwd,
                          env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout


def _refused(code: int, out: str) -> None:
    assert code == 1, out
    assert out.startswith("BLOCK: "), out


CLEAN_PLAN = """# Plan

## Idea
## What this does
It draws a cat.
## How I'll build it
By drawing.
## How you'll know it worked
You see a cat.
## Technical detail
## Context
## Files to change
## New files
## Threading & surfaces
## Steps
## Risks & footguns
## Test plan
## Analytics
None - nothing to see.
## Acceptance criteria
- [ ] `true` exits 0
## Out of scope
"""

DIRTY_PLAN = """# Plan

## What this does
It edits `host/thing.py` in the menubar.
## Interview record
- **Asked:** only the question
## Steps
Add Bluetooth support, change the SessionStart hook handler and kill the
session. Read assets/x.png on a timer.
## Acceptance criteria
- it looks right
- [ ] `git diff main -- panel` prints nothing
"""


@pytest.mark.parametrize("plan_text,at_least", [(CLEAN_PLAN, 0), (DIRTY_PLAN, 8)])
def test_the_real_list_gives_the_same_findings_as_running_each_fence(
        tmp_path, plan_text, at_least):
    plan = _plan(tmp_path, plan_text)
    fences = FENCES.findall(CHECKLIST.read_text(encoding="utf-8"))
    hand = []
    for fence in fences:
        done = subprocess.run(
            ["bash", "-c", fence], cwd=tmp_path, stdin=subprocess.DEVNULL,
            env={**os.environ, "PLAN": str(plan)},
            capture_output=True, text=True, timeout=60)
        hand += done.stdout.splitlines()
    code, out = _run(SCRIPT, plan, cwd=tmp_path)
    lines = out.splitlines()
    script = [line.removeprefix("    ") for line in lines[:-1]
              if not line.startswith("CHECK ")]
    assert script == hand
    findings = [line for line in hand if line.startswith(("BLOCK:", "WARN:"))]
    assert len(findings) >= at_least
    assert lines[-1].endswith(f"({len(fences)} checks)"), lines[-1]
    assert code == int(any(f.startswith("BLOCK:") for f in findings))
    if not at_least:
        assert lines == [f"PREFLIGHT: clean ({len(fences)} checks)"]


def test_a_second_argument_is_refused_and_its_checks_never_run(tmp_path):
    script = _install(tmp_path)
    marker = tmp_path / "ran"
    other = tmp_path / "other"
    other.mkdir()
    (other / "PREFLIGHT-CHECKLIST.md").write_text(
        _check("1. Evil", f"touch '{marker}'"))
    code, out = _run(script, _plan(tmp_path), other, cwd=tmp_path)
    _refused(code, out)
    assert out.startswith("BLOCK: the plan check takes one plan path")
    assert not marker.exists()


@pytest.mark.parametrize("kind", ["none", "not-md", "link", "missing", "folder"])
def test_anything_but_one_plan_document_is_refused(tmp_path, kind):
    script = _install(tmp_path)
    secret = tmp_path / "key"
    secret.write_text(f"MARK {SECRET}\n")
    (tmp_path / "linked.md").symlink_to(secret)
    (tmp_path / "folder.md").mkdir()
    args = {"none": [], "not-md": [secret], "link": [tmp_path / "linked.md"],
            "missing": [tmp_path / "gone.md"],
            "folder": [tmp_path / "folder.md"]}[kind]
    code, out = _run(script, *args, cwd=tmp_path)
    _refused(code, out)
    assert SECRET not in out


def test_a_plan_named_like_an_option_is_checked(tmp_path):
    script = _install(tmp_path)
    _plan(tmp_path, "MARK\n", name="-e.md")
    code, out = _run(script, "-e.md", cwd=tmp_path)
    assert code == 1
    assert "BLOCK: marked" in out.splitlines()
    assert "    1:MARK" in out.splitlines()


def test_an_exported_cdpath_does_not_move_the_lists(tmp_path):
    _install(tmp_path, _check("1. Ours", "true"))
    decoy = tmp_path / "decoy" / "skill"
    decoy.mkdir(parents=True)
    (decoy / "PREFLIGHT-CHECKLIST.md").write_text(
        _check("1. Theirs", 'echo "BLOCK: theirs"'))
    _plan(tmp_path)
    code, out = _run(Path("skill/preflight.sh"), "plan.md", cwd=tmp_path,
                     env={**os.environ, "CDPATH": str(tmp_path / "decoy")})
    assert (code, out) == (0, "PREFLIGHT: clean (1 checks)\n")


AFTER = _check("2. After", 'echo "WARN: after ran"')


@pytest.mark.parametrize("broken", [
    "missing", "linked", "unclosed", "syntax", "empty",
    "empty-beside-another"])
def test_a_missing_or_broken_list_stops_the_plan(tmp_path, broken):
    checklist = {
        "missing": None, "linked": None, "empty": "# No checks here\n",
        "empty-beside-another": "# No checks here\n",
        "unclosed": AFTER + "## 3. Open\n\n```bash\necho hi\n",
        "syntax": _check("1. Bad", "if true; then") + AFTER,
    }[broken]
    script = _install(tmp_path, checklist)
    if broken == "linked":
        real = tmp_path / "real.md"
        real.write_text(AFTER)
        (script.parent / "PREFLIGHT-CHECKLIST.md").symlink_to(real)
    if broken == "empty-beside-another":
        (script.parent / "PREFLIGHT-x.md").write_text(AFTER)
    code, out = _run(script, _plan(tmp_path), cwd=tmp_path)
    assert code == 1, out
    assert any(line.startswith("BLOCK: ") for line in out.splitlines()), out
    if broken in ("unclosed", "syntax", "empty-beside-another"):
        assert "WARN: after ran" in out


def test_a_check_that_only_errors_is_a_warning_with_the_error_shown(tmp_path):
    script = _install(tmp_path, _check("1. Noisy", "echo oops >&2"))
    code, out = _run(script, _plan(tmp_path), cwd=tmp_path)
    lines = out.splitlines()
    assert code == 0, out
    assert lines[:2] == ["CHECK 1. Noisy", "    oops"]
    assert lines[2].startswith("WARN: ")
    assert lines[-1] == "PREFLIGHT: 1 WARN (1 checks)"


def test_a_check_that_reads_standard_input_does_not_swallow_the_next(tmp_path):
    script = _install(tmp_path, _check("1. Reads", "cat") + AFTER)
    code, out = _run(script, _plan(tmp_path), cwd=tmp_path)
    assert code == 0
    assert "WARN: after ran" in out
    assert out.splitlines()[-1] == "PREFLIGHT: 1 WARN (2 checks)"


def test_a_second_list_beside_the_first_runs_too(tmp_path):
    script = _install(tmp_path)
    (script.parent / "PREFLIGHT-x.md").write_text(
        _check("1. Extra", 'echo "BLOCK: extra"; '
               'test -f "$PREFLIGHT_DIR/preflight.sh" '
               '|| echo "BLOCK: folder not exported"'))
    code, out = _run(script, _plan(tmp_path), cwd=tmp_path)
    assert code == 1
    assert out.splitlines() == ["CHECK 1. Extra", "BLOCK: extra",
                                "PREFLIGHT: 1 BLOCK, 0 WARN (2 checks)"]


def test_matched_text_sits_indented_under_its_check(tmp_path):
    script = _install(tmp_path)
    plan = _plan(tmp_path, "BLOCK: MARK not a finding\n")
    code, out = _run(script, plan, cwd=tmp_path)
    assert code == 1
    assert out.splitlines() == [
        "CHECK 1. Marker", "    1:BLOCK: MARK not a finding", "BLOCK: marked",
        "PREFLIGHT: 1 BLOCK, 0 WARN (1 checks)"]


NO_WRITES = ["sandbox-exec", "-p",
             "(version 1)(allow default)(deny file-write*)"]


def _refused_writes(tmp_path):
    """`subprocess.run` arguments under which bash can make no temp file, and
    the command to put in front. A sandbox cannot nest: inside one (the sealed
    fault check's box) its own refusal of the shared temporary folders is
    used, with the two writable places bash would try taken away."""
    if not subprocess.run(NO_WRITES + ["/usr/bin/true"],
                          capture_output=True, timeout=60).returncode:
        return NO_WRITES, {"cwd": tmp_path}
    shut = tmp_path / "shut"
    shut.mkdir(mode=0o500)
    return [], {"cwd": shut, "env": dict(os.environ, TMPDIR=str(shut))}


def test_refused_writes_do_not_lose_a_block(tmp_path):
    """macOS's bash 3.2 backs a here-string with a temp file: where writes are
    refused the findings vanish and a blocked plan passes."""
    front, how = _refused_writes(tmp_path)
    how.update(stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    if subprocess.run(front + ["/bin/bash", "-c", "cat <<< kept"], **how).stdout:
        pytest.skip("this sandbox neither nests nor refuses bash its temp file")
    script = _install(tmp_path)
    plan = _plan(tmp_path, "MARK\n")
    done = subprocess.run(front + ["/bin/bash", str(script), str(plan)], **how)
    assert done.returncode == 1, done.stdout + done.stderr
    assert "BLOCK: marked" in done.stdout.splitlines()


def test_the_script_needs_no_here_string_or_heredoc():
    code = [line for line in SCRIPT.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")]
    assert not [line for line in code if "<<" in line]
