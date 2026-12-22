#!/usr/bin/env python3
"""phone_archive_check.py: build the phone app for release before it is pushed.

    python3 tools/suite_lock.py -- python3 tools/phone_archive_check.py [--since REF]

Runs the archive command of `.github/workflows/testflight.yml`'s Archive step
(Release, signing off) and uploads nothing, then says whether this Mac's
Xcode is the one GitHub builds with. The phone tests build Debug, which skips
the optimiser, so without this a Release-only failure is first seen after the
push (`docs/deploy.md`, *When GitHub goes red*).

`--since REF` builds only when `ios/` or `testflight.yml` changed since REF,
committed or not; a REF that cannot be read builds.

Prints `PHONE ARCHIVE: pass|fail|skip` and, for a build, a `GAP:` line when
the two Xcode versions differ or GitHub's is unknown. A gap never changes the
exit code. Exit 0 pass or skip, 1 the app did not build, 2 it could not run.

Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ".github/workflows/testflight.yml"
APPS_ENV = "DARK_ARMY_XCODE_APPS"
BUILD_TIMEOUT = 45 * 60
ERROR_LINES = 10
_CACHE_KEY = re.compile(
    r"\Aphone-dd-Xcode-(\d+(?:\.\d+)*)-Build-version-([0-9A-Za-z]+)--")

#: The workflow's Archive step, less the archive path and the build number;
#: `test_phone_archive_check.py` holds the two equal.
ARCHIVE_ARGS = (
    "archive",
    "-project", "ios/BobPhone.xcodeproj",
    "-scheme", "BobPhone",
    "-configuration", "Release",
    "-destination", "generic/platform=iOS",
    "-skipPackagePluginValidation",
    "CODE_SIGNING_ALLOWED=NO",
    "CODE_SIGNING_REQUIRED=NO",
    "CODE_SIGN_IDENTITY=-",
)


def _output(argv: List[str], env=None, timeout: float = 60) -> Optional[str]:
    """A command's stdout, or None when it is missing, slow or fails."""
    try:
        done = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def changed_paths(since: str) -> Optional[List[str]]:
    """Paths changed since `since`, committed, uncommitted or untracked;
    None when git cannot say."""
    if since.startswith("-"):
        return None
    paths: List[str] = []
    for argv in (
        ["git", "diff", "--name-only", "-z", "--no-renames", since, "HEAD", "--"],
        ["git", "diff", "--name-only", "-z", "--no-renames", "HEAD", "--"],
        ["git", "ls-files", "-z", "--others", "--exclude-standard"],
    ):
        raw = _output(argv)
        if raw is None:
            return None
        paths += [p for p in raw.split("\0") if p]
    return paths


def touches_the_phone(paths: List[str]) -> bool:
    return any(p.startswith("ios/") or p == WORKFLOW for p in paths)


def runner_xcode() -> Optional[Tuple[str, str]]:
    """(version, build) of the Xcode GitHub's phone job last built with, read
    from its newest DerivedData cache key; None when that cannot be told."""
    raw = _output(["gh", "cache", "list", "--key", "phone-dd-", "--sort",
                   "created_at", "--order", "desc", "--limit", "1",
                   "--json", "key"], timeout=30)
    try:
        key = json.loads(raw or "")[0]["key"]
        found = _CACHE_KEY.match(key)
    except (ValueError, LookupError, TypeError):
        return None
    return (found.group(1), found.group(2)) if found else None


def selected_xcode(env) -> Optional[Tuple[str, str]]:
    raw = _output(["xcodebuild", "-version"], env=env)
    version = re.search(r"^Xcode (\S+)", raw or "", re.MULTILINE)
    build = re.search(r"^Build version (\S+)", raw or "", re.MULTILINE)
    if not version or not build:
        return None
    return version.group(1), build.group(1)


def installed_developer_dir(build: str) -> Optional[str]:
    """The developer folder of an installed Xcode with this build."""
    apps = Path(os.environ.get(APPS_ENV) or "/Applications")
    for app in sorted(apps.glob("Xcode*.app")):
        try:
            with (app / "Contents" / "version.plist").open("rb") as handle:
                found = plistlib.load(handle).get("ProductBuildVersion")
        except (OSError, ValueError, AttributeError,
                plistlib.InvalidFileException):
            continue
        if found == build:
            return str(app / "Contents" / "Developer")
    return None


def choose_xcode(runner):
    """(environment, (version, build) or None). GitHub's own Xcode through
    `DEVELOPER_DIR` when one is installed, else the selected one; never
    `xcode-select -s`, which changes the whole Mac."""
    env = dict(os.environ)
    selected = selected_xcode(env)
    if runner and (selected is None or selected[1] != runner[1]):
        developer = installed_developer_dir(runner[1])
        if developer:
            other = dict(env, DEVELOPER_DIR=developer)
            found = selected_xcode(other)
            if found:
                return other, found
    return env, selected


def gap_line(runner, local) -> str:
    if runner is None:
        return "GAP: GitHub's Xcode is unknown"
    if runner[1] == local[1]:
        return ""
    return (f"GAP: GitHub builds with Xcode {runner[0]} ({runner[1]}), this "
            f"Mac with {local[0]} ({local[1]}); a compiler fault there cannot "
            "show here")


def archive(env, folder: str) -> Tuple[int, str]:
    """(exit code, combined output) of the unsigned Release archive."""
    argv = ["xcodebuild", *ARCHIVE_ARGS,
            "-archivePath", os.path.join(folder, "BobPhone.xcarchive"),
            "-derivedDataPath", os.path.join(folder, "derived")]
    log = os.path.join(folder, "build.log")
    with open(log, "wb") as out:
        code = subprocess.run(argv, cwd=ROOT, env=env, stdout=out,
                              stderr=subprocess.STDOUT,
                              timeout=BUILD_TIMEOUT).returncode
    with open(log, encoding="utf-8", errors="replace") as handle:
        return code, handle.read()


def failure_lines(text: str) -> List[str]:
    lines = text.splitlines()
    errors = [line for line in lines if "error:" in line][:ERROR_LINES]
    passes = [line for line in lines if "While running pass" in line][:3]
    return (errors + passes) or lines[-ERROR_LINES:]


def _stop(signum, frame) -> None:
    # So a stopped run still removes its temporary folder.
    raise SystemExit(2)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--since", metavar="REF")
    args = parser.parse_args(argv)
    signal.signal(signal.SIGTERM, _stop)

    if args.since:
        paths = changed_paths(args.since)
        if paths is not None and not touches_the_phone(paths):
            print("PHONE ARCHIVE: skip — nothing under ios/ and no change to "
                  "testflight.yml")
            return 0

    runner = runner_xcode()
    env, local = choose_xcode(runner)
    if local is None:
        print("PHONE ARCHIVE: fail — could not run: `xcodebuild -version` "
              "did not name an Xcode")
        return 2
    swift = re.search(r"Swift version (\S+)",
                      _output(["xcrun", "swift", "--version"], env=env) or "")
    used = (f"Xcode {local[0]} ({local[1]}), Swift "
            f"{swift.group(1) if swift else 'unknown'}")
    try:
        with tempfile.TemporaryDirectory(prefix="phone-archive-") as folder:
            code, text = archive(env, folder)
    except (OSError, subprocess.SubprocessError) as err:
        print(f"PHONE ARCHIVE: fail — could not run with {used}: "
              f"{type(err).__name__}")
        return 2
    print(f"PHONE ARCHIVE: {'pass' if code == 0 else 'fail'} — {used}")
    gap = gap_line(runner, local)
    if gap:
        print(gap)
    if code != 0:
        for line in failure_lines(text):
            print(line)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
