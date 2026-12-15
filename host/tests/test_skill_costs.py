"""`skill_costs`: the parser, the version digest and the one adding-up.

Fixture: `fixtures/skill_costs/transcript.jsonl`, a synthetic transcript (no
real text) with a typed load, an agent load and its `Skill` call, a `Skill`
call with no load record, a namespaced name, a `/clear`, two loads of one skill
with different arguments (both carry the canary `CANARY-ARGS-7731`), main and
sidechain stamped turns and one stamped turn with no run before it.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from dark_army_daemon import skill_costs
from dark_army_daemon.history import HistoryStore

FIXTURE = Path(__file__).parent / "fixtures" / "skill_costs" / "transcript.jsonl"
PACK = Path(__file__).resolve().parents[1] / "dark_army_menubar" / "agent_pack"
CANARY = "CANARY-ARGS-7731"


def fixture_lines(day: str = "2026-12-01") -> list[str]:
    return FIXTURE.read_text(encoding="utf-8").replace("@DAY@", day).splitlines(True)


def by_id(rows):
    return {r["invocation_id"]: r for r in rows}


def test_typed_and_agent_loads_carry_their_origin():
    rows = by_id(skill_costs.parse_invocations(fixture_lines()))
    assert rows["typed-1"]["origin"] == "typed"
    assert rows["typed-1"]["skill"] == "alpha"
    # The agent load and its Skill call collapse into one row under the call's id.
    assert rows["toolu_beta"]["origin"] == "agent"
    assert rows["toolu_beta"]["version"] != ""
    assert "load-beta" not in rows


def test_skill_call_without_a_load_record_has_no_version_and_names_strip_namespace():
    rows = by_id(skill_costs.parse_invocations(fixture_lines()))
    assert rows["toolu_loop"]["version"] == ""
    assert rows["toolu_loop"]["origin"] == "agent"
    assert rows["toolu_cu"]["skill"] == "computer-use"


def test_a_plain_command_and_a_torn_line_yield_nothing():
    lines = fixture_lines() + ['{"type": "user", "sessionId": "s", "message": {"cont']
    rows = skill_costs.parse_invocations(lines)
    assert {r["skill"] for r in rows} == {"alpha", "beta", "loop", "computer-use"}
    assert len(rows) == 5          # typed-1, typed-2, beta, loop, computer-use


def test_arguments_do_not_move_the_version_and_it_equals_the_file_digest():
    rows = by_id(skill_costs.parse_invocations(fixture_lines()))
    assert rows["typed-1"]["version"] == rows["typed-2"]["version"]
    body = "# alpha body\nSynthetic skill text for alpha.\n"
    disk = "---\nname: alpha\ndescription: x\n---\n\n" + body
    assert skill_costs.file_version(disk) == rows["typed-1"]["version"]


def test_a_changed_body_is_a_new_version():
    a = skill_costs.skill_version("Base directory for this skill: /x/a\n\nold")
    b = skill_costs.skill_version("Base directory for this skill: /x/a\n\nnew")
    assert a and b and a != b
    assert skill_costs.skill_version("") == ""


def test_a_persons_own_prompt_with_the_load_phrase_is_not_a_run():
    lines = fixture_lines()
    assert any("person-prompt" in line for line in lines)
    rows = skill_costs.parse_invocations(lines)
    assert "zeta" not in {r["skill"] for r in rows}


def test_the_canary_argument_is_nowhere_in_the_parsed_rows():
    assert CANARY in FIXTURE.read_text(encoding="utf-8")
    rows = skill_costs.parse_invocations(fixture_lines())
    assert CANARY not in json.dumps(rows)


def seed(tmp_path, day="2026-12-01"):
    store = HistoryStore(tmp_path / "history.db")
    store.connect()
    for run in skill_costs.parse_invocations(fixture_lines(day)):
        store.add_skill_invocation(**run)
    return store


def seed_turns(store, lines):
    from dark_army_daemon import transcript_scan
    for turn in transcript_scan.parse_turns(lines):
        fields = {k: v for k, v in turn.items() if k not in ("session_id", "ts")}
        fields.pop("cache_split_known", None)
        store.add_turn(turn["session_id"], turn["ts"], **fields)


def test_fold_assigns_main_and_sidechain_turns_to_the_latest_run(tmp_path):
    store = seed(tmp_path)
    seed_turns(store, fixture_lines())
    fold = skill_costs.fold(store._query(skill_costs.INVOCATIONS_SQL, (0.0,)),
                            store._query(skill_costs.TURNS_SQL, (0.0,)))
    rows = {r["skill"]: r for r in fold["skills"]}
    assert rows["alpha"]["invocations"] == 2
    assert rows["alpha"]["typed"] == 2 and rows["alpha"]["agent"] == 0
    assert rows["alpha"]["turns"] == 3          # m1 + sidechain m2 + m4
    assert rows["beta"]["turns"] == 1 and rows["beta"]["agent"] == 1
    assert fold["unmatched_turns"] == 1         # gamma has no run before it
    assert fold["measurement"] == "estimated_from_tokens"
    for row in fold["skills"]:
        if row["estimated_cost_usd"] is not None:
            assert row["mean_cost_usd"] == row["estimated_cost_usd"] / row["invocations"]
    assert CANARY not in json.dumps(fold)
    store.close()


def run(session, skill, ts, version, origin="typed", ident=None):
    return {"invocation_id": ident or f"{session}-{skill}-{ts}", "session_id": session,
            "skill": skill, "ts": ts, "day": skill_costs.local_day(ts),
            "version": version, "origin": origin}


def turn(session, skill, ts, model="claude-sonnet-4-5", output=1000):
    return {"session_id": session, "attr_skill": skill, "ts": ts, "model": model,
            "day": skill_costs.local_day(ts), "input_tokens": 0,
            "output_tokens": output, "cache_read": 0, "cache_creation": 0,
            "cache_write_5m": None, "cache_write_1h": None}


def test_an_unknown_model_is_unpriced_never_zero():
    fold = skill_costs.fold([run("s", "x", 100.0, "v1")],
                            [turn("s", "x", 101.0, model="no-such-model")])
    row = fold["skills"][0]
    assert row["estimated_cost_usd"] is None and row["mean_cost_usd"] is None
    assert row["unpriced_turns"] == 1


def test_change_pct_needs_three_runs_on_each_version():
    def build(old_runs, new_runs, new_out):
        runs, turns, t = [], [], 1000.0
        for i in range(old_runs):
            runs.append(run("s", "x", t, "old")); turns.append(turn("s", "x", t + 1)); t += 10
        for i in range(new_runs):
            runs.append(run("s", "x", t, "new")); turns.append(turn("s", "x", t + 1, output=new_out)); t += 10
        return skill_costs.fold(runs, turns)["skills"][0]
    full = build(3, 3, 500)
    assert [v["version"] for v in full["versions"]] == ["new", "old"]
    assert full["change_pct"] == -50
    assert build(3, 2, 500)["change_pct"] is None


def test_spend_lands_on_the_runs_own_day_across_midnight():
    midnight = time.mktime((2026, 12, 1, 23, 59, 50, 0, 0, -1))
    fold = skill_costs.fold([run("s", "x", midnight, "v")],
                            [turn("s", "x", midnight + 30)])
    assert [d["day"] for d in fold["days"]] == ["2026-12-01"]
    assert fold["days"][0]["estimated_cost_usd"] > 0


def test_shipped_skills_match_the_pack_directories():
    names = set()
    for folder in [PACK / "template" / ".claude" / "skills", *PACK.glob("profiles/*/skills")]:
        names |= {p.name for p in folder.iterdir() if p.is_dir()}
    assert skill_costs.SHIPPED_SKILLS == tuple(sorted(names))
    assert skill_costs.analytics_slug("review") == "review"
    assert skill_costs.analytics_slug("acme-deploy") == "other"
