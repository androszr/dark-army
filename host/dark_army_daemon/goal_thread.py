"""A goal's thread: the pure rules (`docs/session-state-contract.md`, *A goal's
thread wakes a card by name*).

A goal card's own `card_messages` is one rolling thread its cards post on.
A post may name cards: `@name` wakes that card's live session with one fixed
line, `fyi @name` only tells it. This module holds the words and the
decisions that need no board, no session and no clock of their own:

- `parse` — the `@name` tokens of a post, split at the word `fyi`;
- `members` / `resolve` — who a name reaches inside one goal;
- `cap_allows` — the rolling-hour wake limit;
- `post_rate_allows` / `post_rate_refusal` — the rolling-hour post limit per
  posting card, and the words a refused poster reads;
- `wake_line` — the one line Dark Army types. **It takes no post text, ever**:
  the signature is the argument, and a test pins it;
- `delivery_words`, `reply_words`, `render_read` — what the Mac draws under a
  post, what the poster is told and what a read returns.

Stdlib only and no I/O: `daemon_goal_thread.py` is the half that touches the
board and the lanes.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Sequence

#: At most this many wakes per target card per rolling `WAKE_WINDOW_SECONDS`.
#: Past it a post is still written, as told-only for that card.
WAKES_PER_HOUR = 3
WAKE_WINDOW_SECONDS = 3600.0

#: At most this many posts per posting card (the pilot included) per rolling
#: `POST_WINDOW_SECONDS`. Past it a post is refused in words, stored nowhere
#: and wakes nobody. A person's copies and Dark Army's notes are not counted.
POSTS_PER_HOUR = 20
POST_WINDOW_SECONDS = 3600.0

#: A wake held for a busy card is given up after this long.
HELD_WAKE_SECONDS = 1800.0

#: One post's longest text, and how many posts a read returns.
MAX_POST_CHARS = 2000
READ_POSTS = 20

#: The line Dark Army types is clamped to this (`BobDaemon.MAX_REPLY_CHARS`).
MAX_LINE_CHARS = 2000

#: The pilot's name on the thread: the goal card itself.
PILOT = "pilot"

#: `@name`. Not after a word character or another `@`, so `x@y` is no mention.
MENTION_RE = re.compile(r"(?<![\w@])@([A-Za-z0-9][A-Za-z0-9_-]{0,31})")
_FYI_RE = re.compile(r"\bfyi\b", re.IGNORECASE)
_ID_CHARS = 8


@dataclass(frozen=True)
class Member:
    """One card of a goal: the pilot (the goal card) or a child."""
    card_id: str
    id8: str
    label: str
    keys: tuple
    session_id: str = ""
    live: bool = False
    pilot: bool = False


def _id8(card_id) -> str:
    raw = "".join(re.findall(r"[a-z0-9]+", str(card_id or "").lower()))
    return raw[:_ID_CHARS] or "card"


def _squash(name) -> str:
    """A nickname the way a person types it after `@`: no spaces, lower case."""
    return "".join(str(name or "").split()).lower()


def _plain(text, limit: int) -> str:
    """One line: control characters become spaces, runs of space collapse."""
    flat = "".join(c if ord(c) >= 32 and ord(c) != 127 else " "
                   for c in str(text or ""))
    return " ".join(flat.split())[:limit]


def parse(text) -> tuple:
    """`(wake_names, told_names)`: every `@name` in `text`, lower case, in
    order, once each. Names from the standalone word `fyi` on are told-only;
    a name in both lists is told-only."""
    text = str(text or "")
    split = _FYI_RE.search(text)
    head, tail = (text, "") if split is None else (text[:split.start()],
                                                   text[split.end():])
    wake, told = [], []
    for found in MENTION_RE.finditer(tail):
        name = found.group(1).lower()
        if name not in told:
            told.append(name)
    for found in MENTION_RE.finditer(head):
        name = found.group(1).lower()
        if name not in wake and name not in told:
            wake.append(name)
    return wake, told


def members(goal: Mapping, children: Iterable[Mapping],
            nicknames: Optional[Mapping] = None) -> list:
    """The pilot first, then each child, with every name each answers to: its
    id8, its nickname without spaces, and `pilot` for the goal card."""
    nicknames = nicknames or {}
    out = []

    def one(card: Mapping, pilot: bool) -> Member:
        cid = str(card.get("id") or "")
        sid = str(card.get("session_id") or "")
        nick = str(nicknames.get(sid) or "") if sid else ""
        keys = [_id8(cid)]
        if nick and _squash(nick):
            keys.append(_squash(nick))
        if pilot:
            keys.append(PILOT)
        label = "the pilot" if pilot else (
            f"{nick} ({_id8(cid)})" if nick else _id8(cid))
        live = bool(sid) and str(card.get("link_state") or "") == "live"
        return Member(cid, _id8(cid), label, tuple(keys), sid, live, pilot)

    out.append(one(goal, True))
    for child in children or ():
        out.append(one(child, False))
    return out


def resolve(names: Iterable[str], roster: Sequence[Member],
            caller_card_id: str = "") -> tuple:
    """`(hits, unmatched, ambiguous)` for `names` among `roster`. A name only
    the caller answers to is ignored (a card naming itself); a name two
    members answer to resolves to nobody and is reported as ambiguous."""
    hits, unmatched, ambiguous = [], [], []
    for name in names or ():
        key = str(name or "").lower()
        found = [m for m in roster if key in m.keys]
        if not found:
            if key not in unmatched:
                unmatched.append(key)
            continue
        if len(found) > 1:
            if key not in ambiguous:
                ambiguous.append(key)
            continue
        member = found[0]
        if caller_card_id and member.card_id == str(caller_card_id):
            continue
        if member not in hits:
            hits.append(member)
    return hits, unmatched, ambiguous


def cap_allows(times: Iterable[float], now: Optional[float] = None) -> bool:
    """Whether another wake fits: fewer than `WAKES_PER_HOUR` in the last
    `WAKE_WINDOW_SECONDS`."""
    now = time.time() if now is None else float(now)
    recent = [t for t in times or () if now - float(t) < WAKE_WINDOW_SECONDS]
    return len(recent) < WAKES_PER_HOUR


def post_rate_allows(times: Iterable[float],
                     now: Optional[float] = None) -> bool:
    """Whether another post fits: fewer than `POSTS_PER_HOUR` in the last
    `POST_WINDOW_SECONDS`."""
    now = time.time() if now is None else float(now)
    recent = [t for t in times or () if now - float(t) < POST_WINDOW_SECONDS]
    return len(recent) < POSTS_PER_HOUR


def post_rate_refusal(times: Iterable[float],
                      now: Optional[float] = None) -> str:
    """The plain words a card over its post rate reads: it was not stored,
    woke nobody, and when to try again (the minutes until the oldest counted
    post leaves the window, rounded up, at least one)."""
    now = time.time() if now is None else float(now)
    recent = sorted(float(t) for t in times or ()
                    if now - float(t) < POST_WINDOW_SECONDS)
    wait = (recent[0] + POST_WINDOW_SECONDS - now) if recent else 0.0
    minutes = max(int(-(-wait // 60)), 1)
    unit = "minute" if minutes == 1 else "minutes"
    return (f"This card has already posted {POSTS_PER_HOUR} times in the "
            "last hour, the most one card may. The post was not stored and "
            "woke nobody. Put several points in one post, or post again in "
            f"about {minutes} {unit}.")


def wake_line(poster_name: str, poster_id8: str, goal_title: str) -> str:
    """The one line typed into a woken card. It names who posted and asks the
    card to read the thread. **It takes no post text**: the post is never
    typed. One line, control characters stripped, never a leading `/`."""
    who = _plain(poster_name, 40) or "a card"
    code = _plain(poster_id8, 12)
    goal = _plain(goal_title, 60)
    line = (f"Goal thread: {who}" + (f" ({code})" if code else "")
            + " posted on the goal thread and named you"
            + (f" (goal: {goal})" if goal else "")
            + ". Read the goal thread with dark_army_goal_read, then carry on.")
    return line.lstrip("/ ")[:MAX_LINE_CHARS]


def _list(items: Sequence[str]) -> str:
    items = [str(i) for i in items]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _unmatched_words(unmatched: Sequence[str], ambiguous: Sequence[str]) -> list:
    parts = []
    named = [f"@{n}" for n in unmatched if n != "all"]
    if named:
        parts.append(f"nobody by that name: {_list(named)}")
    if "all" in unmatched:
        parts.append("@all is not a name here: name each card")
    if ambiguous:
        parts.append("more than one card answers to "
                     + _list([f"@{n}" for n in ambiguous])
                     + ", so nobody was named: use the 8-character card id")
    return parts


def delivery_words(woken: Sequence[str], held: Sequence[str],
                   told: Sequence[str], unmatched: Sequence[str] = (),
                   ambiguous: Sequence[str] = (), running: bool = True,
                   capped: Sequence[str] = ()) -> str:
    """The line the Mac draws under a post, in Dark Army's words: who was
    woken, who is waiting to be, who was only told, who matched nobody. `""`
    when the post named nobody."""
    parts = []
    if woken:
        parts.append("Woke " + _list(woken))
    if held:
        parts.append("Waiting to wake " + _list(held))
    if told:
        parts.append("Told " + _list(told))
    for name in capped:
        parts.append(f"{name} hit its wake limit")
    if not running and (woken or held or told or unmatched):
        parts.append("The goal is not running, so nobody was woken")
    parts.extend(p[:1].upper() + p[1:] for p in
                 _unmatched_words(unmatched, ambiguous))
    return " · ".join(parts)


def reply_words(woken: Sequence[str], held: Sequence[str],
                told: Sequence[str], unmatched: Sequence[str] = (),
                ambiguous: Sequence[str] = (), running: bool = True,
                capped: Sequence[str] = ()) -> str:
    """What the poster is told. Names who was woken, who is waiting to be,
    who was only told, and which names matched nobody."""
    sentences = ["Posted on the goal thread."]
    if not running:
        sentences.append("The goal is not running, so nobody was woken.")
    if woken:
        sentences.append("Woke: " + _list(woken) + ".")
    if held:
        sentences.append("Will wake when it stops: " + _list(held) + ".")
    if told:
        sentences.append("Only told: " + _list(told) + ".")
    for name in capped:
        sentences.append(f"{name} hit its wake limit, so it was only told.")
    for part in _unmatched_words(unmatched, ambiguous):
        sentences.append(part[:1].upper() + part[1:] + ".")
    if len(sentences) == 1:
        sentences.append("It named nobody, so nobody was disturbed.")
    return " ".join(sentences)


def author_label(author: str, roster: Sequence[Member],
                 kind: str = "", names: Optional[Mapping] = None) -> str:
    """Who wrote a row: the person, Dark Army (a `note` is always the
    daemon's), a member's label, the agent's name (`names`, session id to
    name) or "an agent". Never a session id."""
    author = str(author or "")
    if kind == "note":
        return "Dark Army"
    if author == "user":
        return "the person"
    for member in roster:
        if member.session_id and member.session_id == author:
            return member.label
    if not author:
        return "someone"
    return str((names or {}).get(author) or "") or "an agent"


def render_read(posts: Sequence[Mapping], roster: Sequence[Member],
                names: Optional[Mapping] = None) -> str:
    """A read's answer: the last `READ_POSTS` rows oldest first, and the names
    a post may use."""
    rows = list(posts or ())[-READ_POSTS:]
    lines = []
    if rows:
        lines.append(f"The last {len(rows)} on the goal thread, oldest first:")
        for row in rows:
            who = author_label(str(row.get("author") or ""), roster,
                               str(row.get("kind") or ""), names)
            text = _plain(row.get("text"), MAX_POST_CHARS)
            lines.append(f"- {who}: {text}")
            delivery = _plain(row.get("delivery"), 600)
            if delivery:
                lines.append(f"  ({delivery})")
    else:
        lines.append("The goal thread is empty.")
    names = []
    for member in roster:
        keys = [k for k in member.keys if k != member.id8]
        shown = f"@{member.id8}" + "".join(f" or @{k}" for k in keys)
        state = "" if member.live else " (not running)"
        names.append(f"{shown} = {member.label}{state}")
    lines.append("Names you can use: " + "; ".join(names) + ".")
    return "\n".join(lines)
