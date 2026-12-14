"""The taste canvas, as the daemon sees it.

A project that has run the `/taste` skill holds `taste/<slug>/index.html`, a
page of real values and rules. When a card that changes what people see is
started in such a project, the start prompt carries one line telling the agent
to read the page first (`docs/agent-pack.md`, *The taste skill*).

The canvas on disk, in the folder the terminal opens in, is the one truth read
here — never the knowledge note. `canvases` and `for_start` do blocking file
I/O and run on the executor; `touches_ui`, `handoff_line` and `made_in` are
pure.

A folder name written by an agent is prompt text, so only a name that passes
`SLUG_RE` (no spaces, newlines or leading `-`) is ever admitted.
"""

from __future__ import annotations

import os
import re
import stat

CANVAS_DIR = "taste"
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
MAX_CANVASES = 3
MAX_PLAN_BYTES = 256_000

#: Words in a plan's `Surfaces:` header that mean the card changes a screen.
UI_SURFACES = frozenset({
    "screen", "screens", "ui", "panel", "phone", "ios", "web", "frontend",
    "page", "pages", "widget", "widgets", "menu bar", "design",
})
UI_PATH_RE = re.compile(
    r"\.(tsx|jsx|vue|svelte|css|scss|sass|less|html|swift)$"
    r"|(^|/)(components|pages|app|views|styles|ui)/")

_SURFACES_RE = re.compile(r"^\s*-?\s*\*\*Surfaces:\*\*\s*(.*)$", re.IGNORECASE)
_TICKED_RE = re.compile(r"`([^`\n]+)`")
_MADE_RE = re.compile(r"taste/[a-z0-9][a-z0-9-]{0,47}/index\.html")


def canvases(folder: str) -> list:
    """The project-relative `taste/<slug>/index.html` paths under `folder`,
    sorted, at most `MAX_CANVASES`. Symlinks, non-regular files and anything
    whose real location is outside `folder` are ignored; `[]` on any error.
    Blocking."""
    try:
        base = os.path.realpath(folder)
        top = os.path.join(folder, CANVAS_DIR)
        if os.path.islink(top) or not os.path.isdir(top):
            return []
        found = []
        for name in sorted(os.listdir(top)):
            if not SLUG_RE.fullmatch(name):
                continue
            slug_dir = os.path.join(top, name)
            page = os.path.join(slug_dir, "index.html")
            if os.path.islink(slug_dir) or not os.path.isdir(slug_dir):
                continue
            try:
                mode = os.lstat(page).st_mode
            except OSError:
                continue
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                continue
            real = os.path.realpath(page)
            if not real.startswith(base.rstrip(os.sep) + os.sep):
                continue
            found.append(f"{CANVAS_DIR}/{name}/index.html")
            if len(found) >= MAX_CANVASES:
                break
        return found
    except (OSError, ValueError):
        return []


def touches_ui(plan_text: str, prompt_text: str = "") -> bool:
    """Whether the card changes something people see. Pure."""
    lines = str(plan_text or "").splitlines()
    for line in lines[:60]:
        match = _SURFACES_RE.match(line)
        if not match:
            continue
        for word in re.split(r"[|,/]", match.group(1)):
            if word.strip().lower() in UI_SURFACES:
                return True
        break
    if lines:
        in_table = False
        for line in lines:
            if line.startswith("## "):
                in_table = line.strip().lower() in (
                    "## files to change", "## new files")
                continue
            if in_table and line.lstrip().startswith("|"):
                for ticked in _TICKED_RE.findall(line):
                    if UI_PATH_RE.search(ticked.strip()):
                        return True
        return False
    for ticked in _TICKED_RE.findall(str(prompt_text or "")):
        if UI_PATH_RE.search(ticked.strip()):
            return True
    # An unplanned prompt names a path bare as often as in backticks.
    for token in re.split(r"\s+", str(prompt_text or "")):
        if "/" in token and UI_PATH_RE.search(token.strip("`'\".,;:()")):
            return True
    return False


def _read_plan(root: str, plan_path: str) -> str:
    """At most `MAX_PLAN_BYTES` of the plan, `""` on any failure. Blocking."""
    if not plan_path or not root:
        return ""
    path = plan_path if os.path.isabs(plan_path) else os.path.join(
        root, plan_path)
    try:
        real = os.path.realpath(path)
        base = os.path.realpath(root)
        if not real.startswith(base.rstrip(os.sep) + os.sep):
            return ""
        fd = os.open(real, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError):
        return ""
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return ""
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read(MAX_PLAN_BYTES).decode(
                "utf-8", errors="replace")
    except OSError:
        return ""
    finally:
        if fd >= 0:
            os.close(fd)


def for_start(folder: str, root: str, plan_path: str, prompt_text: str) -> list:
    """The canvases a Start should point at: `[]` when the project has none or
    the card does not change a screen. Blocking; the executor."""
    found = canvases(folder)
    if not found:
        return []
    text = _read_plan(root, str(plan_path or ""))
    return found if touches_ui(text, prompt_text) else []


def handoff_line(paths) -> str:
    """The one line a start prompt carries. `""` for no canvas. Pure."""
    paths = [str(p) for p in (paths or ())]
    if not paths:
        return ""
    return (
        f"Taste: this project has a taste canvas at {', '.join(paths)}. "
        "This card changes what people see, so read the canvas first — its "
        ":root values and header, then Palette, Fonts, Type scale, Signature, "
        "the elements this work needs and the Application piece. Copy the "
        "values as they are, reuse the pieces' CSS and keep every Rule and "
        "every Avoid line.")


def made_in(files) -> tuple:
    """`(count, "new" | "updated")` of the canvas pages in a work record's
    file rows; `(0, "")` when none. Pure."""
    count = 0
    new = False
    for row in files or ():
        if not isinstance(row, dict):
            continue
        if _MADE_RE.fullmatch(str(row.get("path") or "")):
            count += 1
            new = new or bool(row.get("new"))
    if not count:
        return 0, ""
    return count, ("new" if new else "updated")
