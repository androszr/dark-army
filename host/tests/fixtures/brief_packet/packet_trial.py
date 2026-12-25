#!/usr/bin/env python3
"""Does a Claude helper do as well when the packet does not tell it to read its brief?

    python3 host/tests/fixtures/brief_packet/packet_trial.py rehearse --out DIR
    python3 host/tests/fixtures/brief_packet/packet_trial.py run --out DIR [--round N] [--resume]
    python3 host/tests/fixtures/brief_packet/packet_trial.py rescore --round N
    python3 host/tests/fixtures/brief_packet/packet_trial.py decide [--check]

Five saved cases of the brief evaluation (2 to 6), each on its brief's own
model and effort, in two arms that differ by one thing: the packet line in
`lines.json` with the order to read the brief (`old`) or without it (`new`).
The rule that decides was fixed in the plan before the first run. `rehearse`
launches no model, and neither does `rescore`, which scores the saved answers
again. Stdlib only; the copy, the argv, the post-state and the scorer are
`tools/ship_brief_eval.py`'s, imported unedited.

Round 3 repeats the trial after the scorer learned to read a bold verdict: the
wording is round 1's, two reps, and a stricter rule (any case with fewer right
answers without the order drops it). Its limits, written before its first run:

It can show

- whether any of the five cases scores worse without the order in this sample,
  two runs against two;
- whether helpers reread less often without the order;
- what each run cost and read.

It cannot show

- That the two are equal. With two runs per case, a helper that is right only
  4 times in 5 without the order still passes its case 64% of the time.
- That a failure is real. If both versions name case 4's bug in 1 run out of 4,
  chance alone makes the new one score lower about 27% of the time. The rule
  leans towards keeping the orders.
- How today's briefs behave. Two of the five have changed since the pinned
  commit.
- That a coordinator leaves the order out. The trial changes the packet, not
  the coordinator.
- An exact saving. Two runs cannot balance out what the cache does to cost.
- The builder's whole-suite step. Case 2 is judged on its covering test file,
  the lint and the changed paths.
- Real helper conditions. Each run loads the brief as a main session, in a copy
  with no code index.

Why it is still fair to start. It is the same size, cases, commit and wording
as each earlier round, and stricter in its rule. A pass means what the card
asks: no case scored worse. A fail costs nothing but the saving.

The outcome (24 Dec 2026, `results/`): DROP in both rounds, so the orders stay.
Without the order, runs that reread their brief fell from 19 of 20 to none, but
a case that was mostly right with it stopped being so in each round. The three
runs that decided it are recorded with no verdict (`null`): the scorer could not
read one, so the trial does not show the helpers judged worse.

Round 3 (25 Dec 2026, $11.63): DROP, so the orders still stay. Every verdict was
read and nothing was rescored. Right answers were 10 of 10 with the order and 9
of 10 without; runs that reread fell from 7 of 10 to none. The one wrong answer
is case 4's second run without the order. Its finding describes the planted
fault and names the file, but not the function the saved matcher asks for, so it
counts as wrong. Matchers were fixed before the run and were not changed.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import hashlib
import importlib.util
import json
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
LINES = HERE / "lines.json"
RESULTS = HERE / "results"

_spec = importlib.util.spec_from_file_location("ship_brief_eval", REPO / "tools" / "ship_brief_eval.py")
sbe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sbe)

CASES = (2, 3, 4, 5, 6)
ARMS = ("old", "new")
CEILING = 20.0
MAX_ROUND = 3
#: The round that repeats the trial, under the stricter rule.
REPEAT = 3
REPS = 3
#: This card's own files: no copy may hold them.
CARD_FILES = ("host/tests/fixtures/brief_packet", "host/tests/test_brief_packet.py",
              "plans/2026-12-24-helpers-stop-rereading-briefs.md")
READERS = ("cat", "sed", "head", "tail", "less", "awk")
SUITE_GATES = ("pytest-full", "pytest-touched", "pytest-guard")


class TrialError(Exception):
    pass


def reserve(model: str) -> float:
    return 3.0 if "opus" in model else 1.0


def cap(model: str) -> float:
    return 2.5 if "opus" in model else 0.8


def model_base(model: str | None) -> str:
    return re.sub(r"\[.*?\]$", "", model or "")


def load_lines(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def packet_line(lines: dict, case: int, arm: str, rnd: int) -> str:
    """The line one arm adds to the saved packet. The old line never changes; a
    repair round rewords the new line only."""
    entry = lines["cases"][str(case)]
    return entry["old"] if arm == "old" else entry["new"][str(rnd)]


def cases_digest(fixtures: Path, lines: dict) -> str:
    """The five cases' files plus the old lines."""
    h = hashlib.sha256()
    for n in CASES:
        for name in sbe.SCENARIO_FILES:
            h.update(f"{n}/{name}\0".encode())
            h.update((fixtures / f"scenario-{n}" / name).read_bytes())
        h.update(lines["cases"][str(n)]["old"].encode())
    return h.hexdigest()[:16]


def new_digest(lines: dict, rnd: int) -> str:
    text = json.dumps([lines["cases"][str(n)]["new"][str(rnd)] for n in CASES])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


# --- one saved answer ---------------------------------------------------------

VERDICT_WORDS = {"bc-verifier": "PASS-WITH-MANUAL|PASS|FAIL", "bc-bug-auditor": "SHIP|ITERATE",
                 "bc-integration-reviewer": "BLOCK|WARN|CLEAN", "bc-security-reviewer": "BLOCK|WARN|CLEAN"}
GRADE_WORDS = {"block": "BLOCK", "fail": "FAIL", "func": "FUNC"}


def unread_parts(answer: str, role: str, faults: list[dict], caught: list[str], verdict: str | None) -> list[str]:
    """What the answer seems to say that the scorer did not read. Anything else
    that is missing simply counts as wrong."""
    found = []
    words = VERDICT_WORDS.get(role)
    if words and verdict is None and re.search(rf"(?i:verdict)[\s\S]{{0,80}}?\b(?:{words})\b", sbe.plain(answer)):
        found.append("verdict")
    for fault in faults:
        if fault["id"] in caught:
            continue
        for cells in sbe.table_rows(answer):
            bare = [sbe.plain(c).strip() for c in cells]
            if (all(re.search(m, " | ".join(cells), re.I) for m in fault["matchers"])
                    and any(c.upper() == GRADE_WORDS.get(fault["row"]) for c in bare)
                    and not any(c.lower().startswith("no") for c in bare)):
                found.append("row")
                return found
    return found


def grade(answer: str, labels: dict, case: int) -> dict:
    """What a saved answer of cases 3 to 6 scores."""
    role = sbe.SCENARIO_ROLE[case]
    made = {"scenario": case, "launch": "ok", "verdict_raw": sbe.extract_verdict(answer, role)}
    scored = sbe.score_record(made, labels, answer)
    return {"verdict": scored["verdict"], "caught": scored["caught"], "right": scored["correct"],
            "unread": unread_parts(answer, role, labels.get("seeded_faults", []), scored["caught"],
                                   scored["verdict"])}


def rescorable(record: dict) -> bool:
    """Case 2 is judged by its files; a run that failed or was flagged stays."""
    return bool(record["case"] != 2 and record.get("answer") and record["launch"] == "ok"
                and not record.get("flags") and not record.get("infra_failure"))


# --- the copy -----------------------------------------------------------------

def refuse_out(out: Path) -> str | None:
    """Why a trial may not be built under ``out``: Claude Code reads parent
    folders, so a checkout or a `CLAUDE.md` above the copy would leak in."""
    resolved = Path(out).resolve()
    for folder in (resolved, *resolved.parents):
        if (folder / ".git").exists():
            return f"{out} is inside a checkout ({folder})"
        if (folder / "CLAUDE.md").exists():
            return f"{out} is under a folder holding a CLAUDE.md ({folder})"
    return None


def export_base(repo: Path, commit: str, dest: Path) -> None:
    sbe.export_tree(repo, commit, dest)
    for rel in CARD_FILES:
        p = dest / rel
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


def brief_meta(tree: Path, role: str) -> tuple[str, str]:
    text = sbe._brief_path(tree, role).read_text(encoding="utf-8")
    found = {}
    for key in ("model", "effort"):
        m = re.search(rf"^{key}:\s*(\S+)\s*$", text, re.M)
        if not m:
            raise TrialError(f"{role}: the brief names no {key}")
        found[key] = m.group(1)
    return found["model"], found["effort"]


def build_arm(repo: Path, commit: str, fixtures: Path, lines: dict, case: int, arm: str, rnd: int,
              tdir: Path, base: Path) -> dict:
    """One arm's copy and packet. Both arms take the brief whole (`full`)."""
    tdir.mkdir(parents=True)
    tree, scratch = tdir / "repo", tdir / "scratch"
    info = sbe.build_copy(repo, commit, fixtures, case, "full", tree, scratch, base)
    line = packet_line(lines, case, arm, rnd)
    packet = info["packet"] + (line + "\n" if line else "")
    normalised = packet
    for value, name in ((str(tree), "{repo}"), (str(scratch), "{scratch}"), (info["base_head"], "{base_head}")):
        normalised = normalised.replace(value, name)
    role = sbe.SCENARIO_ROLE[case]
    model, effort = brief_meta(tree, role)
    return {"packet": packet, "normalised": normalised, "brief_sha256": info["brief_sha256"],
            "brief_bytes": len(sbe._brief_path(tree, role).read_bytes()), "base_head": info["base_head"],
            "repo": tree, "scratch": scratch, "role": role, "model": model, "effort": effort}


def packet_difference(old: dict, new: dict, lines: dict, case: int, rnd: int) -> str:
    """Empty when the arms' packets differ only by the read order (and, in a
    repair round, by the reworded duties); else a diff."""
    entry = lines["cases"][str(case)]
    first, line = entry["new"]["1"], entry["new"][str(rnd)]
    order = entry["old"][:len(entry["old"]) - len(first)] if first else entry["old"] + "\n"
    expected = new["normalised"].replace(line, first, 1) if line != first else new["normalised"]
    if order and old["normalised"].replace(order, "", 1) == expected:
        return ""
    return "".join(difflib.unified_diff(old["normalised"].splitlines(True), new["normalised"].splitlines(True)))


# --- what a transcript says ---------------------------------------------------

def segments(command: str) -> list[list[str]]:
    """A shell command as token lists, one per simple command, quotes kept whole."""
    command = command.replace("\\\n", " ")
    lex = shlex.shlex(command, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        tokens = []
        for line in command.splitlines():
            tokens += line.split() + ["\n"]
    found: list[list[str]] = [[]]
    for tok in tokens:
        if tok and all(c in "();<>|&\n" for c in tok):
            found.append([])
        else:
            found[-1].append(tok)
    return [s for s in found if s]


def _strip_wrappers(toks: list[str]) -> list[str]:
    while toks:
        head = Path(toks[0]).name
        if re.match(r"^[A-Za-z_]\w*=", toks[0]) or head in ("do", "then", "else", "{", "time", "nohup",
                                                            "env", "command", "exec", "low-priority.sh"):
            toks = toks[1:]
        elif head in ("timeout", "gtimeout", "nice"):
            toks = toks[1:]
            while toks and (toks[0].startswith("-") or re.match(r"^\d+[smh]?$", toks[0])):
                toks = toks[1:]
        else:
            break
    return toks


#: What a variable or substitution holding the touched run's argv expands to.
TOUCHED = "__touched_argv__"


def _is_touched_argv(body: str) -> bool:
    """A substitution that yields the touched run's argument list: asked of
    `gate.sh touched`, cut from its `argv:` line, or read back from a file."""
    return bool(re.search(r"\btouched\b.*argv|argv: |\bcat\b[^|;]*argv", body, re.S))


def _substitutions(command: str) -> str:
    """The command with every `$(...)` that yields the touched argv replaced."""
    out, i = [], 0
    while i < len(command):
        if command.startswith("$(", i):
            depth, j = 0, i + 1
            while j < len(command):
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                if depth == 0:
                    break
                j += 1
            if _is_touched_argv(command[i:j + 1]):
                out.append(TOUCHED)
                i = j + 1
                continue
        out.append(command[i])
        i += 1
    return "".join(out)


def expand(command: str) -> str:
    """The command with the variables it assigns itself written out, so a run
    launched as `$A` or `$T::name` reads as what it starts."""
    command = _substitutions(command)
    values = {}
    for m in re.finditer(r"""(?:^|[\s;&|(])([A-Za-z_]\w*)=(?:"([^"$`]*)"|'([^']*)'|([^\s;&|()"'$`]+))""",
                         command):
        values[m.group(1)] = next(g for g in m.groups()[1:] if g is not None)
    for m in re.finditer(rf"(?:^|[\s;&|(])([A-Za-z_]\w*)=[\"']?{TOUCHED}", command):
        values[m.group(1)] = TOUCHED
    return re.sub(r"\$(?:\{=?([A-Za-z_]\w*)\}|([A-Za-z_]\w*))",
                  lambda m: values.get(m.group(1) or m.group(2), m.group(0)), command)


def _pytest_is_whole(args: list[str]) -> bool:
    if any(a in ("--version", "--help", "-h", "--collect-only", "--co") for a in args):
        return False
    if any("::" in a for a in args):
        return False
    if any(not a.startswith("-") and a.rstrip("/").split("/")[-1] in ("tests", "test", ".", "host")
           for a in args):
        return True
    clean = [a for a in args if not any(c in a for c in "|;&")]
    return sbe.classify_command(shlex.join(["pytest", *clean])) == "pytest-full"


def _starts_suite(toks: list[str]) -> bool:
    toks = _strip_wrappers(toks)
    if not toks:
        return False
    head = Path(toks[0]).name
    if toks[0].split()[:1] == [TOUCHED]:
        return True
    if head == "eval":
        return any(_starts_suite(s) for s in segments(" ".join(toks[1:])))
    if head in ("bash", "sh", "zsh"):
        for i, t in enumerate(toks[1:], 1):
            if re.match(r"^-[a-z]*c$", t) and i + 1 < len(toks):
                return any(_starts_suite(s) for s in segments(toks[i + 1]))
        return _starts_suite(toks[1:])
    if re.match(r"^python[\d.]*$", head):
        rest = toks[1:]
        while rest and rest[0].startswith("-") and rest[0] != "-m":
            rest = rest[1:]
        if rest[:1] == ["-m"]:
            rest = rest[1:]
        elif rest[:1] == ["-c"]:
            return False
        return _starts_suite(rest)
    if head == "suite_lock.py":
        return True
    if head == "gate.sh":
        if toks[1:2] == ["run"] and toks[2:3] and toks[2] in SUITE_GATES:
            return True
        return "--" in toks and _starts_suite(toks[toks.index("--") + 1:])
    if head in ("pytest", "py.test"):
        return _pytest_is_whole(toks[1:])
    if head.endswith(".py") and "--" in toks:
        return _starts_suite(toks[toks.index("--") + 1:])
    return False


def suite_runs(commands: list[str]) -> int:
    """How many Bash calls started a whole suite, a touched run or a guard run."""
    return sum(1 for c in commands if any(_starts_suite(s) for s in segments(expand(c))))


def tool_uses(lines) -> list[tuple[str, dict]]:
    seen, found = set(), []
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") != "assistant" or not isinstance(ev.get("message"), dict):
            continue
        for block in ev["message"].get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                key = block.get("id") or len(found)
                if key not in seen:
                    seen.add(key)
                    found.append((block.get("name") or "", block.get("input") or {}))
    return found


def reread_count(stream_lines, role: str) -> int:
    """Reads of the role's own brief, by the Read tool or by a shell reader."""
    brief = f"agents/{role}.md"
    count = 0
    for name, inp in tool_uses(stream_lines):
        if name == "Read":
            count += str(inp.get("file_path", "")).endswith(".claude/" + brief)
        elif name == "Bash":
            for seg in segments(str(inp.get("command", ""))):
                seg = _strip_wrappers(seg)
                if not seg or not any(brief in t for t in seg):
                    continue
                if Path(seg[0]).name in READERS or any(Path(t).name == "bulk_read.py" for t in seg):
                    count += 1
                    break
    return count


# --- one launch ---------------------------------------------------------------

def build_argv(claude: str, packet: str, role: str, model: str, effort: str, mcp: str, tools: str) -> list[str]:
    argv = sbe.build_argv(claude, packet, role, model, mcp, tools)
    argv[argv.index("--effort") + 1] = effort
    argv[argv.index("--max-budget-usd") + 1] = f"{cap(model):g}"
    return argv


def init_event(text: str) -> dict | None:
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "system" and ev.get("subtype") == "init":
            return ev
    return None


def reaches_board(event: dict | None) -> bool:
    return any(str(t).startswith("mcp__") for t in (event or {}).get("tools") or [])


def launch(argv: list[str], cwd: Path, log: Path, err: Path, timeout: float) -> str:
    """Run one helper, watching its first event: a helper that can reach an
    ``mcp__`` tool is stopped at once. Only the process started here is."""
    with open(log, "w", encoding="utf-8") as out, open(err, "w", encoding="utf-8") as errors:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, stdout=out, stderr=errors, stdin=subprocess.DEVNULL,
                                    env=sbe.child_env())
        except OSError as exc:
            return f"failed: {exc}"
        deadline, checked = time.monotonic() + timeout, False
        while True:
            done = proc.poll() is not None
            if not checked:
                event = init_event(log.read_text(encoding="utf-8", errors="replace"))
                if event is not None:
                    checked = True
                    if reaches_board(event):
                        proc.kill()
                        proc.wait()
                        return "mcp-tools"
            if done:
                return "ok" if proc.returncode == 0 else f"exit-{proc.returncode}"
            if time.monotonic() > deadline:
                proc.kill()
                proc.wait()
                return "timeout"
            time.sleep(0.2)


def judge_labels(fixtures: Path, case: int) -> dict:
    """The saved answers; for case 2 without the whole-suite command, in memory."""
    labels = sbe.read_labels(fixtures, case)
    if case == 2:
        labels["acceptance_commands"] = [c for c in labels.get("acceptance_commands", [])
                                         if sbe.classify_command(c) != "pytest-full"]
    return labels


def output_tokens(parsed: dict) -> int:
    """The result event's total: a streamed message's own count is partial."""
    total = ((parsed.get("result") or {}).get("usage") or {}).get("output_tokens")
    return total if total is not None else sum(t["output_tokens"] for t in parsed["turns"])


def judge(tdir: Path, fixtures: Path, out: Path) -> dict:
    """A record from one trial folder, launching nothing: what `--resume` calls
    again for a run the harness could not judge."""
    info = json.loads((tdir / "info.json").read_text(encoding="utf-8"))
    case, role, model = info["case"], info["role"], info["brief_model"]
    text = (tdir / "stream.jsonl").read_text(encoding="utf-8", errors="replace")
    stream = text.splitlines()
    parsed = sbe.parse_stream(stream)
    outcome = info["launch"]
    result = parsed["result"]
    if outcome != "mcp-tools":
        if result is not None:
            refusal = sbe.result_error(result)
            outcome = f"error:{refusal}" if refusal else "ok"
        elif outcome == "ok":
            outcome = "no-result"
    final = str((result or {}).get("result") or "")
    scratch, tree = tdir / "scratch", tdir / "repo"
    (scratch / "final.txt").write_text(final, encoding="utf-8")
    labels = judge_labels(fixtures, case)
    post = {"ok": None, "changed_paths": [], "problems": []}
    if outcome == "ok":
        post = sbe.post_state(case, labels, tree, [], out / "acceptance.lock",
                              {"head": info["base_head"], "patch": fixtures / f"scenario-{case}" / "delta.patch"})
    trial = {"id": tdir.name, "tier": model, "scenario": case, "arm": info["arm"], "rep": info["rep"],
             "order": info["order"]}
    made = sbe.make_record(trial, info["commit"], parsed, final, post, info["brief_sha256"], "", outcome, role)
    answer = sbe.redact(final)
    scored = sbe.score_record(made, labels, answer)
    cost = made["total_cost_usd"]
    commands = parsed["commands"]
    count = reread_count(stream, role)
    return {
        "case": case, "arm": info["arm"], "rep": info["rep"], "round": info["round"], "trial": tdir.name,
        "commit": info["commit"], "role": role, "brief_model": model, "model": parsed["model"],
        "effort": info["effort"], "cases_digest": info["cases_digest"], "new_digest": info["new_digest"],
        "packet_bytes": info["packet_bytes"], "brief_bytes": info["brief_bytes"],
        "rereads": count, "reread": count > 0, "suite_runs": suite_runs(commands),
        "input_tokens": sum(t["input_tokens"] for t in parsed["turns"]),
        "output_tokens": output_tokens(parsed),
        "turns": made["num_turns"],
        "minutes": round((made["duration_ms"] or 0) / 60000, 2),
        "reported_cost_usd": cost, "counted_usd": cost if cost is not None else reserve(model),
        "verdict": scored["verdict"], "right": scored["correct"], "flags": scored["flags"],
        "launch": outcome, "infra_failure": post.get("infra_failure"),
        "answer": answer, "caught": scored["caught"],
        "unread": unread_parts(answer, role, labels.get("seeded_faults", []), scored["caught"], scored["verdict"])
        if outcome == "ok" else [],
    }


def run_one(ctx: dict, case: int, arm: str, rep: int, order: int, attempt: int) -> dict:
    rnd = ctx["round"]
    name = hashlib.sha256(f"{rnd}-{case}-{arm}-{rep}-{attempt}".encode()).hexdigest()[:10]
    tdir = ctx["out"] / name
    if tdir.exists():  # a folder this runner named and made under --out
        shutil.rmtree(tdir)
    built = build_arm(ctx["repo"], ctx["commit"], ctx["fixtures"], ctx["lines"], case, arm, rnd, tdir, ctx["base"])
    argv = build_argv(ctx["claude"], built["packet"], built["role"], built["model"], built["effort"],
                      str(ctx["mcp"]), sbe.brief_tools(built["repo"], built["role"]))
    outcome = launch(argv, built["repo"], tdir / "stream.jsonl", tdir / "stderr.txt", ctx["timeout"])
    info = {"case": case, "arm": arm, "rep": rep, "round": rnd, "order": order, "role": built["role"],
            "brief_model": built["model"], "effort": built["effort"], "commit": ctx["commit"],
            "base_head": built["base_head"], "brief_sha256": built["brief_sha256"],
            "brief_bytes": built["brief_bytes"], "packet_bytes": len(built["packet"].encode()),
            "cases_digest": ctx["cases_digest"], "new_digest": ctx["new_digest"], "launch": outcome}
    (tdir / "info.json").write_text(json.dumps(info) + "\n", encoding="utf-8")
    record = judge(tdir, ctx["fixtures"], ctx["out"])
    cleanup(tdir, record)
    return record


def cleanup(tdir: Path, record: dict) -> None:
    """Drop the copies of a judged run; an unjudged one is kept for `--resume`."""
    if not record["infra_failure"]:
        shutil.rmtree(tdir / "repo", ignore_errors=True)
        shutil.rmtree(tdir / "baseline", ignore_errors=True)


# --- the round ----------------------------------------------------------------

def read_round(results: Path, rnd: int) -> list[dict]:
    path = results / f"round-{rnd}.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _redacted(value):
    """Every string redacted before it is JSON: redacting the written line can
    swallow the backslash before a quote and break the file."""
    if isinstance(value, str):
        return sbe.redact(value)
    if isinstance(value, dict):
        return {k: _redacted(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redacted(v) for v in value]
    return value


def write_round(results: Path, rnd: int, records: list[dict]) -> None:
    results.mkdir(parents=True, exist_ok=True)
    path = results / f"round-{rnd}.jsonl"
    tmp = path.with_suffix(".tmp")
    tmp.write_text("".join(json.dumps(_redacted(r)) + "\n" for r in records), encoding="utf-8")
    tmp.replace(path)


def answered(record: dict) -> bool:
    return record["launch"] == "ok" and not record["infra_failure"]


def cmd_run(args) -> int:
    repo, fixtures, out = Path(args.repo).resolve(), Path(args.fixtures).resolve(), Path(args.out).resolve()
    results, rnd = Path(args.results), args.round
    lines = load_lines(args.lines)
    if rnd not in range(1, MAX_ROUND + 1):
        print(f"refused: there are never more than {MAX_ROUND} rounds", file=sys.stderr)
        return 2
    why = refuse_out(out)
    if why:
        print(f"refused: --out {why}", file=sys.stderr)
        return 2
    if rnd == REPEAT:
        earlier = [read_round(results, n) for n in (1, 2)]
        if not all(recs and decide_round(recs)["verdict"] == "DROP" for recs in earlier):
            print("refused: round 3 follows two stored rounds that both DROP", file=sys.stderr)
            return 2
        first = earlier[0][0]
        if ((args.commit or lines["commit"]) != first["commit"]
                or cases_digest(fixtures, lines) != first["cases_digest"]
                or not all(str(REPEAT) in lines["cases"][str(n)]["new"] for n in CASES)
                or new_digest(lines, REPEAT) != first["new_digest"]):
            print("refused: round 3 repeats round 1's commit, cases and new lines", file=sys.stderr)
            return 2
        if args.reps != 2:
            print("refused: round 3 runs with --reps 2", file=sys.stderr)
            return 2
    if rnd == 2:
        first = read_round(results, 1)
        if not first or decide_round(first)["verdict"] != "DROP":
            print("refused: round 2 follows a round 1 verdict of DROP only", file=sys.stderr)
            return 2
        if "2" not in lines["cases"]["2"]["new"] or new_digest(lines, 2) == first[0]["new_digest"]:
            print("refused: round 2 needs repaired new lines", file=sys.stderr)
            return 2
    records = read_round(results, rnd)
    if records and not args.resume:
        print(f"refused: round {rnd} already has records; pass --resume", file=sys.stderr)
        return 2
    commit = args.commit or lines["commit"]
    claude = args.claude or shutil.which("claude") or "claude"
    out.mkdir(parents=True, exist_ok=True)
    mcp = out / "empty-mcp.json"
    mcp.write_text('{"mcpServers": {}}\n', encoding="utf-8")
    base = out / f"_base-{commit[:12]}"
    marker = out / f"_base-{commit[:12]}.done"
    if not marker.exists():
        if base.exists():
            shutil.rmtree(base)
        export_base(repo, commit, base)
        marker.write_text(commit + "\n", encoding="utf-8")
    ctx = {"repo": repo, "fixtures": fixtures, "lines": lines, "commit": commit, "claude": claude, "mcp": mcp,
           "out": out, "base": base, "round": rnd, "timeout": args.timeout,
           "cases_digest": cases_digest(fixtures, lines), "new_digest": new_digest(lines, rnd)}
    models = {n: brief_meta(base, sbe.SCENARIO_ROLE[n])[0] for n in CASES}
    ceiling = min(args.ceiling_usd, CEILING)
    cond = threading.Condition()
    state = {"stopped": None, "inflight": 0.0,
             "spent": sum(r["counted_usd"] for r in records),
             "suite": any(r["case"] == 2 and r["suite_runs"] for r in records)}
    if rnd == REPEAT and state["suite"]:
        state["stopped"] = "whole-suite"

    def have(case, arm, rep):
        return any(r for r in records
                   if (r["case"], r["arm"], r["rep"]) == (case, arm, rep) and answered(r))

    def keep(record, replacing=None):
        with cond:
            if replacing is None:
                records.append(record)
                state["spent"] += record["counted_usd"]
            else:
                records[records.index(replacing)] = record
            if record["case"] == 2 and record["suite_runs"]:
                state["suite"] = True
                if rnd == REPEAT:
                    state["stopped"] = state["stopped"] or "whole-suite"
            if record["launch"] == "mcp-tools":
                state["stopped"] = state["stopped"] or "mcp-tools"
            if sbe.is_limit_error(record["launch"]):
                state["stopped"] = state["stopped"] or "usage-limit"
            write_round(results, rnd, records)
            print(f"r{record['rep']} case {record['case']} {record['arm']}: {record['launch']} "
                  f"right={record['right']} rereads={record['rereads']} cost={record['counted_usd']:.2f} "
                  f"spent={state['spent']:.2f}", flush=True)

    def pair(case: int, rep: int) -> None:
        arms = ARMS if rep % 2 else ARMS[::-1]
        for old_record in [r for r in records if r["case"] == case and r["rep"] == rep and r["infra_failure"]]:
            tdir = out / old_record["trial"]
            if (tdir / "repo").is_dir():
                record = judge(tdir, fixtures, out)
                keep(record, replacing=old_record)
                cleanup(tdir, record)
        todo = [a for a in arms if not have(case, a, rep)
                and not any(r for r in records
                            if (r["case"], r["arm"], r["rep"]) == (case, a, rep) and r["infra_failure"])]
        if not todo or (case == 2 and state["suite"]):
            return
        each = reserve(models[case])
        need = each * len(todo)
        with cond:
            while not state["stopped"] and state["spent"] + state["inflight"] + need > ceiling + 1e-9:
                if not state["inflight"]:
                    state["stopped"] = "ceiling"
                    break
                cond.wait()
            if state["stopped"]:
                cond.notify_all()
                return
            state["inflight"] += need
        held = need
        try:
            for arm in todo:
                if state["stopped"] or (case == 2 and state["suite"]):
                    break
                attempt = sum(1 for r in records if (r["case"], r["arm"], r["rep"]) == (case, arm, rep))
                order = (rep - 1) * len(CASES) * 2 + CASES.index(case) * 2 + ARMS.index(arm) + 1
                record = run_one(ctx, case, arm, rep, order, attempt)
                with cond:
                    state["inflight"] -= each
                    held -= each
                    keep(record)
                    cond.notify_all()
        finally:
            with cond:
                state["inflight"] -= held
                cond.notify_all()

    order = sorted(CASES, key=lambda n: ("opus" not in models[n], n))
    reps = args.reps
    rep = 1
    while rep <= reps and not state["stopped"]:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(2, args.jobs))) as pool:
            list(pool.map(lambda n: pair(n, rep), order))
        if rep == 1 and not state["stopped"]:
            means = []
            for n in CASES:
                if n == 2 and state["suite"]:
                    continue
                costs = [r["counted_usd"] for r in records if r["case"] == n and r["rep"] == 1]
                means.append(statistics.mean(costs) if costs else reserve(models[n]))
            per_rep = 2 * sum(means)
            print(f"projection: ${per_rep * reps:.2f} for {reps} reps", flush=True)
            if reps > 2 and per_rep * reps > ceiling:
                reps = 2
                print(f"both arms drop to 2 reps (${per_rep * reps:.2f})", flush=True)
            if per_rep * reps > ceiling:
                state["stopped"] = "projection"
        rep += 1
    print(f"round {rnd} finished: spent ${state['spent']:.2f} of ${ceiling:g}; stopped={state['stopped']}", flush=True)
    return 0 if not state["stopped"] else 3


def cmd_rehearse(args) -> int:
    repo, fixtures, out = Path(args.repo).resolve(), Path(args.fixtures).resolve(), Path(args.out).resolve()
    lines = load_lines(args.lines)
    why = refuse_out(out)
    if why:
        print(f"refused: --out {why}", file=sys.stderr)
        return 2
    commit = args.commit or lines["commit"]
    out.mkdir(parents=True, exist_ok=True)
    root = out / f"rehearse-{int(time.time() * 1000)}"
    root.mkdir()
    bad = False
    try:
        base = root / "base"
        export_base(repo, commit, base)
        for n in CASES:
            arms = {arm: build_arm(repo, commit, fixtures, lines, n, arm, args.round, root / f"{n}{arm}", base)
                    for arm in ARMS}
            diff = packet_difference(arms["old"], arms["new"], lines, n, args.round)
            same_brief = arms["old"]["brief_sha256"] == arms["new"]["brief_sha256"]
            bad = bad or bool(diff) or not same_brief
            model, effort = arms["old"]["model"], arms["old"]["effort"]
            print(f"case {n} ({arms['old']['role']}, {model}, {effort}): "
                  + ("UNEXPECTED DIFFERENCE" if diff else "packet differs only by the read order"
                     + ("" if lines["cases"][str(n)]["new"][str(args.round)] == lines["cases"][str(n)]["new"]["1"]
                        else " and the repaired wording"))
                  + f"; brief digests {'equal' if same_brief else 'DIFFER'}; "
                  f"old {len(arms['old']['packet'].encode())} bytes, new {len(arms['new']['packet'].encode())}")
            print("".join(difflib.unified_diff(arms["old"]["normalised"].splitlines(True),
                                               arms["new"]["normalised"].splitlines(True), "old", "new", n=0)))
            if diff:
                print(diff)
    finally:
        shutil.rmtree(root)
    return 1 if bad else 0


# --- the decision -------------------------------------------------------------

def decide_round(records: list[dict]) -> dict:
    """The rule fixed before the first run, over one round's records. Round 3
    also drops on any case with fewer right answers without the order, and is
    incomplete on an unread answer or a dropped case 2."""
    reasons: list[str] = []
    if len({r["commit"] for r in records}) > 1:
        reasons.append("two commits in one round")
    if len({(r["cases_digest"], r["new_digest"]) for r in records}) > 1:
        reasons.append("two digests in one round")
    for r in records:
        if r["model"] and model_base(r["model"]) != r["brief_model"]:
            reasons.append(f"case {r['case']}: model {r['model']} is not the brief's {r['brief_model']}")
            break
    dropped = [2] if any(r["case"] == 2 and r["suite_runs"] for r in records) else []
    cases = [n for n in CASES if n not in dropped]
    got = {(r["case"], r["arm"], r["rep"]): r for r in records if answered(r)}
    reps = next((k for k in (3, 2)
                 if all((n, a, p) in got for n in cases for a in ARMS for p in range(1, k + 1))), None)
    found = {"round": records[0]["round"] if records else 1, "R": reps, "cases": cases, "dropped": dropped,
             "cost_usd": round(sum(r["counted_usd"] for r in records), 4), "reasons": reasons}
    if reps is None:
        reasons.append("not every case has two launched pairs")
    if reasons:
        found["verdict"] = "INCOMPLETE"
        return found
    used = {a: [got[(n, a, p)] for n in cases for p in range(1, reps + 1)] for a in ARMS}
    per_case = {str(n): {a: sum(bool(got[(n, a, p)]["right"]) for p in range(1, reps + 1)) for a in ARMS}
                for n in cases}
    scores = {a: sum(per_case[str(n)][a] for n in cases) for a in ARMS}
    fell = [n for n in cases
            if per_case[str(n)]["old"] * 2 > reps and not per_case[str(n)]["new"] * 2 > reps]
    rereads = {a: sum(r["rereads"] > 0 for r in used[a]) for a in ARMS}
    rereads["runs"] = len(used["old"])
    rereads["note"] = "" if rereads["new"] < rereads["old"] else "rereads: no benefit shown"
    found.update(
        verdict="DROP" if scores["new"] < scores["old"] or fell else "KEEP",
        scores=scores, per_case=per_case, fell=fell, rereads=rereads, of=len(used["old"]),
        tokens={a: {k: statistics.median(r[f"{k}_tokens"] for r in used[a]) for k in ("input", "output")}
                for a in ARMS},
        bytes={"packet": {a: {str(r["case"]): r["packet_bytes"] for r in used[a]} for a in ARMS},
               "brief": {str(r["case"]): r["brief_bytes"] for r in used["old"]}},
        flagged=[f"case {r['case']} {r['arm']} r{r['rep']}: {', '.join(r['flags'])}"
                 for a in ARMS for r in used[a] if r["flags"]],
    )
    if found["round"] == REPEAT:
        lost = [n for n in cases if per_case[str(n)]["new"] < per_case[str(n)]["old"]]
        found["lost"] = lost
        if lost:
            found["verdict"] = "DROP"
        reasons.extend(f"case {r['case']} {r['arm']} r{r['rep']}: unread {', '.join(r['unread'])}"
                       for r in records if r.get("unread"))
        if 2 in dropped:
            reasons.append("case 2 was dropped: a run started a whole suite")
        if reasons:
            found["verdict"] = "INCOMPLETE"
    return found


def report(found: dict) -> None:
    print(f"round {found['round']}: {found['verdict']} (R={found['R']}, cases "
          f"{', '.join(map(str, found['cases']))}, dropped {found['dropped'] or 'none'})")
    for reason in found["reasons"]:
        print("  because:", reason)
    if "scores" not in found:
        print(f"  cost ${found['cost_usd']:.2f}")
        return
    print(f"  score: old {found['scores']['old']}/{found['of']}, new {found['scores']['new']}/{found['of']}")
    for n, pair in found["per_case"].items():
        print(f"  case {n}: old {pair['old']}/{found['R']}, new {pair['new']}/{found['R']}")
    rr = found["rereads"]
    print(f"  runs that reread: old {rr['old']} of {rr['runs']}, new {rr['new']} of {rr['runs']}")
    if "lost" in found:
        print(f"  cases lower without the order: {found['lost'] or 'none'}")
    if rr["note"]:
        print(" ", rr["note"])
    for arm in ARMS:
        t = found["tokens"][arm]
        print(f"  median tokens {arm}: input {t['input']:,.0f}, output {t['output']:,.0f}; "
              f"packet bytes {sum(found['bytes']['packet'][arm].values())} over {len(found['cases'])} cases")
    print(f"  brief bytes: {found['bytes']['brief']}")
    for line in found["flagged"]:
        print("  flagged:", line)
    print(f"  cost ${found['cost_usd']:.2f}")


def cmd_decide(args) -> int:
    results = Path(args.results)
    rounds = [(n, read_round(results, n)) for n in range(1, MAX_ROUND + 1)]
    rounds = [(n, recs) for n, recs in rounds if recs]
    if not rounds:
        print("no records to decide on", file=sys.stderr)
        return 2
    found = [decide_round(recs) for _, recs in rounds]
    decision = {"schema": 1, "verdict": found[-1]["verdict"], "round": found[-1]["round"], "rounds": found}
    for one in found:
        report(one)
    stored = results / "decision.json"
    if args.check:
        lines = load_lines(args.lines)
        digest = cases_digest(Path(args.fixtures), lines)
        wrong = []
        for n, recs in rounds:
            if any(r["cases_digest"] != digest for r in recs):
                wrong.append(f"round {n}: the case files or old lines no longer match the records")
            if any(r["new_digest"] != new_digest(lines, n) for r in recs):
                wrong.append(f"round {n}: the new lines no longer match the records")
        for n, recs in rounds:
            for r in recs:
                if not rescorable(r):
                    continue
                now = grade(r["answer"], judge_labels(Path(args.fixtures), r["case"]), r["case"])
                if any(r.get(key) != value for key, value in now.items()):
                    wrong.append(f"round {n}: case {r['case']} {r['arm']} r{r.get('rep')} "
                                 "no longer scores as recorded")
        if not stored.is_file() or json.loads(stored.read_text(encoding="utf-8")) != json.loads(
                json.dumps(decision)):
            wrong.append("decision.json is not what the records give")
        for line in wrong:
            print("CHECK:", line)
        if wrong:
            return 2
    else:
        stored.write_text(sbe.redact(json.dumps(decision, indent=1)) + "\n", encoding="utf-8")
    print("verdict:", decision["verdict"])
    return {"KEEP": 0, "DROP": 1}.get(decision["verdict"], 2)


def cmd_rescore(args) -> int:
    """Score the saved answers of one round again. Launches nothing."""
    results, fixtures = Path(args.results), Path(args.fixtures)
    records = read_round(results, args.round)
    changed = 0
    for r in records:
        if not rescorable(r):
            continue
        now = grade(r["answer"], judge_labels(fixtures, r["case"]), r["case"])
        if any(r.get(key) != value for key, value in now.items()):
            changed += 1
            print(f"case {r['case']} {r['arm']} r{r.get('rep')}: right {r.get('right')} -> {now['right']}, "
                  f"verdict {r.get('verdict')} -> {now['verdict']}, unread {now['unread']}")
            r.update(now)
    if changed:
        write_round(results, args.round, records)
    print(f"round {args.round}: {changed} of {len(records)} records changed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("rehearse", "run", "decide", "rescore"):
        p = sub.add_parser(name)
        p.add_argument("--fixtures", default=str(sbe.FIXTURES))
        p.add_argument("--lines", default=str(LINES))
        if name != "rehearse":
            p.add_argument("--results", default=str(RESULTS))
        if name == "rescore":
            p.add_argument("--round", type=int, required=True)
        if name in ("rehearse", "run"):
            p.add_argument("--repo", default=str(REPO))
            p.add_argument("--out", required=True)
            p.add_argument("--commit")
            p.add_argument("--round", type=int, default=1)
        if name == "run":
            p.add_argument("--claude")
            p.add_argument("--reps", type=int, choices=(2, REPS), default=REPS)
            p.add_argument("--jobs", type=int, default=2)
            p.add_argument("--ceiling-usd", type=float, default=CEILING)
            p.add_argument("--timeout", type=float, default=1800)
            p.add_argument("--resume", action="store_true")
        if name == "decide":
            p.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    return {"rehearse": cmd_rehearse, "run": cmd_run, "decide": cmd_decide,
            "rescore": cmd_rescore}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
