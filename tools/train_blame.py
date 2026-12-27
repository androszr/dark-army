#!/usr/bin/env python3
"""Which card of a merge train broke the tests (`docs/card-worktrees.md`,
*The merge train*).

A train is one merge commit per card, in a row on the main line's tip. Run by
`landing_check.py` inside one turn of the test queue, from the host's folder of
a checkout standing on the last of them:

    train_blame.py <main's tip> <pytest> <failed test>...

Each failed test runs alone on the last commit, and what fails again runs on
every commit before it, oldest first. The first commit it fails on is at fault.
Tests that pass alone blame nobody. The checkout is put back where it stood.

Stdlib only and Python 3.9-compatible, like `landing_check.py`.
"""
from __future__ import annotations

import os
import subprocess
import sys

#: pytest's own codes for "a test failed" and "a file could not be read". A
#: test an earlier commit does not have yet (4, 5) is not a failure there.
_RED = (1, 2)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE).stdout.decode().strip()


def cards(base: str, root: str = ".") -> list:
    """The train's merge commits, oldest first."""
    return _git("-C", root, "rev-list", "--first-parent", "--reverse",
                base + "..HEAD").split()


def touching(base: str, root: str, *folders: str) -> list:
    """The ones that change `folders`."""
    return [c for c in cards(base, root) if subprocess.run(
        ["git", "-C", root, "diff", "--quiet", c + "^1", c, "--", *folders]).returncode]


def blame(train: list, names: list, red) -> list:
    """The commits at fault, by `red(commit, name)`."""
    left = [n for n in names if red(train[-1], n)]
    found = []
    for commit in train[:-1] if left else ():
        broken = [n for n in left if red(commit, n)]
        if broken:
            found.append(commit)
            left = [n for n in left if n not in broken]
        if not left:
            return found
    return found + ([train[-1]] if left else [])


def main(argv: list) -> int:
    base, pytest, names = argv[0], argv[1], argv[2:]
    # Two commits checked out within a second must not share a compiled file.
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    stood = _git("rev-parse", "HEAD")
    top = _git("rev-parse", "--show-toplevel")
    at = [stood]

    def red(commit: str, name: str) -> bool:
        if at[0] != commit:
            _git("-C", top, "checkout", "-q", "--detach", commit)
            at[0] = commit
        print("train: %s on %s" % (name, commit[:8]), flush=True)
        return subprocess.run(
            [pytest, "-q", "-p", "no:cacheprovider", name], env=env,
            stdin=subprocess.DEVNULL).returncode in _RED

    try:
        found = blame(cards(base), names, red)
    finally:
        _git("-C", top, "checkout", "-q", "--detach", stood)
    for commit in found:
        print("merge check: at fault: %s" % commit, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
