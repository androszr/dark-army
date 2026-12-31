"""The pure half of reading a typed /waiting reply: a line and a list in, picks
and one question back out (`docs/chief-agent.md`, *Typing /waiting*).

Fixed rules, no model. Every rule ends in "nothing is left over": a reply that
could mean two things picks nothing and is asked about. One unclear part never
voids the clear ones.
"""

from __future__ import annotations

import re
import string
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from . import chief_waiting
from .daemon_test_limits import plain

#: How much of a question is quoted back.
QUOTED_CHARS = 80
_MARKS = "*_`~#>|\\"
_FILLER = frozenset("""please pls go with do it that this the a an for to on is be
    as you your yours my i would just then so and of too also thanks thank let
    lets let's me one ones option answer answers pick choose take per question
    both all""".split())
_YES = frozenset(("yes", "yeah", "yep", "sure", "ok", "okay"))
_NO = frozenset(("no", "nope"))
_DENY = _NO | {"not", "don't", "dont", "never"}
_BULK = frozenset(("all", "both", "every", "everything", "each"))
#: A whole line that takes back what was typed before it.
_TAKEBACK = frozenset(("wait", "no wait", "stop", "cancel", "never mind",
                       "nevermind", "ignore that", "scrap that", "hold on"))
#: Dark Army's own instructions typed back: never anybody's own words.
_ECHO_RE = re.compile(
    r"answered on the (?:mac|phone)|on the mac or i?phone|\(risky\)|"
    r"alone,? from|nothing else|may wait for one press|"
    r"say your (?:choice|answer) in your own words")
_CODE_RE = re.compile(
    r"(?<![0-9a-z])(?<![0-9]\.)(?P<number>[0-9]{1,4})(?![0-9])(?!\.[0-9])"
    r"(?:(?:[-\u2013:]?(?P<letters>[a-d]{1,4})(?![a-z0-9]))"
    r"|(?:[-\u2013](?P<digit>[1-4])(?![0-9]))"
    r"|(?:\s*\(\s*(?P<paren>[a-d]{1,4})\s*\))"
    r"|(?![a-z]))")
_SPACED_RE = re.compile(r"\s+([a-d])(?![a-z0-9'])")
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")
_OPENERS = frozenset(("and", "both", "or", "to", "for", "question"))
#: A word that ties what stands before a number to that number, or turns it
#: away: between two numbers it leaves both unread.
_TRAILING = _DENY | frozenset("""to for on of but except only if unless than
    instead rather or until do off""".split())
#: What may stand before a first number that has words after it.
_BEFORE = _YES | _NO | _BULK | frozenset(
    "for to on question and please pls so the answer".split())
#: Words after a number that say nothing about it.
_AFTER = frozenset("and please pls thanks too then".split())
#: A condition after the last number may cover the ones before it too.
_CONDITION = frozenset(("unless", "if", "except", "only"))
#: What a person does to a question by its number at the end of a line.
_VERBS = frozenset("skip raise hold keep drop close approve ship merge".split())
#: Words that answer nothing when nothing else stands beside a number.
_HOLLOW = frozenset("of them the it that this and to for on a an".split())
#: Beside two or more questions, these may mean only one of them.
_EITHER = frozenset(("one", "pick", "choose", "just"))
#: A line that opens like this asks, with or without its question mark.
_QUESTIONING = frozenset(("is", "would"))
#: Lines that only keep company: after an answer they change nothing.
_COURTESY = frozenset(("cheers", "go ahead", "that's it", "thats it",
                       "no rush", "no problem", "no worries", "don't worry",
                       "dont worry"))
#: What a reply to "is that for question 5?" may hold beside its numbers.
_CONFIRMING = (_YES | _DENY | _BULK | frozenset("""please pls thanks thank you
    for to on and the of them it that this one ones just question questions
    number do that's it's right correct""".split()))
#: What a person does to a question they name loosely, listed or not.
_ACTS = _VERBS | frozenset("leave stop cancel forget".split())
#: Every character the word reader can account for. Anything else in a reply
#: may change what it means, so no risky pick from it counts at once.
_ACCOUNTED = frozenset(string.ascii_letters + string.digits +
                       " \t\r\n.,;:!'\"()-&*_`\u00a0\u2018\u2019\u201c\u201d"
                       "\u2013\u2014\u2022\u2026")
#: Drawn as nothing, though no category says so.
_UNSEEN = frozenset(map(chr, (0x34f, 0x115f, 0x1160, 0x2800, 0x3164, 0xffa0,
                              0x17b4, 0x17b5, 0x180b, 0x180c, 0x180d,
                              0x180f, 0x1d159,
                              *range(0xfe00, 0xfe10),
                              *range(0xe0100, 0xe01f0))))
#: A line with no number that opens like this takes back what stands.
_RETRACTS = _DENY | frozenset("wait stop cancel actually scrap ignore "
                              "forget leave".split())


@dataclass
class Reading:
    #: `{number, option, text, parts, stated, words, bulk}`.
    picks: list = field(default_factory=list)
    #: `{kind, numbers, words}`: `choice`, `which` or `unknown`.
    asks: list = field(default_factory=list)
    takeback: bool = False
    #: Whether the line named a question by its number.
    numbered: bool = False
    #: A reply with no number, denying or unreadable, that answers nothing of
    #: its own: what was read before it and not yet done waits to be asked.
    voids: bool = False
    #: Lines that only keep company.
    courtesy: bool = False
    #: Something was left over or unaccounted for: no risky pick from this
    #: reply counts at once.
    doubt: bool = False


# --- words ----------------------------------------------------------------------


class _Line:
    """A reply folded for comparing, with the way back to what was typed."""

    def __init__(self, text: str):
        self.raw = text
        chars, where = [], []
        for index, ch in enumerate(text):
            for one in unicodedata.normalize("NFKC", ch):
                if one in _MARKS or unicodedata.category(one) == "Cf":
                    continue
                if one == "\u2019":
                    one = "'"
                chars.append(one)
                where.append(index)
        self.clean = "".join(chars)
        self.low = "".join(c.lower() if len(c.lower()) == 1 else c
                           for c in self.clean)
        self.where = where

    def typed(self, start: int, end: int) -> str:
        """What the person typed between two places of the folded line,
        without the separators around it, as it is drawn: nothing unseen, and
        no quote mark that drawing it would drop. What is kept, shown and sent
        is this one text."""
        lead = re.compile(r"[\s:,;.\-\u2013\u2014]*")
        start = lead.match(self.low, start, end).end()
        while True:
            tail = re.search(r"(?:[\s,;\-\u2013\u2014]+|\s(?:and|&))$",
                             self.low[start:end])
            if not tail:
                break
            end = start + tail.start()
        if end <= start:
            return ""
        typed = self.raw[self.where[start]:self.where[end - 1] + 1]
        neutral = "".join(
            "'" if c not in "'\u2019" and not plain(c) and c.isprintable()
            and not c.isspace() and unicodedata.category(c) != "Cf" else c
            for c in typed if c not in _UNSEEN)
        return plain(neutral)


def _tokens(text) -> list:
    return _WORD_RE.findall(str(text or "").lower().replace("\u2019", "'"))


def _content(words: list) -> list:
    return [w for w in words if w not in _FILLER]


def _same(word: str) -> str:
    return "yes" if word in _YES else "no" if word in _NO else word


def _is_reco(word: str) -> bool:
    return word.startswith(("recommend", "suggest")) or word in ("reco", "recs")


def _only_reco(content: list) -> bool:
    return (any(map(_is_reco, content))
            and all(_is_reco(w) or w in _YES for w in content))


def _recommended(options: list) -> int:
    """Option 1, unless another option's label says it is the one."""
    for index, option in enumerate(options[1:], 2):
        if any(map(_is_reco, _tokens(option.get("label")))):
            return index
    return 1


def _way(option: dict) -> str:
    first = _tokens(option.get("label"))[:1]
    word = _same(first[0]) if first else ""
    return word if word in ("yes", "no") else ""


def _fit(words: list, options: list) -> int:
    """The one option (1-based) these words name, else 0."""
    content = _content(words)
    if not content:
        return 0
    if _only_reco(content):
        return _recommended(options)
    ways = [_way(o) for o in options]
    lead = _same(content[0])
    if len(content) == 1 and lead in ("yes", "no"):
        found = [i for i, way in enumerate(ways, 1) if way == lead]
        return found[0] if len(found) == 1 else 0
    wanted = [_same(w) for w in content]
    fits, by_label = [], []
    for index, option in enumerate(options, 1):
        label = {_same(w) for w in _tokens(option.get("label"))}
        both = label | {_same(w) for w in _tokens(option.get("detail"))}
        if (not all(w in both for w in wanted)
                or any(w in _DENY and _same(w) not in label for w in content)
                or (lead in ("yes", "no") and lead in ways
                    and ways[index - 1] != lead)):
            continue
        fits.append(index)
        if all(w in label for w in wanted):
            by_label.append(index)
    if len(fits) == 1:
        return fits[0]
    return by_label[0] if len(by_label) == 1 else 0


def _agrees(content: list, index: int, options: list) -> bool:
    """Whether the words beside a letter say the same thing as the letter."""
    if not content:
        return True
    way = _way(options[index - 1])
    if all(w in _YES for w in content):
        return way != "no"
    if all(w in _NO for w in content):
        return way == "no"
    rest = list(content)
    while rest and rest[0] in _YES and way != "no":
        rest.pop(0)
    return not rest or _fit(rest, options) == index


# --- one question ---------------------------------------------------------------


def _pick(number: int, option: int = 0, text: str = "", parts=None, *,
          stated: bool = False, words: str = "", bulk: bool = False) -> dict:
    return {"number": number, "option": option, "text": text, "parts": parts,
            "stated": stated, "words": words, "bulk": bulk}


def _ask(kind: str, numbers, words: str = "") -> dict:
    return {"kind": kind, "numbers": list(numbers), "words": words}


def _for_question(number: int, entry: dict, *, letters: str, words: list,
                  own: str, colon: bool = False, extra: tuple = ()):
    """`(pick, None)` or `(None, ask)` for one named question. `words` are the
    words beside it, `own` the same as typed, `extra` words before the first
    number that are no filler."""
    options = entry.get("options") or []
    parts = entry.get("questions") or []
    risky = chief_waiting.is_risky(entry)
    closed = bool(entry.get("closed"))
    content = _content(list(extra) + words)
    said = " ".join(list(extra) + words)

    def ask():
        return None, _ask("choice", [number], own)

    def got(option=0, text="", several=None, stated=False):
        return _pick(number, option, text, several, stated=stated,
                     words=said), None

    if parts:
        if letters:
            choices = [ord(c) - ord("a") + 1 for c in letters]
            if (len(choices) != len(parts)
                    or any(not 1 <= c <= len(p.get("options") or [])
                           for c, p in zip(choices, parts))
                    or any(w not in _YES and not _is_reco(w)
                           for w in content)):
                return ask()
            return got(several=[(c, "") for c in choices], stated=True)
        if _only_reco(content):
            return got(several=[(1, "")] * len(parts))
        return ask()
    if not options:
        if closed or extra or not own or _ECHO_RE.search(own.lower()):
            return ask()
        if not letters and all(w in _HOLLOW for w in words):
            return ask()
        return got(text=own, stated=True)
    if letters:
        index = ord(letters[0]) - ord("a") + 1
        if (len(letters) != 1 or not 1 <= index <= len(options)
                or not _agrees(content, index, options)):
            return ask()
        return got(index, stated=True)
    if not own and not content:
        return ask()
    if _ECHO_RE.search(own.lower()):
        return ask()
    lone = own.rstrip(". ").lower()
    if colon and len(lone) == 1 and lone in "abcd":
        index = ord(lone) - ord("a") + 1
        return got(index, stated=True) if index <= len(options) else ask()
    index = _fit(list(extra) + words, options)
    if index:
        label = set(_tokens(options[index - 1].get("label")))
        return got(index, stated=any(w in label for w in content))
    if closed or extra or not own or (risky and not colon):
        return ask()
    if not content:
        return ask()
    return got(text=own)


def _digit_letter(digit: str, entry: dict) -> str:
    """`4-1` as that question's first letter, or `""` where the digit could
    mean something else."""
    options = entry.get("options") or []
    if entry.get("questions") or any(
            re.search(r"[0-9]", f"{o.get('label') or ''} "
                      f"{o.get('detail') or ''}") for o in options):
        return ""
    return "abcd"[int(digit) - 1]


# --- one line -------------------------------------------------------------------


def _codes(line: _Line, listed: dict) -> tuple:
    """`(named, unknown)`: the question numbers of one line, each
    `(start, end, number, letters, after_number)`, and the unlisted ones."""
    named, unknown, last_end = [], [], -1
    for match in _CODE_RE.finditer(line.low):
        if match.start() < last_end:
            continue
        number = int(match["number"])
        before = line.low[:match.start()].rstrip()
        words = _tokens(before)
        opens = (not before.strip(" -\u2022") or before[-1] in ",;.:?!("
                 or before.endswith("&") or len(before) <= last_end
                 or bool(words and words[-1] in _OPENERS
                         and before.endswith(words[-1])))
        letters = match["letters"] or match["paren"] or ""
        digit = match["digit"] or ""
        end = match.end()
        entry = listed.get(number)
        if entry is None:
            colon = line.low[end:].lstrip().startswith(":")
            if opens and (letters or colon or not before.strip(" -\u2022")):
                unknown.append(number)
                last_end = end
            continue
        if not (opens or letters or digit):
            continue
        after = match.end("number")
        if digit:
            letters = _digit_letter(digit, entry) or "?"
        elif not letters and (entry.get("options") or entry.get("questions")):
            spaced = _SPACED_RE.match(line.low, end)
            if spaced:
                rest = line.low[spaced.end():].lstrip()
                following = _WORD_RE.match(rest)
                if (spaced[1] != "a" or not following
                        or following[0][0].isdigit()
                        or following[0] in _FILLER):
                    letters, end = spaced[1], spaced.end()
        named.append((match.start(), end, number, letters, after))
        last_end = end
    return named, unknown


def _unsound(line: _Line, listed: dict, named: list, pre: list,
             led: bool) -> bool:
    """Whether the words of a line with numbers cannot all be given to one
    question each."""
    between = [line.low[a[1]:b[0]] for a, b in zip(named, named[1:])]
    words = [_tokens(part) for part in between]
    if led and any(w not in _BULK for part in words for w in _content(part)):
        return True
    if any(part and part[-1] in _TRAILING for part in words):
        return True
    ends = [b[0] for b in named[1:]] + [len(line.low)]
    colon = False
    for index, ((start, end, number, letters, _a), stop) in enumerate(
            zip(named, ends)):
        segment = line.low[end:stop]
        has_colon = segment.lstrip().startswith(":")
        after = _tokens(segment)
        followed = any(w not in _AFTER for w in after)
        if not letters and not has_colon:
            # An `N:` answer ends at the next named question; a bare number
            # that no option's words follow may be part of its words.
            if colon:
                if not re.search(r"(?:[,;.&]|\band)\s*$", line.low[:start]):
                    return True
                options = listed[number].get("options") or []
                if followed and not _fit(after, options):
                    return True
            if followed and not index and any(w not in _BEFORE for w in pre):
                return True
            if followed and index and all(w in _HOLLOW for w in after):
                return True
        colon = colon or has_colon
    return False


def _chooses(after: list, entry: dict) -> bool:
    """Whether the words after a number answer that question: a denial, one
    of its choices in words, or a choice's letter."""
    if after[:1] == ["option"]:
        after = after[1:]
    if not after:
        return False
    if after[0] in _DENY:
        return True
    options = entry.get("options") or []
    parts = entry.get("questions") or []
    # A bare "a" with more after it is the article: "wait 2 a day".
    if re.fullmatch(r"[a-d]{1,4}", after[0]) and (
            after[0] != "a" or all(w in _AFTER for w in after[1:])):
        if parts and len(after[0]) == len(parts):
            return True
        if len(after[0]) == 1 and ord(after[0]) - ord("a") < len(options):
            return True
    return bool(options) and any(_fit(after[:end], options)
                                 for end in range(1, len(after) + 1))


def _second(number: int, words: list, listed: dict) -> int:
    """Another listed number inside one question's words that is meant for
    itself: after a yes, a no or an also (`6 yes, not 5`), or followed by one
    of its choices (`3 blue 1 no`). Else 0."""
    turned = False
    for index, word in enumerate(words):
        if word.isdigit() and int(word) != number and int(word) in listed:
            if turned or _chooses(words[index + 1:], listed[int(word)]):
                return int(word)
        turned = turned or word in _YES or word in _DENY or word == "also"
    return 0


def _numbered(line: _Line, listed: dict, named: list) -> tuple:
    done, waiting, also = [], [], []
    pre = _tokens(line.low[:named[0][0]])
    extra = tuple(w for w in _content(pre) if w not in _BULK)
    if extra and all(w in ("ok", "okay") for w in extra) and re.search(
            r"[,.;:!]\s*$", line.low[:named[0][0]]):
        extra = ()                     # "ok, 2 blue": only an acknowledgement
    led = bool(extra)
    if extra and all(w in _YES or w in _NO for w in extra):
        lead, extra = list(extra), ()
    else:
        lead = []
    if _unsound(line, listed, named, pre, led):
        return [], [_ask("choice", [n])
                    for n in sorted({item[2] for item in named})]

    def settle(item, words, own, colon):
        start, end, number, letters, after = item
        entry = listed[number]
        pick = ask = None
        if letters and not (entry.get("options") or entry.get("questions")):
            # Letters are never read out of a question without options.
            own = line.typed(after, bounds[start])
            words, letters = _tokens(own), ""
            if own:
                pick = _pick(number, text=own, stated=True, words=own.lower())
        if pick is None:
            pick, ask = _for_question(
                number, entry, letters=letters, words=lead + words, own=own,
                colon=colon, extra=extra)
        other = _second(number, words, listed)
        if other:
            pick, ask = None, _ask("choice", [number], own)
            also.append(other)
        done.append((number, pick, ask, words))

    bounds = {item[0]: (named[i + 1][0] if i + 1 < len(named)
                        else len(line.low)) for i, item in enumerate(named)}
    for item in named:
        start, end, _number, letters, _after = item
        stop = bounds[start]
        segment = line.low[end:stop]
        words = [w for w in _tokens(segment)]
        own = line.typed(end, stop)
        colon = segment.lstrip().startswith(":")
        if not letters and not colon and not _content(
                [w for w in words if w not in _BULK]):
            if not words or all(w in ("and", "both") for w in words):
                waiting.append(item)
                continue
        for bare in waiting:
            settle(bare, words if not letters else [],
                   own if not letters else "", colon)
        waiting = []
        settle(item, words, own, colon)
    for bare in waiting:
        settle(bare, [], "", False)
    # A condition asked about after the last number covers the whole line.
    every = (len(done) > 1 and done[-1][2] is not None
             and bool(_CONDITION & set(done[-1][3])))
    picks, asks, spoiled = [], [], every
    for number, pick, ask, words in done:
        if pick and not spoiled:
            picks.append(pick)
        else:
            asks.append(ask or _ask("choice", [number]))
        # Words nothing took: no later number can be trusted.
        spoiled = spoiled or bool(ask and _content(words))
    # The other number typed inside those words is asked about too.
    asked = {n for a in asks for n in a["numbers"]}
    asks += [_ask("choice", [n]) for n in sorted(set(also) - asked)]
    return picks, asks


def _fitting(words: list, listed: dict) -> list:
    return [n for n, e in listed.items()
            if e.get("options") and not e.get("questions")
            and _fit(words, e["options"])]


def _free(listed: dict) -> list:
    return [n for n, e in listed.items()
            if not (e.get("options") or e.get("questions") or e.get("closed"))]


def _apply(number: int, entry: dict, words: list, own: str,
           bulk: bool) -> tuple:
    """One question answered by words that did not name its number."""
    content = [w for w in _content(words) if w not in _BULK]
    options = entry.get("options") or []
    parts = entry.get("questions") or []
    said = " ".join(words)
    pick, ask = None, _ask("choice", [number], own)
    if parts:
        if _only_reco(content):
            pick = _pick(number, parts=[(1, "")] * len(parts), words=said,
                         bulk=bulk)
    elif options:
        index = _fit(content, options)
        if index:
            pick = _pick(number, index, words=said, bulk=bulk)
    elif not entry.get("closed") and not _ECHO_RE.search(own.lower()):
        asked = str(entry.get("question") or "").lower()
        if content and (not bulk
                        or (_only_reco(content) and "recommend" in asked)):
            pick = _pick(number, text=own, words=said, bulk=bulk)
    return (pick, None) if pick else (None, ask)


def _unnumbered(line: _Line, listed: dict) -> tuple:
    words = _tokens(line.low)
    own = line.typed(0, len(line.low))
    content = _content(words)
    bare = line.low.strip(" .!,")
    if re.fullmatch(r"[a-d]{1,4}", bare) and bare not in _FILLER - {"a"}:
        if len(listed) == 1:
            number, entry = next(iter(listed.items()))
            pick, ask = _for_question(number, entry, letters=bare, words=[],
                                      own=own)
            if pick:
                pick["stated"] = False
                return [pick], []
            return [], [ask]
        return [], [_ask("which", _free(listed) or list(listed), own)]
    if any(w in _BULK for w in words):
        rest = [w for w in content if w not in _BULK]
        if "both" in words:
            targets = (list(listed) if len(listed) == 2
                       else _fitting(rest, listed))
            if len(targets) != 2:
                return [], [_ask("which", targets or _free(listed)
                                 or list(listed), own)]
        else:
            targets = list(listed)
        picks, asks = [], []
        for number in targets:
            pick, ask = _apply(number, listed[number], rest, own, True)
            picks.append(pick) if pick else asks.append(ask)
        if not picks and len(targets) > 1:
            asks = [_ask("which", targets, own)]
        return picks, asks
    if not content or all(w in ("ok", "okay") for w in content):
        return [], []
    if len(listed) == 1:
        number, entry = next(iter(listed.items()))
        pick, ask = _apply(number, entry, words, own, False)
        return ([pick], []) if pick else ([], [ask])
    fits = _fitting(content, listed)
    if len(fits) == 1:
        pick, ask = _apply(fits[0], listed[fits[0]], words, own, False)
        return ([pick], []) if pick else ([], [ask])
    return [], [_ask("which", fits or _free(listed) or list(listed), own)]


def _meant(words: list, listed: dict) -> int:
    """The listed number a line ends on after nothing but a yes, a no or
    something done to a question, else 0: `release 2` names none."""
    if len(words) < 2 or not words[-1].isdigit():
        return 0
    number = int(words[-1])
    if number not in listed:
        return 0
    known = _YES | _NO | _VERBS | {
        w for o in listed[number].get("options") or []
        for w in _tokens(o.get("label"))}
    return number if all(w in known for w in words[:-1]) else 0


def _one_line(text: str, listed: dict) -> Reading:
    line = _Line(text)
    if not line.low.strip():
        return Reading()
    named, unknown = _codes(line, listed)
    asks = [_ask("unknown", [n]) for n in unknown]
    if "?" in line.low or line.low.split()[0] in _QUESTIONING:
        numbers = sorted({item[2] for item in named})
        asks += [_ask("choice", [n]) for n in numbers]
        if not asks and _content(_tokens(line.low)):
            asks = [_ask("which", _free(listed) or list(listed),
                         line.typed(0, len(line.low)))]
        return Reading(asks=asks, numbered=bool(named))
    words = _tokens(line.low)

    def about(numbers) -> Reading:
        """"Is that for question 5?": a yes to it applies these words, so a
        line that turns something down is never answered by a bare yes."""
        return Reading(asks=[_ask("which", numbers,
                                  line.typed(0, len(line.low)))],
                       numbered=True)

    if named:
        picks, more = _numbered(line, listed, named)
        pre = set(_tokens(line.low[:named[0][0]]))
        # "do not merge question 2": turned down before the number.
        if more and not picks and not asks and (
                pre & (_DENY - _NO) or (pre & _NO and pre & _VERBS)):
            return about(sorted({item[2] for item in named} | {
                int(w) for w in words if w.isdigit() and int(w) in listed}))
        return Reading(picks=picks, asks=asks + more, numbered=True)
    if unknown:
        return Reading(asks=asks, numbered=True)
    spoken = sorted({int(w) for w in words
                     if w.isdigit() and int(w) in listed})
    denies = bool(_DENY & set(words))
    turned = denies or bool(words) and words[0] in _RETRACTS

    meant = _meant(_content(words), listed)
    if meant:
        if turned:
            return about(spoken)
        # "skip 5": that question is meant, and nothing says what.
        return Reading(asks=[_ask("choice", [meant])], numbered=True)
    picks, more = _unnumbered(line, listed)
    targets = {p["number"] for p in picks} | {n for a in more
                                              for n in a["numbers"]}
    if spoken and targets:
        # The number typed is the one asked about, never another question.
        foreign = not _BULK & set(words) and targets - set(spoken)
        if foreign or (turned and more and not picks):
            return about(spoken)
    elif turned and more and not picks:
        for index, word in enumerate(words):
            before = [w for w in words[:index] if w not in
                      ("card", "number", "question", "the", "no", "pr", "do")]
            if word.isdigit() and before and before[-1] in _ACTS | {"not"}:
                # An unlisted number is never taken for another question.
                return Reading(asks=[_ask("unknown", [int(word)])],
                               numbered=True)
    return Reading(picks=picks, asks=more)


def _reply_words(line: _Line) -> list:
    """The words of a reply without the parts that only keep company."""
    parts = [_tokens(part) for part in re.split(r"[\n,;.!]+", line.low)]
    kept = [p for p in parts if p and " ".join(p) not in _COURTESY]
    return [w for part in kept or parts for w in part]


def _own_choice(line: _Line, listed: dict, numbers: list) -> bool:
    """Whether a reply says for itself what to choose: a letter on a number,
    a number with a no after it, or a word of the choices of a question asked
    about or typed. `5 yes` is a yes to the question asked, not a choice."""
    words = _tokens(line.low)
    if any(item[3] for item in _codes(line, listed)[0]):
        return True
    if any(a.isdigit() and int(a) in listed and b in _NO
           for a, b in zip(words, words[1:])):
        return True
    about = set(numbers) | {int(w) for w in words
                            if w.isdigit() and int(w) in listed}
    labels = {w for n in about for o in listed[n].get("options") or []
              for w in _tokens(o.get("label"))}
    return bool((labels - _CONFIRMING - _FILLER) & set(words))


def _filled(text: str, listed: dict, pending: dict) -> Optional[Reading]:
    """The reply to the one question Dark Army asked back, or None when the
    line is a reply of its own."""
    line = _Line(text.strip())
    words = _tokens(line.low)
    numbers = [n for n in pending["numbers"] if n in listed]
    if not numbers or not words:
        return None
    if pending["kind"] == "which":
        words = _reply_words(line)
        digits = {int(w) for w in words if w.isdigit()}
        said = set(words)
        yes, deny = bool(said & _YES), bool(said & _DENY)
        bulk = said & _BULK
        if ("?" in line.low or not (yes or deny or bulk or digits)
                or _own_choice(line, listed, numbers)):
            return None
        # A reply made only of these, or one that opens with a yes or a no,
        # answers the question asked: "yes it is", "yes, that is for 5".
        only = all(w in _CONFIRMING or w in _FILLER or w.isdigit()
                   for w in words)
        clear = only and digits <= set(numbers)
        if not (yes or deny):
            if not clear:
                return None
        elif not (only or words[0] in _YES | _NO):
            return None
        if deny:
            return Reading()
        if digits:
            targets = [n for n in numbers if n in digits]
        elif "both" in bulk:
            targets = numbers if len(numbers) == 2 else []
        elif bulk or len(numbers) == 1:
            targets = numbers
        else:
            targets = []
        if not clear or not targets or (
                len(targets) > 1 and said & _EITHER and not digits):
            if not yes:
                return None
            again = sorted(set(numbers) | (digits & set(listed)))
            return Reading(asks=[_ask("which", again, pending["words"])])
        before = _Line(pending["words"])
        out = Reading()
        for number in targets:
            pick, ask = _apply(number, listed[number], _tokens(before.low),
                               pending["words"], False)
            if pick:
                pick["bulk"] = len(targets) > 1
                out.picks.append(pick)
            else:
                out.asks.append(ask)
        return out
    named, unknown = _codes(line, listed)
    if named or unknown or "?" in line.low:
        return None
    number = numbers[0]
    bare = line.low.strip(" .!,")
    letters = bare if re.fullmatch(r"[a-d]{1,4}", bare) else ""
    entry = listed[number]
    if letters and not (entry.get("options") or entry.get("questions")):
        letters = ""
    pick, ask = _for_question(
        number, entry, letters=letters, words=[] if letters else words,
        own=line.typed(0, len(line.low)))
    if pick and pick["text"] and (entry.get("options")
                                  or entry.get("questions")):
        # Asked back about its choices: only a choice answers it.
        pick, ask = None, _ask("choice", [number])
    if pick:
        pick["stated"] = False
        return Reading(picks=[pick])
    return Reading(asks=[ask])


def _split(whole: str, listed: dict, pending: dict) -> Optional[Reading]:
    """A reply of several lines where some answer the question asked back and
    the others say more (`yes`, then `3 small`), else None."""
    answers, others = [], []
    if any(" ".join(_tokens(_Line(p).low)) in _TAKEBACK
           for p in whole.splitlines()):
        return Reading(takeback=True)      # "yes", then "hold on"
    for part in whole.splitlines():
        words = _tokens(_Line(part).low)
        if not part.strip() or " ".join(words) in _COURTESY:
            continue
        fits = _filled(part, listed, pending) is not None
        (answers if fits else others).append(part)
    head = _filled("\n".join(answers), listed, pending) if answers else None
    if head is None or not others:
        return None
    for part in others:
        got = _one_line(part, listed)
        if not (got.picks or got.numbered):
            # "yes", then "but only tomorrow": nothing is applied.
            return Reading(asks=[_ask(
                "which", [n for n in pending["numbers"] if n in listed],
                pending["words"])])
    tail = read("\n".join(others), listed)
    spoken = {p["number"] for p in tail.picks} | {
        n for a in tail.asks for n in a["numbers"]}
    tail.picks = [p for p in head.picks
                  if p["number"] not in spoken] + tail.picks
    tail.asks = head.asks + tail.asks
    tail.numbered, tail.voids, tail.courtesy = True, False, False
    return tail


def read(text: str, listed: dict, pending: Optional[dict] = None) -> Reading:
    """The person's line(s) over `listed` (`{number: entry}`). `pending` is the
    one question asked back, for the next line only."""
    whole = str(text or "").strip()
    folded = " ".join(_tokens(_Line(whole).low))
    if folded in _TAKEBACK:
        return Reading(takeback=True)
    doubted = False
    if pending:
        which = pending["kind"] == "which"
        # A yes to the question asked back never counts at once: the earlier
        # words may have turned it down in any words at all.
        doubted = which and bool(_YES & set(_tokens(whole)))
        filled = _split(whole, listed, pending) if which else None
        if filled is None:
            filled = _filled(whole, listed, pending)
        if filled is not None:
            filled.doubt = filled.doubt or doubted
            return filled
    out, order, clashed = Reading(), {}, set()
    out.doubt = (any(c not in _ACCOUNTED for c in whole)
                 or whole.count("(") != whole.count(")"))
    lines = [(part, _tokens(_Line(part).low)) for part in whole.splitlines()]
    lines = [(part, words) for part, words in lines if part.strip()]
    out.courtesy = bool(lines) and all(
        " ".join(words) in _COURTESY for _part, words in lines)
    own_pick = retracting = unread = False
    about: set = set()
    for part, words in lines:
        if " ".join(words) in _TAKEBACK:
            order.clear()
            clashed.clear()
            out.asks, out.takeback, out.doubt = [], True, True
            continue
        if (order or out.asks) and " ".join(words) in _COURTESY:
            out.doubt = True
            continue
        got = _one_line(part, listed)
        retracts = not got.numbered and bool(words) and words[0] in _RETRACTS
        # A choice of its own, or words that are not a denial.
        own = got.numbered or any(
            p["option"] or p["parts"] or not retracts for p in got.picks)
        unclear = bool(got.asks) and not got.picks
        if not own and (retracts or unclear) and (order or out.asks):
            stood = set(order) | {n for a in out.asks for n in a["numbers"]}
            order.clear()
            clashed.clear()
            # "Is that for question 5?" stays that question.
            kept = [a for a in out.asks
                    if a["kind"] == "which" and set(a["numbers"]) <= about]
            out.asks = kept + [_ask("choice", [n])
                               for n in sorted(stood - about) if n in listed]
            out.doubt = True
            continue
        own_pick = own_pick or (own and bool(got.picks or got.numbered))
        retracting = retracting or retracts
        unread = unread or unclear
        if not got.picks and not got.asks and _content(words) and any(
                w not in ("ok", "okay") for w in _content(words)):
            out.doubt = True
        out.numbered = out.numbered or got.numbered
        out.asks += got.asks
        if got.numbered:
            about |= {n for a in got.asks if a["kind"] == "which"
                      for n in a["numbers"]}
        for pick in got.picks:
            number = pick["number"]
            if not got.numbered:
                if number in about:
                    continue           # "do not merge 5", then "yes"
                # A later answer with no number wins.
                order[number] = pick
                clashed.discard(number)
                out.asks = [a for a in out.asks if a["numbers"] != [number]]
                continue
            had = order.get(number)
            if had and any(had[k] != pick[k]
                           for k in ("option", "text", "parts")):
                clashed.add(number)
            order.setdefault(number, pick)
    spoken = set(order) | {n for a in out.asks for n in a["numbers"]}
    if len(spoken) > 1 and _EITHER & set(_tokens(_Line(whole).low)):
        out.doubt = True               # "5A, 6A, pick one"
    out.voids = (not out.takeback and not own_pick
                 and (retracting or unread))
    out.doubt = out.doubt or doubted or bool(out.asks or clashed)
    asked = {n for a in out.asks if a["kind"] == "choice"
             for n in a["numbers"]}
    out.asks += [_ask("choice", [n]) for n in sorted(clashed - asked)]
    asked = {n for a in out.asks if a["kind"] == "choice"
             for n in a["numbers"]}
    out.picks = [p for n, p in order.items() if n not in asked | about]
    return out


# --- the question back ----------------------------------------------------------


def _quoted(entry: dict) -> str:
    words = plain(entry.get("question"))
    if len(words) > QUOTED_CHARS:
        words = words[:QUOTED_CHARS].rstrip() + "\u2026"
    return f"\u201c{words}\u201d" if words else ""


def _named(number: int, entry: dict) -> str:
    quoted = _quoted(entry)
    return f"question {number}" + (f" ({quoted})" if quoted else "")


def question_for(asks: list, listed: dict) -> str:
    """The one short question for a whole reply, the choices in words. It
    asks about the first unclear part and names the others."""
    if not asks:
        return ""
    first = asks[0]
    numbers = [n for n in first["numbers"] if first["kind"] == "unknown"
               or n in listed]
    if first["kind"] == "unknown":
        said = f"{numbers[0]} is not on the last list."
    elif first["kind"] == "which":
        names = [_named(n, listed[n]) for n in numbers]
        if len(names) == 1:
            said = f"Is that for {names[0]}?"
        else:
            every = "both" if len(names) == 2 else "all of them"
            said = f"Is that for {', '.join(names)}, or {every}?"
    else:
        number = numbers[0]
        entry = listed[number]
        quoted = _quoted(entry)
        head = f"Question {number}" + (f", {quoted}" if quoted else "") + ": "
        options = entry.get("options") or []
        if entry.get("questions"):
            said = head + ("say one letter for each part, or \"as you "
                           "recommend\".")
        elif options:
            labels = [f"\u201c{plain(o.get('label')) or 'ABCD'[i % 4]}\u201d"
                      for i, o in enumerate(options)]
            said = head + "do you mean " + (
                " or ".join(labels) if len(labels) < 3
                else ", ".join(labels[:-1]) + " or " + labels[-1]) + "?"
        else:
            said = head + "what should the answer be?"
    others = sorted({n for a in asks[1:] for n in a["numbers"]}
                    - set(numbers))
    if others:
        said += (f" Also still open: {', '.join(str(n) for n in others)}.")
    return said
