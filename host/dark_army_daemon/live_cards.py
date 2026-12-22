"""The board's **Live** group: cards whose merge reached the remote.

The last stage of a card's road (docs/deploy.md, *Live*). Deploy lists what is
merged to main but not yet pushed; once a merged Done card's merge commit is
no longer in its project's unpushed reading, the card is deployed and lands
here with the moment Dark Army first saw it so. It is shown for
`LIVE_SECONDS` (7 days) and then drops out on its own; **Clear** retires every
card shown at once, or one project's (each record keeps the card's folder,
`root`, for that). A retired card is never shown again and stays off Done's
rows; nothing is deleted from the board — it is in the archive like any old
Done card.

Pure functions over a plain dict, saved to `paths.LIVE_CARDS_PATH`. The shape
is forward-compatible: unknown keys are ignored on read, a damaged file reads
as empty.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Iterable, Optional

logger = logging.getLogger("dark-army.live")

#: How long a deployed card stays in the Live group.
LIVE_SECONDS = 7 * 24 * 3600
#: How long a record is kept at all. Longer than any card can still be a
#: candidate (`CANDIDATE_SECONDS`), so a pruned card is never re-added.
KEEP_SECONDS = 60 * 24 * 3600
#: Only cards finished within this window are judged at all: an old archive
#: card merged months ago is not news, and must not flood the group.
CANDIDATE_SECONDS = LIVE_SECONDS
#: The most records kept, newest first.
MAX_RECORDS = 500
#: The most cards the group publishes.
MAX_SHOWN = 100
MAX_TITLE_CHARS = 200

CLEARED_NOTE = "Cleared {n} from Live."
NOTHING_TO_CLEAR = "Nothing in Live to clear."
CLEARED_PROJECT_NOTE = "Hid {n} from Live for {project}. No card was deleted."


def empty() -> dict:
    return {"cards": {}}


def parse(raw) -> dict:
    """A tolerant read of the saved shape."""
    out = empty()
    cards = raw.get("cards") if isinstance(raw, dict) else None
    if not isinstance(cards, dict):
        return out
    for cid, rec in cards.items():
        if not isinstance(cid, str) or not cid or not isinstance(rec, dict):
            continue
        try:
            at = float(rec.get("at") or 0.0)
        except (TypeError, ValueError):
            continue
        if at <= 0:
            continue
        out["cards"][cid] = {
            "at": at,
            "title": str(rec.get("title") or "")[:MAX_TITLE_CHARS],
            "project": str(rec.get("project") or ""),
            "root": str(rec.get("root") or ""),
            "cleared": bool(rec.get("cleared")),
        }
    return out


def load(path) -> dict:
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return empty()
    except (OSError, ValueError, UnicodeDecodeError):
        logger.warning("live cards unreadable; read as empty", exc_info=True)
        return empty()


def prune(state: dict, now: float) -> dict:
    """Drop records older than `KEEP_SECONDS`, keep at most `MAX_RECORDS`."""
    cards = state.get("cards") or {}
    kept = sorted(((cid, rec) for cid, rec in cards.items()
                   if now - rec["at"] < KEEP_SECONDS),
                  key=lambda item: item[1]["at"], reverse=True)
    return {"cards": dict(kept[:MAX_RECORDS])}


def mark(state: dict, cards: Iterable[dict], now: float) -> tuple:
    """Record each card not yet recorded as deployed `now`. `(state,
    changed)`; a card already recorded (shown, expired or cleared) keeps its
    first moment."""
    have = dict(state.get("cards") or {})
    changed = False
    for card in cards:
        cid = str((card or {}).get("id") or "")
        if not cid or cid in have:
            continue
        have[cid] = {"at": float(now),
                     "title": str(card.get("title") or "")[:MAX_TITLE_CHARS],
                     "project": str(card.get("project") or ""),
                     "root": str(card.get("root") or ""),
                     "cleared": False}
        changed = True
    return {"cards": have}, changed


def shown(state: dict, now: float) -> list:
    """The cards the group draws, newest first: recorded, not cleared and
    deployed within `LIVE_SECONDS`."""
    rows = [(cid, rec) for cid, rec in (state.get("cards") or {}).items()
            if not rec.get("cleared") and now - rec["at"] < LIVE_SECONDS]
    rows.sort(key=lambda item: item[1]["at"], reverse=True)
    return [{"id": cid, "title": rec["title"], "project": rec["project"],
             "deployed_at": rec["at"]} for cid, rec in rows[:MAX_SHOWN]]


def clear(state: dict, now: float, only=None) -> tuple:
    """Retire every card the group shows, or those of them in `only`.
    `(state, how_many)`."""
    ids = {row["id"] for row in shown(state, now)}
    if only is not None:
        ids &= set(only)
    cards = {}
    for cid, rec in (state.get("cards") or {}).items():
        cards[cid] = dict(rec, cleared=True) if cid in ids else rec
    return {"cards": cards}, len(ids)


def section(state: Optional[dict], now: float,
            board_ids: Iterable[str] = (), done_recorded: int = 0,
            scopes: Optional[list] = None) -> dict:
    """The snapshot's `board.live`: the cards shown; `off_done` — the
    snapshot's own cards that are recorded at all (shown or retired), which
    the clients leave off Done's rows, bounded by the snapshot's cards; and
    `done_recorded` — how many cards in the whole Done column are recorded,
    which the Done heading and the dashboard take off Done's count. `scopes`
    — per enrolled project, `{root, project, count}` of the cards shown."""
    state = state or empty()
    recorded = state.get("cards") or {}
    off = sorted({str(i) for i in board_ids if str(i) in recorded})
    return {"available": True, "days": LIVE_SECONDS // 86400,
            "cards": shown(state, now), "off_done": off,
            "done_recorded": max(0, int(done_recorded or 0)),
            "scopes": list(scopes or [])}


def deployed_candidates(candidates: Iterable[dict], unpushed_ids,
                        read_at: float) -> list:
    """Of a project's recent merged Done cards, the ones a reading taken at
    `read_at` proves are on the remote: not in its unpushed list, and last
    written before the reading began (a merge recorded after the git read
    could be missing from it for that reason alone)."""
    unpushed = {str(i) for i in unpushed_ids or ()}
    out = []
    for card in candidates or ():
        cid = str((card or {}).get("id") or "")
        if not cid or cid in unpushed:
            continue
        try:
            updated = float(card.get("updated_at") or 0.0)
        except (TypeError, ValueError):
            continue
        if updated <= 0 or updated >= read_at:
            continue
        out.append(card)
    return out


def now() -> float:
    return time.time()
