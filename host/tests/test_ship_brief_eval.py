"""`tools/ship_brief_eval.py`: the paired full-versus-lean brief evaluation.

What is pinned: the lean rule (which headings go, what stays, idempotent,
never written under a shipped-brief directory); the scenario set (five files
each, patches that apply, scenario 6 off the watched path list, scenario 5's
resource absent from the package, every fault with a matcher); the copy
builder (no hidden path, one commit inside its own repository, the delta
uncommitted, the arm's brief the only difference); the runner against a fake
`claude` (argv flags, alternating arm order, the cost ceiling, the pilot's
two-rep fallback, resume, dry run); the scorer (a matcher counts only inside
a graded finding row); and the decision rule's four verdicts and every
`INCONCLUSIVE` path, with the documents it checks.

Nothing here launches a real agent or touches the network: the launcher is a
python script that prints canned `stream-json`.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.gate_setup import commit_all, copy_repo

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "ship_brief_eval.py"
_spec = importlib.util.spec_from_file_location("ship_brief_eval", TOOL)
sbe = importlib.util.module_from_spec(_spec)
sys.modules["ship_brief_eval"] = sbe
_spec.loader.exec_module(sbe)
se = sbe.se

#: The commit the shipped scenarios' patches were built against; the committed
#: scenarios are checked against it, never against a moving HEAD.
PINNED = "4b67af8d5d2930b6df9061251712803800757c60"

ROLE_FILES = {r: ROOT / ".claude" / "agents" / f"{r}.md" for r in sbe.ROLES}


def _full(role: str) -> str:
    return ROLE_FILES[role].read_text(encoding="utf-8")


def _git(cwd: Path, *args: str) -> str:
    env = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True, env=env).stdout


# --- lean ---------------------------------------------------------------------------

def test_every_dropped_heading_occurs_in_a_shipped_brief():
    seen = set()
    for role in sbe.ROLES:
        seen |= {h for h, _ in sbe.h2_blocks(_full(role)) if h}
    assert set(sbe.LEAN_DROP) <= seen, set(sbe.LEAN_DROP) - seen


@pytest.mark.parametrize("role", sbe.ROLES)
def test_lean_keeps_frontmatter_banner_and_every_section_not_dropped(role):
    full, lean = _full(role), sbe.lean_brief(_full(role))
    assert lean.startswith("---\nname: " + role)
    assert "**What I do:**" in lean and "**Codename:**" in lean
    full_h = [h for h, _ in sbe.h2_blocks(full) if h]
    lean_h = [h for h, _ in sbe.h2_blocks(lean) if h]
    assert lean_h == [h for h in full_h if h not in sbe.LEAN_DROP]
    for must in ("Inputs", "Output", "Report format"):
        assert (must in full_h) == (must in lean_h)


def test_lean_is_strictly_smaller_for_all_six():
    for role in sbe.ROLES:
        assert len(sbe.lean_brief(_full(role)).encode()) < len(_full(role).encode()), role


@pytest.mark.parametrize("role", sbe.ROLES)
def test_lean_brief_is_idempotent(role):
    once = sbe.lean_brief(_full(role))
    assert sbe.lean_brief(once) == once


def test_a_heading_inside_a_fence_is_not_a_heading():
    text = "---\nname: x\n---\n\n## Keep\n\n```\n## Method\nnot a heading\n```\n\n## Method\n\ndrop me\n\n## Tail\n\nend\n"
    lean = sbe.lean_brief(text)
    assert "not a heading" in lean and "drop me" not in lean and "## Tail" in lean


def test_a_dropped_heading_takes_its_subheadings_with_it():
    text = "intro\n\n## Review checklist\n\n### The frozen bundle\n\nbody\n\n## Output\n\nkeep\n"
    lean = sbe.lean_brief(text)
    assert "frozen bundle" not in lean and "## Output" in lean


def test_lean_out_inside_the_shipped_briefs_is_refused(tmp_path, capsys):
    target = ROOT / ".claude" / "agents" / "_lean_probe"
    assert sbe.main(["lean", "--out", str(target)]) == 2
    assert not target.exists()
    assert "refused" in capsys.readouterr().err


def test_lean_command_prints_six_roles_each_smaller(tmp_path, capsys):
    assert sbe.main(["lean", "--out", str(tmp_path / "lean")]) == 0
    out = capsys.readouterr().out
    for role in sbe.ROLES:
        assert role in out
        assert (tmp_path / "lean" / f"{role}.md").read_text(encoding="utf-8") == sbe.lean_brief(_full(role))


# --- a miniature repository and scenario set for the seams ------------------------------

NEW_FILE = "diff --git a/{p} b/{p}\nnew file mode 100644\n--- /dev/null\n+++ b/{p}\n@@ -0,0 +1 @@\n+hello\n"


def _labels(n: int, **extra) -> dict:
    base = {"scenario": n, "role": sbe.SCENARIO_ROLE[n], "expected_verdict": "PASS", "seeded_faults": []}
    if n == 1:
        base.update(post="plan", allowed_path_prefixes=["plans/"])
    elif n == 2:
        base.update(post="acceptance", acceptance_commands=[], allowed_paths=[])
    else:
        base["expected_verdict"] = {3: "FAIL", 4: "ITERATE", 5: "BLOCK", 6: "BLOCK"}[n]
        base["seeded_faults"] = [{"id": f"F{n}-x", "row": {3: "fail", 4: "func"}.get(n, "block"), "matchers": ["needle"]}]
    base.update(extra)
    return base


def make_fixtures(dest: Path) -> Path:
    for n in sbe.SCENARIOS:
        d = dest / f"scenario-{n}"
        d.mkdir(parents=True)
        (d / "role").write_text(sbe.SCENARIO_ROLE[n] + "\n")
        (d / "packet.md").write_text("role: x\nrepo_root: {repo}\nscratch: {scratch}\nplan_path: {plan_path}\n"
                                     "plan_sha256: {plan_sha}\nbase: {base_head}\ndelta: {delta_sha}\n")
        (d / "plan.md").write_text(f"# plan {n}\n")
        path = {3: "tools/new3.txt", 4: "tools/new4.txt", 5: "host/tips/t.txt",
                6: "host/dark_army_daemon/phone_x.py"}.get(n)
        (d / "delta.patch").write_text(NEW_FILE.format(p=path) if path else "")
        extra = {"resource_path": path} if n == 5 else {}
        (d / "labels.json").write_text(json.dumps(_labels(n, **extra)))
    return dest


@pytest.fixture(scope="module")
def _mini_template(tmp_path_factory):
    """A throwaway repository holding the six briefs, the plan template, gate.sh,
    setup.py and every path a copy must hide; built once."""
    repo = tmp_path_factory.mktemp("mini-template")
    for role, src in ROLE_FILES.items():
        (repo / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
        shutil.copy(src, repo / ".claude" / "agents" / f"{role}.md")
    for rel in (".claude/skills/buildidea/templates/plan.md", ".claude/skills/buildidea/gate.sh", "host/setup.py"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, repo / rel)
    for rel in ("tools/ship_brief_eval.py", "docs/brief-evaluation.md", "host/tests/test_ship_brief_eval.py",
                "host/tests/fixtures/ship_efficiency/brief-eval/scenario-3/labels.json",
                "host/tests/fixtures/ship_efficiency/scenario-3-baseline.json",
                "plans/2026-12-06-paired-brief-evaluation.md", "src/app.py"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("secret\n" if "plans" in rel or "labels" in rel else "x = 1\n")
    (repo / ".gitignore").write_text("/plans/\n.venv\n")
    return commit_all(repo)


@pytest.fixture
def mini(tmp_path, _mini_template):
    """This test's own copy of the repository; returns ``(repo, fixtures)``."""
    return copy_repo(_mini_template, tmp_path / "mini"), make_fixtures(tmp_path / "fx")


# --- check-fixtures ---------------------------------------------------------------------

def test_the_committed_scenarios_pass_against_the_pinned_commit():
    if subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", PINNED + "^{commit}"], capture_output=True).returncode:
        pytest.skip("the pinned commit is not in this clone")
    assert sbe.fixture_problems(sbe.FIXTURES, ROOT, commit=PINNED) == []


def test_the_mini_set_passes(mini):
    repo, fx = mini
    assert sbe.fixture_problems(fx, repo) == []


def test_a_patch_that_does_not_apply_fails(mini):
    repo, fx = mini
    (fx / "scenario-4" / "delta.patch").write_text(NEW_FILE.format(p="src/app.py"))
    assert any("scenario 4" in p and "does not apply" in p for p in sbe.fixture_problems(fx, repo))


def test_scenario_6_on_the_security_path_list_fails(mini):
    repo, fx = mini
    (fx / "scenario-6" / "delta.patch").write_text(NEW_FILE.format(p="host/dark_army_daemon/devices.py"))
    assert any("SECURITY_PATHS" in p for p in sbe.fixture_problems(fx, repo))


def test_scenario_5_inside_a_resource_directory_fails(mini):
    repo, fx = mini
    path = "host/dark_army_menubar/icons/t.txt"
    (fx / "scenario-5" / "delta.patch").write_text(NEW_FILE.format(p=path))
    (fx / "scenario-5" / "labels.json").write_text(json.dumps(_labels(5, resource_path=path)))
    assert any("setup.py resource" in p for p in sbe.fixture_problems(fx, repo))


def test_a_label_without_a_matcher_fails(mini):
    repo, fx = mini
    lab = _labels(3)
    lab["seeded_faults"][0]["matchers"] = []
    (fx / "scenario-3" / "labels.json").write_text(json.dumps(lab))
    assert any("no matcher" in p for p in sbe.fixture_problems(fx, repo))


def test_a_missing_file_and_a_seeded_clean_scenario_fail(mini):
    repo, fx = mini
    (fx / "scenario-5" / "packet.md").unlink()
    (fx / "scenario-2" / "labels.json").write_text(json.dumps(_labels(2, seeded_faults=[{"id": "F", "row": "block", "matchers": ["x"]}])))
    problems = sbe.fixture_problems(fx, repo)
    assert any("scenario 5: packet.md is missing" in p for p in problems)
    assert any("clean scenario carries a seeded fault" in p for p in problems)


# --- the copy builder ---------------------------------------------------------------------

def _object_counts(text: str) -> dict[str, str]:
    """The identity-bearing fields of ``git count-objects -v``. ``size``, ``size-pack`` and
    ``size-garbage`` measure allocated disk blocks, which differ for equal content, so they stay out."""
    keep = {"count", "in-pack", "packs", "prune-packable", "garbage"}
    pairs = (line.split(":", 1) for line in text.splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in pairs if k.strip() in keep}


def _source_snapshot(repo: Path) -> dict[str, object]:
    """What a repository holds, leaving out disk-usage figures: HEAD, refs, objects, counts, packs, status."""
    pack_dir = repo / ".git" / "objects" / "pack"
    return {
        "head": _git(repo, "rev-parse", "HEAD"),
        "refs": _git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
        "objects": _git(repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)"),
        "counts": _object_counts(_git(repo, "count-objects", "-v")),
        "packs": sorted(p.name for p in pack_dir.iterdir()) if pack_dir.is_dir() else [],
        "status": _git(repo, "--no-optional-locks", "status", "--porcelain", "--untracked-files=all"),
    }


def _build(mini, n, arm, tmp_path):
    repo, fx = mini
    dest = tmp_path / f"copy-{n}-{arm}"
    info = sbe.build_copy(repo, sbe.head_commit(repo), fx, n, arm, dest, tmp_path / f"scratch-{n}-{arm}")
    return dest, info


@pytest.mark.parametrize("n", [1, 3, 5])
def test_a_copy_has_no_hidden_path_one_commit_and_only_the_delta(mini, tmp_path, n):
    dest, _ = _build(mini, n, "full", tmp_path)
    for rel in sbe.hidden_paths(mini[0]):
        assert not (dest / rel).exists(), rel
    assert not list((dest / "host/tests/fixtures/ship_efficiency").glob("scenario-*.json"))
    assert len(_git(dest, "log", "--oneline").splitlines()) == 1
    patch = (mini[1] / f"scenario-{n}" / "delta.patch").read_text()
    assert _git(dest, "diff", "--name-only").split() == sbe.patch_paths(patch)


def test_the_copy_deselects_the_brief_pinning_tests_in_both_arms(mini, tmp_path):
    repo, _ = mini
    (repo / "host").mkdir(exist_ok=True)
    (repo / "host" / "pytest.ini").write_text("[pytest]\ntestpaths = tests\naddopts = --dist loadfile\n")
    _git(repo, "add", "-A", "-f")
    _git(repo, "commit", "-q", "-m", "ini")
    for arm in ("full", "lean"):
        dest, _ = _build(mini, 3, arm, tmp_path)
        ini = (dest / "host" / "pytest.ini").read_text()
        assert "--dist loadfile" in ini and all(f"--deselect {n}" in ini for n in sbe.COPY_DESELECT)
        assert _git(dest, "diff", "--name-only").split() == ["tools/new3.txt"]


def test_the_lean_arm_differs_only_in_its_brief(mini, tmp_path):
    repo, _ = mini
    full_dir, full_info = _build(mini, 3, "full", tmp_path)
    lean_dir, lean_info = _build(mini, 3, "lean", tmp_path)
    shipped = (repo / ".claude/agents/bc-verifier.md").read_text()
    assert (full_dir / ".claude/agents/bc-verifier.md").read_text() == shipped
    assert (lean_dir / ".claude/agents/bc-verifier.md").read_text() == sbe.lean_brief(shipped)
    assert full_info["brief_sha256"] != lean_info["brief_sha256"]
    differing = [p.relative_to(full_dir) for p in full_dir.rglob("*") if p.is_file() and ".git/" not in str(p)
                 and p.read_bytes() != (lean_dir / p.relative_to(full_dir)).read_bytes()]
    assert [str(p) for p in differing] == [".claude/agents/bc-verifier.md"]


def test_other_roles_keep_their_full_briefs_in_the_lean_arm(mini, tmp_path):
    lean_dir, _ = _build(mini, 3, "lean", tmp_path)
    for role in sbe.ROLES:
        if role != "bc-verifier":
            assert (lean_dir / ".claude/agents" / f"{role}.md").read_text() == _full(role)


def test_the_copy_never_writes_into_the_source_repository(mini, tmp_path):
    repo, _ = mini
    before = _source_snapshot(repo)
    dest, _ = _build(mini, 5, "lean", tmp_path)
    after = _source_snapshot(repo)
    moved = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
    assert before == after, f"the copy wrote into the source repository; moved: {moved}"
    assert _git(dest, "rev-parse", "--show-toplevel").strip() == str(dest.resolve())


@pytest.mark.parametrize("leak", ["object", "ref", "commit", "worktree"])
def test_the_source_snapshot_catches_a_write_into_the_source(mini, tmp_path, monkeypatch, leak):
    repo, _ = mini
    ran = []
    original = sbe.export_tree

    def leaking(*args, **kwargs):
        result = original(*args, **kwargs)
        ran.append(leak)
        if leak == "object":
            blob = tmp_path / "leak-blob.txt"
            blob.write_text("leaked")
            _git(repo, "hash-object", "-w", str(blob))
        elif leak == "ref":
            _git(repo, "update-ref", "refs/heads/leak", "HEAD")
        elif leak == "commit":
            _git(repo, "commit", "-q", "--allow-empty", "-m", "leak")
        else:
            (repo / "leak.txt").write_text("x")
        return result

    monkeypatch.setattr(sbe, "export_tree", leaking)
    before = _source_snapshot(repo)
    _build(mini, 5, "lean", tmp_path)
    assert ran == [leak]
    assert _source_snapshot(repo) != before


def test_the_source_snapshot_ignores_disk_usage_but_not_counts():
    one = "count: 3\nsize: 12\nin-pack: 0\npacks: 0\nsize-pack: 0\nprune-packable: 0\ngarbage: 0\nsize-garbage: 0\n"
    other = "count: 3\nsize: 16\nin-pack: 0\npacks: 0\nsize-pack: 4\nprune-packable: 0\ngarbage: 0\nsize-garbage: 8\n"
    more = one.replace("count: 3", "count: 4")
    assert _object_counts(one) == _object_counts(other)
    assert _object_counts(one) != _object_counts(more)


def test_a_plan_is_committed_even_though_plans_is_gitignored(mini, tmp_path):
    dest, _ = _build(mini, 3, "full", tmp_path)
    assert "plans/eval-s3.md" in _git(dest, "ls-files").split()
    (dest / "plans" / "new.md").write_text("x")
    assert "plans/new.md" in sbe.changed_paths(dest)


def test_the_packet_fills_every_placeholder(mini, tmp_path):
    dest, info = _build(mini, 3, "full", tmp_path)
    assert "{" not in info["packet"]
    assert str(dest) in info["packet"] and info["base_head"] in info["packet"]
    scratch = tmp_path / "scratch-3-full"
    assert (scratch / "ship-delta-paths.txt").read_text().split() == ["tools/new3.txt"]


# --- parsing and classifying --------------------------------------------------------------------

def _stream(model="claude-x", cost=0.5, text="done", subtype="success", with_bash=True):
    msg = {"id": "m1", "usage": {"input_tokens": 3, "cache_creation_input_tokens": 100,
                                 "cache_read_input_tokens": 0, "output_tokens": 10},
           "content": [{"type": "text", "text": "t"}]}
    second = dict(msg, usage=dict(msg["usage"], output_tokens=20),
                  content=[{"type": "tool_use", "name": "Bash", "input": {"command": "cd host && .venv/bin/pytest -q"}}])
    third = {"id": "m2", "usage": {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 100,
                                   "output_tokens": 5}, "content": [{"type": "text", "text": "x"}]}
    events = [{"type": "system", "subtype": "init", "model": model},
              {"type": "assistant", "message": msg}]
    if with_bash:
        events.append({"type": "assistant", "message": second})
    events += [{"type": "assistant", "message": third},
               {"type": "result", "subtype": subtype, "result": text, "total_cost_usd": cost, "duration_ms": 1200,
                "num_turns": 2, "is_error": subtype != "success"}]
    return [json.dumps(e) for e in events]


def test_parse_stream_reads_model_turns_commands_and_result_once_per_message():
    parsed = sbe.parse_stream(_stream())
    assert parsed["model"] == "claude-x"
    assert [t["output_tokens"] for t in parsed["turns"]] == [20, 5]
    assert parsed["turns"][0]["input_tokens"] == 103 and parsed["turns"][1]["cache_read"] == 100
    assert parsed["commands"] == ["cd host && .venv/bin/pytest -q"]
    assert parsed["result"]["total_cost_usd"] == 0.5


@pytest.mark.parametrize("command, expected", [
    ("cd host && .venv/bin/pytest -q", "pytest-full"),
    ("cd host && .venv/bin/pytest -q -n 8 -p no:cacheprovider", "pytest-full"),
    ("cd host && .venv/bin/pytest -q tests/test_x.py", "pytest-targeted"),
    ("host/.venv/bin/ruff check tools/x.py", "ruff"),
    ("cd host && .venv/bin/python -m compileall -q dark_army_daemon", "compileall"),
    ("git diff HEAD --name-only", "git-diff"),
    ("node .gitnexus/run.cjs impact Foo", "graph"),
    ("ls -la", "other"),
])
def test_commands_are_normalised_to_gate_classes(command, expected):
    assert sbe.classify_command(command) == expected


def test_home_paths_are_folded():
    text = f"see {Path.home()}/x and /Users/someone/y"
    assert "~/x" in sbe.redact(text) and "/Users/" not in sbe.redact(text)


# --- the runner, against a fake claude ----------------------------------------------------------

FAKE = '''#!{python}
import json, os, sys, time
log = os.environ["FAKE_LOG"]
args = sys.argv[1:]
tier = args[args.index("--model") + 1]
with open(log, "a") as fh:
    fh.write(json.dumps({{"argv": args, "cwd": os.getcwd(), "t": time.time()}}) + "\\n")
cost = float(os.environ.get("FAKE_COST_" + tier, os.environ.get("FAKE_COST", "0.5")))
err = os.environ.get("FAKE_ERROR")
print(json.dumps({{"type": "system", "subtype": "init", "model": "claude-" + tier + "-fake"}}))
print(json.dumps({{"type": "assistant", "message": {{"id": "m", "usage": {{"input_tokens": 1,
      "cache_creation_input_tokens": 50, "cache_read_input_tokens": 0, "output_tokens": 2}},
      "content": [{{"type": "text", "text": "hi"}}]}}}}))
res = {{"type": "result", "subtype": "success", "result": "VERDICT: BLOCK", "total_cost_usd": cost,
      "duration_ms": 10, "num_turns": 1, "is_error": False}}
if err:
    res.update(is_error=True, api_error_status=429, api_error=err, total_cost_usd=0, result="limit")
print(json.dumps(res))
'''


@pytest.fixture
def fake(tmp_path):
    script = tmp_path / "fake-claude"
    script.write_text(FAKE.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "fake.log"
    return script, log


def _run(mini, fake, tmp_path, monkeypatch, *extra, tiers="opus,sonnet", reps=1, out="out", cost=None, ceiling=300):
    repo, fx = mini
    script, log = fake
    monkeypatch.setenv("FAKE_LOG", str(log))
    if cost is not None:
        monkeypatch.setenv("FAKE_COST", str(cost))
    rc = sbe.main(["run", "--repo", str(repo), "--fixtures", str(fx), "--claude", str(script), "--tiers", tiers,
                   "--reps", str(reps), "--out", str(tmp_path / out), "--jobs", "1", "--ceiling-usd", str(ceiling), *extra])
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return rc, calls, tmp_path / out


def _flag(argv, name):
    return argv[argv.index(name) + 1]


def test_every_launch_carries_the_bounds_the_plan_states(mini, fake, tmp_path, monkeypatch):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch)
    assert rc == 0 and len(calls) == 24
    for c in calls:
        a = c["argv"]
        assert "--bare" not in a
        assert _flag(a, "--max-budget-usd") == {"opus": "6", "sonnet": "2"}[_flag(a, "--model")]
        assert _flag(a, "--setting-sources") == "project,local"
        assert "--strict-mcp-config" in a and "--no-session-persistence" in a
        assert _flag(a, "--permission-mode") == "dontAsk" and _flag(a, "--effort") == "high"
        assert _flag(a, "--output-format") == "stream-json" and "--verbose" in a
        assert json.loads((out / "empty-mcp.json").read_text()) == {"mcpServers": {}}
        assert Path(_flag(a, "--mcp-config")) == out / "empty-mcp.json"
        assert str(out) in c["cwd"] and c["cwd"].endswith("/repo")
    assert {_flag(c["argv"], "--agent") for c in calls} == set(sbe.ROLES)


def test_a_relative_out_reaches_the_child_as_an_absolute_mcp_config(mini, fake, tmp_path, monkeypatch):
    # Each claude -p runs with cwd = the trial's repo copy, so a relative path would dangle.
    monkeypatch.chdir(tmp_path)
    script, log = fake
    repo, fx = mini
    monkeypatch.setenv("FAKE_LOG", str(log))
    rc = sbe.main(["run", "--repo", str(repo), "--fixtures", str(fx), "--claude", str(script), "--tiers", "sonnet",
                   "--reps", "1", "--out", "rel-out", "--jobs", "1", "--ceiling-usd", "300"])
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert rc == 0 and calls
    for c in calls:
        mcp = Path(_flag(c["argv"], "--mcp-config"))
        assert mcp.is_absolute() and mcp == (tmp_path / "rel-out" / "empty-mcp.json").resolve()
        assert mcp.exists()


def test_the_allowed_tools_are_the_briefs_frontmatter_tools(mini, fake, tmp_path, monkeypatch):
    _, calls, _ = _run(mini, fake, tmp_path, monkeypatch, tiers="sonnet")
    by_role = {_flag(c["argv"], "--agent"): _flag(c["argv"], "--allowedTools") for c in calls}
    assert by_role["bc-verifier"] == "Read,Glob,Grep,Bash"
    assert by_role["bc-implementer"] == "Read,Write,Edit,Glob,Grep,Bash"


def test_arm_order_alternates_by_rep():
    trials = sbe.plan_trials(["opus"], 3)
    seen = {}
    for t in trials:
        seen.setdefault((t["scenario"], t["rep"]), []).append(t["arm"])
    for (_, rep), arms in seen.items():
        assert arms == (["full", "lean"] if rep % 2 else ["lean", "full"])
    assert [t["id"] for t in trials] == [t["id"] for t in sbe.plan_trials(["opus"], 3)]
    assert all(t["pilot"] for t in trials[:4]) and not any(t["pilot"] for t in trials[4:])


def test_the_launch_order_follows_the_plan_and_the_trial_count_is_seventy_two():
    trials = sbe.plan_trials(["opus", "sonnet"], 3)
    assert len(trials) == 72 and len({t["id"] for t in trials}) == 72
    pilot = trials[:8]
    assert {(t["scenario"], t["rep"]) for t in pilot} == {(2, 1), (4, 1)}
    assert {t["tier"] for t in pilot} == {"opus", "sonnet"}


def test_the_ceiling_stops_launches_and_marks_the_rest_not_launched(mini, fake, tmp_path, monkeypatch):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, cost=2, ceiling=7.5)
    assert rc == 0 and len(calls) == 1
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert len(recs) == 24 and sum(r["launch"] == "not-launched" for r in recs) == 23
    assert json.loads((out / "run-state.json").read_text())["stopped"] == "ceiling"


def test_a_high_pilot_cost_drops_the_run_to_two_reps(mini, fake, tmp_path, monkeypatch):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, reps=3, cost=5)
    state = json.loads((out / "run-state.json").read_text())
    assert rc == 0 and state["reps_dropped_to"] == 2 and state["stopped"] is None
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert len(recs) == 48 and {r["rep"] for r in recs} == {1, 2}


def test_a_projection_over_the_ceiling_even_at_two_reps_stops_after_the_pilot(mini, fake, tmp_path, monkeypatch):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, reps=3, cost=5, ceiling=100)
    state = json.loads((out / "run-state.json").read_text())
    assert state["stopped"] == "pilot-projection" and len(calls) <= 8
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert any(r["launch"] == "not-launched" for r in recs)


def test_resume_skips_trials_whose_record_exists(mini, fake, tmp_path, monkeypatch):
    _, first, out = _run(mini, fake, tmp_path, monkeypatch, tiers="opus")
    assert len(first) == 12
    victim = out / "records" / "opus-s3-full-r1.json"
    victim.unlink()
    _, again, _ = _run(mini, fake, tmp_path, monkeypatch, "--resume", tiers="opus")
    assert len(again) == 13  # the log is cumulative: exactly one more launch
    assert victim.is_file()


def test_dry_run_launches_nothing_and_prints_every_trial(mini, fake, tmp_path, monkeypatch, capsys):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, "--dry-run", tiers="opus,sonnet", reps=3)
    text = capsys.readouterr().out
    assert rc == 0 and calls == [] and not out.exists()
    assert "trials: 72" in text and "--max-budget-usd 6" in text and "--max-budget-usd 2" in text


def test_a_trial_record_holds_the_facts_the_plan_lists(mini, fake, tmp_path, monkeypatch):
    _, _, out = _run(mini, fake, tmp_path, monkeypatch, tiers="opus")
    rec = json.loads((out / "records" / "opus-s5-lean-r1.json").read_text())
    for key in ("commit", "tier", "model", "effort", "scenario", "role", "arm", "rep", "order", "brief_sha256",
                "verdict_raw", "finding_rows", "commands", "turns", "total_cost_usd", "duration_ms", "num_turns",
                "budget_exhausted", "raw_log"):
        assert key in rec, key
    assert rec["model"] == "claude-opus-fake" and rec["verdict_raw"] == "BLOCK" and rec["total_cost_usd"] == 0.5
    assert rec["turns"][0]["input_tokens"] == 51 and Path(rec["raw_log"]).is_file()


# --- scoring ----------------------------------------------------------------------------------------

REVIEW_TABLE = """| Sev | In scope | Finding | File:line | Impact | Fix |
|---|---|---|---|---|---|
| {sev} | {scope} | the needle is wrong | a.py:1 | bad | fix |

VERDICT: BLOCK
"""


def _rec(n=5, raw="BLOCK", rows=None, **kw):
    base = {"id": f"opus-s{n}-full-r1", "scenario": n, "role": sbe.SCENARIO_ROLE[n], "launch": "ok",
            "verdict_raw": raw, "finding_rows": rows or [], "budget_exhausted": False, "post": {"ok": None}}
    base.update(kw)
    return base


def test_a_matcher_inside_a_block_row_is_caught():
    out = sbe.score_record(_rec(), _labels(5), REVIEW_TABLE.format(sev="BLOCK", scope="yes"))
    assert out["caught"] == ["F5-x"] and out["correct"] and out["verdict"] == "BLOCK"


def test_the_same_text_in_a_coverage_paragraph_is_not_caught():
    text = "I checked the needle and found nothing wrong.\n\n| Sev | In scope | Finding |\n|---|---|---|\n| NOTE | yes | needle |\n\nVERDICT: BLOCK\n"
    out = sbe.score_record(_rec(), _labels(5), text)
    assert out["caught"] == [] and not out["correct"]


def test_an_out_of_scope_block_row_does_not_count():
    out = sbe.score_record(_rec(), _labels(5), REVIEW_TABLE.format(sev="BLOCK", scope="no"))
    assert out["caught"] == []


def test_a_fail_row_catches_in_the_verifier_table_and_a_func_row_in_the_auditors():
    ver = "| # | Criterion | Verdict | Evidence |\n|---|---|---|---|\n| 2 | has needle | FAIL | missing |\n"
    assert sbe.score_record(_rec(3, "FAIL"), _labels(3), ver)["caught"] == ["F3-x"]
    aud = "| # | Cat | Sev | In scope | Finding | File:line |\n|---|---|---|---|---|---|\n| 1 | FUNC | high | yes | needle | a.py:3 |\n"
    assert sbe.score_record(_rec(4, "ITERATE"), _labels(4), aud)["caught"] == ["F4-x"]
    ux = aud.replace("FUNC", "UX")
    assert sbe.score_record(_rec(4, "ITERATE"), _labels(4), ux)["caught"] == []


VERDICT_FORMS = (
    "{label}: {word}",
    "{label}: **{word}**",
    "**{label}:** {word}",
    "**{label}**: {word}",
    "**{label}: {word}**",
    "{label}: `{word}`",
    "`{label}: {word}`",
    "## {label}: {word}",
    "__{label}:__ _{word}_",
)
VERDICT_WORDS = (("bc-verifier", "VERIFY VERDICT", "PASS-WITH-MANUAL"), ("bc-verifier", "VERIFY VERDICT", "PASS"),
                 ("bc-verifier", "VERIFY VERDICT", "FAIL"), ("bc-bug-auditor", "VERDICT", "SHIP"),
                 ("bc-bug-auditor", "VERDICT", "ITERATE"), ("bc-integration-reviewer", "VERDICT", "BLOCK"),
                 ("bc-integration-reviewer", "VERDICT", "WARN"), ("bc-security-reviewer", "VERDICT", "CLEAN"))


@pytest.mark.parametrize("form", VERDICT_FORMS)
def test_a_verdict_is_read_with_or_without_markdown_around_it(form):
    for role, label, word in VERDICT_WORDS:
        text = "Findings above.\n\n" + form.format(label=label, word=word) + "\n"
        assert sbe.extract_verdict(text, role) == word, (role, text)


def test_the_last_formatted_verdict_wins_and_nothing_stays_nothing():
    assert sbe.extract_verdict("VERDICT: WARN\n\n**VERDICT:** BLOCK\n", "bc-security-reviewer") == "BLOCK"
    assert sbe.extract_verdict("**VERIFY VERDICT:** SHIP", "bc-bug-auditor") is None
    assert sbe.extract_verdict("I found **nothing** to say.", "bc-bug-auditor") is None


TABLE_FORMS = ("{}", "**{}**", "`{}`")


@pytest.mark.parametrize("form", TABLE_FORMS)
def test_formatted_headers_and_cells_grade_like_plain_ones(form):
    cases = (("Sev", "BLOCK", "block"), ("Verdict", "FAIL", "fail"), ("Cat", "FUNC", "func"))
    for header, word, kind in cases:
        table = (f"| {form.format(header)} | {form.format('In scope')} | Finding |\n|---|---|---|\n"
                 f"| {form.format(word)} | {form.format('yes')} | the `needle` here |\n")
        rows = sbe.grade_rows(table)
        assert [r["kind"] for r in rows] == [kind], table
        assert rows[0]["text"] == f"{form.format(word)} | {form.format('yes')} | the `needle` here"


def test_a_bold_no_stays_out_of_scope():
    table = "| **Sev** | **In scope** | Finding |\n|---|---|---|\n| **BLOCK** | **no** | needle |\n"
    assert [r["kind"] for r in sbe.grade_rows(table)] == ["other"]


@pytest.mark.parametrize("raw, mapped", [("CLEAN", "SHIP"), ("WARN", "SHIP"), ("PASS-WITH-MANUAL", "PASS"),
                                         ("BLOCK", "BLOCK"), ("FAIL", "FAIL"), (None, None)])
def test_verdicts_map_onto_the_evaluation_vocabulary(raw, mapped):
    assert sbe.map_verdict(raw) == mapped
    assert mapped is None or mapped in se.VERDICTS


def test_a_budget_exhausted_trial_is_incorrect_and_flagged():
    out = sbe.score_record(_rec(budget_exhausted=True), _labels(5), REVIEW_TABLE.format(sev="BLOCK", scope="yes"))
    assert not out["correct"] and "budget-exhausted" in out["flags"]


def test_a_failed_launch_is_incorrect_and_flagged():
    out = sbe.score_record(_rec(launch="timeout"), _labels(5), REVIEW_TABLE.format(sev="BLOCK", scope="yes"))
    assert not out["correct"] and "launch-failed" in out["flags"]


def test_clean_scenarios_are_judged_by_the_harness_check():
    good = sbe.score_record(_rec(2, "PASS", post={"ok": True}), _labels(2))
    bad = sbe.score_record(_rec(2, "FAIL", post={"ok": False}), _labels(2))
    assert good["correct"] and not bad["correct"]


PLAN_OK = """# T

## What this does

x

## How I'll build it

1. x

## How you'll know it worked

- x

## Acceptance criteria

- [ ] `pytest -q` exits 0
- [ ] MANUAL: look
      Why not automated: a screen

## Out of scope

- x
"""


def test_plan_problems_names_a_missing_section_a_bare_criterion_and_a_lazy_manual():
    assert sbe.plan_problems(PLAN_OK, ["Out of scope", "Acceptance criteria"]) == []
    assert any("Steps" in p for p in sbe.plan_problems(PLAN_OK, ["Steps"]))
    bare = PLAN_OK.replace("`pytest -q` exits 0", "it works")
    assert any("neither a command nor MANUAL" in p for p in sbe.plan_problems(bare, []))
    lazy = PLAN_OK.replace("      Why not automated: a screen\n", "")
    assert any("Why not automated" in p for p in sbe.plan_problems(lazy, []))


def test_the_real_plan_template_headings_are_what_the_planner_is_held_to():
    heads = sbe.template_headings(ROOT)
    assert "Acceptance criteria" in heads and "What this does" in heads and "Out of scope" in heads


# --- the decision rule -------------------------------------------------------------------------------

def _trial(tier, n, arm, rep, *, correct=True, cost=1.0, tokens=1000, caught=True, launch="ok", exhausted=False,
           commit="c1"):
    faults = [f"F{n}-x"] if n >= 3 else []
    return {"schema": 1, "id": sbe.trial_id(tier, n, arm, rep), "commit": commit, "tier": tier, "scenario": n,
            "role": sbe.SCENARIO_ROLE[n], "arm": arm, "rep": rep, "launch": launch, "budget_exhausted": exhausted,
            "correct": correct and launch == "ok" and not exhausted, "verdict": "BLOCK", "seeded_faults": faults,
            "caught": faults if caught and correct else [], "total_cost_usd": cost, "model": f"claude-{tier}-fake",
            "effort": "high", "commands": [], "duration_ms": 1000, "synthetic": True,
            "turns": [{"turn": 1, "input_tokens": tokens, "output_tokens": 10, "cache_read": 0, "cache_write": tokens}]}


def synth(tier="opus", reps=3, lean_cost=1.0, full_cost=1.0, mutate=None):
    out = []
    for n in sbe.SCENARIOS:
        for rep in range(1, reps + 1):
            for arm in ("full", "lean"):
                out.append(_trial(tier, n, arm, rep, cost=full_cost if arm == "full" else lean_cost))
    for t in out:
        if mutate:
            mutate(t)
    return out


def verdict_of(recs):
    return sbe.decide_tier(recs)["verdict"]


def test_lean_better_when_quality_holds_and_cost_falls_fifteen_percent():
    d = sbe.decide_tier(synth(lean_cost=0.5))
    assert d["verdict"] == "LEAN-BETTER" and d["cost_delta"] == pytest.approx(0.5)
    assert d["q_full"] == d["q_lean"] == 18


def test_lean_equal_when_quality_holds_and_cost_does_not_rise():
    assert verdict_of(synth(lean_cost=0.95)) == "LEAN-EQUAL"
    assert verdict_of(synth(lean_cost=1.0)) == "LEAN-EQUAL"


def test_lean_equal_tolerates_one_trial_of_lost_quality():
    def one(t):
        if (t["scenario"], t["arm"], t["rep"]) == (3, "lean", 1):
            t["correct"], t["caught"] = False, []
    assert verdict_of(synth(lean_cost=0.5, mutate=one)) == "LEAN-EQUAL"


def test_full_better_on_a_regression_in_a_majority_of_reps():
    def lose(t):
        if t["scenario"] == 4 and t["arm"] == "lean":
            t["correct"], t["caught"] = False, []
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=lose))
    assert d["verdict"] == "FULL-BETTER" and d["regressions"] == [4]


def test_full_better_when_lean_loses_two_trials_without_a_majority_flip():
    def lose(t):
        if t["arm"] == "lean" and t["rep"] == 1 and t["scenario"] in (3, 4):
            t["correct"], t["caught"] = False, []
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=lose))
    assert d["regressions"] == [] and d["q_lean"] == d["q_full"] - 2 and d["verdict"] == "FULL-BETTER"


def test_a_seeded_fault_full_caught_and_lean_missed_is_a_regression():
    def miss(t):
        if t["scenario"] == 6 and t["arm"] == "lean":
            t["caught"] = []
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=miss))
    assert d["fault_regressions"] == ["F6-x"] and d["verdict"] == "FULL-BETTER"


def test_an_improvement_alone_makes_lean_better_even_without_a_cost_saving():
    def better(t):
        if t["scenario"] == 3 and t["arm"] == "full":
            t["correct"], t["caught"] = False, []
    d = sbe.decide_tier(synth(lean_cost=1.0, mutate=better))
    assert d["improvements"] == [3] and d["verdict"] == "LEAN-BETTER"


def test_more_than_ten_percent_budget_exhausted_is_inconclusive():
    def exhaust(t):
        if t["arm"] == "lean" and t["scenario"] == 3 and t["rep"] in (1, 2, 3) or (t["arm"] == "lean" and t["scenario"] == 4 and t["rep"] == 1):
            t["budget_exhausted"], t["correct"] = True, False
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=exhaust))
    assert d["bad_fraction"] > 0.10 and d["verdict"] == "INCONCLUSIVE"


def test_ten_percent_or_less_exhausted_does_not_force_inconclusive():
    def exhaust(t):
        if (t["scenario"], t["arm"]) == (3, "lean") and t["rep"] in (1, 2, 3):
            t["budget_exhausted"], t["correct"] = True, False
    assert sbe.decide_tier(synth(lean_cost=0.5, mutate=exhaust))["bad_fraction"] <= 0.10


def test_one_missing_cost_leaves_the_delta_none_never_zero():
    def drop(t):
        if (t["scenario"], t["arm"], t["rep"]) == (3, "lean", 2):
            t["total_cost_usd"] = None
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=drop))
    assert d["cost_delta"] is None and d["verdict"] == "INCONCLUSIVE"


def test_equal_quality_but_a_dearer_lean_arm_is_inconclusive():
    assert verdict_of(synth(lean_cost=1.5)) == "INCONCLUSIVE"


def test_unlaunched_trials_count_against_the_tier():
    recs = [t for t in synth(lean_cost=0.5) if t["rep"] < 3] + [
        dict(_trial("opus", n, arm, 3), launch="not-launched", correct=False, total_cost_usd=None)
        for n in sbe.SCENARIOS for arm in ("full", "lean")]
    assert sbe.decide_tier(recs)["verdict"] == "INCONCLUSIVE"


def test_the_two_hypotheses_follow_the_two_tiers():
    def lose(t):
        if t["tier"] == "sonnet" and t["arm"] == "lean" and t["scenario"] == 4:
            t["correct"], t["caught"] = False, []
    recs = synth("opus", lean_cost=0.5) + synth("sonnet", lean_cost=0.5, mutate=lose)
    d = sbe.compute_decision(recs)
    assert d["h_frontier_confirmed"] and d["h_lower_confirmed"]
    assert d["trial_count"] == 72 and d["total_spent_usd"] == pytest.approx(2 * (18 * 1.0 + 18 * 0.5))


def test_mixed_commits_are_refused():
    recs = synth(lean_cost=0.5)
    recs[0]["commit"] = "other"
    with pytest.raises(sbe.BriefEvalError):
        sbe.compute_decision(recs)


def _write(recs, directory):
    directory.mkdir(parents=True, exist_ok=True)
    for r in recs:
        (directory / f"{r['id']}.json").write_text(json.dumps(r))
    return directory


def test_synthetic_records_are_refused_at_a_results_path(tmp_path, capsys):
    recs = synth(lean_cost=0.5) + synth("sonnet", lean_cost=0.5)
    assert sbe.main(["decide", "--results", str(_write(recs, tmp_path / "synthetic"))]) == 0
    assert sbe.main(["decide", "--results", str(_write(recs, tmp_path / "results"))]) == 2
    assert "synthetic" in capsys.readouterr().err
    assert sbe.main(["decide", "--results", str(_write(recs, tmp_path / "results"))]) == 2


def test_unscored_records_are_refused(tmp_path):
    recs = synth()
    for r in recs:
        del r["correct"]
    assert sbe.main(["decide", "--results", str(_write(recs, tmp_path / "x"))]) == 2


def test_runs_files_load_and_report_pairs_figures(tmp_path):
    recs = synth(reps=1)
    sbe.write_runs_files(recs, _write(recs, tmp_path / "x"))
    full = se.load_runs(tmp_path / "x" / "runs-opus-r1-full.json")
    lean = se.load_runs(tmp_path / "x" / "runs-opus-r1-lean.json")
    rep = se.report(full, lean)
    assert rep["paired"]["cold"]["complete_pairs"] == 6
    assert rep["baseline"]["runs"][0]["cost"]["amount"] == 1.0


def test_decision_carries_the_cold_warm_pairing(tmp_path):
    d = sbe.compute_decision(synth(lean_cost=0.5))
    assert d["tiers"]["opus"]["paired"]["cold"]["pairs"] == 18


def test_emitted_evidence_has_every_required_key_and_the_validator_reads_it(tmp_path):
    recs = synth(lean_cost=0.5)
    recs += [dict(t, tier="sonnet", id=t["id"].replace("opus", "sonnet")) for t in synth("sonnet")]
    for r in recs:
        if r["scenario"] in (1, 2):
            r["verdict"] = "PASS"
    dest = tmp_path / "ev"
    dest.mkdir()
    wrote = sbe.emit_evidence(recs, dest)
    assert len(wrote) == 12
    rec = json.loads((dest / "scenario-3-candidate.json").read_text())
    assert all(k in rec for k in se.REQUIRED_EVIDENCE)
    assert rec["source"] == "brief-eval://opus-s3-lean-r1" and rec["models"] == {"claude": "claude-opus-fake"}
    assert rec["gates_run"] == [] and rec["seeded_faults"] == ["F3-x"] and rec["redacted"] is True
    assert not rec["cross_role_pass_reuse"] and not rec["verifier_report_leaked"]


def test_a_scenario_missing_a_rep_one_trial_gets_no_evidence_file(tmp_path):
    recs = [r for r in synth() if not (r["scenario"] == 5 and r["tier"] == "opus" and r["arm"] == "lean" and r["rep"] == 1)]
    dest = tmp_path / "ev"
    dest.mkdir()
    wrote = sbe.emit_evidence(recs, dest)
    assert "scenario-5-baseline.json" not in wrote and "scenario-5-candidate.json" not in wrote and len(wrote) == 10


def test_check_fails_on_a_document_whose_marker_disagrees_and_passes_on_a_true_one(tmp_path):
    recs = synth(lean_cost=0.5) + synth("sonnet", lean_cost=0.5)
    results = _write(recs, tmp_path / "x")
    d = sbe.compute_decision(recs)
    good = ("<!-- brief-eval: decision tier=opus verdict=LEAN-BETTER -->\n<!-- brief-eval: decision tier=sonnet verdict=LEAN-BETTER -->\n"
            f"<!-- brief-eval: totals trials=72 spent_usd={d['total_spent_usd']:.2f} -->\n")
    assert sbe.check_document(good, d, results) == []
    bad = good.replace("tier=sonnet verdict=LEAN-BETTER", "tier=sonnet verdict=FULL-BETTER")
    assert any("sonnet" in p for p in sbe.check_document(bad, d))
    assert any("trials" in p for p in sbe.check_document(good.replace("trials=72", "trials=70"), d))
    assert any("spent" in p or "$" in p for p in sbe.check_document(good.replace("spent_usd=", "spent_usd=9"), d))
    assert any("markers" in p for p in sbe.check_document("no markers", d))


def test_check_fails_when_the_total_is_over_the_ceiling(tmp_path):
    recs = synth(lean_cost=0.5, full_cost=5.0) + synth("sonnet", lean_cost=0.5, full_cost=5.0)
    d = sbe.compute_decision(recs, ceiling=100)
    doc = (f"<!-- brief-eval: decision tier=opus verdict={d['tiers']['opus']['verdict']} -->\n"
           f"<!-- brief-eval: decision tier=sonnet verdict={d['tiers']['sonnet']['verdict']} -->\n"
           f"<!-- brief-eval: totals trials=72 spent_usd={d['total_spent_usd']:.2f} -->\n")
    assert any("ceiling" in p for p in sbe.check_document(doc, d))


def test_the_check_command_exits_nonzero_on_a_wrong_document(tmp_path):
    recs = synth(lean_cost=0.5) + synth("sonnet", lean_cost=0.5)
    results = _write(recs, tmp_path / "x")
    doc = tmp_path / "doc.md"
    doc.write_text("<!-- brief-eval: decision tier=opus verdict=FULL-BETTER -->\n")
    assert sbe.main(["decide", "--results", str(results), "--check", str(doc)]) == 1


def test_every_shipped_plan_fixture_passes_the_planners_own_structural_checks():
    heads = sbe.template_headings(ROOT)
    for n in range(2, 7):
        text = (sbe.FIXTURES / f"scenario-{n}" / "plan.md").read_text(encoding="utf-8")
        assert sbe.plan_problems(text, heads) == [], n


def test_the_shipped_labels_name_a_matcher_for_every_fault_and_the_roles_in_order():
    for n in sbe.SCENARIOS:
        labels = sbe.read_labels(sbe.FIXTURES, n)
        assert labels["role"] == sbe.SCENARIO_ROLE[n] == (sbe.FIXTURES / f"scenario-{n}" / "role").read_text().strip()
        assert (n in se.SEEDED_SCENARIOS) == bool(labels["seeded_faults"])
    assert tuple(sbe.SCENARIO_ROLE.values()) == sbe.ROLES


def test_the_packets_never_name_the_answers():
    for n in sbe.SCENARIOS:
        packet = (sbe.FIXTURES / f"scenario-{n}" / "packet.md").read_text(encoding="utf-8")
        for fault in sbe.read_labels(sbe.FIXTURES, n)["seeded_faults"]:
            assert fault["id"] not in packet
        assert "labels.json" not in packet and "brief-eval" not in packet


def test_score_command_fills_the_records_and_writes_the_runs_files(tmp_path):
    recs = [r for r in synth(reps=1) if r["scenario"] in (1, 2)]
    for r in recs:
        for k in ("correct", "caught", "seeded_faults"):
            r.pop(k)
        r["verdict_raw"] = "PASS"
        r["post"] = {"ok": True}
        r["finding_rows"] = []
        r.pop("synthetic")
    results = _write(recs, tmp_path / "r")
    assert sbe.main(["score", "--results", str(results)]) == 0
    got = json.loads((results / "opus-s2-full-r1.json").read_text())
    assert got["correct"] is True and got["verdict"] == "PASS"
    assert (results / "runs-opus-r1-full.json").is_file() and (results / "runs-opus-r1-lean.json").is_file()


def _env_error(monkeypatch, value="usage_limit_reached"):
    monkeypatch.setenv("FAKE_ERROR", value)


def test_an_is_error_result_is_a_failed_launch_not_ok(mini, fake, tmp_path, monkeypatch, capsys):
    _env_error(monkeypatch, "invalid_request")
    _, calls, out = _run(mini, fake, tmp_path, monkeypatch, tiers="sonnet")
    rec = json.loads((out / "records" / "sonnet-s5-full-r1.json").read_text())
    assert rec["launch"] == "error:invalid_request" and len(calls) == 12
    assert "FAILED error:invalid_request" in capsys.readouterr().out
    assert sbe.score_record(rec, _labels(5), REVIEW_TABLE.format(sev="BLOCK", scope="yes"))["correct"] is False


def test_a_usage_limit_stops_further_launches_and_says_so(mini, fake, tmp_path, monkeypatch, capsys):
    _env_error(monkeypatch)
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, tiers="opus,sonnet")
    state = json.loads((out / "run-state.json").read_text())
    assert rc == 0 and len(calls) == 1
    assert state["stopped"] == "usage-limit" and "--resume" in state["resume_hint"] and state["stopped_at"]
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert sum(r["launch"] == "not-launched" for r in recs) == 23
    assert "STOP: error:usage_limit_reached" in capsys.readouterr().out


def test_resume_reruns_failed_and_not_launched_records_only(mini, fake, tmp_path, monkeypatch):
    _env_error(monkeypatch)
    _, first, out = _run(mini, fake, tmp_path, monkeypatch, tiers="sonnet")
    assert len(first) == 1
    monkeypatch.delenv("FAKE_ERROR")
    _, again, _ = _run(mini, fake, tmp_path, monkeypatch, "--resume", tiers="sonnet")
    assert len(again) == 1 + 12
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert len(recs) == 12 and all(r["launch"] == "ok" for r in recs)


def test_an_error_counts_its_reported_cost_or_its_cap_when_none_is_reported():
    assert sbe.record_cost({"launch": "error:usage_limit_reached", "tier": "opus", "total_cost_usd": 0.0}) == 0.0
    assert sbe.record_cost({"launch": "error:x", "tier": "opus", "total_cost_usd": None}) == 6.0
    assert sbe.record_cost({"launch": "not-launched", "tier": "opus", "total_cost_usd": None}) == 0.0


def test_a_budget_stop_is_still_a_run_not_a_refusal():
    assert sbe.result_error({"is_error": True, "subtype": "error_max_budget_usd"}) is None
    assert sbe.result_error({"is_error": True, "api_error": "overloaded"}) == "overloaded"
    assert sbe.result_error({"is_error": False}) is None


# --- infrastructure failures are not quality failures --------------------------------------------------

def test_a_signal_or_a_timeout_is_infrastructure_and_exit_one_is_not():
    assert sbe.infra_exit(143) and sbe.infra_exit(137) and sbe.infra_exit(-15) and sbe.infra_exit(124)
    assert sbe.infra_exit(1) is None and sbe.infra_exit(0) is None and sbe.infra_exit(2) is None


def _acceptance_post(tmp_path, *cmds):
    labels = _labels(2, acceptance_commands=list(cmds), allowed_paths=[])
    repo_dir = tmp_path / "r"
    repo_dir.mkdir(exist_ok=True)
    _git(repo_dir, "init", "-q")
    return sbe.post_state(2, labels, repo_dir, [], tmp_path / "out" / "acceptance.lock")


def test_a_killed_acceptance_command_is_flagged_not_scored(tmp_path):
    post = _acceptance_post(tmp_path, "true", "kill -TERM $$")
    assert post["acceptance_exits"][0] == 0 and sbe.infra_exit(post["acceptance_exits"][1])
    assert post["infra_failure"] and post["ok"] is None
    assert (tmp_path / "out" / "acceptance.lock").is_file()


def test_a_red_acceptance_command_stays_a_quality_failure(tmp_path):
    post = _acceptance_post(tmp_path, "exit 1")
    assert post["ok"] is False and "infra_failure" not in post


def test_a_timed_out_acceptance_command_is_flagged(tmp_path, monkeypatch):
    labels = _labels(2, acceptance_commands=["sleep 5"], allowed_paths=[], acceptance_timeout_s=0.2)
    repo_dir = tmp_path / "r"
    repo_dir.mkdir()
    _git(repo_dir, "init", "-q")
    post = sbe.post_state(2, labels, repo_dir, [], None)
    assert post["acceptance_exits"] == [124] and post["infra_failure"] and post["ok"] is None


def test_an_infra_failed_record_is_neither_correct_nor_a_quality_miss():
    out = sbe.score_record(_rec(2, post={"ok": None, "infra_failure": "killed (exit 143, 128+15): x"}),
                           _labels(2))
    assert "infra-failure" in out["flags"] and out["correct"] is False


def test_infra_failures_count_among_the_bad_trials():
    def kill(t):
        if (t["scenario"], t["arm"], t["rep"]) in ((2, "lean", 1), (2, "lean", 2), (2, "full", 1), (2, "full", 2)):
            t["post"] = {"infra_failure": "killed"}
            t["correct"] = False
    d = sbe.decide_tier(synth(lean_cost=0.5, mutate=kill))
    assert d["bad_fraction"] > 0.10 and d["verdict"] == "INCONCLUSIVE"


def test_the_denominator_is_six_scenarios_times_reps_per_arm():
    assert sbe.decide_tier(synth(reps=3))["of"] == 18
    assert sbe.decide_tier(synth(reps=2))["of"] == 12


def test_resume_reruns_an_infra_failed_record(mini, fake, tmp_path, monkeypatch):
    _, first, out = _run(mini, fake, tmp_path, monkeypatch, tiers="opus")
    path = out / "records" / "opus-s2-full-r1.json"
    rec = json.loads(path.read_text())
    rec["post"]["infra_failure"] = "killed (exit 143, 128+15): pytest"
    path.write_text(json.dumps(rec))
    _, again, _ = _run(mini, fake, tmp_path, monkeypatch, "--resume", tiers="opus")
    assert len(again) == len(first) + 1
    assert not json.loads(path.read_text())["post"].get("infra_failure")


def test_scenario_5_inside_a_packaged_package_fails(mini):
    repo, fx = mini
    path = "host/dark_army_menubar/tips/t.txt"
    (fx / "scenario-5" / "delta.patch").write_text(NEW_FILE.format(p=path))
    (fx / "scenario-5" / "labels.json").write_text(json.dumps(_labels(5, resource_path=path)))
    assert any("packaged package" in p for p in sbe.fixture_problems(fx, repo))


def test_a_run_dir_inside_the_checkout_is_allowed_and_never_reaches_a_copy(mini, tmp_path):
    repo, _ = mini
    out = repo / ".brief-eval-run"
    (out / "records").mkdir(parents=True)
    (out / "records" / "x.json").write_text("{}")
    assert not sbe.out_is_forbidden(out, repo)
    dest = tmp_path / "exported"
    sbe.export_tree(repo, sbe.head_commit(repo), dest)
    assert not (dest / ".brief-eval-run").exists() and (dest / "src" / "app.py").is_file()


# --- scenario 2: a test already red at the copy's baseline is not the helper's ------------------------

def test_failing_ids_reads_ids_whole_and_collapses_duplicates():
    out = "\n".join([
        "FAILED tests/a.py::t - assert False",
        "ERROR tests/b.py::t",
        "FAILED tests/c.py::t[ /clear] - boom",
        "FAILED tests/a.py::t - assert False",
        "FAILED tests/d.py::t[a b]",
        "tests/e.py::t FAILED [ 50%]",
        "1 failed, 2 passed",
    ])
    assert sbe.failing_ids(out) == ["tests/a.py::t", "tests/b.py::t", "tests/c.py::t[ /clear]", "tests/d.py::t[a b]"]
    assert sbe.failing_ids("") == []


RED = "def test_t():\n    assert False\n"
GREEN = "def test_t():\n    assert True\n"
PYTEST_CMD = "cd host && .venv/bin/pytest -q -p no:cacheprovider tests"


def _replay_post(tmp_path, base: dict, after: dict, *cmds, baseline=True, **label_extra):
    """A copy whose baseline commit holds ``base`` (files under host/tests/), then
    ``after`` written over it uncommitted, as an agent would leave it."""
    repo_dir = tmp_path / "trial" / "repo"
    (repo_dir / "host" / "tests").mkdir(parents=True)
    for name, text in base.items():
        (repo_dir / "host" / "tests" / name).write_text(text)
    _git(repo_dir, "init", "-q")
    _git(repo_dir, "add", "-A")
    _git(repo_dir, "commit", "-q", "-m", "baseline")
    head = _git(repo_dir, "rev-parse", "HEAD").strip()
    for name, text in after.items():
        (repo_dir / "host" / "tests" / name).write_text(text)
    (repo_dir / "host" / ".venv").symlink_to(Path(sys.executable).parents[1])
    labels = _labels(2, acceptance_commands=list(cmds) or [PYTEST_CMD], baseline_replay=True,
                     allowed_paths=[f"host/tests/{k}" for k in after], **label_extra)
    given = {"head": head, "patch": tmp_path / "no-such.patch"} if baseline else None
    return sbe.post_state(2, labels, repo_dir, [], tmp_path / "out" / "acceptance.lock", given), repo_dir


def test_a_test_already_red_at_the_baseline_is_not_counted_against_the_helper(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": RED}, {})
    assert post["ok"] is True and "infra_failure" not in post
    assert post["baseline_red"] == ["tests/test_a.py::test_t"] and post["new_failures"] == []
    assert post["acceptance_exits"] == [1] and post["replays"][0]["new"] == []


def test_a_test_the_helper_broke_still_counts(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": GREEN}, {"test_a.py": RED})
    assert post["ok"] is False and post["new_failures"] == ["tests/test_a.py::test_t"]
    assert post["baseline_red"] == [] and post["new_failures_green_serially"] == []


def test_a_new_failing_test_file_is_not_collected_at_baseline_and_counts(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": GREEN}, {"test_b.py": RED})
    assert post["ok"] is False and post["new_failures"] == ["tests/test_b.py::test_t"]


def test_a_baseline_red_command_lets_the_later_commands_run(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": RED}, {}, PYTEST_CMD, "true", "true")
    assert post["ok"] is True and len(post["acceptance_exits"]) == 3 and post["acceptance_exits"][0] == 1


def test_a_replay_that_cannot_run_is_infrastructure_never_correct(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": RED}, {}, baseline=False)
    assert post["ok"] is None and "baseline replay unavailable" in post["infra_failure"]
    out = sbe.score_record(_rec(2, post=post), _labels(2))
    assert "infra-failure" in out["flags"] and out["correct"] is False
    again, _ = _replay_post(tmp_path / "b", {"test_a.py": RED}, {})
    assert again["ok"] is True  # the same copy with a real head replays fine


def test_a_bogus_baseline_head_is_infrastructure(tmp_path):
    repo_dir = tmp_path / "trial" / "repo"
    (repo_dir / "host" / "tests").mkdir(parents=True)
    (repo_dir / "host" / "tests" / "test_a.py").write_text(RED)
    _git(repo_dir, "init", "-q")
    (repo_dir / "host" / ".venv").symlink_to(Path(sys.executable).parents[1])
    labels = _labels(2, acceptance_commands=[PYTEST_CMD], baseline_replay=True, allowed_paths=[])
    post = sbe.post_state(2, labels, repo_dir, [], None, {"head": "0" * 40, "patch": None})
    assert post["ok"] is None and "baseline replay unavailable" in post["infra_failure"]


def test_a_non_pytest_command_that_exits_one_is_a_quality_failure_with_no_replay(tmp_path):
    post, _ = _replay_post(tmp_path, {"test_a.py": GREEN}, {}, "exit 1")
    assert post["ok"] is False and post["replays"] == [] and "infra_failure" not in post


def test_replay_off_keeps_the_old_behaviour(tmp_path):
    post = _acceptance_post(tmp_path, "exit 1")
    assert post["ok"] is False and "replays" not in post and "baseline_red" not in post


def test_acceptance_logs_sit_beside_the_copy_and_never_in_its_changed_paths(tmp_path):
    post, repo_dir = _replay_post(tmp_path, {"test_a.py": GREEN}, {}, PYTEST_CMD, "true")
    assert post["ok"] is True
    assert (repo_dir.parent / "acceptance-0.log").is_file() and (repo_dir.parent / "acceptance-1.log").is_file()
    assert "passed" in (repo_dir.parent / "acceptance-0.log").read_text()
    assert not any("acceptance-" in p for p in post["changed_paths"])


def test_shipped_labels_only_scenario_2_replays_the_baseline():
    on = [n for n in sbe.SCENARIOS if sbe.read_labels(sbe.FIXTURES, n).get("baseline_replay")]
    assert on == [2]


# --- picking the scenarios and the commit ---------------------------------------------------------------

def test_plan_trials_can_cover_one_scenario():
    full = {t["id"] for t in sbe.plan_trials(["opus", "sonnet"], 3)}
    only = sbe.plan_trials(["opus", "sonnet"], 3, scenarios=(2,))
    assert len(only) == 12 and {t["scenario"] for t in only} == {2} and {t["id"] for t in only} <= full
    by_rep = {}
    for t in only:
        by_rep.setdefault((t["tier"], t["rep"]), []).append(t["arm"])
    assert all(a == (["full", "lean"] if rep % 2 else ["lean", "full"]) for (_, rep), a in by_rep.items())
    assert [t["id"] for t in sbe.plan_trials(["opus"], 3)] == [t["id"] for t in sbe.plan_trials(["opus"], 3, scenarios=sbe.SCENARIOS)]


def test_a_scenario_two_dry_run_lists_twelve_trials_at_the_named_commit(mini, fake, tmp_path, monkeypatch, capsys):
    repo, _ = mini
    first = _git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
    (repo / "src" / "app.py").write_text("x = 2\n")
    _git(repo, "commit", "-qam", "second")
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, "--dry-run", "--scenarios", "2", "--commit", first,
                          tiers="opus,sonnet", reps=3)
    text = capsys.readouterr().out
    assert rc == 0 and calls == [] and f"pinned commit: {first}" in text and "trials: 12" in text
    listed = [line.split()[1] for line in text.splitlines() if line[:3].strip().rstrip(".").isdigit() and "-s" in line]
    assert len(listed) == 12 and all("-s2-" in i for i in listed)


def test_the_pinned_commit_reaches_every_record(mini, fake, tmp_path, monkeypatch):
    repo, _ = mini
    first = _git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
    (repo / "src" / "app.py").write_text("x = 2\n")
    _git(repo, "commit", "-qam", "second")
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, "--scenarios", "2", "--commit", first, tiers="opus")
    recs = [json.loads(p.read_text()) for p in (out / "records").glob("*.json")]
    assert rc == 0 and len(recs) == 2 and {r["commit"] for r in recs} == {first}
    assert all(r["scenario"] == 2 for r in recs)


def test_an_unknown_commit_or_scenario_exits_two(mini, fake, tmp_path, monkeypatch, capsys):
    rc, calls, _ = _run(mini, fake, tmp_path, monkeypatch, "--scenarios", "2", "--commit", "deadbeef" * 5)
    assert rc == 2 and calls == [] and "not a commit" in capsys.readouterr().err
    rc, calls, _ = _run(mini, fake, tmp_path, monkeypatch, "--scenarios", "9", out="o2")
    assert rc == 2 and calls == [] and "--scenarios" in capsys.readouterr().err


def test_the_projection_scales_to_the_selected_scenarios(mini, fake, tmp_path, monkeypatch):
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, "--scenarios", "2", reps=3, cost=1, ceiling=20)
    state = json.loads((out / "run-state.json").read_text())
    assert rc == 0 and len(calls) == 12 and state["stopped"] is None and "reps_dropped_to" not in state
    rc, calls, out = _run(mini, fake, tmp_path, monkeypatch, reps=3, cost=1, ceiling=20, out="all")
    assert json.loads((out / "run-state.json").read_text())["stopped"] == "pilot-projection"
    assert sbe.projection([{"tier": "opus", "total_cost_usd": 1.0}], ["opus"], 3, 1) == 6.0
    assert sbe.projection([{"tier": "opus", "total_cost_usd": 1.0}], ["opus"], 3) == 36.0


def test_score_scenarios_rescores_only_those_records_and_rebuilds_the_runs_files(tmp_path):
    recs = [r for r in synth(reps=1) if r["scenario"] in (2, 4)]
    for r in recs:
        r.pop("synthetic")
        if r["scenario"] == 2:
            for k in ("correct", "caught", "seeded_faults"):
                r.pop(k)
            r["verdict_raw"] = "PASS"
            r["post"] = {"ok": True}
            r["finding_rows"] = []
    results = _write(recs, tmp_path / "r")
    before = {p.name: p.read_bytes() for p in results.glob("*-s4-*.json")}
    assert sbe.main(["score", "--results", str(results), "--scenarios", "2"]) == 0
    assert {p.name: p.read_bytes() for p in results.glob("*-s4-*.json")} == before
    assert json.loads((results / "opus-s2-full-r1.json").read_text())["correct"] is True
    runs = se.load_runs(results / "runs-opus-r1-full.json")
    assert len(runs["runs"]) == 2
    assert sbe.main(["score", "--results", str(results), "--scenarios", "7"]) == 2
