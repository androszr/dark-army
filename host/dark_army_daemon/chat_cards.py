"""The shape of one chat turn: which of Dark Army's card kinds it is.

Read once, here, and served as a turn's optional ``shape`` on the
conversation page, so the Mac and the phone draw from one reading and never
parse the words themselves (`docs/comm-composer.md`, *Chat cards*). A turn is
recognised only by the fixed openings Dark Army's own composers write; the
openers and parsers are `chief`'s, never restated. **None means today's
drawing**, and any doubt is None: no state is ever invented. Pure; never
raises; the words an agent receives are not touched.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import chat_names, chief, work_report
from .work_mark import split_work

logger = logging.getLogger(__name__)

#: The longest of a Lead's whole answer an answer row carries.
FULL_CHARS = 6000
#: A hand-off's title, and the most tasks it lists.
TITLE_CHARS = 120
MAX_TASKS = 12
TASK_CHARS = 600

#: Every mark a briefing line may open with; an unknown one is a plain row.
MARKS = frozenset((
    "\u2753", "\u21a9", "\u23f3", "\u26d4", "\u26a0", "\u23cf", "\u23f8",
    "\u21e2", "\u22ef", "\U0001f50d", "\u2714", "\u2934", "\u25b8",
    "\u2713", "\u21c4", "\uff0b", "\U0001f4c4", "\u2212", "\u23e9",
    "\u23f9", "\U0001f4a4", chief.LET_GO_MARK))

_BRIEFING_OPENER = f"{chief.BRIEFING_HEAD} from Dark Army \u2014"
_MORE_RE = re.compile(r"^\u2026 and (\d+) more$")
_ASKS_RE = re.compile(r"^(.+?) asks(?: \(about: (.*)\))?:?$")
_ANSWERED_RE = re.compile(r"^(.+?) answered: (.*)$", re.S)
_PERSON_ANSWERED = "The person answered"
_LEAD_RE = re.compile(r"\(([^()]*)\)$")

#: The milestone's opening, taken from the composer itself.
_MILESTONE_HEADS = tuple(
    chief.coordination_text("planned", "\x01", "\x02", own=own).split(
        "\"\x01\"", 1)[0] for own in (True, False))
_MILESTONE_RE = re.compile(
    "(?:" + "|".join(map(re.escape, _MILESTONE_HEADS))
    + r")\"(.*?)\" \(card ([^)\s]*)\): ", re.S)

_HASH_RE = re.compile(
    r"(?<![\w#])(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}(?![\w])")
_WORK_DONE_RE = re.compile(r"(?m)^##\s+Work done\b")
#: SHIP and STOP are read from a ``VERDICT:`` line and nowhere else.
_VERDICT_LINE_RE = re.compile(
    r"(?m)^[ \t>*_`-]*VERDICT:[ \t*_`]*(SHIP|STOP)\b(?![ \t]*(?:or\b|/|\|))")
#: `chief`'s own merge-stopped line, the one other source of a verdict word.
_MERGE_STOPPED_RE = re.compile(
    r"(?m)^[^\w\n]*Merge stopped on a (conflict|failed check)\b")
_CLAUSE_RE = re.compile(r"(?<=[.;!?])\s+")
#: The fixed ways of saying a commit is only here: each is a claim of its own.
_LOCAL_RE = re.compile(
    r"\b(?:not\s+(?:yet\s+|been\s+)?pushed|unpushed|without\s+(?:a\s+)?push"
    r"|nothing\s+(?:was\s+)?pushed|stays?\s+local|local\s+(?:only|commit)"
    r"|only\s+(?:on\s+this\s+mac|local))\b|\bmain\s*\u00b7\s*local\b", re.I)
#: Any negation, pending or undoing word in a clause: no state is claimed.
_DOUBT_RE = re.compile(
    r"n['\u2019]t\b|\?|\b(?:not|never|no|none|neither|nor|nothing|without|cannot"
    r"|unmerged|unpushed|will|would|should|shall|can|could|must|may|might|if"
    r"|once|when|before|until|unless|whether|or|yet|still|wait\w*|pend\w*"
    r"|await\w*|ready|needs?|needed|wants?|ask\w*|please|plan\w*|going|try\w*"
    r"|tried|attempt\w*|revert\w*|undo\w*|undone|reset|dropp\w*|removed|rolled"
    r"|backed\s+out|mistake\w*|fail\w*|conflict\w*|refus\w*|stopp\w*"
    r"|to\s+(?:get|be|have)|to\s+(?:merge|push))\b", re.I)
_PUSHED_RE = re.compile(r"\bpushed\b", re.I)
_MERGED_RE = re.compile(r"\bmerged\b", re.I)
_VERB_RE = re.compile(
    r"\b(?:merged?|pushed?|unpushed|committed|commits?|landed|cherry-picked"
    r"|rebased|local)\b", re.I)
_TITLE_RE = re.compile(
    r"\*\*\"?([^*\"]{3,120}?)\"?\*\*|\"([^\"]{3,120})\"|\u201c([^\u201d]{3,120})\u201d")


@dataclass
class Context:
    """What a briefing row needs beyond its own words: the board's cards, and
    for each Lead's name a way to find its journal and the reader that
    searches it. ``who`` is the queue's name for the chat's own tab, ``""``
    when it is no Lead's. Built on the daemon's loop; the lookups run on the
    executor. ``names`` (``code -> title or None``) puts card names in a
    question's words, the same as the queue's (`chat_names`); ``fresh``
    collects the codes that lookup had to read from the store."""
    cards: list = field(default_factory=list)
    leads: dict = field(default_factory=dict)
    reply: Optional[Callable] = None
    who: str = ""
    names: Optional[Callable] = None
    fresh: list = field(default_factory=list)
    #: ``code -> {"id", "title"}`` or None: a code that is a card is no commit,
    #: and a briefing row or a report carries every card it names.
    cards_of: Optional[Callable] = None
    #: Whether this chat may raise the work card: the Chief Agent's and a
    #: Lead Agents tab's, never a card session's or a helper's.
    work: bool = False


def shape_of(kind: str, text: str, truncated: bool = False,
             context: Optional[Context] = None) -> Optional[dict]:
    """The card shape of one turn, or None for today's drawing."""
    try:
        shape = _shape(kind, str(text or "").strip(), truncated, context)
        if shape is not None and context is not None and context.cards_of:
            _card_buttons(shape, str(text or ""), context.cards_of)
        if shape is not None and context is not None and context.names:
            _name_cards(shape, context.names)
        return shape
    except Exception:
        logger.debug("could not read a turn's shape", exc_info=True)
        return None


def _cards_named(cards_of: Callable, *texts) -> tuple:
    """`(the cards the texts name, the codes that named them)`."""
    cards: dict = {}
    codes: set = set()
    for code in chat_names.codes_in(*texts):
        card = cards_of(code)
        if not isinstance(card, dict):
            continue
        ident = str(card.get("id") or "")
        title = chat_names.plain_title(card.get("title"))
        if not ident or not title:
            continue
        codes.add(code)
        cards.setdefault(ident, {"id": ident, "title": title})
    return list(cards.values()), codes


def _card_buttons(shape: dict, text: str, cards_of: Callable) -> None:
    """A code that is a card leaves `commits`; rows and reports gain `cards`.
    Run before the question's words are renamed."""
    if shape["kind"] == "report":
        cards, codes = _cards_named(cards_of, text)
        shape["commits"] = [c for c in shape["commits"] if c["hash"] not in codes]
        if cards:
            shape["cards"] = cards
    for row in shape.get("rows") or ():
        cards, codes = _cards_named(
            cards_of, row["text"], row["full"], row["quote"], row["ask"])
        row["commits"] = [c for c in row["commits"] if c["hash"] not in codes]
        if cards:
            row["cards"] = cards


def _name_cards(shape: dict, names: Callable) -> None:
    """Card names in a question's words and a briefing row's ask, after all
    parsing and matching: both apps find a chat's buttons by comparing these
    words with the queue's."""
    def said(words):
        return chat_names.card_names(words, names)

    def choices(options):
        return [{k: said(v) for k, v in o.items()} for o in options]

    if shape["kind"] == "question":
        shape["question"] = said(shape["question"])
        shape["options"] = choices(shape["options"])
    for row in shape.get("rows") or ():
        row["ask"] = said(row["ask"])
        row["options"] = choices(row["options"])


def _shape(kind: str, words: str, truncated: bool,
           context: Optional[Context]) -> Optional[dict]:
    if not words:
        return None
    if kind == "user":
        if words.startswith(_BRIEFING_OPENER):
            return _briefing(words, context or Context())
        if chief._DELEGATION_HEAD_RE.match(words):
            return _handoff(words)
        if words.startswith(_MILESTONE_HEADS):
            return _milestone(words)
        return None
    if kind == "agent" and not truncated:
        if chief.ask_block(words) is not None:
            return _question(words, context.who if context else "")
        if context is not None and context.work:
            above = split_work(words)
            if above is not None:
                return {"kind": "work", "above": above}
        return _report(words)
    return None


# --- the briefing -------------------------------------------------------------


def _briefing(words: str, context: Context) -> Optional[dict]:
    rows: list = []
    more = 0
    for raw in words.split("\n")[1:]:
        line = raw.strip()
        if not line:
            continue
        counted = _MORE_RE.match(line)
        if counted:
            more += int(counted.group(1))
            continue
        rows.append(_row(line, context))
    if not rows:
        return None
    return {"kind": "briefing", "rows": rows, "more": more}


def _row(line: str, context: Context) -> dict:
    mark = next((m for m in MARKS if line.startswith(m + " ")), "")
    text = line[len(mark):].strip() if mark else line
    row = {"mark": mark, "needs": mark in chief._RANK_MARKS, "text": text,
           "lead": "", "who": "", "about": "", "ask": "", "quote": "",
           "full": "", "card_id": "", "card_title": "", "commits": [],
           "options": []}
    if mark == "\u2753":
        # The deadline is for him: the person never reads "Yours until".
        mine = chief.HELD_HEAD_RE.match(text)
        if mine:
            text = row["text"] = text[mine.end():]
            row["needs"] = False
    # A repeated line's count stays in `text`; everything is read without it.
    words = chief.split_times(text)[0]
    if mark == "\u2753":
        _fill_ask(row, words)
    elif mark == "\u21a9":
        if words.startswith(_PERSON_ANSWERED):
            row["needs"] = False
        else:
            _fill_answer(row, words, context)
    row["card_id"], row["card_title"] = _card_of(mark, words, context)
    return row


def _lead_of(who: str) -> str:
    found = _LEAD_RE.search(who)
    return found.group(1) if found else ""


def _fill_ask(row: dict, text: str) -> None:
    hits = [(text.find(m), m) for m in chief.ASK_MARKERS if m in text]
    if not hits:
        row["ask"] = text
        return
    at, marker = min(hits)
    # A bold marker (``**Question…:**``) leaves its stars on both sides.
    head = _ASKS_RE.match(text[:at].rstrip("*_ "))
    if head is None:
        row["ask"] = text
        return
    row["who"] = head.group(1)
    row["lead"] = _lead_of(head.group(1))
    row["about"] = head.group(2) or ""
    row["ask"], row["options"] = _split_ask(text[at + len(marker):])
    if row["options"] and text.endswith("\u2026"):
        # The briefing line stops short (`chief.ask_line`): say so.
        row["options_cut"] = True


def _split_ask(words: str) -> tuple[str, list]:
    """A flattened question block into its question and numbered options."""
    # Bold goes, as the clients' queue match drops it; an underscore stays,
    # being part of a name as often as emphasis.
    body = words.replace("**", "").strip().lstrip("* ")
    found: list = []
    pos = 0
    for n in range(1, chief.MAX_ASK_OPTIONS + 2):
        lead = r"(?<=[?.:!*_])\s+" if n == 1 else r"(?<=\s)"
        m = re.compile(rf"{lead}{n}[.)]\s+").search(body, pos)
        if m is None:
            break
        found.append(m)
        pos = m.end()
    if not found:
        return body.rstrip("* "), []
    options = []
    for i, m in enumerate(found[:chief.MAX_ASK_OPTIONS]):
        end = found[i + 1].start() if i + 1 < len(found) else len(body)
        label, detail = chief.clean_option(body[m.end():end])
        options.append({"label": label, "detail": detail})
    return body[:found[0].start()].rstrip("* "), options


def _fill_answer(row: dict, text: str, context: Context) -> None:
    found = _ANSWERED_RE.match(text)
    if found is None:
        return
    row["who"] = found.group(1)
    row["lead"] = _lead_of(found.group(1))
    row["quote"] = found.group(2).strip()
    lookup = (context.leads or {}).get(row["who"])
    if lookup is not None and context.reply is not None:
        try:
            provider, path = lookup()
            full = context.reply(provider, path, row["quote"])
            row["full"] = str(full or "")[:FULL_CHARS]
        except Exception:
            logger.debug("could not find a Lead's whole answer", exc_info=True)
    row["commits"] = _commits(row["full"] or row["quote"])


def _card_of(mark: str, text: str, context: Context) -> tuple[str, str]:
    """`(card_id, clipped title)` when exactly one card is named by the line."""
    hits: list = []
    for card in context.cards or ():
        if not isinstance(card, dict):
            continue
        title = chief._one_line(card.get("title"), 70)
        cid = str(card.get("id") or "")
        if not title or not cid:
            continue
        named = f": {title} ({card.get('project') or ''})"
        if named in text or (mark == "\u21e2" and text.endswith(f": {title}")):
            hits.append((cid, title))
    if not hits:
        return "", ""
    longest = max(len(t) for _, t in hits)
    hits = [h for h in hits if len(h[1]) == longest]
    return hits[0] if len(hits) == 1 else ("", "")


# --- the hand-off and the milestone -----------------------------------------


def _handoff(words: str) -> dict:
    head = chief._DELEGATION_HEAD_RE.match(words)
    rest = words[head.end():]
    cut = rest.rfind(chief._DELEGATION_TAIL)
    body = (rest if cut < 0 else rest[:cut]).strip()
    rules = "" if cut < 0 else rest[cut:].lstrip(" \u2014").strip()
    first = chief._SENTENCE_END_RE.split(" ".join(body.split()), 1)[0]
    return {"kind": "handoff", "title": chief._clip(first, TITLE_CHARS),
            "tasks": _tasks(body), "body": body, "rules": rules}


def _tasks(body: str) -> list:
    """The message's own numbering, in order from 1; a single number is not
    a list."""
    found: list = []
    pos = 0
    for n in range(1, MAX_TASKS + 2):
        m = re.compile(rf"(?:(?<=\s)|^){n}[.)]\s+", re.M).search(body, pos)
        if m is None:
            break
        found.append(m)
        pos = m.end()
    if len(found) < 2:
        return []
    out = []
    for i, m in enumerate(found[:MAX_TASKS]):
        end = found[i + 1].start() if i + 1 < len(found) else len(body)
        task = body[m.end():end]
        if i + 1 == len(found):
            task = task.split("\n\n", 1)[0]
        task = chief._clip(task.strip().rstrip(",;"), TASK_CHARS)
        if task:
            out.append(task)
    return out


def _milestone(words: str) -> Optional[dict]:
    found = _MILESTONE_RE.match(words)
    if found is None:
        return None
    rest = words[found.end():]
    for step in chief.COORDINATION_KINDS:
        template = chief._COORDINATION_WHAT[step]
        before, slot, after = template.partition("{ask}")
        if not rest.startswith(before):
            continue
        ask = ""
        if slot:
            end = rest.find(after + ".", len(before))
            if end < 0:
                continue
            ask = rest[len(before):end]
        elif not rest.startswith(template + "."):
            continue
        return {"kind": "milestone", "title": found.group(1),
                "card_id": found.group(2), "step": step, "ask": ask}
    return None


# --- the question and the report --------------------------------------------


def _question(words: str, who: str) -> Optional[dict]:
    block = chief.ask_block(words)
    parsed = chief.parse_ask(words)
    if block is None or not parsed["question"]:
        return None
    return {"kind": "question", "above": words[:block.report_end].rstrip(),
            "who": who, "about": chief.gist(words),
            "question": parsed["question"], "options": parsed["options"]}


def _state_of(clause: str, several: bool = False) -> str:
    """Where a commit is, from the clause that names it. A state is claimed
    only for a plain affirmative: any negation, pending or undoing word left
    in the clause, once the fixed local phrases are set aside, gives ``""``.
    ``several`` commits share it: two kinds of claim then give ``""`` too."""
    local = bool(_LOCAL_RE.search(clause))
    rest = _LOCAL_RE.sub(" ", clause)
    if _DOUBT_RE.search(rest):
        return ""
    if several and local + bool(_PUSHED_RE.search(rest)) \
            + bool(_MERGED_RE.search(rest)) > 1:
        return ""
    if local:
        return "local"
    if _PUSHED_RE.search(rest):
        return "pushed"
    if _MERGED_RE.search(rest):
        return "merged"
    return ""


def _clauses(line: str) -> list:
    return [c for c in _CLAUSE_RE.split(line) if c]


def _commits(text: str) -> list:
    out: list = []
    seen: set = set()
    for line in str(text or "").splitlines():
        hashes = _HASH_RE.findall(line)
        if not hashes:
            continue
        title, verdict = "", ""
        if len(set(hashes)) == 1:
            named = _TITLE_RE.search(line)
            if named:
                title = next(g for g in named.groups() if g)
        said = _VERDICT_LINE_RE.search(line)
        if said:
            verdict = said.group(1)
        for clause in _clauses(line):
            # Two commits in one clause may be in two places: each comma part
            # speaks for its own.
            several = len(set(_HASH_RE.findall(clause))) > 1
            for part in (clause.split(",") if several else [clause]):
                for h in _HASH_RE.findall(part):
                    if h in seen:
                        continue
                    seen.add(h)
                    out.append({"hash": h, "state": _state_of(part, several),
                                "title": title, "verdict": verdict})
    return out


def _verified(report: str) -> list:
    """The Verified items of a work report. The section ends at a
    ``VERDICT:`` line or at the first unbulleted paragraph after its list,
    so neither is drawn ticked."""
    kept: list = []
    inside = bulleted = blank = False
    for line in report.splitlines():
        bare = line.strip()
        label = work_report._LABEL_RE.match(bare)
        if label:
            inside = label.group(1) == "Verified"
            bulleted = blank = False
        elif inside:
            if _VERDICT_LINE_RE.match(line):
                break
            if not bare:
                blank = True
            elif work_report._BULLET_RE.match(bare):
                bulleted, blank = True, False
            elif bulleted and blank and not line[:1].isspace():
                break
            else:
                blank = False
        kept.append(line)
    return list(work_report.parse("\n".join(kept))["verified"])


def _report(words: str) -> Optional[dict]:
    done = _WORK_DONE_RE.search(words)
    verbed = any(_HASH_RE.search(c) and _VERB_RE.search(c)
                 for line in words.splitlines() for c in _clauses(line))
    verdicts: list = []
    for found in (*_VERDICT_LINE_RE.finditer(words),
                  *_MERGE_STOPPED_RE.finditer(words)):
        if found.group(1) not in verdicts:
            verdicts.append(found.group(1))
    if not (done or verbed or verdicts):
        return None
    commits = _commits(words)
    checks = _verified(words[done.start():]) if done else []
    if not (commits or verdicts or checks):
        return None
    return {"kind": "report", "commits": commits, "verdicts": verdicts,
            "checks": checks}
