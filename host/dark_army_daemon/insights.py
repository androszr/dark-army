"""History's insights: one pure composer.

`compose` turns the lifecycle ledger's facts for a range (and the range before
it), the token history's facts and the board's last published cards into the
one answer the Mac's History page and, projected, the phone's draw: a headline
sentence, three figures with their change, a trend, a short list of things to
do and where an average card's time goes. Every threshold is in the one table
below; every sentence is a fixed template carrying numbers, dates and a closed
model-family word, never anything a person typed.

No I/O and no clock read (`now` is passed in), so the composer is a pure
function of its arguments (`docs/lifecycle-timing.md`, *Reads*).
"""
from __future__ import annotations

import math
import re
from datetime import datetime, time as dtime, timedelta

from .board_lifecycle import nearest_rank
from .history import local_day

RANGES = {"7d": 7, "30d": 30, "90d": 90}
#: A day with fewer finished cards than this is left out of the lines.
MIN_CARDS_PER_DAY = 3
#: A day this many times the usual is a spike.
SPIKE_FACTOR = 3.0
#: Prep + Backlog larger than this many weeks of finished work is a backlog.
BACKLOG_WEEKS = 4
#: One model family writing more than this share of the output tokens.
MODEL_SHARE = 0.60
MIN_MODEL_TOKENS = 100_000
MAX_FINDINGS = 6
MAX_FINDING_CARDS = 20
MAX_MARKERS = 12
#: Rule floors: a spike needs this many events whatever the multiple.
MIN_SECOND_RUNS = 3
MIN_COMPACTIONS = 5
#: A review this many times the work is "the wait".
WAIT_FACTOR = 4
REWORK_SHARE = 0.15
#: A segment of the breakdown bar writes its time inside when this wide.
SEGMENT_TEXT_SHARE = 0.12

FINDING_KINDS = ("unmerged", "backlog", "second_runs", "slow_runs",
                 "compactions", "model_share")
VERBS = ("review_merge_all", "mission_control", "show_cards", "model_router",
         "open_board", "")
TONES = ("green", "amber", "red", "blue")
HEADLINE_KINDS = ("thin", "wait", "rework", "steady")
HEADLINES = {
    "thin": "Too few cards finished in this range to read a pattern.",
    "wait": "Agents finish a card in {work}. Then it waits {review} for you.",
    "rework": "One card in {n} needs a second run.",
    "steady": "Agents finish a card in {work}, and you review it in {review}.",
}
SEGMENTS = ("queue", "execution", "rework", "review", "manual_check")
SEGMENT_LABELS = {
    "queue": "Queued", "execution": "Agent working", "rework": "Rework",
    "review": "Waiting for your review", "manual_check": "Manual check",
}
#: Highest priority first: each instant of a card counts once.
_PRIORITY = ("execution", "queue", "rework", "review", "manual_check")

_RELEASE = re.compile(r"^(?:Release\s+)?v?(\d+\.\d+\.\d+)(?::|\s|$)")
_FAMILIES = (("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku"),
             ("codex", "Codex"), ("gpt", "GPT"), ("grok", "Grok"))

FOOTNOTE = ("Review time counts nights and weekends. Recent days can still "
            "rise while a card's review is open.")
CHART_CAPTION = "Hours per finished card, daily median"
CHART_SOURCE = (
    "Source: the board's lifecycle record (run, queue, review and manual-check "
    "spans per card). Days with fewer than 3 finished cards are left out of the "
    "lines. Recent days can rise. Release markers come from each project's own "
    "release tags.")


# ── small pure helpers ────────────────────────────────────────────────────────

def duration_text(seconds) -> str:
    """16 min / 10.4 h / 2.1 d."""
    s = max(0.0, float(seconds or 0))
    minutes = round(s / 60)
    if minutes < 60:
        return f"{minutes} min"
    if s < 86400:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.1f} d"


def _median(values):
    return nearest_rank(list(values), 0.5)


def _measured_median(values):
    """The median of the measured values only: a card with no complete span
    of that kind (pruned, left-censored, gap-only) has no reading, and is
    never counted as a measured zero."""
    return _median(v for v in values if v and v > 0)


def _day_label(day: str) -> str:
    d = datetime.strptime(day, "%Y-%m-%d")
    return f"{d.strftime('%b')} {d.day}"


def _span_label(a: str, b: str) -> str:
    if a == b:
        return _day_label(a)
    da, db = datetime.strptime(a, "%Y-%m-%d"), datetime.strptime(b, "%Y-%m-%d")
    if da.month == db.month and da.year == db.year:
        return f"{_day_label(a)}–{db.day}"
    return f"{_day_label(a)}–{_day_label(b)}"


def window(now: float, days: int):
    """`(from_ts, to_ts, prior_from_ts, day_strings)`: the range is the last
    `days` local days ending with today; the prior range is the `days` before."""
    today = datetime.fromtimestamp(now).date()
    first = today - timedelta(days=days - 1)
    from_ts = datetime.combine(first, dtime.min).timestamp()
    to_ts = datetime.combine(today + timedelta(days=1), dtime.min).timestamp()
    prior = datetime.combine(first - timedelta(days=days), dtime.min).timestamp()
    names = [(first + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]
    return from_ts, to_ts, prior, names


def _class_of(span):
    category = span.get("category")
    cause = span.get("cause") or ""
    if category in ("execution", "queue", "rework"):
        return category
    if category == "review":
        if cause == "manual_check":
            return "manual_check"
        if cause in ("review", ""):
            return "review"
    return None


def partition(spans) -> dict:
    """Seconds per `SEGMENTS` key, each instant counted once in the priority
    execution > queue > rework > review > manual_check. Rework overlays the
    other categories (`docs/lifecycle-timing.md`), so the raw rows must never
    be added. Gap and unknown rows are ignored."""
    cuts, rows = set(), []
    for span in spans or ():
        cls = _class_of(span)
        if cls is None or span.get("coverage", "complete") != "complete":
            continue
        a, b = float(span["utc_start"]), float(span["utc_end"])
        if b <= a:
            continue
        rows.append((a, b, cls))
        cuts.update((a, b))
    out = {key: 0.0 for key in SEGMENTS}
    edges = sorted(cuts)
    for lo, hi in zip(edges, edges[1:]):
        active = {cls for a, b, cls in rows if a <= lo and hi <= b}
        for cls in _PRIORITY:
            if cls in active:
                out[cls] += hi - lo
                break
    return out


def release_markers(rows, *, days=None, cap=MAX_MARKERS):
    """Version markers from `{ts, label, project}` rows: a label counts only
    as `X.Y.Z`, `vX.Y.Z` or a `Release X.Y.Z:` subject; `nightly`, `v1.2` and
    `foo-1.2.3` are dropped. One per (day, label), the newest `cap`, oldest
    first, and only inside `days` (local day strings) when given."""
    seen, out = set(), []
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        match = _RELEASE.match(str(row.get("label") or "").strip())
        try:
            day = local_day(float(row.get("ts")))
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if not match or (days is not None and day not in days):
            continue
        key = (day, match.group(1))
        if key in seen:
            continue
        seen.add(key)
        out.append({"day": day, "label": match.group(1),
                    "project": str(row.get("project") or "")})
    out.sort(key=lambda m: (m["day"], m["label"]))
    return out[-cap:]


def _family(model: str) -> str:
    low = str(model or "").lower()
    for needle, word in _FAMILIES:
        if needle in low:
            return word
    return "One model"


# ── per-card rows ─────────────────────────────────────────────────────────────

def _card_rows(facts):
    rows = []
    for card in (facts or {}).get("finished") or ():
        cid = card["card_id"]
        spans = (facts.get("spans") or {}).get(cid, [])
        attempts = (facts.get("attempts") or {}).get(cid, [])
        # Each instant counted once, so the figures and the breakdown bar
        # agree for the same card (overlapping attempts are not double-counted).
        part = partition(spans)
        work, review = part["execution"], part["review"]
        rows.append({
            "card_id": cid, "title": str(card.get("title") or ""),
            "day": local_day(card["finished_at"]),
            "work_s": work, "review_s": review,
            "attempts": max(1, len(attempts)),
            "part": part,
            "sessions": [a["session_id"] for a in attempts if a.get("session_id")],
        })
    return rows


def _summary(rows):
    n = len(rows)
    measured = [r["work_s"] for r in rows if r["work_s"] > 0]
    return {
        "n": n,
        "work": _measured_median(r["work_s"] for r in rows),
        "review": _measured_median(r["review_s"] for r in rows),
        "work_mean": (sum(measured) / len(measured)) if measured else None,
        "second": sum(1 for r in rows if r["attempts"] > 1),
    }


def _pct(k, n):
    return round(100 * k / n) if n else 0


def _figures(cur, prior, days):
    n = cur["n"]
    known = prior["n"] >= MIN_CARDS_PER_DAY

    def change(text):
        return f"Was {text} the previous {days} days." if known else ""

    work = duration_text(cur["work"]) if n else "—"
    review = duration_text(cur["review"]) if n else "—"
    second = f"{_pct(cur['second'], n)}%" if n else "—"
    figures = [
        {"key": "work", "tone": "green", "label": "Agent work per card",
         "value_text": work,
         "detail": (f"Median run, start to finish. Average "
                    f"{duration_text(cur['work_mean'])}." if n else ""),
         "change_text": change(duration_text(prior["work"])) if known else ""},
        {"key": "review", "tone": "amber", "label": "Waiting for your review",
         "value_text": review,
         "detail": "Median per card, run ended → merged." if n else "",
         "change_text": change(duration_text(prior["review"])) if known else ""},
        {"key": "second_runs", "tone": "red", "label": "Needed a second run",
         "value_text": second,
         "detail": f"{cur['second']} of {n} cards." if n else "",
         "change_text": change(f"{_pct(prior['second'], prior['n'])}%") if known else ""},
    ]
    for fig in figures:
        fig["spoken"] = " ".join(
            x for x in (f"{fig['label']}: {fig['value_text']}.", fig["detail"],
                        fig["change_text"]) if x)
    return figures


def _headline(cur, days):
    n = cur["n"]
    if n < MIN_CARDS_PER_DAY:
        return "thin", HEADLINES["thin"]
    work, review = cur["work"] or 0, cur["review"] or 0
    if review > 0 and work > 0 and review >= WAIT_FACTOR * work:
        return "wait", HEADLINES["wait"].format(
            work=duration_text(work), review=duration_text(review))
    share = cur["second"] / n
    if share >= REWORK_SHARE:
        return "rework", HEADLINES["rework"].format(n=max(1, round(1 / share)))
    return "steady", HEADLINES["steady"].format(
        work=duration_text(work), review=duration_text(review))


def _plural(n, one, many):
    return one if n == 1 else many


def _num(x):
    return f"{x:.1f}".rstrip("0").rstrip(".") if x != int(x) else str(int(x))


def _groups(days, firing):
    """Adjacent firing days of `days` merged: `[(first_day, last_day, [days])]`."""
    out, run = [], []
    for day in days:
        if day in firing:
            run.append(day)
        elif run:
            out.append((run[0], run[-1], run))
            run = []
    if run:
        out.append((run[0], run[-1], run))
    return out


def _cards_of(ids, titles, on_board):
    out = []
    for cid in ids:
        if len(out) >= MAX_FINDING_CARDS:
            break
        out.append({"card_id": cid, "title": titles.get(cid, ""),
                    "on_board": cid in on_board})
    return out


# ── findings ──────────────────────────────────────────────────────────────────

def _findings(*, cur, rows, facts, turns, board_cards, days, day_names, root):
    scope = [c for c in board_cards or ()
             if isinstance(c, dict) and (not root or str(c.get("root") or "") == root)]
    on_board = {str(c.get("id")) for c in scope if c.get("id")}
    titles = {r["card_id"]: r["title"] for r in rows}
    for s in (facts or {}).get("started") or ():
        titles.setdefault(s["card_id"], s.get("title") or "")
    for c in scope:
        titles.setdefault(str(c.get("id")), str(c.get("title") or ""))
    findings = []

    unmerged = [c for c in scope
                if str(c.get("column") or c.get("column_name") or "") == "done"
                and c.get("review_merge_offered") and str(c.get("worktree_branch") or "")
                and not c.get("review_merge_running")]
    if unmerged:
        k = len(unmerged)
        detail = (f"Merging promptly is the biggest lever on the "
                  f"{duration_text(cur['review'])} wait." if cur["n"] else
                  "Nothing merges until you confirm.")
        findings.append({
            "kind": "unmerged", "tone": "amber",
            "title": f"{k} finished {_plural(k, 'card is', 'cards are')} not merged",
            "detail": detail, "verb": "review_merge_all",
            "verb_label": "Review & merge all", "count": k,
            "cards": _cards_of([str(c["id"]) for c in unmerged], titles, on_board)})

    waiting = [c for c in scope
               if str(c.get("column") or c.get("column_name") or "") in ("prep", "backlog")]
    if waiting and cur["n"] >= 7:
        per_day = cur["n"] / days
        needed = len(waiting) / per_day
        if needed >= BACKLOG_WEEKS * 7:
            prep = sum(1 for c in waiting if str(c.get("column") or c.get("column_name")) == "prep")
            findings.append({
                "kind": "backlog", "tone": "amber",
                "title": (f"{len(waiting)} cards are waiting to start — about "
                          f"{round(needed / 7)} weeks of work"),
                "detail": (f"{prep} in Prep and {len(waiting) - prep} in Backlog, "
                           f"against {_num(round(per_day, 1))} finished a day."),
                "verb": "mission_control", "verb_label": "Tidy Prep with Mission Control",
                "count": len(waiting), "cards": []})

    day_findings = []  # (kind, groups) — newest first, two each
    # second runs
    second_by_day = {}
    second_cards = {}
    for s in (facts or {}).get("started") or ():
        if s.get("is_first"):
            continue
        d = local_day(s["started_at"])
        second_by_day[d] = second_by_day.get(d, 0) + 1
        second_cards.setdefault(d, []).append(s["card_id"])
    counts = [second_by_day.get(d, 0) for d in day_names]
    med = _median(counts) or 0
    thr = SPIKE_FACTOR * max(1, med)
    firing = {d for d in day_names
              if second_by_day.get(d, 0) >= thr and second_by_day.get(d, 0) >= MIN_SECOND_RUNS}
    for a, b, run in reversed(_groups(day_names, firing)):
        k = sum(second_by_day[d] for d in run)
        ids = []
        for d in run:
            ids += [i for i in second_cards[d] if i not in ids]
        day_findings.append({
            "kind": "second_runs", "tone": "red",
            "title": f"{_span_label(a, b)}: {k} cards needed a second run",
            "detail": f"{_num(med)} a day is usual. Worth a look for a shared cause.",
            "verb": "show_cards", "verb_label": f"Show the {k} cards", "count": k,
            "from_day": a, "to_day": b, "span_label": f"{k} second runs",
            "cards": _cards_of(ids, titles, on_board)})

    # slow runs
    by_day = {}
    for r in rows:
        by_day.setdefault(r["day"], []).append(r)
    overall = cur["work"]
    slow = {}
    if overall:
        for d in day_names:
            group = by_day.get(d, [])
            if len(group) >= MIN_CARDS_PER_DAY:
                m = _measured_median(r["work_s"] for r in group)
                if m is not None and m >= SPIKE_FACTOR * overall:
                    slow[d] = m
    for a, b, run in reversed(_groups(day_names, set(slow))):
        peak = max(slow[d] for d in run)
        group = [r for d in run for r in by_day[d]]
        group.sort(key=lambda r: -r["work_s"])
        day_findings.append({
            "kind": "slow_runs", "tone": "red",
            "title": f"{_span_label(a, b)}: runs took {_num(round(peak / overall, 1))}× as long",
            "detail": (f"Median run {duration_text(peak)} against "
                       f"{duration_text(overall)} normally."),
            "verb": "show_cards", "verb_label": f"Show the {len(group)} cards",
            "count": len(group), "from_day": a, "to_day": b,
            "span_label": "slower runs",
            "cards": _cards_of([r["card_id"] for r in group], titles, on_board)})

    # compactions
    turns = turns or {}
    kept = turns.get("kept_since") or ""
    sess_card = {}
    for r in rows:
        for sid in r["sessions"]:
            sess_card.setdefault(sid, r["card_id"])
    comp_by_day, comp_cards = {}, {}
    for c in turns.get("compactions") or ():
        comp_by_day[c["day"]] = comp_by_day.get(c["day"], 0) + c["count"]
        cid = sess_card.get(c["session_id"])
        if cid:
            comp_cards.setdefault(c["day"], [])
            if cid not in comp_cards[c["day"]]:
                comp_cards[c["day"]].append(cid)
    if kept:
        known = [d for d in day_names if d >= kept]
        med_c = _median(comp_by_day.get(d, 0) for d in known) or 0
        thr = SPIKE_FACTOR * max(1, med_c)
        firing = {d for d in known if comp_by_day.get(d, 0) >= thr
                  and comp_by_day.get(d, 0) >= MIN_COMPACTIONS}
        for a, b, run in reversed(_groups(day_names, firing)):
            k = sum(comp_by_day[d] for d in run)
            ids = []
            for d in run:
                ids += [i for i in comp_cards.get(d, []) if i not in ids]
            day_findings.append({
                "kind": "compactions", "tone": "red",
                "title": f"{_span_label(a, b)}: {k} context compactions",
                "detail": (f"{_num(med_c)} a day is usual. Cards on those days were "
                           f"too big for one context."),
                "verb": "show_cards", "verb_label": f"Show the {len(ids)} cards"
                if ids else "Show the cards",
                "count": k, "from_day": a, "to_day": b,
                "span_label": f"{k} compactions",
                "cards": _cards_of(ids, titles, on_board)})

    for kind in ("second_runs", "slow_runs", "compactions"):
        findings += [f for f in day_findings if f["kind"] == kind][:2]

    # model share
    totals = {}
    for t in turns.get("tokens") or ():
        key = _family(t["model"])
        if key == "One model":
            key = str(t["model"])
        totals[key] = totals.get(key, 0) + t["output_tokens"]
    grand = sum(totals.values())
    if grand >= MIN_MODEL_TOKENS and totals:
        top, tokens = max(totals.items(), key=lambda kv: kv[1])
        if tokens * 100 > round(MODEL_SHARE * 100) * grand:
            word = top if top in {w for _n, w in _FAMILIES} else "One model"
            findings.append({
                "kind": "model_share", "tone": "blue",
                "title": f"{word} wrote {round(100 * tokens / grand)}% of the output tokens",
                "detail": "Planning and review steps are the candidates for a cheaper model.",
                "verb": "model_router", "verb_label": "Open the model router",
                "count": round(100 * tokens / grand), "cards": []})
    return findings[:MAX_FINDINGS]


# ── the composer ──────────────────────────────────────────────────────────────

def compose(*, facts, prior_facts, turns, board_cards, releases, range_key,
            days, root, scope_name, now) -> dict:
    _from, _to, _prior, day_names = window(now, days)
    rows = _card_rows(facts)
    prior_rows = _card_rows(prior_facts)
    cur, prior = _summary(rows), _summary(prior_rows)
    kind, headline = _headline(cur, days)
    figures = _figures(cur, prior, days)

    by_day = {}
    for r in rows:
        by_day.setdefault(r["day"], []).append(r)
    chart_days, drawn = [], []
    for d in day_names:
        group = by_day.get(d, [])
        row = {"day": d, "label": _day_label(d), "finished": len(group)}
        rh = _measured_median(r["review_s"] for r in group)
        wh = _measured_median(r["work_s"] for r in group)
        if len(group) >= MIN_CARDS_PER_DAY and rh is not None and wh is not None:
            row["review_hours"] = round(rh / 3600, 2)
            row["work_hours"] = round(wh / 3600, 2)
            drawn.append(row)
        chart_days.append(row)
    peak = max([r["review_hours"] for r in drawn] + [r["work_hours"] for r in drawn],
               default=0.0)
    step = 1
    for candidate in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        step = candidate
        if peak / candidate <= 5:
            break
    max_hours = max(1, math.ceil(peak / step)) * step
    ticks = list(range(0, int(max_hours) + 1, step))
    end_labels = {"review_text": "", "work_text": ""}
    if drawn:
        end_labels = {"review_text": duration_text(drawn[-1]["review_hours"] * 3600),
                      "work_text": duration_text(drawn[-1]["work_hours"] * 3600)}

    findings = _findings(cur=cur, rows=rows, facts=facts, turns=turns,
                         board_cards=board_cards, days=days, day_names=day_names,
                         root=root)
    spans = [{"from_day": f["from_day"], "to_day": f["to_day"],
              "label": f.get("span_label", ""), "kind": f["kind"]}
             for f in findings if f.get("from_day")]
    for f in findings:
        f.pop("span_label", None)
    markers = release_markers(releases, days=set(day_names))

    # where an average card's time goes
    n = len(rows)
    means = {key: (sum(r["part"][key] for r in rows) / n if n else 0.0)
             for key in SEGMENTS}
    total = sum(means.values())
    breakdown = {
        "lead": (f"{duration_text(total)} from Start to merged. The agent is busy "
                 f"for {round(100 * means['execution'] / total) if total else 0}% of it."
                 if n and total else ""),
        "efficiency_pct": round(100 * means["execution"] / total) if total else 0,
        "segments": [{"key": key, "label": SEGMENT_LABELS[key],
                      "minutes": round(means[key] / 60, 1),
                      "text": duration_text(means[key])}
                     for key in SEGMENTS] if n and total else [],
    }

    # tokens per finished card
    turns = turns or {}
    kept = turns.get("kept_since") or ""
    per_session = {}
    for t in turns.get("tokens") or ():
        per_session[t["session_id"]] = per_session.get(t["session_id"], 0) + t["output_tokens"]
    token_days = []
    if kept:
        for d in day_names:
            group = by_day.get(d, [])
            if d < kept or not group:
                continue
            sessions = {sid for r in group for sid in r["sessions"]}
            tokens = sum(per_session.get(sid, 0) for sid in sessions)
            if tokens <= 0:
                continue
            k = round(tokens / len(group) / 1000)
            token_days.append({"day": d, "label": _day_label(d),
                               "tokens_k": k, "text": f"{k}k"})
    lead = ""
    if token_days:
        top = sorted(sorted(token_days, key=lambda x: x["day"]),
                     key=lambda x: -x["tokens_k"])[:2]
        top = sorted(top, key=lambda x: x["day"])
        names = " and ".join(x["label"] for x in top)
        lead = (f"Output tokens of a day's finished cards ÷ cards finished. "
                f"{names} {'was the expensive day' if len(top) == 1 else 'were the expensive days'}. "
                f"Token detail reaches back to {_day_label(kept)}.")
    elif kept:
        lead = f"No finished cards with token detail yet. It reaches back to {_day_label(kept)}."

    return {
        "available": True, "reason": "", "range": range_key, "range_days": days,
        "from": day_names[0], "to": day_names[-1], "generated_at": now,
        "scope": scope_name, "headline": headline, "headline_kind": kind,
        "sub": f"{scope_name} · last {days} days · {n} cards finished their run",
        "figures": figures,
        "chart": {"caption": CHART_CAPTION, "source": CHART_SOURCE,
                  "max_hours": max_hours, "ticks": ticks, "end_labels": end_labels,
                  "days": chart_days, "markers": markers, "spans": spans},
        "findings": findings, "breakdown": breakdown,
        "tokens": {"lead": lead, "days": token_days},
        "footnote": FOOTNOTE, "tokens_kept_since": kept,
    }
