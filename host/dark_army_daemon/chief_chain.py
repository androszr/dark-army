"""The Chief Agent's chain: the cards his hand-offs started and the last
that finished, composed from the diary (`event_log`) for `mission.chief_chain`
(`docs/chief-agent.md`, *Surfaces*).

Pure and stdlib only. A card is in the chain when the Chief Agent started it
himself (`chief_card_started`) or a Lead started it on his hand-off
(`handoff_action` start, ok, and not logged `handoff: false` — an older line
without the key counts as a hand-off). A card finished in the last hour
(`card_done`) is *landed*. Only the card id, its title, the finisher's
nickname, the tab id and a time leave here: never a session id, a person's
word or any other detail.
"""
from __future__ import annotations

import math

#: A finished card shows for this long.
LANDED_WINDOW_SECONDS = 3600
#: How many chain cards ride the wire, newest first.
MAX_CARDS = 24
#: How many landed cards ride the wire.
MAX_LANDED = 3
#: The hand-off actions that start a card.
START_ACTIONS = ("start", "start_new_tab")


def _ts(entry) -> float | None:
    try:
        value = float(entry.get("ts"))
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def compose(entries, tabs, now) -> dict:
    """`{"cards": [...], "landed": [...]}` from `entries` (newest first) and
    `tabs` (`[(tab id, session id)]`, `"main"` for the main tab)."""
    tab_of = {sid: tab for tab, sid in tabs if sid}
    cards: dict = {}
    dones: list = []
    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        kind = entry.get("kind")
        at = _ts(entry)
        card_id = str(entry.get("card_id") or "")
        if at is None or not card_id:
            continue
        if kind == "card_done":
            dones.append((card_id, at, entry))
            continue
        detail = entry.get("detail")
        if kind == "chief_card_started":
            by, tab = "chief", ""
        elif kind == "handoff_action":
            if not isinstance(detail, dict):
                continue
            if (detail.get("action") not in START_ACTIONS
                    or detail.get("ok") is not True
                    or detail.get("handoff", True) is False):
                continue
            by = "lead"
            tab = tab_of.get(str(entry.get("session_id") or ""), "")
        else:
            continue
        held = cards.get(card_id)
        if held is None or at > held["at"]:
            cards[card_id] = {"card_id": card_id, "by": by, "tab": tab, "at": at}
    chain = sorted(cards.values(), key=lambda c: c["at"], reverse=True)[:MAX_CARDS]
    cutoff = now - LANDED_WINDOW_SECONDS
    landed: list = []
    seen: set = set()
    for card_id, at, entry in sorted(dones, key=lambda d: d[1], reverse=True):
        if card_id not in cards or card_id in seen or at <= cutoff:
            continue
        seen.add(card_id)
        landed.append({"card_id": card_id,
                       "title": str(entry.get("title") or "")[:200],
                       "nickname": str(entry.get("nickname") or "")[:40],
                       "at": at})
        if len(landed) >= MAX_LANDED:
            break
    return {"cards": chain, "landed": landed}
