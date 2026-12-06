"""Versioned deploys — every Deploy is a numbered release with its notes.

The pure half (docs/deploy.md, *Versions*). A Deploy press decides the
project's **next version** before the run starts: the newest of the last
version Dark Army recorded for the project and the project's own highest
`vX.Y.Z` git tag, bumped — the minor number when cards are going out, the
patch number when only loose commits or files are. The deploy run gets one
more authorised step, `version`, ahead of the security check: write that
version's notes to `release.md` in the run folder and as the release
commit's body, and bump a root manifest's version field where the project
keeps one. No notes file goes into the repository. When the run's push step reads `done`, the
daemon records the release here — project, version, moment, the notes —
and both clients list it under Deploy as the project's release history.

Never a tag: tagging stays a person's verb (CLAUDE.md). The version is
digits Dark Army composed; no board text goes into a step. The notes come
back from the run folder, where the assistant wrote them, and are bounded
and stripped of control characters before they are kept.

Pure: stdlib only, no git and no I/O beyond the JSON load and save helpers
the daemon calls. The saved shape is forward-compatible: unknown keys are
ignored on read, a damaged file reads as empty.
"""

from __future__ import annotations

import json
import re
import time
from typing import Iterable, Optional

#: The step id the deploy run reports on.
STEP_ID = "version"
#: The notes file the run writes into its own folder.
NOTES_NAME = "release.md"
#: A first release, for a project with no recorded version and no tag.
FIRST_VERSION = "0.1.0"

#: How many releases the file keeps, newest first.
MAX_KEPT = 300
#: How many releases the snapshot publishes, across all projects.
MAX_SHOWN = 40
#: Bounds on what is kept of a run's notes.
MAX_NOTES = 12
MAX_NOTE_CHARS = 200

_VERSION_RE = re.compile(r"\Av?(\d{1,6})\.(\d{1,6})\.(\d{1,6})\Z")
_BULLET_RE = re.compile(r"\A\s*(?:[-*•]|\d{1,2}[.)])\s+(.*\S)\s*\Z")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def parse_version(text) -> Optional[tuple]:
    m = _VERSION_RE.match(str(text or "").strip())
    if not m:
        return None
    return tuple(int(g) for g in m.groups())


def fmt(version: tuple) -> str:
    return ".".join(str(int(n)) for n in version)


def highest(versions: Iterable) -> Optional[tuple]:
    parsed = [v for v in (parse_version(x) for x in versions or ()) if v]
    return max(parsed) if parsed else None


def next_version(last: Optional[str], tags: Iterable = (),
                 has_cards: bool = True) -> str:
    """The version this deploy will carry. The newest of the last recorded
    release and the project's own highest `vX.Y.Z` tag, bumped: the minor
    number when cards go out (features and fixes worth a line each), the
    patch number when only loose commits or files do. With neither, the
    first release is `FIRST_VERSION`."""
    base = highest([last or ""] + list(tags or ()))
    if base is None:
        return FIRST_VERSION
    major, minor, patch = base
    if has_cards:
        return fmt((major, minor + 1, 0))
    return fmt((major, minor, patch + 1))


def step(version: str, day: str) -> dict:
    """The deploy run's `version` step. `version` is digits and dots Dark
    Army composed and `day` an ISO date; nothing from the board is in it."""
    if parse_version(version) is None:
        raise ValueError("not a version")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day or ""):
        raise ValueError("not a date")
    return {
        "id": STEP_ID,
        "label": f"Version {version}",
        "how": (
            f"this deploy is version {version} ({day}). From the commits and "
            f"files going out, write release notes: one bullet per change, in "
            f"plain words a person who uses the project understands, at most "
            f"{MAX_NOTES} bullets, one `- ` line each, to {NOTES_NAME} in the "
            f"run folder. Where the repository root keeps its own version "
            f"field — package.json `version`, pyproject.toml `[project] "
            f"version`, Cargo.toml `[package] version` or a VERSION file — set "
            f"it to {version} (the security step reads it and the commit "
            f"includes it); leave every other version alone, and never create "
            f"a git tag. The commit message starts `Release {version}: ` and "
            f"its body is the same bullets"),
    }


def clean_note(text) -> str:
    out = _CONTROL_RE.sub(" ", str(text or "")).strip()
    out = re.sub(r"\s+", " ", out)
    if len(out) > MAX_NOTE_CHARS:
        out = out[:MAX_NOTE_CHARS - 1].rstrip() + "…"
    return out


def parse_notes(text) -> list:
    """The bullets of a run's `release.md`, bounded and cleaned. Lines that
    are not bullets (a heading, a blank) are skipped."""
    out = []
    for line in str(text or "").splitlines():
        m = _BULLET_RE.match(line)
        if not m:
            continue
        note = clean_note(m.group(1))
        if note:
            out.append(note)
        if len(out) >= MAX_NOTES:
            break
    return out


def released(run: Optional[dict]) -> bool:
    """A deploy run that carried a version and whose push step reads done."""
    if not isinstance(run, dict) or not run.get("release_version"):
        return False
    for line in run.get("ledger") or ():
        if isinstance(line, dict) and line.get("id") == "push":
            return str(line.get("status") or "") == "done"
    return False


# --- the saved ledger --------------------------------------------------------

def empty() -> dict:
    return {"releases": []}


def parse(raw) -> dict:
    out = empty()
    rows = raw.get("releases") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        version = str(row.get("version") or "")
        if parse_version(version) is None:
            continue
        try:
            at = float(row.get("at") or 0.0)
        except (TypeError, ValueError):
            continue
        notes = row.get("notes") if isinstance(row.get("notes"), list) else []
        out["releases"].append({
            "root": str(row.get("root") or ""),
            "project": str(row.get("project") or ""),
            "version": version,
            "at": at,
            "run_id": str(row.get("run_id") or ""),
            "notes": [clean_note(n) for n in notes[:MAX_NOTES] if clean_note(n)],
        })
    return out


def load(path) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return parse(json.load(fh))
    except (OSError, ValueError):
        return empty()


def last_version(state: dict, root: str) -> Optional[str]:
    """The newest version recorded for `root`, or None."""
    best = highest(r["version"] for r in (state or empty())["releases"]
                   if r.get("root") == root)
    return fmt(best) if best else None


def has_run(state: dict, run_id: str) -> bool:
    return bool(run_id) and any(r.get("run_id") == run_id
                                for r in (state or empty())["releases"])


def record(state: dict, *, root: str, project: str, version: str,
           run_id: str, notes: list, at: Optional[float] = None) -> tuple:
    """`(state, changed)` with one release added — never twice for a run."""
    state = parse(state)
    if has_run(state, run_id) or parse_version(version) is None:
        return state, False
    row = {"root": str(root), "project": str(project), "version": version,
           "at": float(time.time() if at is None else at),
           "run_id": str(run_id),
           "notes": [clean_note(n) for n in (notes or ())[:MAX_NOTES]
                     if clean_note(n)]}
    rows = [row] + state["releases"]
    rows.sort(key=lambda r: -r["at"])
    state["releases"] = rows[:MAX_KEPT]
    return state, True


def section(state: dict) -> dict:
    """The board snapshot's `releases`: the newest releases across projects,
    each `{project, root, version, at, notes}`."""
    rows = (state or empty())["releases"][:MAX_SHOWN]
    return {"available": True,
            "releases": [{k: r[k] for k in ("project", "root", "version",
                                            "at", "notes")} for r in rows]}
