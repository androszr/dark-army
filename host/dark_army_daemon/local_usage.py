"""The local model's ledger: what ran on it, and the figures made of that.

`~/.dark-army/local-usage.json` (`paths.LOCAL_USAGE_PATH`, 0600). One entry per
local session and per helper call, newest first, at most `MAX_ENTRIES` within
`MAX_AGE_DAYS`. Every function here is pure over a plain dict; the daemon owns
the file's reads and writes (`daemon_local.py`) and the clients draw the
daemon's words and compute nothing (`docs/local-model.md`).

Where the numbers come from, honestly: tokens, API time and wall time are the
status line's (`protocol.flatten_statusline`), so a session's speed is output
tokens over API seconds and **includes the time the model spent reading**;
time to first word is measured only by the speed test. A helper keeps no
record Dark Army can read, so a helper call is counted by number, time and
success, never by tokens.
"""

import datetime
import json
import logging
import statistics
from typing import Optional

from . import local_models
from . import paths

logger = logging.getLogger(__name__)

VERSION = 1
MAX_ENTRIES = 500
MAX_AGE_DAYS = 90
#: A change in the ledger is news (worth a file write) when a session's token
#: counts cross a multiple of this, an error lands or a session ends.
TOKEN_QUANTUM = 1000
DAY = 86400.0


def empty() -> dict:
    return {"version": VERSION, "known_models": [], "speed_test": {},
            "entries": []}


def _num(value, default=0):
    try:
        return type(default)(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def _clean(raw) -> dict:
    """A tolerant read: anything that is not the expected shape is empty."""
    if not isinstance(raw, dict):
        return empty()
    out = empty()
    models = raw.get("known_models")
    if isinstance(models, list):
        out["known_models"] = [m for m in models if isinstance(m, str)
                               and local_models.LOCAL_TAG_RE.fullmatch(m)]
    speed = raw.get("speed_test")
    if isinstance(speed, dict):
        out["speed_test"] = speed
    entries = raw.get("entries")
    if isinstance(entries, list):
        out["entries"] = [e for e in entries
                          if isinstance(e, dict) and e.get("id")]
    return out


def load(path=None) -> dict:
    """The ledger at `path` (the state folder's by default); empty when the
    file is missing, corrupt or the wrong shape."""
    try:
        with open(path or paths.LOCAL_USAGE_PATH, encoding="utf-8") as f:
            return _clean(json.load(f))
    except (OSError, ValueError):
        return empty()


def save(path, state: dict) -> bool:
    """Write the ledger 0600; False on an I/O failure (never raises)."""
    try:
        paths.atomic_write_json(path or paths.LOCAL_USAGE_PATH,
                                prune(state, _now(state)))
        return True
    except OSError:
        logger.debug("could not write the local-usage ledger", exc_info=True)
        return False


def _now(state: dict) -> float:
    seen = [_num(e.get("last_seen"), 0.0) for e in state.get("entries") or []]
    import time
    return max(seen + [time.time()]) if seen else time.time()


def prune(state: dict, now: float) -> dict:
    """`state` with the entries bounded: nothing older than `MAX_AGE_DAYS`,
    at most `MAX_ENTRIES`, newest first."""
    floor = now - MAX_AGE_DAYS * DAY
    kept = [e for e in state.get("entries") or []
            if _num(e.get("last_seen"), 0.0) >= floor]
    kept.sort(key=lambda e: _num(e.get("last_seen"), 0.0), reverse=True)
    return {**state, "entries": kept[:MAX_ENTRIES]}


def remember_models(state: dict, names) -> dict:
    """`state` remembering the last non-empty list of installed tags, so a
    choice stays listed while Ollama is down and after a restart."""
    names = [n for n in names or [] if isinstance(n, str)]
    if not names:
        return state
    return {**state, "known_models": sorted(set(names))}


def with_speed_test(state: dict, result: dict) -> dict:
    return {**state, "speed_test": dict(result)}


# --- observing live rows ------------------------------------------------------


def _quantum(n) -> int:
    return int(n) // TOKEN_QUANTUM


def observe(state: dict, rows, now: float, card_by_sid: Optional[dict] = None):
    """Fold this pass's live local rows into the ledger.
    `(state, ended_entries, changed)`.

    A row is a dict with `session_id`, `local_model`, `stop_failures` and
    `metrics` (the status line's). A session is upserted while it is listed,
    marked ended when it leaves, and `changed` is true only when a token count
    crossed a `TOKEN_QUANTUM`, an error landed, a session appeared or ended —
    so the file is not rewritten on every status line."""
    card_by_sid = card_by_sid or {}
    entries = [dict(e) for e in state.get("entries") or []]
    by_id = {e["id"]: e for e in entries}
    changed = False
    seen: set = set()
    known = set(state.get("known_models") or [])
    for row in rows or []:
        sid = str(row.get("session_id") or "")
        tag = str(row.get("local_model") or "")
        if not sid or not tag:
            continue
        seen.add(sid)
        m = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
        tin = _num(m.get("ctx_input_tokens"), 0)
        tout = _num(m.get("ctx_output_tokens"), 0)
        errors = _num(row.get("stop_failures"), 0)
        if tag not in known and local_models.LOCAL_TAG_RE.fullmatch(tag):
            known.add(tag)
            changed = True
        entry = by_id.get(sid)
        card_id = str(card_by_sid.get(sid) or "")
        if entry is None:
            kind = ("card" if card_id
                    else "mission" if row.get("mission") else "terminal")
            entry = {"id": sid, "kind": kind,
                     "helper": "", "card_id": card_id, "model": tag,
                     "first_seen": now, "last_seen": now, "ended_at": 0,
                     "input_tokens": tin, "output_tokens": tout,
                     "api_ms": _num(m.get("api_duration_ms"), 0),
                     "wall_ms": _num(m.get("duration_ms"), 0),
                     "errors": errors, "status": "live"}
            entries.insert(0, entry)
            by_id[sid] = entry
            changed = True
            continue
        if entry.get("status") != "live":
            entry["status"] = "live"
            entry["ended_at"] = 0
            changed = True
        if card_id and not entry.get("card_id"):
            entry["card_id"] = card_id
            entry["kind"] = "card"
            changed = True
        if (_quantum(tin) != _quantum(_num(entry.get("input_tokens"), 0))
                or _quantum(tout) != _quantum(_num(entry.get("output_tokens"), 0))
                or errors != _num(entry.get("errors"), 0)):
            changed = True
        entry.update({"last_seen": now, "input_tokens": tin,
                      "output_tokens": tout,
                      "api_ms": _num(m.get("api_duration_ms"), 0),
                      "wall_ms": _num(m.get("duration_ms"), 0),
                      "errors": errors})
    ended = []
    for entry in entries:
        if entry.get("kind") == "helper" or entry.get("status") != "live":
            continue
        if entry["id"] in seen:
            continue
        entry["status"] = "errors" if _num(entry.get("errors"), 0) > 0 else "ok"
        entry["ended_at"] = now
        ended.append(dict(entry))
        changed = True
    out = {**state, "entries": entries, "known_models": sorted(known)}
    return out, ended, changed


def record_helper(state: dict, helper: str, ok: bool, seconds: float,
                  model: str, now: float) -> dict:
    """One helper call, counted by number, time and success. No tokens: a
    `claude -p --no-session-persistence` call leaves no record to read."""
    entries = list(state.get("entries") or [])
    entries.insert(0, {
        "id": f"helper-{int(now * 1000)}-{len(entries)}", "kind": "helper",
        "helper": str(helper), "card_id": "", "model": str(model),
        "first_seen": now - max(0.0, seconds), "last_seen": now,
        "ended_at": now, "input_tokens": 0, "output_tokens": 0, "api_ms": 0,
        "wall_ms": int(max(0.0, seconds) * 1000), "errors": 0 if ok else 1,
        "status": "ok" if ok else "errors"})
    return {**state, "entries": entries}


# --- the figures --------------------------------------------------------------


def _speed(entry: dict) -> Optional[float]:
    api = _num(entry.get("api_ms"), 0)
    out = _num(entry.get("output_tokens"), 0)
    if api <= 0 or out <= 0:
        return None
    return out / (api / 1000.0)


def _block(entries: list) -> dict:
    sessions = [e for e in entries if e.get("kind") != "helper"]
    helpers = [e for e in entries if e.get("kind") == "helper"]
    tin = sum(_num(e.get("input_tokens"), 0) for e in sessions)
    tout = sum(_num(e.get("output_tokens"), 0) for e in sessions)
    speeds = [s for s in (_speed(e) for e in sessions) if s is not None]
    minutes = [_num(e.get("wall_ms"), 0) / 60000.0 for e in sessions
               if _num(e.get("wall_ms"), 0) > 0]
    return {
        "sessions": len(sessions),
        "card_runs": sum(1 for e in sessions if e.get("kind") == "card"),
        "terminals": sum(1 for e in sessions if e.get("kind") != "card"),
        "helper_calls": len(helpers),
        "helper_failed": sum(1 for e in helpers if e.get("status") != "ok"),
        "tokens_in": tin,
        "tokens_out": tout,
        "tok_s": round(statistics.median(speeds), 1) if speeds else None,
        "run_minutes": round(statistics.median(minutes), 1) if minutes else None,
        "finished": sum(1 for e in sessions if e.get("status") == "ok"),
        "errored": sum(1 for e in sessions if e.get("status") == "errors"),
        "saved_usd": round(local_models.saved_usd(tin, tout), 2),
    }


def figures(state: dict, cards_by_id: Optional[dict], now: float) -> dict:
    """`{"today": block, "month": block}`: sessions, card runs, terminals,
    helper calls, tokens in and out, median speed and run minutes, finished
    against errored, saved USD to the cent. `today` is the local day, `month`
    the last thirty days. Both read the entry's last-seen time."""
    start = datetime.datetime.fromtimestamp(now).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()
    month_floor = now - 30 * DAY
    entries = state.get("entries") or []
    today = [e for e in entries if _num(e.get("last_seen"), 0.0) >= start]
    month = [e for e in entries if _num(e.get("last_seen"), 0.0) >= month_floor]
    return {"today": _block(today), "month": _block(month)}


# --- the card's line ----------------------------------------------------------


def _tokens(n) -> str:
    n = int(n or 0)
    if n < 1000:
        return str(n)
    k = n / 1000.0
    return f"{round(k)}k" if k >= 10 else f"{round(k, 1):g}k"


def latest_for_card(state: dict, card_id: str) -> Optional[dict]:
    """The newest entry that ran for this card, or None."""
    card_id = str(card_id or "")
    if not card_id:
        return None
    mine = [e for e in state.get("entries") or []
            if e.get("card_id") == card_id and e.get("kind") != "helper"]
    if not mine:
        return None
    return max(mine, key=lambda e: _num(e.get("last_seen"), 0.0))


def card_line(entry: Optional[dict], card=None) -> str:
    """The one line a card shows when it ran on the local model. Quantised —
    tokens to two significant figures, speed to 5 tok/s, money to the dime —
    so a running session does not make every board frame news."""
    if not entry or entry.get("kind") == "helper":
        return ""
    model = str(entry.get("model") or "")
    if entry.get("status") == "live":
        return f"Running on this Mac \u00b7 {model} \u00b7 free"
    tin = _num(entry.get("input_tokens"), 0)
    tout = _num(entry.get("output_tokens"), 0)
    parts = ["Ran on this Mac", model, f"{_tokens(tin)} in / {_tokens(tout)} out"]
    speed = _speed(entry)
    if speed:
        parts.append(f"{max(5, int(round(speed / 5.0)) * 5)} tok/s")
    saved = round(local_models.saved_usd(tin, tout) * 10) / 10.0
    if saved > 0:
        parts.append(f"about ${saved:.2f} saved")
    return " \u00b7 ".join(parts)
