"""How far along a running card probably is — judged against earlier, similar work.

Pure: no SQLite, no daemon import, no clock. The daemon hands in the pool of
finished cards (each with the working seconds its run took, off the same
ledger `run_figures` reads) and one running card's working seconds so far,
and this module returns the `run_estimate` object both clients draw as a
ring. There is no separate benchmark store: **every card that reaches Done
joins the pool on the next frame**, so the benchmark grows as the work does.

Similarity is a weight, not a filter. A finished card counts more when it
shares the running card's project, area and kind, ran with a crew of
about the same size, and had a plan of about the same length. The
`NEIGHBOURS` heaviest are kept, and the weighted median and 90th
percentile of their working time are the expectation. Fewer than
`MIN_BASIS` usable neighbours means no estimate at all: a ring drawn from
one earlier run would be a guess presented as a measurement.

The fill is honest about being an estimate. Up to the median it fills
linearly to `AT_MEDIAN`; from the median to the 90th percentile it creeps
towards `CEILING`; past that it stops and the object says `over`. It
never reads 100% while the run is still going — only Done says done.
"""
from __future__ import annotations

import math
from typing import Iterable, Optional

# Neighbours kept after weighting, and the fewest that make an estimate.
NEIGHBOURS = 12
MIN_BASIS = 3

# A finished run shorter than this is not evidence of how long work takes —
# a card closed by hand moments after it started, or a run that died at once.
MIN_SAMPLE_SECONDS = 120

# The fill at the median, and the most it will ever show while running.
AT_MEDIAN = 0.8
CEILING = 0.95

# Published granularity: the fill moves in whole percent and the
# expectation in minutes, so the object changes no more often than the
# working-minute figure beside it already does.
_MINUTE = 60

# Similarity weights, multiplied. Same project and same area are the
# strongest signals; a different kind of work (a scout beside a build) is
# kept but faint.
W_PROJECT = 2.0
W_AREA = 2.5
W_KIND_MISMATCH = 0.25
W_CREW_STEP = 0.8      # per helper of difference in the crew list
W_PLAN_SCALE = 1.0     # strength of the plan-length closeness term


def _text(value) -> str:
    return str(value or "").strip()


def crew_size(workflow) -> int:
    """How many helpers the card's crew list names (one per line)."""
    return len([line for line in _text(workflow).splitlines() if line.strip()])


def features(card: dict, plan_bytes: Optional[int]) -> dict:
    """The facts similarity is measured on, from a card row."""
    kind = _text(card.get("kind")) or "build"
    return {
        "root": _text(card.get("root")),
        "area": _text(card.get("area")),
        "kind": kind,
        "crew": crew_size(card.get("workflow")),
        "plan": plan_bytes if isinstance(plan_bytes, int) and plan_bytes > 0 else None,
    }


def similarity(a: dict, b: dict) -> float:
    """How much finished card `b` says about running card `a`, > 0."""
    w = 1.0
    if a["root"] and a["root"] == b["root"]:
        w *= W_PROJECT
    if a["area"] and a["area"] == b["area"]:
        w *= W_AREA
    if a["kind"] != b["kind"]:
        w *= W_KIND_MISMATCH
    w *= W_CREW_STEP ** abs(a["crew"] - b["crew"])
    if a["plan"] and b["plan"]:
        # 1.0 for the same length, 0.5 at twice or half, 0.25 at four times.
        w *= 2.0 ** (-W_PLAN_SCALE * abs(math.log2(a["plan"] / b["plan"])))
    else:
        w *= 0.7
    return w


def _weighted_quantile(pairs: list, q: float) -> float:
    """Nearest-rank weighted quantile over `(value, weight)` pairs."""
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    target = q * total
    run = 0.0
    for value, weight in pairs:
        run += weight
        if run >= target - 1e-9:
            return value
    return pairs[-1][0]


def fill(active: float, p50: float, p90: float) -> float:
    """The ring's fill, 0..CEILING, from working seconds and the expectation."""
    if p50 <= 0:
        return 0.0
    if active <= p50:
        return AT_MEDIAN * max(0.0, active) / p50
    span = max(p90 - p50, p50 * 0.25)
    return min(CEILING, AT_MEDIAN + (CEILING - AT_MEDIAN) * (active - p50) / span)


def estimate(card: dict, plan_bytes: Optional[int], active_seconds,
             pool: Iterable[tuple]) -> Optional[dict]:
    """The `run_estimate` object for one running card, or None.

    `pool` is `(card_row, plan_bytes, seconds)` per finished card; the
    running card itself is skipped if it appears. None where the card has
    no working time yet or fewer than `MIN_BASIS` usable neighbours.
    """
    try:
        active = max(0.0, float(active_seconds))
    except (TypeError, ValueError):
        return None
    me = features(card, plan_bytes)
    my_id = _text(card.get("id"))
    scored = []
    for row, other_plan, seconds in pool:
        if _text(row.get("id")) == my_id:
            continue
        try:
            secs = float(seconds)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(secs) or secs < MIN_SAMPLE_SECONDS:
            continue
        other = features(row, other_plan)
        scored.append((similarity(me, other), secs, other))
    if len(scored) < MIN_BASIS:
        return None
    scored.sort(key=lambda t: -t[0])
    kept = scored[:NEIGHBOURS]
    pairs = [(secs, w) for w, secs, _ in kept]
    p50 = _weighted_quantile(pairs, 0.5)
    p90 = max(p50, _weighted_quantile(pairs, 0.9))
    close = sum(1 for _, _, o in kept
                if o["root"] == me["root"] and o["area"] == me["area"]
                and o["kind"] == me["kind"])
    progress = fill(active, p50, p90)
    expected = int(round(p50 / _MINUTE)) * _MINUTE
    remaining = max(0, int(math.ceil(max(0.0, p50 - active) / _MINUTE)) * _MINUTE)
    return {
        "progress": int(progress * 100) / 100.0,
        "expected_seconds": max(_MINUTE, expected),
        "remaining_seconds": remaining,
        "over": active > p90,
        "basis": len(kept),
        "similar": close,
    }


# -- Review & merge --------------------------------------------------------

#: The most finished Review & merge runs kept for the estimate.
REVIEW_HISTORY = 30


def review_estimate(active_seconds, history: Iterable[dict],
                    root: str = "") -> Optional[dict]:
    """The `review_merge_estimate` object for a running Review & merge, or
    None — the same shape and the same honest fill as `estimate`.

    `history` is `{"root", "seconds"}` per finished Review & merge run
    (newest last). The project's own runs count double; fewer than
    `MIN_BASIS` usable runs means no estimate at all."""
    try:
        active = max(0.0, float(active_seconds))
    except (TypeError, ValueError):
        return None
    pairs = []
    close = 0
    for row in list(history or [])[-REVIEW_HISTORY:]:
        if not isinstance(row, dict):
            continue
        try:
            secs = float(row.get("seconds"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(secs) or secs < 60:
            continue
        same = bool(root) and _text(row.get("root")) == root
        close += 1 if same else 0
        pairs.append((secs, W_PROJECT if same else 1.0))
    if len(pairs) < MIN_BASIS:
        return None
    p50 = _weighted_quantile(pairs, 0.5)
    p90 = max(p50, _weighted_quantile(pairs, 0.9))
    progress = fill(active, p50, p90)
    expected = int(round(p50 / _MINUTE)) * _MINUTE
    remaining = max(0, int(math.ceil(max(0.0, p50 - active) / _MINUTE)) * _MINUTE)
    return {
        "progress": int(progress * 100) / 100.0,
        "expected_seconds": max(_MINUTE, expected),
        "remaining_seconds": remaining,
        "over": active > p90,
        "basis": len(pairs),
        "similar": close,
    }
