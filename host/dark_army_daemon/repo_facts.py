"""Learned command facts: which spelling of a command works in a project
(`docs/knowledge-notes.md`, *Learned command facts*).

When one spelling fails as "not found" (or a Python module is missing) and a
slightly different one works straight after, in three separate sessions, the
pair becomes a **confirmed fact**, and the hook script prints it at the start
of every new session in that project. A fact is dropped the moment a later
session runs the failing spelling successfully.

Pure policy and a small store; the daemon half is `daemon_repo_economy.py`.
Only the commands an agent typed are kept — never what they printed — and a
command that could hold a secret, a prompt-injection (`<!--`, a newline, a
backtick, `$(`, a heredoc) or is long is refused (`clean_command`). These are
**observations framed as such**, never instructions Dark Army composes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import stat as stat_mod
from typing import Optional

VERSION = 1
CONFIRM_SESSIONS = 3
MAX_FACTS_PER_PROJECT = 40
FACT_MAX_AGE_DAYS = 60
MAX_COMMAND_CHARS = 160
MAX_HINT_LINES = 10
MAX_HINT_LINE_CHARS = 240
MAX_FILE_BYTES = 1024 * 1024

#: A command naming a credential, or carrying a long opaque run of base64 or
#: hex characters, is never kept.
SECRET_RE = re.compile(
    r"(?i)(token|secret|passw|api[_-]?key|bearer)|[A-Za-z0-9+/=]{32,}")

_CD_RE = re.compile(r"^\s*cd\s+\S+\s*&&\s*")
#: A leading `cd X &&` is the only compound a fact may carry; X is a plain path.
_LEAD_CD_RE = re.compile(r"^cd\s+[\w./-]+\s*&&\s*")
#: Shell metacharacters that chain, pipe, redirect or expand: a command with
#: one is never kept (fact poisoning: what is kept is later printed to every
#: new session).
_META_RE = re.compile(r"[;|&><${}`'\"()]")
#: A program or path word — what a variant may replace or add in front.
_WORD_RE = re.compile(r"^[\w./-]+$")
_KIND_WORDS = {"not_found": "command not found",
               "module_missing": "module missing"}


def clean_command(command) -> str:
    """The command as it may be kept, or `""` when it may not."""
    if not isinstance(command, str):
        return ""
    text = command.strip()
    if not text or len(text) > MAX_COMMAND_CHARS:
        return ""
    if "<!--" in text or not all(" " <= ch <= "~" for ch in text):
        # Newlines, control characters (an escape sequence) and anything
        # beyond printable ASCII (a bidi override) never reach a start note.
        return ""
    if _META_RE.search(_LEAD_CD_RE.sub("", text, count=1)):
        return ""
    if SECRET_RE.search(text):
        return ""
    return " ".join(text.split())


def _tokens(command: str) -> list:
    body = _CD_RE.sub("", command, count=1)
    try:
        return shlex.split(body)
    except ValueError:
        return body.split()


#: What may stand in front of the failing program, as another way to run it.
_RUNNER_PREFIXES = (("python", "-m"), ("python3", "-m"), ("uv", "run"),
                    ("poetry", "run"), ("npx",), ("bunx",), ("pnpm", "exec"))
_PYTHONS = ("python", "python3")


def _same_program(failing: str, working: str) -> bool:
    """`working` is `failing` by another route: the same basename (a path
    ending in `/<failing>` — `.venv/bin/pytest`, `node_modules/.bin/tsc`),
    or one Python for the other. Never an unrelated program."""
    if not (_WORD_RE.match(failing) and _WORD_RE.match(working)):
        return False
    if working == failing:
        return True
    base = os.path.basename(failing)
    if os.path.basename(working) == base and (
            working.endswith("/" + base) or working == base):
        return True
    return failing in _PYTHONS and working in _PYTHONS


def is_variant(failing: str, working: str) -> bool:
    """Whether `working` reads as another spelling of `failing`, after an
    optional leading `cd X &&`: the same argument tail behind the same
    program by another route (`.venv/bin/pytest -q`, `python3 x.py` for
    `python x.py`), or the failing command behind one of a closed list of
    runners (`python3 -m`, `uv run`, `poetry run`, `npx`, `bunx`,
    `pnpm exec`). Anything else — an unrelated program, an extra command
    in front — is not a variant."""
    if not failing or not working or failing == working:
        return False
    f, w = _tokens(failing), _tokens(working)
    if not f or not w or f == w:
        return False
    if f[1:] == w[1:] and f[0] != w[0]:
        return _same_program(f[0], w[0])
    if len(w) > len(f) and w[len(w) - len(f):] == f:
        prefix = tuple(w[:len(w) - len(f)])
        return prefix in _RUNNER_PREFIXES
    return False


def _sid_mark(sid: str) -> str:
    return hashlib.sha256(str(sid).encode("utf-8")).hexdigest()[:12]


def _clean_fact(row) -> Optional[dict]:
    """One stored fact as the store will hold it, or `None` (a bad row is
    dropped, unknown keys are kept)."""
    if not isinstance(row, dict):
        return None
    failing, working = row.get("failing"), row.get("working")
    if not isinstance(failing, str) or not isinstance(working, str):
        return None
    if not clean_command(failing) or not clean_command(working):
        return None
    kind = row.get("kind")
    if kind not in _KIND_WORDS:
        return None
    sessions = row.get("sessions")
    if not isinstance(sessions, list):
        sessions = []
    sessions = [s for s in sessions if isinstance(s, str)][:CONFIRM_SESSIONS * 4]
    last = row.get("last_at")
    first = row.get("first_at")
    out = dict(row)
    out["sessions"] = sessions
    out["last_at"] = float(last) if isinstance(last, (int, float)) \
        and not isinstance(last, bool) else 0.0
    out["first_at"] = float(first) if isinstance(first, (int, float)) \
        and not isinstance(first, bool) else out["last_at"]
    return out


class Store:
    """`repo-facts.json`: `{"version": 1, "projects": {root: {"facts": [...]}}}`.

    Mutated on the daemon loop only; `load` and `to_dict` are the file's two
    ends. Forward compatible: unknown keys at every level are kept, a bad
    row is dropped, a file from a newer build with a larger `version` is read
    by the shape it has."""

    def __init__(self, data: Optional[dict] = None):
        self.data: dict = data if isinstance(data, dict) else {}
        self._normalise()

    def _normalise(self) -> None:
        self.data.setdefault("version", VERSION)
        projects = self.data.get("projects")
        if not isinstance(projects, dict):
            projects = {}
        clean = {}
        for root, entry in projects.items():
            if not isinstance(root, str) or not isinstance(entry, dict):
                continue
            facts = entry.get("facts")
            kept = []
            for row in facts if isinstance(facts, list) else []:
                fact = _clean_fact(row)
                if fact is not None:
                    kept.append(fact)
            entry = dict(entry)
            entry["facts"] = kept
            clean[root] = entry
        self.data["projects"] = clean

    # --- the file ---------------------------------------------------------

    @classmethod
    def load(cls, path) -> "Store":
        fd = None
        try:
            fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK)
            if not stat_mod.S_ISREG(os.fstat(fd).st_mode):
                return cls()
            raw = os.read(fd, MAX_FILE_BYTES + 1)
            if len(raw) > MAX_FILE_BYTES:
                return cls()
            return cls(json.loads(raw.decode("utf-8", "replace")))
        except (OSError, ValueError, TypeError):
            return cls()
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def to_dict(self) -> dict:
        return json.loads(json.dumps(self.data))

    # --- learning ---------------------------------------------------------

    def _facts(self, root: str) -> list:
        projects = self.data["projects"]
        entry = projects.setdefault(root, {"facts": []})
        return entry.setdefault("facts", [])

    def observe(self, root: str, failing: str, working: str, kind: str,
                sid: str, now: float) -> dict:
        """One session saw `failing` fail as `kind` and `working` work right
        after. `{"confirmed": bool (newly), "dropped": [reason, ...]}`.
        Both forms must pass `clean_command` or nothing is recorded."""
        out = {"confirmed": False, "dropped": []}
        failing, working = clean_command(failing), clean_command(working)
        if (not root or not failing or not working
                or kind not in _KIND_WORDS or not sid):
            return out
        facts = self._facts(root)
        mark = _sid_mark(sid)
        fact = next((f for f in facts if f["failing"] == failing
                     and f["working"] == working), None)
        if fact is None:
            fact = {"failing": failing, "working": working, "kind": kind,
                    "sessions": [], "first_at": float(now),
                    "last_at": float(now)}
            facts.append(fact)
        before = len(fact["sessions"])
        was = before >= CONFIRM_SESSIONS
        if mark not in fact["sessions"]:
            fact["sessions"].append(mark)
        fact["last_at"] = float(now)
        if not was and len(fact["sessions"]) >= CONFIRM_SESSIONS:
            out["confirmed"] = True
        # The cap: unconfirmed, oldest first, then confirmed, oldest first.
        while len(facts) > MAX_FACTS_PER_PROJECT:
            victim = min((f for f in facts if f is not fact),
                         key=lambda f: (len(f["sessions"]) >= CONFIRM_SESSIONS,
                                        f["last_at"]), default=None)
            if victim is None:
                break
            facts.remove(victim)
            out["dropped"].append("capped")
        return out

    def ran_ok(self, root: str, command: str, now: float) -> list:
        """A command ran successfully: every fact whose failing form it is
        is dropped. The reasons (`"ran_ok"`) of what was dropped; a dropped
        fact that never reached confirmation is not reported."""
        command = clean_command(command)
        if not command:
            return []
        entry = self.data["projects"].get(root)
        if not entry:
            return []
        out = []
        kept = []
        for fact in entry["facts"]:
            if fact["failing"] == command:
                if len(fact["sessions"]) >= CONFIRM_SESSIONS:
                    out.append("ran_ok")
                continue
            kept.append(fact)
        entry["facts"] = kept
        return out

    def age_out(self, now: float) -> list:
        """Facts not seen for `FACT_MAX_AGE_DAYS`; the reasons of the
        confirmed ones dropped (`"aged"`)."""
        cutoff = float(now) - FACT_MAX_AGE_DAYS * 86400.0
        out = []
        for entry in self.data["projects"].values():
            kept = []
            for fact in entry["facts"]:
                if fact["last_at"] < cutoff:
                    if len(fact["sessions"]) >= CONFIRM_SESSIONS:
                        out.append("aged")
                    continue
                kept.append(fact)
            entry["facts"] = kept
        return out

    # --- reading ----------------------------------------------------------

    def confirmed(self, root: str) -> list:
        entry = self.data["projects"].get(root) or {}
        facts = [f for f in entry.get("facts", [])
                 if len(f["sessions"]) >= CONFIRM_SESSIONS]
        facts.sort(key=lambda f: f["last_at"], reverse=True)
        return facts

    def count(self, root: str) -> int:
        return len(self.confirmed(root))

    def hint_lines(self, root: str, limit: int = MAX_HINT_LINES) -> list:
        """The start-note lines for `root`, newest first, at most `limit`
        and each at most `MAX_HINT_LINE_CHARS`."""
        out = []
        for fact in self.confirmed(root):
            line = ("- `%s` fails here (%s); `%s` worked."
                    % (fact["failing"], _KIND_WORDS[fact["kind"]],
                       fact["working"]))
            if len(line) > MAX_HINT_LINE_CHARS or "<!--" in line:
                continue
            out.append(line)
            if len(out) >= limit:
                break
        return out

    def hint_file(self, projects, enabled: bool) -> dict:
        """The hook script's file: `{"version": 1, "by_digest": {digest:
        [line, ...]}}` from every enrolled project (`{root, digest}`) with a
        confirmed fact; `by_digest` is empty when the switch is off."""
        by_digest: dict = {}
        if enabled:
            for project in projects or []:
                root = str(project.get("root") or "")
                digest = str(project.get("digest") or "")
                if not root or not digest:
                    continue
                lines = self.hint_lines(root)
                if lines:
                    by_digest[digest] = lines
        return {"version": VERSION, "by_digest": by_digest}
