"""Where the money went: the roles, the steps, the tree and its sums.

Pure: no I/O, no clock of its own. `daemon_costs.CostsMixin` hands in the
priced rows of `history.cost_rows`, the noted standing roles and the board's
facts about the sessions; `facts` gives every slice a role, a card, a step and
a helper, and `compose` cuts them into the tree both apps draw. Amounts are
apportioned in cents, so the parts equal the total exactly at every level.

Units: dollars at list price (`pricing.py`); time in epoch seconds; a range
starts at the local midnight (`today`, `7d`) or 24 hours back (`24h`).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import math
import os
import tempfile
from typing import Optional

from . import chief, delivery, mission, pricing, scout_agent, worktrees

RANGES = ("today", "24h", "7d")

#: The settled order of the roles, and their words.
ROLES = ("build", "checks", "merge_review", "lead", "chief", "delivery",
         "no_card", "rest")
ROLE_NAMES = {
    "build": "Building cards", "checks": "Card checks",
    "merge_review": "Merge reviews", "lead": "Lead Agents",
    "chief": "Chief Agent", "delivery": "Delivery Agent",
    "no_card": "Work on no card", "rest": "Everything else",
}
STEPS = ("planning", "building", "repairs", "verify", "audit", "integration",
         "security", "review", "coordinating", "other")
STEP_NAMES = {
    "planning": "Planning", "building": "Building", "repairs": "Repairs",
    "verify": "Verification", "audit": "Audit",
    "integration": "Integration review", "security": "Security review",
    "review": "Review", "coordinating": "Coordinating", "other": "Other",
}

#: A helper whose kind is a check: its step, and its money goes to `checks`.
_CHECK_KINDS = (("-verifier", "verify"), ("-bug-auditor", "audit"),
                ("-integration-reviewer", "integration"),
                ("-security-reviewer", "security"))

#: A noted standing role and the role its money is listed under.
_NOTED_ROLE = {"lead": "lead", "chief": "chief", "delivery": "delivery",
               "scout": "rest"}

MAX_ITEMS = 40
MAX_HELPERS = 12
UNTITLED = "Untitled session"
#: What a session outside every enrolled project is called, whatever its title.
OUTSIDE = "A terminal outside your projects"
#: A title on the wire, at most.
TITLE_MAX = 120


def _cut(title: str) -> str:
    text = " ".join(str(title).split())
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1] + "\u2026"


def _opaque(kind: str, ident: str, salt: bytes) -> str:
    """One item's key: the same between reads of one daemon run, and not to be
    turned back into a session id."""
    return hashlib.blake2s(f"{kind}\0{ident}".encode("utf-8", "replace"),
                           key=salt[:32], digest_size=8).hexdigest()


def range_start(range_key: str, now: float) -> float:
    """Where `range_key` begins, in epoch seconds. Calendar arithmetic, never
    `now - n * 86400`, for the local days: a clock change moves midnight."""
    if range_key == "24h":
        return now - 86400
    today = _dt.date.fromtimestamp(now)
    if range_key == "7d":
        today -= _dt.timedelta(days=6)
    return _dt.datetime.combine(today, _dt.time()).timestamp()


def card_folder_short(cwd: str) -> str:
    """The card short id of a working folder inside a card folder, else ``""``."""
    marker = os.sep + worktrees.WORKTREES_DIR + os.sep + worktrees.FOLDER_PREFIX
    at = str(cwd or "").find(marker)
    if at < 0:
        return ""
    return str(cwd)[at + len(marker):].split(os.sep)[0].split(".")[0]


def _title_role(title: str) -> str:
    """The standing role a stored title names, for sessions older than the
    note; ``""`` where it names none."""
    title = str(title or "").strip()
    if not title:
        return ""

    def names(module, *extra) -> bool:
        exact = {module.NAME, *extra, *getattr(module, "LEGACY_NAMES", ())}
        exact.add(getattr(module, "READY_NAME", module.NAME))
        prefix = getattr(module, "TITLE_PREFIX", "")
        return title in exact or bool(prefix) and title.startswith(prefix)

    if names(mission, mission.LEGACY_NAME) \
            or title.startswith(mission.LEAD_TITLE_PREFIX):
        return "lead"
    if names(delivery):
        return "delivery"
    if names(scout_agent):
        return "rest"
    if names(chief, chief.DISPLAY_NAME, chief.TAB_NAME):
        return "chief"
    return ""


def _temporary(cwd: str) -> bool:
    text = str(cwd or "")
    roots = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders",
             tempfile.gettempdir().rstrip("/"))
    return any(text == r or text.startswith(r + "/") for r in roots)


def _check_step(helper: str) -> str:
    for suffix, step in _CHECK_KINDS:
        if helper.endswith(suffix):
            return step
    return ""


def role_of(*, noted: str = "", title: str = "", phase: str = "",
            cwd: str = "", project: str = "", helper: str = "") -> str:
    """The role one slice's money is listed under; the first rule that
    matches wins. `phase` is the card run's (`implementation`, `refinement`,
    or ``""`` where the session ran no card)."""
    if noted in _NOTED_ROLE:
        return _NOTED_ROLE[noted]
    named = _title_role(title)
    if named:
        return named
    if phase == "implementation":
        return "checks" if _check_step(helper) else "build"
    if phase == "refinement":
        return "build"
    if card_folder_short(cwd):
        return "merge_review"
    if not project or not cwd or _temporary(cwd):
        return "rest"
    return "no_card"


def _reported_cards(board: dict) -> dict:
    """`{session_id: {card_id: ts}}`: when each session first reported a step
    on each card, folded once so no session walks every report again."""
    out: dict = {}
    for card_id, rows in (board.get("steps") or {}).items():
        for row in rows:
            ts = float(row.get("ts") or 0.0)
            first = out.setdefault(str(row.get("session_id") or ""), {})
            first[card_id] = min(ts, first.get(card_id, ts))
    return out


def _bindings(session_id: str, board: dict, reported: dict) -> list:
    """`(card_id, phase, bound_at)` for each card the session worked, oldest
    first: its run rows, plus a later card it only reported a step on (a batch
    session keeps one run row and moves on)."""
    out = [(str(r.get("card_id") or ""), str(r.get("phase") or ""),
            float(r.get("bound_at") or 0.0))
           for r in (board.get("sessions") or {}).get(session_id) or ()
           if r.get("card_id")]
    seen = {c for c, _p, _t in out}
    out += [(card_id, "implementation", ts)
            for card_id, ts in (reported.get(session_id) or {}).items()
            if card_id not in seen]
    return sorted(out, key=lambda b: b[2])


def _binding_at(bindings: list, slot: float):
    """The latest bind before the slice; the first one for anything earlier."""
    if not bindings:
        return "", ""
    chosen = bindings[0]
    for binding in bindings:
        if binding[2] < slot + 600:
            chosen = binding
    return chosen[0], chosen[1]


def _repairs_from(card_id: str, session_id: str, board: dict) -> Optional[float]:
    """The ten-minute slot from which the building session's own replies count
    as repairs: its card's first `block` verdict or `repair` report."""
    times = [float(r.get("ts") or 0.0)
             for r in (board.get("steps") or {}).get(card_id) or ()
             if (r.get("verdict") == "block" or r.get("step") == "repair")
             and r.get("session_id") in ("", session_id)]
    return math.floor(min(times) / 600) * 600 if times else None


def _step_of(role: str, phase: str, helper: str, slot: float, card_id: str,
             session_id: str, board: dict) -> str:
    if role in ("lead", "chief", "delivery"):
        return "coordinating"
    if role == "merge_review":
        return "review"
    if role in ("no_card", "rest"):
        return "other"
    if phase == "refinement" or helper.endswith("-planner"):
        return "planning"
    check = _check_step(helper)
    if check:
        return check
    if helper and not helper.endswith("-implementer"):
        return "other"
    since = _repairs_from(card_id, session_id, board)
    return "repairs" if since is not None and slot >= since else "building"


def facts(rows: list, *, noted: dict, board: dict, live_titles: dict,
          enrolled: set) -> dict:
    """Price each grouped row (`history.cost_rows`) and give it a role, a
    card, a step and a helper. `rows` in the answer are the public slices;
    the titles beside them are what `compose` names items with. `enrolled` is
    the folders inside an enrolled project; a title from any other folder is
    read for the role and then dropped."""
    board = board or {}
    by_short = board.get("cards_by_short") or {}
    slices, titles, split_unknown = [], {}, 0
    bindings: dict = {}
    reported = _reported_cards(board)
    for row in rows:
        session_id = str(row.get("session_id") or "")
        slot = float(row.get("slot") or 0)
        attr = str(row.get("attr_agent") or "")
        agent_id = str(row.get("agent_id") or "")
        helper = attr or ("helper" if agent_id else "")
        title = (str(live_titles.get(session_id) or "").strip()
                 or str(row.get("title") or "").strip())
        cwd = str(row.get("cwd") or "")
        if session_id not in bindings:
            bindings[session_id] = _bindings(session_id, board, reported)
        card_id, phase = _binding_at(bindings[session_id], slot)
        role = role_of(noted=noted.get(session_id, ""), title=title,
                       phase=phase, cwd=cwd,
                       project=str(row.get("project") or ""), helper=helper)
        if role == "merge_review":
            card_id = str(by_short.get(card_folder_short(cwd)) or "")
        elif role not in ("build", "checks"):
            card_id = ""
        step = _step_of(role, phase, helper, slot, card_id, session_id, board)
        turns = int(row.get("turns") or 0)
        split_unknown += int(row.get("split_unknown") or 0)
        titles[session_id] = title if cwd in enrolled else OUTSIDE
        slices.append({
            "slot": int(slot), "session_id": session_id, "role": role,
            "card_id": card_id, "step": step, "helper": helper,
            "helper_id": agent_id, "usd": pricing.turn_cost(row),
            "turns": turns})
    return {"rows": slices, "session_titles": titles,
            "card_titles": dict(board.get("titles") or {}),
            "split_unknown_turns": split_unknown}


def apportion(values: list, total_cents: int) -> list:
    """`total_cents` shared over `values` (dollars): each rounded down to a
    cent, the leftover cents going to the largest remainders."""
    if not values:
        return []
    raw = [v * 100 for v in values]
    cents = [int(math.floor(v + 1e-6)) for v in raw]
    left = total_cents - sum(cents)
    order = sorted(range(len(raw)), key=lambda i: raw[i] - cents[i], reverse=True)
    step = 1 if left > 0 else -1
    for n in range(abs(left)):
        cents[order[n % len(order)]] += step
    return cents


def _sum(rows: list) -> float:
    return math.fsum(r["usd"] or 0.0 for r in rows)


def _group(rows: list, key) -> dict:
    out: dict = {}
    for row in rows:
        out.setdefault(key(row), []).append(row)
    return out


def _item_key(row: dict) -> tuple:
    if row["card_id"]:
        return ("card", row["card_id"])
    return ("session", row["session_id"])


def _steps(rows: list, cents: int) -> list:
    groups = _group(rows, lambda r: r["step"])
    keys = [k for k in STEPS if k in groups]
    shares = apportion([_sum(groups[k]) for k in keys], cents)
    return [{"key": k, "name": STEP_NAMES[k], "usd": c / 100}
            for k, c in zip(keys, shares)]


def _helpers(rows: list, cents: int) -> list:
    """The agent itself first (name ``""``), then each helper kind dearest
    first; past `MAX_HELPERS` the rest folds into one row."""
    out = []
    for name, group in _group(rows, lambda r: r["helper"]).items():
        each = _group(group, lambda r: r["helper_id"] or r["session_id"])
        out.append({"name": name, "count": len(each), "usd": _sum(group),
                    "dearest_usd": max(_sum(v) for v in each.values())})
    out.sort(key=lambda h: (h["name"] != "", -h["usd"], h["name"]))
    if len(out) > MAX_HELPERS:
        rest = out[MAX_HELPERS:]
        out = out[:MAX_HELPERS] + [{
            "name": f"{len(rest)} more", "count": sum(h["count"] for h in rest),
            "usd": math.fsum(h["usd"] for h in rest),
            "dearest_usd": max(h["dearest_usd"] for h in rest)}]
    shares = apportion([h["usd"] for h in out], cents)
    for helper, share in zip(out, shares):
        helper["usd"] = share / 100
        helper["dearest_usd"] = round(helper["dearest_usd"], 2)
    return out


def _items(rows: list, cents: int, facts_: dict, salt: bytes) -> list:
    groups = sorted(_group(rows, _item_key).items(),
                    key=lambda kv: (-_sum(kv[1]), kv[0]))
    kept, rest = groups[:MAX_ITEMS], groups[MAX_ITEMS:]
    values = [_sum(g) for _k, g in kept]
    if rest:
        values.append(math.fsum(_sum(g) for _k, g in rest))
    shares = apportion(values, cents)
    out = []
    for ((kind, key), group), share in zip(kept, shares):
        if kind == "card":
            card_id, title = key, facts_["card_titles"].get(key) or "A card"
        else:
            card_id, title = "", facts_["session_titles"].get(key) or UNTITLED
        out.append({"kind": kind, "key": _opaque(kind, key, salt),
                    "card_id": card_id, "title": _cut(title),
                    "usd": share / 100,
                    "turns": sum(r["turns"] for r in group),
                    "steps": _steps(group, share),
                    "helpers": _helpers(group, share)})
    if rest:
        out.append({"kind": "more", "key": "more", "card_id": "",
                    "title": f"{len(rest)} more", "usd": shares[-1] / 100,
                    "turns": sum(r["turns"] for _k, g in rest for r in g),
                    "steps": [], "helpers": []})
    return out


def _counts(rows: list) -> dict:
    """What a role holds, counted before anything folds into `more`: its
    cards or terminals, whether all are cards, and its helpers."""
    items = {_item_key(r) for r in rows}
    helpers = {(_item_key(r), r["helper"], r["helper_id"] or r["session_id"])
               for r in rows if r["helper"]}
    return {"count": len(items),
            "cards_only": all(kind == "card" for kind, _key in items),
            "helpers": len(helpers)}


def compose(facts_: dict, range_key: str, now: float,
            salt: bytes = b"") -> dict:
    """The tree: a total, the roles in their fixed order, their cards or
    sessions, and each one's two cuts (by step, by helper)."""
    rows = facts_["rows"]
    turns = sum(r["turns"] for r in rows)
    unpriced = sum(r["turns"] for r in rows if r["usd"] is None)
    total = round(_sum(rows), 2)
    by_role = _group(rows, lambda r: r["role"])
    keys = [k for k in ROLES if k in by_role]
    shares = apportion([_sum(by_role[k]) for k in keys], int(round(total * 100)))
    roles = [{"key": k, "name": ROLE_NAMES[k], "usd": share / 100,
              "turns": sum(r["turns"] for r in by_role[k]),
              **_counts(by_role[k]),
              "items": _items(by_role[k], share, facts_, salt)}
             for k, share in zip(keys, shares)]
    return {
        "available": True, "range": range_key, "as_of": now,
        "counting": bool(facts_.get("counting")),
        "total_usd": None if turns and unpriced >= turns else total,
        "turns": turns, "unpriced_turns": unpriced,
        "split_unknown_turns": facts_.get("split_unknown_turns", 0),
        "codex_turns": facts_.get("codex_turns", 0),
        "roles": roles,
    }
