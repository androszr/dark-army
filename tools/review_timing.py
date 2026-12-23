#!/usr/bin/env python3
"""How long the Review & merge helpers took, and how they ran the host suite.

A Review & merge helper is a Claude session opened in a card's folder,
`<checkout>/.worktrees/card-<id>`, whose first message is the daemon's
`dispatch.REVIEW_MERGE_PREAMBLE`. Its transcript is the only record of how it
ran a suite. This reads those transcripts, on every account
(`~/.claude*/projects`), for the cards that were merged, and reports per card:

- **minutes** — first to last timestamp of the helper's session, summed over
  its rounds (the answer itself is often missing: the terminal closes on it).
- **whole runs** — `pytest` commands over the whole host suite: no test file,
  no `-k` or `-m` filter, no shell variable among the arguments. A command is
  counted when it was written, so one that only waited for its turn counts.
- **in one process** — the whole runs without `-n`.
- **lock wait** — the `suite lock: acquired … after` and `gave up after`
  lines its commands printed, each counted once, so it is "at least".

A card counts as merged when the event log holds a `card_merged` line at or
after the review's start, or the checkout's main line holds its
`Merge card/<id>:` commit from then on (the event log keeps one day).

The verdict: MET is a median review of at most 10 minutes and no one-process
run, over `--last` merged cards. Exit 0 MET, 1 NOT MET, 2 TOO FEW.

`--landing` answers the other question: how long from the press that called a
card ready to its merge. It reads the `card_merged` lines of the event log
(which keeps a day) and the `landing timing:` lines of the app's log (which
keeps a week), takes the newest `--last` merges of this checkout, and prints
the median and average of ready to merged, the landings' own length and the
timed merges with no passed check before them; a merge with no ready time
(older than this measure, or already on the main line) is left out. MET is a
median of at most 13 minutes, an average of at most 16 and no unchecked merge;
the same exit codes.

Read-only and stdlib-only. It globs one encoded prefix inside each
`--claude-root`, prints no command, title or message text and writes nothing.

    python3 tools/review_timing.py
    python3 tools/review_timing.py --last 24 --until 2026-12-22T19:55
    python3 tools/review_timing.py --landing --last 20
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import gzip
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

#: The start of `dispatch.REVIEW_MERGE_PREAMBLE` (a test pins them equal). The
#: plain review's preamble parts from it at the next character.
OPENING = ("You are reviewing one Dark Army board card's branch, fixing what "
           "the")

MAX_MINUTES = 10
LAST = 20
#: `--landing`: ready to merged.
MAX_MEDIAN_READY_SECONDS = 13 * 60
MAX_AVERAGE_READY_SECONDS = 16 * 60
#: One merge reported by both the diary and the app's log lands this close.
SAME_MERGE_SECONDS = 120.0
_LANDING_LINE = re.compile(
    r"landing timing: card=([0-9a-f]{1,32}) at=(\d+) ready_seconds=(-?\d+) "
    r"review_seconds=(-?\d+) landing_seconds=(\d+) check=(passed|none)")

SHELLS = ("sh", "bash", "zsh")
#: Words that run the words after them.
PREFIXES = ("do", "then", "else", "if", "elif", "while", "until", "!", "{",
            "time", "nohup", "caffeinate", "env", "exec", "nice", "timeout")
#: pytest options whose value is the next word.
VALUED = frozenset((
    "-n", "-p", "-k", "-m", "-o", "-c", "-W", "-r", "--numprocesses",
    "--timeout", "--durations", "--maxfail", "--tb", "--rootdir", "--ignore",
    "--deselect", "--basetemp", "--junitxml", "--color", "--dist",
    "--confcutdir", "--log-level"))
#: Options that make a run something other than the whole suite.
NARROWING = frozenset((
    "-k", "-m", "--co", "--collect-only", "--version", "--help", "-h", "--lf",
    "--last-failed", "--fixtures", "--markers"))
#: Positional arguments that still mean the whole host suite.
WHOLE_PATHS = (".", "tests", "host", "host/tests")

_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.DOTALL)
_WAIT = re.compile(
    r"^suite lock: (?:acquired \([^)\n]*\)|gave up) after (\d+)m (\d+)s.*$",
    re.MULTILINE)
_MERGE_SUBJECT = re.compile(r"^Merge card/([0-9a-f]{8})\b")
_OPERATORS = ";&|()<>\n"


# --- one shell command --------------------------------------------------------

def segments(command: str) -> list:
    """`command` as a list of simple commands, each a list of words. Quotes
    hold a word together; comments, heredoc bodies and redirections are
    dropped."""
    text = command.replace("\\\n", " ")
    out: list = []
    words: list = []
    word = None
    heredocs: list = []
    redirect = ""            # the operator whose target is the next word
    i, size = 0, len(text)

    def end_word():
        nonlocal word, redirect
        if word is None:
            return
        if redirect == "<<":
            heredocs.append(word.lstrip("-"))
        elif not redirect:
            words.append(word)
        word, redirect = None, ""

    def end_segment():
        nonlocal words
        end_word()
        if words:
            out.append(words)
        words = []

    while i < size:
        char = text[i]
        if char in "'\"":
            j = i + 1
            piece = []
            while j < size and text[j] != char:
                if char == '"' and text[j] == "\\" and j + 1 < size:
                    j += 1
                piece.append(text[j])
                j += 1
            word = (word or "") + "".join(piece)
            i = j + 1
        elif char == "\\" and i + 1 < size:
            word = (word or "") + text[i + 1]
            i += 2
        elif char == "#" and word is None:
            while i < size and text[i] != "\n":
                i += 1
        elif char in " \t\r":
            end_word()
            i += 1
        elif char in "<>" or (char == "&" and text[i + 1:i + 2] == ">"):
            if word is not None and word.isdigit():
                word = None          # the `2` of `2>&1`
            end_word()
            j = i
            while j < size and text[j] in "<>&":
                j += 1
            operator = text[i:j]
            redirect = "<<" if operator == "<<" else operator
            i = j
        elif char == "\n":
            end_segment()
            i += 1
            while heredocs:
                delimiter = heredocs.pop(0)
                while i < size:
                    stop = text.find("\n", i)
                    stop = size if stop < 0 else stop
                    line, i = text[i:stop], stop + 1
                    if line.strip() == delimiter:
                        break
        elif char in _OPERATORS:
            end_segment()
            i += 1
        else:
            word = (word or "") + char
            i += 1
    end_segment()
    return out


def _is_whole(args: list) -> "tuple[bool, bool]":
    """`(whole host suite, in one process)` for the arguments after pytest."""
    if any("$" in a or "`" in a for a in args):
        return False, False
    workers = ""
    i = 0
    while i < len(args):
        arg = args[i]
        name, equals, value = arg.partition("=")
        if name in NARROWING or (arg[:2] in ("-k", "-m") and len(arg) > 2):
            return False, False
        if name in VALUED:
            if not equals:
                i += 1
                value = args[i] if i < len(args) else ""
            if name in ("-n", "--numprocesses"):
                workers = value
        elif arg.startswith("-n") and len(arg) > 2:
            workers = arg[2:]
        elif not arg.startswith("-"):
            path = arg.rstrip("/") or "."
            if not (path in WHOLE_PATHS or path.endswith("/host")
                    or path.endswith("/host/tests")):
                return False, False
        i += 1
    return True, workers in ("", "0")


def host_runs(command: str, variables: "dict | None" = None,
              depth: int = 0) -> "tuple[int, int]":
    """`(whole host runs, of which in one process)` that `command` asks for."""
    variables = dict(variables or {})
    whole = single = 0
    for words in segments(command):
        while words:
            assigned = _ASSIGNMENT.match(words[0])
            if assigned:
                variables[assigned.group(1)] = assigned.group(2)
            elif words[0] not in PREFIXES and not (
                    words[0].startswith("-") or words[0].isdigit()):
                break
            words = words[1:]
        if not words:
            continue
        head = words[0]
        if head.startswith("$"):
            head = variables.get(head.strip("${}"), head)
        base = os.path.basename(head)
        inner = None
        rest: list = []
        if base in SHELLS:
            for i, word in enumerate(words[1:-1], start=1):
                if word.startswith("-") and word.endswith("c"):
                    inner = words[i + 1]
                    break
            else:
                rest = words[1:]
        elif (base in ("gate.sh", "low-priority.sh", "uv")
              or any(w.endswith("suite_lock.py") for w in words[:2])):
            if "--" in words:
                rest = words[words.index("--") + 1:]
            else:
                rest = words[1:]
        if depth < 4 and (inner is not None or rest):
            if inner is None:
                inner = " ".join(_quoted(w) for w in rest)
            more = host_runs(inner, variables, depth + 1)
            whole += more[0]
            single += more[1]
            continue
        args = None
        if base in ("pytest", "py.test"):
            args = words[1:]
        elif (words[1:3] == ["-m", "pytest"]
              and (base.startswith("python") or head.startswith("$"))):
            args = words[3:]
        if args is not None:
            is_whole, one = _is_whole(args)
            whole += is_whole
            single += is_whole and one
    return whole, single


def _quoted(word: str) -> str:
    """`word` written so `segments` reads it back as one word."""
    if word and not any(c in word for c in " \t\r\n'\"\\#" + _OPERATORS):
        return word
    return "'" + word.replace("'", "'\"'\"'") + "'"


# --- one transcript -----------------------------------------------------------

def encode(path: str) -> str:
    """Claude Code's folder name for a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def _records(path: Path):
    try:
        with open(path, "rb") as fh:
            for raw in fh:
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    yield record
    except OSError:
        return


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text", "")) for b in content
                         if isinstance(b, dict))
    return ""


def _time(value) -> "float | None":
    try:
        when = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return when.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def scan(path: Path) -> "dict | None":
    """One Review & merge session, or None for any other transcript."""
    opened = False
    stamps: list = []
    calls: dict = {}                 # tool_use id -> (whole, single)
    waits: dict = {}                 # the printed line -> seconds
    for record in _records(path):
        kind = record.get("type")
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not opened and kind == "user" and not record.get("isMeta"):
            if not _text_of(content).startswith(OPENING):
                return None
            opened = True
        stamp = _time(record.get("timestamp"))
        if stamp is not None:
            stamps.append(stamp)
        if not isinstance(content, (list, str)):
            continue
        blocks = content if isinstance(content, list) else []
        if kind == "assistant":
            for block in blocks:
                if (not isinstance(block, dict)
                        or block.get("type") != "tool_use"
                        or block.get("name") != "Bash"):
                    continue
                params = block.get("input")
                if not isinstance(params, dict):
                    continue
                tid = str(block.get("id") or "")
                if tid and tid not in calls:
                    calls[tid] = host_runs(str(params.get("command") or ""))
        elif kind in ("user", "attachment"):
            texts = [content] if isinstance(content, str) else [
                _text_of(b.get("content")) for b in blocks
                if isinstance(b, dict) and b.get("type") == "tool_result"]
            for text in texts:
                for found in _WAIT.finditer(text):
                    waits[found.group(0)] = (int(found.group(1)) * 60
                                             + int(found.group(2)))
    if not opened or not stamps:
        return None
    return {"start": min(stamps), "seconds": max(stamps) - min(stamps),
            "calls": calls, "waits": waits}


# --- which cards were merged --------------------------------------------------

def event_merges(event_log: Path) -> dict:
    """`{card id's first eight: [merge times]}` from the event log."""
    merges: dict = {}
    for record in _records(event_log):
        if record.get("kind") != "card_merged":
            continue
        card = str(record.get("card_id") or "")[:8]
        ts = record.get("ts")
        if card and isinstance(ts, (int, float)):
            merges.setdefault(card, []).append(float(ts))
    return merges


def git_merges(checkout: str) -> dict:
    """The same, from the main line's `Merge card/<id>:` commits."""
    for ref in ("main", "HEAD"):
        try:
            done = subprocess.run(
                ["git", "-C", checkout, "log", ref, "--merges",
                 "--format=%ct%x09%s"],
                capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return {}
        if done.returncode:
            continue
        merges: dict = {}
        for line in done.stdout.splitlines():
            ts, _, subject = line.partition("\t")
            found = _MERGE_SUBJECT.match(subject)
            if found and ts.isdigit():
                merges.setdefault(found.group(1), []).append(float(ts))
        return merges
    return {}


# --- the report ---------------------------------------------------------------

def collect(checkout: str, roots: list, event_log: Path,
            since: "float | None", until: "float | None", last: int) -> list:
    """One row a merged card, oldest first, the newest `last` of them."""
    merges = git_merges(checkout)
    for card, times in event_merges(event_log).items():
        merges.setdefault(card, []).extend(times)
    sessions: dict = {}              # (card, file name) -> the fuller copy
    for root in roots:
        prefix = str(Path(root) / encode(checkout.rstrip("/")
                                         + "/.worktrees/card-"))
        for path in sorted(glob.glob(glob.escape(prefix) + "*/*.jsonl")):
            card = path[len(prefix):].split(os.sep)[0][:8]
            if card not in merges:
                continue
            found = scan(Path(path))
            if found is None:
                continue
            start = found["start"]
            if ((since is not None and start < since)
                    or (until is not None and start > until)
                    # git stamps whole seconds, so allow the one it cut off
                    or not any(t >= start - 1 for t in merges[card])):
                continue
            key = (card, os.path.basename(path))
            if key not in sessions or found["seconds"] > sessions[key]["seconds"]:
                sessions[key] = found
    cards: dict = {}
    for (card, _), found in sessions.items():
        row = cards.setdefault(card, {"card": card, "start": found["start"],
                                      "seconds": 0.0, "calls": {}, "waits": {}})
        row["start"] = min(row["start"], found["start"])
        row["seconds"] += found["seconds"]
        row["calls"].update(found["calls"])
        row["waits"].update(found["waits"])
    rows = []
    for row in sorted(cards.values(), key=lambda r: (r["start"], r["card"])):
        rows.append({
            "card": row["card"], "start": row["start"],
            "minutes": row["seconds"] / 60,
            "runs": sum(c[0] for c in row["calls"].values()),
            "single": sum(c[1] for c in row["calls"].values()),
            "wait": sum(row["waits"].values())})
    return rows[-last:] if last > 0 else []


def verdict(rows: list, want: int) -> "tuple[str, int]":
    """The last line and the exit code."""
    count = f"({len(rows)} of {want})"
    if not rows or len(rows) < want:
        return f"review timing: TOO FEW {count}", 2
    median = statistics.median(r["minutes"] for r in rows)
    if median <= MAX_MINUTES and not any(r["single"] for r in rows):
        return f"review timing: MET {count}", 0
    return f"review timing: NOT MET {count}", 1


# --- ready to merged ----------------------------------------------------------

def diary_landings(event_log: Path, project: str) -> list:
    """This project's merges in the diary, each with whether a passed check of
    the same card came before it."""
    rows: list = []
    checks: dict = {}                # card -> the check still unspent
    for record in _records(event_log):
        card = str(record.get("card_id") or "")[:8]
        detail = record.get("detail")
        detail = detail if isinstance(detail, dict) else {}
        ts = record.get("ts")
        if not card or not isinstance(ts, (int, float)):
            continue
        if record.get("kind") == "card_merge_check":
            checks[card] = detail
        elif record.get("kind") == "card_merged" \
                and str(record.get("project") or "") == project:
            check = checks.pop(card, {})
            ready = detail.get("ready_seconds")
            rows.append({
                "card": card, "at": float(ts),
                "ready": float(ready)
                if isinstance(ready, (int, float)) else None,
                "landing": float(check["duration_seconds"])
                if isinstance(check.get("duration_seconds"), (int, float))
                else None,
                "checked": check.get("status") == "passed"})
    return rows


def log_landings(logs: list) -> list:
    """The app's own `landing timing:` lines, plain or gzipped."""
    rows: list = []
    for path in logs:
        try:
            opener = gzip.open if str(path).endswith(".gz") else open
            with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    found = _LANDING_LINE.search(line)
                    if not found:
                        continue
                    ready = int(found.group(3))
                    rows.append({
                        "card": found.group(1), "at": float(found.group(2)),
                        "ready": float(ready) if ready >= 0 else None,
                        "landing": float(found.group(5)),
                        "checked": found.group(6) == "passed"})
        except (OSError, EOFError):
            continue
    return rows


def landings(event_log: Path, logs: list, project: str,
             since: "float | None", until: "float | None", last: int) -> tuple:
    """`(the newest `last` timed merges, those of them with no passed
    check)`. A merge with no ready time (before this measure, or nothing
    moved) is neither timed nor counted."""
    merged: list = log_landings(logs)
    for row in diary_landings(event_log, project):
        if not any(r["card"] == row["card"]
                   and abs(r["at"] - row["at"]) <= SAME_MERGE_SECONDS
                   for r in merged):
            merged.append(row)
    merged = sorted(
        (r for r in merged
         if (since is None or r["at"] >= since)
         and (until is None or r["at"] <= until)), key=lambda r: r["at"])
    timed = [r for r in merged if r["ready"] is not None]
    timed = timed[-last:] if last > 0 else []
    unchecked = [r for r in timed if not r["checked"]]
    return timed, unchecked


def landing_verdict(rows: list, unchecked: list, want: int) -> "tuple[str, int]":
    count = f"({len(rows)} of {want})"
    if unchecked:
        return f"landing timing: NOT MET {count}", 1
    if not rows or len(rows) < want:
        return f"landing timing: TOO FEW {count}", 2
    ready = [r["ready"] for r in rows]
    if statistics.median(ready) <= MAX_MEDIAN_READY_SECONDS \
            and statistics.mean(ready) <= MAX_AVERAGE_READY_SECONDS:
        return f"landing timing: MET {count}", 0
    return f"landing timing: NOT MET {count}", 1


def render_landings(rows: list, unchecked: list, want: int) -> str:
    out = []
    for r in rows:
        when = dt.datetime.fromtimestamp(r["at"]).strftime("%Y-%m-%d %H:%M")
        length = "" if r["landing"] is None \
            else f"  landing {_span(r['landing'])}"
        out.append(f"{r['card']}  {when}  ready to merged "
                   f"{_span(r['ready'])}{length}"
                   f"{'' if r['checked'] else '  NO PASSED CHECK'}")
    if rows:
        ready = [r["ready"] for r in rows]
        out.append(
            f"ready to merged: median {statistics.median(ready) / 60:.1f} "
            f"min, average {statistics.mean(ready) / 60:.1f} min")
        lengths = [r["landing"] for r in rows if r["landing"] is not None]
        if lengths:
            out.append(f"median landing {_span(statistics.median(lengths))}")
    out.append(f"merges with no passed check before them: {len(unchecked)}")
    out.append(landing_verdict(rows, unchecked, want)[0])
    return "\n".join(out)


def _span(seconds: float) -> str:
    return "%dm %ds" % (int(seconds) // 60, int(seconds) % 60)


def render(rows: list, want: int) -> str:
    out = []
    for r in rows:
        when = dt.datetime.fromtimestamp(r["start"]).strftime("%Y-%m-%d %H:%M")
        out.append(f"{r['card']}  {when}  {r['minutes']:.1f} min  "
                   f"{r['runs']} whole runs  {r['single']} in one process  "
                   f"lock wait at least {_span(r['wait'])}")
    if rows:
        out.append(
            f"median review {statistics.median(r['minutes'] for r in rows):.1f}"
            f" min; median lock wait at least "
            f"{_span(statistics.median(r['wait'] for r in rows))}")
        out.append(
            f"whole host runs {sum(r['runs'] for r in rows)}, in one process "
            f"{sum(r['single'] for r in rows)}; reviews with a one-process run "
            f"{sum(1 for r in rows if r['single'])} of {len(rows)}")
    out.append(verdict(rows, want)[0])
    return "\n".join(out)


def _default_checkout() -> str:
    here = Path(__file__).resolve().parents[1]
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=here, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return str(here)
    return str(Path(common).parent)


def _when(value: str) -> float:
    when = _time(value)
    if when is None:
        raise argparse.ArgumentTypeError(f"not an ISO time: {value}")
    return when


def main(argv: "list | None" = None) -> int:
    parser = argparse.ArgumentParser(
        prog="review_timing.py",
        description="Time the recent Review & merge helpers.")
    parser.add_argument("--last", type=int, default=LAST,
                        help="how many merged cards (default 20)")
    parser.add_argument("--since", type=_when,
                        help="reviews started at or after this ISO time")
    parser.add_argument("--until", type=_when,
                        help="reviews started at or before this ISO time")
    parser.add_argument("--checkout", default=None,
                        help="the project's main checkout")
    parser.add_argument("--claude-root", action="append", default=[],
                        help="a projects folder (repeatable; default every "
                             "~/.claude*/projects)")
    parser.add_argument("--event-log", default=None)
    parser.add_argument("--landing", action="store_true",
                        help="ready to merged, and unchecked merges")
    parser.add_argument("--app-log", action="append", default=None,
                        help="an app log for --landing (repeatable; default "
                             "~/Library/Logs/DarkArmy/dark-army.log*)")
    parser.add_argument("--project", default=None,
                        help="the project's name in the event log (default "
                             "the checkout's folder name)")
    args = parser.parse_args(argv)
    checkout = os.path.abspath(args.checkout) if args.checkout \
        else _default_checkout()
    roots = args.claude_root or sorted(
        glob.glob(os.path.expanduser("~/.claude*/projects")))
    event_log = Path(args.event_log or os.path.expanduser(
        "~/.dark-army/event-log.jsonl"))
    if args.landing:
        logs = args.app_log if args.app_log is not None else sorted(glob.glob(
            os.path.expanduser("~/Library/Logs/DarkArmy/dark-army.log*")))
        rows, unchecked = landings(
            event_log, logs, args.project or os.path.basename(checkout),
            args.since, args.until, args.last)
        print(render_landings(rows, unchecked, args.last))
        return landing_verdict(rows, unchecked, args.last)[1]
    rows = collect(checkout, roots, event_log, args.since, args.until,
                   args.last)
    print(render(rows, args.last))
    return verdict(rows, args.last)[1]


if __name__ == "__main__":
    sys.exit(main())
