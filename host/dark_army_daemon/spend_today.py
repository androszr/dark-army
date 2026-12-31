"""Today's spend for the dashboard: the `spend` section of `/api/state`.

`fleet_figures` sums the status-line cost of the *live* rows over each
session's whole life, so it misses every session without a status line and
drops when one ends — it is the live fleet's figure, not the day's. This is
the day's: `HistoryStore.daily_report` prices every recorded turn of the
local day at API prices (`pricing.py`), Codex excluded as it is there.

Composed on the snapshot executor (`BobDaemon._spend_refresh`), never on the
loop — the report is a `history.db` scan — and memoised for
`SPEND_MEMO_SECONDS`. Before the store is open the section is
the last figure it composed for today (`spend-last.json`) or
`{"available": False}`. It rides every picture, the phone's included, so the
phone's Spend today is the Mac's number; the costs page
(`daemon_costs.py`) says where it went.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging

from .paths import atomic_write_json

logger = logging.getLogger("dark-army")

#: How long one composed section is reused before the store is asked again.
SPEND_MEMO_SECONDS = 60.0

#: How many local days the sparkline carries, today last.
SPEND_DAYS = 5


def unavailable() -> dict:
    """The section before the history store is ready."""
    return {"available": False}


def last_days(today: _dt.date, count: int = SPEND_DAYS) -> list[str]:
    """`count` local calendar days ending at `today`, oldest first, as
    `YYYY-MM-DD` (`history.local_day`'s spelling). Date arithmetic, never
    `now - n * 86400`, which lands on the wrong day across a DST change."""
    return [(today - _dt.timedelta(days=n)).isoformat()
            for n in range(count - 1, -1, -1)]


def compose(daily: list[dict], today: _dt.date,
            count: int = SPEND_DAYS, counting: bool = False) -> dict:
    """The section from `daily_report` rows. A day with no row is `0.0`
    (nothing was spent); today's `today_usd` is `None` only when today has
    turns but none of them could be priced. `counting` says today's records
    are still being read."""
    by_day = {str(r.get("day") or ""): r for r in daily if isinstance(r, dict)}
    days = []
    for day in last_days(today, count):
        row = by_day.get(day) or {}
        days.append({"day": day,
                     "cost_usd": round(float(row.get("cost_usd") or 0.0), 2)})
    row = by_day.get(today.isoformat()) or {}
    turns = int(row.get("turns") or 0)
    unpriced = int(row.get("unpriced_turns") or 0)
    today_usd = None if turns and unpriced >= turns else days[-1]["cost_usd"]
    return {
        "available": True,
        "today_usd": today_usd,
        "today_turns": turns,
        "days": days,
        "priced": "api",
        "counting": bool(counting),
    }


# --- the last figure, kept across a restart -----------------------------------

_KEPT = ("today_usd", "today_turns", "days", "priced")


def remember(path, section: dict, last: dict | None = None) -> dict | None:
    """Write the composed section's figures to `path` (0600), only when they
    differ from `last`. Returns what is now written. A cache: a write that
    fails is logged and the next composition tries again."""
    days = section.get("days") if section.get("available") else None
    if not days:
        return last
    data = {"day": days[-1].get("day"), **{k: section.get(k) for k in _KEPT}}
    if data == last:
        return last
    try:
        atomic_write_json(path, data)
    except OSError:
        logger.debug("could not remember today's spend", exc_info=True)
        return last
    return data


def remembered(path) -> dict | None:
    """What `remember` wrote, or None for a missing or broken file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("days"), list):
        return None
    return data


def for_today(kept: dict | None, today: _dt.date) -> dict:
    """The section a remembered figure makes while nothing is composed yet;
    one from another day is no figure at all."""
    if not kept or kept.get("day") != today.isoformat():
        return unavailable()
    return {"available": True, "counting": True,
            **{k: kept.get(k) for k in _KEPT}}
