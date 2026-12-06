"""Today's spend for the dashboard: the `spend` section of `/api/state`.

`fleet_figures` sums the status-line cost of the *live* rows over each
session's whole life, so it misses every session without a status line and
drops when one ends — it is the live fleet's figure, not the day's. This is
the day's: `HistoryStore.daily_report` prices every recorded turn of the
local day at API prices (`pricing.py`), Codex excluded as it is there.

Composed on the snapshot executor (`BobDaemon._spend_refresh`), never on the
loop — the report is a `history.db` scan — and memoised for
`SPEND_MEMO_SECONDS`. Before the store is open the section is
`{"available": False}`. Loopback-only (`api_server._LOOPBACK_ONLY_SECTIONS`):
the phone's Live Activity and its `fleet_figures` are untouched.
"""

from __future__ import annotations

import datetime as _dt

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
            count: int = SPEND_DAYS) -> dict:
    """The section from `daily_report` rows. A day with no row is `0.0`
    (nothing was spent); today's `today_usd` is `None` only when today has
    turns but none of them could be priced."""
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
    }
