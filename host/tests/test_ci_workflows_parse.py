"""Every GitHub workflow is checked here, on this Mac, before it is pushed.

A workflow mistake used to be found only on GitHub, after the push: a job
that names a job that does not exist, an `if:` that reads an output nobody
declares, an anchor that does not resolve. Those fail on the runner, minutes
in, and for the TestFlight workflow that means no phone build. This suite
parses every file under `.github/workflows/` the way GitHub does (YAML with
anchors and aliases) and checks the references between jobs, so the host
suite — which every change runs before it is committed — catches them first.

It also pins the TestFlight upload's two-machine fallback (18 Dec 2026):
GitHub's hosted Macs run short one label at a time, and a job no machine
picks up is dropped after 15 minutes. See `testflight.yml`, `upload`.

No YAML library is installed in `host/.venv`; macOS ships Ruby with Psych,
so Ruby parses and hands back JSON. Without Ruby the parse tests skip.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((REPO_ROOT / ".github" / "workflows").glob("*.yml"))
RUBY = shutil.which("ruby")

_LOAD = ("require 'yaml'; require 'json'; "
         "print JSON.generate(YAML.safe_load(File.read(ARGV[0]), "
         "aliases: true, permitted_classes: []))")


def _load(path: Path) -> dict:
    if RUBY is None:
        pytest.skip("no ruby to parse YAML with")
    done = subprocess.run([RUBY, "-e", _LOAD, str(path)],
                          capture_output=True, text=True)
    assert done.returncode == 0, f"{path.name} does not parse: {done.stderr}"
    data = json.loads(done.stdout)
    # YAML 1.1 reads a bare `on:` key as the boolean true.
    if "on" not in data and "true" in data:
        data["on"] = data.pop("true")
    return data


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _strings(node) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [s for v in node.values() for s in _strings(v)]
    if isinstance(node, list):
        return [s for v in node for s in _strings(v)]
    return []


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_the_workflow_parses_and_its_jobs_hang_together(path):
    data = _load(path)
    assert "on" in data, f"{path.name}: no trigger"
    jobs = data.get("jobs") or {}
    assert jobs, f"{path.name}: no jobs"
    for name, job in jobs.items():
        assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", name), name
        assert "runs-on" in job or "uses" in job, f"{path.name}:{name} has no runs-on"
        needs = _needs(job)
        for need in needs:
            assert need in jobs, f"{path.name}:{name} needs unknown job {need!r}"
        text = "\n".join(_strings({k: v for k, v in job.items() if k != "steps"})
                         + _strings(job.get("steps") or []))
        for ref, output in re.findall(r"needs\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_]+)", text):
            assert ref in needs, f"{path.name}:{name} reads needs.{ref} without needing it"
            declared = (jobs[ref].get("outputs") or {})
            assert output in declared, \
                f"{path.name}:{name} reads {ref}.outputs.{output}, which {ref} does not declare"
        for ref in re.findall(r"needs\.([A-Za-z0-9_-]+)\.result", text):
            assert ref in needs, f"{path.name}:{name} reads needs.{ref} without needing it"
        step_ids = {s.get("id") for s in job.get("steps") or [] if isinstance(s, dict)}
        for ref in re.findall(r"steps\.([A-Za-z0-9_-]+)\.outputs", text):
            assert ref in step_ids, f"{path.name}:{name} reads steps.{ref}, which is no step id"


def _testflight() -> dict:
    return _load(REPO_ROOT / ".github" / "workflows" / "testflight.yml")["jobs"]


def test_the_upload_tries_two_machine_kinds():
    jobs = _testflight()
    first, fallback = jobs["upload"], jobs["upload_fallback"]
    assert first["runs-on"] == "xcode-27"
    assert fallback["runs-on"] == "macos-26"
    # One set of steps: the fallback is the same job on another machine.
    assert fallback["steps"] == first["steps"]
    assert first["steps"][0]["id"] == "started"
    assert "started=true" in first["steps"][0]["run"]
    assert any(s.get("id") == "shipped" and "shipped=true" in s.get("run", "")
               for s in first["steps"])
    assert first["environment"] == fallback["environment"] == "testflight"


def test_the_fallback_runs_when_no_machine_came_or_the_archive_failed():
    jobs = _testflight()
    gate = " ".join(jobs["upload_fallback"]["if"].split())
    assert "always()" in gate
    assert ("(needs.upload.outputs.started != 'true' "
            "|| needs.upload.outputs.archive == 'failure')") in gate
    # An export or upload failure may have used the build number already.
    assert "outputs.shipped" not in gate and "upload.result" not in gate
    for name in ("upload", "upload_fallback"):
        assert jobs[name]["outputs"]["archive"] == \
            "${{ steps.archive.outcome }}", name
    assert any(s.get("id") == "archive" and s.get("name") == "Archive"
               for s in jobs["upload"]["steps"])
    assert PHONE_RULE in gate
    assert "github.repository == 'androszr/dark-army'" in gate


#: A pass from one of the two places the phone tests can run, and nothing else.
PHONE_RULE = ("((needs.gate.result == 'success' && "
              "needs.gate.outputs.tests == 'passed') "
              "|| needs.phone.result == 'success')")


def _expression(job: dict) -> str:
    return " ".join(job["if"].split())


@pytest.mark.parametrize("name", ["upload", "upload_fallback", "shipped"])
def test_only_a_phone_pass_opens_the_upload_jobs(name):
    jobs = _testflight()
    job = jobs[name]
    assert {"gate", "phone"} <= set(_needs(job))
    text = _expression(job)
    assert text.count(PHONE_RULE) == 1, text
    # The rule is its own clause: joined to the rest with `&&`, never `||`.
    rest = text.replace(PHONE_RULE, "PHONE")
    assert "&& PHONE" in rest and "|| PHONE" not in rest
    assert "needs.phone.result" not in rest and "needs.gate" not in rest
    assert "skipped" not in text


@pytest.mark.parametrize("gate", ["success", "failure", "cancelled", "skipped"])
@pytest.mark.parametrize("answer", ["passed", "none", ""])
@pytest.mark.parametrize("phone", ["success", "failure", "cancelled", "skipped"])
def test_the_phone_rule_is_true_for_a_phone_pass_alone(gate, answer, phone):
    """The one rule all three jobs carry word for word, held above."""
    python = (PHONE_RULE.replace("needs.gate.result", repr(gate))
              .replace("needs.gate.outputs.tests", repr(answer))
              .replace("needs.phone.result", repr(phone))
              .replace("&&", "and").replace("||", "or"))
    opens = eval(python, {"__builtins__": {}})
    assert opens == ((gate == "success" and answer == "passed")
                     or phone == "success")


def test_the_upload_runs_when_the_phone_job_was_not_needed():
    text = _expression(_testflight()["upload"])
    # A skipped `needs:` job would skip the upload without a status function.
    assert text.startswith("!cancelled() && ")


def test_the_gate_job_only_reads_and_holds_no_secret():
    jobs = _testflight()
    gate = jobs["gate"]
    assert gate["runs-on"] == "ubuntu-latest" and gate["timeout-minutes"] == 60
    assert gate["if"] == "github.repository == 'androszr/dark-army'"
    assert gate["permissions"] == {"actions": "read", "contents": "read"}
    assert "environment" not in gate and "needs" not in gate
    assert "secrets." not in "\n".join(_strings(gate))
    assert gate["outputs"] == {"tests": "${{ steps.ask.outputs.tests }}"}
    checkout, ask = gate["steps"]
    assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", checkout["uses"])
    assert ask["id"] == "ask" and "${{" not in ask["run"]
    assert ask["env"]["SHA"] == "${{ github.sha }}"
    assert "tools/ci_phone_gate.py" in ask["run"]
    assert jobs["phone"]["needs"] == "gate"
    assert jobs["phone"]["if"] == "needs.gate.outputs.tests == 'none'"


def test_a_real_failure_still_turns_the_run_red():
    # `upload` may swallow its own failure only because `shipped` checks a
    # build actually went up.
    jobs = _testflight()
    assert jobs["upload"].get("continue-on-error") is True
    verdict = jobs["shipped"]
    assert set(_needs(verdict)) == {"gate", "phone", "upload",
                                    "upload_fallback"}
    assert "always()" in verdict["if"]
    run = verdict["steps"][-1]["run"]
    assert "exit 1" in run and "exit 0" in run


def _verdict(**env):
    run = _testflight()["shipped"]["steps"][-1]["run"]
    full = {"PATH": "/usr/bin:/bin", "FIRST": "", "FALLBACK": "",
            "STARTED": "", "ARCHIVE": "", "FALLBACK_ARCHIVE": ""}
    full.update(env)
    return subprocess.run(["/bin/bash", "-e", "-c", run], env=full,
                          capture_output=True, text=True)


def test_the_verdict_reads_what_both_upload_jobs_said():
    env = _testflight()["shipped"]["steps"][-1]["env"]
    assert env["ARCHIVE"] == "${{ needs.upload.outputs.archive }}"
    assert env["FALLBACK_ARCHIVE"] == \
        "${{ needs.upload_fallback.outputs.archive }}"


@pytest.mark.parametrize("first", ["", "true"])
@pytest.mark.parametrize("fallback", ["", "true"])
@pytest.mark.parametrize("started", ["", "true"])
@pytest.mark.parametrize("archive", ["", "success", "failure"])
@pytest.mark.parametrize("second", ["", "failure"])
def test_the_verdict_is_green_only_when_a_build_went_up(first, fallback, started,
                                                        archive, second):
    done = _verdict(FIRST=first, FALLBACK=fallback, STARTED=started,
                    ARCHIVE=archive, FALLBACK_ARCHIVE=second)
    shipped = "true" in (first, fallback)
    assert done.returncode == (0 if shipped else 1), done.stdout
    warned = "::warning::" in done.stdout
    assert warned == (fallback == "true" and not first and archive == "failure")
    if not shipped:
        both = "failed on both machine kinds" in done.stdout
        assert both == (archive == "failure" and second == "failure")


def _rerunner() -> dict:
    return _load(REPO_ROOT / ".github" / "workflows" / "rerun-dropped.yml")


def test_the_rerun_workflow_asks_for_these_three_permissions_only():
    data = _rerunner()
    assert data["permissions"] == {"actions": "write", "checks": "read",
                                   "contents": "read"}
    assert data["on"]["workflow_run"] == {"workflows": ["Tests", "TestFlight"],
                                          "types": ["completed"]}
    assert data["on"]["schedule"] == [{"cron": "7,37 * * * *"}]
    assert sorted(data["on"]) == ["schedule", "workflow_run"]
    assert data["concurrency"] == {"group": "rerun-dropped",
                                   "cancel-in-progress": False}
    assert list(data["jobs"]) == ["rerun"]
    job = data["jobs"]["rerun"]
    assert "permissions" not in job and "environment" not in job
    assert job["runs-on"] == "ubuntu-latest" and job["timeout-minutes"] == 5
    gate = " ".join(job["if"].split())
    assert "github.repository == 'androszr/dark-army'" in gate
    assert "github.event.workflow_run.conclusion != 'success'" in gate
    assert "run_attempt" not in gate


def test_the_rerun_workflow_never_runs_the_finished_runs_code_or_text():
    steps = _rerunner()["jobs"]["rerun"]["steps"]
    checkout = steps[0]
    assert re.fullmatch(r"actions/checkout@[0-9a-f]{40}", checkout["uses"])
    assert checkout["with"]["ref"] == \
        "${{ github.event.repository.default_branch }}"
    assert steps[-1]["run"] == "python3 tools/ci_rerun_dropped.py --sweep"
    for step in steps:
        assert "${{" not in step.get("run", "")
        assert "github.event.workflow_run" not in "\n".join(_strings(step))
    text = "\n".join(_strings(_rerunner()))
    assert "secrets." not in text
    for field in ("head_branch", "head_sha", "head_commit", "display_title"):
        assert field not in text
