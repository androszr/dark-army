"""Whether a terminal's input box holds unsent words
(`docs/pty-broker-contract.md`, *A draft keeps apart*).

Pure rules: read Claude Code's box off a `vtgrid.Screen`, follow the person's
keys, compare two texts. No I/O and no clock: the caller passes `now`. A
`Screen` parses when read, so read it on the daemon loop only.
"""
from __future__ import annotations

import unicodedata
from typing import NamedTuple, Optional

EMPTY, DRAFT, UNREAD = "empty", "draft", "unread"

#: A key this recent means somebody is typing now: the echo may trail.
KEYS_FRESH_SECONDS = 2.0
#: A terminal report's bytes may arrive apart; no longer than this.
SPLIT_SECONDS = 0.2
#: The shortest piece of Dark Army's own words that names them (a box taller
#: than the window shows only the end).
OWN_PIECE_CHARS = 40

_DIM, _INVERSE = 2, 8
_BLANKS = ("", " ", "\u00a0")


class Reading(NamedTuple):
    state: str
    text: str = ""
    #: Rows under the last row holding words, inside the box; None where that
    #: row is filled to the edge (a wrapped cursor looks like a line break).
    breaks: Optional[int] = None
    #: The box's first rows have scrolled off.
    partial: bool = False


#: What Claude Code 2.1.352 draws above its box while a prompt or a question
#: waits and words are in the box (measured 27 Dec 2026).
#: With ctrl+s bound, `· ctrl+s to stash` follows it.
ANSWER_HINT = "Send or clear your message to answer"
#: The shortest start of it a cut-off line still names.
_HINT_CUT = "Send or clear your"
#: Rows above the box's upper rule the hint is looked for on, up to the
#: nearest rule: a notice may sit between the two (measured: four rows of one
#: at 32 columns).
_HINT_ROWS = 12
#: Rows the upper rule needs over it before a hint that is up must be in
#: sight.
_HINT_ROOM = 8


class Keys(NamedTuple):
    #: When the person last pressed a key (a terminal report is not one).
    at: float
    #: Words were typed and no Enter, Ctrl-U or Ctrl-C has followed.
    open: bool
    paste: bool = False
    #: An escape sequence not yet finished, and when its last byte came.
    pending: bytes = b""
    pending_at: float = 0.0


# --- the box ----------------------------------------------------------------


def _line(row) -> str:
    return "".join(cell[0] for cell in row).rstrip()


def _is_rule(row) -> bool:
    text = _line(row)
    return text.startswith("───") and text.endswith("─")


def _indented(row) -> bool:
    return all(cell[0] in _BLANKS for cell in row[:2])


def read(screen) -> Reading:
    """The box around the cursor: `empty`, `draft` or `unread`."""
    _x, cy = screen.cursor
    lines = screen.lines
    if not 0 <= cy < len(lines) or _is_rule(lines[cy]):
        return Reading(UNREAD)
    bottom = next((y for y in range(cy + 1, len(lines))
                   if _is_rule(lines[y])), None)
    if bottom is None:
        return Reading(UNREAD)
    top = next((y for y in range(cy - 1, -1, -1)
                if _is_rule(lines[y])), None)
    shell = False
    if top is None:
        # A box taller than the window: its first rows have scrolled off.
        if not all(_indented(lines[y]) for y in range(bottom)):
            return Reading(UNREAD)
        first = 0
    else:
        first = top + 1
        marker, gap = lines[first][0][0], lines[first][1][0]
        if marker not in ("❯", "!") or gap not in (" ", "\u00a0"):
            return Reading(UNREAD)
        if not all(_indented(lines[y]) for y in range(first + 1, bottom)):
            return Reading(UNREAD)
        shell = marker == "!"
    cells = [(x, y, lines[y][x]) for y in range(first, bottom)
             for x in range(2, len(lines[y]))]
    hinted = any(c[3] & _DIM and c[0] not in _BLANKS for _x2, _y, c in cells)
    cursor = screen.cursor
    words: list = []
    content = False
    last_row, last_col = -1, 0
    for x, y, (ch, _fg, _bg, attr) in cells:
        if attr & _DIM:
            continue
        if hinted and attr & _INVERSE and (x, y) == cursor:
            continue          # the first letter of a greyed-out hint
        words.append(ch)
        if ch not in _BLANKS:
            content = True
            last_row, last_col = y, x
    text = "".join(words).strip()
    partial = top is None
    breaks = None
    if content and last_col < len(lines[last_row]) - 3:
        breaks = bottom - 1 - last_row
    # Words typed into a `!` box would run as a shell command.
    if shell or content:
        return Reading(DRAFT, text, breaks, partial)
    return Reading(EMPTY if top is not None else UNREAD, "", None, partial)


def _top_rule(screen) -> Optional[int]:
    """The row of the box's upper rule, or None where it has scrolled off."""
    _x, cy = screen.cursor
    lines = screen.lines
    return next((y for y in range(min(cy, len(lines)) - 1, -1, -1)
                 if _is_rule(lines[y])), None)


def hint_hidden(screen) -> bool:
    """Whether the hint, if it were up, might not be seen: it sits above the
    box, with any notice between, so the upper rule needs room over it."""
    top = _top_rule(screen)
    return top is None or top < _HINT_ROOM


def answer_hint(screen) -> bool:
    """Whether the screen says an answer is wanted first: the hint drawn above
    the box. Only in its shape, so ordinary words that open the same way do
    not count: the whole sentence ending its line or followed by `·`, or its
    start on a line cut off (`…`, or at the right edge)."""
    top = _top_rule(screen)
    if top is None:
        return False
    rows = list(screen.lines[max(0, top - _HINT_ROWS):top])
    for y in range(len(rows) - 1, -1, -1):
        if _is_rule(rows[y]):
            del rows[:y + 1]
            break
    wanted, shortest = fold(ANSWER_HINT), len(fold(_HINT_CUT))
    for i in range(len(rows)):
        said = ""
        for row in rows[i:]:          # the sentence may wrap
            text = _line(row)
            piece = fold(text)
            if not piece:
                break
            said += piece
            cut = said.endswith("\u2026")
            head = said[:-1] if cut else said
            if wanted.startswith(head):
                if len(head) >= shortest and (cut or head == wanted
                                              or len(text) >= len(row) - 3):
                    return True
            elif head.startswith(wanted):
                if head[len(wanted):].startswith("\u00b7"):
                    return True
                break             # other words; the hint may be further down
            else:
                break
    return False


# --- the person's keys --------------------------------------------------------


def _sequence(data: bytes, i: int) -> tuple:
    """The escape sequence starting at `data[i]`: `(end, kind)`, `kind` one of
    `report`, `key`, `paste_start`, `paste_end` or `partial`."""
    n = len(data)
    if i + 1 >= n:
        return n, "partial"
    lead = data[i + 1:i + 2]
    if lead == b"[":
        j = i + 2
        if data[j:j + 1] == b"M":                      # X10 mouse
            return (j + 4, "report") if j + 4 <= n else (n, "partial")
        while j < n and not 0x40 <= data[j] <= 0x7e:
            j += 1
        if j >= n:
            return n, "partial"
        params, final = data[i + 2:j], data[j:j + 1]
        if final == b"~" and params in (b"200", b"201"):
            return j + 1, "paste_start" if params == b"200" else "paste_end"
        report = (
            (final in (b"I", b"O") and not params)
            or (final in (b"M", b"m") and params.startswith(b"<"))
            or (final == b"R" and b";" in params)
            or (final in (b"c", b"u", b"y") and params[:1] in (b"?", b">"))
            or (final == b"t" and params))
        return j + 1, "report" if report else "key"
    if lead in (b"]", b"P", b"_", b"^"):              # OSC, DCS replies
        j = i + 2
        while j < n:
            if data[j] == 0x07 and lead == b"]":
                return j + 1, "report"
            if data[j:j + 2] == b"\x1b\\":
                return j + 2, "report"
            j += 1
        return n, "partial"
    if lead == b"O":
        return (i + 3, "key") if i + 2 < n else (n, "partial")
    if lead == b"\x1b":
        return i + 1, "key"
    return i + 2, "key"                                # Alt plus a key


def after_keys(keys: Optional[Keys], data: bytes, now: float) -> Keys:
    """`keys` after the person's bytes `data` reached the terminal."""
    keys = keys or Keys(at=float("-inf"), open=False)
    at, opened, paste = keys.at, keys.open, keys.paste
    data = bytes(data or b"")
    if keys.pending and now - keys.pending_at <= SPLIT_SECONDS:
        data = keys.pending + data
    pending = b""
    i = 0
    while i < len(data):
        byte = data[i]
        if byte == 0x1b:
            end, kind = _sequence(data, i)
            if kind == "partial":
                pending = data[i:]
                if len(pending) == 1:          # a lone Escape is a key
                    at = now
                break
            if kind == "paste_start":
                at, opened, paste = now, True, True
            elif kind == "paste_end":
                at, paste = now, False
            elif kind == "key":
                at = now
            i = end
            continue
        at = now
        if paste:
            opened = True
        elif byte in (0x0d, 0x15, 0x03):
            opened = False
        elif byte >= 0x20 and byte != 0x7f:
            opened = True
        i += 1
    return Keys(at, opened, paste, pending[:256], now if pending else 0.0)


# --- comparing ------------------------------------------------------------


def fold(text: str) -> str:
    """`text` as compared: composed form, no white space, no zero-width,
    format or control characters."""
    return "".join(c for c in unicodedata.normalize("NFC", str(text or ""))
                   if not c.isspace()
                   and unicodedata.category(c) not in ("Cf", "Cc"))


def same_words(box: str, own: str) -> bool:
    """Whether the box shows `own`, however it wrapped."""
    shown = fold(box)
    words = fold(own)
    if not shown:
        return False
    return shown == words or (len(shown) >= OWN_PIECE_CHARS and shown in words)


def holds_line(box: str, line: str) -> bool:
    """Whether the box holds the whole of `line`: exactly it, or, where the
    line is long enough to name itself, with other words around it."""
    shown = fold(box)
    words = fold(line)
    if not words:
        return False
    return shown == words or (len(words) >= OWN_PIECE_CHARS and words in shown)
