# host/dark_army_daemon/new_project.py
"""A new project, made from one sentence in Comm.

Lead Agents' `dark_army_create_project` lands here through
`BoardVerbsMixin.create_project`: a folder beside the person's other projects,
then `enrollment.enroll` (which also starts git and makes the first commit),
then the agent pack — installed by the menu-bar app, which owns the pack
ledger — and a one-sentence purpose in the project's knowledge notes.

This module is the pure half: where new projects go, what a name may be, and
making the folder. It writes one directory and nothing else; the enrolment,
the pack and the note are the daemon's and the app's.

**The folder is bounded.** A new project is made only *directly inside* the
projects folder, under a slug name, never over something that exists, and
never when the projects folder is `/` or the home folder itself — a
`create_project` that could name any path would be a general "make a folder
anywhere" door for whoever reaches the channel.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from pathlib import Path
from typing import Iterable, Optional

#: A project's folder name: lower-case letters, digits and single dashes,
#: starting with a letter, 2–40 characters. No dots (no `..`, no hidden
#: folder), no slashes, no spaces — one path component a terminal never has
#: to quote.
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
NAME_MIN = 2
NAME_MAX = 40

#: The pack profile ids a sentence may name. The menu-bar app re-checks
#: against the profiles it actually has (`pack_render.valid_profile_id`);
#: this is the shape check that keeps junk off the wire.
PROFILE_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}$")
#: A mix joins kinds with `+`. Past either bound it is refused, never cut:
#: a cut mix could name a different, valid one.
PROFILE_MAX_KINDS = 8
PROFILE_MAX_CHARS = 330

NAME_REFUSAL = ("a project name is 2–40 characters of lower-case letters, "
                "digits and dashes, starting with a letter (for example "
                "model-trains-2)")
EXISTS_REFUSAL = "a folder with that name already exists there — pick another name"
NO_FOLDER_REFUSAL = ("Dark Army does not know where your projects live yet — "
                     "enrol one project first, or set the projects folder")
UNSAFE_FOLDER_REFUSAL = ("the projects folder is your home folder or the whole "
                         "disk — set a projects folder inside it first")
PROFILE_REFUSAL = "that is not an agent pack profile name"


def normalise_name(name) -> str:
    """The name as typed, trimmed and lower-cased; spaces and underscores
    become dashes so "Model Trains 2" reads as `model-trains-2`."""
    text = str(name or "").strip().lower()
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return text


def check_name(name) -> tuple:
    """`(slug, "")` or `("", refusal)`."""
    slug = normalise_name(name)
    if not (NAME_MIN <= len(slug) <= NAME_MAX) or not NAME_RE.match(slug):
        return "", NAME_REFUSAL
    return slug, ""


def check_profile(profile) -> tuple:
    """`(profile, "")`, `("", "")` for none, or `("", refusal)`."""
    text = str(profile or "").strip().lower()
    if not text:
        return "", ""
    parts = text.split("+")
    if (len(text) > PROFILE_MAX_CHARS or len(parts) > PROFILE_MAX_KINDS
            or not all(PROFILE_RE.fullmatch(part) for part in parts)):
        return "", PROFILE_REFUSAL
    return text, ""


def _real(path: str) -> str:
    try:
        return os.path.realpath(os.path.expanduser(str(path)))
    except (OSError, ValueError):
        return ""


def default_projects_folder(enrolled_roots: Iterable[str],
                            home: Optional[str] = None) -> str:
    """The parent folder holding the most enrolled projects, or ``""``.

    A tie goes to the folder named first in sorted order, so the answer is
    stable from one call to the next. A parent that is the home folder or
    `/` is never an answer: a project there would sit loose in the home
    folder, which is exactly what `UNSAFE_FOLDER_REFUSAL` turns away.
    """
    home_real = _real(home if home is not None else str(Path.home()))
    parents = Counter()
    for root in enrolled_roots or ():
        real = _real(root)
        if not real:
            continue
        parent = os.path.dirname(real)
        if not parent or parent == os.sep or parent == home_real:
            continue
        parents[parent] += 1
    if not parents:
        return ""
    best = max(parents.values())
    return sorted(p for p, n in parents.items() if n == best)[0]


def resolve_projects_folder(override: str, enrolled_roots: Iterable[str],
                            home: Optional[str] = None) -> str:
    """The person's chosen folder when set, else the inferred default."""
    chosen = str(override or "").strip()
    if chosen:
        return _real(chosen)
    return default_projects_folder(enrolled_roots, home)


def make_folder(folder: str, name: str, home: Optional[str] = None) -> tuple:
    """Create `<folder>/<name>`. `(root, "")` or `("", refusal)`.

    Blocking file I/O: the daemon calls this on the executor.
    """
    slug, refusal = check_name(name)
    if refusal:
        return "", refusal
    if not str(folder or "").strip():
        return "", NO_FOLDER_REFUSAL
    base = _real(folder)
    home_real = _real(home if home is not None else str(Path.home()))
    if not base or base == os.sep or base == home_real:
        return "", UNSAFE_FOLDER_REFUSAL
    if not os.path.isdir(base):
        return "", f"the projects folder {base} does not exist"
    target = os.path.join(base, slug)
    if os.path.lexists(target):
        return "", EXISTS_REFUSAL
    try:
        os.mkdir(target, 0o755)
    except FileExistsError:
        return "", EXISTS_REFUSAL
    except OSError as exc:
        return "", f"could not create the folder: {exc.strerror or exc}"
    # The containment the name rules already promise, checked on the real
    # path rather than assumed: a folder that resolves anywhere but directly
    # inside the projects folder is removed again and refused.
    if os.path.dirname(_real(target)) != base:
        try:
            os.rmdir(target)
        except OSError:
            pass
        return "", NAME_REFUSAL
    return target, ""
