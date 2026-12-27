"""The phone's own gate cannot be quietly deleted or watered down.

`.github/workflows/tests.yml` gained a third job on 6 Sep 2026: `phone`,
running `xcodebuild test` against an iOS Simulator, gated by a cheap
`changes` job on a 1x `ubuntu-latest` runner. Until then nothing in this
repository built the iPhone app, and a phone file that would not compile
passed every gate.

The interesting failures are not "the job is missing" — somebody deleting
forty lines of YAML notices. They are the ways the configuration can be
*wrong* while looking right:

- a workflow-level ``paths:`` key, which is the tempting fix for "only run
  the phone job on phone pushes" and silently stops ``host`` and ``panel``
  running on every other push, disabling the whole suite;
- a ``needs:`` or ``if:`` landing on ``host`` or ``panel``, the same effect
  by another route;
- the phone job's ``if:`` no longer reading the gate — a 10x macOS runner on
  every push;
- the gate's path list losing ``ios/`` or the workflow file's own path, the
  second of which makes the gate unrepairable by a workflow-only push;
- ``-skipPackagePluginValidation`` disappearing, which fails with one line
  naming a plugin nobody on a runner can press Trust for;
- ``-quiet`` or a ``| tail`` appearing, which throws away the middle of the
  log, where a failed ``xcodebuild`` run keeps everything worth reading;
- the host job's ``-n auto`` disappearing, which puts six minutes back on
  every push;
- TestFlight uploading from a commit whose phone tests are red (three builds
  did on 5 Dec 2026), or the phone job losing its package and DerivedData
  caches.

Since 6 Dec 2026 the phone job's steps live in one reusable workflow,
``phone-tests.yml`` (``on: workflow_call``), called by ``tests.yml``'s gated
``phone`` job and by ``testflight.yml``'s ``phone`` job, which runs when Tests
has no phone pass for the commit (``tools/ci_phone_gate.py``). The body pins below read the reusable file; the caller pins read
the callers.

**No YAML parser is available here.** `yaml` imports in neither
`host/.venv` nor `/usr/bin/python3`, and `host/requirements-dev.txt` does not
list PyYAML — so these are text assertions over the file, this suite's usual
style, adding no dependency. Job blocks are sliced on two-space-indented
keys rather than by line number, so an inserted step does not break them.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "tests.yml"
REUSABLE = REPO_ROOT / ".github" / "workflows" / "phone-tests.yml"
TESTFLIGHT = REPO_ROOT / ".github" / "workflows" / "testflight.yml"
USES = "uses: ./.github/workflows/phone-tests.yml"

# The all-zeros sha GitHub reports for `github.event.before` on a branch's
# first push. The gate must recognise it and run anyway.
ZERO_SHA = "0" * 40


def _text() -> str:
    if not WORKFLOW.is_file():
        pytest.skip("no tests.yml in this checkout")
    return WORKFLOW.read_text(encoding="utf-8")


def _job(name: str, text: str | None = None) -> str:
    """One job's block: from its two-space-indented key to the next one."""
    text = _text() if text is None else text
    starts = [m.start() for m in re.finditer(r"(?m)^  (\w+):$", text)]
    keys = [re.match(r"  (\w+):", text[s:]).group(1) for s in starts]
    assert name in keys, f"no `{name}:` job; jobs are {keys}"
    index = keys.index(name)
    end = starts[index + 1] if index + 1 < len(starts) else len(text)
    return text[starts[index]:end]


def _body() -> str:
    """The phone job's steps, in the reusable workflow both callers use."""
    assert REUSABLE.is_file(), "phone-tests.yml is missing"
    return _job("phone", REUSABLE.read_text(encoding="utf-8"))


def test_the_gate_and_the_phone_job_both_exist():
    text = _text()
    assert "\n  changes:\n" in text
    assert "\n  phone:\n" in text


def test_the_phone_job_runs_on_the_sdk_the_archive_ships_from():
    # App Store Connect takes only iOS 27 SDK builds from April 2027, and a
    # gate green against a different SDK than the shipped binary can pass
    # while TestFlight fails; `macos-26` stops at Xcode 26.6.
    assert "runs-on: xcode-27" in _body()


def test_the_upload_falls_back_to_macos_26_until_april_2027():
    # GitHub's hosted Macs run short one label at a time (December 2026), so
    # the upload asks for xcode-27 and falls back to macos-26 (Xcode 26.6),
    # which App Store Connect takes with a warning until April 2027; the
    # guard refuses it from then. `test_ci_workflows_parse.py` pins the rest.
    testflight = TESTFLIGHT.read_text()
    assert "runs-on: xcode-27" in _job("upload", testflight)
    assert "runs-on: macos-26" in _job("upload_fallback", testflight)
    step = testflight[testflight.index("Use the newest Xcode on the image"):]
    step = step[:step.index("\n      - name:", 10)]
    assert '"$(date -u +%Y%m)" -ge 202704' in step
    assert "::warning::" in step


def test_both_phone_workflows_guard_the_xcode_version():
    testflight = TESTFLIGHT.read_text()
    phone = _body()
    assert "runs-on: xcode-27" in phone
    assert "macos-26" not in phone
    for name, text in (("phone-tests.yml phone", phone),
                       ("testflight.yml", testflight)):
        assert "iOS 26 SDK" not in text, name
        assert "-lt 27" in text, name
        step = text[text.index("Use the newest Xcode on the image"):]
        step = step[:step.index("\n      - name:", 10)]
        assert "-lt 27" in step and "::error::" in step, name
        # No beta or release candidate: dropped from the pick and refused
        # after the selection.
        assert "grep -viE 'beta|_rc" in step, name
        assert "|| true" in step, name
        assert "grep -qiE 'beta|release candidate" in step, name
        assert step.count("::error::") >= 3, name


@pytest.mark.parametrize("path", [WORKFLOW, REUSABLE, TESTFLIGHT],
                         ids=lambda p: p.name)
def test_the_xcode_pick_sees_through_an_alias_to_a_release_candidate(
        path, tmp_path):
    # 16 Dec 2026: GitHub's image aliased Xcode_27.3.app to the release
    # candidate, which has no Metal toolchain; the filter read the alias.
    line = next(ln.strip() for ln in path.read_text().splitlines()
                if ln.strip().startswith("newest=$(ls -d "))
    apps = tmp_path.resolve() / "Applications"
    apps.mkdir()
    real = ["Xcode_27.app", "Xcode_27.1.app", "Xcode_27.2.app",
            "Xcode_27.3_Release_Candidate.app"]
    for name in real:
        (apps / name).mkdir()
    for alias, target in (("Xcode.app", real[1]),
                          ("Xcode_27.0.0.app", real[0]),
                          ("Xcode_27.2.0.app", real[2]),
                          ("Xcode_27.3.app", real[3]),
                          ("Xcode_27.3.0.app", real[3])):
        (apps / alias).symlink_to(apps / target)
    script = ("set -euo pipefail\n"
              + line.replace("/Applications", str(apps))
              + '\nprintf %s "$newest"')
    done = subprocess.run(["bash", "-c", script], capture_output=True,
                          text=True, check=True)
    assert done.stdout == str(apps / "Xcode_27.2.app")


def test_the_phone_job_actually_runs_the_tests():
    phone = _body()
    assert "xcodebuild test" in phone
    assert "-scheme BobPhone" in phone
    assert "-project ios/BobPhone.xcodeproj" in phone
    assert "-skipPackagePluginValidation" in phone


def test_the_phone_job_is_gated_on_the_cheap_job():
    phone = _job("phone")
    assert USES in phone
    assert "needs: changes" in phone
    assert "if: needs.changes.outputs.phone == 'true'" in phone


def test_the_reusable_workflow_is_only_ever_called():
    text = REUSABLE.read_text(encoding="utf-8")
    assert re.search(r"(?m)^on:\n  workflow_call:\s*$", text)
    assert re.search(r"(?m)^permissions:\n  contents: read$", text)


def test_testflight_uploads_only_after_the_phone_tests():
    # A pass for this exact commit: the gate's answer from Tests, or the phone
    # job here. `test_ci_workflows_parse.py` evaluates the rule itself.
    text = TESTFLIGHT.read_text(encoding="utf-8")
    phone = _job("phone", text)
    assert USES in phone
    assert re.search(r"(?m)^    needs: gate$", phone)
    assert "if: needs.gate.outputs.tests == 'none'" in phone
    assert "tools/ci_phone_gate.py" in _job("gate", text)
    upload = _job("upload", text)
    assert re.search(r"(?m)^    needs: \[gate, phone\]$", upload)
    assert "needs.gate.outputs.tests == 'passed'" in upload
    assert "needs.phone.result == 'success'" in upload
    assert USES not in upload


def test_the_phone_job_caches_packages_and_derived_data():
    body = _body()
    caches = re.findall(r"uses: actions/cache@([0-9a-f]+) # v\S+", body)
    assert len(caches) == 2 and all(len(sha) == 40 for sha in caches), caches
    assert "Package.resolved" in body
    assert "steps.xcode.outputs.xcode" in body
    assert 'echo "xcode=' in body and "id: xcode" in body
    lines = [line for line in body.splitlines()
             if not line.lstrip().startswith("#")]
    start = max(i for i, line in enumerate(lines) if "xcodebuild test" in line)
    invocation = "\n".join(lines[start:])
    assert '-derivedDataPath "$RUNNER_TEMP/DerivedData"' in invocation
    assert '-clonedSourcePackagesDirPath "$RUNNER_TEMP/SourcePackages"' in invocation
    assert "${{ runner.temp }}/DerivedData" in body
    assert "${{ runner.temp }}/SourcePackages" in body
    # The caches restore before the build reads them.
    assert body.index("actions/cache@") < body.index("xcodebuild test \\")


def test_a_mac_tests_on_several_copies_of_the_phone_and_ci_on_one():
    scheme = (REPO_ROOT / "ios/BobPhone.xcodeproj/xcshareddata/xcschemes/BobPhone.xcscheme"
              ).read_text(encoding="utf-8")
    bundles = re.findall(r"<TestableReference(.*?)>", scheme, re.S)
    assert len(bundles) == 2
    assert all('parallelizable="YES"' in attributes for attributes in bundles)
    assert "-parallel-testing-enabled NO" in REUSABLE.read_text(encoding="utf-8")


def test_the_gate_and_testflight_watch_the_reusable_file():
    assert "phone-tests" in _job("changes")
    assert r"(tests|phone-tests)\.yml$" in _job("changes")
    testflight = TESTFLIGHT.read_text(encoding="utf-8")
    paths = testflight[testflight.index("    paths:"):testflight.index("  workflow_dispatch:")]
    assert "'.github/workflows/phone-tests.yml'" in paths
    assert "'ios/**'" in paths


def test_the_gate_names_both_the_phone_tree_and_the_workflow_itself():
    # Without its own path the gate could never be repaired by a push that
    # only edits this file.
    changes = _job("changes")
    assert "^ios/" in changes
    assert "tests.yml" in changes


def test_the_gate_fails_toward_running():
    # A new branch, a force push or a shallow history leaves the diff
    # undecidable; an undecidable diff must run the job, never skip it.
    changes = _job("changes")
    assert ZERO_SHA in changes
    assert "phone=true" in changes


def test_the_trigger_is_still_a_bare_push_with_no_path_filter():
    text = _text()
    assert re.search(r"(?m)^on:\n  push:\s*$", text), "the trigger moved"
    # A workflow-level `paths:` narrows *every* job, `host` and `panel`
    # included. It is the one forbidden fix.
    assert not re.search(r"(?m)^    paths:", text)
    assert not re.search(r"(?m)^      paths:", text)


def test_the_two_always_on_jobs_are_still_ungated():
    runners = {"host": "runs-on: macos-15", "panel": "runs-on: xcode-27"}
    for name, runner in runners.items():
        block = _job(name)
        # Job level only (four-space indent): the panel's failure-summary
        # step carries a step-level `if: failure()`, which gates nothing.
        assert not re.search(r"(?m)^    needs:", block), name
        assert not re.search(r"(?m)^    if:", block), name
        assert runner in block, name


def test_the_host_job_runs_the_suite_across_workers():
    # Comment lines are dropped first, as in the phone job's pin: the step's
    # explanatory comment must neither satisfy nor break the assertion.
    lines = [line for line in _job("host").splitlines()
             if not line.lstrip().startswith("#")]
    invocation = "python -m pytest -q -n auto -p no:cacheprovider"
    assert "\n".join(lines).count(invocation) == 1, (
        "the host job's Test step no longer runs the suite across workers"
    )
    pytest_lines = [line for line in lines if "pytest" in line]
    assert pytest_lines, "no pytest invocation in the host job"
    for line in pytest_lines:
        # Unpiped: a failed xdist run's `[gwN]` traceback is mid-log.
        assert "|" not in line, line



def test_the_host_job_lists_its_slowest_tests():
    # The 25 slowest tests close the log, so a file that grows past its share
    # is visible on every run. Comment lines are dropped first: the comment
    # explaining the flag must not satisfy the pin.
    lines = [line for line in _job("host").splitlines()
             if not line.lstrip().startswith("#")]
    assert "\n".join(lines).count("--durations=25") == 1
    flagged = [line for line in lines if "--durations=25" in line]
    assert len(flagged) == 1 and "python -m pytest" in flagged[0], flagged

def test_the_phone_job_does_not_throw_away_its_own_log():
    # Comment lines are dropped first: the job carries a comment saying why
    # neither flag is there, and a test that could not tell the two apart
    # would fail on the explanation.
    #
    # Only the `xcodebuild` invocation is judged: `| tail -1` is how the
    # Xcode-selection step picks the newest toolchain, on the panel job too.
    lines = [line for line in _body().splitlines()
             if not line.lstrip().startswith("#")]
    # The *last* mention, not the first: the job's own name is
    # "Phone (xcodebuild test)".
    start = max(i for i, line in enumerate(lines) if "xcodebuild test" in line)
    invocation = "\n".join(lines[start:])
    assert "-quiet" not in invocation
    assert "| tail" not in invocation
    assert "tail" not in invocation
