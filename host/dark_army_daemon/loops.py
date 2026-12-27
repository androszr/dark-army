# host/dark_army_daemon/loops.py
"""Standing loops — the pure half (`plans/2026-12-17-standing-loops.md`,
`docs/standing-loops.md`).

A **loop** is a goal card whose charter has a `Keeps:` line in place of
`Done when` and `Deadline`: one purpose and one number from a fixed
catalogue (`NUMBERS`) to keep under a limit. It never finishes. It runs a
week at a time; the person's own press of **Keep going for a week** renews it
(`BoardStore.renew_loop`), and a loop nobody renews pauses by itself — it
starts nothing new, and its card stays In progress where it is.

A loop's pilot may file a card only while all four hold: the latest reading
is over the limit, the reading is at most `READING_FRESH_DAYS` old, the loop
has fewer open cards than its cap and its week has not run out
(`filing_refusal`). Dark Army reads the number once a day from a source it
already runs (`daemon_loops.LoopsMixin`); it never invents a reading, so a
missing or stale one holds the filing.

Pure module: stdlib and `goals` only. It parses, judges and words; the daemon
reads the files and the board and acts.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta
from typing import Iterable, Mapping, Optional

from . import goals

#: The catalogue: the numbers a loop may keep. Each is a number Dark Army
#: already reads; adding one is a code change (`docs/standing-loops.md`).
NUMBERS = {
    "silent_events": {
        "short": "silent events",
        "words": ("analytics events listed as live that sent nothing in "
                  "30 days"),
        "source": "the daily analytics review",
    },
}

#: The reasons a pilot's card is refused, in the order the rungs run
#: (`filing_refusal`), and `duplicate` for a second loop over one number.
REFUSAL_REASONS = ("lapsed", "cap", "week_cap", "no_reading", "in_line",
                   "duplicate", "route")

#: A loop runs this long from filing or from the last press.
WEEK_DAYS = 7
#: The default and the largest number of a loop's cards open at once.
DEFAULT_OPEN_CARDS = 2
MAX_OPEN_CARDS = 5
#: A loop files at most this many cards in any seven days: it is exempt from
#: the goal's card limit (`goals.card_limit`) and bounded here.
MAX_LOOP_CARDS_PER_WEEK = 10
#: A reading older than this many local days is no reading.
READING_FRESH_DAYS = 3
#: The ledger keeps this many readings per number and project.
KEEP_READINGS = 60
#: The most readings the page shows.
VIEW_READINGS = 14

LOOP_LAPSED = ("Loop paused — the week ran out; Keep going for a week on "
               "the Autopilot page resumes it")
ROUTE_REFUSAL = ("A loop files one card at a time with dark_army_add_card "
                 "— routes are for goals")
LOOP_UNJUDGED = "Loop waits — its cards cannot be counted yet"
DUPLICATE_REFUSAL = ("This project already has a loop keeping {words} — "
                     "renew or finish that one instead")

_KEEPS_RE = re.compile(
    r"^\s*([a-z][a-z0-9_]*)\s*(?:at most|<=|≤)\s*(\d{1,9})\s*$",
    re.IGNORECASE)


# ── the charter ────────────────────────────────────────────────────────


def parse_keeps(text) -> Optional[tuple]:
    """`(number id, bound)` from `silent_events at most 3` (also `<=` and
    `≤`), `None` for an unknown number or a bound that is not a whole
    number."""
    match = _KEEPS_RE.match(str(text or ""))
    if not match:
        return None
    number = match.group(1).lower()
    if number not in NUMBERS:
        return None
    return number, int(match.group(2))


def is_loop(charter: Optional[Mapping]) -> bool:
    """Whether a parsed charter is a loop's: it has a `Keeps:` line."""
    return bool(str((charter or {}).get("keeps") or "").strip())


def number_of(charter: Optional[Mapping]) -> str:
    kept = parse_keeps((charter or {}).get("keeps"))
    return kept[0] if kept else ""


def bound_of(charter: Optional[Mapping]) -> Optional[int]:
    kept = parse_keeps((charter or {}).get("keeps"))
    return kept[1] if kept else None


def open_limit(charter: Optional[Mapping]) -> int:
    """How many of the loop's cards may be open at once (`Open cards:`,
    1..5, two when absent or unreadable)."""
    text = str((charter or {}).get("open cards") or "").strip()
    if text.isascii() and text.isdigit() and 1 <= int(text) <= MAX_OPEN_CARDS:
        return int(text)
    return DEFAULT_OPEN_CARDS


def check_loop(fields: Mapping) -> list:
    """What is wrong with a parsed loop charter, as short phrases; `[]` when
    fit. `goals.check_charter` delegates here when `Keeps:` is present."""
    fields = fields or {}
    problems = []
    if not str(fields.get("goal") or "").strip():
        problems.append("no Goal line")
    keeps = str(fields.get("keeps") or "").strip()
    if not keeps:
        problems.append("no Keeps line")
    elif parse_keeps(keeps) is None:
        problems.append(
            "Keeps must name a number from the list and a whole-number "
            "limit, like silent_events at most 3")
    renews = str(fields.get("renews") or "").strip()
    if not renews:
        problems.append("no Renews line")
    elif goals.deadline_epoch(renews) is None:
        problems.append("Renews must be a date like 2026-12-19")
    budget = str(fields.get("budget") or "").strip().lower()
    if not budget:
        problems.append("no Budget line")
    elif goals.budget_share(budget) is None:
        problems.append("Budget must be light, half or most")
    cards = str(fields.get("open cards") or "").strip()
    if cards and not (cards.isascii() and cards.isdigit()
                      and 1 <= int(cards) <= MAX_OPEN_CARDS):
        problems.append(f"Open cards must be 1 to {MAX_OPEN_CARDS}")
    return problems


# ── the week ───────────────────────────────────────────────────────────


def _local_date(epoch) -> Optional[date]:
    if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
        return None
    try:
        return datetime.fromtimestamp(float(epoch)).date()
    except (OverflowError, OSError, ValueError):
        return None


def iso_date(text) -> Optional[date]:
    try:
        return datetime.strptime(str(text or "").strip()[:10],
                                 "%Y-%m-%d").date()
    except ValueError:
        return None


def end_day(goal: Optional[Mapping], charter: Optional[Mapping]
            ) -> Optional[date]:
    """The last local day of the loop's week, `None` when nothing opens one.

    The later of the person's last press (`loop_renewed_until`, a column no
    agent can write) and the charter's own `Renews:` **capped at a week after
    the card was filed**: the charter file is agent-writable, so it can open
    the first week and never extend one."""
    goal = goal or {}
    first = iso_date((charter or {}).get("renews"))
    created = _local_date(goal.get("created_at"))
    if first is not None and created is not None:
        first = min(first, created + timedelta(days=WEEK_DAYS))
    renewed = iso_date(goal.get("loop_renewed_until"))
    days = [d for d in (first, renewed) if d is not None]
    return max(days) if days else None


def renewed_until(goal: Optional[Mapping], charter: Optional[Mapping]
                  ) -> Optional[float]:
    """The end (23:59:59 local) of `end_day`, `None` when there is none."""
    day = end_day(goal, charter)
    if day is None:
        return None
    return datetime(day.year, day.month, day.day, 23, 59, 59).timestamp()


def lapsed(goal: Optional[Mapping], charter: Optional[Mapping],
           now: float) -> bool:
    """Whether the loop's week has run out. A loop with no readable end is
    lapsed: it fails closed."""
    until = renewed_until(goal, charter)
    return until is None or now > until


def ends_today(goal: Optional[Mapping], charter: Optional[Mapping],
               now: float) -> bool:
    day = end_day(goal, charter)
    return day is not None and day == _local_date(now)


def day_words(day: Optional[date]) -> str:
    return day.strftime("%-d %b") if day is not None else ""


# ── the cards ──────────────────────────────────────────────────────────


def open_cards(kids: Iterable[Mapping]) -> list:
    """The loop's cards still open: not in Done, or Done with the branch not
    yet merged. A step a route replaced is spent."""
    out = []
    for kid in kids or ():
        if goals.route_replaced(kid):
            continue
        if (str(kid.get("column_name") or "") != "done"
                or goals.awaiting_merge(kid)):
            out.append(kid)
    return out


def _filed_this_week(kids: Iterable[Mapping], now: float) -> int:
    count = 0
    for kid in kids or ():
        at = kid.get("created_at")
        if (isinstance(at, (int, float)) and not isinstance(at, bool)
                and 0 <= now - float(at) <= WEEK_DAYS * 86400):
            count += 1
    return count


# ── the readings ───────────────────────────────────────────────────────


def judge(charter: Mapping, readings: Iterable[Mapping], now: float) -> dict:
    """The loop's number as it stands: `{number, bound, latest, day, age,
    fresh, in_line}`. `latest` is `None` and `in_line` is `None` when there
    is no reading at all or the newest is too old — never a guess."""
    number = number_of(charter)
    bound = bound_of(charter)
    newest = None
    for row in readings or ():
        day = iso_date((row or {}).get("day"))
        value = (row or {}).get("value")
        if (day is None or isinstance(value, bool)
                or not isinstance(value, (int, float))):
            continue
        if newest is None or day > newest[0]:
            newest = (day, int(value))
    out = {"number": number, "bound": bound, "latest": None, "day": None,
           "age": None, "fresh": False, "in_line": None}
    today = _local_date(now)
    if newest is None or today is None:
        return out
    age = (today - newest[0]).days
    out.update(latest=newest[1], day=newest[0], age=age)
    if 0 <= age <= READING_FRESH_DAYS:
        out["fresh"] = True
        out["in_line"] = bound is not None and newest[1] <= bound
    return out


def number_short(number: str) -> str:
    return str((NUMBERS.get(number) or {}).get("short") or number)


def number_words(number: str) -> str:
    return str((NUMBERS.get(number) or {}).get("words") or number)


def filing_refusal(goal: Mapping, charter: Mapping, kids: Iterable[Mapping],
                   readings: Iterable[Mapping], now: float) -> tuple:
    """`(reason, words)` for a card the loop's pilot may not file now, or
    `("", "")` when it may. The rungs run in this order, so the reason is the
    first that holds."""
    kids = list(kids or ())
    cap = open_limit(charter)
    if lapsed(goal, charter, now):
        return "lapsed", LOOP_LAPSED
    held = len(open_cards(kids))
    if held >= cap:
        return "cap", (f"This loop already has {held} of {cap} cards open — "
                       "file the next one when one of them merges")
    if _filed_this_week(kids, now) >= MAX_LOOP_CARDS_PER_WEEK:
        return "week_cap", (f"This loop has filed {MAX_LOOP_CARDS_PER_WEEK} "
                            "cards in the last 7 days, the most it may file "
                            "in a week")
    reading = judge(charter, readings, now)
    short = number_short(reading["number"])
    if not reading["fresh"]:
        return "no_reading", (
            f"There is no reading of {short} from the last "
            f"{READING_FRESH_DAYS} days — Dark Army takes it with "
            f"{(NUMBERS.get(reading['number']) or {}).get('source', 'its daily review')}, "
            "and this loop files nothing until it has one")
    if reading["in_line"]:
        return "in_line", (f"Back in line — {short} is {reading['latest']}, "
                           f"within the limit of {reading['bound']}; this "
                           "loop files nothing until it goes over again")
    return "", ""


def stop_reason(goal: Mapping, charter: Mapping, now: float,
                kids: Optional[Iterable[Mapping]] = None) -> str:
    """A reason no further card of this loop may start, `""` for none.

    A loop is bound by its week (and, where it files, by its cap), not by
    the goal's card limit (`goals.card_limit`). A caller that cannot hand
    over the loop's cards (`kids=None`) cannot judge, so the loop holds:
    fail closed."""
    if kids is None:
        return LOOP_UNJUDGED
    if lapsed(goal, charter, now):
        return LOOP_LAPSED
    return ""


def duplicate_ids(pairs: Iterable[tuple]) -> set:
    """From `(goal card, charter)` pairs of running loops, the ids that must
    hold: where two keep one number in one project, the younger (by
    `created_at`, then by id) holds and the older runs."""
    groups: dict = {}
    for goal, charter in pairs or ():
        number = number_of(charter)
        if not number:
            continue
        key = (number, root_key(str((goal or {}).get("root") or "")))
        groups.setdefault(key, []).append(goal)
    held = set()
    for members in groups.values():
        members.sort(key=lambda g: (
            float(g.get("created_at") or 0.0), str(g.get("id") or "")))
        held.update(str(g.get("id") or "") for g in members[1:])
    return held


def duplicate_refusal(number: str) -> str:
    return DUPLICATE_REFUSAL.format(words=number_words(number))


# ── the words ──────────────────────────────────────────────────────────


def loop_line(goal: Mapping, kids: list, charter: Mapping,
              readings: Iterable[Mapping], pct: Optional[float],
              resets_at: Optional[float], now: Optional[float] = None) -> str:
    """The one line a loop's goal card wears, composed here, drawn verbatim.

    `LOOP · silent events 5, keep ≤ 3 · over · 2 of 2 open · renews 24 Dec ·
    window 31% of 50%` while it runs; `LOOP · autopilot off · …` while the
    card is off; `LOOP PAUSED — …` once its week has run out; `LOOP
    FINISHED` in Done. Words and absolute day names only, never a clock that
    ages: the line changes when the reading, a card or the week does."""
    now = time.time() if now is None else now
    if str(goal.get("column_name") or "") == "done":
        return "LOOP FINISHED"
    if check_loop(charter):
        return "LOOP · " + goals.CHARTER_UNFIT
    if lapsed(goal, charter, now):
        return "LOOP PAUSED — the week ran out; Keep going for a week on " \
               "the Autopilot page resumes it"
    on = goals.goal_running(goal)
    reading = judge(charter, readings, now)
    short = number_short(reading["number"])
    bound = reading["bound"]
    parts = ["LOOP"] if on else ["LOOP", "autopilot off"]
    if reading["fresh"]:
        parts.append(f"{short} {reading['latest']}, keep ≤ {bound}")
        parts.append("in line" if reading["in_line"] else "over")
    else:
        parts.append(f"{short}: no recent reading, keep ≤ {bound}")
    held = len(open_cards(kids))
    parts.append(f"{held} of {open_limit(charter)} open")
    parts.append(f"renews {day_words(end_day(goal, charter))}")
    if on:
        share = goals.budget_share(str(charter.get("budget") or "")) or \
            goals.BUDGET_SHARES[goals.DEFAULT_BUDGET]
        hold = goals.budget_hold(share, pct, resets_at, now)
        if hold:
            parts.append(hold)
        elif pct is not None:
            parts.append(f"window {pct:.0f}% of {share}%")
    return " · ".join(parts)


# ── the readings ledger ────────────────────────────────────────────────

LEDGER_VERSION = 1


def root_key(root: str) -> str:
    """A project root as the ledger and the duplicate rule compare them:
    absolute, symlinks resolved, no trailing separator."""
    root = str(root or "")
    if not root:
        return ""
    return os.path.realpath(os.path.expanduser(root)).rstrip(os.sep) or os.sep


def ledger_key(number: str, root: str) -> str:
    return f"{number}|{root_key(root)}"


def normalise(raw) -> dict:
    """A ledger from whatever was read: unknown keys kept, a missing key
    defaulted, a row that is not a day and a whole number dropped. Never
    raises; anything that is not an object reads as empty."""
    out = dict(raw) if isinstance(raw, dict) else {}
    readings = out.get("readings")
    readings = readings if isinstance(readings, dict) else {}
    clean = {}
    for key, rows in readings.items():
        if not isinstance(key, str) or not isinstance(rows, list):
            continue
        kept = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            value = row.get("value")
            if (iso_date(row.get("day")) is None or isinstance(value, bool)
                    or not isinstance(value, int)):
                continue
            kept.append(dict(row))
        kept.sort(key=lambda r: str(r["day"]))
        clean[key] = kept[-KEEP_READINGS:]
    out["version"] = LEDGER_VERSION
    out["readings"] = clean
    return out


def readings_for(ledger: Optional[Mapping], number: str, root: str) -> list:
    """The stored readings for one number in one project, oldest first."""
    rows = ((ledger or {}).get("readings") or {}).get(
        ledger_key(number, root)) or []
    return [dict(r) for r in rows if isinstance(r, dict)]


def with_reading(ledger: Optional[Mapping], number: str, root: str,
                 day: str, value: int, at: float) -> tuple:
    """`(new ledger, stored)`: a copy of `ledger` holding the reading, or the
    same readings with `stored` false when that day already has one — the
    first of the day is kept. The old ledger is never mutated: a reader on
    another thread holds either the old map or the new one."""
    current = normalise(ledger)
    key = ledger_key(number, root)
    rows = [dict(r) for r in current["readings"].get(key, [])]
    if any(r.get("day") == day for r in rows):
        return current, False
    rows.append({"day": day, "value": int(value), "at": float(at)})
    rows.sort(key=lambda r: str(r["day"]))
    readings = dict(current["readings"])
    readings[key] = rows[-KEEP_READINGS:]
    current["readings"] = readings
    return current, True


def load(path) -> dict:
    """The ledger at `path`; a missing, unreadable or corrupt file is an
    empty ledger (no reading — the loop's filing holds). Blocking."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return normalise(json.loads(handle.read(4 * 1024 * 1024)))
    except (OSError, ValueError):
        return normalise({})


def save(path, ledger: Mapping) -> None:
    """Write the ledger atomically at 0600 (`paths.atomic_write_json`).
    Raises `OSError`; the caller decides how loud to be. Blocking."""
    from . import paths
    paths.atomic_write_json(path, normalise(ledger))
