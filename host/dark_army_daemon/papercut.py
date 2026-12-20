"""An agent's papercut report: friction in a skill, brief, hook or tool.

Pure and stdlib: no I/O, no clock, no board. The contract is
`docs/agent-issues.md`, *Papercuts*. The daemon (`daemon_issues.py`) does the
filing; this module is the vocabulary, the validation, the card's words and
the in-memory counters.
"""
from __future__ import annotations

import re
from collections import OrderedDict

SUBJECT_KINDS = ("skill", "brief", "hook", "tool", "doc", "other")
FIELD_LIMITS = {"subject": 64, "tried": 600, "expected": 400,
                "happened": 800, "fix": 600, "excerpt": 600}
MAX_EXCERPT_LINES = 12
TITLE_PREFIX = "Papercut: "
MAX_TITLE_CHARS = 110
#: Restated from `board.MAX_PROMPT_CHARS`; this module imports nothing.
MAX_PROMPT_CHARS = 8000

MAX_PER_SESSION = 3
MAX_CARDS_PER_PROJECT_PER_DAY = 5
MAX_NOTES_PER_CARD_PER_DAY = 10

SESSION_CAP_REFUSAL = ("You have already filed three papercuts in this "
                       "session. Stop reporting and carry on with your work.")
DAY_CAP_REFUSAL = ("This project has had its papercut cards for today. Stop "
                   "reporting and carry on with your work.")
MAINTENANCE_REFUSAL = ("A scheduled maintenance run does not file papercuts. "
                       "Carry on with your work.")
NO_PROJECT_REFUSAL = ("Dark Army could not tell which project this session is "
                      "in, so the papercut was not filed. Carry on with your "
                      "work.")

#: Restates `pack_render.OWN_PREFIX` (this module imports nothing); pinned
#: equal in `test_papercut_mirror.py`.
OWN_BRIEF_PREFIX = "bc"
MIRROR_STATES = ("none", "filed", "folded", "capped", "failed")
MIRROR_NOTE = ("Copied here because Dark Army ships this; the reporting "
               "project has its own card.")
MIRROR_FILED_WORDS = "; also filed on Dark Army's own board"
MIRROR_FOLDED_WORDS = "; also added to the card on Dark Army's own board"

_SUBJECT = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_REQUIRED = ("tried", "expected", "happened")
_NOTE_CHARS = 300


def first_sentence(text, limit: int = 400) -> str:
    text = " ".join(str(text or "").split())
    for i, ch in enumerate(text):
        if ch in ".!?" and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i + 1][:limit]
    return text[:limit]


def _clamp(value, limit: int) -> str:
    return str(value if value is not None else "").strip()[:limit]


def clean_fields(raw) -> dict:
    """The clamped fields plus `refusal` (`''` when the report is usable)."""
    raw = raw if isinstance(raw, dict) else {}
    out = {"subject_kind": str(raw.get("subject_kind") or "").strip().lower(),
           "refusal": ""}
    for key, limit in FIELD_LIMITS.items():
        out[key] = _clamp(raw.get(key), limit)
    out["subject"] = "-".join(out["subject"].lower().split())
    if out["subject_kind"] not in SUBJECT_KINDS:
        out["refusal"] = ("subject_kind must be one of: "
                          + ", ".join(SUBJECT_KINDS))
        return out
    if not _SUBJECT.fullmatch(out["subject"]):
        out["refusal"] = ("name the one skill, brief, hook or tool this is "
                          "about, e.g. buildidea, bc-planner, close-out.sh")
        return out
    for key in _REQUIRED:
        if not out[key]:
            out["refusal"] = "say what you %s" % {
                "tried": "tried", "expected": "expected",
                "happened": "saw happen"}[key]
            return out
    lines = out["excerpt"].splitlines()[:MAX_EXCERPT_LINES]
    out["excerpt"] = "\n".join(lines)[:FIELD_LIMITS["excerpt"]]
    return out


def subject_key(kind: str, subject: str) -> str:
    return "papercut:%s:%s" % (kind, subject)


def mirror_key(kind: str, subject: str, manifest: dict, prefix: str) -> str:
    """The key of the copy on Dark Army's own board, or `''` when the subject
    is not something the pack ships. A brief normalises to `bc-<role>`; a
    helper script is a `tool` whichever way it was reported."""
    kind = str(kind or "")
    subject = str(subject or "").lower()
    manifest = manifest or {}
    if kind == "brief":
        role = subject
        for lead in ((prefix + "-") if prefix else "", OWN_BRIEF_PREFIX + "-"):
            if lead and subject.startswith(lead):
                role = subject[len(lead):]
                break
        if role and role in manifest.get("roles", ()):
            return subject_key("brief", OWN_BRIEF_PREFIX + "-" + role)
        return ""
    if kind == "skill" and subject in manifest.get("skills", ()):
        return subject_key("skill", subject)
    if kind in ("skill", "tool") and subject in manifest.get("scripts", ()):
        return subject_key("tool", subject)
    return ""


def compose_title(fields: dict) -> str:
    what = first_sentence(fields.get("happened"), MAX_TITLE_CHARS)
    title = TITLE_PREFIX + str(fields.get("subject") or "") + " — " + what
    return " ".join(title.split())[:MAX_TITLE_CHARS]


def compose_notes(fields: dict, reported_from: str, card_title: str,
                  removed: int, *, mirrored: bool = False) -> str:
    parts = ["Papercut (%s: %s)" % (fields["subject_kind"], fields["subject"]),
             "## What I tried\n" + fields["tried"],
             "## What I expected\n" + fields["expected"],
             "## What happened\n" + fields["happened"],
             "## What would fix it\n" + (fields.get("fix") or "Not said.")]
    if fields.get("excerpt"):
        parts.append("## Excerpt\n```\n%s\n```" % fields["excerpt"].replace(
            "```", "'''"))
    parts.append("Reported from %s, card %s; %d thing%s removed before "
                 "filing." % (reported_from, card_title or "none", removed,
                              " was" if removed == 1 else "s were"))
    if mirrored:
        parts.append(MIRROR_NOTE)
    return "\n\n".join(parts)[:MAX_PROMPT_CHARS]


def fold_note(fields: dict, who: str, day: str) -> str:
    return ("Papercut seen again on %s by %s: %s" % (
        day, who, first_sentence(fields.get("happened"))))[:_NOTE_CHARS]


class Ledger:
    """Bounded in-memory counters: writes per session, notes per card-day."""

    LIMIT = 512

    def __init__(self):
        self._sessions: OrderedDict = OrderedDict()
        self._notes: OrderedDict = OrderedDict()

    def _bump(self, store: OrderedDict, key) -> None:
        store[key] = store.get(key, 0) + 1
        store.move_to_end(key)
        while len(store) > self.LIMIT:
            store.popitem(last=False)

    def session_used(self, sid: str) -> int:
        return self._sessions.get(sid, 0)

    def spend_session(self, sid: str) -> None:
        self._bump(self._sessions, sid)

    def notes_today(self, card_id: str, day: str) -> int:
        return self._notes.get((card_id, day), 0)

    def spend_note(self, card_id: str, day: str) -> None:
        self._bump(self._notes, (card_id, day))
