"""Has anything git records moved in this repository? — without asking git.

`fingerprint(root)` is a tuple of modification stamps of the files and
folders git rewrites whenever a ref, the checked-out branch, the remotes or a
fetch moves: `HEAD`, `logs/HEAD`, `packed-refs`, `FETCH_HEAD`, `ORIG_HEAD`,
`config`, and every folder under `refs/` (a ref is written as `x.lock` and
renamed into place, which stamps its folder). Two equal fingerprints mean the
branch, its commits, the upstream, the tags, the branches and the remotes are
what they were. It says nothing about the working tree — uncommitted edits
never touch `.git` — so a caller that shows a dirty count still asks
`git status` for that.

Used by the Deploy reading (`daemon_deploy.py`), which otherwise asked git
~ten questions per enrolled project every twenty seconds: the CPU ledger
(`cpu_watch.py`) measured ~300 git processes a minute from that one sweep.
Reads only `stat`; never raises; `None` when the repository cannot be read,
which a caller treats as "changed".
"""

from __future__ import annotations

import os
import re
from typing import Optional

_GITDIR_FILES = ("HEAD", "logs/HEAD", "ORIG_HEAD", "index.lock")
_COMMON_FILES = ("packed-refs", "FETCH_HEAD", "config", "logs/refs")
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
#: A runaway refs tree is not walked forever; past this many folders the
#: fingerprint gives up and says "changed" every time.
MAX_REF_DIRS = 2000


def git_dirs(root: str) -> Optional[tuple[str, str]]:
    """(gitdir, commondir) for a checkout or a linked worktree."""
    dotgit = os.path.join(root, ".git")
    try:
        if os.path.isdir(dotgit):
            gitdir = dotgit
        else:
            with open(dotgit, encoding="utf-8") as fh:
                line = fh.read(4096).strip()
            if not line.startswith("gitdir:"):
                return None
            gitdir = line[len("gitdir:"):].strip()
            if not os.path.isabs(gitdir):
                gitdir = os.path.normpath(os.path.join(root, gitdir))
        common = gitdir
        cfile = os.path.join(gitdir, "commondir")
        if os.path.isfile(cfile):
            with open(cfile, encoding="utf-8") as fh:
                rel = fh.read(4096).strip()
            common = os.path.normpath(os.path.join(gitdir, rel))
        return gitdir, common
    except (OSError, ValueError):
        return None


def branch_tip(root: str, branch: str) -> str:
    """The commit `branch` stands on, off git's own files: the ref, then
    `packed-refs`. No git process. `""` when it cannot be read."""
    dirs = git_dirs(root) if root else None
    if dirs is None or not branch or ".." in branch.split("/"):
        return ""
    name = "refs/heads/" + branch
    try:
        try:
            with open(os.path.join(dirs[1], name), encoding="utf-8") as fh:
                found = fh.read(100).strip()
        except FileNotFoundError:
            with open(os.path.join(dirs[1], "packed-refs"),
                      encoding="utf-8") as fh:
                found = next((line.split(" ")[0] for line in fh
                              if line.rstrip("\n").endswith(" " + name)), "")
    except (OSError, ValueError):
        return ""
    return found if _SHA.fullmatch(found) else ""


def _stamp(path: str):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def fingerprint(root: str) -> Optional[tuple]:
    dirs = git_dirs(root)
    if dirs is None:
        return None
    gitdir, common = dirs
    parts: list = [gitdir]
    for name in _GITDIR_FILES:
        parts.append(_stamp(os.path.join(gitdir, name)))
    for name in _COMMON_FILES:
        parts.append(_stamp(os.path.join(common, name)))
    refs = os.path.join(common, "refs")
    seen = 0
    for here, subdirs, _files in os.walk(refs):
        subdirs.sort()
        seen += 1
        if seen > MAX_REF_DIRS:
            return None
        parts.append((here, _stamp(here)))
    return tuple(parts)
