"""`tools/phone_archive_check.py`: the store build, made here before a push.

A stub `git`, `gh`, `xcodebuild` and `xcrun` stand on `PATH`, so no case
builds anything or asks GitHub. The one test that reads `testflight.yml`
holds the script's archive command to the workflow's own flags.
"""
from __future__ import annotations

import json
import os
import plistlib
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "tools" / "phone_archive_check.py"
KEY_27_2 = "phone-dd-Xcode-27.2-Build-version-27B52--0d0c1479f465"
KEY_27_3 = "phone-dd-Xcode-27.3-Build-version-27C47--0d0c1479f465"

_STUBS = {
    "git": """
case "$*" in
  *ls-files*) printf '%b' "$STUB_UNTRACKED" ;;
  *"--no-renames HEAD --"*) printf '%b' "$STUB_UNCOMMITTED" ;;
  *) [ -n "$STUB_BAD_REF" ] && exit 128; printf '%b' "$STUB_COMMITTED" ;;
esac
""",
    "gh": """
printf '%s' "$STUB_CACHES"
""",
    "xcodebuild": """
if [ "$1" = "-version" ]; then
  if [ -n "$DEVELOPER_DIR" ]; then cat "$DEVELOPER_DIR/version.txt"
  else printf 'Xcode 27.3\\nBuild version 27C47\\n'; fi
  exit 0
fi
printf '%s\\n' "$@" > "$STUB_LOG"
printf '%s' "$DEVELOPER_DIR" > "$STUB_LOG.dev"
printf '%b' "$STUB_BUILD_OUTPUT"
exit "${STUB_BUILD_EXIT:-0}"
""",
    "xcrun": """
echo 'swift-driver version: 1.1 Apple Swift version 6.4.4 (swiftlang)'
""",
}


@pytest.fixture
def stubs(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in _STUBS.items():
        stub = bin_dir / name
        stub.write_text("#!/bin/sh\n" + body)
        stub.chmod(0o755)
    (tmp_path / "apps").mkdir()
    (tmp_path / "tmp").mkdir()
    return tmp_path


def _run(box, *args, caches=(KEY_27_3,), **extra):
    env = {
        "PATH": f"{box / 'bin'}:/bin",
        "HOME": str(box),
        "TMPDIR": str(box / "tmp"),
        "DARK_ARMY_XCODE_APPS": str(box / "apps"),
        "STUB_LOG": str(box / "build.log"),
        "STUB_CACHES": json.dumps([{"key": key} for key in caches]),
        "STUB_COMMITTED": "", "STUB_UNCOMMITTED": "", "STUB_UNTRACKED": "",
    }
    env.update(extra)
    return subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                          capture_output=True, text=True, timeout=60)


def _built(box) -> bool:
    return (box / "build.log").exists()


def _install_xcode(box, name, version, build) -> Path:
    contents = box / "apps" / name / "Contents"
    (contents / "Developer").mkdir(parents=True)
    with (contents / "version.plist").open("wb") as handle:
        plistlib.dump({"ProductBuildVersion": build}, handle)
    (contents / "Developer" / "version.txt").write_text(
        f"Xcode {version}\nBuild version {build}\n")
    return contents / "Developer"


def test_a_matching_xcode_builds_and_names_no_gap(stubs):
    done = _run(stubs)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "PHONE ARCHIVE: pass" in done.stdout
    assert "Xcode 27.3 (27C47)" in done.stdout and "Swift 6.4.4" in done.stdout
    assert "GAP:" not in done.stdout
    assert _built(stubs)


def test_a_different_runner_xcode_is_named_and_does_not_fail(stubs):
    done = _run(stubs, caches=(KEY_27_2,))
    assert done.returncode == 0
    assert ("GAP: GitHub builds with Xcode 27.2 (27B52), this Mac with 27.3 "
            "(27C47); a compiler fault there cannot show here") in done.stdout


def test_an_installed_xcode_with_the_runners_build_is_used(stubs):
    developer = _install_xcode(stubs, "Xcode-27.2.app", "27.2", "27B52")
    done = _run(stubs, caches=(KEY_27_2,))
    assert done.returncode == 0, done.stdout
    assert "GAP:" not in done.stdout
    assert "Xcode 27.2 (27B52)" in done.stdout
    assert (stubs / "build.log.dev").read_text() == str(developer)
    assert '"xcode-select"' not in SCRIPT.read_text()


@pytest.mark.parametrize("caches", [(), ("phone-dd-something-else",)],
                         ids=["no key", "malformed key"])
def test_an_unreadable_runner_xcode_is_said_to_be_unknown(stubs, caches):
    done = _run(stubs, caches=caches)
    assert done.returncode == 0
    assert "GAP: GitHub's Xcode is unknown" in done.stdout


def test_a_missing_gh_is_unknown_too(stubs):
    (stubs / "bin" / "gh").unlink()
    done = _run(stubs)
    assert done.returncode == 0
    assert "GAP: GitHub's Xcode is unknown" in done.stdout


def test_nothing_under_ios_skips(stubs):
    done = _run(stubs, "--since", "origin/main",
                STUB_COMMITTED="host/x.py\\0docs/deploy.md\\0")
    assert done.returncode == 0
    assert done.stdout.startswith("PHONE ARCHIVE: skip")
    assert not _built(stubs)


@pytest.mark.parametrize("extra", [
    {"STUB_COMMITTED": "ios/BobPhone/A.swift\\0"},
    {"STUB_COMMITTED": ".github/workflows/testflight.yml\\0"},
    {"STUB_UNCOMMITTED": "ios/BobPhone/A.swift\\0"},
    {"STUB_UNTRACKED": "ios/BobPhone/New.swift\\0"},
    {"STUB_BAD_REF": "1"},
], ids=["committed", "workflow", "uncommitted", "untracked", "unreadable ref"])
def test_a_phone_change_or_an_unreadable_ref_builds(stubs, extra):
    done = _run(stubs, "--since", "origin/main", **extra)
    assert done.returncode == 0, done.stdout
    assert "PHONE ARCHIVE: pass" in done.stdout
    assert _built(stubs)


def test_a_failed_build_exits_1_with_the_errors_and_the_pass(stubs):
    done = _run(stubs, STUB_BUILD_EXIT="65", STUB_BUILD_OUTPUT=(
        "CompileSwift\\nA.swift:3:1: error: found a leak\\n"
        "3.  While running pass #7 SILFunctionTransform CopyPropagation\\n"))
    assert done.returncode == 1
    assert "PHONE ARCHIVE: fail" in done.stdout
    assert "error: found a leak" in done.stdout
    assert "While running pass" in done.stdout


def test_no_xcode_at_all_exits_2(stubs):
    (stubs / "bin" / "xcodebuild").unlink()
    done = _run(stubs)
    assert done.returncode == 2
    assert "PHONE ARCHIVE: fail" in done.stdout


@pytest.mark.parametrize("code", ["0", "65"])
def test_the_temporary_folder_is_removed(stubs, code):
    _run(stubs, STUB_BUILD_EXIT=code)
    assert list((stubs / "tmp").iterdir()) == []


def _workflow_archive_words() -> list[str]:
    text = (REPO_ROOT / ".github" / "workflows" / "testflight.yml").read_text()
    step = text.split("- name: Archive\n", 1)[1]
    command = step.split("xcodebuild archive", 1)[1].split("\n\n", 1)[0]
    command = command.replace("\\\n", " ").replace("${{ github.run_number }}", "N")
    command = command.split("CURRENT_PROJECT_VERSION=", 1)[0]
    return ["archive"] + shlex.split(command)


def _without_paths(words):
    kept, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in ("-archivePath", "-derivedDataPath"):
            skip = True
        else:
            kept.append(word)
    return kept


def test_the_flags_are_the_workflows_own(stubs):
    _run(stubs)
    ran = (stubs / "build.log").read_text().splitlines()
    assert _without_paths(ran) == _without_paths(_workflow_archive_words())
    for flag in ("-archivePath", "-derivedDataPath"):
        path = ran[ran.index(flag) + 1]
        assert path.startswith(os.path.realpath(stubs / "tmp")) or \
            path.startswith(str(stubs / "tmp"))
