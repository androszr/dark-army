"""The agent list as the iPhone reads it.

The Mac window's rows carry far more than the phone decodes, so the phone's
picture gets only what `ios/BobPhone/Models.swift` reads (`lean`): an allow
list, so a new agent field does not reach the phone by itself. `news` is the
part of that list which is sent at once; the figures that move by themselves
travel on the beat (`api_server.PHONE_FIGURES_SECONDS`,
`docs/transport-contract.md`, *The figures beat*).

Pure: no I/O and no clock. Every dict handed out is new.
"""
from __future__ import annotations

import math

# `Agent.CodingKeys`. `test_phone_big_board.py` holds these to the Swift source.
KEYS = frozenset((
    "decision_episode_id", "session_id", "nickname", "name", "project",
    "provider", "branch", "stats", "metrics", "question", "trend", "questions",
    "subagents", "subagent_rows", "idle_seconds", "quiet_since", "started_at",
    "current_tool", "card_title", "local_model", "router_model", "unnamed",
    "origin_by", "origin_card", "origin_line", "model_line", "model_off_plan",
    "model_role", "handoff_line", "area", "area_line", "last_text",
    "last_summary", "last_report", "work_report", "message_queue",
    "finish_word", "with_who", "waiting_reason", "compacting_since",
    "interaction_note", "ask_note", "can_type", "can_hide", "can_dismiss",
    "finished_at", "alive", "goal_pilot", "can_stop", "can_close",
    "can_low_priority", "can_switch_local", "switch_local_offer",
    "rebuild_offered", "own_terminal", "terminal_app", "tab_gone",
    "can_terminal_input", "can_message", "channel", "reply_via",
    "reply_options",
))
# The nested decoders' own keys.
NESTED = {
    "stats": frozenset(("duration_seconds", "model")),
    "metrics": frozenset(("cost_usd", "ctx_used_pct", "exceeds_200k")),
    "trend": frozenset(("ctx_pct_per_min", "cost_usd_per_hour",
                        "output_tokens_per_min", "ctx_runway_seconds",
                        "samples")),
    "subagent_rows": frozenset(("agent_id", "subagent_type", "card_title",
                                "description", "model", "activity", "depth")),
}
# Fields the phone reads with `maybe`: a zero there means something an absent
# key does not.
MAYBE = frozenset((
    "started_at", "work_report", "message_queue", "cost_usd", "ctx_used_pct",
    "ctx_pct_per_min", "cost_usd_per_hour", "output_tokens_per_min",
    "ctx_runway_seconds",
))
_ALWAYS = frozenset(("session_id", "agent_id"))
BUCKETS = ("waiting", "running", "sleeping", "finished", "abandoned")
# `Trend.steadyBand`: a rate keeps its side of it when rounded.
_STEADY_BAND = 0.05
# News waits for these: they move by themselves.
_FIGURES = frozenset(("metrics", "trend", "current_tool"))
# And for these on a working row only: a row that stops running changes bucket,
# which is news.
_WORKING_WORDS = frozenset(("last_text", "last_summary", "subagents",
                            "subagent_rows"))


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _rounded(key: str, value):
    """`value` at the measure the phone draws it."""
    if not _number(value):
        return value
    if key == "cost_usd":
        return round(value, 2)
    if key == "ctx_used_pct":
        return int(round(value))
    if key == "ctx_runway_seconds":
        # Never down to 0: the phone would say it is full now.
        return int(value // 60) * 60 or (60 if value > 0 else 0)
    if key == "ctx_pct_per_min":
        out = round(value, 1)
        if abs(value) < _STEADY_BAND:
            return 0.0 if abs(out) >= _STEADY_BAND else out
        if abs(out) < _STEADY_BAND:
            return math.copysign(0.1, value)
        return out
    return value


def _default(key: str, value) -> bool:
    """Whether the phone reads `value` the same if the key is absent."""
    if value is None:
        return True
    if key in MAYBE or key in _ALWAYS:
        return False
    return value == "" or value == 0 or value == [] or value == {}


def _pick(row, allowed) -> dict:
    out = {}
    for key, value in row.items():
        if key not in allowed:
            continue
        nested = NESTED.get(key)
        if nested is not None:
            if key == "subagent_rows" and isinstance(value, list):
                value = [_pick(one, nested) for one in value
                         if isinstance(one, dict)]
            elif isinstance(value, dict):
                value = _pick(value, nested)
        else:
            value = _rounded(key, value)
        if not _default(key, value):
            out[key] = value
    return out


def lean(agents):
    """The agents section with only what the phone reads in its rows."""
    if not isinstance(agents, dict):
        return agents
    out = dict(agents)
    for bucket in BUCKETS:
        rows = out.get(bucket)
        if isinstance(rows, list):
            out[bucket] = [_pick(row, KEYS) if isinstance(row, dict) else row
                           for row in rows]
    return out


def news(section):
    """What of the agents section is sent at once: everything but the moving
    figures and the order inside a bucket. A field not named here is news."""
    if not isinstance(section, dict):
        return section
    out = dict(section)
    for bucket in BUCKETS:
        rows = out.get(bucket)
        if not isinstance(rows, list):
            continue
        drop = _FIGURES | _WORKING_WORDS if bucket == "running" else _FIGURES
        out[bucket] = sorted(
            ({k: v for k, v in row.items() if k not in drop}
             for row in rows if isinstance(row, dict)),
            key=lambda row: str(row.get("session_id") or ""))
    return out
