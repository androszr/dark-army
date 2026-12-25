"""Fast track: the pure rules (`docs/fast-track.md`).

What counts as small, what a refusal says, and how the record on disk reads.
No git, no clock, no I/O except the map read; `daemon_fast_track.py` does the
work and asks here. Everything this module cannot classify is refused: an
unknown file, a diff it cannot read, a map it cannot trust.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from typing import NamedTuple, Optional, Sequence

from .change_risk import matches

MAP_REL = "docs/agent-context.json"
MAP_KEY = "fast_track"
MAX_MAP_BYTES = 256_000

#: Hard ceilings in code. The map's `limits` may only lower them.
MAX_FILES = 5
MAX_PRODUCT_LINES = 150
MAX_TOTAL_LINES = 500
#: Fast commits per project in 24 hours.
MAX_PER_DAY = 6
DAY_SECONDS = 86_400
#: The most files a diff may hold before it is refused unread.
MAX_DIFF_FILES = 40

#: Working time from the folder being ready, checks and waiting excluded.
WORK_SECONDS = 20 * 60
#: How long a hand-in may wait for a merge, deploy or restart to finish.
WAIT_SECONDS = 30 * 60
#: Times the commit is built again because the main line moved.
MAX_REBUILDS = 2
MAX_ATTEMPTS = 2
MAX_PLAN_CHARS = 1200
MAX_DECLARED_FILES = 12
MAX_WORD_CHARS = 300
MAX_RECORDS = 200

STAGES = ("preparing", "working", "checking", "landing", "landed",
          "returned", "taken_back")
OPEN_STAGES = ("preparing", "working", "checking", "landing")

#: The analytics enum; `none` when nothing went wrong.
REASONS = ("area", "size", "words", "tests_weakened", "file_kind",
           "daily_cap", "time", "tests", "reader", "conflict", "unsaved",
           "waited", "person", "none")

# -- what no map can allow ---------------------------------------------------

_NEVER_PREFIXES = (
    ".claude/", ".agents/", ".codex/", ".grok/", ".github/", ".githooks/",
    ".dark-army/", "tools/")
_NEVER_NAMES = frozenset({
    "claude.md", "agents.md", "gemini.md", "conftest.py", "ruff.toml",
    ".ruff.toml", "pytest.ini", "setup.cfg", "setup.py", "tox.ini",
    "pyproject.toml", "package.swift", "package.resolved", "package.json",
    ".gitignore", ".gitattributes", ".gitmodules", "build.sh", "makefile"})
_NEVER_SUFFIXES = (".lock", "-lock.json", ".entitlements", ".plist",
                   ".pbxproj", ".xcconfig", ".xcscheme", ".toml", ".ini",
                   ".cfg", ".yml", ".yaml")

ALWAYS_NEVER = ("docs/agent-context.json",)


def always_never(path: str) -> bool:
    """Whether no map may ever allow this path. Judged without case: the
    Mac's filesystem does not tell `Claude.md` from `CLAUDE.md`."""
    low = path.lower()
    parts = low.split("/")
    if low.startswith("/") or ".." in parts or "" in parts:
        return True
    if low in ALWAYS_NEVER:
        return True
    if any(low.startswith(p) for p in _NEVER_PREFIXES):
        return True
    if ".xcodeproj" in low:
        return True
    name = parts[-1]
    if name in _NEVER_NAMES:
        return True
    if name.startswith("requirements") and name.endswith(".txt"):
        return True
    return name.endswith(_NEVER_SUFFIXES)


# -- the risky words ---------------------------------------------------------
# Byte for byte `.claude/skills/buildidea/gate.sh`'s patterns; a test pins
# them equal (`test_fast_track.py`).

INTEGRATION_CONTENT = (
    r'atomic_write|os\.replace|(CREATE|ALTER) TABLE|_PRIVATE_FILES|save_[A-Za-z0-9_]*\(|_[A-Za-z0-9_]*save\(|\.save\(|restoreHeld|UserDefaults|@AppStorage|close_terminal|stop_session|delete_[A-Za-z0-9_]*|board_delete|clear_done|press(Done|Stop|Close|Delete)|rmtree|unlink\(|removeItem|SIGTERM|SIGKILL|(^|[^A-Za-z0-9_])kill\('
    r'|(^|[^A-Za-z0-9_])delete[A-Z][A-Za-z0-9_]*\(|[A-Za-z0-9_]*[a-z0-9]Delete[A-Za-z0-9_]*\(|\.delete\(|[A-Za-z0-9_]*[cC]lear[A-Za-z]*Done[A-Za-z0-9_]*\(|boardReset|boardManualClear|(close|forceClose|dismiss)Terminal|closeTab|missionEnd|missionTabClose|stopSession|unpair[A-Za-z]*\(|unenrol[A-Za-z]*\(|forget(Pairing|PairedState)|revoke[A-Za-z]*\(|dismissAll\(|discard(Edits|StagedAttachments)|abandon\(|([Cc]lient|actions)[?!]?\.(stop|end)[A-Za-z]*\(|[Oo]utbox[?!]?\.(remove|clearDraft)\('
    r'|PhoneActions\.([A-Za-z]*(Delete|ClearDone|ManualClear|End|Stop|Close)|delete|stop|close|end)[A-Za-z]*')

SENDING_HELPERS = (
    r'(deploy|deployAll|endHeld|merge|mergeAll|mergeAllStop|reviewAndMerge|runReview|fixMerge|unqueue|promote|start|delete)')

SENDING_CALLS = (
    r'(^|[^A-Za-z0-9_])[A-Za-z0-9_]*([Cc]lient|[Hh]ome|[Oo]utbox|[Tt]ransport|[Aa]ctions)(\(\))?[?!]?\.[A-Za-z_][A-Za-z0-9_]*[[:space:]]*[({]'
    r'|(action|perform|on[A-Z][A-Za-z]*):[[:space:]]*[A-Za-z0-9_.?!]*([Cc]lient|[Aa]ctions)[?!]?\.|PhoneActions\.|enqueue\('
    r'|\.(act|post|send|perform|dispatch|press[A-Z]|start[A-Z]|stop|answer|approve|save|delete|unpairDevice|enroll|unenroll|setAway|terminalInput|outcomeWrite|scoutingDelete|upload|mergeAll|reviewMerge|reviewAndMerge|flagDelete|clearDone|closeTerminal|moveCard|refine|retry|createEpic|renameEpic|enrol|dismiss|lowPriority|switchLocal|wrapUp|reply|board(Delete|Update|Reorder|Reset|Review|Merge|Start|Create|Promote|Unqueue|Manual|SetProjectShown|ClearDone|EpicDelete|Dispatch))[A-Za-z0-9_]*[[:space:]]*[({]'
    r'|(^|[^A-Za-z0-9_.])(send|post|approve|answer[A-Z]|press[A-Z]|delete[A-Z]|dispatch[A-Z]|startCard)[A-Za-z0-9_]*\(|URLSession|URLRequest|httpMethod|\.resume\(\)'
    r'|\.[a-z][A-Za-z0-9_]*\(.*client:[[:space:]]*[A-Za-z0-9_.]*[Cc]lient'
    r'|(^|[^A-Za-z0-9_.])' + SENDING_HELPERS + r'\(|self\??\.' + SENDING_HELPERS
    + r'\(|(action|perform):[[:space:]]*(self\.)?' + SENDING_HELPERS
    + r'([^A-Za-z0-9_(:.]|$)')

SECURITY_CONTENT = (
    r'LAN_ACTIONS|REMOTE_ACTIONS|_home_open|SealedCodec|note_lan_proof|set_lease_days|_PRIVATE_FILES|X-Bob-Token')

_RISKY = tuple(re.compile(p.replace("[[:space:]]", r"\s"))
               for p in (INTEGRATION_CONTENT, SENDING_CALLS, SECURITY_CONTENT))
_SECURITY = re.compile(SECURITY_CONTENT)

_SKIP = re.compile(
    r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail|importorskip)\s*\(|"
    r"unittest\.(skip|expectedFailure)|@skip|XCTSkip|XCTExpectFailure|"
    r"\.disabled\s*\(|withKnownIssue|__test__\s*=\s*False|collect_ignore")
_ASSERTION = re.compile(
    r"(^|[^A-Za-z0-9_])assert($|[^A-Za-z0-9_])|\.assert[A-Za-z_]*\(|"
    r"XCTAssert[A-Za-z]*|XCTFail|#expect|#require|pytest\.(raises|fail)")
_TEST_NAME = re.compile(
    r"^\s*(?:(?:async\s+)?def\s+(test\w*)|"
    r"(?:@\w+(?:\([^)]*\))?\s+)*(?:\w+\s+)*func\s+(test\w*))")


def is_test(path: str) -> bool:
    return bool(re.search(
        r"(^|/)(tests|Tests|BobPhoneTests|BobPhoneWidgetTests)/", path))


def is_doc(path: str) -> bool:
    return path.startswith("docs/") or path.endswith(".md")


def is_product(path: str) -> bool:
    return not is_test(path) and not is_doc(path)


# -- the map -----------------------------------------------------------------

class Rules(NamedTuple):
    allow: tuple
    never: tuple
    max_files: int
    max_product_lines: int
    max_total_lines: int


def _strings(value) -> Optional[tuple]:
    if not isinstance(value, list) \
            or not all(isinstance(v, str) for v in value):
        return None
    return tuple(value)


def _limit(limits: dict, key: str, ceiling: int) -> Optional[int]:
    if key not in limits:
        return ceiling
    value = limits[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return min(value, ceiling)


def rules_from(data) -> Optional[Rules]:
    """The `fast_track` block of an already parsed map, or None."""
    block = data.get(MAP_KEY) if isinstance(data, dict) else None
    if not isinstance(block, dict):
        return None
    allow = _strings(block.get("allow"))
    never = _strings(block.get("never"))
    limits = block.get("limits", {})
    if allow is None or never is None or not isinstance(limits, dict):
        return None
    files = _limit(limits, "files", MAX_FILES)
    product = _limit(limits, "product_lines", MAX_PRODUCT_LINES)
    total = _limit(limits, "total_lines", MAX_TOTAL_LINES)
    if files is None or product is None or total is None:
        return None
    return Rules(allow, never, files, product, total)


def load_rules(root) -> Optional[Rules]:
    """The map of the project's **main checkout**, never a card's folder.
    Blocking; executor. Anything unreadable is None, which refuses."""
    try:
        path = os.path.join(os.path.realpath(str(root)), *MAP_REL.split("/"))
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_MAP_BYTES:
            return None
        with open(path, "rb") as handle:
            raw = handle.read(MAX_MAP_BYTES + 1)
        if len(raw) > MAX_MAP_BYTES:
            return None
        return rules_from(json.loads(raw.decode("utf-8")))
    except (OSError, ValueError, TypeError, RecursionError):
        return None


# -- the judge ---------------------------------------------------------------

@dataclass(frozen=True)
class Change:
    """One file of a diff taken with renames off."""
    path: str
    status: str = "M"
    old_mode: str = "100644"
    new_mode: str = "100644"
    binary: bool = False
    added: tuple = ()
    removed: tuple = ()


@dataclass(frozen=True)
class Verdict:
    ok: bool
    code: str = "none"
    reasons: tuple = ()
    figures: dict = field(default_factory=dict)

    @property
    def words(self) -> str:
        return " ".join(self.reasons)


def _refuse(code: str, words: str, figures=None) -> Verdict:
    return Verdict(False, code, (words,), dict(figures or {}))


def area_refusal(path: str, rules: Rules) -> str:
    """The words refusing this path, or `""`."""
    if always_never(path) or matches(path, rules.never):
        return (f"{path} guards how work is checked or kept, so it takes "
                "the full route.")
    if not matches(path, rules.allow):
        return (f"{path} is outside what a fast track may change, so it "
                "takes the full route.")
    return ""


def parse_raw_z(data: bytes) -> Optional[list]:
    """`git diff --raw -z --no-renames` as `(path, status, old, new)`, or None
    when it cannot be read whole."""
    text = data.decode("utf-8", "surrogateescape")
    parts = text.split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    if len(parts) % 2:
        return None
    out = []
    for head, path in zip(parts[::2], parts[1::2]):
        fields = head.split()
        if len(fields) != 5 or not head.startswith(":") or not path:
            return None
        try:
            path.encode("utf-8")
        except UnicodeError:
            return None
        out.append((path, fields[4][:1], fields[0][1:], fields[1]))
    return out


def parse_patch(data: bytes) -> tuple:
    """One file's `git diff -U0` as `(binary, added, removed)`."""
    added: list = []
    removed: list = []
    binary = False
    body = False
    for line in data.decode("utf-8", "replace").split("\n"):
        if line.startswith("@@"):
            body = True
        elif line.startswith("diff --git "):
            body = False
        elif not body:
            if line.startswith(("Binary files ", "GIT binary patch")):
                binary = True
        elif line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return binary, tuple(added), tuple(removed)


def _kind_refusal(change: Change) -> str:
    if change.status not in ("A", "M"):
        return f"{change.path} is deleted, renamed or changes its kind."
    if change.binary:
        return f"{change.path} is a binary file."
    if change.new_mode == "120000" or change.old_mode == "120000":
        return f"{change.path} is a link."
    if change.status == "A" and change.new_mode != "100644":
        return f"{change.path} is added with a mode other than a plain file's."
    if change.status == "M" and change.old_mode != change.new_mode:
        return f"{change.path} changes its file mode."
    return ""


def _weakened(changes: Sequence[Change]) -> str:
    gone: set = set()
    come: set = set()
    for change in changes:
        if not is_test(change.path):
            continue
        for bag, lines in ((gone, change.removed), (come, change.added)):
            for line in lines:
                found = _TEST_NAME.match(line)
                if found:
                    bag.add((change.path, found.group(1) or found.group(2)))
        if any(_SKIP.search(line) for line in change.added):
            return f"{change.path} skips a test or expects it to fail."
        before = sum(1 for line in change.removed if _ASSERTION.search(line))
        after = sum(1 for line in change.added if _ASSERTION.search(line))
        if before > after:
            return f"{change.path} checks less than it did."
    lost = sorted(gone - come)
    if lost:
        return f"{lost[0][0]} removes the test {lost[0][1]}."
    return ""


def risky_line(changes: Sequence[Change]) -> str:
    """The first file whose changed line holds a risky word: every kind in a
    product file, and `gate.sh`'s security words in a test or doc too."""
    for change in changes:
        patterns = _RISKY if is_product(change.path) else (_SECURITY,)
        for line in change.added + change.removed:
            if any(p.search(line) for p in patterns):
                return (f"{change.path} changes a line that deletes, sends, "
                        "ends or grants something.")
    return ""


def figures_of(changes: Sequence[Change]) -> dict:
    product = [c for c in changes if is_product(c.path)]
    return {
        "files": len(product),
        "product_files": sorted(c.path for c in product),
        "product_lines": sum(len(c.added) + len(c.removed) for c in product),
        "total_lines": sum(len(c.added) + len(c.removed) for c in changes),
    }


def _with_recent(figures: dict, recent: Sequence) -> dict:
    """This change's size plus that of each fast commit of the last day
    which touched one of its product files."""
    files = set(figures["product_files"])
    mine = set(files)
    product = figures["product_lines"]
    total = figures["total_lines"]
    for item in recent or ():
        theirs = set(item.get("files") or ())
        if not mine & theirs:
            continue
        files |= theirs
        product += int(item.get("product_lines") or 0)
        total += int(item.get("total_lines") or 0)
    return {"files": len(files), "product_lines": product,
            "total_lines": total}


def judge(changes: Optional[Sequence[Change]], rules: Optional[Rules],
          recent: Sequence = (), *, declared: bool = False) -> Verdict:
    """Is this change small? `declared` judges paths (and the daily cap);
    otherwise the whole diff. `recent` is this project's fast commits of the
    last 24 hours."""
    if rules is None:
        return _refuse("area", "Dark Army could not read the project's "
                       "fast-track map.")
    if changes is None:
        return _refuse("area", "Dark Army could not read the whole change.")
    if not changes:
        return _refuse("area", "Name the files the change will touch."
                       if declared else "There is no change to land.")
    if len(recent or ()) >= MAX_PER_DAY:
        return _refuse("daily_cap", f"This project already had {MAX_PER_DAY} "
                       "fast commits in the last 24 hours.")
    for change in changes:
        words = area_refusal(change.path, rules)
        if words:
            return _refuse("area", words)
    if declared:
        return Verdict(True)
    figures = figures_of(changes)
    for change in changes:
        words = _kind_refusal(change)
        if words:
            return _refuse("file_kind", words, figures)
    words = _weakened(changes)
    if words:
        return _refuse("tests_weakened", words, figures)
    words = risky_line(changes)
    if words:
        return _refuse("words", words, figures)
    sized = _with_recent(figures, recent)
    for key, limit, unit in (
            ("files", rules.max_files, "product files"),
            ("product_lines", rules.max_product_lines, "product lines"),
            ("total_lines", rules.max_total_lines, "lines")):
        if sized[key] > limit:
            return _refuse(
                "size", f"Too big: {sized[key]} {unit} (limit {limit}), "
                "today's fast changes to the same files included.", figures)
    return Verdict(True, figures=figures)


# -- the record --------------------------------------------------------------

_TEXT = ("card", "root", "branch", "path", "tab", "session_id", "asked_by",
         "stage", "commit", "end_reason", "word", "base", "title", "reversal",
         "tip")
_NUMBERS = ("created", "started", "handed_in", "working_since", "worked",
            "attempts", "minutes", "landed_at", "wait_seconds",
            "check_seconds", "product_lines", "total_lines", "files_count",
            "taking_back", "on_main")


def read_record(raw) -> Optional[dict]:
    """One stored record, tolerant: unknown keys are dropped, a missing one
    takes a default, an unknown stage or no card id is skipped."""
    if not isinstance(raw, dict):
        return None
    out: dict = {}
    for key in _TEXT:
        value = raw.get(key)
        out[key] = value if isinstance(value, str) else ""
    for key in _NUMBERS:
        value = raw.get(key)
        out[key] = value if isinstance(value, (int, float)) \
            and not isinstance(value, bool) else 0
    files = raw.get("files")
    out["files"] = [f for f in files if isinstance(f, str)] \
        if isinstance(files, list) else []
    if not out["card"] or out["stage"] not in STAGES:
        return None
    return out


def read_records(data) -> dict:
    """`{card: record}` from the file's parsed content; a damaged file is
    empty."""
    items = data.get("tracks") if isinstance(data, dict) else None
    out: dict = {}
    for raw in (items if isinstance(items, list) else [])[-MAX_RECORDS:]:
        record = read_record(raw)
        if record is not None:
            out[record["card"]] = record
    return out


def dump_records(records: dict) -> dict:
    """What goes to disk: the newest `MAX_RECORDS`, open runs never dropped."""
    items = sorted(records.values(),
                   key=lambda r: (r.get("stage") in OPEN_STAGES,
                                  r.get("created") or 0))
    return {"version": 1, "tracks": items[-MAX_RECORDS:]}


def recent_of(records: dict, root: str, now: float) -> list:
    """This project's fast commits of the last 24 hours, for the judge."""
    return [r for r in records.values()
            if r.get("root") == root and r.get("landed_at")
            and now - r["landed_at"] < DAY_SECONDS]


# -- words -------------------------------------------------------------------

OFF_REFUSAL = ("Fast track is off: only the person turns it on, in Settings, "
               "and starting sessions must be allowed too.")
NOT_LEAD_REFUSAL = "Only a Lead Agents tab on Claude can run a fast track."
WHO_REFUSAL = ("A fast track starts when the person typed the request into "
               "this tab, or on a card handed to you with their words quoted "
               "in persons_word.")
TAB_BUSY_REFUSAL = "This tab already has a fast track running."
PROJECT_BUSY_REFUSAL = "This project already has a fast track running."
OWN_ONLY_REFUSAL = ("Fast track works only in Dark Army's own checkout with "
                    "its own landing check.")
CARD_REFUSAL = ("A fast track takes a Prep or Backlog card that nothing is "
                "working on: not queued, not a goal or scout, not a goal's "
                "child and not waiting on another card.")
NO_CARD_REFUSAL = "Dark Army has no such card."
PLAN_REFUSAL = f"Send a plan of at most {MAX_PLAN_CHARS} characters."
FILES_REFUSAL = f"Name between 1 and {MAX_DECLARED_FILES} files."
NOT_RUNNING_REFUSAL = "This tab has no fast track on that card."
NOT_WORKING_REFUSAL = "This fast track is not waiting for your hand-in."
DIRTY_REFUSAL = ("The card's folder has work that is not committed. Commit it "
                 "on the card's branch, then hand in.")
EMPTY_REFUSAL = "The card's branch has no commit to land."
CARD_HELD_REFUSAL = ("This card is on a fast track; stop it first "
                     "(dark_army_fast_track stop).")
DEPLOY_REFUSAL = ("A fast track is landing in this project. Deploy when it "
                  "has finished.")
NOT_LANDED_REFUSAL = "Only a landed fast track can be taken back."

ALREADY_LANDED_REFUSAL = ("This card already landed a fast track; file a new "
                          "card.")
BRANCH_MOVED = ("the card's branch got a new commit while it was checked, so "
                "nothing reached main; the branch and folder keep it.")
NOTE_BRANCH_KEPT = (" The card's branch was not moved: it and its folder are "
                    "kept.")

NOTE_STARTED = "Fast track started. Plan:\n{0}"
NOTE_HANDED_IN = "Fast track handed in: Dark Army is checking it."
NOTE_AGAIN = "Fast track check failed: {0} One more hand-in is allowed."
NOTE_UNTESTED = ("Fast track: nothing was proved ({0}). Hand in again; this "
                 "does not count as a failure.")
NOTE_LANDED = "Merged into {0} as {1}. Fast track, {2} minutes."
NOTE_RETURNED = ("Fast track stopped: {0} The work is kept on the card's "
                 "branch and the card is back in Prep.{1}")
NOTE_TAKEN_BACK = "Taken back on {0} as {1}."
TAKE_BACK_SUBJECT_WORD = "Take back"
