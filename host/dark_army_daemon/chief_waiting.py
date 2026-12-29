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
import unicodedata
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
#: A risky question's line under its head, and why a code on it is asked
#: again (`docs/chief-agent.md`, *Risky ones*). `{codes}` are its own.
RISKY_HOW = ("Send {codes} alone, from Dark Army's own chat on the Mac or "
             "phone.")
ALONE_WHY = {
    "not_alone": ("not answered; send {codes} as the whole line, one answer "
                  "at a time, or press it on the Mac or phone"),
    "no_door": ("not answered; that line cannot be counted (it has to be typed "
                "fresh, after the list is on screen, within 10 minutes): send "
                "{codes} again from this chat in Dark Army on the Mac or "
                "phone, or press it there"),
    "not_shown": ("not answered; the list was not printed exactly as Dark Army "
                  "drew it; type /waiting again"),
    "named": ("not answered; an agent wrote that code in its own words, so "
              "answer this one on the Mac or phone"),
    "older": ("not answered; this question is older than this chat, so answer "
              "this one on the Mac or phone"),
}
#: How long a line Dark Army carried in can answer a risky question.
HEARD_SECONDS = 600.0
#: One code and nothing else: the only shape a risky answer takes.
_CODE_RE = re.compile(r"[0-9]{1,4}[a-d]{1,4}", re.IGNORECASE)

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
    #: A future of the transcript's `anchor` as the line was sent.
    stood: object = None


def folded_words(text) -> str:
    return " ".join(str(text or "").split())


def words_digest(text) -> str:
    return hashlib.sha256(
        folded_words(text).encode("utf-8", "replace")).hexdigest()


def is_code(text) -> bool:
    return bool(_CODE_RE.fullmatch(str(text or "").strip()))


def alone_line(line: PersonLine, heard: Optional[Heard], shown_at: float,
               now: float, offered=frozenset()) -> str:
    """`""` when the person's line may answer a risky question (a test limit
    included), else the key of `ALONE_WHY`. `heard` is this session's newest
    noted line, `offered` the choices he has drawn as buttons since the
    question was filed."""
    if not is_code(line.text):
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
    #: Numbers "all recommended" left: risky ones, ones with no option and
    #: cards' questions.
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


def began_at(lines) -> float:
    """When this chat's record starts: its first dated line, 0 with none."""
    return next((at for _offset, obj in _records(lines)
                 if (at := _when(obj.get("timestamp")))), 0.0)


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


def _unmarked(text, instead: str = "") -> str:
    """`text` with its Markdown marks replaced by `instead`, its case kept."""
    return " ".join(re.sub(r"[*_`~#>|\\]", instead, str(text or "")).split())


def _bare(text) -> str:
    return _unmarked(text).casefold()


#: Stands where a comment stood, so no line that held one reads as drawn.
_HIDDEN = "\0"
#: A code fence's opening line with words after it: they are not drawn, or
#: only as a small label.
_FENCE_WORDS_RE = re.compile(r"[\s>*+\-0-9.)]*(?:```|~~~)(?=.*[^\s`~])")
#: A comment closed on its own line, by every reader's rules: no `--` in it
#: and no `>` or `->` at its start.
_MARKER_RE = re.compile(r"\s*<!--(?!-?>)(?:(?!--|<!).)*-->\s*")


def _seen_lines(said: str) -> list:
    """The lines of `said` a person can read. An HTML comment is not drawn:
    one never closed hides all that follows. A line that holds part of one, or
    words behind a code fence, matches nothing."""
    out, pos = [], 0
    while True:
        start = said.find("<!--", pos)
        if start < 0:
            out.append(said[pos:])
            break
        out += [said[pos:start], _HIDDEN]
        end = said.find("-->", start + 4)
        if end < 0:
            break
        pos = end + 3
    return [_HIDDEN if _FENCE_WORDS_RE.match(line) else _bare(line)
            for line in "".join(out).splitlines()]


def _raw_lines(text) -> list:
    """The lines of `text` as they are, without blank ends."""
    return [line.rstrip() for line in str(text or "").strip().split("\n")]


def shown_in(number: int, entry: dict, said: str) -> bool:
    """Whether the numbered question, its reason and every option line of
    `entry` stand in what the Chief Agent wrote and the person could read,
    whole lines in their drawn order, white space and Markdown aside."""
    written = iter(_seen_lines(said))
    return all(_bare(line) in written for line in proof_lines(number, entry))


def shown_alone(number: int, entry: dict, records: list, texts) -> bool:
    """Whether one thing he wrote (`records`, `(at, text)`) is a text Dark
    Army returned that holds this question, character for character: an extra
    mark can hide a line or strike it out. Only markers on lines of their own
    (`bob-tldr`) may follow it."""
    drawn = [_raw_lines(text) for text in texts]

    def alone(text) -> bool:
        lines = _raw_lines(text)
        while lines and (not lines[-1] or _MARKER_RE.fullmatch(lines[-1])):
            lines.pop()
        return lines in drawn

    return any(alone(text) and shown_in(number, entry, text)
               for _at, text in records)


def _own_lines(said: str, texts) -> list:
    """The lines of `said` without each whole text of `texts` in it. A part of
    one, such as a single option line, stays: quoting it is his own choice."""
    lines = _raw_lines(said)
    for text in sorted({tuple(_raw_lines(t)) for t in texts} - {()},
                       key=len, reverse=True):
        block, size, at = list(text), len(text), 0
        while at + size <= len(lines):
            if lines[at] == block[0] and lines[at:at + size] == block:
                lines[at:at + size] = [""]
            at += 1
    return lines


def filed_words(entry: dict) -> str:
    """Every word of a listed entry that an agent or a card wrote."""
    asked = [entry, *(entry.get("questions") or [])]
    words = [entry.get(k) for k in ("who", "about", "holds", "link")]
    for one in asked:
        words += [one.get("header"), one.get("question")]
        for option in one.get("options") or []:
            words += [option.get("label"), option.get("detail")]
    return "\n".join(str(w) for w in words if w)


def named_code(number: int, said: str, texts, letters: int = 1) -> bool:
    """Whether a line he wrote, outside a whole text of `texts` (what Dark
    Army returned), holds `number` with a letter (up to `letters` of them, one
    per part). `47A`, `47a`, `47-A`, `47:A`, `47.A` and `47 (A)` are codes;
    after a space only capitals are, so an article or a word is not. A number
    inside a word, a hash or a version is not. Each line is searched with its
    Markdown marks taken out and again with them as spaces."""
    mark = r"[:,=\-\u2010-\u2015]"
    most = max(1, letters)
    code = re.compile(
        rf"(?<![0-9A-Za-z])(?<![0-9]\.){number}"
        rf"(?:(?:{mark}|[./]|\s*\(\s*)?[A-Da-d]{{1,{most}}}"
        rf"|(?:\s+{mark}?\s*|{mark}\s+)[A-D]{{1,{most}}})(?![A-Za-z0-9])")

    def plain(line) -> str:
        # Full-width and invisible characters read as the plain ones.
        return "".join(ch for ch in unicodedata.normalize("NFKC", line)
                       if unicodedata.category(ch) != "Cf")

    return any(code.search(_unmarked(line)) or code.search(_unmarked(line, " "))
               for line in map(plain, _own_lines(said, texts)))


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


def _option_lines(options: list, number="") -> list:
    """Each option beside its whole code; a part's (no `number`) by letter."""
    out = []
    for i, option in enumerate(options):
        label = str(option.get("label") or "")
        detail = str(option.get("detail") or "")
        words = f"{label} \u2014 {detail}" if detail else label
        mark = " (recommended)" if i == 0 else ""
        out.append(f"- **{number}{_letter(i)}** {words}{mark}")
    return out


def is_risky(entry: dict) -> bool:
    """A listed entry the chat answers only by one code sent alone
    (`chief.chat_risky`, set on the entry when the list is drawn)."""
    return (bool(entry.get("risky")) or bool(entry.get("limit"))
            or entry.get("lane") == "risky")


def _lettered(entry: dict) -> bool:
    """Whether this entry has letters to answer it with."""
    parts = entry.get("questions") or []
    if parts:
        return all(p.get("options") for p in parts)
    return bool(entry.get("options"))


def _joined(words: list) -> str:
    if len(words) < 2:
        return "".join(words)
    return ", ".join(words[:-1]) + " or " + words[-1]


def codes(number: int, entry: dict) -> str:
    """What to type for this question, `""` when it has no letters."""
    if not _lettered(entry):
        return ""
    parts = entry.get("questions") or []
    if parts:
        return (f"{number} and one letter for each part, such as "
                f"{number}{'A' * len(parts)}")
    return _joined([f"{number}{_letter(i)}"
                    for i in range(len(entry["options"]))])


def _question_line(number: int, entry: dict) -> str:
    head = f"RISKY \u00b7 {number}." if is_risky(entry) else f"{number}."
    return f"**{head}** {entry.get('question') or ''}"


def _head_lines(number: int, entry: dict) -> list:
    out = [_question_line(number, entry)]
    if is_risky(entry):
        how = codes(number, entry)
        out.append(RISKY_HOW.format(codes=how) if how
                   else f"This one is {ON_THE_APPS}.")
    return out


def _part_lines(number: int, part: dict) -> list:
    head = str(part.get("header") or "")
    return [f"Part {number}{': ' + head if head else ''}. "
            f"{part.get('question') or ''}",
            *_option_lines(part.get("options") or [])]


def _answer_lines(number: int, entry: dict) -> list:
    parts = entry.get("questions") or []
    if parts:
        return [line for i, part in enumerate(parts, 1)
                for line in _part_lines(i, part)]
    return _option_lines(entry.get("options") or [], number)


def _reason_lines(entry: dict) -> list:
    """Who asks, about what, what it holds up and the link."""
    facts = [f"{entry.get('who') or 'An agent'} asks"]
    if entry.get("about"):
        facts.append(str(entry["about"]))
    return [" \u00b7 ".join(facts)] + [
        str(entry[k]) for k in ("holds", "link") if entry.get(k)]


def proof_lines(number: int, entry: dict) -> list:
    """The lines of `entry_text` that say what is being answered and why: the
    numbered question, the risky mark, the reason and every option."""
    out = (_head_lines(number, entry) + _reason_lines(entry)
           + _answer_lines(number, entry))
    return "\n".join(out).splitlines()


def _last_line(number: int, entry: dict) -> str:
    how = codes(number, entry)
    if is_risky(entry):
        return f"Type {how}, nothing else." if how else ""
    if not how:
        if entry.get("questions"):
            return f"This one is {ON_THE_APPS}."
        return (f"No choices came with this one. Type {number}: and your own "
                "words.")
    if entry.get("questions"):
        return f"Type {how}."
    return f"Type {how}. Or {number}: and your own words."


def example(listed: dict) -> str:
    """The page's invitation to answer several at once, over `listed`
    (`{number: entry}`), naming no risky number."""
    usable = [(n, e) for n, e in listed.items()
              if not is_risky(e) and _lettered(e)]
    if len(usable) < 2:
        return ""
    like = []
    for i, (number, entry) in enumerate(usable[:2]):
        parts = entry.get("questions") or []
        second = i and len(entry.get("options") or []) > 1
        like.append(f"{number}" + ("A" * len(parts) if parts
                                   else _letter(1 if second else 0)))
    return f"Several at once: {' '.join(like)}, or \"all recommended\"."


def entry_text(number: int, entry: dict) -> str:
    """One numbered question, as printed in the chat."""
    lines = proof_lines(number, entry)
    last = _last_line(number, entry)
    if last:
        lines.append(last)
    return "\n".join(lines)


def page_text(entries: list, remaining: int, snoozed: int) -> str:
    """One page: `entries` is `[(number, entry)]`."""
    blocks = [entry_text(number, entry) for number, entry in entries]
    tail = []
    if remaining:
        tail.append(f"{remaining} more: say \"more\".")
    if snoozed:
        tail.append(f"{snoozed} snoozed, not listed.")
    several = example(dict(entries))
    if several:
        tail.append(several)
    if tail:
        blocks.append("\n".join(tail))
    return "\n\n".join(blocks)


# --- the reply -----------------------------------------------------------------


_OWN_RE = re.compile(r"(?:^|(?<=[\s,]))([0-9]{1,4})\s*:(.*)$")
#: One piece of a line: a number with its letters (attached, after a dash, or
#: one letter after a space), a number with a dash and a digit, or bare
#: letters.
_PIECE_RE = re.compile(
    r"(?:(?P<number>[0-9]{1,4})"
    r"(?:(?:[-\u2013]?(?P<letters>[a-d]{1,4}))"
    r"|(?:[-\u2013](?P<digit>[1-4]))"
    r"|(?:\s+(?P<spaced>[a-d])))"
    r"|(?P<bare>[a-d]{1,4}))(?=$|[\s,])")
_SEPARATORS_RE = re.compile(r"(?:\s|,|\band\b)*")
#: A number that stands where a code would, and one with something after it
#: that makes it a code.
_LEADING_RE = re.compile(r"^[^\S\n]*([0-9]{1,4})(?![0-9])", re.MULTILINE)
_NAMED_RE = re.compile(r"(?<![\w\-\u2013])[0-9]{1,4}(?![0-9])")
_CODELIKE_RE = re.compile(
    r"(?<![\w\-\u2013])[0-9]{1,4}(?=\s*(?:[:\-\u2013]|[a-d]{1,4}(?![a-z])))")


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


def _digit_letter(digit: str, entry: dict) -> str:
    """`4-1` as that question's first letter, or `""` where the digit could
    mean something else."""
    options = entry.get("options") or []
    if entry.get("questions") or any(
            re.search(r"[0-9]", f"{o.get('label') or ''} "
                      f"{o.get('detail') or ''}") for o in options):
        return ""
    return "abcd"[int(digit) - 1]


def _named_codes(number: int, entry: dict) -> str:
    how = codes(number, entry)
    if is_risky(entry):
        return (f"{how}, alone (RISKY)" if how
                else f"{number} is {ON_THE_APPS} (RISKY)")
    if not how:
        return f"{number}: and your own words"
    if entry.get("questions"):
        return (f"{number}{'A' * len(entry['questions'])} (one letter for "
                "each part)")
    return how


def _bad(text: str, listed: dict, page=None) -> Reply:
    """Nothing was read: name the codes that work, never the person's
    words."""
    said = str(text or "").casefold()
    wanted = [int(n) for n in _NAMED_RE.findall(said)]
    # A line's first number is meant as a question's, whatever follows it.
    missing = sorted({int(n) for n in _CODELIKE_RE.findall(said)
                      + _LEADING_RE.findall(said)} - set(listed))
    numbers = [n for n in listed if n in wanted] or [
        n for n in listed if page is None or n in page]
    problem = "Nothing was answered: that reply could not be read."
    for number in missing:
        problem += f" {number} is not on the last list."
    named = " \u00b7 ".join(_named_codes(n, listed[n]) for n in numbers)
    if named:
        problem += f" Type exactly: {named}."
    return Reply(problem=problem)


def _read_pieces(line: str, listed: dict) -> Optional[list]:
    """The picks of one line's codes, or None when any of it is not one."""
    picks = []
    at = _SEPARATORS_RE.match(line).end()
    while at < len(line):
        match = _PIECE_RE.match(line, at)
        if not match:
            return None
        if match["bare"]:
            # A lone letter counts only for one ordinary question.
            if len(listed) != 1 or is_risky(next(iter(listed.values()))):
                return None
            number = next(iter(listed))
        else:
            number = int(match["number"])
        entry = listed.get(number)
        if entry is None:
            return None
        letters = (match["bare"] or match["letters"] or match["spaced"]
                   or _digit_letter(match["digit"], entry))
        pick = letters and _letter_pick(number, letters, entry)
        if not pick:
            return None
        picks.append(pick)
        at = _SEPARATORS_RE.match(line, match.end()).end()
    return picks


def _own_pick(number: int, words: str, entry: Optional[dict]):
    """`47: words` as a pick: a lone letter of that question is its code."""
    if not entry or entry.get("questions") or not words:
        return None
    letter = words.rstrip(". ").casefold()
    if len(letter) == 1 and letter in "abcd":
        pick = _letter_pick(number, letter, entry)
        if pick:
            return pick
    return {"number": number, "option": 0, "text": words, "parts": None}


def read_reply(text: str, listed: dict, page=None) -> Reply:
    """The whole line(s) as picks over `listed` (`{number: entry}`), or a
    problem and no picks at all. `page` is the numbers last printed."""
    whole = str(text or "").strip()
    if whole.rstrip(".!").casefold() == "all recommended":
        picks, risky, left = [], [], []
        for number, entry in sorted(listed.items()):
            parts = entry.get("questions") or []
            if is_risky(entry):
                risky.append(number)
                continue
            # A parked question is often hard to undo: one at a time.
            if (entry.get("source") == "card"
                    or not (parts or entry.get("options"))):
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
        found = _read_pieces(line.casefold().rstrip(". "), listed)
        if found is None:
            return _bad(whole, listed, page)
        picks.extend(found)
        if own:
            number = int(own.group(1))
            pick = _own_pick(number, words, listed.get(number))
            if not pick:
                return _bad(whole, listed, page)
            picks.append(pick)
    numbers = [p["number"] for p in picks]
    if not picks or len(numbers) != len(set(numbers)):
        return _bad(whole, listed, page)
    return Reply(picks=picks)
