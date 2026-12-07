#!/usr/bin/env python3
"""Count how often card runs poll a long command instead of waiting on it.

A card run works in `<checkout>/.worktrees/card-<id>`, and Claude Code keeps
its transcripts in `~/.claude/projects/<encoded folder>/`: one
`<session>.jsonl` per main session and `<session>/subagents/agent-<id>.jsonl`
per subagent, beside an `agent-<id>.meta.json` whose `agentType` names the
role. This tool reads those transcripts (and any Codex rollouts whose `cwd`
is a card folder) and counts **poll turns** — shell calls an agent spent
checking on a command instead of waiting for it:

1. *sleep-then-check* — `sleep N; <another command>` (after an optional
   leading `cd … &&` / `;`); an in-shell `until|while|for … do … sleep …
   done` loop is one blocking call, reported as `inshell_waits`, never
   counted — not even when it reads a background task's output.
2. *early peek* (Claude) — a shell command naming a background task's
   output file, or a `BashOutput` / `TaskOutput` call naming its id, after
   the harness announced the launch and before the task's `<task-id>` came
   back on a user or attachment record (a notice delivered mid-turn rides an
   `attachment` record). A task whose notice never arrives keeps counting.
3. *timeout rerun* — the same whitespace-normalised command again within the
   next three shell calls after a result reporting a timeout.
4. *repeat status read* (Codex only, which has no completion notice) — the
   same read-only command (`tail`, `cat`, `ls`, `ps`, `pgrep`, `gh`,
   `git status`) issued again on the very next shell call.

Each `tool_use` is counted once, by id: Claude Code writes the same call on
more than one record. The verdict is against a threshold fixed in
`plans/2026-12-06-agents-wait-not-poll.md` before the count was made: at
least 20 Claude card-run transcripts in the window, then PROVEN when poll
turns are at least 3% of all Claude shell calls, or at least 10% of runs
carry 3 or more. Codex figures are printed beside and never move it.

Read-only and stdlib-only. It globs one encoded prefix inside
`--claude-root` and walks only `--codex-root`; it never walks from `~`.
Nothing is written except where `--json` points, and no command is printed
beyond 80 characters, nor any tool result body.

    python3 tools/poll_audit.py
    python3 tools/poll_audit.py --since 2026-11-01 --json out.json
    python3 tools/poll_audit.py --checkout /path/to/checkout \\
        --claude-root ~/.claude/projects --codex-root ~/.codex/sessions
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The harness's own sentences, the same shapes `background_watch` reads
# (`host/dark_army_daemon/background_watch.py`; a test pins them equal).
LAUNCH = re.compile(
    r"Command running in background with ID: ([A-Za-z0-9_-]+)\. "
    r"Output is being written to: (\S+?)\.?(?:\s|$)")
NOTIFIED = re.compile(rb"<task-id>([A-Za-z0-9_-]+)</task-id>")

# The pre-registered bar (the plan, *Threshold*). Never moved after a count.
MIN_RUNS = 20
CALL_SHARE_PCT = 3          # poll turns as a share of all shell calls
RUN_SHARE_PCT = 10          # share of runs carrying HEAVY_POLLS or more
HEAVY_POLLS = 3

RERUN_WINDOW = 3
TIMEOUT_PHRASES = ("Command timed out", "timed out after")
READ_ONLY_HEADS = ("tail", "cat", "ls", "ps", "pgrep", "gh")
PEEK_TOOLS = ("BashOutput", "TaskOutput")
PEEK_KEYS = ("bash_id", "task_id", "shell_id", "id")
CODEX_SHELL_NAMES = ("shell", "shell_command", "exec_command", "local_shell",
                     "container.exec")
CATEGORIES = ("sleep_then_check", "early_peek", "timeout_rerun",
              "repeat_status_read")
SHOWN_CHARS = 80

_LEADING_CD = re.compile(r"^\s*cd\s+[^;&|]*?\s*(?:&&|;)\s*")
_SLEEP_THEN = re.compile(r"^sleep\s+\d+(?:\.\d+)?[smhd]?\s*(?:;|&&)\s*\S")
_INSHELL_WAIT = re.compile(r"\b(?:until|while|for)\b.*?\bdo\b.*?\bsleep\b.*?\bdone\b",
                           re.DOTALL)


def encode(path: str) -> str:
    """Claude Code's folder name for a working directory."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def normalise(command: str) -> str:
    return " ".join(command.split())


def shown(command: str) -> str:
    flat = normalise(command)
    return flat if len(flat) <= SHOWN_CHARS else flat[:SHOWN_CHARS - 1] + "…"


def is_inshell_wait(command: str) -> bool:
    return bool(_INSHELL_WAIT.search(command))


def is_sleep_then_check(command: str) -> bool:
    if is_inshell_wait(command):
        return False
    rest = command.strip()
    while True:
        m = _LEADING_CD.match(rest)
        if not m:
            break
        rest = rest[m.end():]
    return bool(_SLEEP_THEN.match(rest))


def is_read_only(command: str) -> bool:
    words = normalise(command).split(" ")
    if not words or not words[0]:
        return False
    if words[0] in READ_ONLY_HEADS:
        return True
    return words[:2] == ["git", "status"]


def reports_timeout(text: str) -> bool:
    return any(phrase in text for phrase in TIMEOUT_PHRASES)


def verdict(runs: int, calls: int, polls: int, heavy_runs: int) -> str:
    """The verdict line against the pre-registered bar."""
    if runs < MIN_RUNS:
        return f"VERDICT: NOT PROVEN (too few runs: {runs})"
    by_calls = calls > 0 and polls * 100 >= CALL_SHARE_PCT * calls
    by_runs = heavy_runs * 100 >= RUN_SHARE_PCT * runs
    return "VERDICT: PROVEN" if (by_calls or by_runs) else "VERDICT: NOT PROVEN"


# --- one transcript ---------------------------------------------------------

def _new_run(folder: str, role: str, provider: str, name: str) -> dict:
    return {"folder": folder, "role": role, "provider": provider, "file": name,
            "shell_calls": 0, "poll_turns": 0, "inshell_waits": 0,
            "by_category": {c: 0 for c in CATEGORIES}, "first_poll": ""}


def _count(run: dict, category: str, command: str) -> None:
    run["poll_turns"] += 1
    run["by_category"][category] += 1
    if not run["first_poll"]:
        run["first_poll"] = shown(command)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(b.get("text", "")) for b in content
                         if isinstance(b, dict))
    return ""


def _records(path: Path):
    try:
        with open(path, "rb") as fh:
            for raw in fh:
                try:
                    record = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    yield raw, record
    except OSError:
        return


def _apply_timeout_reruns(run: dict, calls: list, counted: set) -> None:
    """`calls`: `[(id, normalised command, timed_out)]` in order."""
    for i, (_, command, timed_out) in enumerate(calls):
        if not timed_out:
            continue
        for later_id, later, _ in calls[i + 1:i + 1 + RERUN_WINDOW]:
            if later == command:
                if later_id not in counted:
                    counted.add(later_id)
                    _count(run, "timeout_rerun", later)
                break


def scan_claude(path: Path, folder: str, role: str) -> dict:
    run = _new_run(folder, role, "claude", path.name)
    seen: set = set()
    counted: set = set()
    pending: dict = {}             # task id -> output path
    calls: list = []               # [id, normalised command, timed_out]
    index: dict = {}               # tool_use id -> position in calls
    for raw, record in _records(path):
        kind = record.get("type")
        message = record.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if kind == "assistant" and isinstance(content, list):
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                tid = str(block.get("id") or "")
                if not tid or tid in seen:
                    continue
                seen.add(tid)
                name = block.get("name")
                params = block.get("input") if isinstance(block.get("input"), dict) else {}
                if name == "Bash":
                    command = str(params.get("command") or "")
                    run["shell_calls"] += 1
                    index[tid] = len(calls)
                    calls.append([tid, normalise(command), False])
                    if is_inshell_wait(command):
                        run["inshell_waits"] += 1
                    if is_sleep_then_check(command):
                        counted.add(tid)
                        _count(run, "sleep_then_check", command)
                    elif not is_inshell_wait(command) and any(
                            f"{task}.output" in command or out in command
                            for task, out in pending.items()):
                        counted.add(tid)
                        _count(run, "early_peek", command)
                elif name in PEEK_TOOLS:
                    named = {str(params.get(k)) for k in PEEK_KEYS if params.get(k)}
                    if named & set(pending):
                        counted.add(tid)
                        _count(run, "early_peek", f"{name} {' '.join(sorted(named))}")
        elif kind in ("user", "attachment"):
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    text = _text_of(block.get("content"))
                    m = LAUNCH.match(text)
                    if m:
                        pending[m.group(1)] = m.group(2)
                    at = index.get(str(block.get("tool_use_id") or ""))
                    if at is not None and reports_timeout(text):
                        calls[at][2] = True
            if b"task-id>" in raw:
                for m in NOTIFIED.finditer(raw):
                    pending.pop(m.group(1).decode("ascii", "replace"), None)
    _apply_timeout_reruns(run, [tuple(c) for c in calls], counted)
    return run


def _codex_command(arguments) -> str:
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            return ""
    if not isinstance(arguments, dict):
        return ""
    command = arguments.get("command", arguments.get("cmd"))
    if isinstance(command, list):
        words = [str(w) for w in command]
        if len(words) >= 3 and words[1] in ("-lc", "-c"):
            return words[-1]
        return " ".join(words)
    return str(command or "")


def codex_cwd(path: Path) -> str:
    for _, record in _records(path):
        if record.get("type") == "session_meta":
            payload = record.get("payload")
            if isinstance(payload, dict):
                return str(payload.get("cwd") or "")
            return ""
    return ""


def scan_codex(path: Path, folder: str) -> dict:
    run = _new_run(folder, "codex", "codex", path.name)
    seen: set = set()
    counted: set = set()
    calls: list = []
    index: dict = {}
    previous = ""
    for _, record in _records(path):
        payload = record.get("payload")
        if record.get("type") != "response_item" or not isinstance(payload, dict):
            continue
        kind = payload.get("type")
        if kind == "function_call" and payload.get("name") in CODEX_SHELL_NAMES:
            cid = str(payload.get("call_id") or payload.get("id") or "")
            if not cid or cid in seen:
                continue
            seen.add(cid)
            command = _codex_command(payload.get("arguments"))
            if not command:
                continue
            flat = normalise(command)
            run["shell_calls"] += 1
            index[cid] = len(calls)
            calls.append([cid, flat, False])
            if is_inshell_wait(command):
                run["inshell_waits"] += 1
            if is_sleep_then_check(command):
                counted.add(cid)
                _count(run, "sleep_then_check", command)
            elif flat == previous and is_read_only(command):
                counted.add(cid)
                _count(run, "repeat_status_read", command)
            previous = flat
        elif kind == "function_call_output":
            at = index.get(str(payload.get("call_id") or ""))
            output = payload.get("output")
            text = output if isinstance(output, str) else json.dumps(output)
            if at is not None and reports_timeout(text):
                calls[at][2] = True
    _apply_timeout_reruns(run, [tuple(c) for c in calls], counted)
    return run


# --- finding the records ----------------------------------------------------

def _role(transcript: Path) -> str:
    meta = transcript.with_name(transcript.name[:-len(".jsonl")] + ".meta.json")
    try:
        role = json.loads(meta.read_text(encoding="utf-8")).get("agentType")
    except (OSError, ValueError, AttributeError):
        return "?"
    return str(role) if role else "?"


def _in_window(path: Path, since: float) -> bool:
    try:
        return path.stat().st_mtime >= since
    except OSError:
        return False


def claude_transcripts(checkout: str, claude_root: Path, since: float):
    """`(path, folder name, role)` for every card-run transcript in the window."""
    prefix = glob.escape(str(claude_root / encode(checkout.rstrip("/") + "/.worktrees/card-")))
    for folder in sorted(glob.glob(prefix + "*")):
        base = Path(folder)
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.jsonl")):
            if _in_window(path, since):
                yield path, base.name, "main"
        for path in sorted(base.glob("*/subagents/agent-*.jsonl")):
            if _in_window(path, since):
                yield path, base.name, _role(path)


def codex_rollouts(checkout: str, codex_root: Path, since: float):
    if not codex_root.is_dir():
        return
    card_prefix = checkout.rstrip("/") + "/.worktrees/card-"
    for path in sorted(codex_root.rglob("rollout-*.jsonl")):
        if not _in_window(path, since):
            continue
        cwd = codex_cwd(path)
        if cwd.startswith(card_prefix):
            yield path, Path(cwd).name


# --- the summary ------------------------------------------------------------

def _totals(runs: list) -> dict:
    out = {"runs": len(runs), "shell_calls": 0, "poll_turns": 0,
           "inshell_waits": 0, "heavy_runs": 0,
           "by_category": {c: 0 for c in CATEGORIES}}
    for run in runs:
        out["shell_calls"] += run["shell_calls"]
        out["poll_turns"] += run["poll_turns"]
        out["inshell_waits"] += run["inshell_waits"]
        out["heavy_runs"] += run["poll_turns"] >= HEAVY_POLLS
        for c in CATEGORIES:
            out["by_category"][c] += run["by_category"][c]
    calls = out["shell_calls"]
    out["poll_share_pct"] = round(100 * out["poll_turns"] / calls, 2) if calls else 0.0
    out["heavy_share_pct"] = (round(100 * out["heavy_runs"] / out["runs"], 2)
                              if out["runs"] else 0.0)
    return out


def audit(checkout: str, claude_root: Path, codex_root: Path,
          since: dt.date) -> dict:
    cutoff = dt.datetime.combine(since, dt.time()).timestamp()
    claude = [scan_claude(p, folder, role)
              for p, folder, role in claude_transcripts(checkout, claude_root, cutoff)]
    claude = [r for r in claude if r["shell_calls"]]
    codex = [scan_codex(p, folder)
             for p, folder in codex_rollouts(checkout, codex_root, cutoff)]
    codex = [r for r in codex if r["shell_calls"]]
    claude_totals = _totals(claude)
    codex_totals = _totals(codex)
    roles: dict = {}
    for run in claude:
        roles.setdefault(run["role"], []).append(run)
    line = verdict(claude_totals["runs"], claude_totals["shell_calls"],
                   claude_totals["poll_turns"], claude_totals["heavy_runs"])
    codex_alone = (verdict(codex_totals["runs"], codex_totals["shell_calls"],
                           codex_totals["poll_turns"], codex_totals["heavy_runs"])
                   if codex_totals["runs"] >= MIN_RUNS else None)
    worst = sorted(claude + codex, key=lambda r: (-r["poll_turns"], r["folder"], r["file"]))
    return {
        "checkout": checkout,
        "window": {"since": since.isoformat(), "until": dt.date.today().isoformat()},
        "threshold": {"min_runs": MIN_RUNS, "call_share_pct": CALL_SHARE_PCT,
                      "run_share_pct": RUN_SHARE_PCT, "heavy_polls": HEAVY_POLLS},
        "claude": claude_totals,
        "codex": codex_totals,
        "codex_alone": codex_alone,
        "per_role": {role: _totals(rs) for role, rs in sorted(roles.items())},
        "worst": [{k: r[k] for k in ("folder", "role", "provider", "poll_turns",
                                     "shell_calls", "by_category", "first_poll")}
                  for r in worst[:5] if r["poll_turns"]],
        "verdict": line,
    }


def render(result: dict) -> str:
    out = [f"window: {result['window']['since']} .. {result['window']['until']}"
           f"  checkout: {result['checkout']}"]
    t = result["threshold"]
    out.append(f"threshold: >= {t['min_runs']} Claude runs; PROVEN when poll turns"
               f" >= {t['call_share_pct']}% of shell calls or >= {t['run_share_pct']}%"
               f" of runs carry >= {t['heavy_polls']}")
    for provider in ("claude", "codex"):
        s = result[provider]
        if provider == "codex" and not s["runs"]:
            out.append("codex: no Codex rollouts found")
            continue
        cats = ", ".join(f"{c} {n}" for c, n in s["by_category"].items())
        out.append(f"{provider}: {s['runs']} runs, {s['shell_calls']} shell calls,"
                   f" {s['poll_turns']} poll turns ({s['poll_share_pct']}%),"
                   f" {s['heavy_runs']} runs with >= {t['heavy_polls']}"
                   f" ({s['heavy_share_pct']}%), {s['inshell_waits']} in-shell waits")
        out.append(f"  by category: {cats}")
    if result["codex_alone"]:
        out.append(f"codex alone would read: {result['codex_alone']}")
    out.append("per role:")
    for role, s in result["per_role"].items():
        out.append(f"  {role:<24} runs {s['runs']:>4}  calls {s['shell_calls']:>6}"
                   f"  polls {s['poll_turns']:>4} ({s['poll_share_pct']}%)"
                   f"  heavy {s['heavy_runs']}")
    out.append("most poll turns:")
    for r in result["worst"] or [{"folder": "(none)"}]:
        if "role" not in r:
            out.append("  (none)")
            continue
        cats = ", ".join(f"{c} {n}" for c, n in r["by_category"].items() if n)
        out.append(f"  {r['folder']}  {r['role']}  {r['poll_turns']} of"
                   f" {r['shell_calls']} ({cats})  e.g. {r['first_poll']}")
    out.append(result["verdict"])
    return "\n".join(out)


def _default_checkout() -> str:
    try:
        common = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return os.getcwd()
    return str(Path(common).parent) if common else os.getcwd()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Count poll turns in card-run transcripts and print a verdict.")
    parser.add_argument("--checkout", help="the main checkout (default: the parent of "
                        "git's common dir, right from inside a card worktree)")
    parser.add_argument("--claude-root", default=str(Path.home() / ".claude" / "projects"),
                        help="Claude Code's transcript folder (default ~/.claude/projects)")
    parser.add_argument("--codex-root", default=str(Path.home() / ".codex" / "sessions"),
                        help="Codex's rollout folder (default ~/.codex/sessions)")
    parser.add_argument("--since", help="YYYY-MM-DD; transcripts modified on or after"
                        " (default: 30 days before today)")
    parser.add_argument("--json", dest="json_out", help="write the figures and verdict here")
    args = parser.parse_args(argv)
    since = (dt.date.fromisoformat(args.since) if args.since
             else dt.date.today() - dt.timedelta(days=30))
    checkout = os.path.abspath(args.checkout or _default_checkout())
    result = audit(checkout, Path(args.claude_root).expanduser(),
                   Path(args.codex_root).expanduser(), since)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=2) + "\n",
                                       encoding="utf-8")
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
