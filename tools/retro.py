#!/usr/bin/env python3
"""The weekly retrospective's figures: a pure fold plus a thin fetching CLI.

    python3 tools/retro.py [--root R] [--from TS] [--to TS]
                           [--previous figures.json]
                           --out figures.json --markdown figures.md

Reads a window of the improvement loop's run record
(`~/.dark-army/ship-runs.jsonl`, written by
`.claude/skills/buildidea/loop.py`), the daemon's own cost and rework
figures over the loopback `GET /api/outcomes` (ungated reads, no token), and
the last day of `event-log.jsonl`. It compares them with the previous
retrospective and ranks what got worse.

How far each suite is from its test limit is read from the checkout itself
(`tools/suite_budget.py`).

The test work per card (full runs, phone runs per card that ran the phone,
processor-minutes, tests added) folds from the same run record;
`tools/suite_cost.py` compares it before and after.

Every figure is a number with its `n`, or `{"unavailable": "<reason>"}`,
never a zero standing for "could not read". Cost is the daemon's own
per-run `amount`, summed by `phase` and carried with its `cost_coverage`
counts; this tool never prices tokens, reads transcripts or opens
`board.db` (`run_figures.py` forbids a second count). The failed-call figure
comes from the daemon's frozen run-health readings (`run-health.json`): the
quantised count (exact to 20, then floored to 5) of the session's own failed
tool calls, one per finished run. The procedure figure (which of CLAUDE.md's
three rules each run kept) comes from the daemon's own work-record read,
`GET /api/work-record?card=<id>`, never from a transcript or `board.db`.
The event log keeps one
day (`event_log.RETENTION_SECONDS`), so the API-error figure is labelled
"last day, machine-wide", never weekly.

Stdlib only. The fold (`figures`, `trends`) takes plain dicts; the fetchers
are separate functions the tests replace.
"""

from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import os
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request

WEEK = 7 * 86400
API_ERROR_LABEL = "last day, machine-wide"
MIN_N = 3
MAX_CARDS = 200
PAGE = 100
MAX_RUN_PAGES = 5
LOOP_ERRORS = 3
VERDICT_FIELDS = ("verify", "audit", "integration", "security", "closed")
FULL_GATES = ("pytest-full",)
SMALL_GATES = ("pytest-targeted", "pytest-touched", "pytest-fast")
PHONE_GATES = ("phone", "phone-targeted")
TEST_WORK = ("full_runs_per_card", "phone_runs_per_card", "suite_cpu_per_card",
             "tests_added_per_card")


def unavailable(reason):
    return {"unavailable": str(reason)}


def is_unavailable(value):
    return isinstance(value, dict) and "unavailable" in value


# --- the fold --------------------------------------------------------------

def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def gate_runs(row, gates):
    """How often the row ran any of `gates`; None when it counted none."""
    attempts = row.get("gate_attempts")
    if not isinstance(attempts, dict):
        return None
    return sum(attempts[g] for g in gates if _num(attempts.get(g)))


def cpu_minutes(row):
    """The row's measured processor-minutes; None when it measured nothing."""
    seconds = row.get("gate_seconds")
    if not isinstance(seconds, dict):
        return None
    cpu = [e["cpu"] for e in seconds.values()
           if isinstance(e, dict) and _num(e.get("cpu"))]
    return sum(cpu) / 60.0 if cpu else None


def added_tests(row):
    added = row.get("tests_added")
    n = added.get("functions") if isinstance(added, dict) else None
    return n if _num(n) else None


def _per_card(values, reason):
    values = [v for v in values if v is not None]
    if not values:
        return unavailable(reason)
    return {"value": sum(values) / float(len(values)), "n": len(values)}


def _in_window(row, window):
    at = row.get("at")
    return _num(at) and window["from"] <= at < window["to"]


def _title_key(title):
    text = re.sub(r"^(friction|scout):\s*", "", str(title or "").strip().lower())
    return " ".join(sorted(set(w for w in re.findall(r"[a-z0-9]+", text)
                               if len(w) >= 3 or any(c.isdigit() for c in w))))


def budget_figure(root):
    """How far each suite is from its test limit (`docs/test-budget.md`)."""
    spec = importlib.util.spec_from_file_location(
        "dark_army_retro_budget", os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "suite_budget.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not module.load_budget(root):
        return unavailable("no test budget in this project")
    return {"value": {suite: {name: held[name] for name in
                              ("count", "ceiling", "promise")}
                      for suite, held in module.totals(root).items()}}


def figures(rows, outcomes, card_runs, events, window, readings=None,
            procedures=None):
    """Every figure for one window.

    `rows`: ship-runs rows, or an unavailable marker; `outcomes`: the project
    report's `summary` dict, or a marker; `card_runs`: the per-run dicts from
    the cards' reports, or a marker; `events`: event-log lines, or a marker;
    `readings`: the frozen run-health entries for the project (`None` = not
    read), or a marker; `procedures`: the stored procedure readings of the
    window's cards, a marker, or `None` (not read).
    """
    out = {}
    if is_unavailable(rows):
        reason = rows["unavailable"]
        for key in ("manual_check_rate", "verdict_mix", "repair_rounds",
                    "friction", "rules", "tests_proven_share") + TEST_WORK:
            out[key] = unavailable(reason)
    else:
        mine = [r for r in (rows or []) if isinstance(r, dict)
                and _in_window(r, window)]
        closed = [r for r in mine if r.get("closed") is True]
        if closed:
            out["manual_check_rate"] = {
                "value": sum(1 for r in closed if r.get("check_file") is True)
                / float(len(closed)), "n": len(closed)}
        else:
            out["manual_check_rate"] = unavailable("no closed runs in the window")
        mix = {}
        for field in VERDICT_FIELDS:
            counts = {}
            for r in mine:
                key = str(r.get(field, "unknown"))
                counts[key] = counts.get(key, 0) + 1
            mix[field] = counts
        out["verdict_mix"] = {"n": len(mine), "counts": mix} if mine else \
            unavailable("no runs in the window")
        rounds = []
        for r in mine:
            d = r.get("dispatches")
            if isinstance(d, dict):
                total = sum(v for v in d.values() if _num(v))
                rounds.append(max(total - 1, 0))
        out["repair_rounds"] = {"median": statistics.median(rounds),
                                "max": max(rounds), "n": len(rounds)} \
            if rounds else unavailable("no dispatch counts in the window")
        titles = {}
        for r in mine:
            f = r.get("friction")
            if isinstance(f, dict) and f.get("title") and f.get("status") != "none":
                key = _title_key(f["title"])
                entry = titles.setdefault(key, {"title": f["title"], "count": 0})
                entry["count"] += 1
        out["friction"] = {"n": sum(t["count"] for t in titles.values()),
                           "titles": sorted(titles.values(),
                                            key=lambda t: -t["count"])}
        named = ok = 0
        for r in mine:
            for rule in r.get("rules") or []:
                if isinstance(rule, dict):
                    named += 1
                    ok += 1 if rule.get("ok") is True else 0
        out["rules"] = {"value": ok / float(named), "n": named} if named else \
            unavailable("no rules named in the window")
        proofs = [r["test_proof"] for r in mine
                  if isinstance(r.get("test_proof"), dict)]
        new = sum(p["new"] for p in proofs if _num(p.get("new")))
        shown = sum(p[k] for p in proofs for k in ("before", "planted")
                    if _num(p.get(k)))
        out["tests_proven_share"] = {"value": shown / float(new), "n": new} \
            if new else unavailable("no card proved a new test in the window")
        out["full_runs_per_card"] = _per_card(
            [gate_runs(r, FULL_GATES) for r in mine],
            "no gate counts in the window")
        out["phone_runs_per_card"] = _per_card(
            [gate_runs(r, PHONE_GATES) or None for r in mine],
            "no card ran the phone tests in the window")
        out["suite_cpu_per_card"] = _per_card(
            [cpu_minutes(r) for r in mine],
            "no measured processor seconds in the window")
        out["tests_added_per_card"] = _per_card(
            [added_tests(r) for r in mine],
            "no card recorded its added tests in the window")

    if is_unavailable(card_runs):
        out["cost_per_phase"] = unavailable(card_runs["unavailable"])
    else:
        phases, coverage, n = {}, {}, 0
        for run in card_runs or []:
            if not isinstance(run, dict) or not _num(run.get("amount")):
                continue
            n += 1
            phase = str(run.get("phase") or "unknown")
            cur = str(run.get("currency") or "unknown")
            slot = phases.setdefault(phase, {}).setdefault(
                cur, {"total": 0.0, "runs": 0})
            slot["total"] += run["amount"]
            slot["runs"] += 1
            cov = str(run.get("cost_coverage") or "unknown")
            coverage[cov] = coverage.get(cov, 0) + 1
        out["cost_per_phase"] = {"n": n, "phases": phases, "coverage": coverage} \
            if n else unavailable("no priced runs in the window")

    if is_unavailable(outcomes):
        out["rework_rate"] = unavailable(outcomes["unavailable"])
    else:
        rate = (outcomes or {}).get("rework_rate")
        n = (outcomes or {}).get("submitted_cards")
        if _num(rate) and _num(n):
            out["rework_rate"] = {"value": rate, "n": n}
        else:
            out["rework_rate"] = unavailable("no submitted cards in the window")

    if readings is None:
        out["failed_calls"] = unavailable("not read")
    elif is_unavailable(readings):
        out["failed_calls"] = unavailable(readings["unavailable"])
    else:
        counts = []
        for entry in readings:
            if not isinstance(entry, dict) or not _in_window(entry, window):
                continue
            reading = entry.get("reading")
            n = reading.get("failed_calls") if isinstance(reading, dict) else None
            if isinstance(n, int) and not isinstance(n, bool):
                counts.append(n)
        out["failed_calls"] = {"median": statistics.median(counts),
                               "max": max(counts), "n": len(counts)} \
            if counts else unavailable("no counted runs in the window")

    out["procedure"] = _procedure_figure(procedures)

    if is_unavailable(events):
        out["api_error_loops"] = unavailable(events["unavailable"])
    else:
        per = {}
        for line in events or []:
            if isinstance(line, dict) and line.get("kind") == "session_error":
                sid = str(line.get("session_id") or "")
                per[sid] = per.get(sid, 0) + 1
        loops = sorted(s for s, c in per.items() if c >= LOOP_ERRORS)
        out["api_error_loops"] = {"value": len(loops), "n": len(per),
                                  "sessions": loops, "label": API_ERROR_LABEL}
    return out


def _procedure_figure(procedures):
    """The share of checked runs that kept every rule that applied to them,
    with how often each rule was missed. A reading with no applicable rule is
    left out; no reading at all is unavailable, never a zero."""
    if procedures is None:
        return unavailable("not read")
    if is_unavailable(procedures):
        return procedures
    n = all_kept = 0
    missed = {}
    for reading in procedures:
        if not isinstance(reading, dict) or not isinstance(
                reading.get("rules"), dict):
            continue
        states = [(k, v) for k, v in reading["rules"].items()
                  if v in ("kept", "missed")]
        if not states:
            continue
        n += 1
        bad = [k for k, v in states if v == "missed"]
        if not bad:
            all_kept += 1
        for rule_id in bad:
            missed[str(rule_id)] = missed.get(str(rule_id), 0) + 1
    if not n:
        return unavailable("no checked runs in the window")
    return {"value": all_kept / float(n), "n": n, "missed": missed}


def _scalars(fig):
    """name -> (value, n) for the figures that compare week on week. Every one
    is higher-is-worse (the rules figure is the missing share)."""
    s = {}
    m = fig.get("manual_check_rate")
    if isinstance(m, dict) and "value" in m:
        s["manual_check_rate"] = (m["value"], m["n"])
    r = fig.get("repair_rounds")
    if isinstance(r, dict) and "median" in r:
        s["repair_rounds_median"] = (r["median"], r["n"])
    f = fig.get("failed_calls")
    if isinstance(f, dict) and "median" in f:
        s["failed_calls_median"] = (f["median"], f["n"])
    w = fig.get("rework_rate")
    if isinstance(w, dict) and "value" in w:
        s["rework_rate"] = (w["value"], w["n"])
    u = fig.get("rules")
    if isinstance(u, dict) and "value" in u:
        s["rules_missing_share"] = (1.0 - u["value"], u["n"])
    q = fig.get("tests_proven_share")
    if isinstance(q, dict) and "value" in q:
        s["tests_unproven_share"] = (1.0 - q["value"], q["n"])
    p = fig.get("procedure")
    if isinstance(p, dict) and "value" in p and "missed" in p:
        s["procedure_missing_share"] = (1.0 - p["value"], p["n"])
    for name in TEST_WORK:
        t = fig.get(name)
        # A week that removed more tests than it added is no base for a rise.
        if isinstance(t, dict) and t.get("value", -1) >= 0:
            s[name] = (t["value"], t["n"])
    c = fig.get("cost_per_phase")
    if isinstance(c, dict) and isinstance(c.get("phases"), dict):
        for phase, curs in c["phases"].items():
            for cur, slot in (curs or {}).items():
                if isinstance(slot, dict) and slot.get("runs"):
                    s["cost:%s:%s" % (phase, cur)] = (
                        slot["total"] / slot["runs"], slot["runs"])
    return s


def trends(now, previous):
    """Ranked: absolute flags first, then relative worsening. A figure is
    compared only when both windows hold n >= MIN_N."""
    found = []
    f = now.get("friction")
    if isinstance(f, dict):
        for t in f.get("titles", []):
            if t.get("count", 0) >= 2:
                found.append((0, float(t["count"]), "friction",
                              None, t["count"],
                              "friction seen %d times: %s" % (t["count"], t["title"])))
    a = now.get("api_error_loops")
    if isinstance(a, dict) and a.get("value", 0) > 0:
        found.append((0, float(a["value"]), "api_error_loops", None, a["value"],
                      "%d session(s) with %d+ API errors (%s)"
                      % (a["value"], LOOP_ERRORS, API_ERROR_LABEL)))
    if isinstance(previous, dict):
        cur, old = _scalars(now), _scalars(previous)
        for name, (value, n) in cur.items():
            if name not in old:
                continue
            before, n_before = old[name]
            if n < MIN_N or n_before < MIN_N or value <= before:
                continue
            rel = (value - before) / before if before > 0 else float("inf")
            found.append((1, rel, name, before, value,
                          "%s rose from %.3g to %.3g (n %d vs %d)"
                          % (name, before, value, n_before, n)))
    found.sort(key=lambda t: (t[0], -t[1]))
    return [{"rank": i + 1, "metric": t[2], "previous": t[3], "now": t[4],
             "why": t[5]} for i, t in enumerate(found)]


def _cell(value):
    if is_unavailable(value):
        return "unavailable (%s)" % value["unavailable"]
    if "value" in value and isinstance(value["value"], dict):
        return "; ".join(
            "%s %d of %s (promise %s)" % (suite, held["count"],
                                          held["ceiling"], held["promise"])
            for suite, held in sorted(value["value"].items()))
    if "missed" in value and "value" in value:
        counts = ", ".join("%s x%d" % (k, v)
                           for k, v in sorted(value["missed"].items()))
        return "%.3g (n=%s); missed: %s" % (
            value["value"], value.get("n"), counts or "none")
    if "value" in value:
        return "%.3g (n=%s)" % (value["value"], value.get("n"))
    if "median" in value:
        return "median %.3g, max %.3g (n=%s)" % (value["median"], value["max"],
                                                 value.get("n"))
    if "phases" in value:
        parts = []
        for phase in sorted(value["phases"]):
            for cur, slot in sorted(value["phases"][phase].items()):
                parts.append("%s %.4g %s/%d" % (phase, slot["total"], cur,
                                                slot["runs"]))
        return "%s; coverage %s" % ("; ".join(parts) or "none",
                                    json.dumps(value.get("coverage", {}),
                                               sort_keys=True))
    if "counts" in value:
        return json.dumps(value["counts"], sort_keys=True)
    if "titles" in value:
        return "; ".join("%s x%d" % (t["title"], t["count"])
                         for t in value["titles"]) or "none"
    return json.dumps(value, sort_keys=True)


def markdown(now, previous, ranked):
    names = ("manual_check_rate", "verdict_mix", "repair_rounds", "cost_per_phase",
             "rework_rate", "failed_calls", "api_error_loops", "friction",
             "rules", "procedure") + TEST_WORK + ("test_budget",)
    lines = ["| Figure | This week | Previous |", "|---|---|---|"]
    for name in names:
        label = name
        if name == "api_error_loops":
            label += " (%s)" % API_ERROR_LABEL
        cur = now.get(name, unavailable("not computed"))
        prev = (previous or {}).get(name) if isinstance(previous, dict) else None
        lines.append("| %s | %s | %s |" % (
            label, _cell(cur).replace("|", "/"),
            _cell(prev).replace("|", "/") if prev is not None else "none yet"))
    lines.append("")
    lines.append("Trends, worst first:")
    lines.append("")
    if not ranked:
        lines.append("- none: nothing worsened with enough runs to compare")
    for t in ranked:
        lines.append("- #%d %s: %s" % (t["rank"], t["metric"], t["why"]))
    return "\n".join(lines) + "\n"


# --- window and fetchers ---------------------------------------------------

def previous_file(root):
    found = sorted(glob.glob(os.path.join(
        root, "scout", "*-weekly-retrospective", "figures.json")))
    return found[-1] if found else ""


def read_previous(path):
    """(figures, to) from a saved figures.json, or (None, None)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        fig = doc.get("figures")
        to = (doc.get("window") or {}).get("to")
        return (fig if isinstance(fig, dict) else None), (to if _num(to) else None)
    except (OSError, ValueError, AttributeError):
        return None, None


def _state_home(env):
    home = env.get("HOME") or os.path.expanduser("~")
    new = os.path.join(home, ".dark-army")
    if os.path.isdir(new):
        return new
    old = os.path.join(home, ".bob-companion")
    return old if os.path.isdir(old) else new


def read_jsonl(path):
    """Rows of a JSON Lines file; raises OSError when the file is absent."""
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


#: No proxy: a machine-wide `http_proxy` must not carry a loopback request
#: away (`tools/first_run_walkthrough.py`'s opener).
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
MAX_READ = 16 << 20


def api_port(env):
    """`BOB_COMPANION_API_PORT` only when it is all digits, else 19874."""
    port = str(env.get("BOB_COMPANION_API_PORT") or "")
    return port if port.isdigit() else "19874"


def _get(port, path, query):
    url = "http://127.0.0.1:%s%s?%s" % (port, path, urllib.parse.urlencode(query))
    with _OPENER.open(url, timeout=10) as resp:
        return json.loads(resp.read(MAX_READ).decode("utf-8"))


def fetch_outcomes(root, window, env, get=None):
    """(summary, runs) from the daemon's reports; raises on any failure."""
    get = get or (lambda path, q: _get(api_port(env), path, q))
    cards, offset, summary = [], 0, None
    while len(cards) < MAX_CARDS:
        page = get("/api/outcomes", {"root": root, "from": window["from"],
                                     "to": window["to"], "limit": PAGE,
                                     "offset": offset})
        if not page.get("available", True) or "summary" not in page:
            raise ValueError(page.get("reason") or "outcomes report unavailable")
        summary = page["summary"]
        cards.extend(c for c in page.get("cards", []) if isinstance(c, dict))
        offset = page.get("next_offset")
        if offset is None:
            break
    runs = []
    for card in cards[:MAX_CARDS]:
        off, pages = 0, 0
        while pages < MAX_RUN_PAGES:
            rep = get("/api/outcomes", {"card": card.get("card_id"),
                                        "limit": PAGE, "offset": off})
            body = rep.get("card") or {}
            for run in body.get("runs", []):
                bound = run.get("bound_at") if isinstance(run, dict) else None
                if _num(bound) and not window["from"] <= bound < window["to"]:
                    continue
                runs.append(run)
            off = rep.get("next_offset")
            pages += 1
            if off is None:
                break
    return summary, runs


def fetch_procedures(root, window, env, get=None):
    """The stored procedure reading of each card whose run was recorded in
    the window, off the daemon's `GET /api/work-record?card=<id>`; raises on
    any failure."""
    get = get or (lambda path, q: _get(api_port(env), path, q))
    ids, offset = [], 0
    while len(ids) < MAX_CARDS:
        page = get("/api/outcomes", {"root": root, "from": window["from"],
                                     "to": window["to"], "limit": PAGE,
                                     "offset": offset})
        if not page.get("available", True) or "summary" not in page:
            raise ValueError(page.get("reason") or "outcomes report unavailable")
        ids.extend(str(c.get("card_id")) for c in page.get("cards", [])
                   if isinstance(c, dict) and c.get("card_id"))
        offset = page.get("next_offset")
        if offset is None:
            break
    readings = []
    for card_id in ids[:MAX_CARDS]:
        body = get("/api/work-record", {"card": card_id})
        record = body.get("record") if isinstance(body, dict) else None
        if not isinstance(record, dict):
            continue
        at = record.get("recorded_at")
        if not (_num(at) and window["from"] <= at < window["to"]):
            continue
        if isinstance(record.get("procedure"), dict):
            readings.append(record["procedure"])
    return readings


def read_events(env, window):
    path = os.path.join(_state_home(env), "event-log.jsonl")
    return [r for r in read_jsonl(path)
            if not _num(r.get("ts")) or window["from"] <= r["ts"] <= window["to"]]


def read_run_health(env):
    """The frozen run-health entries (`run-health.json`'s `entries`); raises
    OSError when the file is absent. A corrupt file or a wrong shape reads as
    no entries."""
    path = os.path.join(_state_home(env), "run-health.json")
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    try:
        doc = json.loads(text)
    except ValueError:
        return []
    entries = doc.get("entries") if isinstance(doc, dict) else None
    return [e for e in entries if isinstance(e, dict)] \
        if isinstance(entries, list) else []


def readings_for(entries, root):
    """The frozen entries whose `root` is the project at `root`, by
    `rows_for`'s rule (cut at `/.worktrees/`, then realpath). An entry with
    no root is kept; an unavailable marker passes through unchanged."""
    if is_unavailable(entries) or not isinstance(entries, list):
        return entries
    want = os.path.realpath(root) if root else ""
    kept = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        owner = str(entry.get("root") or "").split("/.worktrees/", 1)[0]
        try:
            same = bool(owner) and bool(want) and os.path.realpath(owner) == want
        except (OSError, ValueError):
            same = owner == want
        if not owner or not want or same:
            kept.append(entry)
    return kept


def rows_for(rows, root):
    """The ledger rows that belong to the project at `root`: a row's `project`,
    else its `root`, either cut at `/.worktrees/`. A row with neither key (an older
    one) is kept; an unavailable marker passes through unchanged."""
    if is_unavailable(rows) or not isinstance(rows, list):
        return rows
    want = os.path.realpath(root) if root else ""

    def real(path):
        try:
            return os.path.realpath(path)
        except (OSError, ValueError):
            return path

    kept = []
    for row in rows:
        if not isinstance(row, dict):
            kept.append(row)
            continue
        # A card folder answers its project, whichever key names it (a close
        # given `--root <card folder>` writes that folder as `project`).
        owner = str(row.get("project") or row.get("root") or "")
        owner = owner.split("/.worktrees/", 1)[0]
        if not owner or not want or real(owner) == want:
            kept.append(row)
    return kept


def collect(root, window, env, fetch=fetch_outcomes, events=read_events,
            ledger=None, run_health=read_run_health):
    """Run the fetchers, turning each failure into an unavailable marker."""
    try:
        path = ledger or os.path.join(_state_home(env), "ship-runs.jsonl")
        rows = rows_for(read_jsonl(path), root)
    except OSError as exc:
        rows = unavailable("ship-runs ledger absent: %s" % (exc.strerror or exc))
    try:
        summary, runs = fetch(root, window, env)
    except Exception as exc:  # any failure is a missing figure, never a zero
        summary = unavailable("outcomes unavailable: %s" % (str(exc) or type(exc).__name__))
        runs = summary
    try:
        ev = events(env, window)
    except OSError as exc:
        ev = unavailable("event log unreadable: %s" % (exc.strerror or exc))
    try:
        readings = readings_for(run_health(env), root)
    except OSError as exc:
        readings = unavailable("run-health ledger absent: %s"
                               % (exc.strerror or exc))
    return rows, summary, runs, ev, readings


def run(argv=None, env=None, now=None, **seams):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--from", dest="frm", type=float)
    ap.add_argument("--to", type=float)
    ap.add_argument("--previous")
    ap.add_argument("--out", required=True)
    ap.add_argument("--markdown", required=True)
    args = ap.parse_args(argv)
    root = os.path.realpath(args.root or os.getcwd())
    to = args.to if args.to is not None else (now if now is not None else time.time())
    prev_path = args.previous if args.previous is not None else previous_file(root)
    prev_fig, prev_to = read_previous(prev_path) if prev_path else (None, None)
    frm = args.frm
    if frm is None:
        frm = prev_to if prev_to is not None and prev_to < to else to - WEEK
    window = {"from": frm, "to": to}
    fetch_proc = seams.pop("procedures", fetch_procedures)
    rows, summary, runs, ev, readings = collect(root, window, env, **seams)
    try:
        procs = fetch_proc(root, window, env)
    except Exception as exc:  # a failed read is a missing figure, never a zero
        procs = unavailable("procedures unavailable: %s"
                            % (str(exc) or type(exc).__name__))
    now_fig = figures(rows, summary, runs, ev, window, readings, procs)
    now_fig["test_budget"] = budget_figure(root)
    ranked = trends(now_fig, prev_fig)
    doc = {"window": window, "root": root, "figures": now_fig, "trends": ranked}
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2, sort_keys=True)
    with open(args.markdown, "w", encoding="utf-8") as fh:
        fh.write(markdown(now_fig, prev_fig, ranked))
    return doc


def main(argv=None):
    doc = run(argv)
    print("retro: %d trend(s); window %.0f..%.0f" % (
        len(doc["trends"]), doc["window"]["from"], doc["window"]["to"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
