"""What project is this session *in*?

The panel's first grouping level is the project. The answer comes from the
enrolment ledger — a person pointed Dark Army at a folder and let it watch —
never from an editor: no lock files, no subprocess, no `git`, no network. This
runs inside the agents snapshot every few seconds.

The ladder, in order:

0. **An enrolled project folder containing the cwd.** The project's *own folder
   name* wins, longest root first, so nested enrolled roots resolve to the inner
   one. A card's worktree lives at `<root>/.worktrees/card-<id8>/`, inside its
   checkout, so it resolves to the checkout's name with no special case.
0b. **A scratchpad path mangling an enrolled root.** Claude Code puts a
   session's scratchpad under `<temp>/claude-<uid>/<mangled-project-path>/<uuid>/`,
   which says which repo it is for. Matched by re-mangling each enrolled root
   (`/` → `-`) and comparing, never by decoding the segment: `-` → `/` is
   ambiguous the moment a directory name contains a hyphen.
1. **Claude Code's own project root**, from the statusline payload
   (`workspace.project_dir` / `workspace.git_worktree`), already shipped in
   every row's `metrics`.
2. **`basename(cwd)`** — so a session outside every enrolled project, such as
   one started by hand in an editor's terminal, still gets a label.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from . import enrollment

logger = logging.getLogger(__name__)


def _contains(folder: str, cwd: str) -> bool:
    """Is `cwd` inside `folder`? Component-aware — `/a/bo` does not contain
    `/a/bob`, which a bare `startswith` would happily claim."""
    return cwd == folder or cwd.startswith(folder + os.sep)


def _mangled_segments(cwd: str) -> list:
    """The `-`-prefixed path segments a scratchpad path carries its origin in."""
    return [s for s in cwd.split(os.sep) if s.startswith("-")]


def _by_enrolled_scratchpad(cwd: str) -> str:
    """A scratchpad path's mangled origin matched against the enrolment
    ledger, answering with the enrolled folder's own basename.

    Deliberately reads `enrollment.enrolled_roots()` and never the ledger's
    admission helper — see `enrollment.enrolled_label`'s docstring for why
    naming must not ride the symbol the test suite patches.
    """
    segments = _mangled_segments(cwd)
    if not segments:
        return ""
    try:
        roots = enrollment.enrolled_roots()
    except Exception:  # a ledger that cannot be read names nothing
        return ""
    best = ""
    for root in roots:
        if root.replace(os.sep, "-") in segments and len(root) > len(best):
            best = root
    return os.path.basename(best.rstrip(os.sep)) if best else ""


def _from_metrics(metrics: Optional[dict]) -> str:
    if not isinstance(metrics, dict):
        return ""
    for key in ("project_dir", "git_worktree"):
        value = metrics.get(key)
        if isinstance(value, str) and value.strip():
            return os.path.basename(value.rstrip(os.sep))
    return ""


def project_label(cwd: str, metrics: Optional[dict] = None, fallback: str = "") -> str:
    """The project this session belongs to. See the module docstring for the ladder.

    `fallback` is whatever the row already carried — used when there is no cwd
    at all (a background agent the reconciler knows only by name), so this can
    never make a row *less* labelled than it was.
    """
    if not isinstance(cwd, str) or not cwd:
        return fallback

    cwd = str(Path(cwd)).rstrip(os.sep) or os.sep
    return (
        enrollment.enrolled_label(cwd)
        or _by_enrolled_scratchpad(cwd)
        or _from_metrics(metrics)
        or os.path.basename(cwd)
        or fallback
    )
