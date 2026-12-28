"""The lasting numbers of `/waiting`, the pure half: the month's count and
which open question holds which number (`docs/chief-agent.md`, *Typing
/waiting*).

One record: `{"v": 1, "month": "2026-12", "last": 47, "skip": [],
"open": {"<item id>": 47}}`. A number is not used twice in its month,
whatever became of its question; a new month counts from 1 and skips every
number then still open. Ids and numbers only, never a question.
"""

from __future__ import annotations

import re
from datetime import datetime

#: The largest number a code can carry.
MAX_NUMBER = 9999
_MONTH_RE = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


def _number(value) -> int:
    """`value` as a number a code can carry, else 0."""
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value if 1 <= value <= MAX_NUMBER else 0


def clean(raw) -> dict:
    """The record from what was read: every key defaulted, a bad value or a
    number held twice dropped. A damaged file is an empty record."""
    raw = raw if isinstance(raw, dict) else {}
    month = raw.get("month")
    skip = raw.get("skip")
    held = raw.get("open")
    held = held if isinstance(held, dict) else {}
    holder: dict = {}
    for ident, number in held.items():
        if _number(number):
            holder.setdefault(number, str(ident))
    return {
        "v": 1,
        "month": month if isinstance(month, str)
        and _MONTH_RE.fullmatch(month) else "",
        "last": _number(raw.get("last")),
        "skip": [n for n in skip if _number(n)]
        if isinstance(skip, list) else [],
        "open": {ident: number for number, ident in holder.items()},
    }


def month_of(now: float) -> str:
    """This Mac's local calendar month."""
    return datetime.fromtimestamp(now).strftime("%Y-%m")


def turn(rec: dict, month: str) -> None:
    """Start a later month's count. An earlier month (the clock or the time
    zone stepping back) changes nothing."""
    if month > rec["month"]:
        rec["month"] = month
        rec["last"] = 0
        rec["skip"] = sorted(rec["open"].values())


def give(rec: dict, ids, month: str) -> dict:
    """`{id: number}` for `ids`, each one without a number taking the next
    free one."""
    turn(rec, month)
    out = {}
    for ident in ids:
        ident = str(ident)
        if ident not in rec["open"]:
            taken = set(rec["skip"]) | set(rec["open"].values())
            number = rec["last"] + 1
            while number in taken or number > MAX_NUMBER:
                number = 1 if number >= MAX_NUMBER else number + 1
            rec["open"][ident] = rec["last"] = number
        out[ident] = rec["open"][ident]
    return out


def drop(rec: dict, ident: str, month: str) -> None:
    """Forget one question's number; the count never goes back."""
    turn(rec, month)
    rec["open"].pop(str(ident), None)


def keep(rec: dict, ids, month: str) -> None:
    """Forget every number but those of `ids`."""
    turn(rec, month)
    wanted = {str(i) for i in ids}
    rec["open"] = {k: v for k, v in rec["open"].items() if k in wanted}
