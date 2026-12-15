"""Skill cost per invocation: the parser and the one adding-up.

Claude Code stamps every assistant response a skill causes with
`attributionSkill`, from the first response after the skill loads to the end of
the turn. `transcript_scan` already stores that stamp as `turns.attr_skill`.
This module adds the other half: *when each run began*, which version of the
skill's text it ran and who started it, read from the same transcripts.

* A skill load is one `user` record with `isMeta` whose text starts
  `Base directory for this skill: <dir>`; the body follows and the arguments
  come last as `\\n\\nARGUMENTS: ...`. An agent-chosen load carries
  `sourceToolUseID`, the id of the assistant's `Skill` tool call; a typed one
  has none.
* The version is a SHA-256 of the loaded body without the arguments, cut to
  12 hex digits. It equals the digest of `SKILL.md` on disk with its front
  matter stripped (`file_version`), so "before my edit" and "after my edit" are
  visible as data.
* Dollars are **estimated from tokens** (`pricing.cost_usd`, the History page's
  own rule). Tokens are counted.

Privacy: a parsed row holds the skill name, the digest and ids only. The
arguments, the skill text and the prompt are hashed or dropped, never kept.

The module is stdlib-only (`pricing` is imported inside `fold`), so
`tools/ship_efficiency.py` can use it without the daemon running.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from bisect import bisect_right
from datetime import datetime, timezone
from typing import Iterable, Optional

LOAD_MARKER = "Base directory for this skill: "
ARGS_MARKER = "\n\nARGUMENTS: "

# The slugs Dark Army ships in its agent pack (template and profiles). The only
# names analytics may carry; everything else is "other". A test pins this to the
# pack directories.
SHIPPED_SKILLS = (
    "analytics", "app-audit", "autopilot", "buildidea", "deploy-web", "goal",
    "knowledge", "probe", "release-ios", "review", "scout", "security-audit",
    "security-pass", "shunt", "taste",
)

_NAME_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")

# A change needs this many runs on each of the two versions compared.
MIN_RUNS_FOR_CHANGE = 3

INVOCATIONS_SQL = (
    "SELECT invocation_id, session_id, ts, day, skill, version, origin,"
    " is_sidechain FROM skill_invocations WHERE ts >= ?"
    " ORDER BY session_id, skill, ts"
)
TURNS_SQL = (
    "SELECT session_id, ts, day, model, input_tokens, output_tokens, cache_read,"
    " cache_creation, cache_write_5m, cache_write_1h, attr_skill FROM turns"
    " WHERE attr_skill IS NOT NULL AND COALESCE(provider, 'claude') = 'claude'"
    " AND ts >= ?"
)
# An invocation is looked up this far before the window so a run that opened
# before `since` still claims the turns after it.
LOOKBACK_SECONDS = 86400


def _digest(body: str) -> str:
    body = body.strip()
    if not body:
        return ""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def _drop_arguments(body: str) -> str:
    cut = body.rfind(ARGS_MARKER)
    return body[:cut] if cut >= 0 else body


def skill_version(loaded_text: str) -> str:
    """The version of a skill from the text Claude Code loaded for it."""
    if not loaded_text:
        return ""
    _first, _sep, rest = loaded_text.partition("\n")
    return _digest(_drop_arguments(rest))


def file_version(skill_md_text: str) -> str:
    """The same digest of a `SKILL.md` on disk, front matter stripped."""
    text = skill_md_text or ""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end >= 0:
            text = text[end + 5:]
        elif text.rstrip().endswith("\n---"):
            text = ""
    return _digest(_drop_arguments(text))


def analytics_slug(name: str) -> str:
    """A shipped skill's name, or `other`: the analytics enum."""
    return name if name in SHIPPED_SKILLS else "other"


def local_day(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _parse_ts(value) -> Optional[float]:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _record_text(obj: dict) -> str:
    message = obj.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str):
                    return text
    return ""


def _valid(name: str) -> bool:
    return bool(_NAME_RE.match(name or ""))


def parse_invocations(lines: Iterable[str]) -> list[dict]:
    """Skill runs found in transcript lines.

    One dict per run: `invocation_id, session_id, ts, day, skill, version,
    origin, is_sidechain`. A load record and the `Skill` call it names share an
    id and collapse into one row, the load's facts winning. Nothing else is read
    off a record: no arguments, no text kept."""
    by_id: dict[str, dict] = {}
    for line in lines:
        if LOAD_MARKER not in line and '"Skill"' not in line:
            continue
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(obj, dict):
            continue
        session_id = obj.get("sessionId")
        ts = _parse_ts(obj.get("timestamp"))
        if not isinstance(session_id, str) or not session_id or ts is None:
            continue
        sidechain = 1 if obj.get("isSidechain") else 0
        kind = obj.get("type")
        if kind == "user":
            text = _record_text(obj)
            # A load is a meta record the harness wrote; a person's own prompt
            # that happens to begin with the phrase is not a run.
            if obj.get("isMeta") is not True or not text.startswith(LOAD_MARKER):
                continue
            first = text.split("\n", 1)[0][len(LOAD_MARKER):].strip()
            skill = os.path.basename(first.rstrip("/"))
            if not _valid(skill):
                continue
            source = obj.get("sourceToolUseID")
            source = source if isinstance(source, str) and source else ""
            ident = source or str(obj.get("uuid") or "")
            if not ident:
                continue
            by_id[ident] = {
                "invocation_id": ident, "session_id": session_id, "ts": ts,
                "day": local_day(ts), "skill": skill,
                "version": skill_version(text),
                "origin": "agent" if source else "typed",
                "is_sidechain": sidechain,
            }
        elif kind == "assistant":
            message = obj.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                continue
            for item in content:
                if not (isinstance(item, dict) and item.get("type") == "tool_use"
                        and item.get("name") == "Skill"):
                    continue
                ident = item.get("id")
                args = item.get("input")
                name = args.get("skill") if isinstance(args, dict) else None
                if not isinstance(ident, str) or not ident or not isinstance(name, str):
                    continue
                skill = name.rsplit(":", 1)[-1]
                if not _valid(skill) or ident in by_id:
                    continue
                by_id[ident] = {
                    "invocation_id": ident, "session_id": session_id, "ts": ts,
                    "day": local_day(ts), "skill": skill, "version": "",
                    "origin": "agent", "is_sidechain": sidechain,
                }
    return list(by_id.values())


def _get(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError):
        return default
    return default if value is None else value


def _price(pricing, row) -> Optional[float]:
    write_5m = _get(row, "cache_write_5m")
    write_1h = _get(row, "cache_write_1h")
    if write_5m is None or write_1h is None:
        write_5m, write_1h = _get(row, "cache_creation", 0), 0
    return pricing.cost_usd(
        _get(row, "model"),
        input_tokens=_get(row, "input_tokens", 0),
        output_tokens=_get(row, "output_tokens", 0),
        cache_read=_get(row, "cache_read", 0),
        cache_write_5m=write_5m or 0,
        cache_write_1h=write_1h or 0,
        day=_get(row, "day"),
        provider="claude",
    )


def _mean(total: Optional[float], runs: int) -> Optional[float]:
    return None if total is None or not runs else total / runs


def fold(invocations, turns, since: float = 0.0) -> dict:
    """Add up what each skill run spent. The one adding-up for every surface.

    Every stamped turn is assigned to the latest invocation of the same skill
    in the same session at or before it (main and sidechain alike); a turn with
    none counts in `unmatched_turns`. Each run's whole spend lands on the run's
    own day. Runs before `since` are dropped from the output."""
    from . import pricing

    runs: dict[tuple, list[dict]] = {}
    for row in invocations:
        run = {
            "session_id": _get(row, "session_id", ""),
            "skill": _get(row, "skill", ""),
            "ts": float(_get(row, "ts", 0.0)),
            "day": _get(row, "day", ""),
            "version": _get(row, "version", "") or "",
            "origin": _get(row, "origin", "") or "",
            "turns": 0, "input": 0, "output": 0, "read": 0, "write": 0,
            "cost": 0.0, "priced": 0, "unpriced": 0,
        }
        runs.setdefault((run["session_id"], run["skill"]), []).append(run)
    stamps = {}
    for key, group in runs.items():
        group.sort(key=lambda r: r["ts"])
        stamps[key] = [r["ts"] for r in group]

    unmatched = 0
    for turn in turns:
        skill = str(_get(turn, "attr_skill", "")).rsplit(":", 1)[-1]
        key = (_get(turn, "session_id", ""), skill)
        group = runs.get(key)
        index = bisect_right(stamps[key], float(_get(turn, "ts", 0.0))) - 1 \
            if group else -1
        if index < 0:
            unmatched += 1
            continue
        run = group[index]
        run["turns"] += 1
        run["input"] += _get(turn, "input_tokens", 0) or 0
        run["output"] += _get(turn, "output_tokens", 0) or 0
        run["read"] += _get(turn, "cache_read", 0) or 0
        run["write"] += _get(turn, "cache_creation", 0) or 0
        cost = _price(pricing, turn)
        if cost is None:
            run["unpriced"] += 1
        else:
            run["cost"] += cost
            run["priced"] += 1

    def blank():
        return {"invocations": 0, "typed": 0, "agent": 0, "turns": 0,
                "input_tokens": 0, "output_tokens": 0, "cache_read": 0,
                "cache_write": 0, "cost": 0.0, "priced": 0, "unpriced": 0}

    def add(acc, run):
        acc["invocations"] += 1
        if run["origin"] == "typed":
            acc["typed"] += 1
        elif run["origin"] == "agent":
            acc["agent"] += 1
        acc["turns"] += run["turns"]
        acc["input_tokens"] += run["input"]
        acc["output_tokens"] += run["output"]
        acc["cache_read"] += run["read"]
        acc["cache_write"] += run["write"]
        acc["cost"] += run["cost"]
        acc["priced"] += run["priced"]
        acc["unpriced"] += run["unpriced"]

    skills: dict[str, dict] = {}
    versions: dict[tuple, dict] = {}
    days: dict[tuple, dict] = {}
    for group in runs.values():
        for run in group:
            if run["ts"] < since:
                continue
            name = run["skill"]
            add(skills.setdefault(name, blank()), run)
            cell = days.setdefault((run["day"], name, run["version"]), blank())
            add(cell, run)
            if run["version"]:
                ver = versions.setdefault((name, run["version"]), blank())
                add(ver, run)
                ver["first"] = min(ver.get("first", run["ts"]), run["ts"])
                ver["last"] = max(ver.get("last", run["ts"]), run["ts"])

    def spend(acc) -> Optional[float]:
        return acc["cost"] if acc["priced"] else None

    rows = []
    for name, acc in skills.items():
        total = spend(acc)
        vers = []
        for (skill, version), ver in versions.items():
            if skill != name:
                continue
            vtotal = spend(ver)
            vers.append({
                "version": version, "first_seen": ver["first"],
                "last_seen": ver["last"], "invocations": ver["invocations"],
                "mean_cost_usd": _mean(vtotal, ver["invocations"]),
                "mean_output_tokens": ver["output_tokens"] / ver["invocations"],
            })
        vers.sort(key=lambda v: v["last_seen"], reverse=True)
        change = None
        if len(vers) >= 2:
            new, old = vers[0], vers[1]
            if (new["invocations"] >= MIN_RUNS_FOR_CHANGE
                    and old["invocations"] >= MIN_RUNS_FOR_CHANGE
                    and new["mean_cost_usd"] is not None
                    and old["mean_cost_usd"]):
                change = round((new["mean_cost_usd"] - old["mean_cost_usd"])
                               / old["mean_cost_usd"] * 100)
        rows.append({
            "skill": name, "invocations": acc["invocations"],
            "typed": acc["typed"], "agent": acc["agent"], "turns": acc["turns"],
            "input_tokens": acc["input_tokens"],
            "output_tokens": acc["output_tokens"],
            "cache_read": acc["cache_read"], "cache_write": acc["cache_write"],
            "estimated_cost_usd": total, "unpriced_turns": acc["unpriced"],
            "mean_cost_usd": _mean(total, acc["invocations"]),
            "mean_output_tokens": acc["output_tokens"] / acc["invocations"],
            "versions": vers, "change_pct": change,
        })
    rows.sort(key=lambda r: (r["estimated_cost_usd"] is None,
                             -(r["estimated_cost_usd"] or 0.0), r["skill"]))
    day_rows = [
        {"day": day, "skill": skill, "version": version,
         "invocations": c["invocations"], "typed": c["typed"],
         "agent": c["agent"], "turns": c["turns"],
         "estimated_cost_usd": spend(c)}
        for (day, skill, version), c in sorted(days.items())
    ]
    return {
        "measurement": "estimated_from_tokens",
        "window_start": since or None,
        "unmatched_turns": unmatched,
        "skills": rows,
        "days": day_rows,
    }
