#!/usr/bin/env python3
"""Test work per card, before and after, from the run record.

    python3 tools/suite_cost.py report  [--json] [--root R]
    python3 tools/suite_cost.py failing [--json] [--root R]

Reads `~/.dark-army/ship-runs.jsonl` (written by
`.claude/skills/buildidea/loop.py`) for this project, and the deploys' own
ledger in `~/.dark-army/deploy-suites` (`tools/deploy_suites.py`). Writes
nothing.

A card is on the *after* side when it ran the small, picked test run
(`pytest-touched`), else *before*: no date is needed, and a card built on an
old branch counts as before. After uses the processor seconds its rows
measured. Before has none, so its run counts are multiplied by the median
measured cost of one run of each kind, and it is labelled `estimated`. The
verifier's own runs are not in the record. A test that never fails here may
still be a security or data-loss check: this list is not permission to delete.

Stdlib only.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "suite_cost_retro", os.path.join(HERE, "retro.py"))
retro = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(retro)

ENOUGH = 20
TOP = 20
#: A lock wait that ran out, and a stuck run the queue ended: nothing ran.
NOT_A_RUN = (75, 76)


def is_after(row):
    attempts = row.get("gate_attempts")
    return isinstance(attempts, dict) and "pytest-touched" in attempts


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def one_run_costs(rows):
    """`{gate: median processor seconds of one run}` over the measured rows."""
    costs = {}
    for row in rows:
        seconds = row.get("gate_seconds")
        if not isinstance(seconds, dict):
            continue
        for gate, entry in seconds.items():
            if not isinstance(entry, dict):
                continue
            cpu, runs = entry.get("cpu"), entry.get("runs")
            if _num(cpu) and _num(runs) and runs > 0:
                costs.setdefault(gate, []).append(cpu / float(runs))
    return {gate: statistics.median(v) for gate, v in costs.items()}


def estimated_minutes(row, costs):
    """The row's run counts priced at one run each; None when none of its
    runs can be priced."""
    attempts = row.get("gate_attempts")
    if not isinstance(attempts, dict):
        return None
    priced = [n * costs[g] for g, n in attempts.items() if g in costs and _num(n)]
    if not priced:
        return 0.0 if not attempts else None
    return sum(priced) / 60.0


def _mean(values):
    values = [v for v in values if v is not None]
    return (round(sum(values) / float(len(values)), 2) if values else None,
            len(values))


def side(rows, costs, estimated):
    full, _ = _mean([retro.gate_runs(r, retro.FULL_GATES) for r in rows])
    small, _ = _mean([retro.gate_runs(r, retro.SMALL_GATES) for r in rows])
    phone = [n for n in (retro.gate_runs(r, retro.PHONE_GATES) for r in rows) if n]
    phone_runs, phone_cards = _mean(phone)
    cpu, cpu_cards = _mean([estimated_minutes(r, costs) if estimated
                            else retro.cpu_minutes(r) for r in rows])
    added, added_cards = _mean([retro.added_tests(r) for r in rows])
    return {"cards": len(rows), "full_runs": full, "small_runs": small,
            "phone_runs": phone_runs, "phone_cards": phone_cards,
            "cpu_minutes": cpu, "cpu_cards": cpu_cards,
            "cpu_estimated": estimated,
            "tests_added": added, "tests_added_cards": added_cards}


def report(rows):
    rows = [r for r in rows if isinstance(r, dict)]
    costs = one_run_costs(rows)
    return {"before": side([r for r in rows if not is_after(r)], costs, True),
            "after": side([r for r in rows if is_after(r)], costs, False)}


def _cell(value, n=None, note="", missing="no data"):
    if value is None:
        return missing
    text = "%g" % value
    if note:
        text += " " + note
    if n is not None:
        text += " (n=%d)" % n
    return text


def report_text(data):
    before, after = data["before"], data["after"]

    def cells(s):
        return [
            "%d" % s["cards"],
            _cell(s["full_runs"]),
            _cell(s["small_runs"]),
            _cell(s["phone_runs"], s["phone_cards"], missing="no phone cards"),
            _cell(s["cpu_minutes"], s["cpu_cards"],
                  "estimated" if s["cpu_estimated"] else ""),
            _cell(s["tests_added"], s["tests_added_cards"],
                  missing="not recorded"),
        ]

    names = ("cards", "full runs a card", "small runs a card",
             "phone runs per phone card", "processor-minutes a card",
             "tests added a card")
    lines = ["%-28s %-24s %s" % ("", "before", "after")]
    for name, a, b in zip(names, cells(before), cells(after)):
        lines.append("%-28s %-24s %s" % (name, a, b))
    for name, s in (("before", before), ("after", after)):
        if s["cards"] < ENOUGH:
            lines.append("%s: too few yet (%d of %d)" % (name, s["cards"], ENOUGH))
    lines.append("before: processor-minutes are run counts times the median "
                 "measured cost of one run")
    lines.append("the verifier's own runs are not in the record")
    return "\n".join(lines)


def failing(rows):
    """The tests seen red on the most cards, over the rows that recorded it."""
    recorded, seen = 0, {}
    for i, row in enumerate(rows):
        failed = row.get("failed_tests") if isinstance(row, dict) else None
        if not isinstance(failed, dict):
            continue
        recorded += 1
        card = str(row.get("plan") or row.get("card") or i)
        for gate, ids in failed.items():
            for test in ids if isinstance(ids, list) else []:
                seen.setdefault((str(gate), str(test)), set()).add(card)
    ranked = sorted(seen.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:TOP]
    return {"cards_recorded": recorded,
            "tests": [{"gate": g, "id": t, "cards": len(c)}
                      for (g, t), c in ranked]}


def failing_text(data):
    if not data["cards_recorded"]:
        return "no card has recorded its failing tests yet"
    lines = ["tests seen red most, over %d card(s) that recorded them:"
             % data["cards_recorded"]]
    lines.extend("%3d card(s)  %-16s %s" % (t["cards"], t["gate"], t["id"])
                 for t in data["tests"])
    if not data["tests"]:
        lines.append("  none failed")
    return "\n".join(lines)


def deploy_runs(folder):
    """How often a deploy ran a suite and how often it reused one, off the
    deploys' ledger; None when there is no ledger. A call with the guard set
    and no full run reused the host result. A reused panel result leaves no
    row, so only its runs are counted."""
    try:
        rows = retro.read_jsonl(os.path.join(folder, "ship-attempts.json"))
    except OSError:
        return None
    calls = {}
    for row in rows:
        if row.get("gate") and row.get("exit") not in NOT_A_RUN:
            calls.setdefault(row.get("dispatch"), set()).add(row["gate"])
    return {
        "host_run": sum(1 for g in calls.values() if "pytest-full" in g),
        "host_reused": sum(1 for g in calls.values()
                           if "pytest-guard" in g and "pytest-full" not in g),
        "panel_run": sum(1 for g in calls.values() if "swift" in g),
    }


def _deploy_text(found):
    if found is None:
        return "deploy runs: none recorded"
    return ("deploy runs: host suite run %d, reused %d; panel suite run %d"
            % (found["host_run"], found["host_reused"], found["panel_run"]))


def main_checkout():
    """The project's main checkout, so a card's folder reads its project."""
    try:
        out = subprocess.run(
            ["git", "-C", HERE, "rev-parse", "--path-format=absolute",
             "--git-common-dir"], capture_output=True, text=True, timeout=10)
        common = out.stdout.strip()
        if out.returncode == 0 and os.path.basename(common) == ".git":
            return os.path.dirname(common)
    except (OSError, subprocess.SubprocessError):
        pass
    return os.path.dirname(HERE)


def main(argv=None, env=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("report", "failing"))
    ap.add_argument("--root")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    home = retro._state_home(env)
    try:
        rows = retro.read_jsonl(os.path.join(home, "ship-runs.jsonl"))
    except OSError as exc:
        print("unavailable: ship-runs ledger absent: %s" % (exc.strerror or exc))
        return 1
    rows = retro.rows_for(rows, args.root or main_checkout())
    if args.command == "failing":
        data = failing(rows)
        text = failing_text(data)
    else:
        data = report(rows)
        data["deploy_runs"] = deploy_runs(os.path.join(home, "deploy-suites"))
        text = report_text(data) + "\n" + _deploy_text(data["deploy_runs"])
    print(json.dumps(data, indent=2, sort_keys=True) if args.json else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
