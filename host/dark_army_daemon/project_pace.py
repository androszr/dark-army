"""How fast each project's cards are built, one line a day. Pure: no clock, no
I/O, no board (`docs/delivery-lead.md`, *Each project's pace*).

A card's build time is its first build attempt, start to finish. The day's
figure is the middle card; the usual is the project's own middle over the 14
days before. Check time is read once from a finished card's session records
and kept as a few numbers (`daemon_factory.py`), never as commands."""

from __future__ import annotations

import math
import os
import statistics
import time

from . import insights, procedure_check

DAY = 86400.0
#: Fewer finished cards than this and nothing is said about the day.
LEAST = 5
#: Fewer cards before the day than this and there is no usual.
LEAST_USUAL = 10
#: How far back the last five may lie when a day holds fewer.
RECENT = 3 * DAY
USUAL_SPAN = 14 * DAY
#: Slower: this many times the usual, and at least `MARGIN` more.
SLOWER = 1.5
MARGIN = 1800.0
STILL_SHOWN = 3600.0
#: What the record keeps of the cards read.
KEEP = 17 * DAY
MAX_ROWS = 1000
#: The newest cards of one project whose session records are read.
NEWEST = 10
MAX_LINES = 8
MAX_KEPT_LINES = 16
MAX_LINE_CHARS = 600
MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")

#: A program that is a check by itself.
CHECKERS = frozenset(("pytest", "vitest", "jest", "playwright", "tsc",
                      "eslint", "ruff", "mypy", "xcodebuild"))
#: A program that runs one, when a later word says so.
RUNNERS = frozenset(("npm", "pnpm", "yarn", "bun", "npx", "node", "uv",
                     "swift", "cargo", "go", "make", "sh", "bash", "zsh"))
CHECK_WORDS = CHECKERS | frozenset(("test", "tests", "e2e", "play", "plays",
                                    "build", "lint", "typecheck", "check",
                                    "speed", "bench"))
SHELLS = frozenset(("sh", "bash", "zsh"))


def _num(value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    value = float(value)
    return value if math.isfinite(value) and value > 0 else 0.0


# -- what is a check ----------------------------------------------------------

def is_check(command, deeper: bool = True) -> bool:
    """Whether a shell command's name shows that it is a check. One that does
    not is missed, so every figure built on this says "at least"."""
    for segment in procedure_check.segments(str(command or "")):
        words = procedure_check.program(segment)
        if not words:
            continue
        program = words[0].rsplit("/", 1)[-1]
        if program in CHECKERS:
            return True
        if program not in RUNNERS and not program.startswith("python"):
            continue
        for n, word in enumerate(words[1:], 1):
            if any(part in CHECK_WORDS for part in word.split("/")):
                return True
            if (deeper and program in SHELLS and word.startswith("-")
                    and word.endswith("c") and n + 1 < len(words)
                    and is_check(words[n + 1], False)):
                return True
    return False


# -- the cards ----------------------------------------------------------------

def merged(spans) -> list:
    """The union of `(start, end)` spans, in order."""
    out: list = []
    for start, end in sorted((s, e) for s, e in spans if e > s):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return [(s, e) for s, e in out]


def overlap(a, b) -> float:
    """Seconds that lie in both unions of spans."""
    return sum(max(0.0, min(e, f) - max(s, g))
               for s, e in merged(a) for g, f in merged(b))


def cards_of(facts, skip=()) -> dict:
    """`{root: [{id, title, start, end, build_s, still_s}]}` from
    `lifecycle_insight_facts`. `skip` holds the goal and scout cards."""
    facts = facts if isinstance(facts, dict) else {}
    out: dict = {}
    for row in facts.get("finished") or ():
        ident, root = str(row.get("card_id") or ""), str(row.get("root") or "")
        end = _num(row.get("finished_at"))
        starts = [_num(a.get("started_at")) for a in
                  (facts.get("attempts") or {}).get(ident) or ()]
        start = min((s for s in starts if s), default=0.0)
        if not ident or not root or ident in skip or not 0 < start <= end:
            continue
        working = [(max(start, _num(s.get("utc_start"))),
                    min(end, _num(s.get("utc_end"))))
                   for s in (facts.get("spans") or {}).get(ident) or ()
                   if s.get("category") == "execution"]
        worked = sum(e - s for s, e in merged(working))
        out.setdefault(root, []).append({
            "id": ident, "root": root, "title": str(row.get("title") or ""),
            "start": start, "end": end, "build_s": end - start,
            "still_s": end - start - worked if worked else None})
    return out


def today(cards, now: float):
    """`(cards, enough)` for the day, or None when nothing finished in the
    last 24 hours. A thin day takes the last five of three days."""
    done = sorted((c for c in cards if c["end"] <= now),
                  key=lambda c: c["end"])
    day = [c for c in done if now - c["end"] < DAY]
    if not day:
        return None
    if len(day) >= LEAST:
        return day, True
    recent = [c for c in done if now - c["end"] < RECENT]
    if len(recent) >= LEAST:
        return recent[-LEAST:], True
    return recent, False


def usual(cards, first: float):
    """The middle build time of the 14 days before `first`, or None."""
    before = [c["build_s"] for c in cards
              if first - USUAL_SPAN <= c["end"] < first]
    return statistics.median(before) if len(before) >= LEAST_USUAL else None


def judge(middle, usual_s, told) -> str:
    """`""`, `found`, `worse`, `still` or `over`."""
    if middle is None or usual_s is None:
        return ""
    if middle >= SLOWER * usual_s and middle - usual_s >= MARGIN:
        if not told:
            return "found"
        return "worse" if middle >= SLOWER * told["middle"] else "still"
    return "over" if told else ""


def owner(rise: float, waited: float, cards: int, ratio: float,
          merge_s: float, check_s: float) -> str:
    """`delivery` when Dark Army's own test line or merge tests are the
    cause, else the project's Lead."""
    if rise > 0 and cards and waited / cards >= rise / 2:
        return "delivery"
    if ratio >= SLOWER and check_s > 0 and merge_s >= check_s / 2:
        return "delivery"
    return "lead"


def merge_tests(runs) -> list:
    """When a merge was tested and the other checks were slowed."""
    out = []
    for r in runs or ():
        if r.get("front") is True and _num(r.get("calm_s")):
            start = _num(r.get("at")) + _num(r.get("wait_s"))
            out.append((start, start + _num(r.get("calm_s"))))
    return out


# -- the words ----------------------------------------------------------------

def _date(at: float) -> str:
    local = time.localtime(at)
    return f"{local.tm_mday} {MONTHS[local.tm_mon - 1]}"


def _ratio(read, before) -> float:
    """How long a single check took against its usual, 0 when unknown."""
    now_s = [r["mid_s"] for r in read if r["mid_s"]]
    then = [r["mid_s"] for r in before if r["mid_s"]]
    if not now_s or len(then) < LEAST_USUAL:
        return 0.0
    return statistics.median(now_s) / statistics.median(then)


def _reading(root, name, cards, rows, runs, told, now):
    """One project's line and what follows from it, or None."""
    got = today(cards, now)
    if got is None:
        return None
    window, enough = got
    text = insights.duration_text
    if not enough:
        noun = "card" if len(window) == 1 else "cards"
        return {"name": name, "count": len(window), "slower": False,
                "state": "", "told": told,
                "line": f"{name}: {len(window)} {noun} finished in three "
                        "days: too few cards to say."}
    middle = statistics.median(c["build_s"] for c in window)
    first = min(c["end"] for c in window)
    usual_s = usual(cards, first)
    state = judge(middle, usual_s, told)
    slower = state in ("found", "worse", "still")

    kept = {r["id"]: r for r in rows}
    read = [(c, kept[c["id"]]) for c in window if c["id"] in kept]
    before = [r for r in rows
              if r["root"] == root and first - USUAL_SPAN <= r["at"] < first]
    known = len(read) >= LEAST
    ratio = _ratio([r for _c, r in read], before) if known else 0.0

    since = min(now - DAY, first)
    waited = sum(_num(r.get("wait_s")) for r in runs or ()
                 if since <= _num(r.get("at")) <= now
                 and (str(r.get("cwd") or "") + os.sep).startswith(
                     root + os.sep))
    who = owner(middle - (usual_s or middle), waited, len(window), ratio,
                sum(r["merge_s"] for _c, r in read),
                sum(r["check_s"] for _c, r in read))

    parts = [f"{name}: {text(middle)} for the middle card of {len(window)}"
             + (f", usually {text(usual_s)}." if usual_s is not None else ".")]
    if usual_s is None:
        parts.append("No usual yet.")
    if slower:
        at = told["at"] if told else now
        looks = "the Delivery Agent" if who == "delivery" \
            else "its coordinating Lead"
        parts.append(f"Slower than usual since {_date(at)}; {looks} "
                     "looks into it.")
    if known:
        check_s = statistics.median(r["check_s"] for _c, r in read)
        share = statistics.median(
            r["check_s"] / c["build_s"] for c, r in read if c["build_s"]) \
            if any(c["build_s"] for c, _r in read) else 0.0
        said = (f"Checks took at least {text(check_s)} of it "
                f"({round(min(1.0, share) * 100)}%)")
        if len(before) >= LEAST_USUAL:
            then = statistics.median(r["check_s"] for r in before)
            parts.append(f"{said}, usually {text(then)}.")
        else:
            parts += [f"{said}.", "Checks: no usual yet."]
        if ratio >= SLOWER:
            parts.append(f"One check took {ratio:.1f} times its usual.")
    else:
        parts.append("Its checks could not be read.")
    still = max((c["still_s"] or 0.0 for c in window), default=0.0)
    if still >= STILL_SHOWN:
        parts.append(f"One card stood still for {text(still)}.")

    if state == "found":
        told = {"at": now, "middle": middle, "owner": who, "usual": usual_s}
    elif state == "worse":
        told = {**told, "middle": middle, "owner": who}
    if told and usual_s is not None:
        told = {**told, "seen": now}
    event, was = None, 0.0
    if state in ("found", "worse", "over"):
        event = {"state": state, "percent": round(middle / usual_s * 100)
                 if usual_s else 0, "cards": len(window),
                 "owner": who, "checks_known": known}
        if state == "over":
            event["owner"] = told.get("owner") or who
            event["days"] = int((now - told["at"]) // DAY)
            # The usual follows a slowdown that lasts: still slow against the
            # usual it was found at is no recovery.
            before_s = told.get("usual") or 0.0
            if before_s and judge(middle, before_s, None):
                was = before_s
            told = None
    return {"name": name, "count": len(window), "slower": slower,
            "state": state, "told": told, "event": event, "owner": who,
            "middle": middle, "usual": usual_s, "was": was,
            "line": " ".join(parts)}


def told_text(reading) -> str:
    """The line of its own for the Chief Agent on a change."""
    name = reading["name"]
    if reading["state"] == "over" and reading["was"]:
        return (f"\u2713 {name} is still slower than it was, but that is its "
                f"usual now: {insights.duration_text(reading['middle'])}. Before "
                f"the slowdown it was {insights.duration_text(reading['was'])}.")
    if reading["state"] == "over":
        return (f"\u2713 {name} builds at its usual pace again: "
                f"{insights.duration_text(reading['middle'])}, usually "
                f"{insights.duration_text(reading['usual'])}.")
    hand = ("target delivery" if reading["owner"] == "delivery"
            else f"target mission, for {name}'s Lead")
    return (f"\u26a0 {reading['line']} Bigger cards can do this too, so find "
            "the cause first. Nothing was started. Hand it over with "
            f"dark_army_delegate, {hand}.")


def look(cards: dict, names: dict, rows: list, runs: list, told: dict,
         now: float) -> dict:
    """Every project judged: the daily `lines`, what to `say` to the Chief
    Agent, the new `told`, the counted `events` and each root's `states`."""
    # A slowdown not judged for longer than the usual spans is forgotten: the
    # next one is new, and its end is nobody's news.
    told = {root: entry for root, entry in told.items()
            if now - (entry.get("seen") or entry["at"]) <= USUAL_SPAN}
    readings, told_now = {}, dict(told)
    for root, mine in cards.items():
        name = str(names.get(root) or os.path.basename(root) or root)
        got = _reading(root, name, mine, rows, runs, told.get(root), now)
        if got is None:
            continue
        readings[root] = got
        if got["told"]:
            told_now[root] = got["told"]
        else:
            told_now.pop(root, None)
    order = sorted(readings.values(),
                   key=lambda r: (not r["slower"], -r["count"], r["name"]))
    lines = [r["line"] for r in order[:MAX_LINES]]
    if len(order) > MAX_LINES:
        lines.append(f"and {len(order) - MAX_LINES} more")
    changed = [r for r in order if r.get("event")]
    return {"lines": lines, "told": told_now,
            "say": [told_text(r) for r in changed],
            "events": [r["event"] for r in changed],
            "states": {root: r["state"] for root, r in readings.items()}}


# -- the record ---------------------------------------------------------------

def prune(rows: list, now: float) -> list:
    return [r for r in rows if now - r["at"] < KEEP][-MAX_ROWS:]


def read_pace(data) -> dict:
    """The `pace` part of the factory record; a damaged part reads as
    empty."""
    data = data if isinstance(data, dict) else {}

    def texts(key):
        raw = data.get(key)
        return [t[:MAX_LINE_CHARS] for t in raw if isinstance(t, str)][
            :MAX_KEPT_LINES] if isinstance(raw, list) else []

    rows = []
    raw = data.get("cards")
    for row in raw if isinstance(raw, list) else ():
        if not isinstance(row, dict):
            continue
        ident, root = row.get("id"), row.get("root")
        if not (isinstance(ident, str) and ident and isinstance(root, str)):
            continue
        rows.append({"id": ident, "root": root, **{
            k: _num(row.get(k))
            for k in ("at", "check_s", "runs", "mid_s", "merge_s")}})
    told = {}
    raw = data.get("told")
    for root, entry in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(entry, dict) and _num(entry.get("middle")):
            told[str(root)] = {"at": _num(entry.get("at")),
                               "middle": _num(entry.get("middle")),
                               "owner": str(entry.get("owner") or "")[:16],
                               "seen": _num(entry.get("seen")),
                               "usual": _num(entry.get("usual"))}
    return {"day": str(data.get("day") or "")[:10], "lines": texts("lines"),
            "say": texts("say"), "cards": rows[-MAX_ROWS:], "told": told}
