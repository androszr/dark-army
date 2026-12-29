#!/usr/bin/env python3
"""How often "Needs you" was a false alarm, from the daemon's own logs.

Reads (never writes) the rotated daemon logs, `.gz` included, and the buzz
ledger, and prints the stretch table and the buzz join the 19 Dec 2026
investigation produced, split into card runs and other sessions.

A *stretch* runs from a raised Stop or idle-Notification card to the first
event that ends it. Logs from a build with the `Needs-you ended` line read
that line; older logs are rebuilt from the hook messages. How it ended:
`finished` (the run had ended on a report), `self_resumed` (it carried on
by itself), `machine_prompt` (a helper or task reported back), `own_prompt`
(a line of Dark Army's own started a turn), `peer_prompt` (another
session's message did), `person` (a person typed or
answered), `ended`, `dismissed`, `withdrawn` (Dark Army took
its own card back), `parked`.

"By cause" counts every wait the daemon logged with its cause: false is one
that ended `self_resumed`, `machine_prompt`, `withdrawn` or `dismissed`, real
one that ended `person`, the rest undecided.
A reminder raised again with the same words (`Needs-you stands`) is counted
on its own line and is never a stretch or a false alarm.

    python3 tools/needs_you_audit.py --days 8

Stdlib only. `--logs-dir`, `--ledger` and `--projects` point it elsewhere
(the tests use that); `--no-transcripts` skips the transcript look that tells
a typed prompt from a hand-back in a log older than the `machine=1` mark.
"""
import argparse
import glob
import gzip
import json
import os
import re
import statistics
import sys
import time

HOME = os.path.expanduser("~")
DEFAULT_LOGS = os.path.join(HOME, "Library", "Logs", "DarkArmy")
DEFAULT_LEDGER = os.path.join(HOME, ".dark-army", "buzz-ledger.jsonl")
DEFAULT_PROJECTS = os.path.join(HOME, ".claude", "projects")

#: How a prompt Claude Code submits by itself opens (`protocol._MACHINE_PROMPTS`).
MACHINE_PREFIXES = ("<task-notification>", "<agent-message ",
                    "Another Claude session sent a message:")
GRACE_SECONDS = 3.0

LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \[[^\]]*\] \w+: (.*)$")
HOOK = re.compile(r"^Hook message: event=(\S*) hook=(\S*) session=(\S+)"
                  r"(?: \[([^\]]*)\])?(.*)$")
CARD_VERDICT = re.compile(r"^(Suppressing|No) (Stop|Notification) card for (\S+?) ")
HOLDING = re.compile(r"^Holding the (Stop|Notification) card for (\S+) ")
ENDED = re.compile(r"^Needs-you ended for (\S+): (\w+) after (\d+)s"
                   r"(?: cause=(\w+) row=(\w+) roster=(\w+))?")
RAISED = re.compile(r"^Needs-you raised for (\S+): cause=(\w+) row=(\w+) "
                    r"roster=(\w+)")
TOLD = re.compile(r"^Needs-you told for (\S+)")
STANDS = re.compile(r"^Needs-you stands for (\S+)")

RESUME_EVENTS = {"tool_use", "tool_done", "tool_failed", "subagent_start"}
OUTCOMES = ("finished", "self_resumed", "machine_prompt", "own_prompt",
            "peer_prompt", "person", "ended", "dismissed", "withdrawn", "parked")
FALSE_OUTCOMES = ("self_resumed", "machine_prompt", "withdrawn", "dismissed")


def _epoch(text):
    return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M:%S"))


def _open(path):
    if path.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def log_files(logs_dir):
    """Rotated logs oldest first, the live one last."""
    rotated = sorted(glob.glob(os.path.join(logs_dir, "dark-army.log.*")))
    live = os.path.join(logs_dir, "dark-army.log")
    return rotated + ([live] if os.path.exists(live) else [])


def read_lines(logs_dir, since):
    for path in log_files(logs_dir):
        try:
            with _open(path) as fh:
                for raw in fh:
                    m = LINE.match(raw.rstrip("\n"))
                    if not m:
                        continue
                    ts = _epoch(m.group(1))
                    if ts >= since:
                        yield ts, m.group(2)
        except OSError:
            continue


def _typed_by_transcript(projects, sid12, ts):
    """False when the transcript's user record at *ts* is a machine prompt;
    True otherwise, and when nothing can be read (a person, by default)."""
    for path in glob.glob(os.path.join(projects, "*", sid12 + "*.jsonl")):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    if '"user"' not in raw:
                        continue
                    try:
                        rec = json.loads(raw)
                        stamp = rec.get("timestamp") or ""
                        when = time.mktime(time.strptime(
                            stamp[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone
                    except (ValueError, TypeError, AttributeError):
                        continue
                    if abs(when - ts) > 5 and abs(when - ts - 3600) > 5:
                        continue
                    content = (rec.get("message") or {}).get("content")
                    if isinstance(content, list):
                        content = "".join(
                            b.get("text", "") for b in content
                            if isinstance(b, dict))
                    if isinstance(content, str) and content.lstrip().startswith(
                            MACHINE_PREFIXES):
                        return False
        except OSError:
            continue
    return True


def stretches(lines, projects=None):
    """The stretches in *lines* (`(ts, text)` pairs): dicts of `sid`, `tag`,
    `start`, `end`, `outcome`, `card_run`."""
    out = []
    open_ = {}      # sid12 -> {"start", "tag"}
    held = {}       # sid12 -> ts the card was held at (the new build)
    carry = {}      # sid12 -> whether the last `add` landed on an open stretch
    tags = {}

    def close(sid, ts, outcome, cause=""):
        item = open_.pop(sid, None)
        if item is None:
            return
        out.append({"sid": sid, "tag": item["tag"], "start": item["start"],
                    "end": ts, "outcome": outcome, "cause": cause,
                    "card_run": item["tag"].startswith("card-")})

    for ts, text in lines:
        m = ENDED.match(text)
        if m:
            sid, outcome, secs = m.group(1), m.group(2), int(m.group(3))
            item = open_.get(sid)
            if item is None:
                item = {"start": ts - secs, "tag": tags.get(sid, "")}
                open_[sid] = item
            item["start"] = ts - secs
            close(sid, ts, outcome, m.group(4) or "")
            held.pop(sid, None)
            continue
        m = STANDS.match(text)
        if m:
            # A reminder already announced: no alarm, so no stretch.
            open_.pop(m.group(1), None)
            carry.pop(m.group(1), None)
            held.pop(m.group(1), None)
            continue
        m = HOLDING.match(text)
        if m:
            held[m.group(2)] = ts
            continue
        m = CARD_VERDICT.match(text)
        if m:
            kind, sid = m.group(1), m.group(3)
            if carry.get(sid):
                close(sid, ts, "finished" if kind == "No" else "parked")
            else:
                open_.pop(sid, None)
            continue
        m = HOOK.match(text)
        if not m:
            continue
        event, hook, sid, tag, rest = m.groups()
        tag = tag or ""
        tags[sid] = tag
        if event == "add" and hook in ("Stop", "Notification"):
            carry[sid] = sid in open_
            if sid not in open_:
                open_[sid] = {"start": ts, "tag": tag}
            continue
        was_held = held.pop(sid, None)
        if was_held is not None:
            # The new build's card was never raised unless it lived out the
            # grace; its own `Needs-you ended` line then says how it ended.
            if ts - was_held < GRACE_SECONDS:
                open_.pop(sid, None)
                continue
        if sid not in open_:
            continue
        if event in RESUME_EVENTS:
            close(sid, ts, "self_resumed")
        elif event == "dismiss" and hook == "SessionEnd":
            close(sid, ts, "ended")
        elif event == "dismiss" and hook == "UserPromptSubmit":
            machine = "machine=1" in rest
            if (not machine and projects
                    and not _typed_by_transcript(projects, sid, ts)):
                machine = True
            close(sid, ts, "machine_prompt" if machine
                  else "peer_prompt" if "peer=1" in rest else "person")
    return out


def _pct(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def table(rows, title):
    lines = [title, "  %-15s %5s %8s %8s %8s %10s" % (
        "how it ended", "n", "median", "p90", "max", ">=3s")]
    if not rows:
        return lines + ["  (none)"]
    for outcome in OUTCOMES:
        sel = [r["end"] - r["start"] for r in rows if r["outcome"] == outcome]
        if not sel:
            continue
        lines.append("  %-15s %5d %7.0fs %7.0fs %7.0fs %10d" % (
            outcome, len(sel), statistics.median(sel), _pct(sel, 0.9),
            max(sel), sum(1 for v in sel if v >= GRACE_SECONDS)))
    person = sum(1 for r in rows if r["outcome"] == "person")
    lines.append("  total %d, a person typed in %d, ended without one: %.0f%%" % (
        len(rows), person, 100.0 * (len(rows) - person) / len(rows)))
    return lines


def buzzes(ledger, since, rows):
    """`rule=card` buzzes joined to the stretch they fell in."""
    by_sid = {}
    for r in rows:
        by_sid.setdefault(r["sid"], []).append(r)
    counts = {}
    try:
        fh = open(ledger, "r", encoding="utf-8", errors="replace")
    except OSError:
        return None
    with fh:
        for raw in fh:
            try:
                rec = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(rec, dict) or rec.get("rule") != "card":
                continue
            ts = rec.get("ts")
            if not isinstance(ts, (int, float)) or ts < since:
                continue
            sid = str(rec.get("session_id") or "")[:12]
            hit = next((r for r in by_sid.get(sid, [])
                        if r["start"] - 5 <= ts <= r["end"] + 5), None)
            key = "unmatched" if hit is None else (
                "true (a person typed)" if hit["outcome"] == "person"
                else "false (%s)" % hit["outcome"])
            counts[key] = counts.get(key, 0) + 1
    return counts


def released_holds(lines):
    """`(cards raised when Dark Army lost sight of a session's work, those
    whose session then went on by itself)`: each raise is judged by the next
    `Needs-you ended` line of its session."""
    raised = alone = 0
    waiting = set()
    for _ts, text in lines:
        if text.startswith("Raising the held "):
            raised += 1
            waiting.add(text.rpartition(" card for ")[2][:12])
            continue
        m = ENDED.match(text)
        if m and m.group(1)[:12] in waiting:
            waiting.discard(m.group(1)[:12])
            alone += m.group(2) in ("machine_prompt", "self_resumed",
                                    "withdrawn")
    return raised, alone


def waits(lines):
    """Every wait logged with its cause: dicts of `cause`, `row`, `roster`,
    `outcome` ("" while open) and `told` (briefings that carried it)."""
    out, open_ = [], {}
    for _ts, text in lines:
        m = RAISED.match(text)
        if m:
            sid, cause, row, roster = m.groups()
            open_[sid] = {"cause": cause, "row": row, "roster": roster,
                          "outcome": "", "told": 0}
            out.append(open_[sid])
            continue
        m = TOLD.match(text)
        if m:
            if m.group(1) in open_:
                open_[m.group(1)]["told"] += 1
            continue
        m = ENDED.match(text)
        if m and m.group(1) in open_:
            open_.pop(m.group(1))["outcome"] = m.group(2)
    return out


def by_cause(lines, rows):
    found = waits(lines)
    out = ["By cause", "  %-15s %6s %6s %6s %9s %10s" % (
        "cause", "raised", "false", "real", "undecided", "told again")]
    if not found:
        out.append("  (none)")
    for cause in sorted({w["cause"] for w in found}):
        sel = [w for w in found if w["cause"] == cause]
        false = sum(1 for w in sel if w["outcome"] in FALSE_OUTCOMES)
        real = sum(1 for w in sel if w["outcome"] == "person")
        out.append("  %-15s %6d %6d %6d %9d %10d" % (
            cause, len(sel), false, real, len(sel) - false - real,
            sum(1 for w in sel if w["told"] > 1)))
    out.append("Needs-you stands: %d"
               % sum(1 for _ts, text in lines if STANDS.match(text)))
    unrecorded = sum(1 for r in rows
                     if not r.get("cause") and r["outcome"] != "parked")
    if unrecorded:
        out.append("  cause not recorded: %d" % unrecorded)
    seen = {}
    for w in found:
        key = (w["cause"], w["roster"], w["outcome"] or "open")
        seen[key] = seen.get(key, 0) + 1
    if seen:
        out += ["", "The roster's word at the raise, by cause and ending"]
        out += ["  %-15s %-8s %-14s %4d" % (key + (seen[key],))
                for key in sorted(seen)]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--logs-dir", default=DEFAULT_LOGS)
    ap.add_argument("--ledger", default=DEFAULT_LEDGER)
    ap.add_argument("--projects", default=DEFAULT_PROJECTS)
    ap.add_argument("--no-transcripts", action="store_true")
    args = ap.parse_args(argv)
    since = time.time() - args.days * 86400.0
    lines = list(read_lines(args.logs_dir, since))
    rows = stretches(lines,
                     None if args.no_transcripts else args.projects)
    print("Needs-you stretches, last %g days (%d logs)" % (
        args.days, len(log_files(args.logs_dir))))
    print()
    for line in table([r for r in rows if r["card_run"]], "Card runs"):
        print(line)
    print()
    for line in table([r for r in rows if not r["card_run"]], "Other sessions"):
        print(line)
    print()
    for line in by_cause(lines, rows):
        print(line)
    print()
    print("Raised by a released hold: %d, went on by itself %d" % (
        released_holds(lines)))
    print()
    counts = buzzes(args.ledger, since, rows)
    if counts is None:
        print("Phone buzzes (rule=card): no ledger at %s" % args.ledger)
    else:
        print("Phone buzzes (rule=card), by what the run did next")
        for key in sorted(counts):
            print("  %-28s %5d" % (key, counts[key]))
        if not counts:
            print("  (none)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
