"""/waiting, the pure half: draw the question queue for the Chief Agent's
chat, read the person's short reply, and pick their newest line out of his
transcript (`docs/chief-agent.md`, *Typing /waiting*).

The person's words decide an answer, so every reading here fails closed: a
line that is not surely an answer answers nothing, and a line of unknown
origin counts as the person's newest one.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import NamedTuple, Optional

from . import chief

#: How many questions one `show` / `more` lists.
PAGE = 5
NO_LIST = "There is no list to answer; type /waiting again."
NOT_NEWER = ("The person has not typed anything since the last list, so it "
             "stays as it is.")
ON_THE_APPS = "answered on the Mac or phone"
#: A test-limit question's last line in the list, and why a pick on it is
#: asked again (`docs/chief-agent.md`, *A test limit in the chat*).
LIMIT_HOW = ("Answer this one by itself: send {n}A or {n}B, nothing else, from "
             "this chat in Dark Army on the Mac or phone, or press it there.")
LIMIT_WHY = {
    "not_alone": ("not raised; send {n}A or {n}B as the whole line, one "
                  "answer at a time, or press it on the Mac or phone"),
    "no_door": ("not raised; that line cannot be counted (it has to be typed "
                "fresh, after the list is on screen, within 10 minutes): send "
                "{n}A or {n}B again from this chat in Dark Army on the Mac or "
                "phone, or press it there"),
}
#: How long a line Dark Army carried in can answer a test limit.
HEARD_SECONDS = 600.0
_LIMIT_PICK_RE = re.compile(r"\d{1,3}[ab]", re.IGNORECASE)

#: Openings of the lines Dark Army itself types into a tab. Everything else
#: of human origin is the person's.
DARK_ARMY_OPENINGS = (
    chief.BRIEFING_HEAD + " from Dark Army",
    chief.OWN_ANSWER_HEAD,
    chief.OWN_ANSWERS_HEAD,
    chief.RELAY_ANSWER_HEAD,
    "Dark Army noticed ",          # `stuck_turn.NUDGE_TEXT`
    "Dark Army is moving ",        # `account_handoff.ask_text`
    chief.OPENING_INTRO,
)


class PersonLine(NamedTuple):
    ident: str
    at: float
    text: str
    #: Where its record starts, in bytes of the lines given.
    offset: int = 0


@dataclass
class Heard:
    """A line a person's own door carried into the Chief Agent's chat. Memory
    only, and the words are never kept."""
    handle: str
    session_id: str
    #: When the person sent it.
    at: float
    digest: str
    counts: bool = True
    #: The one question it was matched to.
    ask_id: str = ""


def folded_words(text) -> str:
    return " ".join(str(text or "").split())


def words_digest(text) -> str:
    return hashlib.sha256(
        folded_words(text).encode("utf-8", "replace")).hexdigest()


def limit_line(line: PersonLine, heard: Optional[Heard], shown_at: float,
               now: float, offered=frozenset()) -> str:
    """`""` when the person's line may answer a test limit, else the key of
    `LIMIT_WHY`. `heard` is this session's newest noted line, `offered` the
    choices he has drawn as buttons since the question was filed."""
    if not _LIMIT_PICK_RE.fullmatch(line.text.strip()):
        return "not_alone"
    if (heard is None or not heard.counts
            or heard.digest != words_digest(line.text)
            or folded_words(line.text).casefold() in offered
            or heard.at <= shown_at
            or not 0 <= now - heard.at <= HEARD_SECONDS
            or line.at < heard.at - FUTURE_SLACK_SECONDS):
        return "no_door"
    return ""


@dataclass
class Reply:
    picks: list = field(default_factory=list)
    #: Numbers "all recommended" left: risky ones, and ones with no option.
    risky: list = field(default_factory=list)
    left: list = field(default_factory=list)
    problem: str = ""


# --- the transcript ------------------------------------------------------------


def _when(value) -> float:
    try:
        return datetime.fromisoformat(
            str(value or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _records(lines):
    """`(offset, record)` of every line that reads, helpers' own left out."""
    offset = 0
    for raw in lines:
        start, offset = offset, offset + len(raw) + 1
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict) and obj.get("isSidechain") is not True:
            yield start, obj


def _human(holder) -> bool:
    origin = holder.get("origin") if isinstance(holder, dict) else None
    return isinstance(origin, dict) and origin.get("kind") == "human"


def _words(content) -> Optional[str]:
    """The typed text of a prompt; None for a tool result or no words."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    texts = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            return None
        if block.get("type") == "text":
            texts.append(str(block.get("text") or ""))
    return "\n".join(texts) if texts else None


def _person_text(obj: dict) -> Optional[str]:
    if obj.get("isMeta") or obj.get("isCompactSummary"):
        return None
    if obj.get("type") == "user":
        if not _human(obj):
            return None
        message = obj.get("message")
        return _words(message.get("content")) if isinstance(message, dict) \
            else None
    if obj.get("type") == "attachment":
        att = obj.get("attachment")
        if (not isinstance(att, dict) or att.get("type") != "queued_command"
                or not _human(att) or att.get("isMeta")
                or att.get("commandMode", "prompt") != "prompt"):
            return None
        return _words(att.get("prompt"))
    return None


def person_lines(lines):
    """Each line the person typed, from a transcript, oldest first."""
    for offset, obj in _records(lines):
        text = _person_text(obj)
        if text is None or not text.strip():
            continue
        if text.lstrip().startswith(DARK_ARMY_OPENINGS):
            continue
        stamp = str(obj.get("timestamp") or "")
        # A line queued mid-turn is timed by when it was typed, so one typed
        # before the list was drawn never reads as a reply to it.
        att = obj.get("attachment")
        if isinstance(att, dict) and att.get("timestamp"):
            stamp = str(att["timestamp"])
        ident = str(obj.get("uuid") or "") or stamp + "|" + text
        yield PersonLine(ident, _when(stamp), text, offset)


def newest_person_line(lines) -> Optional[PersonLine]:
    """The last line the person typed, from a transcript."""
    best = None
    for best in person_lines(lines):
        pass
    return best


def said_records(lines, since: float, before: int) -> list:
    """`(at, text)` of each thing the Chief Agent wrote from `since` up to the
    record at byte `before` (the person's reply)."""
    out = []
    for offset, obj in _records(lines):
        if offset >= before:
            break
        at = _when(obj.get("timestamp"))
        if obj.get("type") != "assistant" or at < since:
            continue
        message = obj.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "text":
                out.append((at, str(block.get("text") or "")))
    return out


def said_text(records: list, since: float,
              until: float = float("inf")) -> str:
    """What was written from `since` and before `until`."""
    return "\n".join(text for at, text in records if since <= at < until)


_ACTIONS_RE = re.compile(r"<!--\s*bob-actions:((?:(?!<!--).)*?)-->",
                         re.IGNORECASE | re.DOTALL)


def offered_choices(said: str) -> set:
    """Every choice any `bob-actions` marker in `said` offered, folded."""
    return {folded_words(part).casefold()
            for found in _ACTIONS_RE.findall(said)
            for part in found.split("|")} - {""}


def _bare(text) -> str:
    return " ".join(re.sub(r"[*_`~#>|\\]", "", str(text or "")).split()).casefold()


def shown_in(number: int, entry: dict, said: str) -> bool:
    """Whether the numbered question and every option line of `entry` stand in
    what the Chief Agent wrote, whole lines in their drawn order, white space
    and Markdown aside."""
    written = iter([_bare(line) for line in said.splitlines()])
    return all(_bare(line) in written for line in proof_lines(number, entry))


# --- the chat's record ---------------------------------------------------------
#
# An answer is read out of his transcript. It must have only grown since the
# list; `docs/chief-agent.md`, *Typing /waiting*, states what that leaves open.

#: How far ahead of the clock the person's line may be stamped.
FUTURE_SLACK_SECONDS = 5.0


def anchor(data: bytes, size: Optional[int] = None) -> tuple:
    """`(size, digest)` of a transcript's first `size` bytes."""
    size = len(data) if size is None else size
    return size, hashlib.sha256(data[:size]).hexdigest()


# --- the list ------------------------------------------------------------------


def digest(item: dict) -> str:
    """Names one stored question with its options, parts and lane, so an
    answer lands only on what the person was shown."""
    body = json.dumps([item.get("question"), item.get("options") or [],
                       item.get("questions") or [], item.get("lane")],
                      sort_keys=True)
    return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()[:16]


def _letter(index: int) -> str:
    return "ABCD"[index] if index < 4 else "?"


def _option_lines(options: list, recommended: bool = True) -> list:
    out = []
    for i, option in enumerate(options):
        label = str(option.get("label") or "")
        detail = str(option.get("detail") or "")
        words = f"{label} \u2014 {detail}" if detail else label
        mark = " (recommended)" if recommended and i == 0 else ""
        out.append(f"- **{_letter(i)}** {words}{mark}")
    return out


def _question_line(number: int, entry: dict) -> str:
    return f"**{number}.** {entry.get('question') or ''}"


def _part_lines(number: int, part: dict) -> list:
    head = str(part.get("header") or "")
    return [f"Part {number}{': ' + head if head else ''}. "
            f"{part.get('question') or ''}",
            *_option_lines(part.get("options") or [])]


def proof_lines(number: int, entry: dict) -> list:
    """The lines of `entry_text` that say what is being answered: the numbered
    question and every option."""
    out = [_question_line(number, entry)]
    parts = entry.get("questions") or []
    for i, part in enumerate(parts, 1):
        out.extend(_part_lines(i, part))
    if not parts:
        out.extend(_option_lines(entry.get("options") or []))
    return "\n".join(out).splitlines()


def is_risky(entry: dict) -> bool:
    """A listed entry the chat may not answer (`chief.chat_risky`, set on the
    entry when the list is drawn)."""
    return bool(entry.get("risky")) or entry.get("lane") == "risky"


def example(listed: dict) -> str:
    """One example reply over `listed` (`{number: entry}`), naming no risky
    number."""
    usable = [(n, e) for n, e in sorted(listed.items()) if not is_risky(e)]
    if not usable:
        limit = min((n for n, e in listed.items() if e.get("limit")),
                    default=0)
        if limit:
            return f"Send one answer at a time, like {limit}A."
        return f"These are {ON_THE_APPS}."
    lettered = [(n, len(e.get("options") or [])) for n, e in usable
                if e.get("options") and not e.get("questions")]
    if lettered:
        like = " ".join(f"{n}{_letter(1 if i and count > 1 else 0)}"
                        for i, (n, count) in enumerate(lettered[:2]))
        own = lettered[:2][-1][0]
        return (f"Reply like {like}, or {own}: your own words, or "
                "\"all recommended\".")
    number, entry = usable[0]
    parts = entry.get("questions") or []
    if parts:
        return (f"Reply like {number}{'A' * len(parts)}, or "
                "\"all recommended\".")
    return f"Reply like {number}: your own words."


def entry_text(number: int, entry: dict, holds: str) -> str:
    """One numbered question, as printed in the chat."""
    lines = [_question_line(number, entry)]
    facts = []
    risky = is_risky(entry)
    if risky:
        facts.append("RISKY")
    facts.append(f"{entry.get('who') or 'An agent'} asks")
    if entry.get("about"):
        facts.append(str(entry["about"]))
    lines.append(" \u00b7 ".join(facts))
    if holds:
        lines.append(holds)
    if entry.get("link"):
        lines.append(str(entry["link"]))
    parts = entry.get("questions") or []
    if parts:
        for i, part in enumerate(parts, 1):
            lines.extend(_part_lines(i, part))
        like = f"{number}" + "".join(
            _letter(0) if i == 0 else _letter(1) for i in range(len(parts)))
        if not risky:
            lines.append(
                f"Answer every part with one letter each, like {like}.")
    elif entry.get("options"):
        lines.extend(_option_lines(entry["options"]))
    elif not risky:
        lines.append(f"Answer in your own words: {number}: your own words")
    if entry.get("limit"):
        lines.append(LIMIT_HOW.format(n=number))
    elif risky:
        lines.append(f"This one is {ON_THE_APPS}.")
    return "\n".join(lines)


def page_text(entries: list, first: int, remaining: int, snoozed: int) -> str:
    """One page: `entries` is `[(entry, holds)]`, numbered from `first`."""
    blocks = [entry_text(first + i, entry, holds)
              for i, (entry, holds) in enumerate(entries)]
    tail = []
    if remaining:
        tail.append(f"{remaining} more: say \"more\".")
    if snoozed:
        tail.append(f"{snoozed} snoozed, not listed.")
    some = ("Other risky" if any(e.get("limit") for e, _holds in entries)
            else "Risky")
    tail.append(example({first + i: e for i, (e, _holds) in enumerate(entries)})
                + f" {some} ones are {ON_THE_APPS}.")
    blocks.append("\n".join(tail))
    return "\n\n".join(blocks)


# --- the reply -----------------------------------------------------------------


_OWN_RE = re.compile(r"(?:^|(?<=[\s,]))(\d{1,3})\s*:(.*)$")
_PICK_RE = re.compile(r"^(\d{1,3})([a-d]{1,4})$")
_SEPARATORS_RE = re.compile(r"(?:\s|,|\band\b)+")


def _letter_pick(number: int, letters: str, entry: dict) -> Optional[dict]:
    parts = entry.get("questions") or []
    choices = [ord(c) - ord("a") + 1 for c in letters]
    if parts:
        if len(choices) != len(parts) or any(
                c > len(p.get("options") or [])
                for c, p in zip(choices, parts)):
            return None
        return {"number": number, "option": 0, "text": "",
                "parts": [(c, "") for c in choices]}
    if len(choices) != 1 or choices[0] > len(entry.get("options") or []):
        return None
    return {"number": number, "option": choices[0], "text": "", "parts": None}


def _bad(listed: dict) -> Reply:
    return Reply(problem=(
        "Nothing was answered: that reply could not be read. "
        + example(listed)))


def read_reply(text: str, listed: dict) -> Reply:
    """The whole line(s) as picks over `listed` (`{number: entry}`), or a
    problem and no picks at all."""
    whole = str(text or "").strip()
    if whole.rstrip(".!").casefold() == "all recommended":
        picks, risky, left = [], [], []
        for number, entry in sorted(listed.items()):
            parts = entry.get("questions") or []
            if is_risky(entry):
                risky.append(number)
                continue
            if not (parts or entry.get("options")):
                left.append(number)
                continue
            picks.append({"number": number, "option": 0 if parts else 1,
                          "text": "",
                          "parts": [(1, "")] * len(parts) if parts else None})
        return Reply(picks=picks, risky=risky, left=left)
    picks: list = []
    for line in whole.splitlines():
        line = line.strip()
        if not line:
            continue
        own = _OWN_RE.search(line)
        words = ""
        if own:
            words = own.group(2).strip()
            line = line[:own.start()]
        tokens = [t for t in _SEPARATORS_RE.split(line.casefold().rstrip(". "))
                  if t]
        for token in tokens:
            match = _PICK_RE.match(token)
            if match:
                number, letters = int(match.group(1)), match.group(2)
            elif len(listed) == 1 and re.fullmatch(r"[a-d]{1,4}", token):
                number, letters = next(iter(listed)), token
            else:
                return _bad(listed)
            entry = listed.get(number)
            pick = entry and _letter_pick(number, letters, entry)
            if not pick:
                return _bad(listed)
            picks.append(pick)
        if own:
            number = int(own.group(1))
            entry = listed.get(number)
            if not entry or entry.get("questions") or not words:
                return _bad(listed)
            picks.append({"number": number, "option": 0, "text": words,
                          "parts": None})
    numbers = [p["number"] for p in picks]
    if not picks or len(numbers) != len(set(numbers)):
        return _bad(listed)
    return Reply(picks=picks)
