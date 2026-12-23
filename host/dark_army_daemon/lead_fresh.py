"""When a Lead Agents tab may start afresh, and when it may close: the pure
rules (`docs/chief-agent.md`, *A new job starts afresh*).

The daemon half is `daemon_lead_fresh.LeadFreshMixin`: it gathers the facts and
acts. Nothing here reads the clock, a file or a terminal.
"""

from __future__ import annotations

import re

from . import identity

#: The hand-over's own first words. `_mission_row_name` skips a turn that
#: starts with them, so the new conversation is titled after the job.
HANDOVER_HEAD = "From Dark Army, a fresh start:"
HANDOVER_CHARS = 1900
HANDOVER_CARDS = 12
NOTE_CHARS = 700
REPORT_CHARS = 1500
MAX_LEADS = 16
MAX_RESTED = 4

NOTE_ASK = (
    "From Dark Army, before a fresh start: in at most eight lines say where "
    "each card you look after stands, what you promised, what you are waiting "
    "for and any timer you set. Ask no question; end your turn after it.")

#: Reasons that do not pass by waiting: the job goes to the old conversation.
STANDING = ("person", "question", "card")
#: Reasons that pass: waited for, a short and limited time.
PASSING = ("watch", "restart", "moving")
#: What keeps a Lead open, the first that holds.
REST_ORDER = ("busy", "person", "question", "cards", "permission", "line",
              "report", "watch", "timer", "restart", "moving", "looking")

#: Why a job went to the old conversation, in words for the Chief Agent.
WHY_WORDS = {
    "person": "the person typed there since its last job",
    "question": "it has an open question of its own",
    "card": "a card it looks after is waiting on an answer",
    "watch": "something it started is still running",
    "restart": "a rebuild or deploy it pressed is still under way",
    "moving": "it is moving to another account",
    "clear_failed": "it could not be cleared",
}


def block(facts: dict) -> str:
    """Why a fresh start must not happen now, `""` for none. A standing reason
    wins over a passing one."""
    for why in STANDING + PASSING:
        if facts.get(why):
            return why
    return ""


def rest_block(facts: dict) -> str:
    """Why a Lead must not be closed or cleaned now, `""` for none."""
    for why in REST_ORDER:
        if facts.get(why):
            return why
    return ""


# Terminal replies and reports, none of them something a person wrote.
_ESCAPES_RE = re.compile(
    "\x1b\\[M...|"                                   # X10 mouse
    "\x1b\\][^\x07\x1b]*(?:\x07|\x1b\\\\)?|"         # OSC
    "\x1b[P_^X][^\x1b]*(?:\x1b\\\\)?|"               # DCS, APC, PM, SOS
    "\x1b\\[[0-?]*[ -/]*[@-~]|"                      # CSI: arrows, focus, mouse
    "\x1bO.|"                                        # SS3
    "\x1b.", re.S)


def is_person_typing(data) -> bool:
    """Whether raw terminal input holds something a person typed: a printable
    character or Enter once every escape sequence is taken out. Focus reports,
    mouse events, cursor answers and a lone arrow key are not typing."""
    if isinstance(data, (bytes, bytearray)):
        data = bytes(data).decode("utf-8", "ignore")
    left = _ESCAPES_RE.sub("", str(data or ""))
    return any(c in "\r\n" or c.isprintable() for c in left)


def _one_line(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


def handover_text(cards, note: str) -> str:
    """The line a fresh conversation gets before its job: the cards it still
    looks after (`[(title, short id, where)]`) and the note or last report.
    One line, at most `HANDOVER_CHARS`; `""` when there is nothing to say."""
    cards = list(cards or ())
    note = " ".join(str(note or "").split())
    if not cards and not note:
        return ""
    tail = " Reply Ready and end your turn; the job comes next."
    text = HANDOVER_HEAD
    if cards:
        listed = "; ".join(
            f"\u201c{_one_line(title, 60)}\u201d ({short}, {where})"
            for title, short, where in cards[:HANDOVER_CARDS])
        more = len(cards) - HANDOVER_CARDS
        text += f" you still look after: {listed}"
        if more > 0:
            text += f"; and {more} more on the board"
        text += "."
    lead = " Where things stood: "
    room = HANDOVER_CHARS - len(text) - len(tail) - len(lead)
    if note and room > 20:
        text += lead + _one_line(note, room)
    return (text + tail)[:HANDOVER_CHARS]


def new_record(terminal: str = "") -> dict:
    return {"terminal": terminal, "conv": "", "handed_at": 0.0,
            "typed_at": 0.0, "timer_at": 0.0, "note": "", "note_conv": "",
            "pressed_at": 0.0, "fresh_at": 0.0}


def _number(value) -> float:
    try:
        number = float(value or 0.0)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return number if 0.0 <= number < float("inf") else 0.0


def clean_leads(raw) -> dict:
    """`{tab: record}` from the file; a damaged entry is skipped."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for tab, rec in raw.items():
        if not isinstance(tab, str) or not tab or not isinstance(rec, dict):
            continue
        kept = new_record()
        for key, default in kept.items():
            value = rec.get(key)
            if isinstance(default, float):
                kept[key] = _number(value)
            elif isinstance(value, str):
                kept[key] = value[:NOTE_CHARS if key == "note" else 80]
        out[tab[:32]] = kept
    return dict(list(out.items())[-MAX_LEADS:])


def clean_rested(raw) -> dict:
    """`{Lead face: last report}` of the Leads that closed, newest four."""
    if not isinstance(raw, dict):
        return {}
    out = {face: words[:REPORT_CHARS] for face, words in raw.items()
           if face in identity.LEAD_FACES and isinstance(words, str)}
    return dict(list(out.items())[-MAX_RESTED:])
