"""How much a finished card's change can hurt: one word, decided once.

`docs`, `ordinary` or `sensitive`, from the paths the card's run changed and
the project's own `change_risk` map in `docs/agent-context.json`. A project
with no map gets no word (`""`): Dark Army cannot know what is sensitive in a
project that has not said so. Pure rule plus one bounded file read; no git.
The contract is `docs/card-worktrees.md`, *How much a finished card's change
can hurt*.
"""

from __future__ import annotations

import fnmatch
import json
import os
import stat
from typing import NamedTuple, Optional, Sequence

LABELS = ("docs", "ordinary", "sensitive")
MAP_REL = "docs/agent-context.json"
MAP_KEY = "change_risk"
#: a map larger than this is not read; the read happens once per finished run
MAX_MAP_BYTES = 256_000


class Rules(NamedTuple):
    sensitive: tuple
    docs: tuple


# `(realpath, mtime_ns, size)` -> Rules or None. One entry per project root.
_MEMO: dict = {}


def normalise(value) -> str:
    """The closed set, else `""`: an unknown or newer label reads as none."""
    text = str(value or "").strip().lower()
    return text if text in LABELS else ""


def matches(path: str, patterns) -> bool:
    """`tools/ship_efficiency._matches`' two rules: `fnmatchcase` (`*` crosses
    `/`) or, for a pattern ending in `/`, a prefix. Pinned equal by a test."""
    for pattern in patterns:
        if fnmatch.fnmatchcase(path, pattern):
            return True
        if pattern.endswith("/") and path.startswith(pattern):
            return True
    return False


def _string_list(value) -> Optional[tuple]:
    if not isinstance(value, list):
        return None
    if not all(isinstance(item, str) for item in value):
        return None
    return tuple(value)


def load_rules(root) -> Optional[Rules]:
    """The project's `change_risk` map, or None. Runs on the executor.

    A regular file only, at most `MAX_MAP_BYTES`, JSON, a dict under
    `MAP_KEY` with two lists of strings; anything else is None, never an
    exception into the run's record. Memoised on the file's identity.
    """
    try:
        path = os.path.join(os.path.realpath(str(root)), *MAP_REL.split("/"))
        info = os.stat(path)
    except (OSError, ValueError, TypeError):
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MAP_BYTES:
        return None
    key = (path, info.st_mtime_ns, info.st_size)
    if key in _MEMO:
        return _MEMO[key]
    rules = None
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_MAP_BYTES + 1)
        if len(raw) <= MAX_MAP_BYTES:
            data = json.loads(raw.decode("utf-8"))
            block = data.get(MAP_KEY) if isinstance(data, dict) else None
            if isinstance(block, dict):
                sensitive = _string_list(block.get("sensitive"))
                docs = _string_list(block.get("docs"))
                if sensitive is not None and docs is not None:
                    rules = Rules(sensitive, docs)
    except (OSError, ValueError):
        rules = None
    for stale in [k for k in _MEMO if k[0] == path]:
        del _MEMO[stale]
    _MEMO[key] = rules
    return rules


def _clean(path) -> str:
    text = str(path or "")
    while text.startswith("./"):
        text = text[2:]
    return text


def classify(paths: Sequence, rules: Optional[Rules], *,
             complete: bool) -> str:
    """`docs`, `ordinary`, `sensitive` or `""` (no word)."""
    if rules is None:
        return ""
    cleaned = [_clean(p) for p in (paths or []) if _clean(p)]
    if not cleaned:
        return ""
    if any(matches(p, rules.sensitive) for p in cleaned):
        return "sensitive"
    if not complete:
        return ""
    if all(matches(p, rules.docs) for p in cleaned):
        return "docs"
    return "ordinary"
