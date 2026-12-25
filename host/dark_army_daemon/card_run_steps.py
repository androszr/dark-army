"""The path a card's build run took, as a closed vocabulary
(`plans/2026-12-19-card-run-path-marks.md`).

A `/buildidea` run reports each check as it returns, through one channel verb
(`dark_army_report_step`); the daemon keeps each report with the time it
arrived and which session sent it (`board_run_steps_store.py`). Nothing here
is observed: like the close note, these are the run's own statements, and the
daemon vouches only for *when* and *who*. A run that reports nothing draws
nothing.

Pure: no SQLite, no daemon import, stdlib only, so the channel process and the
tests can import it. `clean` is the one gate on what may be stored — enums and
small integers, never a word anybody typed — and `run_path` composes the marks
and the one-line summary both clients draw verbatim.
"""
from __future__ import annotations

from typing import Optional

#: The checks and the two bookends. `handoff` is the pipeline's terminal step
#: and the only one that carries the ledger tally.
STEPS: tuple = ("preflight", "verify", "audit", "integration", "security",
                "repair", "handoff")
#: The checks that draw a verdict word on the summary line, in line order.
CHECKS: tuple = ("preflight", "verify", "audit", "integration", "security")
VERDICTS: tuple = ("pass", "warn", "block", "skipped")
SKIP_REASONS: tuple = ("fast_lane", "not_triggered", "budget_spent", "other")
#: `gate.sh dispatch`'s reasons, minus `initial`.
REPAIR_CAUSES: tuple = ("verify", "audit", "integration", "security")
MAX_ROUND = 9
MAX_FIGURE = 999
#: A card restarted many times keeps this many reports, newest.
MAX_ROWS_PER_CARD = 64

#: Steps that may carry a round, and the one that must.
_ROUND_OPTIONAL = ("verify", "audit")

_NAMES = {"preflight": "Plan check", "verify": "Blind verify",
          "audit": "Bug scan", "integration": "Integration review",
          "security": "Security review", "repair": "Repair round",
          "handoff": "Run handed off"}
_LINE_NAMES = {"preflight": "Preflight", "verify": "Verify", "audit": "Audit",
               "integration": "Integration", "security": "Security"}
_CAUSE_WORDS = {"verify": "blind verify", "audit": "bug scan",
                "integration": "integration review",
                "security": "security review"}
_REASON_WORDS = {"fast_lane": "short review", "not_triggered": "not triggered",
                 "budget_spent": "budget spent", "other": "other"}
JOINER = " · "


def _int_in(value, low: int, high: int) -> Optional[int]:
    """`value` as an int in `[low, high]`, else `None`. A bool is never one."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if low <= value <= high else None


def clean(fields) -> tuple:
    """`(cleaned, "")` or `(None, "<one sentence naming the field>")`.

    Anything outside the vocabulary is dropped or refused; the daemon runs
    this again on what the channel already clamped.
    """
    if not isinstance(fields, dict):
        return None, "the report was not a set of fields"
    step = fields.get("step")
    if step not in STEPS:
        return None, "step must be one of " + ", ".join(STEPS)
    out = {"step": step, "verdict": "", "round": 0, "cause": "", "reason": "",
           "repairs": None, "gate_attempts": None}
    if step == "repair":
        cause = fields.get("cause")
        if cause not in REPAIR_CAUSES:
            return None, "a repair needs a cause: " + ", ".join(REPAIR_CAUSES)
        rnd = _int_in(fields.get("round"), 1, MAX_ROUND)
        if rnd is None:
            return None, "a repair needs a round from 1 to %d" % MAX_ROUND
        out["cause"], out["round"] = cause, rnd
    else:
        verdict = fields.get("verdict")
        if verdict not in VERDICTS:
            return None, "verdict must be one of " + ", ".join(VERDICTS)
        out["verdict"] = verdict
        if verdict == "skipped":
            reason = fields.get("reason")
            out["reason"] = reason if reason in SKIP_REASONS else "other"
        if step in _ROUND_OPTIONAL and fields.get("round") is not None:
            rnd = _int_in(fields.get("round"), 1, MAX_ROUND)
            if rnd is None:
                return None, "round must be from 1 to %d" % MAX_ROUND
            out["round"] = rnd
    for key in ("repairs", "gate_attempts"):
        value = fields.get(key)
        if value is None:
            continue
        if step != "handoff":
            return None, "%s belongs only on the handoff step" % key
        figure = _int_in(value, 0, MAX_FIGURE)
        if figure is None:
            return None, "%s must be a whole number from 0 to %d" % (
                key, MAX_FIGURE)
        out[key] = figure
    return out, ""


def _plural(n: int, one: str, many: str) -> str:
    return "%d %s" % (n, one if n == 1 else many)


def _int_or_none(value) -> Optional[int]:
    return None if isinstance(value, bool) or not isinstance(value, int) \
        else value


def _round_of(row: dict) -> int:
    value = _int_or_none(row.get("round"))
    return value if value is not None else 0


def step_label(row: dict) -> str:
    """The timeline's words for one stored report."""
    step = str(row.get("step") or "")
    verdict = str(row.get("verdict") or "")
    name = _NAMES.get(step, step)
    if step == "repair":
        cause = _CAUSE_WORDS.get(str(row.get("cause") or ""), "")
        rnd = _round_of(row)
        return "%s %d (after %s)" % (name, rnd, cause) if cause \
            else "%s %d" % (name, rnd)
    if step == "handoff":
        parts = []
        repairs = _int_or_none(row.get("repairs"))
        attempts = _int_or_none(row.get("gate_attempts"))
        if repairs is not None:
            parts.append(_plural(repairs, "repair round", "repair rounds"))
        if attempts is not None:
            parts.append(_plural(attempts, "gate attempt", "gate attempts"))
        if verdict == "block":
            parts.insert(0, "left open")
        return name + (": " + JOINER.join(parts) if parts else "")
    if verdict == "skipped":
        reason = _REASON_WORDS.get(str(row.get("reason") or ""), "")
        return "%s: skipped%s" % (name, " (%s)" % reason if reason else "")
    label = "%s: %s" % (name, verdict.upper()) if verdict else name
    rnd = _round_of(row)
    return label + " (round %d)" % rnd if rnd >= 2 else label


def _verdict_word(verdict: str) -> str:
    return verdict if verdict == "skipped" else verdict.upper()


def run_path(rows) -> dict:
    """`{"marks": [...], "line": str}` for the card's newest run.

    The rows of the newest preflight's session, then the rows of the newest
    build session (the session of the newest non-preflight row), each in `ts`
    order. An earlier attempt's rows stay on the timeline but are not marked.
    """
    rows = [r for r in (rows or []) if isinstance(r, dict)
            and r.get("step") in STEPS]
    rows.sort(key=lambda r: float(r.get("ts") or 0))
    pre_sid = build_sid = None
    for r in rows:
        if r["step"] == "preflight":
            pre_sid = r.get("session_id")
        else:
            build_sid = r.get("session_id")
    pre = [r for r in rows if r["step"] == "preflight"
           and r.get("session_id") == pre_sid] if pre_sid is not None else []
    build = [r for r in rows if r["step"] != "preflight"
             and r.get("session_id") == build_sid] \
        if build_sid is not None else []
    chosen = pre + build
    if not chosen:
        return {"marks": [], "line": ""}
    marks = [{"step": r["step"],
              "verdict": "repair" if r["step"] == "repair"
              else str(r.get("verdict") or ""),
              "round": _round_of(r), "label": step_label(r)} for r in chosen]
    parts = []
    for step in CHECKS:
        got = [r for r in chosen if r["step"] == step]
        if not got:
            continue
        final = str(got[-1].get("verdict") or "")
        text = "%s %s" % (_LINE_NAMES[step], _verdict_word(final))
        blocks = sum(1 for r in got[:-1] if r.get("verdict") == "block")
        if blocks and final != "block":
            text += " after %d BLOCK" % blocks
        parts.append(text)
    handoffs = [r for r in build if r["step"] == "handoff"]
    repairs = _int_or_none(handoffs[-1].get("repairs")) if handoffs else None
    if repairs is None:
        repairs = sum(1 for r in build if r["step"] == "repair")
    if build:
        parts.append(_plural(repairs, "repair round", "repair rounds"))
    attempts = _int_or_none(handoffs[-1].get("gate_attempts")) \
        if handoffs else None
    if attempts is not None:
        parts.append(_plural(attempts, "gate attempt", "gate attempts"))
    return {"marks": marks, "line": JOINER.join(parts)}
