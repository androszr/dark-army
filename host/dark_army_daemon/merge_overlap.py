"""Do two pieces of work change the same part of the code? The pure half of
side-by-side Review & merge (`docs/card-worktrees.md`, *Review and merge*).

No subprocess, no file: `daemon_merge_lanes` reads git and the code map and
hands the text here. **Every doubt answers "related"**, which is today's
one-at-a-time line; a wrong "unrelated" is caught by the whole run on the
landing commit.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

#: Paths that do not count: the clean merge and the whole run cover them.
NOT_COUNTED_DIRS = ("docs/", "plans/")
NOT_COUNTED_FILES = ("analytics/events.md",)
#: The test registries, kept equal to `tools/touched_tests.REGISTRIES` by a
#: test.
REGISTRY_FILES = frozenset((
    "host/tests/slow_tier.py",
    "host/tests/guard_tier.py",
    "host/tests/ui_counts.py",
    "host/tests/swift_pin_keep.py",
))
#: A name shorter than this is too common a word for the added-lines look.
NAME_MIN_CHARS = 8
#: More names than this and the question is not asked: related.
MAX_NAMES = 1000
#: Changed lines read for one card. At git's ordinary 256 KB a big card was
#: unread, and so related to every other.
MAX_DIFF_BYTES = 4_000_000
#: What may be put into the map's query.
_QUERY_SAFE = re.compile(r"^[A-Za-z0-9_./+ -]+$")

_DECLARED = re.compile(
    r"^[ \t]*(?:[A-Za-z@_]+[ \t]+)*?"
    r"(?:def|func|function|class|struct|enum|extension|protocol)[ \t]+"
    r"([A-Za-z_][A-Za-z0-9_]*)")
_HUNK = re.compile(r"^@@ [^@]*@@ ?(.*)$")

#: A name no ordinary sentence holds: an underscore, a digit or a capital
#: inside it. `question` and `finished` are words before they are functions.
_CODE_NAME = re.compile(r"[a-z0-9_][A-Z]|[A-Za-z]_+[A-Za-z]|\d")

SAME_FILE = "same_file"
USES = "uses"
NAMES = "names"
NO_MAP = "no_map"
#: The answers that are a fact about the two cards; every other "related" is a
#: doubt, which holds a card back only from one that is at work.
CERTAIN = frozenset((SAME_FILE, USES, NAMES))


def counts(path: str) -> bool:
    path = str(path or "")
    if path.startswith(NOT_COUNTED_DIRS) or path in NOT_COUNTED_FILES \
            or path in REGISTRY_FILES:
        return False
    return not ("/" not in path and path.endswith(".md"))


@dataclass(frozen=True)
class Work:
    """One side of the question: the counted files, the functions changed in
    them as `(path, name)`, and the lines added to them."""

    files: frozenset = frozenset()
    names: frozenset = frozenset()
    added: str = ""


def work(paths, diff: str) -> Work:
    """A `Work` from the changed paths and a `-U0` diff of the same range."""
    files = frozenset(p for p in paths or () if counts(p))
    names: set = set()
    added: list = []
    path = ""
    header = False
    for line in str(diff or "").split("\n"):
        if line.startswith("diff --git "):
            path, header = "", True
            continue
        if header:
            if line.startswith(("--- ", "+++ ")):
                name = line[4:].rstrip("\t")
                if name.startswith(("a/", "b/")):
                    path = name[2:]
                continue
            if not line.startswith("@@"):
                continue
            header = False
        if path not in files:
            continue
        hunk = _HUNK.match(line)
        if hunk:
            found = _DECLARED.match(hunk.group(1))
        elif line[:1] in ("+", "-"):
            found = _DECLARED.match(line[1:])
            if line[0] == "+":
                added.append(line[1:])
        else:
            continue
        if found:
            names.add((path, found.group(1)))
    return Work(files, frozenset(names), "\n".join(added))


def _telling(names, text: str) -> frozenset:
    """The names whose appearance in `text` means the function: one shaped
    like code, or a plain word that `text` calls (`finished(`)."""
    return frozenset(
        (path, name) for path, name in names
        if _CODE_NAME.search(name) or re.search(
            r"(?<![A-Za-z0-9_])%s\(" % re.escape(name), text))


def map_query(a: Work, b: Work) -> "str | None":
    """The one fixed query asking who uses either side's changed functions
    among the other side's files. `""` when there is nothing to ask, `None`
    when it must not be asked (a path or name that could break out of the
    quotes, or too many names)."""
    names = sorted({n for _p, n in a.names | b.names})
    if not names:
        return ""
    files = sorted(a.files | b.files)
    if len(names) > MAX_NAMES or len(files) > MAX_NAMES \
            or not all(_QUERY_SAFE.fullmatch(x) for x in names + files):
        return None

    def listed(items) -> str:
        return "[" + ", ".join("'%s'" % x for x in items) + "]"

    return ("MATCH (a)-[r:CodeRelation]->(b) "
            "WHERE r.type IN ['CALLS', 'ACCESSES', 'IMPORTS', 'EXTENDS', "
            "'IMPLEMENTS'] "
            f"AND b.name IN {listed(names)} "
            f"AND b.filePath IN {listed(files)} "
            f"AND a.filePath IN {listed(files)} "
            "AND a.filePath <> b.filePath "
            "RETURN DISTINCT b.filePath, b.name, a.filePath")


def parse_answer(output) -> "list | None":
    """`[(defined_in, name, used_in)]` off the map's reply, `None` when it is
    not one (an error, a cut table, anything unexpected)."""
    text = bytes(output or b"").decode("utf-8", "replace").strip() \
        if isinstance(output, (bytes, bytearray)) else str(output or "").strip()
    try:
        got = json.loads(text)
    except ValueError:
        return None
    if got == []:
        return []
    if not isinstance(got, dict) or "error" in got:
        return None
    table = got.get("markdown")
    count = got.get("row_count")
    if not isinstance(table, str) or not isinstance(count, int):
        return None
    rows = []
    for line in table.split("\n")[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3:
            return None
        rows.append(tuple(cells))
    return rows if len(rows) == count else None


def _said(names, text: str) -> bool:
    return any(
        len(name) >= NAME_MIN_CHARS and not name.startswith("__")
        and re.search(r"(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])" % re.escape(name),
                      text)
        for _path, name in names)


def related(a: "Work | None", b: "Work | None", map_answer) -> "tuple":
    """`(related, reason)`. `map_answer` is `parse_answer`'s list, or `None`
    when the map could not be asked; a side that could not be read is
    related."""
    if a is None or b is None:
        return True, NO_MAP
    if not a.files or not b.files:
        return False, ""
    if a.files & b.files:
        return True, SAME_FILE
    if map_answer is None:
        return True, NO_MAP
    for defined_in, name, used_in in map_answer:
        key = (defined_in, name)
        if (key in a.names and used_in in b.files) \
                or (key in b.names and used_in in a.files):
            return True, USES
    if _said(_telling(a.names, b.added), b.added) \
            or _said(_telling(b.names, a.added), a.added):
        return True, NAMES
    return False, ""
