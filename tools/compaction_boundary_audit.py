#!/usr/bin/env python3
"""Do compactions land mid-task on this Mac, and what do they cost?

Read-only measurement behind `docs/harness-token-policy.md`, *Compacting at a
finished step*. For every `compact_boundary` record in a top-level transcript
(`<projects-dir>/*/*.jsonl`) inside the window it decides:

* **source** — `client` (Claude Code's own `auto` trigger), `dark-army` (a
  `manual` compact with an `autocompact` journal intent for the session in
  the `SETTLE_SECONDS` before it), or `person`;
* **position** — walking back, the first of {turn-end marker, assistant
  record} says `after_turn_end` or `mid_turn`; walking forward, the first of
  {assistant record, turn-end marker, person prompt, end of file} says
  `resumed_unprompted` (assistant first) or `waited`. **Mid-task** is
  `mid_turn` or `resumed_unprompted`; **boundary** is `after_turn_end` and
  `waited`;
* **cost** over the first 30 tool calls after work resumes (60 minutes at
  most): the re-read ratio and the error rate, gated; token and duration
  medians, reported only;
* **reach** for a mid-task compaction: whether Dark Army could have reached
  the session, and whether an earlier turn end in the same fill read 60% or
  more on the statusline's own context sample.

The gates are fixed here and are not tuned after seeing figures (G0 sample,
G1 prevalence, G2 harm, G3 reach); the last output line is
`RESULT: BUILD|STOP|INCONCLUSIVE`. Nothing is written anywhere: both
databases open through `file:...?mode=ro` URIs, never through `BoardStore`
or `HistoryStore` (both migrate and write on connect), and the only files
read are `<projects-dir>/*/*.jsonl`. The tool exits 0 whatever the result.

Run from the repository root with the host venv:
`host/.venv/bin/python tools/compaction_boundary_audit.py`.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sqlite3
import statistics
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HOST = Path(__file__).resolve().parents[1] / "host"
if str(HOST) not in sys.path:
    sys.path.insert(0, str(HOST))

from dark_army_daemon import session_stats  # noqa: E402  (path set just above)

SETTLE_SECONDS = 180.0         # autocompact.SETTLE_SECONDS: a send's own window
WINDOW_TOOL_CALLS = 30         # tool calls after the work resumes
WINDOW_SECONDS = 3600.0        # ... capped at an hour
REREAD_LOOKBACK = 3600.0       # a Read counts as a re-read within an hour of the boundary
SAMPLE_SLACK = 120.0           # a context sample this close before a turn end speaks for it
BOUNDARY_PCT = 60.0            # the fill the rung would act from

MIN_TOTAL = 30                 # G0
MIN_EACH_GROUP = 10            # G0
PREVALENCE = 0.20              # G1
REREAD_FACTOR = 1.5            # G2
REREAD_POINTS = 0.10           # G2
ERROR_POINTS = 0.05            # G2
EPS = 1e-9                     # float slack on a bar met exactly
MIN_PREEMPTABLE = 5            # G3
MIN_PREEMPT_SHARE = 0.50       # G3

TURN_END_SUBTYPES = ("turn_duration", "stop_hook_summary")
TOUCH_TOOLS = ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit")


# ---------------------------------------------------------------- records

def _ts(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def read_records(path: Path) -> list[dict]:
    """The decoded JSON lines of one transcript; a bad line is skipped."""
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except OSError:
        return []
    return out


def _content(rec: dict):
    msg = rec.get("message")
    return msg.get("content") if isinstance(msg, dict) else None


def is_boundary(rec: dict) -> bool:
    return rec.get("type") == "system" and rec.get("subtype") == "compact_boundary"


def is_turn_end(rec: dict) -> bool:
    return rec.get("type") == "system" and rec.get("subtype") in TURN_END_SUBTYPES


def is_assistant(rec: dict) -> bool:
    return rec.get("type") == "assistant" and not rec.get("isSidechain")


def is_person_prompt(rec: dict) -> bool:
    """A `user` record that is the person asking, by the one rule the daemon
    already uses (`session_stats._is_person_prompt`)."""
    if rec.get("type") != "user" or rec.get("isSidechain"):
        return False
    content = _content(rec)
    if session_stats._is_tool_result(content):
        return False
    return session_stats._is_person_prompt(rec, content)


def _blocks(rec: dict, kind: str):
    content = _content(rec)
    if not isinstance(content, list):
        return []
    return [b for b in content if isinstance(b, dict) and b.get("type") == kind]


def _file_of(block: dict) -> str:
    tin = block.get("input")
    if not isinstance(tin, dict):
        return ""
    return str(tin.get("file_path") or tin.get("notebook_path") or "")


# ---------------------------------------------------------------- position

def position_before(records: list[dict], idx: int) -> str:
    """`after_turn_end` or `mid_turn`: the nearest turn-end marker or
    assistant record before the boundary decides. The `/compact` echo, its
    caveat, `queue-operation` and every other record are walked past. Nothing
    before it (a compaction at the start of a file) is `after_turn_end`:
    nothing was in progress."""
    for j in range(idx - 1, -1, -1):
        rec = records[j]
        if is_turn_end(rec):
            return "after_turn_end"
        if is_assistant(rec):
            return "mid_turn"
    return "after_turn_end"


def position_after(records: list[dict], idx: int) -> str:
    """`resumed_unprompted` when an assistant record comes before a turn end,
    a person prompt or the end of the file; else `waited`. The compact summary,
    the command echoes and `<task-notification>` records are not prompts."""
    for j in range(idx + 1, len(records)):
        rec = records[j]
        if is_assistant(rec):
            return "resumed_unprompted"
        if is_turn_end(rec) or is_person_prompt(rec):
            return "waited"
    return "waited"


def is_mid_task(before: str, after: str) -> bool:
    return before == "mid_turn" or after == "resumed_unprompted"


# ------------------------------------------------------------------- cost

def window_after(records: list[dict], idx: int) -> dict:
    """The cost window: from the first assistant record after the boundary,
    its first 30 tool calls inside an hour. Figures are None when the work
    never resumed."""
    start = None
    for j in range(idx + 1, len(records)):
        if is_assistant(records[j]):
            start = j
            break
    empty = {"resumed": False, "reads": [], "tool_ids": [], "results": 0,
             "errors": 0, "tokens": [], "minutes_to_resume": None}
    if start is None:
        return empty
    t0 = _ts(records[start].get("timestamp"))
    b0 = _ts(records[idx].get("timestamp"))
    ids: list[str] = []
    reads: list[str] = []
    tokens_by_msg: dict[str, int] = {}
    last = start
    for j in range(start, len(records)):
        rec = records[j]
        t = _ts(rec.get("timestamp"))
        if t0 is not None and t is not None and t - t0 > WINDOW_SECONDS:
            break
        last = j
        if is_assistant(rec):
            msg = rec.get("message") if isinstance(rec.get("message"), dict) else {}
            usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
            total = sum(int(usage.get(k) or 0) for k in (
                "input_tokens", "cache_creation_input_tokens", "output_tokens"))
            tokens_by_msg[str(msg.get("id") or f"anon-{j}")] = total
            for block in _blocks(rec, "tool_use"):
                tid = str(block.get("id") or "")
                if len(ids) >= WINDOW_TOOL_CALLS or not tid or tid in ids:
                    continue
                ids.append(tid)
                if block.get("name") == "Read" and _file_of(block):
                    reads.append(_file_of(block))
    wanted = set(ids)
    results = errors = 0
    for rec in records[start:last + 1]:
        for block in _blocks(rec, "tool_result"):
            if str(block.get("tool_use_id") or "") in wanted:
                results += 1
                if block.get("is_error") is True:
                    errors += 1
    minutes = None
    if t0 is not None and b0 is not None:
        minutes = max(0.0, (t0 - b0) / 60.0)
    return {"resumed": True, "reads": reads, "tool_ids": ids, "results": results,
            "errors": errors, "tokens": list(tokens_by_msg.values()),
            "minutes_to_resume": minutes}


def touched_before(records: list[dict], idx: int, boundary_ts) -> set[str]:
    """Files this session Read, Edited or Wrote in the hour before the boundary."""
    out: set[str] = set()
    for rec in records[:idx]:
        if not is_assistant(rec):
            continue
        t = _ts(rec.get("timestamp"))
        if boundary_ts is not None and t is not None and boundary_ts - t > REREAD_LOOKBACK:
            continue
        for block in _blocks(rec, "tool_use"):
            if block.get("name") in TOUCH_TOOLS and _file_of(block):
                out.add(_file_of(block))
    return out


# ------------------------------------------------------------------ stores

def _ro(path):
    """A read-only connection, or None when the file is not there."""
    if not path or not os.path.exists(path):
        return None
    try:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return None


def _rows(conn, sql, args=()):
    if conn is None:
        return []
    try:
        return conn.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []


class Stores:
    def __init__(self, board_db, history_db):
        board, history = _ro(board_db), _ro(history_db)
        self.intents: dict[str, list[float]] = {}
        for sid, at in _rows(board, "SELECT subject, created_at FROM action_intents "
                                    "WHERE kind='autocompact'"):
            self.intents.setdefault(str(sid), []).append(float(at))
        self.run_sessions = {str(r[0]) for r in _rows(
            board, "SELECT session_id FROM outcome_runs")}
        self.samples: dict[str, list[tuple[float, float]]] = {}
        for sid, ts, pct in _rows(history, "SELECT session_id, ts, ctx_pct FROM "
                                           "metric_samples WHERE ctx_pct IS NOT NULL"):
            self.samples.setdefault(str(sid), []).append((float(ts), float(pct)))
        for series in self.samples.values():
            series.sort()
        for conn in (board, history):
            if conn is not None:
                conn.close()

    def autocompacted_at(self, sid: str, ts: float) -> bool:
        return any(ts - SETTLE_SECONDS <= at <= ts for at in self.intents.get(sid, ()))

    def sample_at(self, sid: str, ts: float):
        """The latest context reading at or before `ts`, within the slack."""
        best = None
        for t, pct in self.samples.get(sid, ()):
            if ts - SAMPLE_SLACK <= t <= ts:
                best = pct
        return best


# ----------------------------------------------------------------- measure

def source_of(trigger: str, sid: str, ts: float, stores: Stores) -> str:
    if trigger == "auto":
        return "client"
    if trigger == "manual" and stores.autocompacted_at(sid, ts):
        return "dark-army"
    return "person"


def is_reachable(sid: str, cwd: str, stores: Stores) -> bool:
    return (sid in stores.run_sessions or sid in stores.intents
            or "/.worktrees/card-" in cwd)


def preemptable(records, idx, sid, stores: Stores) -> tuple[bool, bool]:
    """(pre-emptable, any sample at all): pre-emptable when an earlier turn end
    in the same fill (since the previous compaction or the file's start) has a
    context reading of `BOUNDARY_PCT` or more. No sample is not pre-emptable."""
    lo = 0
    for j in range(idx - 1, -1, -1):
        if is_boundary(records[j]):
            lo = j + 1
            break
    sampled = high = False
    for j in range(lo, idx):
        if not is_turn_end(records[j]):
            continue
        t = _ts(records[j].get("timestamp"))
        pct = None if t is None else stores.sample_at(sid, t)
        if pct is not None:
            sampled = True
            high = high or pct >= BOUNDARY_PCT
    return high, sampled


def cwd_of(records) -> str:
    for rec in records:
        if rec.get("cwd"):
            return str(rec["cwd"])
    return ""


def measure_file(path: Path, since: float, until: float, stores: Stores,
                 seen: set) -> list[dict]:
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    if b"compact_boundary" not in raw:
        return []
    records = read_records(path)
    cwd = cwd_of(records)
    out = []
    for idx, rec in enumerate(records):
        if not is_boundary(rec):
            continue
        ts = _ts(rec.get("timestamp"))
        sid = str(rec.get("sessionId") or "")
        if ts is None or not sid or not (since <= ts < until):
            continue
        uuid = str(rec.get("uuid") or "") or f"{path}:{idx}"
        if uuid in seen:
            continue
        seen.add(uuid)
        meta = rec.get("compactMetadata") if isinstance(rec.get("compactMetadata"), dict) else {}
        before = position_before(records, idx)
        after = position_after(records, idx)
        win = window_after(records, idx)
        touched = touched_before(records, idx, ts)
        rereads = sum(1 for f in win["reads"] if f in touched)
        mid = is_mid_task(before, after)
        reachable = mid and is_reachable(sid, str(rec.get("cwd") or cwd), stores)
        pre, sampled = preemptable(records, idx, sid, stores) if reachable else (False, True)
        out.append({
            "uuid": uuid, "session_id": sid, "ts": ts,
            "trigger": str(meta.get("trigger") or ""),
            "source": source_of(str(meta.get("trigger") or ""), sid, ts, stores),
            "before": before, "after": after, "mid_task": mid,
            "reads": len(win["reads"]), "rereads": rereads,
            "results": win["results"], "errors": win["errors"],
            "median_tokens": statistics.median(win["tokens"]) if win["tokens"] else None,
            "pre_tokens": meta.get("preTokens"), "duration_ms": meta.get("durationMs"),
            "minutes_to_resume": win["minutes_to_resume"],
            "reachable": reachable, "preemptable": pre,
            "preemptable_unknown": reachable and not sampled,
        })
    return out


def _ratio(num, den):
    return None if not den else num / den


def _median(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return statistics.median(values) if values else None


def group_figures(rows: list[dict]) -> dict:
    return {
        "count": len(rows),
        "reads": sum(r["reads"] for r in rows),
        "rereads": sum(r["rereads"] for r in rows),
        "reread_ratio": _ratio(sum(r["rereads"] for r in rows), sum(r["reads"] for r in rows)),
        "results": sum(r["results"] for r in rows),
        "errors": sum(r["errors"] for r in rows),
        "error_rate": _ratio(sum(r["errors"] for r in rows), sum(r["results"] for r in rows)),
        "median_tokens_per_message": _median(r["median_tokens"] for r in rows),
        "median_pre_tokens": _median(r["pre_tokens"] for r in rows),
        "median_duration_ms": _median(r["duration_ms"] for r in rows),
        "median_minutes_to_resume": _median(r["minutes_to_resume"] for r in rows),
    }


def figures(rows: list[dict]) -> dict:
    mid = [r for r in rows if r["mid_task"]]
    boundary = [r for r in rows if not r["mid_task"]]
    cross: dict[str, int] = {}
    for r in rows:
        key = f"{r['source']}/{r['before']}/{r['after']}"
        cross[key] = cross.get(key, 0) + 1
    reachable = sum(1 for r in mid if r["reachable"])
    pre = sum(1 for r in mid if r["preemptable"])
    return {
        "total": len(rows),
        "by_source": {s: sum(1 for r in rows if r["source"] == s)
                      for s in ("client", "dark-army", "person")},
        "by_position": cross,
        "mid_task": group_figures(mid),
        "boundary": group_figures(boundary),
        "mid_turn": sum(1 for r in rows if r["before"] == "mid_turn"),
        "resumed_unprompted": sum(1 for r in rows if r["after"] == "resumed_unprompted"),
        "reach": {"reachable": reachable, "preemptable": pre,
                  "unknown": sum(1 for r in mid if r["preemptable_unknown"])},
    }


# ------------------------------------------------------------------- gates

def decide(fig: dict) -> tuple[str, str]:
    """The result and the gate that decided it, from the figures alone."""
    total = fig["total"]
    mid, bnd = fig["mid_task"], fig["boundary"]
    if total < MIN_TOTAL or mid["count"] < MIN_EACH_GROUP or bnd["count"] < MIN_EACH_GROUP:
        return "INCONCLUSIVE", "G0"
    if mid["count"] / total < PREVALENCE:
        return "STOP", "G1"
    m_re, b_re = mid["reread_ratio"], bnd["reread_ratio"]
    m_er, b_er = mid["error_rate"], bnd["error_rate"]
    reread_harm = (m_re is not None and b_re is not None
                   and m_re >= REREAD_FACTOR * b_re - EPS and m_re - b_re >= REREAD_POINTS - EPS)
    error_harm = (m_er is not None and b_er is not None and m_er - b_er >= ERROR_POINTS - EPS)
    if not (reread_harm or error_harm):
        return "STOP", "G2"
    reach = fig["reach"]
    if (reach["preemptable"] < MIN_PREEMPTABLE or not reach["reachable"]
            or reach["preemptable"] / reach["reachable"] < MIN_PREEMPT_SHARE):
        return "STOP", "G3"
    return "BUILD", "G3"


# -------------------------------------------------------------------- main

def _fmt(value, pct=False):
    if value is None:
        return "n/a"
    return f"{value * 100:.1f}%" if pct else f"{value:,.1f}"


def render(fig: dict, since: date, until: date, result: str, gate: str) -> str:
    mid, bnd, reach = fig["mid_task"], fig["boundary"], fig["reach"]
    lines = [
        f"Window: {since} to {until} (UTC days, both included)",
        f"Compactions: {fig['total']}  "
        + "  ".join(f"{k}={v}" for k, v in fig["by_source"].items()),
        f"Mid-task: {mid['count']} (mid_turn {fig['mid_turn']}, "
        f"resumed_unprompted {fig['resumed_unprompted']})  Boundary: {bnd['count']}",
    ]
    for key, count in sorted(fig["by_position"].items()):
        lines.append(f"  {key}: {count}")
    for name, g in (("mid-task", mid), ("boundary", bnd)):
        lines.append(
            f"{name}: re-read {_fmt(g['reread_ratio'], True)} ({g['rereads']}/{g['reads']}), "
            f"errors {_fmt(g['error_rate'], True)} ({g['errors']}/{g['results']}), "
            f"median tokens/message {_fmt(g['median_tokens_per_message'])}, "
            f"preTokens {_fmt(g['median_pre_tokens'])}, "
            f"duration ms {_fmt(g['median_duration_ms'])}, "
            f"minutes to resume {_fmt(g['median_minutes_to_resume'])}")
    lines.append(f"reach: reachable {reach['reachable']}, pre-emptable "
                 f"{reach['preemptable']}, no sample {reach['unknown']}")
    lines.append(f"decided by {gate}")
    lines.append(f"RESULT: {result}")
    return "\n".join(lines)


def run(projects_dir, board_db, history_db, since: date, until: date) -> tuple[dict, str, str]:
    lo = datetime(since.year, since.month, since.day, tzinfo=timezone.utc).timestamp()
    end = until + timedelta(days=1)
    hi = datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()
    stores = Stores(board_db, history_db)
    seen: set = set()
    rows: list[dict] = []
    for name in sorted(glob.glob(os.path.join(str(projects_dir), "*", "*.jsonl"))):
        rows.extend(measure_file(Path(name), lo, hi, stores, seen))
    fig = figures(rows)
    result, gate = decide(fig)
    return fig, result, gate


def main(argv=None) -> int:
    today = datetime.now(timezone.utc).date()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", type=date.fromisoformat,
                    default=today - timedelta(days=30), help="first day (ISO date)")
    ap.add_argument("--until", type=date.fromisoformat, default=today,
                    help="last day, included (ISO date)")
    ap.add_argument("--projects-dir", default=str(session_stats.CLAUDE_PROJECTS_DIR))
    ap.add_argument("--board-db", default=str(Path.home() / ".dark-army" / "board.db"))
    ap.add_argument("--history-db", default=str(Path.home() / ".dark-army" / "history.db"))
    ap.add_argument("--json", action="store_true", help="print the full figures as JSON")
    args = ap.parse_args(argv)
    fig, result, gate = run(args.projects_dir, args.board_db, args.history_db,
                            args.since, args.until)
    if args.json:
        print(json.dumps({"since": str(args.since), "until": str(args.until),
                          "decided_by": gate, "figures": fig}, indent=2, sort_keys=True))
        print(f"RESULT: {result}")
    else:
        print(render(fig, args.since, args.until, result, gate))
    return 0


if __name__ == "__main__":
    sys.exit(main())
