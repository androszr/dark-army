"""The panel's CI job cannot swallow a failure again.

`.github/workflows/tests.yml`'s `panel` job ran `swift test 2>&1 | tail -20`
under GitHub's default `bash -e {0}` shell. That shell has no `pipefail`, so
the step's status was `tail`'s, 0. Run 35981693711 (7fe6c30, 24 Sep 2026)
through 49124303963 (4479e3c, 13 Dec 2026) all ended on `error: fatalError`
during compilation and were green: the panel never finished building there
and no panel test ever ran.

These pins read the job's text (no YAML parser is available, as in
`test_ci_phone_job.py`) and, the point of the file, *run the job's own
`run:` scripts* under `/bin/bash -e` against a stub `swift` that fails.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from tests.test_ci_phone_job import WORKFLOW, _job

FAILING_STUB = "#!/bin/sh\necho 'error: stub'\nexit 1\n"
PASSING_STUB = "#!/bin/sh\necho 'ok: stub'\nexit 0\n"


def _panel() -> str:
    return _job("panel", WORKFLOW.read_text(encoding="utf-8"))


def _code_lines(block: str) -> list[str]:
    return [ln for ln in block.splitlines() if not ln.lstrip().startswith("#")]


def _scripts(block: str) -> list[tuple[str, str]]:
    """(step name, script) for each `run: |` step in the block."""
    out = []
    lines = block.splitlines()
    name = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r"\s+- name: (.*)", line)
        if m:
            name = m.group(1)
        if re.match(r"\s+run: \|\s*$", line):
            indent = len(line) - len(line.lstrip()) + 2
            body = []
            i += 1
            while i < len(lines) and (not lines[i].strip()
                                      or len(lines[i]) - len(lines[i].lstrip()) >= indent):
                body.append(lines[i][indent:] if lines[i].strip() else "")
                i += 1
            out.append((name, "\n".join(body)))
            continue
        i += 1
    return out


def _swift_scripts() -> list[tuple[str, str]]:
    found = [(n, s) for n, s in _scripts(_panel())
             if "swift build" in s or "swift test" in s]
    assert len(found) == 2, [n for n, _ in found]
    return found


def _run(script: str, tmp_path: Path, stub: str, **extra: str):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    swift = bin_dir / "swift"
    swift.write_text(stub)
    swift.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path),
           "HOME": str(tmp_path), **extra}
    return subprocess.run(["/bin/bash", "-e", "-c", script], env=env,
                          cwd=tmp_path, capture_output=True, text=True)


def test_the_panel_job_is_ungated_and_on_xcode_27():
    block = _panel()
    assert not re.search(r"(?m)^    needs:", block)
    assert not re.search(r"(?m)^    if:", block)
    assert "runs-on: xcode-27" in block
    assert "continue-on-error" not in block


def test_the_panel_job_refuses_an_older_or_beta_xcode():
    block = _panel()
    assert "grep -viE 'beta|_rc|release_candidate'" in block
    assert "-lt 27" in block and "::error::" in block
    assert "swift --version" in block


def test_every_swift_step_sets_pipefail():
    for name, script in _swift_scripts():
        first = next(ln for ln in script.splitlines()
                     if ln.strip() and not ln.lstrip().startswith("#"))
        assert first.strip() == "set -euo pipefail", name


def test_no_swift_output_is_thrown_away():
    for line in _code_lines(_panel()):
        if "swift build" in line or "swift test" in line:
            assert "tail" not in line, line
            assert "|| true" not in line, line
            assert " -q" not in line, line


def test_the_panel_steps_fail_when_swift_fails(tmp_path):
    for name, script in _swift_scripts():
        failed = _run(script, tmp_path, FAILING_STUB)
        assert failed.returncode != 0, name
        passed = _run(script, tmp_path, PASSING_STUB)
        assert passed.returncode == 0, (name, passed.stderr)


def test_the_old_step_would_have_passed_this_test(tmp_path):
    old = "swift test 2>&1 | tail -20"
    assert _run(old, tmp_path, FAILING_STUB).returncode == 0


def test_a_failure_puts_its_reason_in_the_summary(tmp_path):
    steps = [s for n, s in _scripts(_panel()) if "GITHUB_STEP_SUMMARY" in s]
    assert len(steps) == 1
    assert re.search(r"(?m)^        if: failure\(\)", _panel())
    (tmp_path / "panel-build.log").write_text("Compiling X\nX.swift:3:1: error: boom\n")
    summary = tmp_path / "summary.md"
    result = subprocess.run(
        ["/bin/bash", "-e", "-c", steps[0]],
        env={"PATH": "/usr/bin:/bin", "RUNNER_TEMP": str(tmp_path),
             "GITHUB_STEP_SUMMARY": str(summary), "HOME": str(tmp_path)},
        cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "error: boom" in summary.read_text()
