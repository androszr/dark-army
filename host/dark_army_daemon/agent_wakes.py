"""What woke the Chief Agent and each Lead, and what each kind cost.

`parse_wakes` reads one row for every message that starts a turn in a
session's own transcript. Only the cause, from the closed list `CAUSES`, is
kept: **never the message's text, length or title**. `fold` joins the wakes to
the `turns` rows when read, so a wake and its answers may land in different
scans. Pure and stdlib-only (`tools/agent_wakes.py` reads it too).
"""

from __future__ import annotations

import datetime as _dt
import json
import re
from bisect import bisect_right
from typing import Iterable, Optional

from . import analytics_review, chief, limit_resume, pricing, skill_costs

CAUSES = ("briefing", "handoff", "milestone", "queue_answer", "timer",
          "background", "helper", "peer", "person", "other")
ROLES = ("chief", "lead")
_ROLE_NAMES = {"chief": "Chief", "lead": "Leads"}

#: `scan_state` rows the transcript scan writes (`HistoryStore.set_scan_mark`):
#: the local midnight whose other-account files are all read, and whether the
#: other accounts' older records are read too.
MARK_TODAY = "mark:extra-today"
MARK_CAUGHT_UP = "mark:extra-caught-up"

_FIRE_MARKER = '"scheduled_task_fire"'
_PEER_INTRO = "Another Claude session sent a message"
#: Openings of `user` records the harness writes that start no turn.
_NO_TURN = ("<local-command", "<command-name", "<command-message",
            "<command-args", "<system-reminder", "[Request interrupted",
            skill_costs.LOAD_MARKER)
#: A background command that was only a wait is a timer.
_POLL_RE = re.compile(
    r"\b(?:wait|waiting|watch|watching|check|checking|poll|polling)\b", re.I)
_SUMMARY_RE = re.compile(r"<summary>(.*?)</summary>", re.S)
_QUOTED_RE = re.compile(r'"(.*)"', re.S)


def local_midnight(day: _dt.date) -> float:
    return _dt.datetime.combine(day, _dt.time()).timestamp()


def _task_cause(text: str) -> str:
    """A background notice: a helper that finished, a wait, or a command."""
    found = _SUMMARY_RE.search(text)
    summary = found.group(1).strip() if found else ""
    if summary.startswith('Agent "'):
        return "helper"
    quoted = _QUOTED_RE.search(summary)
    name = quoted.group(1) if quoted else summary
    if _POLL_RE.search(name) or name.startswith("Report when"):
        return "timer"
    return "background"


def _queue_answered(text: str) -> bool:
    head = chief._DELEGATION_HEAD_RE.match(text)
    if head:
        return text[head.end():].startswith(chief.ANSWERED_WORDS)
    if text.startswith((chief.OWN_ANSWER_HEAD, chief.OWN_ANSWERS_HEAD)):
        return True
    return (text.startswith(chief.RELAY_ANSWER_HEAD)
            and chief.RELAY_ANSWER_WORDS in text.split("\n", 1)[0])


def cause_of(text: str, origin: str = "", meta: bool = False,
             prompt_source: str = "", fired: bool = False) -> Optional[str]:
    """The cause of the turn a `user` record starts, or None when it starts
    none. `fired` says a scheduled task fired just before it."""
    text = (text or "").lstrip()
    if not text:
        return None
    if fired:
        return "timer"
    if text.startswith("<channel "):
        text = text.partition(">")[2].lstrip()
    elif text.startswith(_NO_TURN):
        return None
    if text.startswith(_PEER_INTRO) or origin == "peer":
        return "helper" if "<agent-message" in text[:400] else "peer"
    if text.startswith("<agent-message"):
        return "helper"
    if text.startswith("<cross-session-message"):
        return "peer"
    if text.startswith(chief.BRIEFING_HEAD + " from Dark Army"):
        return "briefing"
    if text.startswith(chief._MILESTONE_HEAD):
        return "milestone"
    if _queue_answered(text):
        return "queue_answer"
    if chief._DELEGATION_HEAD_RE.match(text):
        return "handoff"
    if origin == "task-notification" or text.startswith("<task-notification"):
        return _task_cause(text)
    if meta:
        # A harness note starts no turn, save the ones it sends on its own.
        if origin == "auto-continuation" or (prompt_source == "system"
                                             and not origin):
            return "other"
        return None
    # Lines Dark Army types on its own: the daily review and the resume after
    # a usage limit.
    if (text.startswith(analytics_review.LINE_HEAD)
            or text.rstrip() == limit_resume.RESUME_TEXT):
        return "other"
    return "person" if origin == "human" else "other"


def _text_of(obj: dict) -> str:
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    if any(isinstance(i, dict) and i.get("type") == "tool_result"
           for i in content):
        return ""
    return " ".join(str(i.get("text") or "") for i in content
                    if isinstance(i, dict) and i.get("type") == "text")


def parse_wakes(lines: Iterable[str]) -> list:
    """`{uuid, session_id, ts, day, cause}` for each turn-starting record."""
    out = []
    fired = False
    for line in lines:
        is_fire = _FIRE_MARKER in line
        # A tool result is the bulk of a transcript and never starts a turn.
        if not is_fire and ('"user"' not in line or '"tool_result"' in line):
            continue
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "system":
            if obj.get("subtype") == "scheduled_task_fire":
                fired = True
            continue
        if obj.get("type") != "user":
            continue
        was_fired, fired = fired, False
        if (obj.get("isSidechain") or obj.get("isCompactSummary")
                or obj.get("isVisibleInTranscriptOnly")):
            continue
        origin = obj.get("origin")
        origin = str(origin.get("kind") or "") if isinstance(origin, dict) else ""
        cause = cause_of(_text_of(obj), origin, bool(obj.get("isMeta")),
                         str(obj.get("promptSource") or ""), was_fired)
        uuid = str(obj.get("uuid") or "")
        session_id = str(obj.get("sessionId") or "")
        ts = skill_costs._parse_ts(obj.get("timestamp"))
        if cause is None or not uuid or not session_id or ts is None:
            continue
        out.append({"uuid": uuid, "session_id": session_id, "ts": ts,
                    "day": skill_costs.local_day(ts), "cause": cause})
    return out


# --- reading ------------------------------------------------------------------

_ACTIVE_SQL = (
    "SELECT session_id FROM agent_wakes WHERE day = ?"
    " UNION SELECT session_id FROM turns WHERE day = ?"
    " UNION SELECT session_id FROM compactions WHERE day = ?")


def load_day(conn, day: str) -> tuple:
    """`(wakes, turns, compactions)` for `day`. The wakes of a session active
    that day reach back to its earlier ones: a turn belongs to the latest."""
    wakes = conn.execute(
        "SELECT uuid, session_id, ts, day, cause FROM agent_wakes"
        f" WHERE day <= ? AND session_id IN ({_ACTIVE_SQL}) ORDER BY ts",
        (day, day, day, day)).fetchall()
    turns = conn.execute(
        "SELECT session_id, ts, day, model, input_tokens, output_tokens,"
        " cache_read, cache_creation, cache_write_5m, cache_write_1h FROM turns"
        " WHERE day = ? AND COALESCE(is_sidechain, 0) = 0"
        " AND COALESCE(agent_id, '') = ''"
        " AND COALESCE(provider, 'claude') = 'claude'", (day,)).fetchall()
    compactions = conn.execute(
        "SELECT session_id, day FROM compactions WHERE day = ?",
        (day,)).fetchall()
    return wakes, turns, compactions


def caught_up(conn) -> bool:
    row = conn.execute("SELECT mtime FROM scan_state WHERE path = ?",
                       (MARK_CAUGHT_UP,)).fetchone()
    return bool(row and row[0])


def _empty_cell() -> dict:
    return {"count": 0, "calls": 0, "read": 0, "written": 0, "output": 0,
            "cost": 0.0, "unpriced": 0}


def _price(row) -> Optional[float]:
    write_5m, write_1h = row["cache_write_5m"], row["cache_write_1h"]
    if write_5m is None or write_1h is None:
        write_5m, write_1h = row["cache_creation"] or 0, 0
    return pricing.cost_usd(
        row["model"], input_tokens=row["input_tokens"] or 0,
        output_tokens=row["output_tokens"] or 0,
        cache_read=row["cache_read"] or 0, cache_write_5m=write_5m,
        cache_write_1h=write_1h, day=row["day"])


def fold(wakes, turns, compactions, day: str) -> dict:
    """Per role and cause: wake-ups, model calls, tokens read / written /
    output and the estimated cost; per role, shortenings. A session with a
    briefing is the Chief's; one with a hand-off or a card's milestone (and so
    any schedule that hand-off made) is a Lead's; any other is left out."""
    by_session: dict = {}
    for wake in sorted(wakes, key=lambda w: w["ts"]):
        by_session.setdefault(wake["session_id"], []).append(wake)
    roles = {}
    for session_id, rows in by_session.items():
        causes = {w["cause"] for w in rows}
        if "briefing" in causes:
            roles[session_id] = "chief"
        elif causes & {"handoff", "milestone"}:
            roles[session_id] = "lead"
    out = {role: {"causes": {}, "shortened": 0} for role in ROLES}

    def cell(role, cause):
        return out[role]["causes"].setdefault(cause, _empty_cell())

    for session_id, role in roles.items():
        for wake in by_session[session_id]:
            if wake["day"] == day:
                cell(role, wake["cause"])["count"] += 1
    stamps = {sid: [w["ts"] for w in rows] for sid, rows in by_session.items()}
    for turn in turns:
        session_id = turn["session_id"]
        role = roles.get(session_id)
        if role is None:
            continue
        at = bisect_right(stamps[session_id], turn["ts"])
        cause = by_session[session_id][at - 1]["cause"] if at else "other"
        row = cell(role, cause)
        row["calls"] += 1
        row["read"] += (turn["input_tokens"] or 0) + (turn["cache_read"] or 0)
        row["written"] += turn["cache_creation"] or 0
        row["output"] += turn["output_tokens"] or 0
        cost = _price(turn)
        if cost is None:
            row["unpriced"] += 1
        else:
            row["cost"] += cost
    for event in compactions:
        role = roles.get(event["session_id"])
        if role and event["day"] == day:
            out[role]["shortened"] += 1
    return out


#: The row of each role that carries its shortenings in the daily count.
_SHORTENED_ON = {"chief": "briefing", "lead": "handoff"}


def events(folded: dict) -> list:
    """The properties of `agent_wakes_counted`, one per role and cause:
    numbers and enums only, never a cost, a name or a word."""
    out = []
    for role in ROLES:
        causes = dict(folded[role]["causes"])
        carrier = _SHORTENED_ON[role]
        if folded[role]["shortened"]:
            causes.setdefault(carrier, _empty_cell())
        for cause in CAUSES:
            row = causes.get(cause)
            if row is None:
                continue
            props = {"role": role, "cause": cause, "count": row["count"],
                     "calls": row["calls"],
                     "read_m": int(round(row["read"] / 1e6))}
            if cause in ("briefing", "handoff"):
                props["shortened"] = (folded[role]["shortened"]
                                      if cause == carrier else 0)
            out.append(props)
    return out


# --- the table the command prints ---------------------------------------------

def _tokens(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1e6:.2f}M"
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def _change(now: float, before: float) -> str:
    if not before:
        return "new" if now else "-"
    return f"{(now - before) / before * 100:+.0f}%"


def _total(causes: dict) -> dict:
    total = _empty_cell()
    for row in causes.values():
        for key in total:
            total[key] += row[key]
    return total


def render(day: str, folded: dict, against: str = "",
           before: Optional[dict] = None) -> str:
    head = f"{'cause':<14}{'wake-ups':>9}{'calls':>7}{'read':>10}" \
           f"{'written':>10}{'output':>9}{'est. $':>9}"
    if against:
        head += f"{'wake-ups':>10}{'read':>7}{'est. $':>8}"
    lines = [f"What woke the Chief Agent and the Leads, {day}"]
    if against:
        lines.append(f"The last three columns: change against {against}.")
    for role in ROLES:
        causes = folded[role]["causes"]
        old = before[role]["causes"] if before else {}
        lines += ["", _ROLE_NAMES[role]]
        if not causes and not old:
            lines.append("  nothing")
            continue
        lines.append(head)
        rows = [(c, causes.get(c) or _empty_cell(), old.get(c) or _empty_cell())
                for c in CAUSES if c in causes or c in old]
        rows.append(("total", _total(causes), _total(old)))
        for name, row, was in rows:
            text = (f"{name:<14}{row['count']:>9}{row['calls']:>7}"
                    f"{_tokens(row['read']):>10}{_tokens(row['written']):>10}"
                    f"{_tokens(row['output']):>9}{'$%.2f' % row['cost']:>9}")
            if against:
                text += (f"{_change(row['count'], was['count']):>10}"
                         f"{_change(row['read'], was['read']):>7}"
                         f"{_change(row['cost'], was['cost']):>8}")
            lines.append(text)
        note = f"shortened: {folded[role]['shortened']}"
        if against:
            note += f" (was {before[role]['shortened']})"
        unpriced = _total(causes)["unpriced"]
        if unpriced:
            note += f"; {unpriced} call(s) with no price, left out of the $"
        lines.append(note)
    return "\n".join(lines)
