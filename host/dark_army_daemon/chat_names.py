"""Card codes in words a person reads become the cards' names.

An agent writes a card as `3751d995` (or the whole 32-character id); the
question queue and a chat's question shape show its title instead. The words
an agent wrote are never changed: this works on copies, on their way to the
screen. Pure; the lookup (`code -> title or None`) is passed in.

The rule leaves a code alone whenever it is not plainly a card: an unknown one,
one two cards share (the lookup answers None), one after "commit" or "merged
as", one inside a web address, a path or a longer word.

A chat turn also carries `names` (`names_in`): what each code in it stands
for (a card, a branch, a plan, a commit, an agent's tab), for the apps to draw
in the code's place. The words are never changed there.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterator, Mapping, Optional

#: A run of hex digits standing as a word of its own.
_CODE_RE = re.compile(
    r"(?<![\w-])(?<!\w\.)(?:[0-9a-f]{32}|[0-9a-f]{8})(?![\w-])(?!\.\w)")
_CARD_WORD_RE = re.compile(r"\bcard[ \t]+[`*]*$", re.I)
_COMMIT_RE = re.compile(r"\b(?:commits?|merged as)[\s:`*\"'(\[]*$", re.I)
_BRACKETS = {"(": ")", "[": "]", "{": "}"}
#: What may stand between a code and its own title: quotes, bold, brackets.
_AROUND = frozenset(" \t\"'\u201c\u201d\u2018\u2019\u00ab\u00bb\u201e*()[]{}")
_QUOTES = str.maketrans("\u201c\u201d\u2018\u2019", "\"\"''")


def plain_title(title) -> str:
    """A title as one plain line: no line breaks, no control characters."""
    text = "".join(
        " " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else c
        for c in str(title or ""))
    return " ".join(text.split())


def _found(text: str) -> Iterator[re.Match]:
    """Every run that may be a card's code, by the words around it."""
    for m in _CODE_RE.finditer(text):
        start, end = m.span()
        left, right = start, end
        while left and not text[left - 1].isspace():
            left -= 1
        while right < len(text) and not text[right].isspace():
            right += 1
        chunk = text[left:right]
        if "/" in chunk or "\\" in chunk:
            continue
        before = text[:start]
        if _COMMIT_RE.search(before):
            continue
        code = m.group()
        if (len(code) == 8 and not _CARD_WORD_RE.search(before)
                and not (any(c.isdigit() for c in code)
                         and any(c.isalpha() for c in code))):
            continue
        yield m


def codes_in(*texts) -> list:
    """The codes the texts may name a card by, in order, each once."""
    out: list = []
    for text in texts:
        for m in _found(str(text or "")):
            if m.group() not in out:
                out.append(m.group())
    return out


def _title_after(text: str, at: int, title: str) -> bool:
    size = len(title)
    while at <= len(text):
        piece = text[at:at + size].translate(_QUOTES).casefold()
        if piece == title and not text[at + size:at + size + 1].isalnum():
            return True
        if at >= len(text) or text[at] not in _AROUND:
            return False
        at += 1
    return False


def _title_before(text: str, at: int, title: str) -> bool:
    size = len(title)
    while at >= size:
        piece = text[at - size:at].translate(_QUOTES).casefold()
        if piece == title and not (at > size and text[at - size - 1].isalnum()):
            return True
        if not at or text[at - 1] not in _AROUND:
            return False
        at -= 1
    return False


def _bold_round(text: str, start: int, end: int) -> tuple:
    """The span widened over a `**` pair standing right round it."""
    if text[max(0, start - 2):start] == "**" and text[end:end + 2] == "**":
        return start - 2, end + 2
    return start, end


def card_names(text, title_of: Callable[[str], Optional[str]]) -> str:
    """`text` with each known card code replaced by its title in quotes. Where
    the title already stands beside the code, only the code goes, with its
    brackets, its bold and the word "card". One pass: a title put in is never read
    again."""
    words = str(text or "")
    out: list = []
    done = 0                              # how far of `words` is in `out`
    for m in _found(words):
        start, end = m.span()
        title = plain_title(title_of(m.group()))
        if not title:
            continue
        if words[start - 1:start] == "`" and words[end:end + 1] == "`":
            start, end = start - 1, end + 1
        unit_start, unit_end = _bold_round(words, start, end)
        card = _CARD_WORD_RE.search(words[:unit_start])
        if card:
            unit_start = card.start()
        unit_start, unit_end = _bold_round(words, unit_start, unit_end)
        if unit_start and _BRACKETS.get(words[unit_start - 1]) == \
                words[unit_end:unit_end + 1]:
            unit_start, unit_end = unit_start - 1, unit_end + 1
        unit_start, unit_end = _bold_round(words, unit_start, unit_end)
        want = title.translate(_QUOTES).casefold()
        if not (_title_before(words, unit_start, want)
                or _title_after(words, unit_end, want)):
            out.append(words[done:start])
            out.append(f'"{title}"')
            done = end
            continue
        head = words[done:max(done, unit_start)]
        rest = unit_end
        tail = words[rest:rest + 1]
        if not tail or tail in " \t\n.,;:!?)]}":
            head = head.rstrip(" \t")
        if not head or head[-1] in "\n([{":
            while words[rest:rest + 1] in (" ", "\t"):
                rest += 1
        out.append(head)
        done = rest
    out.append(words[done:])
    return "".join(out)


# --- what a chat turn's codes stand for ---------------------------------------

#: The most entries one turn carries.
MAX_NAMES = 40
#: The longest name sent; the apps clip it again for drawing.
NAME_CHARS = 200
#: Said for `card <code>` when no card has that code.
GONE = "a card that is gone"

#: A commit-like run: 7 to 40 hex, with a digit and a letter.
_COMMIT_CODE_RE = re.compile(
    r"(?<![\w-])(?<!\w\.)(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)"
    r"[0-9a-f]{7,40}(?![\w-])(?!\.\w)")
_BRANCH_RE = re.compile(
    r"(?<![\w/.-])card/([0-9a-f]{8})-[a-z0-9]+(?:-[a-z0-9]+)*(?![\w/-])(?!\.\w)")
_PLAN_RE = re.compile(
    r"(?<![\w/.-])plans/([A-Za-z0-9][A-Za-z0-9._-]*\.md)(?![\w/-])(?!\.\w)")
_MERGE_SUBJECT_RE = re.compile(r"^Merge card/([0-9a-f]{8})\b")
_PLAN_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-")
_CANDIDATE_RE = re.compile(r"[0-9a-f]{7}|plans/")


@dataclass
class Lookup:
    """What `names_in` may ask. `card` answers an 8 or 32 character code with
    the card (`{id, title}`), False when two cards share it, None when no card
    has it. `plan` answers a plan file's name with its card. `commit` answers a
    commit code with its first line. `tabs` maps a tab's or a session's code to
    the agent's name."""
    card: Callable[[str], object]
    plan: Callable[[str], Optional[dict]] = lambda name: None
    commit: Callable[[str], Optional[str]] = lambda code: None
    tabs: Mapping = field(default_factory=dict)


def plan_words(filename: str) -> str:
    """A plan file's words, without its date and dashes."""
    stem = filename.rsplit("/", 1)[-1]
    if stem.endswith(".md"):
        stem = stem[:-3]
    words = _PLAN_DATE_RE.sub("", stem).replace("-", " ").replace("_", " ")
    words = " ".join(words.split())
    return words[:1].upper() + words[1:]


def _in_address(text: str, start: int, end: int) -> bool:
    left, right = start, end
    while left and not text[left - 1].isspace():
        left -= 1
    while right < len(text) and not text[right].isspace():
        right += 1
    chunk = text[left:right]
    return "/" in chunk or "\\" in chunk


def commit_codes(*texts) -> list:
    """Every run that may be a commit, in order, each once."""
    out: dict = {}
    for text in texts:
        words = str(text or "")
        for m in _COMMIT_CODE_RE.finditer(words):
            if not _in_address(words, *m.span()):
                out[m.group()] = True
    return list(out)


def names_in(texts, look: Lookup) -> list:
    """At most `MAX_NAMES` `{code, kind, id, name}` for the codes in `texts`,
    `kind` one of card, branch, plan, commit, tab. A code nothing knows gives no
    entry, except `card <code>`, which is a card that is gone."""
    found: dict = {}

    def add(code, kind, ident, name) -> None:
        name = plain_title(name)[:NAME_CHARS]
        if name and code not in found and len(found) < MAX_NAMES:
            found[code] = {"code": code, "kind": kind,
                           "id": str(ident or ""), "name": name}

    def card_at(code):
        card = look.card(code)
        return card if isinstance(card, dict) else card

    for text in texts:
        if len(found) >= MAX_NAMES:
            break                           # full: ask nothing more
        words = str(text or "")
        if not _CANDIDATE_RE.search(words):
            continue
        for m in _BRANCH_RE.finditer(words):
            card = card_at(m.group(1))
            if isinstance(card, dict):
                add(m.group(), "branch", card.get("id"), card.get("title"))
        for m in _PLAN_RE.finditer(words):
            card = look.plan(m.group(1))
            if isinstance(card, dict) and plain_title(card.get("title")):
                add(m.group(), "plan", card.get("id"), card.get("title"))
            else:
                add(m.group(), "plan", "", plan_words(m.group(1)))
        cards_said: set = set()
        for m in _found(words):
            if len(found) >= MAX_NAMES:
                break
            code = m.group()
            card = card_at(code)
            if card is False:
                cards_said.add(code)        # two share it: never a guess
                continue
            if isinstance(card, dict):
                cards_said.add(code)
                add(code, "card", card.get("id"), card.get("title"))
                continue
            if _CARD_WORD_RE.search(words[:m.start()]):
                cards_said.add(code)
                add(code, "card", "", GONE)
                continue
            tab = look.tabs.get(code)
            if tab:
                cards_said.add(code)
                add(code, "tab", "", tab)
        for m in _COMMIT_CODE_RE.finditer(words):
            code = m.group()
            if code in cards_said or code in found \
                    or _in_address(words, *m.span()):
                continue
            if len(found) >= MAX_NAMES:
                break
            tab = look.tabs.get(code)
            if tab:
                add(code, "tab", "", tab)
                continue
            subject = look.commit(code)
            if not subject:
                continue
            merged = _MERGE_SUBJECT_RE.match(subject)
            card = card_at(merged.group(1)) if merged else None
            if isinstance(card, dict) and plain_title(card.get("title")):
                add(code, "commit", card.get("id"), card.get("title"))
            else:
                add(code, "commit", "", subject)
    return list(found.values())
