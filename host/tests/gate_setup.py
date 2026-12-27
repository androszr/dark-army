"""Set-ups the tests of the build scripts share: a repository built once and
copied for each test, and quick answers to what a gate asks about this Mac's
Xcode."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest


def commit_all(repo: Path) -> Path:
    """Make `repo` a repository with one commit, fit to be copied. A copy
    keeps mtimes but not inodes or ctimes, so git is told to look at neither
    of those; no detached `git maintenance run` may race the copy, and the
    sample hooks are left out, which nothing reads. The person's own git
    settings play no part."""
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    for args in (["init", "-q", "--template=", "-b", "main", "."],
                 ["config", "core.trustctime", "false"],
                 ["config", "core.checkStat", "minimal"],
                 ["config", "maintenance.auto", "false"],
                 ["add", "-A", "-f"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"]):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True,
                       capture_output=True, text=True)
    return repo


def copy_repo(template: Path, target: Path) -> Path:
    """This test's own copy: what it does there reaches no other test."""
    shutil.copytree(template, target, symlinks=True)
    return target


#: What `gate.sh fingerprint` asks, and an answer of the same shape. Asking the
#: real tools took up to 0.3 s of processor time, twice in every gate run.
_ANSWERS = {
    "swift": {"--version": "stub swift 1.0"},
    "xcodebuild": {"-version": "Xcode 27.0"},
    "xcrun": {"simctl list runtimes": "iOS 27.0"},
}


@pytest.fixture(scope="module")
def quick_toolchain(tmp_path_factory):
    """These answers first on PATH; every other call reaches the real tool.
    A test's own stand-ins still come before them."""
    folder = tmp_path_factory.mktemp("toolchain")
    for name, answers in _ANSWERS.items():
        cases = "".join('  "%s") echo "%s"; exit 0 ;;\n' % each for each in answers.items())
        real = shutil.which(name)
        rest = 'exec "%s" "$@"' % real if real else "exit 127"
        stub = folder / name
        stub.write_text('#!/bin/sh\ncase "$*" in\n%sesac\n%s\n' % (cases, rest), encoding="utf-8")
        stub.chmod(0o755)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("PATH", "%s%s%s" % (folder, os.pathsep, os.environ["PATH"]))
        yield folder
