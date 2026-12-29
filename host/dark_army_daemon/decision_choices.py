"""The one strict reader of a parked question's choices
(`docs/channel-tools.md`, *A decision's choices*).

`cards.decision_question` stays one string. When it holds a complete numbered
list with one choice marked as recommended, `read` returns the short question
and the choices; anything less clear returns `{}` and stays text. Pure: no
file, database or clock.
"""

from __future__ import annotations

import re
import unicodedata

from . import chief

MAX_CHOICE_CHARS = 200
QUESTION_CHARS = 140
CUT = "\u2026"

_MARK_RE = re.compile(r"\(([0-9]+)\)")
_RECOMMENDED_RE = re.compile(
    r"\(recommended(?:\)|[;,]([^()]*)\))", re.IGNORECASE)
_LEAD_TAIL_RE = re.compile(r"\s*\b(?:options|choices)\s*:\s*$", re.IGNORECASE)
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[\"'(\u201c]?[A-Z0-9])")
#: What makes a press ask once more, beyond `chief.chat_risky`'s own words.
_RISKY_RE = re.compile(
    r"\b(?:delet(?:e|es|ed|ing|ion)|eras(?:e|es|ed|ing|ure)|"
    r"remov(?:e|es|ed|ing|al)|publish(?:es|ed|ing)?|spend(?:s|ing)?|spent|"
    r"drop(?:s|ped|ping)?|wip(?:e|es|ed|ing)|destroy(?:s|ed|ing)?|"
    r"overwrit(?:e|es|ing|ten)|overwrote|push(?:es|ed|ing)?|"
    r"deploy(?:s|ed|ing|ment)?|releas(?:e|es|ed|ing)|buy(?:s|ing)?|bought|"
    r"pay(?:s|ing|ment|ments)?|paid|purchas(?:e|es|ed|ing)|"
    r"forc(?:e|es|ed|ing)|costs?|irreversibl[ey]|"
    r"(?:cannot|can not|can never|can['\u2019]t) be undone)\b"
    r"|[$\u20ac\u00a3]\s?\d", re.IGNORECASE)


def risky(text) -> bool:
    """Whether a question is about deleting, spending or publishing, so one
    press is not enough. Wider than the queue's lane words. Pure."""
    words = str(text or "")
    return (chief.chat_risky({"question": words})
            or bool(_RISKY_RE.search(words)))


def _clean_text(text: str) -> bool:
    return not any(c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cf")
                   for c in text)


def _one_line(words: str) -> str:
    return " ".join(words.split())


def _sentences(words: str) -> tuple:
    """`(first sentence, the rest)`."""
    parts = _SENTENCE_RE.split(words, 1)
    return (parts[0], parts[1] if len(parts) > 1 else "")


def _join(before: str, after: str) -> str:
    """The two sides of a removed mark, with no space left before punctuation
    that followed it. Nothing else in the choice is touched."""
    if after[:1] and after[0] in ".,;:!?" and not after[1:2].strip():
        return before + after
    return f"{before} {after}".strip()


def _split(words: str) -> tuple:
    """`(label, detail)` keeping every word: at the tool's own dash (a
    trailing one says the whole choice is its name), else at another dash or
    colon, else after the first sentence."""
    if words.endswith(" \u2014"):
        return words[:-2], ""
    label, dash, detail = words.partition(" \u2014 ")
    if dash:
        return label, detail
    label, detail = chief.split_option(words)
    if not detail:
        label, detail = _sentences(label)
    # A sentence's full stop, never a "." that is itself the name.
    return re.sub(r"(?<=[^\s.])\.$", "", label), detail


def _option(choice: str) -> tuple:
    """One choice without its recommended mark, as `(label, detail)`."""
    mark = _RECOMMENDED_RE.search(choice)
    if not mark:
        return _split(choice)
    note = _one_line(mark.group(1) or "")
    before = choice[:mark.start()].strip()
    after = choice[mark.end():].strip()
    if not note:
        return _split(_join(before, after))
    # A reason inside the brackets: the choice's name ends at the mark, and
    # the reason opens its explanation.
    after = after.lstrip(" .,;:\u2014\u2013-")
    if before:
        label, detail = _split(before)
    else:
        label, detail = _split(after)
        after = ""
    rest = [detail, note + ("." if not note.endswith(".") else ""), after]
    return label, " ".join(p for p in rest if p)


def _question(lead: str) -> tuple:
    """`(short question, whether it leaves words out)`."""
    paragraphs = re.split(r"\n\s*\n", lead)
    words = _one_line(paragraphs[0])
    if len(words) > QUESTION_CHARS:
        words = _sentences(words)[0]
    if len(words) > QUESTION_CHARS:
        head = words[:QUESTION_CHARS]
        head = head.rsplit(" ", 1)[0] if " " in head else head[:-1]
        words = head.rstrip(" .,;:") + CUT
    return words, words != _one_line(lead)


def read(text) -> dict:
    """`{lead, question, more, options: [{label, detail}]}`, the recommended
    choice first, or `{}` unless the text is surely a list of 2 to 4."""
    if not isinstance(text, str) or not _clean_text(text):
        return {}
    marks = list(_MARK_RE.finditer(text))
    if not 2 <= len(marks) <= 4:
        return {}
    if [m.group(1) for m in marks] != [str(i + 1) for i in range(len(marks))]:
        return {}
    for m in marks:
        before = text[m.start() - 1:m.start()]
        after = text[m.end():m.end() + 1]
        if not before.isspace() or not after.isspace():
            return {}
    lead = _LEAD_TAIL_RE.sub("", text[:marks[0].start()].strip()).strip()
    if not lead:
        return {}
    ends = [m.start() for m in marks[1:]] + [len(text)]
    choices = [_one_line(text[m.end():end]) for m, end in zip(marks, ends)]
    if any(not c or len(c) > MAX_CHOICE_CHARS for c in choices):
        return {}
    marked = [i for i, c in enumerate(choices)
              for _ in _RECOMMENDED_RE.finditer(c)]
    if len(marked) != 1 or len(_RECOMMENDED_RE.findall(text)) != 1:
        return {}
    choices.insert(0, choices.pop(marked[0]))
    options = [dict(zip(("label", "detail"), _option(c))) for c in choices]
    if any(not o["label"] for o in options):
        return {}
    question, more = _question(lead)
    return {"lead": lead, "question": question, "more": more,
            "options": options}
