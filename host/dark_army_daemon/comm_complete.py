"""The chat composer's `/` and `@` completion — the Mac half.

`GET /api/comm/complete?session=<id>&kind=slash|file&q=<typed>` (loopback,
desk token). The panel's composer raises a popover when a line starts with
`/` or a word starts with `@`; this module says what goes in it.

**The folder is the daemon's own.** It is the working folder of the session
record the daemon already holds (`Daemon.comm_complete`); the request names
no path, so no client can aim the walk elsewhere. A working folder that is
the home folder, a folder holding it or `/` is refused in words
(`image_preview.project_root`'s rule, by identity on disk): the walk never
starts from there. Nothing in an answer is a folder of the Mac — slash
entries carry a name and a one-line description, file entries a path
relative to the working folder — and nothing is put on a snapshot.

``slash`` lists the session project's `.claude/skills/*/SKILL.md` and
`.claude/commands/*.md`, the person's `~/.claude/skills` and
`~/.claude/commands`, and Claude Code's built-in commands. ``file`` walks the
working folder breadth first, bounded in depth and in entries looked at,
never entering `IGNORED_DIRS`, hidden folders or a symlinked folder, and
matches the typed text fuzzily on path segments.
"""

from __future__ import annotations

import itertools
import logging
import os
import re
from pathlib import Path

from . import image_preview

logger = logging.getLogger("dark-army")

KINDS = ("slash", "file")
#: Rows in an answer: the popover draws no more.
MAX_RESULTS = 8
#: Typed text beyond this is not a completion.
QUERY_MAX_CHARS = 200
#: The walk's bounds: folders deep, and directory entries looked at.
MAX_DEPTH = 6
MAX_ENTRIES = 6000
#: Folders never entered.
IGNORED_DIRS = frozenset({
    ".git", "node_modules", ".venv", "venv", "build", ".build", "dist",
    "__pycache__", "Pods", "DerivedData", "target", ".next", ".gradle",
    ".cache", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache"})
#: A skill or command file read no further than this.
FILE_READ_BYTES = 8192
DESCRIPTION_MAX_CHARS = 120

HOME_REFUSAL = ("completion lists no files from the home folder, a folder "
                "holding it or one that is gone — open a session inside a "
                "project")

#: Claude Code's built-in commands, name and what it does.
BUILTINS = (
    ("/clear", "Clear the conversation"),
    ("/compact", "Summarise the conversation to free context"),
    ("/model", "Choose the model"),
    ("/cost", "Show what this session has cost"),
    ("/review", "Review a pull request"),
    ("/init", "Write a CLAUDE.md for this project"),
    ("/help", "Show what Claude Code can do"),
    ("/config", "Open the settings"),
    ("/memory", "Edit the memory files"),
    ("/resume", "Resume an earlier conversation"),
    ("/status", "Show the version, account and model"),
    ("/permissions", "Change what Claude may do unasked"),
    ("/agents", "Manage the subagents"),
    ("/mcp", "Manage the MCP servers"),
    ("/doctor", "Check the installation"),
    ("/login", "Sign in"),
    ("/logout", "Sign out"),
)

_FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)


def refusal(cwd: str, *, home: Path | None = None) -> str:
    """The sentence that turns a working folder away, or ``""``."""
    if image_preview.project_root(cwd, home=home) is None:
        return HOME_REFUSAL
    return ""


def _clip(text: str) -> str:
    text = " ".join(str(text or "").split())
    if len(text) > DESCRIPTION_MAX_CHARS:
        text = text[:DESCRIPTION_MAX_CHARS - 1].rstrip() + "…"
    return text


def _read_head(path: Path) -> str:
    try:
        with open(path, "rb") as handle:
            return handle.read(FILE_READ_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""


def _frontmatter(text: str) -> dict:
    """The top-level ``key: value`` lines of a leading `---` block."""
    found = _FRONT.match(text)
    out: dict = {}
    if not found:
        return out
    for line in found.group(1).splitlines():
        if line[:1] in (" ", "\t", "#") or ":" not in line:
            continue
        key, _, value = line.partition(":")
        value = value.strip().strip("\"'")
        if value and value not in (">", "|", ">-", "|-"):
            out.setdefault(key.strip().lower(), value)
    return out


def _first_line(text: str) -> str:
    body = _FRONT.sub("", text, count=1)
    for line in body.splitlines():
        line = line.strip().lstrip("#").strip()
        if line:
            return line
    return ""


def _skills(folder: Path) -> list:
    out = []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name)
    except OSError:
        return out
    for entry in entries[:400]:
        if entry.name.startswith("."):
            continue
        skill = entry / "SKILL.md"
        # A regular file only: a FIFO there would hang the executor thread.
        if not skill.is_file():
            continue
        head = _read_head(skill)
        if not head:
            continue
        front = _frontmatter(head)
        name = front.get("name") or entry.name
        out.append(("/" + str(name).strip().lstrip("/"),
                    _clip(front.get("description") or _first_line(head))))
    return out


def _commands(folder: Path) -> list:
    out = []
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name)
    except OSError:
        return out
    for entry in entries[:400]:
        if entry.name.startswith(".") or entry.suffix != ".md" or not entry.is_file():
            continue
        head = _read_head(entry)
        front = _frontmatter(head)
        out.append(("/" + entry.stem,
                    _clip(front.get("description") or _first_line(head))))
    return out


def slash_entries(cwd: str, *, home: Path | None = None) -> list:
    """Every ``(name, description)`` a `/` can name here, project first,
    then the person's own, then the built-ins; a name once, its first
    holder keeping it."""
    home = home or Path.home()
    found: list = []
    if cwd and not refusal(cwd, home=home):
        base = Path(cwd).resolve() / ".claude"
        found += _skills(base / "skills") + _commands(base / "commands")
    mine = home / ".claude"
    found += _skills(mine / "skills") + _commands(mine / "commands")
    found += list(BUILTINS)
    seen: set = set()
    out = []
    for name, detail in found:
        if name in seen:
            continue
        seen.add(name)
        out.append((name, detail))
    return out


def _slash_rank(name: str, q: str):
    low = name.lower().lstrip("/")
    if not q:
        return (0, 0)
    if low.startswith(q):
        return (0, len(low))
    if q in low:
        return (1, low.index(q))
    it = iter(low)
    if all(ch in it for ch in q):
        return (2, len(low))
    return None


def _segment_rank(parts: list, segs: list):
    """How well ``parts`` (a path's lower-cased segments) answers ``segs``
    (the typed text's): each typed segment must open a later segment than
    the one before it. ``None`` when it does not."""
    at = 0
    gaps = 0
    for i, seg in enumerate(segs):
        if not seg:
            continue
        last = i == len(segs) - 1
        hit = None
        for j in range(at, len(parts)):
            part = parts[j]
            if part.startswith(seg) or (last and seg in part):
                hit = j
                break
        if hit is None:
            return None
        gaps += hit - at
        at = hit + 1
    return gaps


def walk(root: Path, q: str) -> list:
    """Paths under ``root``, relative, best match first, at most
    `MAX_RESULTS`; a folder reads with a trailing ``/``."""
    q = q.strip().lower()
    segs = [s for s in q.split("/")] if q else []
    hits: list = []
    looked = 0
    level = [("", root)]
    depth = 0
    while level and depth <= MAX_DEPTH and looked < MAX_ENTRIES:
        following: list = []
        for rel, folder in level:
            try:
                with os.scandir(folder) as scan:
                    # Read no more than the walk may still look at, then
                    # sort: one huge flat folder must not cost a full listing.
                    entries = sorted(
                        itertools.islice(scan, max(0, MAX_ENTRIES - looked) + 1),
                        key=lambda e: e.name)
            except OSError:
                continue
            for entry in entries:
                looked += 1
                if looked > MAX_ENTRIES:
                    break
                name = entry.name
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                path = f"{rel}{name}"
                if is_dir:
                    if name in IGNORED_DIRS or name.startswith("."):
                        continue
                    following.append((path + "/", Path(entry.path)))
                    path += "/"
                elif name.startswith(".") and name not in (".env.example",):
                    # Hidden files stay out of an answer: `.env`, keys.
                    continue
                parts = [p.lower() for p in path.rstrip("/").split("/")]
                gaps = _segment_rank(parts, segs) if segs else 0
                if gaps is None:
                    continue
                based = bool(segs and segs[-1] and parts[-1].startswith(segs[-1]))
                hits.append((0 if based else 1, gaps, depth, len(path), path))
        level = following
        depth += 1
    hits.sort()
    return [h[-1] for h in hits[:MAX_RESULTS]]


def complete(kind: str, cwd: str, q: str, *, home: Path | None = None) -> dict:
    """The answer body: ``{"kind", "items": [{"name", "detail"}], "reason"}``
    — ``reason`` is words when nothing may be listed, else absent."""
    q = str(q or "")[:QUERY_MAX_CHARS]
    if kind == "slash":
        low = q.strip().lower().lstrip("/")
        ranked = []
        for index, (name, detail) in enumerate(slash_entries(cwd, home=home)):
            rank = _slash_rank(name, low)
            if rank is not None:
                ranked.append((rank, index, name, detail))
        # Best match first; among equals the project's, then the person's,
        # then the built-ins, in the order `slash_entries` lists them.
        ranked.sort(key=lambda r: r[:2])
        return {"kind": kind, "items": [
            {"name": n, "detail": d} for _, _, n, d in ranked[:MAX_RESULTS]]}
    why = refusal(cwd, home=home)
    if why:
        return {"kind": kind, "items": [], "reason": why}
    root = Path(cwd).resolve()
    return {"kind": kind, "items": [
        {"name": p, "detail": ""} for p in walk(root, q.lstrip("@"))]}
