"""Which cards build one thing together, and in what order (`docs/epics.md`).

A pure module in `card_priority.py`'s shape: the command line, the prompt, the
parse of the answer, the ordering rule and the ledger are all testable with
dicts and strings, while the subprocess belongs to the daemon, which owns the
event loop.

**The model sees tokens, never ids.** Cards are `C1..Cn` and epics `E1..Em`;
the answer is mapped back here, so the model can neither name a real card nor
invent one. **The bias toward few, coarse groups is in code**, not left to the
model (an earlier folder filer made 24 folders for 27 cards): at least two
members, at most eight, at most eight epics per run, and an empty or
malformed answer is *no change*.

The model is asked for the grouping and a rough order only. The order a
session works is then made to respect every `blocked_by` by `order_members`,
whatever the model said.
"""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Optional

from . import board, card_priority
from .paths import atomic_write_json
from .session_title import defang

logger = logging.getLogger("dark-army")

#: The scorer's cheap model, shared on purpose.
MODEL = card_priority.MODEL

TIMEOUT_SECONDS = 90.0

#: At most sixty cards go to the model in one call (one *window*).
MAX_INPUT_CARDS = 60
#: A regroup asks once per window, at most this many windows (240 cards):
#: a project with more eligible cards than one window holds is covered by
#: successive calls, cards in no epic first, never by the first sixty alone.
MAX_REGROUP_WINDOWS = 4
MIN_MEMBERS = 2
#: Equal to the batch ceiling, so any helper-made epic fits one session.
MAX_MEMBERS = board.MAX_BATCH_CARDS
MAX_EPICS_PER_REGROUP = 8
MAX_TITLE_WORDS = 6
MAX_TITLE_CHARS = 60
MAX_SUMMARY_INPUT = 160

PROMPT_HEAD = (
    "You are grouping the cards on one project's board into epics. An epic "
    "is a few cards that build one piece of functionality together. Answer "
    "with JSON only, in exactly this shape and nothing else:\n"
    '{"epics":[{"epic":"E2" or "new","title":"a short name","cards":["C4","C1"]}]}\n\n'
    "Rules:\n"
    "- Epics are finer than areas (an area says who leads) but prefer "
    "fewer, larger epics. Leave a card alone when it stands alone.\n"
    "- Each epic holds 2 to 8 cards. A title is at most 6 words.\n"
    "- Keep existing epics (E1, E2, ...) and their order unless a card "
    "clearly belongs elsewhere; name an existing epic by its token, a new "
    'one by "new".\n'
    "- Cards marked FIXED were placed by a person: never move them, but "
    "they count as members of the epic they are in.\n"
    "- Order each epic's cards so that foundations come first, and a card "
    "that waits on another comes after it.\n"
    "- Do not use any tools. Do not do the work.\n\n"
)


def _squash(text, limit: int) -> str:
    return " ".join(str(text or "").split())[:limit]


def tokens_for(cards: list, epics: list) -> dict:
    """The token tables for one regroup, in the order given:
    `{"cards": {"C1": id}, "epics": {"E1": id}, "fixed": {"C3"},
    "fixed_in": {"E1": 2}}`."""
    ctok = {f"C{n}": str(c["id"]) for n, c in enumerate(cards, start=1)}
    etok = {f"E{n}": str(e["id"]) for n, e in enumerate(epics, start=1)}
    by_id = {v: k for k, v in ctok.items()}
    eby = {v: k for k, v in etok.items()}
    fixed = {by_id[str(c["id"])] for c in cards if str(c.get("epic_pinned") or "")}
    fixed_in: dict = {}
    for c in cards:
        if str(c.get("epic_pinned") or "") and str(c.get("epic_id") or "") in eby:
            t = eby[str(c["epic_id"])]
            fixed_in[t] = fixed_in.get(t, 0) + 1
    return {"cards": ctok, "epics": etok, "fixed": fixed, "fixed_in": fixed_in}


def prompt_for(project: str, cards: list, epics: list, areas=()) -> str:
    """The whole `-p` argument. Tokens only: no card id, epic id or path."""
    tok = tokens_for(cards, epics)
    by_id = {v: k for k, v in tok["cards"].items()}
    eby = {v: k for k, v in tok["epics"].items()}
    lines = [f"PROJECT: {_squash(project, 80)}"]
    if areas:
        lines.append("AREAS: " + ", ".join(str(a) for a in areas))
    lines.append("")
    lines.append("EPICS:")
    if epics:
        for e in epics:
            lines.append(f"{eby[str(e['id'])]}: {_squash(e.get('title'), MAX_TITLE_CHARS)}")
    else:
        lines.append("(none yet)")
    lines.append("")
    lines.append("CARDS:")
    for c in cards:
        t = by_id[str(c["id"])]
        waits = [by_id[i] for i in board.parse_ids(c.get("blocked_by")) if i in by_id]
        epic = eby.get(str(c.get("epic_id") or ""), "")
        bits = [f"{t} [{c.get('column_name') or ''}]",
                _squash(c.get("title"), board.MAX_TITLE_CHARS)]
        summary = _squash(c.get("summary"), MAX_SUMMARY_INPUT)
        if summary:
            bits.append(f"- {summary}")
        extra = []
        if c.get("area"):
            extra.append(f"area={c['area']}")
        if waits:
            extra.append("waits-on=" + ",".join(waits))
        if epic:
            extra.append(f"epic={epic}")
        if str(c.get("epic_pinned") or ""):
            extra.append("FIXED")
        if extra:
            bits.append("(" + " ".join(extra) + ")")
        lines.append(" ".join(bits))
    # Card words are untrusted: the CLI inlines `@/path` even with no tools.
    return PROMPT_HEAD + defang("\n".join(lines)) + "\n"


def argv(claude_bin: str, prompt: str) -> list:
    """The five flags `card_priority.argv` and `session_title.argv` carry, for the reason
    `session_title.py` gives; dropping any turns a grouping call into a
    visible session."""
    return [
        claude_bin, "-p", prompt,
        "--model", MODEL,
        "--no-session-persistence",
        "--strict-mcp-config",
        "--setting-sources", "",
        "--tools", "",
    ]


def _title(text) -> str:
    words = _squash(text, 400).split(" ")
    words = [w for w in words if w][:MAX_TITLE_WORDS]
    return " ".join(words)[:MAX_TITLE_CHARS].strip()


def parse(raw: str, tokens: dict) -> Optional[list]:
    """The answer as `[{"epic": real id or "", "title": str, "cards": [real
    ids]}]`, or `None` for anything unusable (fail closed). An empty result is
    `None`: "the helper proposed nothing" is no change."""
    text = str(raw or "")
    lo, hi = text.find("{"), text.rfind("}")
    if lo < 0 or hi <= lo:
        return None
    try:
        data = json.loads(text[lo:hi + 1])
    except ValueError:
        return None
    groups = data.get("epics") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return None
    ctok, etok = tokens.get("cards", {}), tokens.get("epics", {})
    fixed, fixed_in = tokens.get("fixed", set()), tokens.get("fixed_in", {})
    seen: set = set()
    seen_epics: set = set()
    out: list = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        etoken = str(g.get("epic") or "").strip()
        if etoken in etok:
            if etoken in seen_epics:
                continue
            real_epic = etok[etoken]
        elif etoken.lower() == "new" or not etoken:
            real_epic, etoken = "", ""
        else:
            continue
        title = _title(g.get("title"))
        cards = g.get("cards")
        if not isinstance(cards, list):
            continue
        ids = []
        mine = []
        for t in cards:
            t = str(t).strip()
            if t not in ctok or t in seen or t in fixed:
                continue
            seen.add(t)
            mine.append(t)
            ids.append(ctok[t])
        held = int(fixed_in.get(etoken, 0)) if etoken else 0
        if len(ids) + held < MIN_MEMBERS:
            seen.difference_update(mine)
            continue
        if not real_epic and not title:
            continue
        ids = ids[:max(MAX_MEMBERS - held, 0)]
        if not ids:
            continue
        if etoken:
            seen_epics.add(etoken)
        out.append({"epic": real_epic, "title": title, "cards": ids})
        if len(out) >= MAX_EPICS_PER_REGROUP:
            break
    return out or None


def order_members(ids: list, blocked_by: dict) -> list:
    """A stable topological order: a card follows every member it waits on.
    Kahn's algorithm taking the lowest proposed index first; on a cycle the
    proposed order, unchanged."""
    ids = [str(i) for i in ids]
    index = {cid: n for n, cid in enumerate(ids)}
    waits = {cid: {w for w in (blocked_by.get(cid) or []) if w in index and w != cid}
             for cid in ids}
    done: list = []
    left = set(ids)
    while left:
        ready = [c for c in left if not (waits[c] & left)]
        if not ready:
            return ids
        nxt = min(ready, key=lambda c: index[c])
        done.append(nxt)
        left.discard(nxt)
    return done


def windows(cards: list) -> list:
    """The regroup's windows of card ids: every eligible card, cards in no
    epic and not placed by a person first (they are the ones still to
    group), then the rest, each half in the order given; cut into runs of
    `MAX_INPUT_CARDS`, at most `MAX_REGROUP_WINDOWS` of them. Taking the
    first sixty in board order once left a long Prep never shown to the
    model: Backlog's grouped cards filled the window."""
    loose, rest = [], []
    for c in cards:
        cid = str(c.get("id") or "")
        if not cid:
            continue
        if str(c.get("epic_id") or "") or str(c.get("epic_pinned") or ""):
            rest.append(cid)
        else:
            loose.append(cid)
    ids = loose + rest
    return [ids[i:i + MAX_INPUT_CARDS]
            for i in range(0, len(ids), MAX_INPUT_CARDS)][:MAX_REGROUP_WINDOWS]


def fingerprint(cards: list) -> str:
    rows = sorted((str(c.get("id") or ""), str(c.get("title") or ""),
                   str(c.get("summary") or ""), str(c.get("epic_id") or ""),
                   str(c.get("epic_pinned") or ""), str(c.get("column_name") or ""))
                  for c in cards)
    return hashlib.sha256(json.dumps(rows).encode("utf-8")).hexdigest()


class RegroupLedger:
    """`{"last_all_at": float, "roots": {root: {"at", "fingerprint", "note"}}}`
    in a JSON file. Corrupt reads as empty; unknown keys are tolerated and
    missing ones defaulted; the write is atomic."""

    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else None
        self.last_all_at = 0.0
        self.roots: dict = {}
        self.load()

    def load(self) -> None:
        self.last_all_at, self.roots = 0.0, {}
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.debug("epic regroup ledger unreadable", exc_info=True)
            return
        if not isinstance(data, dict):
            return
        try:
            self.last_all_at = float(data.get("last_all_at") or 0)
        except (TypeError, ValueError):
            self.last_all_at = 0.0
        roots = data.get("roots")
        if isinstance(roots, dict):
            for root, row in roots.items():
                if not isinstance(root, str) or not isinstance(row, dict):
                    continue
                try:
                    at = float(row.get("at") or 0)
                except (TypeError, ValueError):
                    at = 0.0
                self.roots[root] = {"at": at,
                                    "fingerprint": str(row.get("fingerprint") or ""),
                                    "note": str(row.get("note") or "")}

    def get(self, root: str) -> dict:
        return dict(self.roots.get(root) or {"at": 0.0, "fingerprint": "", "note": ""})

    def record(self, root: str, at: float, fingerprint: str, note: str) -> None:
        self.roots[root] = {"at": float(at), "fingerprint": str(fingerprint),
                            "note": str(note)}
        self.save()

    def stamp_all(self, at: float) -> None:
        self.last_all_at = float(at)
        self.save()

    def newest(self) -> dict:
        """The most recent root's row, or `{}` when nothing has run."""
        if not self.roots:
            return {}
        return max(self.roots.values(), key=lambda r: r.get("at", 0.0))

    def save(self) -> None:
        if self.path is None:
            return
        try:
            atomic_write_json(self.path, {"last_all_at": self.last_all_at,
                                          "roots": self.roots})
        except OSError:
            logger.debug("epic regroup ledger unwritable", exc_info=True)


__all__ = ["MODEL", "TIMEOUT_SECONDS", "MAX_INPUT_CARDS",
           "MAX_REGROUP_WINDOWS", "MIN_MEMBERS",
           "MAX_MEMBERS", "MAX_EPICS_PER_REGROUP", "MAX_TITLE_WORDS",
           "PROMPT_HEAD", "tokens_for", "prompt_for", "argv", "parse",
           "order_members", "windows", "fingerprint", "RegroupLedger"]
