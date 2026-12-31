"""A typed line is really sent, or noticed and repaired
(`docs/pty-broker-contract.md`, *A typed line is the words, then Enter*).

The one helper both typing routes go through: `put` types the words in pieces,
waiting for each to show in the box, presses Enter, and looks whether the line
was taken. A second Enter is written only when the box proves the first one was
read and swallowed, and never while a dialog may be up. A line left unresolved
keeps a `Line` record, which the daemon watches and keeps across a restart as a
salted digest, never the words.

Loop only, except `save` and `load`.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Optional

from . import input_draft

logger = logging.getLogger("dark_army.typed_line")

# A line's states.
TYPING, ENTERED, HELD_BACK = "typing", "entered", "held_back"
CLEARED = "cleared"      # cleared unsent, a late prompt hook still waited for
# What `put` answers.
TAKEN, PENDING, UNSEEN = "taken", "pending", "unseen"
REFUSED, BUSY, GONE, UNTRACKED = "held_back", "busy", "gone", "untracked"
ASKING = "asking"        # the answer hint was up: nothing was written
WINDOW = "window"        # a window covers the box: no byte of the line went
# What `judge` answers, beside `input_draft.UNREAD`.
OWN, SWALLOWED, NOT_THERE, OTHER = "own", "swallowed", "gone", "other"

#: The notes a caller is given for a line not confirmed.
PENDING_NOTE = ("Typed, but not confirmed yet — Dark Army is watching the "
                "input box.")
UNSEEN_NOTE = ("Typed, but not confirmed — Dark Army cannot read that "
               "input box.")

LOOK_SECONDS = 0.02
#: The box shows something else, or cannot be read, for this long: typing goes
#: on with the old gaps, unsure.
STRAY_SECONDS = 0.3
#: The program has not caught up for this long over one whole line: busy.
BEHIND_SECONDS = 5.0
#: How long one Enter, and all of them, are looked after inline.
ENTER_LOOK_SECONDS = 1.5
INLINE_SECONDS = 3.0
#: A swallowed Enter is seen twice this far apart before another is written.
SWALLOWED_AGAIN_SECONDS = 0.2
MAX_ENTERS = 3
# The watch over an unresolved line (`daemon._watch_typed_lines`).
WATCH_FAST_SECONDS = 1.0
WATCH_SLOW_SECONDS = 5.0
WATCH_FAST_FOR_SECONDS = 60.0
#: Own words never proved swallowed are cleared and said after this long.
STUCK_SECONDS = 60.0
#: A late prompt hook is waited for after such a clear.
LATE_HOOK_SECONDS = 5.0

#: Records kept across a restart.
MAX_SAVED = 64
_PLACEHOLDER = re.compile(r"\[Pastedtext#\d+(?:\+(\d+)lines?)?\]$")


@dataclass(eq=False)
class Line:
    """One line Dark Army typed into a terminal."""
    handle: str
    #: Monotonic time it was made: a person's key after it makes the box theirs.
    at: float = 0.0
    wall: float = 0.0
    #: Memory only. None on a line restored after a restart.
    words: Optional[str] = None
    pid: int = 0
    session_id: str = ""
    state: str = HELD_BACK
    enters: int = 0
    sender: str = "dark_army"
    kind: str = ""
    #: Dark Army composed it, so it may be cleared.
    composed: bool = True
    salt: str = field(default_factory=lambda: secrets.token_hex(16))
    words_digest: str = ""
    box_digest: str = ""
    box_swallowed: bool = False
    box_enters: int = 0
    #: Line breaks the words end on.
    trail: int = 0
    #: The words were once seen in the box.
    seen: bool = False
    #: They were still there after the first Enter.
    unsent: bool = False
    #: The sender has been told it did not go.
    told: bool = False
    restored: bool = False
    last_enter_at: float = 0.0
    #: The session's prompt count before the Enter.
    submits: int = 0
    #: A Ctrl-U of Dark Army's has taken part of it off the box.
    clearing: bool = False
    #: The box as it was when a Ctrl-U moved nothing: no more are pressed
    #: while it stays so. Memory only.
    unmoved: Optional[input_draft.Reading] = None
    #: A reload retype has taken the line over.
    superseded: bool = False
    #: The hand-off this line carries: the delegation record it made
    #: (`token`), its kind and the routed card.
    token: str = ""
    delegate_kind: str = ""
    route: str = ""


@dataclass
class Port:
    """What the helper needs of one terminal. `read` answers None where there
    is no box to read (no grid, Codex, Grok)."""
    write: Callable[[str], bool]
    drain: Optional[Callable[[], Awaitable[bool]]]
    read: Callable[[], Optional[input_draft.Reading]]
    may_press: Callable[[Line], bool]
    prompts: Callable[[str], int]
    done: Callable[[Line, str], None]
    #: An answer is wanted first: the screen says so
    #: (`input_draft.answer_hint`), a window covers the box
    #: (`input_draft.window_over_box`), or a permission prompt or question is
    #: reported on the terminal's session. Unsure is yes
    #: (`daemon._dialog_in_the_way`).
    hint: Callable[[], bool] = lambda: False
    #: Before a line's first byte: close the one window that may be closed.
    #: A word says one is still there.
    way: Optional[Callable[[], Awaitable[str]]] = None


#: handle -> the last line typed there.
RECORDS: dict = {}


def spell_tabs(text: str) -> str:
    """A tab as the four spaces Claude Code draws for it. Typed as a tab it
    moves that cursor by one only, so every later piece lands three
    characters early per tab and the end of the tab's own piece is left at
    the end of the message. Inside a bracketed paste it is read in order and
    stays a tab."""
    if text.startswith("\x1b[200~"):
        return text
    return text.replace("\t", "    ")


def clean(text: str) -> str:
    return "".join(c for c in str(text or "").replace("\t", " ")
                   if c == "\n" or (c >= " " and c != "\x7f"))


def make(handle: str, text: str, composed: bool) -> Optional[Line]:
    words = clean(text)
    if not words.strip():
        return None
    return Line(handle=handle, at=time.monotonic(), wall=time.time(),
                words=words, composed=composed,
                sender="dark_army" if composed else "person",
                trail=len(words) - len(words.rstrip("\n")))


def digest(salt: str, text: str) -> str:
    return hashlib.sha256(
        (salt + "\0" + input_draft.fold(text)).encode("utf-8", "replace")
    ).hexdigest()


# --- the judge --------------------------------------------------------------


def _proved(reading: input_draft.Reading, line: Line) -> bool:
    """Every Enter written shows as a line break under the words."""
    words = line.words
    if words is not None and words.rstrip("\n")[-1:] in (" ", "\t"):
        return False
    return (line.enters > 0 and reading.breaks is not None
            and reading.breaks - line.trail == line.enters)


def _hidden_breaks(words: str, shown: int) -> int:
    """Line breaks in the part of `words` after its first `shown` folded
    characters."""
    taken = 0
    for i, char in enumerate(words):
        taken += len(input_draft.fold(char))
        if taken >= shown:
            return words[i + 1:].count("\n")
    return 0


def judge(reading: input_draft.Reading, line: Line) -> str:
    """What the box says about `line`."""
    if reading.state == input_draft.UNREAD:
        return input_draft.UNREAD
    if reading.state == input_draft.EMPTY:
        return NOT_THERE
    shown = input_draft.fold(reading.text)
    if line.words is None:
        found = digest(line.salt, reading.text)
        if found == line.words_digest:
            return SWALLOWED if _proved(reading, line) else OWN
        if found == line.box_digest:
            return (SWALLOWED if line.box_swallowed
                    and line.enters == line.box_enters else OWN)
        return OTHER
    words = input_draft.fold(line.words)
    piece = input_draft.OWN_PIECE_CHARS
    if line.clearing and shown and (
            words.startswith(shown) or (reading.partial and shown in words)):
        return OWN               # what a clear has left so far
    if shown == words or (reading.partial and len(shown) >= piece
                          and words.endswith(shown)):
        return SWALLOWED if _proved(reading, line) else OWN
    placeholder = _PLACEHOLDER.search(shown)
    if placeholder:
        head = shown[:placeholder.start()]
        if len(head) >= piece and words.startswith(head):
            extra = int(placeholder.group(1) or 0)
            hidden = _hidden_breaks(line.words, len(head))
            if line.enters and extra == hidden + line.enters:
                return SWALLOWED
            if extra == hidden:
                return OWN
        return OTHER
    if (words in shown or words.startswith(shown) or "[Pastedtext#" in shown
            or (len(shown) >= piece and shown in words)):
        return OTHER
    return NOT_THERE


def _note_box(line: Line, reading: input_draft.Reading, verdict: str) -> None:
    line.seen = True
    line.box_digest = digest(line.salt, reading.text)
    line.box_swallowed = verdict == SWALLOWED
    line.box_enters = line.enters


# --- typing -------------------------------------------------------------------


def press(port: Port, line: Line) -> bool:
    """One more bare Enter, only where the port allows it. Nothing is awaited
    between the question and the byte."""
    if (line.superseded or line.enters >= MAX_ENTERS
            or not port.may_press(line)):
        return False
    if not port.write("\r"):
        return False
    line.enters += 1
    line.last_enter_at = time.monotonic()
    return True


def _arrived(reading: input_draft.Reading, target: str) -> str:
    """`here`, `behind` (the program has not read it all yet) or `other`."""
    if not target:
        return "here"
    if reading.state == input_draft.EMPTY:
        return "behind"
    if reading.state != input_draft.DRAFT:
        return "other"
    shown = input_draft.fold(reading.text)
    if shown == target or (reading.partial
                           and len(shown) >= input_draft.OWN_PIECE_CHARS
                           and target.endswith(shown)):
        return "here"
    if shown and (target.startswith(shown)
                  or (reading.partial and shown in target)):
        return "behind"
    return "other"


async def _type(port: Port, pieces: list, look: bool, gap: float) -> str:
    """The words, piece by piece: `""`, or why they did not all go."""
    written = ""
    behind = 0.0
    for index, piece in enumerate(pieces):
        if index and not look:
            await asyncio.sleep(gap)
        if port.hint():
            return REFUSED            # opened since the last piece
        if not port.write(piece):
            return GONE
        if port.drain is not None and not await port.drain():
            return BUSY
        written += piece
        if port.hint():
            return REFUSED            # no further piece, and no Enter
        if not look:
            continue
        target = input_draft.fold(clean(written))
        stray = None
        last = time.monotonic()
        while True:
            reading = port.read()
            if reading is None:
                look = False
                break
            state = _arrived(reading, target)
            if state == "here":
                break
            now = time.monotonic()
            if state == "behind":
                stray = None
                behind += now - last
                if behind >= BEHIND_SECONDS:
                    return BUSY
            else:
                stray = now if stray is None else stray
                if now - stray >= STRAY_SECONDS:
                    look = False          # unsure: the old gaps from here
                    break
            last = now
            await asyncio.sleep(LOOK_SECONDS)
    return ""


async def _look(port: Port, line: Line, held: bool) -> str:
    """After the Enter: was the line taken?"""
    started = time.monotonic()
    since = None
    reading = None
    verdict = input_draft.UNREAD
    while True:
        reading = port.read()
        if reading is None:
            return UNSEEN
        verdict = judge(reading, line)
        ours = verdict in (OWN, SWALLOWED)
        if reading.state != input_draft.UNREAD:
            if held and (reading.state == input_draft.EMPTY
                         or verdict == NOT_THERE):
                return TAKEN
            if port.prompts(line.session_id) > line.submits and not ours:
                return TAKEN
        now = time.monotonic()
        if ours:
            held = True
            _note_box(line, reading, verdict)
        if verdict == SWALLOWED:
            line.unsent = True
            if since is None:
                since = now
            elif now - since >= SWALLOWED_AGAIN_SECONDS:
                if press(port, line):
                    since = None
                    continue
        else:
            since = None
        if now - started >= INLINE_SECONDS or (
                since is None
                and now - line.last_enter_at >= ENTER_LOOK_SECONDS):
            break
        await asyncio.sleep(LOOK_SECONDS)
    if verdict in (OWN, SWALLOWED):
        line.unsent = True
    return UNSEEN if verdict == input_draft.UNREAD else PENDING


async def put(port: Port, text: str, line: Optional[Line], *, chunk: int,
              gap: float, enter_gap: float,
              still_clear: Optional[Callable[[], bool]] = None,
              drain_enter: bool = True,
              entered: Optional[Callable[[], None]] = None) -> str:
    """Type `text` and Enter, under the handle's lock. `line` is the record of
    the words (None for a bare Enter). Unfenced tabs go out as spaces (`spell_tabs`).
    `port.hint` (a dialog reported or on the screen) is asked before the
    first byte, before and after each piece and right before the Enter;
    `still_clear`, what the caller asks beyond that, after the pause and
    right before the Enter. `port.way` goes first.
    `entered` is called as soon as the first Enter is written."""
    if text and port.way is not None and await port.way():
        return WINDOW
    if text and port.hint():
        return ASKING
    reading = port.read() if line is not None else None
    look = reading is not None
    if line is not None:
        old = RECORDS.get(line.handle)
        if (old is not None and old is not line and old.state == ENTERED
                and look and old.seen and judge(reading, old) == NOT_THERE):
            # Taken, or cleared by Dark Army, before the watch looked.
            port.done(old, CLEARED if old.clearing else TAKEN)
        line.state = TYPING
        RECORDS[line.handle] = line
    text = spell_tabs(text)
    pieces = [text[i:i + chunk] for i in range(0, len(text), chunk)]
    failed = await _type(port, pieces, look, gap)
    if failed:
        return _settle(port, line, failed)
    await asyncio.sleep(enter_gap)
    if ((still_clear is not None and not still_clear())
            or (text and port.hint())):
        return _settle(port, line, REFUSED)
    if line is None:
        if not port.write("\r"):
            return GONE
        if entered is not None:
            entered()
        if drain_enter and port.drain is not None and not await port.drain():
            return BUSY
        return UNTRACKED
    held = False
    if look:
        before = port.read()
        if before is not None and judge(before, line) in (OWN, SWALLOWED):
            held = True
            _note_box(line, before, OWN)
    line.submits = port.prompts(line.session_id)
    line.words_digest = digest(line.salt, line.words or "")
    if not port.write("\r"):
        return _settle(port, line, GONE)
    line.enters = 1
    line.last_enter_at = time.monotonic()
    if entered is not None:
        entered()
    if drain_enter and port.drain is not None and not await port.drain():
        return _settle(port, line, BUSY)
    if not look:
        return _settle(port, line, UNTRACKED)
    line.state = ENTERED
    return _settle(port, line, await _look(port, line, held))


def _settle(port: Port, line: Optional[Line], result: str) -> str:
    """The record after `result`, and the daemon told."""
    if line is None:
        return result
    if RECORDS.get(line.handle) is not line or line.superseded:
        return result
    if result in (PENDING, UNSEEN):
        line.state = ENTERED
        port.done(line, result)
        return result
    if result == TAKEN:
        del RECORDS[line.handle]
    elif result != GONE and line.composed:
        line.state = HELD_BACK       # Dark Army's own: cleared next time
    else:
        del RECORDS[line.handle]     # a person's left unsent is theirs
    port.done(line, result)
    return result


# --- across a restart --------------------------------------------------------


def saveable() -> list:
    """The records worth keeping: in flight or unresolved, and once seen."""
    rows = []
    for line in RECORDS.values():
        if line.state not in (TYPING, ENTERED, CLEARED) or not line.seen:
            continue
        rows.append({
            "handle": line.handle, "pid": line.pid,
            "session_id": line.session_id, "wall": line.wall,
            "state": line.state, "enters": line.enters, "kind": line.kind,
            "sender": line.sender, "composed": line.composed,
            "salt": line.salt,
            "words": line.words_digest or digest(line.salt, line.words or ""),
            "box": line.box_digest, "swallowed": line.box_swallowed,
            "box_enters": line.box_enters, "trail": line.trail,
            "told": line.told, "clearing": line.clearing,
            "token": line.token,
            "delegate_kind": line.delegate_kind, "route": line.route,
        })
    return rows[-MAX_SAVED:]


_WRITE_LOCK = threading.Lock()
_written: dict = {}


def save(path, rows: list, sequence: int) -> None:
    """Write `rows`, 0600, unless a later snapshot has been written."""
    with _WRITE_LOCK:
        key = str(path)
        if sequence < _written.get(key, 0):
            return
        _written[key] = sequence
        if not rows and not os.path.exists(key):
            return
        tmp = f"{key}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"v": 1, "lines": rows}, fh)
        os.replace(tmp, key)


def load(path) -> list:
    """The saved rows; a missing or damaged file is none."""
    try:
        with open(path, encoding="utf-8") as fh:
            rows = json.load(fh)["lines"]
        return [r for r in rows if isinstance(r, dict)][:MAX_SAVED]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def restore(row: dict) -> Optional[Line]:
    """A `Line` without its words from a saved row, or None."""
    try:
        handle, salt = str(row["handle"]), str(row["salt"])
        if not handle or not salt:
            return None
        now = time.monotonic()
        return Line(
            handle=handle, at=now, wall=float(row.get("wall") or 0.0),
            pid=int(row.get("pid") or 0),
            session_id=str(row.get("session_id") or ""),
            state=CLEARED if row.get("state") == CLEARED else ENTERED,
            enters=max(1, int(row.get("enters") or 0)),
            sender=str(row.get("sender") or "dark_army"),
            kind=str(row.get("kind") or ""),
            composed=row.get("composed") is True, salt=salt,
            words_digest=str(row.get("words") or ""),
            box_digest=str(row.get("box") or ""),
            box_swallowed=row.get("swallowed") is True,
            box_enters=int(row.get("box_enters") or 0),
            trail=int(row.get("trail") or 0), seen=True, unsent=True,
            told=row.get("told") is True, restored=True, last_enter_at=now,
            clearing=row.get("clearing") is True,
            token=str(row.get("token") or ""),
            delegate_kind=str(row.get("delegate_kind") or ""),
            route=str(row.get("route") or ""))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
