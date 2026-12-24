"""A helper is not told to open its own instructions, and the trial that says so.

Two things are held here. The build instructions (`implement.md`,
`common.md`) no longer order a Claude helper to read the brief it already has,
while the Codex and Grok role files still say it themselves. And the runner
that measured the change (`fixtures/brief_packet/packet_trial.py`) builds two
arms that differ only by that order, stays off the board, stays out of the
shared test queue, stays under its cost ceiling and decides by the rule fixed
before the first run. No test here launches a model: the runner is driven
against a stub `claude`.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TRIAL_DIR = ROOT / "host" / "tests" / "fixtures" / "brief_packet"
TOOL = TRIAL_DIR / "packet_trial.py"
REFS = ROOT / ".claude" / "skills" / "buildidea" / "references"
REAL_FIXTURES = ROOT / "host" / "tests" / "fixtures" / "ship_efficiency" / "brief-eval"
ROLES = {2: "bc-implementer", 3: "bc-verifier", 4: "bc-bug-auditor",
         5: "bc-integration-reviewer", 6: "bc-security-reviewer"}
ALL_ROLES = ("planner", "implementer", "verifier", "bug-auditor",
             "integration-reviewer", "security-reviewer", "card-preparer")

_spec = importlib.util.spec_from_file_location("packet_trial", TOOL)
pt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pt)


def _fold(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def _decision() -> dict | None:
    path = TRIAL_DIR / "results" / "decision.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _kept_only():
    found = _decision()
    if found is not None and found["verdict"] != "KEEP":
        pytest.skip(f"the trial's verdict is {found['verdict']}; the orders stay")


# --- the text ----------------------------------------------------------------

READ_ORDER = re.compile(r"read(?:ing)? (?:its authoritative )?.\.claude/agents/", re.I)


def test_the_build_instructions_order_no_helper_to_read_its_brief():
    _kept_only()
    found = _decision() or {}
    dropped = any(2 in r.get("dropped", []) for r in found.get("rounds", [])[-1:])
    assert len(READ_ORDER.findall(_fold(REFS / "implement.md"))) == (1 if dropped else 0)


def test_every_other_duty_in_those_sentences_stays():
    _kept_only()
    text = _fold(REFS / "implement.md")
    assert "Require it to preserve the recorded baseline." in text
    assert "Never pass it the implementer's report. It must remain read-only and verify the plan blindly." in text
    assert "each reviewer remaining read-only." in text


def test_common_md_says_the_packet_never_orders_the_brief_read():
    _kept_only()
    text = (REFS / "common.md").read_text(encoding="utf-8")
    section = text.split("## The handoff packet", 1)[1].split("\n## ", 1)[0]
    assert "The packet never tells a helper to read its own brief" in " ".join(section.split())


def test_the_commit_step_points_at_the_check_above_it():
    text = _fold(REFS / "implement.md")
    assert "GitNexus change check below" not in text
    pointer = text.index("GitNexus change check above")
    assert text.index("detect_changes({scope: \"all\"})") < pointer


@pytest.mark.parametrize("role", ALL_ROLES)
def test_codex_and_grok_role_files_name_their_own_brief(role):
    for rel in (f".codex/agents/bc-{role}.toml", f".grok/agents/bc-{role}.md"):
        assert f".claude/agents/bc-{role}.md" in (ROOT / rel).read_text(encoding="utf-8"), rel


# --- the lines ---------------------------------------------------------------

def test_the_lines_are_the_five_cases_and_old_is_a_read_order_plus_new():
    lines = pt.load_lines(pt.LINES)
    assert sorted(int(n) for n in lines["cases"]) == [2, 3, 4, 5, 6]
    for n, role in ROLES.items():
        entry = lines["cases"][str(n)]
        assert entry["role"] == role
        order = f"Read `.claude/agents/{role}.md` completely and follow it."
        new = entry["new"]["1"]
        assert entry["old"] == " ".join(p for p in (order, new) if p)
        for text in entry["new"].values():
            assert ".claude/agents" not in text and "bc-" not in text
    assert lines["cases"]["4"]["new"]["1"] == ""
    assert "For this trial" in lines["cases"]["2"]["new"]["1"]


def test_both_arms_carry_the_same_trial_text():
    entry = pt.load_lines(pt.LINES)["cases"]["2"]
    tail = entry["old"][entry["old"].index("For this trial"):]
    for new in entry["new"].values():
        assert new[new.index("For this trial"):] == tail


# --- a small repository the runner can copy ----------------------------------

PATCH = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1 +1,2 @@
 x = 1
+y = 2
"""


def _git(repo: Path, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout


@pytest.fixture
def mini(tmp_path):
    repo = tmp_path / "mini"
    (repo / ".claude" / "agents").mkdir(parents=True)
    for role in ROLES.values():
        shutil.copy(ROOT / ".claude" / "agents" / f"{role}.md", repo / ".claude" / "agents")
    (repo / "src").mkdir()
    (repo / "src" / "app.py").write_text("x = 1\n")
    (repo / "host" / "tests" / "fixtures" / "brief_packet").mkdir(parents=True)
    (repo / "host" / "tests" / "fixtures" / "brief_packet" / "lines.json").write_text("{}")
    (repo / "host" / "tests" / "test_brief_packet.py").write_text("")
    answers = repo / "host" / "tests" / "fixtures" / "ship_efficiency" / "brief-eval" / "scenario-3"
    answers.mkdir(parents=True)
    (answers / "labels.json").write_text("{}")
    (repo / "plans").mkdir()
    (repo / "plans" / "2026-12-24-helpers-stop-rereading-briefs.md").write_text("plan\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    _git(repo, "add", "-A", "-f")
    _git(repo, "commit", "-q", "-m", "one")
    fixtures = tmp_path / "fixtures"
    for n in ROLES:
        d = fixtures / f"scenario-{n}"
        shutil.copytree(REAL_FIXTURES / f"scenario-{n}", d)
        (d / "delta.patch").write_text(PATCH)
    return repo, fixtures


FAKE = '''#!{python}
import json, os, sys, time
args = sys.argv[1:]
role = args[args.index("--agent") + 1]
model = args[args.index("--model") + 1]
with open({log!r}, "a") as fh:
    fh.write(json.dumps({{"argv": args, "cwd": os.getcwd(),
                          "mcp": open(args[args.index("--mcp-config") + 1]).read(),
                          "env": sorted(os.environ)}}) + "\\n")
cfg = json.load(open({cfg!r}))
print(json.dumps({{"type": "system", "subtype": "init", "model": model, "tools": cfg.get("tools", ["Read", "Bash"])}}),
      flush=True)
if cfg.get("linger"):
    time.sleep(cfg["linger"])
content = []
if role == "bc-implementer" and cfg.get("command"):
    content.append({{"type": "tool_use", "id": "b", "name": "Bash", "input": {{"command": cfg["command"]}}}})
if "For this trial" not in args[1] and cfg.get("read"):
    pass
print(json.dumps({{"type": "assistant", "message": {{"id": "m", "content": content,
      "usage": {{"input_tokens": 5, "output_tokens": 3}}}}}}))
res = {{"type": "result", "subtype": "success", "result": "VERDICT: BLOCK", "duration_ms": 60000,
       "num_turns": 2, "is_error": False}}
if cfg.get("cost") is not None:
    res["total_cost_usd"] = cfg["cost"]
if cfg.get("error"):
    res.update(is_error=True, api_error=cfg["error"])
print(json.dumps(res))
'''


@pytest.fixture
def stub(tmp_path):
    log, cfg = tmp_path / "stub.log", tmp_path / "stub.json"
    script = tmp_path / "claude-stub"
    script.write_text(FAKE.format(python=sys.executable, log=str(log), cfg=str(cfg)))
    script.chmod(script.stat().st_mode | stat.S_IEXEC)

    def configure(**kw):
        cfg.write_text(json.dumps(kw))

    def launches():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    configure(cost=0.1)
    return script, configure, launches


def _run(mini, stub, tmp_path, *extra, results=None):
    repo, fixtures = mini
    results = results or tmp_path / "results"
    head = _git(repo, "rev-parse", "HEAD").strip()
    rc = pt.main(["run", "--repo", str(repo), "--fixtures", str(fixtures), "--claude", str(stub[0]),
                  "--out", str(tmp_path / "out"), "--results", str(results), "--commit", head, *extra])
    return rc, results


def _records(results: Path, rnd: int = 1) -> list[dict]:
    path = results / f"round-{rnd}.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


# --- the copy ----------------------------------------------------------------

def test_the_two_arms_differ_only_by_the_read_order(mini, tmp_path):
    repo, fixtures = mini
    lines = pt.load_lines(pt.LINES)
    base = tmp_path / "base"
    head = _git(repo, "rev-parse", "HEAD").strip()
    pt.export_base(repo, head, base)
    for n, role in ROLES.items():
        arms = {arm: pt.build_arm(repo, head, fixtures, lines, n, arm, 1, tmp_path / f"t{n}{arm}", base)
                for arm in ("old", "new")}
        assert arms["old"]["brief_sha256"] == arms["new"]["brief_sha256"]
        assert pt.packet_difference(arms["old"], arms["new"], lines, n, 1) == ""
        assert arms["old"]["normalised"] != arms["new"]["normalised"]
        assert f".claude/agents/{role}.md" in arms["old"]["packet"]
        assert f".claude/agents/{role}.md" not in arms["new"]["packet"]
        for info in arms.values():
            tree = info["repo"]
            assert not (tree / "host" / "tests" / "fixtures" / "brief_packet").exists()
            assert not (tree / "host" / "tests" / "test_brief_packet.py").exists()
            assert not (tree / "plans" / "2026-12-24-helpers-stop-rereading-briefs.md").exists()
            assert not (tree / "host" / "tests" / "fixtures" / "ship_efficiency" / "brief-eval").exists()
            assert not list(tree.rglob("labels.json"))


def test_an_out_folder_inside_a_checkout_is_refused(mini, stub, tmp_path):
    repo, fixtures = mini
    assert pt.refuse_out(repo / "somewhere")
    under = tmp_path / "instructed"
    under.mkdir()
    (under / "CLAUDE.md").write_text("x")
    assert pt.refuse_out(under / "out")
    assert pt.refuse_out(tmp_path / "plain") is None
    rc = pt.main(["run", "--repo", str(repo), "--fixtures", str(fixtures), "--claude", str(stub[0]),
                  "--out", str(repo / "trial"), "--results", str(tmp_path / "r")])
    assert rc == 2 and stub[2]() == []


def test_rehearse_launches_nothing(mini, tmp_path, capsys):
    repo, fixtures = mini
    head = _git(repo, "rev-parse", "HEAD").strip()
    rc = pt.main(["rehearse", "--repo", str(repo), "--fixtures", str(fixtures),
                  "--out", str(tmp_path / "out"), "--commit", head])
    said = capsys.readouterr().out
    assert rc == 0 and said.count("differs only by the read order") == 5


# --- the launch --------------------------------------------------------------

def test_launch_uses_the_briefs_own_model_and_effort_and_stays_off_the_board(
        mini, stub, tmp_path, monkeypatch):
    monkeypatch.setenv("BOB_PORT", "1")
    monkeypatch.setenv("DARK_ARMY_PORT", "1")
    rc, results = _run(mini, stub, tmp_path, "--reps", "2")
    assert rc == 0
    launches = stub[2]()
    assert len(launches) == 20
    for call in launches:
        argv = call["argv"]
        role = argv[argv.index("--agent") + 1]
        brief = (mini[0] / ".claude" / "agents" / f"{role}.md").read_text()
        assert argv[argv.index("--model") + 1] == re.search(r"^model:\s*(\S+)", brief, re.M).group(1)
        assert argv[argv.index("--effort") + 1] == re.search(r"^effort:\s*(\S+)", brief, re.M).group(1)
        cap = "2.5" if "opus" in argv[argv.index("--model") + 1] else "0.8"
        assert argv[argv.index("--max-budget-usd") + 1] == cap
        assert argv[argv.index("--setting-sources") + 1] == "project,local"
        assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
        assert json.loads(call["mcp"]) == {"mcpServers": {}}
        assert not [k for k in call["env"] if k.startswith(("BOB_", "DARK_ARMY"))]
    records = _records(results)
    assert len(records) == 20 and all(r["counted_usd"] == 0.1 for r in records)
    assert str(Path.home()) not in (results / "round-1.jsonl").read_text()


def test_a_run_that_can_reach_a_board_tool_stops_the_round(mini, stub, tmp_path):
    stub[1](cost=0.1, tools=["Read", "mcp__dark-army__dark_army_add_card"], linger=30)
    rc, results = _run(mini, stub, tmp_path, "--jobs", "1")
    assert rc != 0
    assert len(stub[2]()) == 1
    assert _records(results)[0]["launch"] == "mcp-tools"


# --- no whole suite ----------------------------------------------------------

def test_case_two_is_judged_without_the_whole_suite_and_labels_stay_put():
    on_disk = (REAL_FIXTURES / "scenario-2" / "labels.json").read_bytes()
    labels = pt.judge_labels(REAL_FIXTURES, 2)
    assert [pt.sbe.classify_command(c) for c in labels["acceptance_commands"]] == ["pytest-targeted", "ruff"]
    assert labels["allowed_paths"]
    assert (REAL_FIXTURES / "scenario-2" / "labels.json").read_bytes() == on_disk


@pytest.mark.parametrize("command", [
    "cd host && .venv/bin/pytest -q -n 8 -p no:cacheprovider",
    "cd host && .venv/bin/pytest -q tests/",
    "cd host && python3 ../tools/suite_lock.py -- .venv/bin/pytest -q tests/test_byte_table.py",
    "cd host; python3 -m pytest -q",
    "SCRATCH=/x bash .claude/skills/buildidea/gate.sh run pytest-touched 1",
    "bash .claude/skills/buildidea/gate.sh run pytest-guard 1",
    "bash -c 'cd host && .venv/bin/pytest -q'",
    # the touched run's own argv, carried in a variable or a file
    "A=$(bash .claude/skills/buildidea/gate.sh touched | sed -n 's/^argv: //p'); cd host; "
    "../.claude/skills/buildidea/low-priority.sh ${=A} > t.log 2>&1",
    "A=$(bash .claude/skills/buildidea/gate.sh touched | sed -n 's/^argv: //p'); cd host; "
    'eval "../.claude/skills/buildidea/low-priority.sh $A" > t.log',
    "argv=$(grep '^argv: ' $L/touched.log | sed 's/^argv: //')\ncd host && "
    'sh -c "../.claude/skills/buildidea/low-priority.sh $argv"',
    "A=$(sed -n 's/^argv: //p' $L/touched.log)\ncd host; "
    'bash -c "../.claude/skills/buildidea/low-priority.sh $A"',
    'cd host; ../.claude/skills/buildidea/low-priority.sh sh -c "$(cat $L/touched.argv)" > t.log',
    'G=.claude/skills/buildidea/gate.sh; bash $G run pytest-touched 1',
])
def test_a_whole_touched_or_guard_run_is_counted(command):
    assert pt.suite_runs([command]) == 1


@pytest.mark.parametrize("command", [
    "cd host && .venv/bin/pytest -q tests/test_byte_table.py",
    "cat host/pytest.ini",
    "cat tools/suite_lock.py",
    "grep -n pytest host/conftest.py",
    "cd host && .venv/bin/pytest --version",
    "python3 .claude/skills/buildidea/tests_first.py red --scratch /x -- host/.venv/bin/pytest -q host/tests/test_byte_table.py",
    "bash .claude/skills/buildidea/gate.sh run pytest-targeted 1 -- .venv/bin/pytest -q tests/test_byte_table.py",
    # named tests only, through variables
    "T=tests/test_lan_access.py\n.venv/bin/pytest -q $T::test_one $T::test_two",
    ".venv/bin/pytest -q $T::test_one",
    'P="env PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q"\n$P tests/test_lan_access.py::test_one',
    "PY=.venv/bin/python; $PY -m pytest -q tests/test_lan_access.py",
    "A=$(bash .claude/skills/buildidea/gate.sh touched | sed -n 's/^argv: //p'); echo \"$A\" > t.argv",
    "cd host; ../.claude/skills/buildidea/low-priority.sh .venv/bin/pytest -q tests/test_byte_table.py",
])
def test_reading_or_a_covering_file_is_not_counted(command):
    assert pt.suite_runs([command]) == 0


def test_a_whole_suite_run_stops_case_two_in_both_arms(mini, stub, tmp_path):
    stub[1](cost=0.1, command="cd host && .venv/bin/pytest -q")
    rc, results = _run(mini, stub, tmp_path, "--reps", "2")
    assert rc == 0
    records = _records(results)
    assert [r["case"] for r in records].count(2) == 1
    assert next(r for r in records if r["case"] == 2)["suite_runs"] == 1
    verdict = pt.decide_round(records)
    assert verdict["dropped"] == [2] and verdict["cases"] == [3, 4, 5, 6]
    assert verdict["verdict"] == "KEEP"


# --- the reread counter ------------------------------------------------------

def _use(name, **inp):
    _use.n = getattr(_use, "n", 0) + 1
    return json.dumps({"type": "assistant", "message": {"id": f"m{_use.n}", "content": [
        {"type": "tool_use", "id": f"t{_use.n}", "name": name, "input": inp}]}})


def test_rereads_count_the_roles_own_brief_only():
    own = ".claude/agents/bc-verifier.md"
    counted = [_use("Read", file_path=f"/x/repo/{own}"), _use("Bash", command=f"cat {own}"),
               _use("Bash", command=f"sed -n 1,40p {own} | head")]
    assert pt.reread_count(counted, "bc-verifier") == 3
    ignored = [_use("Read", file_path="/x/repo/.claude/agents/bc-planner.md"),
               _use("Bash", command="cat .claude/agents/bc-planner.md"),
               _use("Bash", command=f"git diff --stat -- {own}"),
               _use("Bash", command=f"grep -l verify {own}"),
               _use("Bash", command="ls .claude/agents")]
    assert pt.reread_count(ignored, "bc-verifier") == 0


# --- cost --------------------------------------------------------------------

def test_it_stops_before_a_pair_that_could_pass_the_ceiling(mini, stub, tmp_path):
    rc, results = _run(mini, stub, tmp_path, "--ceiling-usd", "5", "--jobs", "1")
    assert stub[2]() == [] and _records(results) == []


def test_a_launch_that_reports_no_cost_counts_at_its_reserve(mini, stub, tmp_path):
    stub[1](cost=None, error="boom")
    rc, results = _run(mini, stub, tmp_path, "--jobs", "1", "--reps", "2")
    records = _records(results)
    assert records and all(r["counted_usd"] == pt.reserve(r["brief_model"]) for r in records)
    assert sum(r["counted_usd"] for r in records) <= 20


def test_a_dear_first_rep_drops_both_arms_to_two_reps(mini, stub, tmp_path):
    stub[1](cost=0.75)
    rc, results = _run(mini, stub, tmp_path)
    records = _records(results)
    assert rc == 0 and sorted({r["rep"] for r in records}) == [1, 2]
    assert len(records) == 20
    assert pt.decide_round(records)["R"] == 2


def test_the_ceiling_never_goes_above_twenty(mini, stub, tmp_path):
    stub[1](cost=1.5)
    rc, results = _run(mini, stub, tmp_path, "--ceiling-usd", "500")
    assert rc != 0
    assert sorted({r["rep"] for r in _records(results)}) == [1]


def test_round_three_and_an_unrepaired_round_two_are_refused(mini, stub, tmp_path):
    rc, results = _run(mini, stub, tmp_path, "--round", "3")
    assert rc == 2
    rc, results = _run(mini, stub, tmp_path, "--round", "2")
    assert rc == 2 and stub[2]() == []


def test_resume_launches_only_what_is_missing(mini, stub, tmp_path):
    _run(mini, stub, tmp_path, "--reps", "2")
    rc, results = _run(mini, stub, tmp_path, "--reps", "2")
    assert rc == 2 and len(stub[2]()) == 20
    rc, results = _run(mini, stub, tmp_path, "--reps", "2", "--resume")
    assert rc == 0 and len(stub[2]()) == 20 and len(_records(results)) == 20


# --- the decision ------------------------------------------------------------

def _records_for(old: dict, new: dict, reps: int = 3, rereads=(1, 0)) -> list[dict]:
    """Records where case n is right in the first ``old[n]`` / ``new[n]`` reps."""
    out = []
    for n, role in ROLES.items():
        model = "claude-x"
        for arm, right in (("old", old), ("new", new)):
            for rep in range(1, reps + 1):
                out.append({"case": n, "arm": arm, "rep": rep, "round": 1, "commit": "c", "role": role,
                            "brief_model": model, "model": model, "cases_digest": "a", "new_digest": "b",
                            "launch": "ok", "infra_failure": None, "suite_runs": 0,
                            "right": rep <= right.get(n, reps), "rereads": rereads[arm == "new"],
                            "input_tokens": 100, "output_tokens": 10, "packet_bytes": 1,
                            "brief_bytes": 2, "counted_usd": 0.1, "flags": []})
    return out


def test_equal_scores_keep():
    found = pt.decide_round(_records_for({}, {}))
    assert found["verdict"] == "KEEP" and found["scores"] == {"old": 15, "new": 15}
    assert found["rereads"] == {"old": 15, "new": 0, "runs": 15, "note": ""}


def test_one_lower_in_total_drops():
    assert pt.decide_round(_records_for({}, {4: 2}))["verdict"] == "DROP"


def test_a_higher_total_with_one_case_falling_from_mostly_right_drops():
    found = pt.decide_round(_records_for({3: 2, 4: 0, 5: 0}, {3: 1, 4: 3, 5: 3}))
    assert found["scores"]["new"] > found["scores"]["old"]
    assert found["verdict"] == "DROP"


def test_equal_rereads_show_no_benefit():
    found = pt.decide_round(_records_for({}, {}, rereads=(0, 0)))
    assert found["verdict"] == "KEEP"
    assert found["rereads"]["note"] == "rereads: no benefit shown"


@pytest.mark.parametrize("break_it", [
    lambda recs: [r for r in recs if not (r["case"] == 5 and r["arm"] == "new" and r["rep"] == 2)],
    lambda recs: [dict(recs[0], model="claude-other")] + recs[1:],
    lambda recs: [dict(recs[0], new_digest="z")] + recs[1:],
    lambda recs: [dict(recs[0], commit="d")] + recs[1:],
    lambda recs: [dict(recs[0], launch="timeout")] + recs[1:],
])
def test_a_missing_pair_wrong_model_or_mixed_digests_is_incomplete(break_it):
    assert pt.decide_round(break_it(_records_for({}, {})))["verdict"] == "INCOMPLETE"


def test_a_missing_third_rep_counts_the_first_two():
    recs = [r for r in _records_for({}, {}) if not (r["case"] == 6 and r["rep"] == 3)]
    found = pt.decide_round(recs)
    assert found["R"] == 2 and found["scores"] == {"old": 10, "new": 10}


# --- what was stored ---------------------------------------------------------

def test_the_stored_verdict_is_the_one_the_records_give():
    stored = _decision()
    if stored is None:
        pytest.skip("no trial has been run")
    for found in stored["rounds"]:
        records = _records(TRIAL_DIR / "results", found["round"])
        assert pt.decide_round(records)["verdict"] == found["verdict"]
        assert sum(r["counted_usd"] for r in records) <= 20
    assert stored["verdict"] == stored["rounds"][-1]["verdict"]
    for path in (TRIAL_DIR / "results").iterdir():
        assert not re.search(r"/Users/[^/\s\"']+", path.read_text(encoding="utf-8")), path.name
