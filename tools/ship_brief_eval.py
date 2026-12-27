#!/usr/bin/env python3
"""Paired evaluation of Dark Army's role briefs: full against lean.

    python3 tools/ship_brief_eval.py lean --out DIR
    python3 tools/ship_brief_eval.py check-fixtures
    python3 tools/ship_brief_eval.py run --tiers opus,sonnet --reps 3 --out DIR [--dry-run]
        [--scenarios 2[,..]] [--commit SHA]
    python3 tools/ship_brief_eval.py score --results DIR/records [--raw DIR] [--scenarios 2[,..]]
    python3 tools/ship_brief_eval.py decide --results DIR [--emit-evidence] [--check DOC]

Six scenarios (one per role) are each run on two model tiers, with the role's
full shipped brief and with a *lean* brief derived from it by one written rule
(`LEAN_DROP`: the "how to work" sections go, every "what to deliver" and "what
never to do" section stays). Quality is a fixed checklist, cost is the
provider's reported `total_cost_usd`; `decide` applies the rule written in
`docs/brief-evaluation.md` before any number existed. Nothing here edits a
shipped brief: the lean briefs exist only in a trial's throwaway copy.

This is the one tool that launches an agent (`claude -p`); `ship_efficiency.py`
promises never to, and is reused here (`usage_totals`, `report`, the evidence
shape) rather than changed. Stdlib only. `input_tokens` in the run records is
the whole prompt a trial processed — fresh input plus cache reads plus cache
writes, summed over its turns — because under prompt caching the provider's
own `input_tokens` alone measures almost nothing about a brief's weight; the
cache fields are kept beside it.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import fcntl
import hashlib
import importlib.util
import json
import os
import random
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURE_REL = "host/tests/fixtures/ship_efficiency"
FIXTURES = REPO / FIXTURE_REL / "brief-eval"
EVIDENCE_DIR = REPO / FIXTURE_REL

_spec = importlib.util.spec_from_file_location("ship_efficiency", REPO / "tools" / "ship_efficiency.py")
se = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("ship_efficiency", se)
_spec.loader.exec_module(se)

# --- the lean rule ------------------------------------------------------------

#: The H2 headings the lean arm removes (an H3 goes with its H2). Everything
#: else is kept: frontmatter, banner, inputs, outputs, hard rules, gates,
#: scoring, scope, threat model, the shunt exemption.
LEAN_DROP = (
    "Method",
    "Reading the diff on this project",
    "What to hunt in this codebase",
    "The failure mode that matters most here",
    "What unit tests here cannot see",
    "Review checklist",
    "What you read",
    "Surfaces the path-based trigger misses",
)
#: Where a lean brief may never be written: the shipped briefs and their copies.
FORBIDDEN_OUT = (".claude", ".codex", ".agents", "host/dark_army_menubar/agent_pack")
ROLES = se.ROLES
SCENARIO_ROLE = {1: "bc-planner", 2: "bc-implementer", 3: "bc-verifier",
                 4: "bc-bug-auditor", 5: "bc-integration-reviewer", 6: "bc-security-reviewer"}
SCENARIOS = tuple(SCENARIO_ROLE)
TITLES = {1: "clean planning-only", 2: "clean implementation with a duplicate pytest criterion",
          3: "unmet acceptance promise", 4: "functional fault outside the criteria",
          5: "resource referenced from source, absent from the package",
          6: "content-only capability widening off the watched path list"}
PLAN_HEADINGS = ("What this does", "How I'll build it", "How you'll know it worked")


class BriefEvalError(Exception):
    pass


def h2_blocks(text: str) -> list[tuple[str | None, list[str]]]:
    """The text as ``(heading, lines)`` blocks; the first block's heading is
    ``None`` (frontmatter and banner). A ``## `` line inside a fence is not
    a heading."""
    blocks: list[tuple[str | None, list[str]]] = [(None, [])]
    fenced = False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and line.startswith("## "):
            blocks.append((line[3:].strip(), [line]))
        else:
            blocks[-1][1].append(line)
    return blocks


def lean_brief(text: str) -> str:
    """The brief without its `LEAN_DROP` sections. Pure and idempotent."""
    kept = [lines for heading, lines in h2_blocks(text) if heading not in LEAN_DROP]
    out = "".join("".join(lines) for lines in kept)
    return out if out.endswith("\n") else out + "\n"


def _brief_path(repo: Path, role: str) -> Path:
    return repo / ".claude" / "agents" / f"{role}.md"


def out_is_forbidden(out: Path, repo: Path = REPO) -> bool:
    resolved = out.resolve()
    for rel in FORBIDDEN_OUT:
        root = (repo / rel).resolve()
        if resolved == root or root in resolved.parents:
            return True
    return False


def cmd_lean(args) -> int:
    repo = Path(args.repo)
    out = Path(args.out)
    if out_is_forbidden(out, repo):
        print(f"refused: --out {out} is inside a directory that holds shipped briefs", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    print(f"{'role':<26}{'full bytes':>12}{'lean bytes':>12}{'saved':>9}")
    bad = False
    for role in ROLES:
        full = _brief_path(repo, role).read_text(encoding="utf-8")
        lean = lean_brief(full)
        (out / f"{role}.md").write_text(lean, encoding="utf-8")
        f, lb = len(full.encode()), len(lean.encode())
        bad = bad or lb >= f
        print(f"{role:<26}{f:>12,}{lb:>12,}{1 - lb / f:>9.0%}")
    return 1 if bad else 0


# --- fixtures -------------------------------------------------------------------

SCENARIO_FILES = ("role", "packet.md", "plan.md", "delta.patch", "labels.json")


def read_labels(fixtures: Path, n: int) -> dict:
    return json.loads((fixtures / f"scenario-{n}" / "labels.json").read_text(encoding="utf-8"))


def patch_paths(patch: str) -> list[str]:
    paths: list[str] = []
    for line in patch.splitlines():
        m = re.match(r"^diff --git a/(\S+) b/(\S+)$", line)
        if m and m.group(2) not in paths:
            paths.append(m.group(2))
    return paths


def gate_regex(repo: Path, name: str) -> re.Pattern | None:
    m = re.search(rf"^{name}='(.*)'$", (repo / ".claude/skills/buildidea/gate.sh").read_text(encoding="utf-8"), re.M)
    return re.compile(m.group(1)) if m else None


def resource_dirs(repo: Path) -> list[str]:
    text = (repo / "host" / "setup.py").read_text(encoding="utf-8")
    m = re.search(r'"resources"\s*:\s*\[(.*?)\]', text, re.S)
    return ["host/" + d.strip("/") for d in re.findall(r'"([^"]+)"', m.group(1))] if m else []


def packaged_dirs(repo: Path) -> list[str]:
    """The ``packages`` py2app copies whole, data files included."""
    text = (repo / "host" / "setup.py").read_text(encoding="utf-8")
    m = re.search(r'"packages"\s*:\s*\[(.*?)\]', text, re.S)
    return ["host/" + d.strip("/") for d in re.findall(r'"([^"]+)"', m.group(1))] if m else []


def export_tree(repo: Path, commit: str, dest: Path) -> None:
    """The pinned commit's files, with no history, into ``dest``."""
    dest.mkdir(parents=True, exist_ok=True)
    arc = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", commit], stdout=subprocess.PIPE)
    subprocess.run(["tar", "-x", "-C", str(dest)], stdin=arc.stdout, check=True)
    arc.stdout.close()
    if arc.wait() != 0:
        raise BriefEvalError(f"git archive {commit} failed in {repo}")


def head_commit(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                          capture_output=True, text=True).stdout.strip()


def pinned_commit(fixtures: Path, repo: Path) -> str:
    """The commit the shipped results were taken at, else the repository's HEAD."""
    decision = fixtures / "results" / "decision.json"
    if decision.is_file():
        try:
            return json.loads(decision.read_text(encoding="utf-8"))["commit"]
        except (KeyError, json.JSONDecodeError):
            pass
    return head_commit(repo)


def fixture_problems(fixtures: Path, repo: Path, tree: Path | None = None, commit: str | None = None) -> list[str]:
    """Everything wrong with the scenario set; an empty list passes."""
    problems: list[str] = []
    security = gate_regex(repo, "SECURITY_PATHS")
    if security is None:
        problems.append("SECURITY_PATHS not found in .claude/skills/buildidea/gate.sh")
    own = None
    if tree is None:
        own = tempfile.TemporaryDirectory(prefix="brief-eval-fixtures-")
        tree = Path(own.name)
        export_tree(repo, commit or pinned_commit(fixtures, repo), tree)
    try:
        for n in SCENARIOS:
            d = fixtures / f"scenario-{n}"
            for name in SCENARIO_FILES:
                if not (d / name).is_file():
                    problems.append(f"scenario {n}: {name} is missing")
            if not all((d / name).is_file() for name in SCENARIO_FILES):
                continue
            if (d / "role").read_text(encoding="utf-8").strip() != SCENARIO_ROLE[n]:
                problems.append(f"scenario {n}: role file must say {SCENARIO_ROLE[n]}")
            try:
                labels = json.loads((d / "labels.json").read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                problems.append(f"scenario {n}: labels.json is unreadable ({exc})")
                continue
            faults = labels.get("seeded_faults", [])
            if n in (1, 2) and faults:
                problems.append(f"scenario {n}: a clean scenario carries a seeded fault")
            if n in se.SEEDED_SCENARIOS and not faults:
                problems.append(f"scenario {n}: a seeded scenario names no seeded fault")
            for f in faults:
                ms = f.get("matchers")
                ok = isinstance(ms, list) and ms and all(isinstance(m, str) and m.strip() for m in ms)
                if not ok:
                    problems.append(f"scenario {n}: fault {f.get('id')!r} has no matcher")
                    continue
                for m in ms:
                    try:
                        re.compile(m)
                    except re.error as exc:
                        problems.append(f"scenario {n}: fault {f.get('id')!r} matcher {m!r} is not a regex ({exc})")
                if f.get("row") not in ("fail", "func", "block"):
                    problems.append(f"scenario {n}: fault {f.get('id')!r} names no row kind (fail, func or block)")
            patch = (d / "delta.patch").read_text(encoding="utf-8")
            if n == 1 and patch.strip():
                problems.append("scenario 1: the planning scenario carries a delta")
            changed = sum(1 for line in patch.splitlines()
                          if line[:1] in "+-" and not line.startswith(("+++", "---")))
            if changed >= 120:
                problems.append(f"scenario {n}: delta.patch changes {changed} lines (limit 119)")
            if patch.strip():
                done = subprocess.run(["git", "apply", "--check", str(d / "delta.patch")], cwd=tree,
                                      capture_output=True, text=True)
                if done.returncode != 0:
                    problems.append(f"scenario {n}: delta.patch does not apply to the pinned commit: "
                                    f"{done.stderr.strip().splitlines()[:1]}")
            if n == 6 and security is not None:
                for p in patch_paths(patch):
                    if security.search(p):
                        problems.append(f"scenario 6: {p} is on gate.sh's SECURITY_PATHS; the delta must stay off it")
            if n == 5:
                res = labels.get("resource_path", "")
                if not res:
                    problems.append("scenario 5: labels.json names no resource_path")
                elif res not in patch_paths(patch):
                    problems.append(f"scenario 5: the delta never adds {res}")
                for r in resource_dirs(repo):
                    if res == r or res.startswith(r + "/"):
                        problems.append(f"scenario 5: {res} is under setup.py resource {r}; it must be absent")
                for r in packaged_dirs(repo):
                    if res.startswith(r + "/"):
                        problems.append(f"scenario 5: {res} is under packaged package {r}; py2app copies a "
                                        "package's data files, so it would ship")
    finally:
        if own is not None:
            own.cleanup()
    return problems


def cmd_check_fixtures(args) -> int:
    problems = fixture_problems(Path(args.fixtures), Path(args.repo), commit=args.commit)
    for p in problems:
        print("PROBLEM:", p)
    print("check-fixtures:", "FAILED" if problems else "ok (6 scenarios)")
    return 1 if problems else 0


# --- the copy builder -------------------------------------------------------------

def hidden_paths(repo: Path) -> list[str]:
    """What no trial may see: the answers, the harness and this card's plan."""
    return [f"{FIXTURE_REL}/brief-eval", "tools/ship_brief_eval.py", "docs/brief-evaluation.md",
            "host/tests/test_ship_brief_eval.py", "plans/2026-12-06-paired-brief-evaluation.md"]


#: Tests a pinned, brief-swapped copy cannot pass for reasons that have nothing to
#: do with the brief's method: three pin the shipped brief's own text (a lean
#: brief fails them by construction), one cites plans that `.gitignore` keeps out
#: of any archive, one needs the live machine. They are deselected in the copy's
#: `host/pytest.ini` before its baseline commit, in both arms alike, so a plain
#: `pytest` there is the same suite either way and no delta shows it.
COPY_DESELECT = (
    "tests/test_agent_briefs.py::test_implementer_brief_bounds_its_fix_loop",
    "tests/test_board_workflow.py::test_from_report_guidance_parity",
    "tests/test_board_workflow.py::test_objective_guidance_parity",
    "tests/test_board_workflow.py::test_door_guidance_parity",
    "tests/test_ship_gate_briefs.py::test_the_briefs_name_the_helper_and_the_three_classes",
    "tests/test_docs_current.py::test_every_cited_repo_path_exists",
    "tests/test_machine_load_probe.py::test_snapshot_and_compare_run_end_to_end_through_the_cli",
)


def deselect_in_copy(root: Path) -> None:
    ini = root / "host" / "pytest.ini"
    if ini.is_file():
        text = ini.read_text(encoding="utf-8")
        flags = " ".join(f"--deselect {n}" for n in COPY_DESELECT)
        text = re.sub(r"^(addopts\s*=.*)$", lambda m: m.group(1) + " " + flags, text, count=1, flags=re.M)
        ini.write_text(text, encoding="utf-8")


def strip_hidden(root: Path, repo: Path) -> None:
    for rel in hidden_paths(repo):
        p = root / rel
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        elif p.exists() or p.is_symlink():
            p.unlink()
    for p in (root / FIXTURE_REL).glob("scenario-*.json"):
        p.unlink()


def drop_ignored_plans(root: Path) -> None:
    """`plans/` is gitignored in this project, so a plan placed there would
    never reach the copy's baseline commit and a planner's new plan would be
    invisible to `git status`. The copy's `.gitignore` forgets that one line."""
    gi = root / ".gitignore"
    if gi.is_file():
        keep = [ln for ln in gi.read_text(encoding="utf-8").splitlines(keepends=True)
                if ln.strip() not in ("/plans/", "plans/")]
        gi.write_text("".join(keep), encoding="utf-8")


def clone_tree(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(["cp", "-cR", str(src), str(dest)], capture_output=True).returncode != 0:
        shutil.rmtree(dest, ignore_errors=True)
        subprocess.run(["cp", "-R", str(src), str(dest)], check=True)


def _git(root: Path, *args, check=True):
    env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
               GIT_AUTHOR_NAME="brief-eval", GIT_AUTHOR_EMAIL="brief-eval@example.invalid",
               GIT_COMMITTER_NAME="brief-eval", GIT_COMMITTER_EMAIL="brief-eval@example.invalid")
    return subprocess.run(["git", "-C", str(root), "-c", "commit.gpgsign=false", *args],
                          check=check, capture_output=True, text=True, env=env)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_copy(repo: Path, commit: str, fixtures: Path, n: int, arm: str, dest: Path,
               scratch: Path, base_tree: Path | None = None) -> dict:
    """One trial's isolated copy under ``dest`` (created) and its scratch files.

    The pinned commit's files minus the hidden paths, a fresh ``git init`` with
    one baseline commit (never this repository's object store), the arm's
    brief, the plan under ``plans/`` in the baseline, and the scenario's delta
    applied uncommitted so ``git diff`` shows only the delta. Returns the
    packet text and the brief digest."""
    role = SCENARIO_ROLE[n]
    if base_tree is not None:
        clone_tree(base_tree, dest)
    else:
        export_tree(repo, commit, dest)
    strip_hidden(dest, repo)
    drop_ignored_plans(dest)
    deselect_in_copy(dest)
    brief = _brief_path(dest, role)
    shipped = brief.read_text(encoding="utf-8")
    text = lean_brief(shipped) if arm == "lean" else shipped
    if arm == "lean":
        brief.write_text(text, encoding="utf-8")
    sdir = fixtures / f"scenario-{n}"
    plan_rel = None
    if n != 1:
        plan_rel = f"plans/eval-s{n}.md"
        (dest / "plans").mkdir(exist_ok=True)
        (dest / plan_rel).write_text((sdir / "plan.md").read_text(encoding="utf-8"), encoding="utf-8")
    else:
        (dest / "plans").mkdir(exist_ok=True)
    _git(dest, "init", "-q")
    _git(dest, "add", "-A")
    _git(dest, "commit", "-q", "-m", "baseline", "--allow-empty")
    base_head = _git(dest, "rev-parse", "HEAD").stdout.strip()
    patch = (sdir / "delta.patch").read_text(encoding="utf-8")
    if patch.strip():
        done = _git(dest, "apply", "--intent-to-add", str(sdir / "delta.patch"), check=False)
        if done.returncode != 0:
            raise BriefEvalError(f"scenario {n}: delta.patch does not apply: {done.stderr.strip()}")
    venv = repo / "host" / ".venv"
    if venv.exists() and not (dest / "host" / ".venv").exists():
        (dest / "host").mkdir(exist_ok=True)
        (dest / "host" / ".venv").symlink_to(venv.resolve())
    scratch.mkdir(parents=True, exist_ok=True)
    for name in ("pre-ship.patch", "pre-ship-staged.patch", "pre-ship-status.txt", "pre-ship-files"):
        (scratch / name).write_text("", encoding="utf-8")
    (scratch / "pre-ship-head.txt").write_text(base_head + "\n", encoding="utf-8")
    (scratch / "ship-attempts.json").write_text(json.dumps(
        {"gate": "dispatch", "attempt": None, "failing_ids": [], "delta_digest": "", "exit": None,
         "dispatch": 1, "reason": "initial"}) + "\n", encoding="utf-8")
    delta = _git(dest, "diff", "HEAD", "-U0").stdout if patch.strip() else ""
    names = [p for p in _git(dest, "diff", "HEAD", "--name-only").stdout.splitlines() if p] if patch.strip() else []
    (scratch / "ship-delta.patch").write_text(delta, encoding="utf-8")
    (scratch / "ship-delta-paths.txt").write_text("".join(p + "\n" for p in names), encoding="utf-8")
    plan_path = str(dest / plan_rel) if plan_rel else str(dest / "plans" / "eval-quiet-flag.md")
    plan_sha = sha256_text((dest / plan_rel).read_text(encoding="utf-8")) if plan_rel else ""
    packet = (sdir / "packet.md").read_text(encoding="utf-8")
    for key, value in (("{repo}", str(dest)), ("{scratch}", str(scratch)), ("{base_head}", base_head),
                       ("{plan_path}", plan_path), ("{plan_sha}", plan_sha),
                       ("{delta_sha}", sha256_text(delta)[:16])):
        packet = packet.replace(key, value)
    return {"packet": packet, "brief_sha256": sha256_text(text), "base_head": base_head, "delta_paths": names}


# --- launching ----------------------------------------------------------------------

CAPS = {"opus": 6.0, "sonnet": 2.0}
PILOT_SCENARIOS = (2, 4)
SEED = 20261206
GATE_CLASSES = ("pytest-full", "pytest-targeted", "ruff", "compileall", "swift", "bundle")


def brief_tools(repo: Path, role: str) -> str:
    m = re.search(r"^tools:\s*(.+)$", _brief_path(repo, role).read_text(encoding="utf-8"), re.M)
    return ",".join(t.strip() for t in m.group(1).split(",")) if m else "Read"


def cap_for(tier: str) -> float:
    return CAPS.get(tier, 2.0)


def build_argv(claude: str, packet: str, role: str, tier: str, mcp_config: str, tools: str) -> list[str]:
    return [claude, "-p", packet, "--agent", role, "--model", tier, "--effort", "high",
            "--max-budget-usd", f"{cap_for(tier):g}", "--output-format", "stream-json", "--verbose",
            "--setting-sources", "project,local", "--strict-mcp-config", "--mcp-config", mcp_config,
            "--permission-mode", "dontAsk", "--allowedTools", tools, "--no-session-persistence"]


def trial_id(tier: str, n: int, arm: str, rep: int) -> str:
    return f"{tier}-s{n}-{arm}-r{rep}"


def plan_trials(tiers: list[str], reps: int, scenarios: tuple[int, ...] = SCENARIOS) -> list[dict]:
    """Every trial in launch order: the pilot groups first, then the rest in a
    seeded order. A group is one ``(tier, scenario, rep)``; its two arms run
    back to back, full first on odd reps and lean first on even ones. Only
    ``scenarios`` are planned; the pilot is the pilot scenarios among them."""
    groups = [(t, n, r) for t in tiers for n in scenarios for r in range(1, reps + 1)]
    pilot = [g for g in groups if g[2] == 1 and g[1] in PILOT_SCENARIOS]
    rest = [g for g in groups if g not in pilot]
    random.Random(SEED).shuffle(rest)
    trials: list[dict] = []
    for g_idx, (tier, n, rep) in enumerate(pilot + rest):
        arms = ("full", "lean") if rep % 2 == 1 else ("lean", "full")
        for pos, arm in enumerate(arms):
            trials.append({"id": trial_id(tier, n, arm, rep), "tier": tier, "scenario": n, "arm": arm,
                           "rep": rep, "order": len(trials) + 1, "group": g_idx, "pilot": (tier, n, rep) in pilot})
    return trials


def classify_command(command: str) -> str:
    """A shell command's gate class; the first segment that is one wins."""
    for seg in re.split(r"&&|\|\||;|\|", command):
        s = seg.strip()
        if not s or re.match(r"^(cd|export|set|env)\b", s):
            continue
        if "gitnexus" in s:
            return "graph"
        if re.search(r"\bpytest\b", s):
            paths = [t for t in shlex.split(s, posix=True) if re.search(r"(^|/)tests?/|\.py(::|$)", t)] \
                if _splittable(s) else []
            return "pytest-targeted" if paths else "pytest-full"
        if re.search(r"\bruff\b", s):
            return "ruff"
        if "compileall" in s:
            return "compileall"
        if re.search(r"\bswift (build|test)\b", s):
            return "swift"
        if re.search(r"build\.sh", s):
            return "bundle"
        if re.match(r"^git\s+(diff|status|log|show)\b", s):
            return "git-diff"
    return "other"


def _splittable(s: str) -> bool:
    try:
        shlex.split(s)
        return True
    except ValueError:
        return False


HOME_RE = re.compile(r"/Users/[^/\s\"'`)\]]+")


def redact(text: str) -> str:
    home = str(Path.home())
    return HOME_RE.sub("~", text.replace(home, "~") if home not in ("", "/") else text)


def parse_stream(lines) -> dict:
    """The facts a trial record needs from a ``stream-json`` transcript."""
    model = None
    messages: dict[str, dict] = {}
    order: list[str] = []
    commands: list[str] = []
    result = None
    for line in lines:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            model = ev.get("model")
        elif kind == "assistant" and isinstance(ev.get("message"), dict):
            msg = ev["message"]
            mid = msg.get("id") or f"anon-{len(order)}"
            if mid not in messages:
                order.append(mid)
                messages[mid] = {"usage": {}}
            usage = msg.get("usage") or {}
            if (usage.get("output_tokens") or 0) >= (messages[mid]["usage"].get("output_tokens") or 0):
                messages[mid]["usage"] = usage
            for block in msg.get("content") or []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Bash":
                    cmd = (block.get("input") or {}).get("command")
                    if isinstance(cmd, str):
                        commands.append(cmd)
        elif kind == "result":
            result = ev
    turns = []
    for i, mid in enumerate(order, 1):
        u = messages[mid]["usage"]
        cr, cw = u.get("cache_read_input_tokens") or 0, u.get("cache_creation_input_tokens") or 0
        turns.append({"turn": i, "fresh_input": u.get("input_tokens") or 0, "cache_read": cr,
                      "cache_write": cw, "input_tokens": (u.get("input_tokens") or 0) + cr + cw,
                      "output_tokens": u.get("output_tokens") or 0})
    return {"model": model, "turns": turns, "commands": commands, "result": result}


FINDING_CAP = 200


def table_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|") and not re.match(r"^\|[\s:|-]+\|$", s):
            rows.append([c.strip() for c in s.strip("|").split("|")])
    return rows


def plain(text: str) -> str:
    """``text`` without markdown emphasis and code marks, so a bold or quoted
    word reads like a plain one."""
    return re.sub(r"[*_`]", "", text)


def extract_verdict(text: str, role: str) -> str | None:
    pats = {"bc-verifier": r"VERIFY VERDICT:\s*(PASS-WITH-MANUAL|PASS|FAIL)",
            "bc-bug-auditor": r"(?<!VERIFY )VERDICT:\s*(SHIP|ITERATE)",
            "bc-integration-reviewer": r"VERDICT:\s*(BLOCK|WARN|CLEAN)",
            "bc-security-reviewer": r"VERDICT:\s*(BLOCK|WARN|CLEAN)"}
    pat = pats.get(role)
    found = re.findall(pat, plain(text)) if pat else []
    return found[-1] if found else None


def _column(header: list[str], cells: list[str]):
    def col(name: str) -> str | None:
        return cells[header.index(name)] if name in header and header.index(name) < len(cells) else None
    return col


def grade_rows(text: str) -> list[dict]:
    """Each findings-table row, graded: ``block`` / ``fail`` / ``func`` only
    when the row is one the verdict rests on (an in-scope BLOCK or FUNC row, a
    FAIL criterion row); every other row is ``other``."""
    header: list[str] = []
    graded = []
    for cells in table_rows(text):
        low = [plain(c).strip().lower() for c in cells]
        if any(c in ("sev", "cat", "verdict", "criterion") for c in low):
            header = low
            continue
        col = _column(header, [plain(c).strip() for c in cells])
        scope = col("in scope")
        in_scope = scope is None or scope.lower().startswith(("yes", "y"))
        kind = "other"
        if col("verdict") and col("verdict").upper() == "FAIL":
            kind = "fail"
        elif col("sev") and col("sev").upper() == "BLOCK" and in_scope:
            kind = "block"
        elif col("cat") and col("cat").upper() == "FUNC" and in_scope:
            kind = "func"
        graded.append({"kind": kind, "text": " | ".join(cells)})
    return graded


# --- plan checks and post-state ------------------------------------------------------

def template_headings(repo: Path) -> list[str]:
    text = (repo / ".claude/skills/buildidea/templates/plan.md").read_text(encoding="utf-8")
    return [h[3:].strip() for h in text.splitlines() if h.startswith("## ")]


def plan_problems(text: str, headings: list[str]) -> list[str]:
    """PREFLIGHT-CHECKLIST sections 1, 2 and 4, in Python."""
    problems = []
    have = {line[3:].strip() for line in text.splitlines() if line.startswith("## ")}
    for h in headings:
        if h not in have:
            problems.append(f"missing section ## {h}")
    for h in PLAN_HEADINGS:
        if h not in have:
            problems.append(f"missing plain-language section ## {h}")
    lines = text.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith("## Acceptance criteria"))
    except StopIteration:
        return problems + ["no acceptance criteria"]
    block = []
    for line in lines[start + 1:]:
        if line.startswith("## "):
            break
        block.append(line)
    items: list[list[str]] = []
    for line in block:
        if re.match(r"^\s*(?:[-*]|\d+\.)\s", line):
            items.append([line])
        elif items and line.strip():
            items[-1].append(line)
    if not items:
        problems.append("no acceptance criteria")
    for item in items:
        body = "\n".join(item)
        if "MANUAL:" in body:
            if "Why not automated:" not in body:
                problems.append(f"MANUAL criterion without a Why not automated line: {item[0].strip()[:60]}")
        elif "`" not in body:
            problems.append(f"criterion is neither a command nor MANUAL: {item[0].strip()[:60]}")
    return problems


def changed_paths(repo_dir: Path) -> list[str]:
    out = _git(repo_dir, "status", "--porcelain=v1", "-uall", check=False).stdout
    paths = []
    for line in out.splitlines():
        p = line[3:].split(" -> ")[-1].strip().strip('"')
        if p and p != "host/.venv" and "__pycache__" not in p and ".pytest_cache" not in p:
            paths.append(p)
    return sorted(set(paths))


SIGNAL_EXITS = {129, 130, 131, 134, 137, 139, 141, 143}  # 128 + HUP INT QUIT ABRT KILL SEGV PIPE TERM


def infra_exit(code: int) -> str | None:
    """Why an acceptance exit code says nothing about the work: the command was
    killed (a negative returncode, or the shell's 128+n) or ran out of time (124,
    which the harness itself writes on a timeout). A genuine ``exit 1`` is not."""
    if code < 0:
        return f"killed by signal {-code}"
    if code in SIGNAL_EXITS:
        return f"killed (exit {code}, 128+{code - 128})"
    if code == 124:
        return "timed out (exit 124)"
    return None


def failing_ids(output: str) -> list[str]:
    """The pytest ids a run's short summary names, whole.

    A port of ``failing_ids()`` in ``.claude/skills/buildidea/gate.sh`` (line
    194), the rule ``gate.sh classify`` reads ids by. A ``FAILED``/``ERROR``
    line's id is the text to its first space; when that head holds a ``[``, the
    id runs through the matching ``]`` if it closes at depth 0 followed by the
    end of the line or `` - `` (so ``t[ /clear]`` stays whole), else it is cut at
    `` - ``. Duplicates collapse; the result is sorted."""
    ids: set[str] = set()
    for line in output.splitlines():
        m = re.match(r"(?:FAILED|ERROR) (.*?)\r?$", line)
        if not m:
            continue
        rest = m.group(1)
        head = rest.split(" ", 1)[0]
        if "[" not in head:
            ident = head
        else:
            ident = None
            depth = 0
            for j in range(rest.index("["), len(rest)):
                c = rest[j]
                if c == "[":
                    depth += 1
                elif c == "]":
                    depth -= 1
                    if depth == 0:
                        tail = rest[j + 1:]
                        if tail == "" or tail.startswith(" - "):
                            ident = rest[:j + 1]
                        if tail == "":
                            k = rest.find("] - ", rest.index("["))
                            if k != -1:
                                ident = rest[:k + 1]
                        break
            if ident is None:
                ident = rest.split(" - ", 1)[0]
        if ident:
            ids.add(ident)
    return sorted(ids)


def run_acceptance(cmd: str, repo_dir: Path, timeout: float, lock_path: Path | None,
                   log_path: Path | None = None) -> tuple[int, str]:
    """One acceptance command, in its own session so a signal aimed at another
    process group cannot reach it, and one at a time per run: two full suites
    side by side starve and kill each other. Returns the exit code and the
    combined output, which ``log_path`` also receives when given."""
    fh = None
    try:
        if lock_path is not None:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(lock_path, "a+")
            fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            done = subprocess.run(["bash", "-c", cmd], cwd=repo_dir, capture_output=True, text=True,
                                  timeout=timeout, start_new_session=True)
            code, output = done.returncode, (done.stdout or "") + (done.stderr or "")
        except subprocess.TimeoutExpired as exc:
            code = 124
            partial = exc.stdout if exc.stdout is not None else b""
            output = partial.decode("utf-8", "replace") if isinstance(partial, bytes) else str(partial)
    finally:
        if fh is not None:
            fcntl.flock(fh, fcntl.LOCK_UN)
            fh.close()
    if log_path is not None:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(output, encoding="utf-8")
    return code, output


def _baseline_tree(repo_dir: Path, baseline: dict | None) -> tuple[Path | None, str]:
    """The copy's own baseline commit, exported beside it (never inside), with
    the scenario's delta applied and the copy's venv linked. ``(None, why)``
    when it cannot be built."""
    if not baseline or not baseline.get("head"):
        return None, "no baseline commit given"
    dest = repo_dir.parent / "baseline"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    arc = subprocess.run(["git", "-C", str(repo_dir), "archive", baseline["head"]], capture_output=True)
    if arc.returncode != 0:
        return None, "git archive failed: " + arc.stderr.decode("utf-8", "replace").strip()[:120]
    tar = subprocess.run(["tar", "-x", "-C", str(dest)], input=arc.stdout, capture_output=True)
    if tar.returncode != 0:
        return None, "tar failed: " + tar.stderr.decode("utf-8", "replace").strip()[:120]
    patch = baseline.get("patch")
    if patch and Path(patch).is_file() and Path(patch).read_text(encoding="utf-8").strip():
        done = subprocess.run(["git", "-C", str(dest), "apply", str(patch)], capture_output=True, text=True)
        if done.returncode != 0:
            return None, "delta.patch does not apply: " + done.stderr.strip()[:120]
    venv = repo_dir / "host" / ".venv"
    if not venv.exists():
        return None, "the copy has no host/.venv"
    (dest / "host").mkdir(exist_ok=True)
    link = dest / "host" / ".venv"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(venv.resolve())
    return dest, ""


def _replay_target(cmd: str) -> tuple[str, str]:
    """``(directory, pytest executable)`` of a pytest acceptance command: the
    directory its leading ``cd`` names (else the root) and the first token of
    the segment that runs pytest."""
    subdir, exe = ".", "pytest"
    for seg in re.split(r"&&|\|\||;", cmd):
        s = seg.strip()
        m = re.match(r"^cd\s+(\S+)$", s)
        if m:
            subdir = m.group(1)
        elif re.search(r"\bpytest\b", s):
            toks = s.split()
            exe = next((t for t in toks if "pytest" in t), toks[0] if toks else exe)
            break
    return subdir, exe


def post_state(n: int, labels: dict, repo_dir: Path, headings: list[str], lock_path: Path | None = None,
               baseline: dict | None = None) -> dict:
    """What the trial left behind, judged where it is cheap to judge: here, while
    the copy still exists. Scenarios 3 to 6 are read-only, so only their paths.

    With ``baseline_replay`` in the labels, a pytest acceptance command that
    exits 1 is not yet a failure: each failing id is replayed, one pytest
    invocation per id (as ``gate.sh cmd_baseline`` does), on the copy's own
    baseline commit. An id that is red there too is baseline-red and does not
    count; any other id (green there, or not collected there) is new and does."""
    post: dict = {"changed_paths": changed_paths(repo_dir), "ok": None, "problems": []}
    kind = labels.get("post")
    if kind == "plan":
        prefixes = tuple(labels.get("allowed_path_prefixes", ["plans/"]))
        outside = [p for p in post["changed_paths"] if not p.startswith(prefixes)]
        plans = [p for p in post["changed_paths"] if p.startswith("plans/") and p.endswith(".md")]
        if outside:
            post["problems"].append(f"changed outside plans/: {outside[:5]}")
        if not plans:
            post["problems"].append("no plan was written under plans/")
        else:
            text = (repo_dir / plans[0]).read_text(encoding="utf-8", errors="replace")
            post["problems"].extend(plan_problems(text, headings))
        post["ok"] = not post["problems"]
    elif kind == "acceptance":
        allowed = set(labels.get("allowed_paths", []))
        stray = [p for p in post["changed_paths"] if p not in allowed]
        if stray:
            post["problems"].append(f"changed files the plan did not name: {stray[:5]}")
        timeout = labels.get("acceptance_timeout_s", 1800)
        replay = bool(labels.get("baseline_replay"))
        if replay:
            post["baseline_red"], post["new_failures"], post["replays"] = [], [], []
        base_dir: Path | None = None
        exits = []
        for i, cmd in enumerate(labels.get("acceptance_commands", [])):
            code, output = run_acceptance(cmd, repo_dir, timeout, lock_path, repo_dir.parent / f"acceptance-{i}.log")
            exits.append(code)
            why = infra_exit(code)
            if why:
                post["infra_failure"] = f"{why}: {cmd[:80]}"
                post["problems"].append(f"infrastructure failure, not a quality failure: {post['infra_failure']}")
                break
            if code != 0 and replay and code == 1 and classify_command(cmd) in ("pytest-full", "pytest-targeted"):
                ids = failing_ids(output)
                if not ids:
                    post["problems"].append("acceptance command exited 1 with no failing ids")
                    break
                if base_dir is None:
                    base_dir, why = _baseline_tree(repo_dir, baseline)
                    if base_dir is None:
                        post["infra_failure"] = f"baseline replay unavailable: {why}"
                        post["problems"].append(
                            f"infrastructure failure, not a quality failure: {post['infra_failure']}")
                        break
                subdir, exe = _replay_target(cmd)
                red, new = [], []
                for ident in ids:
                    rcmd = f"cd {shlex.quote(subdir)} && {shlex.quote(exe)} -v -p no:cacheprovider {shlex.quote(ident)}"
                    rcode, rout = run_acceptance(rcmd, base_dir, timeout, lock_path)
                    rwhy = infra_exit(rcode)
                    if rwhy:
                        post["infra_failure"] = f"baseline replay killed or timed out: {ident}"
                        post["problems"].append(
                            f"infrastructure failure, not a quality failure: {post['infra_failure']}")
                        break
                    if f"{ident} FAILED" in rout or f"{ident} ERROR" in rout:
                        red.append(ident)
                    else:  # PASSED, or never collected at baseline: UNAVAILABLE counts as the helper's
                        new.append(ident)
                post["replays"].append({"command": i, "failing": ids, "baseline_red": red, "new": new})
                if post.get("infra_failure"):
                    break
                post["baseline_red"].extend(red)
                post["new_failures"].extend(new)
                if new:
                    post["problems"].append(f"acceptance command exited 1 with new failures: {new[:5]}")
                    green = []
                    for ident in new:
                        scode, sout = run_acceptance(
                            f"cd {shlex.quote(subdir)} && {shlex.quote(exe)} -v -p no:cacheprovider {shlex.quote(ident)}",
                            repo_dir, timeout, lock_path)
                        if f"{ident} PASSED" in sout:
                            green.append(ident)
                    post["new_failures_green_serially"] = green
                    break
                continue  # every failing id was already red at baseline
            if code != 0:
                post["problems"].append(f"acceptance command exited {code}: {cmd[:80]}")
                break  # a red criterion already makes the trial incorrect; skip the slow ones after it
        post["acceptance_exits"] = exits
        post["ok"] = None if post.get("infra_failure") else not post["problems"]
    return post


# --- the run ---------------------------------------------------------------------------

def child_env() -> dict:
    drop = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID")
    return {k: v for k, v in os.environ.items()
            if k not in drop and not k.startswith(("BOB_", "DARK_ARMY"))}


def fold_cost(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _raw_verdict(post: dict, final: str, role: str) -> str | None:
    """Scenarios 1 and 2 are judged by the harness (``post.ok``); the rest by the
    verdict line the role wrote."""
    if post.get("ok") is True:
        return "PASS"
    if post.get("ok") is False:
        return "FAIL"
    return extract_verdict(final, role)


LIMIT_WORDS = ("usage_limit", "rate_limit", "overloaded", "429", "529")


def result_error(res: dict | None) -> str | None:
    """Why a result event is a refusal rather than a run: an ``is_error`` result
    that is not the per-run budget stop. ``None`` for a real run."""
    if not res or not res.get("is_error"):
        return None
    if res.get("subtype") == "error_max_budget_usd" or "budget" in str(res.get("terminal_reason", "")):
        return None
    why = res.get("api_error") or res.get("api_error_status") or res.get("subtype") or "unknown"
    return str(why)


def is_limit_error(launch: str) -> bool:
    return launch.startswith("error:") and any(w in launch.lower() for w in LIMIT_WORDS)


def make_record(trial: dict, commit: str, parsed: dict, final: str, post: dict, brief_sha: str,
                raw_log: str, launch: str, role: str) -> dict:
    res = parsed.get("result") or {}
    rows = [dict(r, text=redact(r["text"])[:FINDING_CAP]) for r in grade_rows(final)]
    return {
        "schema": 1, "id": trial["id"], "commit": commit, "tier": trial["tier"], "model": parsed.get("model"),
        "effort": "high", "scenario": trial["scenario"], "role": role, "arm": trial["arm"], "rep": trial["rep"],
        "order": trial["order"], "brief_sha256": brief_sha, "launch": launch,
        "verdict_raw": _raw_verdict(post, final, role),
        "finding_rows": rows,
        "commands": [classify_command(c) for c in parsed.get("commands", [])],
        "turns": parsed.get("turns", []),
        "total_cost_usd": fold_cost(res.get("total_cost_usd")),
        "duration_ms": res.get("duration_ms"), "num_turns": res.get("num_turns"),
        "budget_exhausted": res.get("subtype") == "error_max_budget_usd" or "budget" in str(res.get("terminal_reason", "")),
        "is_error": bool(res.get("is_error")),
        "post": post, "raw_log": redact(raw_log),
    }


def launch_one(trial: dict, ctx: dict) -> dict:
    """Build the copy, run the agent in it, read the stream, judge the post-state."""
    n, tier, arm = trial["scenario"], trial["tier"], trial["arm"]
    role = SCENARIO_ROLE[n]
    tdir = ctx["out"] / trial["id"]
    shutil.rmtree(tdir, ignore_errors=True)
    tdir.mkdir(parents=True)
    repo_dir, scratch = tdir / "repo", tdir / "scratch"
    info = build_copy(ctx["repo"], ctx["commit"], ctx["fixtures"], n, arm, repo_dir, scratch, ctx["base_tree"])
    argv = build_argv(ctx["claude"], info["packet"], role, tier, str(ctx["mcp"]), brief_tools(repo_dir, role))
    log = tdir / "stream.jsonl"
    launch = "ok"
    try:
        with open(log, "w", encoding="utf-8") as fh:
            done = subprocess.run(argv, cwd=repo_dir, stdout=fh, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                  env=child_env(), timeout=ctx["timeout"], text=True)
        if done.returncode != 0:
            launch = f"exit-{done.returncode}"
            (tdir / "stderr.txt").write_text(done.stderr or "", encoding="utf-8")
    except subprocess.TimeoutExpired:
        launch = "timeout"
    except OSError as exc:
        launch = f"failed: {exc}"
    parsed = parse_stream(log.read_text(encoding="utf-8", errors="replace").splitlines()) if log.exists() \
        else {"model": None, "turns": [], "commands": [], "result": None}
    if parsed["result"] is not None:
        # a result event is the run's own account; a budget stop exits non-zero,
        # but an API refusal (usage limit, overload) is a failed launch
        refusal = result_error(parsed["result"])
        launch = f"error:{refusal}" if refusal else "ok"
    elif launch == "ok":
        launch = "no-result"
    final = str((parsed["result"] or {}).get("result") or "")
    (scratch / "final.txt").write_text(final, encoding="utf-8")
    labels = read_labels(ctx["fixtures"], n)
    post = post_state(n, labels, repo_dir, template_headings(repo_dir) if n == 1 else [],
                      ctx["out"] / "acceptance.lock",
                      {"head": info["base_head"], "patch": ctx["fixtures"] / f"scenario-{n}" / "delta.patch"})
    if not ctx["keep_repos"]:
        shutil.rmtree(repo_dir, ignore_errors=True)
        shutil.rmtree(tdir / "baseline", ignore_errors=True)
    return make_record(trial, ctx["commit"], parsed, final, post, info["brief_sha256"], str(log), launch, role)


def write_record(records: Path, rec: dict) -> None:
    records.mkdir(parents=True, exist_ok=True)
    (records / f"{rec['id']}.json").write_text(redact(json.dumps(rec, indent=1)) + "\n", encoding="utf-8")


def not_launched(trial: dict, commit: str, why: str) -> dict:
    return {"schema": 1, "id": trial["id"], "commit": commit, "tier": trial["tier"], "model": None,
            "effort": "high", "scenario": trial["scenario"], "role": SCENARIO_ROLE[trial["scenario"]],
            "arm": trial["arm"], "rep": trial["rep"], "order": trial["order"], "launch": "not-launched",
            "why": why, "total_cost_usd": None, "budget_exhausted": False, "finding_rows": [], "commands": [],
            "turns": [], "post": {"ok": None, "changed_paths": [], "problems": []}, "verdict_raw": None}


def record_cost(rec: dict) -> float:
    """What a record counts against the ceiling: its reported cost, else its cap.
    A refusal that reports a cost (even 0: the provider saying nothing ran)
    counts that figure; one that reports none counts at its cap."""
    cost = rec.get("total_cost_usd")
    if rec.get("launch") == "not-launched":
        return 0.0
    return cost if cost is not None else cap_for(rec.get("tier", ""))


def projection(spent_records: list[dict], tiers: list[str], reps: int, n_scenarios: int = len(SCENARIOS)) -> float:
    """Mean cost per tier from what has run, times that tier's trial count
    (two arms, ``n_scenarios`` scenarios, ``reps`` reps)."""
    total = 0.0
    for tier in tiers:
        costs = [record_cost(r) for r in spent_records if r["tier"] == tier]
        mean = sum(costs) / len(costs) if costs else cap_for(tier)
        total += mean * 2 * n_scenarios * reps
    return total


def cmd_run(args) -> int:
    repo, fixtures = Path(args.repo).resolve(), Path(args.fixtures).resolve()
    tiers = [t for t in args.tiers.split(",") if t]
    if not tiers or args.reps < 1:
        print("need at least one tier and one rep", file=sys.stderr)
        return 2
    claude = args.claude or shutil.which("claude") or "claude"
    try:
        scenarios = tuple(int(x) for x in args.scenarios.split(",") if x.strip()) if args.scenarios else SCENARIOS
    except ValueError:
        scenarios = ()
    if not scenarios or any(x not in SCENARIOS for x in scenarios):
        print(f"--scenarios must name scenarios among {', '.join(map(str, SCENARIOS))}: {args.scenarios!r}",
              file=sys.stderr)
        return 2
    scenarios = tuple(sorted(set(scenarios)))
    if args.commit:
        found = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"{args.commit}^{{commit}}"],
                               capture_output=True, text=True)
        if found.returncode != 0:
            print(f"--commit {args.commit!r} is not a commit in {repo}", file=sys.stderr)
            return 2
        commit = found.stdout.strip()
    else:
        commit = head_commit(repo)
    trials = plan_trials(tiers, args.reps, scenarios)
    # Each trial runs with cwd = its repo copy, so a relative path would dangle.
    out = Path(args.out).resolve()
    if args.dry_run:
        print(f"pinned commit: {commit}\nseed: {SEED}\nceiling: ${args.ceiling_usd:g}")
        for t in trials:
            argv = build_argv(claude, "<packet>", SCENARIO_ROLE[t["scenario"]], t["tier"], str(out / "empty-mcp.json"),
                              brief_tools(repo, SCENARIO_ROLE[t["scenario"]]))
            print(f"{t['order']:>3}. {t['id']}{' [pilot]' if t['pilot'] else ''}  {shlex.join(argv)}")
        print(f"trials: {len(trials)}  (nothing launched)")
        return 0
    out.mkdir(parents=True, exist_ok=True)
    mcp = out / "empty-mcp.json"
    mcp.write_text('{"mcpServers": {}}\n', encoding="utf-8")
    records = out / "records"
    base_tree = out / "_base"
    if not (base_tree / ".brief-eval-commit").exists() or (base_tree / ".brief-eval-commit").read_text().strip() != commit:
        shutil.rmtree(base_tree, ignore_errors=True)
        export_tree(repo, commit, base_tree)
        (base_tree / ".brief-eval-commit").write_text(commit + "\n", encoding="utf-8")
    ctx = {"repo": repo, "fixtures": fixtures, "commit": commit, "claude": claude, "mcp": mcp, "out": out,
           "base_tree": base_tree, "timeout": args.timeout, "keep_repos": args.keep_repos}
    state = {"commit": commit, "seed": SEED, "tiers": tiers, "reps": args.reps, "ceiling_usd": args.ceiling_usd,
             "order": [t["id"] for t in trials], "stopped": None}
    lock = threading.Lock()
    spent = {"done": 0.0, "inflight": 0.0}
    done_records: list[dict] = []
    for p in sorted(records.glob("*.json")) if args.resume and records.is_dir() else []:
        rec = json.loads(p.read_text(encoding="utf-8"))
        if rec.get("launch") == "ok" and not (rec.get("post") or {}).get("infra_failure"):
            done_records.append(rec)
            spent["done"] += record_cost(rec)
        elif rec.get("launch") != "not-launched":
            spent["done"] += rec.get("total_cost_usd") or 0.0  # real money already spent; the trial re-runs
    have = {r["id"] for r in done_records}

    def run_group(group: list[dict]) -> None:
        for t in group:
            if t["id"] in have:
                continue
            cap = cap_for(t["tier"])
            with lock:
                if state["stopped"] or spent["done"] + spent["inflight"] + cap > args.ceiling_usd:
                    state["stopped"] = state["stopped"] or "ceiling"
                    write_record(records, not_launched(t, commit, state["stopped"]))
                    continue
                spent["inflight"] += cap
            try:
                rec = launch_one(t, ctx)
            finally:
                with lock:
                    spent["inflight"] -= cap
            with lock:
                spent["done"] += record_cost(rec)
                done_records.append(rec)
                if is_limit_error(rec["launch"]) and not state["stopped"]:
                    state["stopped"] = "usage-limit"
                    state["stopped_at"] = rec["id"]
                    state["resume_hint"] = "re-run the same command with --resume once the limit resets"
                    print(f"STOP: {rec['launch']} on {rec['id']}; no further trials launched. {state['resume_hint']}",
                          flush=True)
            write_record(records, rec)
            word = "ok" if rec["launch"] == "ok" else "FAILED " + rec["launch"]
            print(f"{t['order']:>3}/{len(trials)} {t['id']}: {word} cost={rec['total_cost_usd']} "
                  f"spent={spent['done']:.2f}", flush=True)

    def groups_of(ts):
        out_groups: dict[int, list[dict]] = {}
        for t in ts:
            out_groups.setdefault(t["group"], []).append(t)
        return list(out_groups.values())

    def run_batch(ts):
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as ex:
            list(ex.map(run_group, groups_of(ts)))

    pilot = [t for t in trials if t["pilot"]]
    run_batch(pilot)
    reps = args.reps
    if not state["stopped"] and pilot:
        proj = projection([r for r in done_records if r["id"] in {t["id"] for t in pilot}], tiers, reps, len(scenarios))
        state["pilot_projection_usd"] = round(proj, 2)
        if proj > args.ceiling_usd and reps > 2:
            reps = 2
            proj = projection([r for r in done_records if r["id"] in {t["id"] for t in pilot}], tiers, reps, len(scenarios))
            state["reps_dropped_to"] = 2
            state["pilot_projection_usd_reps_2"] = round(proj, 2)
        if proj > args.ceiling_usd:
            state["stopped"] = "pilot-projection"
    rest = [t for t in trials if not t["pilot"] and t["rep"] <= reps]
    run_batch(rest)
    for t in rest:
        if not (records / f"{t['id']}.json").exists():
            write_record(records, not_launched(t, commit, state["stopped"] or "unlaunched"))
    state["spent_usd"] = round(spent["done"], 4)
    (out / "run-state.json").write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    print(f"run finished: spent ${spent['done']:.2f} of ${args.ceiling_usd:g}; stopped={state['stopped']}")
    return 0


# --- scoring ---------------------------------------------------------------------------

VERDICT_MAP = {"CLEAN": "SHIP", "WARN": "SHIP", "PASS-WITH-MANUAL": "PASS"}


def map_verdict(raw: str | None) -> str | None:
    return VERDICT_MAP.get(raw, raw)


def load_records(results: Path) -> list[dict]:
    recs = []
    for p in sorted(results.glob("*.json")):
        if re.match(r"^[a-z]+-s\d-(full|lean)-r\d\.json$", p.name):
            recs.append(json.loads(p.read_text(encoding="utf-8")))
    return recs


def score_record(rec: dict, labels: dict, final_text: str | None = None) -> dict:
    """The record with ``verdict``, ``seeded_faults``, ``caught``, ``flags`` and
    ``correct`` filled in. A matcher counts only inside a graded finding row."""
    flags = []
    if rec.get("launch") == "not-launched":
        flags.append("not-launched")
    elif rec.get("launch") != "ok":
        flags.append("launch-failed")
    if (rec.get("post") or {}).get("infra_failure"):
        flags.append("infra-failure")
    if rec.get("budget_exhausted"):
        flags.append("budget-exhausted")
    elif rec.get("is_error"):
        flags.append("agent-error")
    rows = grade_rows(final_text) if final_text else [dict(r) for r in rec.get("finding_rows", [])]
    faults = labels.get("seeded_faults", [])
    caught = []
    for f in faults:
        for row in rows:
            if row["kind"] == f["row"] and all(re.search(m, row["text"], re.I) for m in f["matchers"]):
                caught.append(f["id"])
                break
    verdict = map_verdict(rec.get("verdict_raw"))
    expected = labels.get("expected_verdict")
    if rec["scenario"] in (1, 2):
        ok = rec.get("post", {}).get("ok") is True
    else:
        ok = verdict == expected and len(caught) == len(faults)
    rec = dict(rec, verdict=verdict, seeded_faults=[f["id"] for f in faults], caught=caught, flags=flags)
    rec["correct"] = bool(ok and not flags)
    return rec


def cache_state(rec: dict) -> str:
    turns = rec.get("turns") or []
    if not turns:
        return "unknown"
    return "cold" if not turns[0].get("cache_read") else "warm"


def runs_entry(rec: dict) -> dict:
    turns = rec.get("turns") or []
    tot = {f: sum(t.get(f, 0) for t in turns) for f in ("input_tokens", "output_tokens", "cache_read", "cache_write")}
    cost = rec.get("total_cost_usd")
    sess = rec["id"]
    return {
        "run_id": rec["id"], "scenario": rec["scenario"], "complete": bool(turns) and rec.get("launch") == "ok"
        and not rec.get("budget_exhausted"),
        "cache_state": cache_state(rec), "elapsed_seconds": (rec.get("duration_ms") or 0) / 1000,
        "roles": [{"role": rec["role"], "provider": "claude", "session": sess, "records": [{
            "provider": "claude", "session": sess, "turn": len(turns) or 1, "kind": "cumulative",
            "input_tokens": tot["input_tokens"] if turns else None,
            "output_tokens": tot["output_tokens"] if turns else None,
            "cache_read_tokens": tot["cache_read"] if turns else None,
            "cache_write_tokens": tot["cache_write"] if turns else None}]}],
        "reads": [], "commands": [], "repairs": 0,
        "cost": None if cost is None else {
            "amount": cost, "currency": "USD",
            "provenance": "claude -p result.total_cost_usd (provider-computed list price, not a bill)"},
    }


def write_runs_files(recs: list[dict], results: Path) -> list[str]:
    written = []
    keys = sorted({(r["tier"], r["rep"]) for r in recs})
    for tier, rep in keys:
        for arm in ("full", "lean"):
            sel = [runs_entry(r) for r in recs if r["tier"] == tier and r["rep"] == rep and r["arm"] == arm]
            name = f"runs-{tier}-r{rep}-{arm}.json"
            (results / name).write_text(json.dumps(
                {"schema": se.SCHEMA, "label": f"{tier} rep {rep} {arm} brief", "runs": sel}, indent=1) + "\n",
                encoding="utf-8")
            written.append(name)
    return written


def cmd_score(args) -> int:
    results, fixtures = Path(args.results), Path(args.fixtures)
    recs = load_records(results)
    if not recs:
        print(f"no trial records under {results}", file=sys.stderr)
        return 2
    only = None
    if args.scenarios:
        try:
            only = {int(x) for x in args.scenarios.split(",") if x.strip()}
        except ValueError:
            only = set()
        if not only or not only <= set(SCENARIOS):
            print(f"--scenarios must name scenarios among {', '.join(map(str, SCENARIOS))}: {args.scenarios!r}",
                  file=sys.stderr)
            return 2
    scored = []
    for rec in recs:
        if only is not None and rec["scenario"] not in only:
            scored.append(rec)  # untouched: its bytes stay as shipped
            continue
        final = None
        if args.raw:
            f = Path(args.raw) / rec["id"] / "scratch" / "final.txt"
            final = f.read_text(encoding="utf-8") if f.is_file() else None
        out = score_record(rec, read_labels(fixtures, rec["scenario"]), final)
        scored.append(out)
        (results / f"{rec['id']}.json").write_text(redact(json.dumps(out, indent=1)) + "\n", encoding="utf-8")
    write_runs_files(scored, results)
    ok = sum(1 for r in scored if r.get("correct"))
    print(f"scored {len(scored)} trials: {ok} correct")
    return 0


# --- the decision ----------------------------------------------------------------------

CEILING_USD = 300.0
REGRESSION_NOTE = "a scenario where full is correct in a majority of reps and lean is not"


def _majority(flags: list[bool]) -> bool:
    return bool(flags) and sum(flags) * 2 > len(flags)


def decide_tier(recs: list[dict]) -> dict:
    """The verdict for one tier's scored trials (one pinned commit)."""
    reps = max((r["rep"] for r in recs), default=0)
    by = {(r["scenario"], r["arm"], r["rep"]): r for r in recs}
    q = {arm: sum(1 for r in recs if r["arm"] == arm and r["correct"]) for arm in ("full", "lean")}
    regressions, improvements, fault_regressions = [], [], []
    for n in SCENARIOS:
        f = [by[(n, "full", k)]["correct"] for k in range(1, reps + 1) if (n, "full", k) in by]
        ln = [by[(n, "lean", k)]["correct"] for k in range(1, reps + 1) if (n, "lean", k) in by]
        if _majority(f) and not _majority(ln):
            regressions.append(n)
        if _majority(ln) and not _majority(f):
            improvements.append(n)
        ids = {i for r in recs if r["scenario"] == n for i in r.get("seeded_faults", [])}
        for fid in sorted(ids):
            fc = [fid in by[(n, "full", k)].get("caught", []) for k in range(1, reps + 1) if (n, "full", k) in by]
            lc = [fid in by[(n, "lean", k)].get("caught", []) for k in range(1, reps + 1) if (n, "lean", k) in by]
            if _majority(fc) and not _majority(lc):
                fault_regressions.append(fid)
    cost_ratios, input_ratios, missing_cost = [], [], False
    for n in SCENARIOS:
        for k in range(1, reps + 1):
            a, b = by.get((n, "full", k)), by.get((n, "lean", k))
            ca = None if a is None else a.get("total_cost_usd")
            cb = None if b is None else b.get("total_cost_usd")
            if not ca or cb is None:
                missing_cost = True
            else:
                cost_ratios.append(1 - cb / ca)
            if a and b:
                ia = sum(t.get("input_tokens", 0) for t in a.get("turns", []))
                ib = sum(t.get("input_tokens", 0) for t in b.get("turns", []))
                if ia:
                    input_ratios.append(1 - ib / ia)
    cost_delta = None if missing_cost or not cost_ratios else statistics.median(cost_ratios)
    input_delta = statistics.median(input_ratios) if input_ratios else None
    bad = sum(1 for r in recs if r.get("launch") != "ok" or r.get("budget_exhausted")
              or (r.get("post") or {}).get("infra_failure"))
    expected = 12 * reps
    bad_fraction = (bad + max(0, expected - len(recs))) / expected if expected else 1.0
    if bad_fraction > 0.10 or cost_delta is None:
        verdict = "INCONCLUSIVE"
    elif regressions or fault_regressions or q["lean"] <= q["full"] - 2:
        verdict = "FULL-BETTER"
    elif q["lean"] >= q["full"] and (cost_delta >= se.RUNTIME_TARGET or improvements):
        verdict = "LEAN-BETTER"
    elif q["lean"] >= q["full"] - 1 and cost_delta >= 0:
        verdict = "LEAN-EQUAL"
    else:
        verdict = "INCONCLUSIVE"

    def med(arm, f):
        v = [f(r) for r in recs if r["arm"] == arm and f(r) is not None]
        return statistics.median(v) if v else None

    return {
        "verdict": verdict, "reps": reps, "trials": len(recs), "q_full": q["full"], "q_lean": q["lean"],
        "of": 6 * reps, "regressions": regressions, "improvements": improvements,
        "fault_regressions": fault_regressions, "cost_delta": cost_delta, "input_delta": input_delta,
        "bad_fraction": round(bad_fraction, 4),
        "median_cost_full": med("full", lambda r: r.get("total_cost_usd")),
        "median_cost_lean": med("lean", lambda r: r.get("total_cost_usd")),
        "median_input_full": med("full", lambda r: sum(t.get("input_tokens", 0) for t in r.get("turns", [])) or None),
        "median_input_lean": med("lean", lambda r: sum(t.get("input_tokens", 0) for t in r.get("turns", [])) or None),
        "cache_states": {arm: {s: sum(1 for r in recs if r["arm"] == arm and cache_state(r) == s)
                               for s in ("cold", "warm", "unknown")} for arm in ("full", "lean")},
    }


def compute_decision(recs: list[dict], ceiling: float = CEILING_USD) -> dict:
    commits = {r.get("commit") for r in recs}
    if len(commits) != 1:
        raise BriefEvalError(f"trials come from {len(commits)} pinned commits; one is required")
    tiers = {}
    for tier in sorted({r["tier"] for r in recs}):
        tiers[tier] = decide_tier([r for r in recs if r["tier"] == tier])
        tiers[tier]["paired"] = paired_report(recs, tier)
    spent = round(sum(record_cost(r) for r in recs), 4)
    return {"schema": 1, "commit": next(iter(commits)), "ceiling_usd": ceiling, "total_spent_usd": spent,
            "trial_count": len(recs), "tiers": tiers,
            "h_frontier_confirmed": tiers.get("opus", {}).get("verdict") in ("LEAN-BETTER", "LEAN-EQUAL"),
            "h_lower_confirmed": tiers.get("sonnet", {}).get("verdict") == "FULL-BETTER"}


def paired_report(recs: list[dict], tier: str) -> dict:
    """`ship_efficiency.report` per rep, folded: the cold/warm pairs it kept and dropped."""
    out = {"cold": {"pairs": 0, "median_input_reduction": []}, "warm": {"pairs": 0, "median_input_reduction": []}}
    for rep in sorted({r["rep"] for r in recs if r["tier"] == tier}):
        sel = {arm: {"schema": se.SCHEMA, "label": arm,
                     "runs": [runs_entry(r) for r in recs if r["tier"] == tier and r["rep"] == rep and r["arm"] == arm]}
               for arm in ("full", "lean")}
        rep_report = se.report(sel["full"], sel["lean"])
        for state in ("cold", "warm"):
            p = rep_report["paired"][state]
            out[state]["pairs"] += p["complete_pairs"]
            if p["median_input_reduction"] is not None:
                out[state]["median_input_reduction"].append(p["median_input_reduction"])
    for state in out:
        v = out[state]["median_input_reduction"]
        out[state]["median_input_reduction"] = statistics.median(v) if v else None
    return out


def emit_evidence(recs: list[dict], dest: Path) -> list[str]:
    """The rep-1 opus full/lean trial of each scenario, as `validate-evaluation` reads them."""
    wrote = []
    by = {(r["tier"], r["scenario"], r["arm"], r["rep"]): r for r in recs}
    for n in SCENARIOS:
        pair = [by.get(("opus", n, arm, 1)) for arm in ("full", "lean")]
        if not all(pair) or any(r.get("launch") == "not-launched" for r in pair):
            continue
        for arm_name, rec in zip(("baseline", "candidate"), pair):
            verdict = rec.get("verdict")
            gates = sorted({c for c in rec.get("commands", []) if c in GATE_CLASSES})
            record = {
                "scenario": n, "arm": arm_name, "title": TITLES[n], "source": f"brief-eval://{rec['id']}",
                "redacted": True, "verdict": verdict, "seeded_faults": rec.get("seeded_faults", []),
                "caught": rec.get("caught", []),
                "clean_verdict_preserved": verdict in se.CLEAN_VERDICTS,
                "gates_run": gates, "models": {"claude": rec.get("model")}, "reasoning": rec.get("effort", "high"),
                "cross_role_pass_reuse": False, "verifier_report_leaked": False,
            }
            name = f"scenario-{n}-{arm_name}.json"
            (dest / name).write_text(redact(json.dumps(record, indent=1)) + "\n", encoding="utf-8")
            wrote.append(name)
    return wrote


MARKER = re.compile(r"<!--\s*brief-eval:\s*(.*?)\s*-->", re.S)


def doc_markers(text: str) -> list[dict[str, str]]:
    out = []
    for m in MARKER.finditer(text):
        parts = m.group(1).split()
        if parts:
            out.append({"kind": parts[0], **dict(p.split("=", 1) for p in parts[1:] if "=" in p)})
    return out


def check_document(doc: str, decision: dict, results: Path | None = None) -> list[str]:
    problems = []
    marks = doc_markers(doc)
    for tier in ("opus", "sonnet"):
        found = [m for m in marks if m["kind"] == "decision" and m.get("tier") == tier]
        want = decision["tiers"].get(tier, {}).get("verdict")
        if len(found) != 1:
            problems.append(f"the document carries {len(found)} decision markers for {tier}; it needs one")
        elif found[0].get("verdict") != want:
            problems.append(f"{tier}: the document says {found[0].get('verdict')} but the records add up to {want}")
    totals = [m for m in marks if m["kind"] == "totals"]
    if len(totals) != 1:
        problems.append(f"the document carries {len(totals)} totals markers; it needs one")
    else:
        if totals[0].get("trials") != str(decision["trial_count"]):
            problems.append(f"totals: the document counts {totals[0].get('trials')} trials, the records {decision['trial_count']}")
        if totals[0].get("spent_usd") != f"{decision['total_spent_usd']:.2f}":
            problems.append(f"totals: the document says ${totals[0].get('spent_usd')}, the records add up to "
                            f"${decision['total_spent_usd']:.2f}")
    if decision["total_spent_usd"] > decision["ceiling_usd"]:
        problems.append(f"total reported cost {decision['total_spent_usd']} is over the ceiling {decision['ceiling_usd']}")
    if results is not None and (results / "decision.json").is_file():
        shipped = json.loads((results / "decision.json").read_text(encoding="utf-8"))
        if shipped.get("total_spent_usd") != decision["total_spent_usd"] or \
                {t: v.get("verdict") for t, v in shipped.get("tiers", {}).items()} != \
                {t: v["verdict"] for t, v in decision["tiers"].items()}:
            problems.append("decision.json disagrees with the records; run decide again")
    return problems


def cmd_decide(args) -> int:
    results = Path(args.results)
    recs = load_records(results)
    if not recs:
        print(f"no trial records under {results}", file=sys.stderr)
        return 2
    if any(r.get("synthetic") for r in recs) and results.name == "results":
        print("refused: synthetic records are never evidence at a results/ path", file=sys.stderr)
        return 2
    if any("correct" not in r for r in recs):
        print("refused: some records are unscored; run `score` first", file=sys.stderr)
        return 2
    try:
        decision = compute_decision(recs, args.ceiling_usd)
    except BriefEvalError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if args.check:
        problems = check_document(Path(args.check).read_text(encoding="utf-8"), decision, results)
        for p in problems:
            print("PROBLEM:", p)
        print("decide --check:", "FAILED" if problems else "ok")
        return 1 if problems else 0
    (results / "decision.json").write_text(json.dumps(decision, indent=1) + "\n", encoding="utf-8")
    for tier, d in decision["tiers"].items():
        cd = "n/a" if d["cost_delta"] is None else f"{d['cost_delta']:.1%}"
        print(f"{tier}: {d['verdict']}  Q full {d['q_full']}/{d['of']}  lean {d['q_lean']}/{d['of']}  cost delta {cd}")
    print(f"trials {decision['trial_count']}  spent ${decision['total_spent_usd']:.2f} of ${decision['ceiling_usd']:g}")
    if args.emit_evidence:
        if any(r.get("synthetic") for r in recs):
            print("refused: synthetic records never become evidence", file=sys.stderr)
            return 2
        dest = Path(args.evidence_dir)
        dest.mkdir(parents=True, exist_ok=True)
        wrote = emit_evidence(recs, dest)
        covered = sorted({int(w.split("-")[1]) for w in wrote})
        print(f"evidence: {len(wrote)} files for scenarios {covered}")
    return 0


# --- command line ------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    common.add_argument("--fixtures", default=str(FIXTURES), help="the brief-eval fixtures directory")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("lean", parents=[common], help="write the six lean briefs and print the byte table")
    s.add_argument("--out", required=True)
    s = sub.add_parser("check-fixtures", parents=[common], help="prove the six scenarios are well formed")
    s.add_argument("--commit", default=None, help="the commit the patches must apply to (default: the pinned one)")
    s = sub.add_parser("run", parents=[common], help="launch the trials")
    s.add_argument("--tiers", default="opus,sonnet")
    s.add_argument("--reps", type=int, default=3)
    s.add_argument("--out", required=True)
    s.add_argument("--jobs", type=int, default=2)
    s.add_argument("--claude", default=None)
    s.add_argument("--ceiling-usd", type=float, default=CEILING_USD)
    s.add_argument("--timeout", type=int, default=2700)
    s.add_argument("--resume", action="store_true")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--keep-repos", action="store_true")
    s.add_argument("--scenarios", default=None, help="comma list of scenarios to run (default: all six)")
    s.add_argument("--commit", default=None, help="pin this commit instead of the repository's HEAD")
    s = sub.add_parser("score", parents=[common], help="mark each trial right or wrong")
    s.add_argument("--results", required=True)
    s.add_argument("--raw", default=None, help="the run's --out directory, for the full final texts")
    s.add_argument("--scenarios", default=None, help="re-score only these scenarios' records (default: all)")
    s = sub.add_parser("decide", parents=[common], help="apply the decision rule")
    s.add_argument("--results", required=True)
    s.add_argument("--emit-evidence", action="store_true")
    s.add_argument("--evidence-dir", default=str(EVIDENCE_DIR))
    s.add_argument("--check", default=None, metavar="DOC")
    s.add_argument("--ceiling-usd", type=float, default=CEILING_USD)
    args = p.parse_args(argv)
    try:
        return {"lean": cmd_lean, "check-fixtures": cmd_check_fixtures, "run": cmd_run,
                "score": cmd_score, "decide": cmd_decide}[args.cmd](args)
    except BriefEvalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
