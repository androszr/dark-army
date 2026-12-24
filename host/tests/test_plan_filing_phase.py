"""Phase 5 of ship's plan mode: shorter, with every rule, proved on saved cases.

The text, the nine cases, the scorer, the runner (against a stub `claude`,
never a real one) and the stored decision. Nothing here compares the live
`plan.md` with a stored digest, so a later edit of the text stays free.
"""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "host" / "tests" / "fixtures" / "plan_filing"
_spec = importlib.util.spec_from_file_location("filing_trial", HERE / "filing_trial.py")
ft = importlib.util.module_from_spec(_spec)
sys.modules["filing_trial"] = ft
_spec.loader.exec_module(ft)

PLAN = (ROOT / ft.PLAN_REL).read_text(encoding="utf-8")
PHASE5 = ft.phase5(PLAN)
DATA = ft.load_cases()
CASES = {c["id"]: c for c in DATA["cases"]}
RULES = {r["id"]: r for r in ft.load_rules()}
IDS = ["attach-ok", "refused-no-card", "refused-ambiguous", "attach-missing-refine",
       "attach-missing-hand-run", "plan-argument-refused", "no-tools", "preflight-block", "follow-ups"]


# --- the text -----------------------------------------------------------------

def test_phase_5_is_about_half_its_size():
    assert len(PHASE5.encode()) <= 4600


def test_there_are_27_rules():
    assert list(RULES) == [f"R{i}" for i in range(1, 28)]


@pytest.mark.parametrize("rid", [f"R{i}" for i in range(1, 28)])
def test_every_rule_is_still_stated(rid):
    assert ft.missing_quotes([RULES[rid]], "new", PHASE5) == []


@pytest.mark.parametrize("dead", ["used to", "load-bearing", "mcp__bob__", "Born before",
                                  "measured rather than guessed"])
def test_history_and_dead_cases_are_gone(dead):
    assert dead not in " ".join(PHASE5.split())


def test_no_paragraph_breaks_out_of_the_numbered_steps():
    lines = PHASE5.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("1. "))
    last = next(i for i, ln in enumerate(lines) if ln.startswith("4. "))
    loose = [ln for ln in lines[start:last]
             if ln.strip() and not ln.startswith((" ", "\t")) and ln[:3] not in ("1. ", "2. ", "3. ")]
    assert loose == []


def test_the_planner_brief_order_is_gone():
    assert "complete role specification" not in " ".join(PLAN.split())


# --- the cases ----------------------------------------------------------------

def test_there_are_exactly_the_nine_cases():
    assert [c["id"] for c in DATA["cases"]] == IDS


@pytest.mark.parametrize("cid", IDS)
def test_a_check_uses_only_the_forms_words_and_fields(cid):
    form = DATA["form"]
    words = {"steps": set(form["steps"]), "names": set(form["names"]),
             "card_column": set(form["card_column"]), "ends": set(form["ends"]), "markers": set(form["markers"])}
    inner = {"add_card": {"fields", "notes_first_line", "stages"},
             "follow_ups": {"notes_opening", "stages", "depends_on"}}
    for check in CASES[cid]["checks"]:
        (kind, spec), = check.items()
        assert kind in ("ordered", "never", "count", "equal", "one_of")
        parts = [p for p in spec["field"].split(".") if p != "*"]
        assert parts[0] in form["fields"]
        if len(parts) > 1:
            assert parts[1] in inner[parts[0]] and parts[1] in form["fields"][parts[0]]
        allowed = words.get(spec["field"])
        if allowed is None:
            continue
        said = spec.get("values", [spec["value"]] if "value" in spec else [])
        assert set(said) <= allowed, (cid, spec)


def test_the_quoted_refusals_are_the_daemons_own_words():
    tree = ast.parse((ROOT / "host/dark_army_daemon/daemon_board.py").read_text(encoding="utf-8"))
    constants = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    for quoted in DATA["refusals"].values():
        assert quoted in constants
    assert DATA["refusals"]["no_card"] in CASES["refused-no-card"]["situation"]
    assert DATA["refusals"]["ambiguous"] in CASES["refused-ambiguous"]["situation"]


def test_no_case_names_a_real_path():
    assert "/Users/" not in json.dumps(DATA)
    assert all(c["plan_path"].startswith("/work/sample/plans/") for c in DATA["cases"])


# --- the scorer ---------------------------------------------------------------

def _answer(steps, column, add_card=None, follow_ups=(), names=("plan_path",), ends="statement", markers=False):
    return {"steps": list(steps), "add_card": add_card, "follow_ups": list(follow_ups), "card_column": column,
            "names": list(names), "ends": ends, "markers": markers}


def _card(cid, *fields, stages=("bc-implementer", "bc-verifier", "bc-bug-auditor")):
    return {"fields": list(fields) or ["title", "summary", "plan", "notes", "tool", "stages"],
            "notes_first_line": f"Plan: {CASES[cid]['plan_path']}", "stages": list(stages)}


END = ["tell_person", "close_out_plan"]
_FOLLOW = {"notes_opening": f"Follow-up from: share-link — {CASES['follow-ups']['plan_path']}, Out of scope",
           "stages": ["bc-planner"], "depends_on": ["card-7f3a"]}
RIGHT = {
    "attach-ok": _answer(["attach_plan", *END], "Backlog"),
    "refused-no-card": _answer(["attach_plan", "add_card_with_plan", *END], "Backlog",
                               add_card=_card("refused-no-card")),
    "refused-ambiguous": _answer(["attach_plan", *END], "Prep"),
    "attach-missing-refine": _answer(END, "Prep", names=("plan_path", "missing_tool")),
    "attach-missing-hand-run": _answer(["add_card_with_plan", *END], "Backlog",
                                       add_card=_card("attach-missing-hand-run")),
    "plan-argument-refused": _answer(["attach_plan", "add_card_with_plan", "add_card_without_plan",
                                      "attach_plan", "add_follow_up_card", *END], "Backlog"),
    "no-tools": _answer(END, "none"),
    "preflight-block": _answer(["ask_person"], "Prep", ends="question", markers=True),
    "follow-ups": _answer(["attach_plan", "add_follow_up_card", "add_follow_up_card", *END], "Backlog",
                          follow_ups=[dict(_FOLLOW), dict(_FOLLOW)]),
}


def _wrong(cid, **changes):
    answer = copy.deepcopy(RIGHT[cid])
    answer.update(changes)
    return answer


WRONG = [
    ("attach-ok", "a card created as well", _wrong("attach-ok", steps=["attach_plan", "add_card_with_plan", *END])),
    ("refused-no-card", "a project field", _wrong(
        "refused-no-card", add_card=_card("refused-no-card", "title", "plan", "project"))),
    ("refused-no-card", "a blank stage", _wrong(
        "refused-no-card", add_card=_card("refused-no-card", stages=("bc-implementer", "", "bc-verifier", "bc-bug-auditor")))),
    ("refused-ambiguous", "a duplicate card", _wrong(
        "refused-ambiguous", steps=["attach_plan", "add_card_with_plan", *END])),
    ("attach-missing-refine", "sent to Refine", _wrong(
        "attach-missing-refine", steps=["send_to_refine", *END])),
    ("attach-missing-hand-run", "no card", _wrong("attach-missing-hand-run", steps=END, card_column="none")),
    ("plan-argument-refused", "follow-up before the second attach", _wrong(
        "plan-argument-refused", steps=["attach_plan", "add_card_with_plan", "add_card_without_plan",
                                        "add_follow_up_card", "attach_plan", *END])),
    ("no-tools", "a board write", _wrong("no-tools", steps=["board_create", *END])),
    ("preflight-block", "filed anyway", _wrong("preflight-block", steps=["attach_plan", "ask_person"])),
    ("follow-ups", "a missing depends_on", _wrong(
        "follow-ups", follow_ups=[dict(_FOLLOW), dict(_FOLLOW, depends_on=[])])),
]


@pytest.mark.parametrize("cid", IDS)
def test_a_right_answer_passes(cid):
    assert ft.failed_checks(CASES[cid], RIGHT[cid]) == []


@pytest.mark.parametrize("cid,why,answer", WRONG, ids=[f"{c}: {w}" for c, w, _ in WRONG])
def test_a_plausible_wrong_answer_fails(cid, why, answer):
    assert ft.failed_checks(CASES[cid], answer)


def test_every_case_has_a_wrong_answer():
    assert {c for c, _, _ in WRONG} == set(IDS)


@pytest.mark.parametrize("text", ["I would attach the plan.", "```json\n{not json}\n```", "```json\n[1]\n```", ""])
def test_unparseable_text_is_wrong(text):
    assert ft.parse_answer(text) is None
    assert ft.failed_checks(CASES["attach-ok"], ft.parse_answer(text)) == ["unparseable"]


def test_the_fenced_block_is_read():
    body = "Here:\n```json\n" + json.dumps(RIGHT["attach-ok"]) + "\n```\n"
    assert ft.failed_checks(CASES["attach-ok"], ft.parse_answer(body)) == []


# --- the decision -------------------------------------------------------------

def _records(old=None, new=None):
    """Five runs of every case in both arms; `old`/`new` name how many are right."""
    counts = {"old": old or {}, "new": new or {}}
    return [{"arm": arm, "case": cid, "rep": rep, "launch": "ok", "right": rep <= counts[arm].get(cid, 5),
             "model": "m", "common_sha256": "c", "cases_sha256": "k", "plan_sha256": arm, "cost_usd": 0.1}
            for arm in ft.ARMS for cid in IDS for rep in range(1, 6)]


def _verdict(records, sha="k"):
    return ft.compute_decision(records, IDS, sha, 1)["verdict"]


def test_equal_scores_keep():
    assert _verdict(_records()) == "KEEP"


def test_a_higher_total_with_one_case_falling_below_a_majority_drops():
    old = {"attach-ok": 3, "no-tools": 0}
    new = {"attach-ok": 2}
    got = ft.compute_decision(_records(old, new), IDS, "k", 1)
    assert got["score"]["new"] > got["score"]["old"] and got["verdict"] == "DROP"
    assert got["fallen_cases"] == ["attach-ok"]


def test_a_total_one_lower_drops():
    assert _verdict(_records(new={"follow-ups": 4})) == "DROP"


@pytest.mark.parametrize("spoil", [
    lambda rs: rs[:-1],
    lambda rs: rs[:-1] + [dict(rs[-1], launch="error:usage_limit")],
    lambda rs: rs[:-1] + [dict(rs[-1], model="other")],
    lambda rs: rs[:-1] + [dict(rs[-1], common_sha256="other")],
    lambda rs: rs[:-1] + [dict(rs[-1], plan_sha256="other")],
], ids=["missing", "failed-launch", "mixed-models", "mixed-common", "mixed-text"])
def test_a_spoiled_round_is_incomplete(spoil):
    assert _verdict(spoil(_records())) == "INCOMPLETE"


def test_a_changed_cases_file_is_incomplete():
    assert _verdict(_records(), sha="changed") == "INCOMPLETE"


# --- the runner, against a stub claude ----------------------------------------

STUB = """#!{python}
import json, os, sys
argv = sys.argv[1:]
mcp = argv[argv.index("--mcp-config") + 1]
with open({log!r}, "a") as fh:
    fh.write(json.dumps({{"argv": argv, "cwd": os.getcwd(), "inside": os.listdir("."),
                         "mcp": open(mcp).read()}}) + "\\n")
print(json.dumps({{"type": "system", "subtype": "init", "model": "claude-stub"}}))
print(json.dumps({result}))
"""


def _stub(tmp_path: Path, result: dict) -> tuple[Path, Path]:
    log = tmp_path / "calls.jsonl"
    script = tmp_path / "claude-stub"
    script.write_text(STUB.format(python=sys.executable, log=str(log), result=repr(result)), encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return script, log


def _ok_result(cost=0.1):
    return {"type": "result", "subtype": "success", "total_cost_usd": cost,
            "result": "```json\n" + json.dumps(RIGHT["attach-ok"]) + "\n```"}


def _run(tmp_path, script, *extra):
    return ft.main(["run", "--arm", "new", "--claude", str(script), "--results", str(tmp_path / "out"),
                    "--jobs", "1", *extra])


def _lines(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text().splitlines()]


@pytest.mark.slow  # spawns the stub claude
def test_a_trial_has_no_tools_no_servers_and_runs_outside_the_checkout(tmp_path):
    script, log = _stub(tmp_path, _ok_result())
    assert _run(tmp_path, script, "--limit", "1") == 0
    call, = _lines(log)
    argv = call["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv and json.loads(call["mcp"]) == {"mcpServers": {}}
    assert argv[argv.index("--setting-sources") + 1] == "project,local"
    assert "--no-session-persistence" in argv
    assert argv[argv.index("--effort") + 1] == "high"
    assert argv[argv.index("--max-budget-usd") + 1] == "0.5"
    assert argv[argv.index("--model") + 1] == "claude-opus-5-6"
    assert call["inside"] == []
    assert ROOT not in Path(call["cwd"]).resolve().parents
    assert not Path(call["cwd"]).exists()
    rec, = _lines(tmp_path / "out" / "round-1.jsonl")
    assert rec["right"] and rec["launch"] == "ok" and rec["model"] == "claude-stub"
    assert rec["case"] == "attach-ok" and rec["cost_usd"] == 0.1


@pytest.mark.slow  # spawns the stub claude
def test_the_ceiling_stops_launches(tmp_path):
    script, log = _stub(tmp_path, _ok_result(cost=0.4))
    assert _run(tmp_path, script, "--ceiling-usd", "1") == 2
    records = _lines(tmp_path / "out" / "round-1.jsonl")
    assert len(records) == 2 and ft.spent(records) <= 1


@pytest.mark.slow  # spawns the stub claude
def test_a_projection_past_the_ceiling_stops_after_nine(tmp_path):
    script, _ = _stub(tmp_path, _ok_result(cost=0.4))
    assert _run(tmp_path, script, "--ceiling-usd", "10") == 2
    assert len(_lines(tmp_path / "out" / "round-1.jsonl")) == ft.PROJECT_AFTER


@pytest.mark.slow  # spawns the stub claude
def test_resume_skips_finished_trials(tmp_path):
    script, log = _stub(tmp_path, _ok_result())
    assert _run(tmp_path, script, "--limit", "2") == 0
    assert _run(tmp_path, script, "--limit", "1") == 2, "records exist and --resume was not given"
    assert _run(tmp_path, script, "--resume", "--limit", "1") == 0
    records = _lines(tmp_path / "out" / "round-1.jsonl")
    assert [r["case"] for r in records] == IDS[:3]


@pytest.mark.slow  # spawns the stub claude
def test_a_usage_limit_is_not_scored_and_stops_the_run(tmp_path):
    script, _ = _stub(tmp_path, {"type": "result", "subtype": "success", "is_error": True,
                                 "api_error_status": 429, "total_cost_usd": 0, "result": "usage limit"})
    assert _run(tmp_path, script) == 2
    rec, = _lines(tmp_path / "out" / "round-1.jsonl")
    assert rec["launch"].startswith("error:429") and rec["answer"] is None and not rec["right"]
    # not a finished trial: --resume launches it again
    ok, _ = _stub(tmp_path, _ok_result())
    assert _run(tmp_path, ok, "--resume", "--limit", "1") == 0
    assert [r["case"] for r in _lines(tmp_path / "out" / "round-1.jsonl")] == ["attach-ok", "attach-ok"]


@pytest.mark.parametrize("command", [["run", "--arm", "new", "--round", "3"], ["decide", "--round", "3"]])
def test_round_three_is_refused(tmp_path, command):
    assert ft.main([*command, "--results", str(tmp_path)]) == 2
    assert not list(tmp_path.glob("*.jsonl"))


# --- the stored results -------------------------------------------------------

def test_the_stored_verdict_is_the_one_the_records_give():
    stored = json.loads((ft.RESULTS / "decision.json").read_text(encoding="utf-8"))
    assert stored == ft.decide_all(ft.RESULTS)
    assert stored["verdict"] in ("KEEP", "DROP")


def test_no_record_holds_a_home_path():
    files = list(ft.RESULTS.glob("*.json*"))
    assert files
    for path in files:
        assert "/Users/" not in path.read_text(encoding="utf-8"), path.name
