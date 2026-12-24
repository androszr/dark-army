#!/usr/bin/env python3
"""Does a shorter Phase 5 of ship's plan mode still file plans the same way?

    python3 filing_trial.py rules  --field old --ref REF | --field new
    python3 filing_trial.py run    --arm old --ref REF | --arm new [--round 1]
    python3 filing_trial.py decide [--check] [--round N]

`cases.json` holds nine filing situations with their right answers and
`rules.json` the rules Phase 5 states. `run` asks the planning model each
situation with the old or the new text, with no tools, no MCP server and no
project settings, so a trial cannot touch a board. `decide` drops the new text
when its total is lower, or when a case the old text got right in most runs is
right in only a minority. Stdlib only; the stream reading is
`tools/ship_brief_eval.py`'s.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
CASES = HERE / "cases.json"
RULES = HERE / "rules.json"
RESULTS = HERE / "results"
PLAN_REL = ".claude/skills/buildidea/references/plan.md"
COMMON_REL = ".claude/skills/buildidea/references/common.md"

_spec = importlib.util.spec_from_file_location("ship_brief_eval", ROOT / "tools" / "ship_brief_eval.py")
sbe = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("ship_brief_eval", sbe)
_spec.loader.exec_module(sbe)

ARMS = ("old", "new")
REPS = 5
MODEL = "claude-opus-5-6"
CEILING_USD = 20.0
CAP_USD = 0.5
PROJECT_AFTER = 9
MAX_ROUND = 2
TIMEOUT_S = 900
FAILURES_IN_A_ROW = 3


class TrialError(Exception):
    pass


# --- the text -----------------------------------------------------------------

def phase5(plan_text: str) -> str:
    """From the `## Phase 5: ` heading up to `## Phase 5b`."""
    out, inside = [], False
    for line in plan_text.splitlines(keepends=True):
        if line.startswith("## Phase 5: "):
            inside = True
        elif line.startswith("## Phase 5b"):
            inside = False
        if inside:
            out.append(line)
    return "".join(out)


def flat(text: str) -> str:
    return " ".join(text.split())


def plan_text(arm: str, ref: str | None, root: Path = ROOT) -> str:
    if arm == "new":
        return (root / PLAN_REL).read_text(encoding="utf-8")
    if not ref:
        raise TrialError("the old text needs --ref")
    done = subprocess.run(["git", "-C", str(root), "show", f"{ref}:{PLAN_REL}"],
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise TrialError(f"git show {ref}:{PLAN_REL} failed: {done.stderr.strip()}")
    return done.stdout


def quotes(rule: dict, field: str) -> list[str]:
    value = rule.get(field) or []
    return [value] if isinstance(value, str) else list(value)


def missing_quotes(rules: list[dict], field: str, text: str) -> list[tuple[str, str]]:
    body, gaps = flat(text), []
    for rule in rules:
        wanted = quotes(rule, field)
        if not wanted:
            gaps.append((rule["id"], f"(no `{field}` quote)"))
        gaps.extend((rule["id"], q) for q in wanted if flat(q) not in body)
    return gaps


def load_rules(path: Path = RULES) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["rules"]


def load_cases(path: Path = CASES) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def cases_digest(path: Path = CASES) -> str:
    return sbe.sha256_text(path.read_text(encoding="utf-8"))


# --- scoring ------------------------------------------------------------------

_FENCE = re.compile(r"```(?:json)?[ \t]*\n(.*?)\n[ \t]*```", re.S)


def parse_answer(text: str) -> dict | None:
    blocks = _FENCE.findall(text or "")
    try:
        value = json.loads(blocks[-1] if blocks else (text or "").strip())
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def lookup(answer, field: str):
    """`a.b` walks objects; `a.*.b` collects `b` from every element of `a`.
    A missing key is a `KeyError`, so it can never equal an expected null."""
    value = answer
    parts = field.split(".")
    for i, part in enumerate(parts):
        if part == "*":
            if not isinstance(value, list) or not value:
                raise KeyError(field)
            rest = ".".join(parts[i + 1:])
            return [lookup(item, rest) for item in value]
        if not isinstance(value, dict) or part not in value:
            raise KeyError(field)
        value = value[part]
    return value


def _norm(field: str, value):
    if field.endswith("notes_opening") and isinstance(value, str):
        return value.strip().rstrip(".:;,")
    if field.endswith("notes_first_line") and isinstance(value, str):
        return value.strip()
    return value


def check_holds(check: dict, answer: dict) -> bool:
    (kind, spec), = check.items()
    field = spec["field"]
    try:
        value = lookup(answer, field)
    except KeyError:
        # A field that is not there holds nothing forbidden (no card, so no
        # `project` argument) and satisfies nothing that was asked for.
        return kind == "never" and field.startswith("add_card.")
    if kind == "ordered":
        if not isinstance(value, list):
            return False
        rest = iter(value)
        return all(any(item == want for item in rest) for want in spec["values"])
    if kind == "never":
        return isinstance(value, list) and not any(v in value for v in spec["values"])
    if kind == "count":
        if not isinstance(value, list):
            return False
        return (value.count(spec["value"]) if "value" in spec else len(value)) == spec["n"]
    if kind == "equal":
        want = spec["value"]
        if "*" in field:
            return all(_norm(field, v) == want for v in value)
        return type(_norm(field, value)) is type(want) and _norm(field, value) == want
    if kind == "one_of":
        return value in spec["values"]
    raise TrialError(f"unknown check {kind}")


def failed_checks(case: dict, answer: dict | None) -> list[str]:
    if answer is None:
        return ["unparseable"]
    return [json.dumps(c, ensure_ascii=False) for c in case["checks"] if not check_holds(c, answer)]


# --- the run ------------------------------------------------------------------

def build_prompt(common: str, plan: str, form: dict, case: dict) -> str:
    return (
        "Below are the two instruction files a planning run reads, then one situation that run is in. "
        "Do not use any tool. Decide what the instructions require and answer in the form.\n\n"
        f"===== references/common.md =====\n{common}\n"
        f"===== references/plan.md =====\n{plan}\n"
        f"===== The situation =====\n{case['situation']}\n"
        f"===== The answer form =====\n{json.dumps(form, indent=1, ensure_ascii=False)}\n\n"
        "Answer with one fenced ```json block and nothing after it."
    )


def build_argv(claude: str, prompt: str, model: str, mcp_config: str) -> list[str]:
    return [claude, "-p", prompt, "--model", model, "--effort", "high",
            "--tools", "", "--strict-mcp-config", "--mcp-config", mcp_config,
            "--setting-sources", "project,local", "--no-session-persistence",
            "--max-budget-usd", f"{CAP_USD:g}", "--output-format", "stream-json", "--verbose"]


def launch(ctx: dict, case: dict, rep: int) -> dict:
    prompt = build_prompt(ctx["common"], ctx["plan"], ctx["form"], case)
    holder = Path(tempfile.mkdtemp(prefix="plan-filing-"))
    status, out = "ok", ""
    try:
        folder = holder / "empty"
        folder.mkdir()
        mcp = holder / "mcp.json"
        mcp.write_text('{"mcpServers": {}}\n', encoding="utf-8")
        argv = build_argv(ctx["claude"], prompt, ctx["model"], str(mcp))
        try:
            done = subprocess.run(argv, cwd=folder, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, env=sbe.child_env(), timeout=TIMEOUT_S)
            out = done.stdout or ""
            if done.returncode != 0:
                status = f"exit-{done.returncode}"
                if done.stderr:
                    status += ": " + done.stderr.strip()[-300:]
        except subprocess.TimeoutExpired:
            status = "timeout"
        except OSError as exc:
            status = f"failed: {exc}"
    finally:
        shutil.rmtree(holder, ignore_errors=True)
    parsed = sbe.parse_stream(out.splitlines())
    result = parsed["result"]
    final = str((result or {}).get("result") or "")
    if result is not None:
        refusal = sbe.result_error(result)
        if refusal:
            # the provider's own words are kept, so a usage limit is recognised
            status = f"error:{refusal}: {final[:200]}"
        elif not final:
            status = f"no-answer:{result.get('subtype')}"
        else:
            status = "ok"
    elif status == "ok":
        status = "no-result"
    answer = parse_answer(final) if status == "ok" else None
    failed = failed_checks(case, answer) if status == "ok" else []
    return {
        "case": case["id"], "arm": ctx["arm"], "rep": rep, "round": ctx["round"], "ref": ctx["ref"],
        "model": parsed["model"], "cases_sha256": ctx["cases_sha"], "common_sha256": sbe.sha256_text(ctx["common"]),
        "plan_sha256": sbe.sha256_text(ctx["plan"]), "phase5_sha256": sbe.sha256_text(phase5(ctx["plan"])),
        "phase5_bytes": len(phase5(ctx["plan"]).encode()), "plan_bytes": len(ctx["plan"].encode()),
        "answer": answer, "raw": None if answer is not None else final[:4000],
        "failed": failed, "right": status == "ok" and not failed,
        "cost_usd": sbe.fold_cost((result or {}).get("total_cost_usd")), "launch": status,
    }


def records_path(results: Path, round_: int) -> Path:
    return results / f"round-{round_}.jsonl"


def read_records(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def spent(records: list[dict]) -> float:
    """A launch that reported no cost is counted at its whole cap."""
    return sum(CAP_USD if r.get("cost_usd") is None else r["cost_usd"] for r in records)


def launch_failed_on_limit(status: str) -> bool:
    low = status.lower()
    return sbe.is_limit_error(status) or (status.startswith("error:") and ("usage limit" in low or "limit reached" in low))


def cmd_run(args) -> int:
    if not 1 <= args.round <= MAX_ROUND:
        print(f"filing_trial: round {args.round} is refused; there are at most {MAX_ROUND}", file=sys.stderr)
        return 2
    data = load_cases()
    ref = args.ref if args.arm == "old" else None
    ctx = {"arm": args.arm, "ref": ref, "round": args.round, "model": args.model, "claude": args.claude,
           "plan": plan_text(args.arm, ref), "common": (ROOT / COMMON_REL).read_text(encoding="utf-8"),
           "form": data["form"], "cases_sha": cases_digest()}
    results = Path(args.results).resolve()
    path = records_path(results, args.round)
    records = read_records(path)
    mine = [r for r in records if r["arm"] == args.arm]
    if mine and not args.resume:
        print(f"filing_trial: {path.name} already holds {args.arm} records; use --resume", file=sys.stderr)
        return 2
    done = {(r["case"], r["rep"]) for r in mine if r["launch"] == "ok"}
    todo = [(c, rep) for rep in range(1, args.reps + 1) for c in data["cases"] if (c["id"], rep) not in done]
    if args.limit is not None:
        todo = todo[:args.limit]
    if args.dry_run:
        for case, rep in todo:
            print(f"would launch {args.arm} {case['id']} r{rep} "
                  f"({len(build_prompt(ctx['common'], ctx['plan'], ctx['form'], case))} chars)")
        print(f"{len(todo)} launches; ${spent(records):.2f} of ${args.ceiling_usd:g} spent in round {args.round}")
        return 0
    results.mkdir(parents=True, exist_ok=True)
    total = len(ARMS) * len(data["cases"]) * args.reps
    stop, streak, inflight, unscored = "", 0, {}, 0
    with cf.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        while todo or inflight:
            while todo and not stop and len(inflight) < args.jobs:
                if len(records) >= PROJECT_AFTER and spent(records) / len(records) * total > args.ceiling_usd:
                    stop = (f"projected ${spent(records) / len(records) * total:.2f} for the round passes "
                            f"the ${args.ceiling_usd:g} ceiling")
                elif spent(records) + (len(inflight) + 1) * CAP_USD > args.ceiling_usd:
                    if inflight:
                        break
                    stop = f"${spent(records):.2f} spent; one more launch could pass the ${args.ceiling_usd:g} ceiling"
                else:
                    case, rep = todo.pop(0)
                    inflight[pool.submit(launch, ctx, case, rep)] = (case["id"], rep)
            if not inflight:
                break
            finished, _ = cf.wait(inflight, return_when=cf.FIRST_COMPLETED)
            for fut in finished:
                inflight.pop(fut)
                rec = fut.result()
                records.append(rec)
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(sbe.redact(json.dumps(rec, ensure_ascii=False)) + "\n")
                print(f"{rec['arm']} {rec['case']} r{rec['rep']}: {sbe.redact(rec['launch'])} "
                      f"right={rec['right']} ${rec['cost_usd'] or 0:.3f}", flush=True)
                streak = 0 if rec["launch"] == "ok" else streak + 1
                unscored += rec["launch"] != "ok"
                if launch_failed_on_limit(rec["launch"]):
                    stop = "usage limit reached"
                elif streak >= FAILURES_IN_A_ROW:
                    stop = f"{streak} launches failed in a row"
    print(f"round {args.round}: ${spent(records):.2f} reported, {len(records)} records")
    if stop:
        print(f"filing_trial: stopped: {stop}", file=sys.stderr)
        return 2
    if unscored:
        print(f"filing_trial: {unscored} launches were not scored; run again with --resume", file=sys.stderr)
        return 2
    return 0


# --- the decision -------------------------------------------------------------

def compute_decision(records: list[dict], case_ids: list[str], cases_sha: str, round_: int,
                     reps: int = REPS) -> dict:
    ok = [r for r in records if r.get("launch") == "ok"]
    keys = {(r["arm"], r["case"], r["rep"]) for r in ok}
    wanted = {(a, c, n) for a in ARMS for c in case_ids for n in range(1, reps + 1)}
    problems = []
    if keys != wanted or len(ok) != len(wanted):
        problems.append(f"{len(keys & wanted)} of {len(wanted)} trials launched ({len(ok)} scored records)")
    if len({r.get("model") for r in ok}) > 1:
        problems.append("more than one model: " + ", ".join(sorted(str(r.get("model")) for r in {r.get("model"): r for r in ok}.values())))
    if len({r.get("common_sha256") for r in ok}) > 1:
        problems.append("common.md changed during the round")
    if any(r.get("cases_sha256") != cases_sha for r in ok):
        problems.append("cases.json is not the file the trials ran on")
    for arm in ARMS:
        if len({r.get("plan_sha256") for r in ok if r["arm"] == arm}) > 1:
            problems.append(f"the {arm} text changed during the round")
    score = {a: sum(bool(r["right"]) for r in ok if r["arm"] == a) for a in ARMS}
    per_case = {c: {a: sum(bool(r["right"]) for r in ok if r["arm"] == a and r["case"] == c) for a in ARMS}
                for c in case_ids}
    majority = reps // 2 + 1
    fallen = [c for c in case_ids if per_case[c]["old"] >= majority and per_case[c]["new"] < majority]
    if problems:
        verdict = "INCOMPLETE"
    else:
        verdict = "DROP" if score["new"] < score["old"] or fallen else "KEEP"
    first = {a: next((r for r in ok if r["arm"] == a), {}) for a in ARMS}
    return {
        "round": round_, "verdict": verdict, "problems": problems, "trials_per_text": len(case_ids) * reps,
        "score": score, "per_case": per_case, "fallen_cases": fallen,
        "model": first["old"].get("model"), "old_ref": first["old"].get("ref"),
        "phase5_bytes": {a: first[a].get("phase5_bytes") for a in ARMS},
        "plan_bytes": {a: first[a].get("plan_bytes") for a in ARMS},
        "phase5_sha256": {a: first[a].get("phase5_sha256") for a in ARMS},
        "plan_sha256": {a: first[a].get("plan_sha256") for a in ARMS},
        "reported_cost_usd": round(spent(records), 4),
    }


def decide_all(results: Path, upto: int | None = None) -> dict | None:
    """The latest round's decision, with every round's own beside it."""
    data = load_cases()
    ids = [c["id"] for c in data["cases"]]
    rounds = [n for n in range(1, MAX_ROUND + 1)
              if records_path(results, n).is_file() and (upto is None or n <= upto)]
    if not rounds:
        return None
    each = {str(n): compute_decision(read_records(records_path(results, n)), ids, cases_digest(), n)
            for n in rounds}
    return dict(each[str(rounds[-1])], rounds=each)


def working_tree_problems(decision: dict) -> list[str]:
    problems = []
    old = plan_text("old", decision.get("old_ref"))
    if sbe.sha256_text(old) != decision["plan_sha256"]["old"]:
        problems.append("the old text at the recorded ref is not the one the trials read")
    if sbe.sha256_text(phase5(plan_text("new", None))) != decision["phase5_sha256"]["new"]:
        problems.append("Phase 5 in the working tree is not the new text the trials read")
    return problems


def cmd_decide(args) -> int:
    if args.round is not None and not 1 <= args.round <= MAX_ROUND:
        print(f"filing_trial: round {args.round} is refused", file=sys.stderr)
        return 2
    results = Path(args.results)
    decision = decide_all(results, args.round)
    if decision is None:
        print("filing_trial: no records", file=sys.stderr)
        return 2
    target = results / "decision.json"
    if args.check:
        problems = list(decision["problems"])
        if not target.is_file():
            problems.append("decision.json is missing")
        elif json.loads(target.read_text(encoding="utf-8")) != decision:
            problems.append("decision.json does not match the records")
        if decision["verdict"] != "INCOMPLETE":
            problems += working_tree_problems(decision)
    else:
        problems = list(decision["problems"])
        target.write_text(json.dumps(decision, indent=1) + "\n", encoding="utf-8")
    n, score = decision["trials_per_text"], decision["score"]
    print(f"round {decision['round']}: {decision['verdict']} — old {score['old']}/{n}, new {score['new']}/{n}")
    for case, got in decision["per_case"].items():
        print(f"  {case}: old {got['old']}, new {got['new']}")
    print(f"  Phase 5 bytes: old {decision['phase5_bytes']['old']}, new {decision['phase5_bytes']['new']}; "
          f"whole file: old {decision['plan_bytes']['old']}, new {decision['plan_bytes']['new']}; "
          f"reported cost ${decision['reported_cost_usd']:.2f}; model {decision['model']}")
    for p in problems:
        print(f"  problem: {p}")
    if problems:
        return 2
    return {"KEEP": 0, "DROP": 1}.get(decision["verdict"], 2)


def cmd_rules(args) -> int:
    rules = load_rules()
    text = phase5(plan_text("old" if args.field == "old" else "new", args.ref))
    gaps = missing_quotes(rules, args.field, text)
    for rid, quote in gaps:
        print(f"missing {rid}: {quote}")
    bad = {rid for rid, _ in gaps}
    print(f"{len(rules) - len(bad)} rules found of {len(rules)}")
    return 1 if gaps else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("rules")
    p.add_argument("--field", choices=ARMS, required=True)
    p.add_argument("--ref")
    p.set_defaults(fn=cmd_rules)
    p = sub.add_parser("run")
    p.add_argument("--arm", choices=ARMS, required=True)
    p.add_argument("--ref")
    p.add_argument("--round", type=int, default=1)
    p.add_argument("--reps", type=int, default=REPS)
    p.add_argument("--model", default=MODEL)
    p.add_argument("--ceiling-usd", type=float, default=CEILING_USD)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--limit", type=int, help="launch at most this many (the smoke check)")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--claude", default="claude")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--results", default=str(RESULTS))
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("decide")
    p.add_argument("--check", action="store_true")
    p.add_argument("--round", type=int)
    p.add_argument("--results", default=str(RESULTS))
    p.set_defaults(fn=cmd_decide)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except TrialError as exc:
        print(f"filing_trial: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
