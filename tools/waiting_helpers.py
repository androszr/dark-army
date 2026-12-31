#!/usr/bin/env python3
"""What reloading after a wait cost helpers, and what keeping them awake saved.

    python3 tools/waiting_helpers.py --from 2026-12-27 [--to 2026-12-31] [--builders 10]

Reads helper transcripts and writes nothing. A builder is a `general-purpose`
or `*-implementer` helper on the five-minute cache with at least one wait of 5 to
60 minutes; the first `--builders` of them by the end of their first such wait are
read (0 = all). A held helper with no such wait is not a builder, but its wake-ups
and lost runs are still counted.
Prints figures, kinds and project names, never anybody's words. The hold is
`_hold_waiting_helper` (`docs/session-state-contract.md`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))

from dark_army_daemon import background_watch, pricing  # noqa: E402

# The hook's own HOLD_LINE (`test_waiting_places.py` holds the two together).
HOLD_LINE = ("Your background command is still running. Reply with the one word "
             "waiting and end your turn. Do not check it, report or start anything.")
SHORTEST, LONGEST = 5 * 60, 60 * 60
# What the 296 waits of 27-30 December paid of the full price ($271 of $291),
# so the behaviour before the hold reads as a fall of 0%.
PAID_BEFORE = 0.93
STOPPED = "[Request interrupted by user"


def when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def words(content) -> str:
    if isinstance(content, str):
        return content
    return "".join(str(b.get("text") or "") for b in content or ()
                   if isinstance(b, dict) and b.get("type") == "text")


def price(model, **tokens) -> float:
    return pricing.cost_usd(model, **tokens) or 0.0


def read(path: Path) -> dict:
    """One helper's replies, waits, pauses, holds and runs."""
    helper = {"hour": False, "cwd": "", "replies": {}, "waits": [], "pauses": [],
              "tasks": {}, "stopped": False}
    tasks, commands, pending = helper["tasks"], {}, {}
    last, ended, waiting, answering = None, None, False, False
    with open(path, "rb") as lines:
        for raw in lines:
            try:
                record = json.loads(raw)
                at = when(record["timestamp"])
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            helper["cwd"] = record.get("cwd") or helper["cwd"]
            kind, message = record.get("type"), record.get("message") or {}
            content = message.get("content")
            blocks = [b for b in content if isinstance(b, dict)] \
                if isinstance(content, list) else []
            if kind == "assistant":
                usage = message.get("usage") or {}
                ident = message.get("id") or str(at)
                reply = helper["replies"].get(ident)
                if reply is None:
                    reply = helper["replies"][ident] = {
                        "at": at, "tools": False, "held": answering,
                        "handed": False,
                        "model": message.get("model")}
                    if ended and not answering:
                        pause = {"start": ended["at"], "end": at,
                                 "before": ended, "after": reply}
                        helper["pauses"].append(pause)
                        if waiting:
                            helper["waits"].append(pause)
                        ended = None
                made = usage.get("cache_creation") or {}
                reply["read"] = usage.get("cache_read_input_tokens") or 0
                reply["wrote"] = usage.get("cache_creation_input_tokens") or 0
                reply["hour"] = made.get("ephemeral_1h_input_tokens") or 0
                reply["in"] = usage.get("input_tokens") or 0
                reply["out"] = usage.get("output_tokens") or 0
                helper["hour"] = helper["hour"] or bool(reply["hour"])
                for block in blocks:
                    if block.get("type") == "tool_use":
                        reply["tools"] = True
                        commands[block.get("id")] = str(
                            (block.get("input") or {}).get("command") or "")
                        if block.get("name") == "SubagentHandback":
                            reply["handed"] = True
                            pending.clear()
                last = reply
            elif kind == "user":
                said = words(content)
                results = [b for b in blocks if b.get("type") == "tool_result"]
                for block in results:
                    text = words(block.get("content")).lstrip()
                    found = (background_watch.LAUNCH.match(text)
                             or background_watch.MOVED.match(text))
                    if not found:
                        continue
                    task, command = found.group(1), commands.get(block.get("tool_use_id"))
                    pending[task] = tasks[task] = {
                        "id": task, "command": command, "output": found.group(2), "held": False,
                        "noticed": False, "twice": False, "went_on": False}
                    for other in pending.values():
                        if command and other is not pending[task] \
                                and other["command"] == command:
                            other["twice"] = True
                noticed = re.findall(r"<task-id>([A-Za-z0-9_-]+)</task-id>",
                                     said if not results else "")
                for task in noticed:
                    pending.pop(task, None)
                    if task in tasks:
                        tasks[task]["noticed"] = True
                if results:
                    continue
                answering = said.startswith("Stop hook feedback:") and HOLD_LINE in said
                helper["stopped"] = said.startswith(STOPPED)
                if answering:
                    for task in pending.values():
                        task["held"] = True
                elif not helper["stopped"]:
                    for task in tasks.values():
                        task["went_on"] = task["went_on"] or task["held"]
            elif kind == "attachment":
                queued = record.get("attachment") or {}
                if queued.get("type") == "queued_command":
                    for task in re.findall(r"<task-id>([A-Za-z0-9_-]+)</task-id>",
                                           json.dumps(queued)):
                        pending.pop(task, None)
                        if task in tasks:
                            tasks[task]["noticed"] = True
            # A reply that called no tool ended the turn, and so did a hand-in
            # (which opens a pause, never a wait); answers to a hold neither
            # start nor close a wait.
            if kind == "assistant" and last and not answering:
                ended = None if last["tools"] and not last["handed"] else last
                waiting = bool(ended and pending and not last["handed"])
    return helper


def lost(task: dict) -> bool:
    """A held run nobody heard the end of, or one started again beside itself."""
    if task["twice"] and task["held"]:
        return True
    if not task["held"] or task["noticed"] or not task["went_on"]:
        return False
    tail = output_tail(task["id"], task["output"])
    return tail is None or background_watch.EXIT_MARKER not in tail


def output_tail(task: str, path: str) -> bytes | None:
    """The end of a run's output, or None. The path is a transcript's word, so
    only a regular `tasks/<id>.output` is read, never a pipe or a device."""
    if not path.endswith(f"/tasks/{task}.output"):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except (OSError, ValueError):
        return None
    with os.fdopen(fd, "rb") as out:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return None
        out.seek(max(0, info.st_size - 4096))
        return out.read(4096)


def prompt_of(reply: dict) -> int:
    return reply["in"] + reply["read"] + reply["wrote"]


def tally(pauses: list) -> dict:
    """Reload price, full price before the hold, and the kept reads."""
    out = {"count": 0, "reloads": 0, "paid": 0.0, "before": 0.0, "reads": 0.0}
    for pause in pauses:
        if not SHORTEST <= pause["end"] - pause["start"] <= LONGEST:
            continue
        prompt, after = prompt_of(pause["before"]), pause["after"]
        model = after["model"]
        out["count"] += 1
        out["before"] += PAID_BEFORE * price(model, cache_write_5m=prompt)
        if after["read"] < prompt / 2 and after["wrote"] > 20_000:
            out["reloads"] += 1
            out["paid"] += price(model, cache_write_5m=after["wrote"])
        else:
            out["reads"] += price(model, cache_read=prompt)
    return out


def fall(sums: dict) -> str:
    if not sums["before"]:
        return "no figure"
    return f"{100 * (1 - sums['paid'] / sums['before']):.0f}%"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="start", required=True, help="ISO day or time")
    parser.add_argument("--to", dest="end", default="9999-12-31")
    parser.add_argument("--builders", type=int, default=10, help="0 = all")
    parser.add_argument("--projects", type=Path, action="append",
                        help="a transcript folder; default: every Claude account's")
    args = parser.parse_args(argv)
    start = when(args.start)
    end = when(args.end) if args.end != "9999-12-31" else float("inf")
    roots = args.projects or sorted(Path.home().glob(".claude*/projects"))
    builders, wakes, wake_cost = [], 0, 0.0
    # An account hand-off leaves a copy of the transcript behind: one helper,
    # its longest copy.
    helpers = {}
    for path in (p for root in roots for p in root.glob("*/*/subagents/agent-*.jsonl")):
        size = path.stat().st_size
        if size > helpers.get(path.name, (-1, None))[0]:
            helpers[path.name] = (size, path)
    for _size, path in helpers.values():
        if path.stat().st_mtime < start:
            continue
        try:
            kind = json.loads(path.with_suffix(".meta.json").read_text())["agentType"]
        except (OSError, ValueError, KeyError):
            continue
        if kind != "general-purpose" and not kind.endswith("-implementer"):
            continue
        helper = read(path)
        if helper["hour"]:
            continue
        for key in ("waits", "pauses"):
            helper[key] = [p for p in helper[key] if start <= p["start"] < end]
        measured = [p for p in helper["waits"]
                    if SHORTEST <= p["end"] - p["start"] <= LONGEST]
        held = [r for r in helper["replies"].values()
                if r["held"] and start <= r["at"] < end]
        if measured or held:
            cwd = helper["cwd"].split("/.worktrees/")[0].rstrip("/")
            helper.update(kind=kind, project=Path(cwd).name or path.parts[-4],
                          first=min((p["end"] for p in measured), default=None),
                          held=held)
            builders.append(helper)
    others = [h for h in builders if h["first"] is None]
    builders = sorted((h for h in builders if h["first"] is not None),
                      key=lambda h: h["first"])[:args.builders or None]
    for helper in builders + others:
        for reply in helper["held"]:
            wakes += 1
            wake_cost += price(reply["model"], input_tokens=reply["in"],
                               output_tokens=reply["out"], cache_read=reply["read"],
                               cache_write_5m=reply["wrote"] - reply["hour"],
                               cache_write_1h=reply["hour"])
    waits = tally([p for h in builders for p in h["waits"]])
    every = tally([p for h in builders for p in h["pauses"]])
    runs = [(h, t) for h in builders + others for t in h["tasks"].values()]
    stopped = sum(1 for h, t in runs
                  if h["stopped"] and t["held"] and not t["noticed"])
    net = waits["before"] - waits["paid"] - waits["reads"] - wake_cost
    print(f"builders: {len(builders)}")
    print(f"waits: {waits['count']}")
    print(f"reloads: {waits['reloads']} (${waits['paid']:.2f})")
    print(f"fall over waits: {fall(waits)}")
    print(f"fall over every pause: {fall(every)} ({every['count']} pauses)")
    print(f"wakes: {wakes} (${wake_cost:.2f})")
    print(f"net saving: {'-' if net < 0 else ''}${abs(net):.2f}")
    print(f"lost runs: {sum(1 for h, t in runs if lost(t) and not h['stopped'])}")
    print(f"held runs stopped by the parent: {stopped}")
    for label, key in (("kinds", "kind"), ("projects", "project")):
        counts = {}
        for helper in builders:
            counts[helper[key]] = counts.get(helper[key], 0) + 1
        print(f"{label}: " + ", ".join(f"{n} {c}" for n, c in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
