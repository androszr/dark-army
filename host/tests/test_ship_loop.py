"""The improvement loop's helper (`.claude/skills/buildidea/loop.py`): friction
dedup, the one-friction-per-run marker, rule checks, the run record."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import stat
import subprocess
from pathlib import Path

import pytest

from dark_army_daemon import work_record

REPO = Path(__file__).resolve().parents[2]
LOOP = REPO / ".claude/skills/buildidea/loop.py"
IMPLEMENT = REPO / ".claude/skills/buildidea/references/implement.md"
_spec = importlib.util.spec_from_file_location("ship_loop", LOOP)
loop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(loop)

ROOT = "/work/proj"


def _state(tmp_path, cards):
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"board": {"cards": cards}}))
    return str(path)


def _run(argv, env=None):
    lines = []
    assert loop.main(argv, env=env or {}, out=lines.append) == 0
    return lines


def test_dedup_new_when_the_board_has_nothing_like_it(tmp_path):
    state = _state(tmp_path, [{"title": "Unrelated paint job", "root": ROOT}])
    assert _run(["dedup", "--title", "Friction: flaky timer test", "--root", ROOT,
                 "--state-file", state]) == ["NEW"]


def test_dedup_duplicate_on_equal_text(tmp_path):
    state = _state(tmp_path, [{"title": "Friction: flaky timer test", "root": ROOT}])
    out = _run(["dedup", "--title", "Friction: flaky timer test", "--root", ROOT,
                "--state-file", state])
    assert out == ["DUPLICATE: Friction: flaky timer test"]


def test_dedup_duplicate_on_a_reworded_title(tmp_path):
    state = _state(tmp_path, [{"title": "Friction: the flaky timer test fails", "root": ROOT}])
    out = _run(["dedup", "--title", "Friction: flaky timer test fails", "--root", ROOT,
                "--state-file", state])
    assert out[0].startswith("DUPLICATE: ")


def test_dedup_new_when_the_same_title_lives_under_another_root(tmp_path):
    state = _state(tmp_path, [{"title": "Friction: flaky timer test", "root": "/work/other"}])
    assert _run(["dedup", "--title", "Friction: flaky timer test", "--root", ROOT,
                 "--state-file", state]) == ["NEW"]


def test_dedup_unknown_on_an_unreadable_state_file():
    out = _run(["dedup", "--title", "Friction: x", "--state-file", "/nonexistent"])
    assert out[0].startswith("UNKNOWN: ")


def _scratch(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    rows = [
        {"gate": "dispatch", "attempt": None, "dispatch": 1, "reason": "initial"},
        {"gate": "dispatch", "attempt": None, "dispatch": 2, "reason": "verify"},
        {"gate": "dispatch", "attempt": None, "dispatch": 3, "reason": "verify"},
        {"gate": "pytest-targeted", "attempt": 0, "dispatch": 1, "exit": 0},
        {"gate": "pytest-targeted", "attempt": 1, "dispatch": 2, "exit": 0},
    ]
    (scratch / "ship-attempts.json").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")
    (scratch / "pre-existing.txt").write_text("a::b\nc::d\n")
    return scratch


def _close(tmp_path, scratch, *extra, state=None):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    state = state or _state(tmp_path, [])
    argv = ["close", "--scratch", str(scratch), "--card", "A card",
            "--plan", "/p/plan.md", "--verify", "PASS", "--audit", "SHIP",
            "--integration", "none", "--security", "none", "--closed", "yes",
            "--check-file", "none", "--state-file", state, "--root", ROOT, *extra]
    return _run(argv, env={"HOME": str(home)}), home


def test_a_second_friction_call_says_already_and_changes_nothing(tmp_path):
    scratch = _scratch(tmp_path)
    first, home = _close(tmp_path, scratch, "--friction", "Friction: slow lane")
    assert "FRICTION NEW: Friction: slow lane" in first
    second, _ = _close(tmp_path, scratch, "--friction", "Friction: another thing")
    assert second[0] == "FRICTION already: Friction: slow lane"
    ledger = home / ".dark-army" / "ship-runs.jsonl"
    assert len(ledger.read_text().splitlines()) == 1


def test_the_prefix_is_added_and_the_title_clamped(tmp_path):
    scratch = _scratch(tmp_path)
    out, _ = _close(tmp_path, scratch, "--friction", "x" * 300)
    new = [ln for ln in out if ln.startswith("FRICTION NEW: ")][0]
    title = new[len("FRICTION NEW: "):]
    assert title.startswith("Friction: ") and len(title) <= 120


def test_a_duplicate_friction_is_named_and_recorded(tmp_path):
    scratch = _scratch(tmp_path)
    state = _state(tmp_path, [{"title": "Friction: slow lane", "root": ROOT}])
    out, home = _close(tmp_path, scratch, "--friction", "slow lane", state=state)
    assert "FRICTION DUPLICATE: Friction: slow lane" in out
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["friction"]["status"] == "duplicate"


def test_rules_ok_and_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(REPO)
    ok, *_ = loop.check_rule("f => host/tests/test_ship_loop.py::test_rules_ok_and_missing")
    assert ok
    assert not loop.check_rule("f => host/tests/test_ship_loop.py::test_no_such_case")[0]
    assert not loop.check_rule("f => host/tests/nope.py::test_x")[0]
    assert loop.check_rule("f => host/tests/test_ship_loop.py:1")[0]
    assert not loop.check_rule("f => host/tests/test_ship_loop.py:99999")[0]
    assert not loop.check_rule("no arrow here")[0]


def test_close_prints_rule_lines(tmp_path, monkeypatch):
    monkeypatch.chdir(REPO)
    out, _ = _close(tmp_path, _scratch(tmp_path),
                    "--rule", "1 => host/tests/test_ship_loop.py:1",
                    "--rule", "2 => host/tests/nope.py::test_x",
                    "--friction", "none")
    assert any(ln.startswith("RULE ok: ") for ln in out)
    assert any(ln.startswith("RULE missing: ") for ln in out)
    assert "FRICTION none" in out


def test_the_row_is_folded_from_the_scratch_ledger(tmp_path):
    scratch = _scratch(tmp_path)
    proven = {"new": 7, "before": 5, "planted": 1, "weak": 1, "first_weak": 2,
              "not_proven": 0,
              "mistakes": 5, "caught": 4, "seconds": 61}
    (scratch / "proof.json").write_text(json.dumps(dict(proven, v=1, tests=[])))
    out, home = _close(tmp_path, scratch, "--friction", "none")
    assert out[-1].startswith("RECORDED ")
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["v"] == 1
    assert row["dispatches"] == {"initial": 1, "verify": 2}
    assert sum(row["dispatches"].values()) - 1 == 2
    assert row["gate_attempts"] == {"pytest-targeted": 2}
    assert row["pre_existing"] == 2 and row["in_flight"] == 0
    assert row["closed"] is True and row["check_file"] is False
    assert row["rules"] == []
    assert row["test_proof"] == proven
    # What the card's record sends on: this run's row, found by the card's
    # title or plan, numbers only; an older row is not this run's.
    ledger = home / ".dark-army" / "ship-runs.jsonl"
    sent = work_record.read_test_proof(ledger, "c1", "A card", "", row["at"])
    assert sent == {"tests_new": 7, "tests_proven": 6, "tests_weak": 2,
                    "mistakes": 5, "caught": 4}
    assert work_record.read_test_proof(ledger, "c1", "other", "/p/plan.md",
                                       row["at"]) == sent
    assert work_record.read_test_proof(ledger, "c1", "A card", "",
                                       row["at"] + 60) == {}


def test_the_row_folds_each_gates_processor_and_wall_seconds(tmp_path):
    scratch = _scratch(tmp_path)
    rows = [
        {"gate": "pytest-touched", "attempt": 0, "cpu_s": 10.5, "wall_s": 20},
        {"gate": "pytest-touched", "attempt": 1, "cpu_s": 4.25, "wall_s": 6},
        {"gate": "pytest-full", "attempt": 0, "cpu_s": 500, "wall_s": 180},
        {"gate": "swift", "attempt": 0, "cpu_s": "nonsense"},
    ]
    with open(scratch / "ship-attempts.json", "a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    _, home = _close(tmp_path, scratch, "--friction", "none")
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["gate_seconds"] == {
        "pytest-touched": {"cpu": 14.8, "wall": 26, "runs": 2},
        "pytest-full": {"cpu": 500, "wall": 180, "runs": 1},
    }


def test_a_ledger_without_seconds_folds_to_none_of_them(tmp_path):
    scratch = _scratch(tmp_path)
    _, home = _close(tmp_path, scratch, "--friction", "none")
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["gate_seconds"] == {}


def test_close_prints_the_tally_the_card_reports_from(tmp_path):
    scratch = _scratch(tmp_path)
    out, home = _close(tmp_path, scratch)
    # Two verify dispatches after the first are two repair rounds; the two
    # test-gate runs are a different count.
    assert [ln for ln in out if ln.startswith("TALLY ")] == [
        "TALLY repairs=2 gate_attempts=2"]
    assert out[-1].startswith("RECORDED ")


def test_a_clean_run_tallies_no_repairs(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    (scratch / "ship-attempts.json").write_text(json.dumps(
        {"gate": "dispatch", "attempt": None, "dispatch": 1,
         "reason": "initial"}) + "\n")
    out, _ = _close(tmp_path, scratch)
    assert "TALLY repairs=0 gate_attempts=0" in out


def test_the_row_lists_the_bug_reports_the_run_filed(tmp_path):
    """`docs/agent-issues.md`: cards whose `issue.from_card` is this run's card
    (by id, or by the title `--card` carries); none gives `[]`."""
    scratch = _scratch(tmp_path)
    cards = [
        {"id": "K1", "title": "A card", "root": ROOT},
        {"id": "B1", "title": "Bug: one", "root": ROOT,
         "issue": {"from_card": "K1", "state": "opened"}},
        {"id": "B2", "title": "Bug: two", "root": ROOT,
         "issue": {"from_card": "K1", "state": "held"}},
        {"id": "B3", "title": "Bug: elsewhere", "root": ROOT,
         "issue": {"from_card": "K9", "state": "held"}},
        {"id": "B4", "title": "Bug: ragged", "root": ROOT, "issue": "junk"},
    ]
    _out, home = _close(tmp_path, scratch, state=_state(tmp_path, cards))
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["issues"] == [{"title": "Bug: one", "state": "opened"},
                             {"title": "Bug: two", "state": "held"}]
    other = tmp_path / "again"
    other.mkdir()
    _out, home2 = _close(other, _scratch(other),
                         state=_state(other, [{"id": "K1", "title": "A card"}]))
    assert json.loads(
        (home2 / ".dark-army" / "ship-runs.jsonl").read_text())["issues"] == []


def test_file_and_folder_modes(tmp_path):
    _, home = _close(tmp_path, _scratch(tmp_path), "--friction", "none")
    folder, ledger = home / ".dark-army", home / ".dark-army" / "ship-runs.jsonl"
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(ledger).st_mode) == 0o600


def test_the_ledger_trims_from_2000_to_1500(tmp_path):
    path = tmp_path / "ship-runs.jsonl"
    path.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(2000)))
    loop.append_row(str(path), {"n": 2000})
    lines = path.read_text().splitlines()
    assert len(lines) == 1500
    assert json.loads(lines[-1]) == {"n": 2000}


def test_the_legacy_state_folder_is_used_when_only_it_exists(tmp_path):
    (tmp_path / ".bob-companion").mkdir()
    assert loop.ship_runs_path({"HOME": str(tmp_path)}).startswith(
        str(tmp_path / ".bob-companion"))


def test_loop_parses_as_python_39():
    ast.parse(LOOP.read_text(), feature_version=(3, 9))


def test_implement_mode_runs_the_loop_at_handoff():
    text = IMPLEMENT.read_text()
    phase7 = text.split("## Phase 7: handoff", 1)[1]
    assert phase7.index("loop.py close") < phase7.index("close-out.sh")
    panel = text.split("### Phases 6.7–6.9", 1)[1].split("### Phase 6.7:", 1)[0]
    assert "RULE:" in panel
    assert "FRICTION NEW" in phase7 and "Friction from:" in phase7


def test_dedup_columns_filter_ignores_running_and_done_cards(tmp_path):
    title = "Scout: Weekly retrospective"
    cols = ["--columns", "prep,backlog"]
    state = _state(tmp_path, [{"title": title, "root": ROOT, "column_name": "In progress"},
                              {"title": title, "root": ROOT, "column_name": "Done"}])
    assert _run(["dedup", "--title", title, "--root", ROOT, "--state-file", state,
                 *cols]) == ["NEW"]
    state = _state(tmp_path, [{"title": title, "root": ROOT, "column_name": "Prep"}])
    assert _run(["dedup", "--title", title, "--root", ROOT, "--state-file", state,
                 *cols])[0].startswith("DUPLICATE: ")
    assert _run(["dedup", "--title", title, "--root", ROOT, "--state-file", state])[0] \
        .startswith("DUPLICATE: ")


def test_rerunning_close_keeps_one_row_with_the_latest_rules(tmp_path, monkeypatch):
    monkeypatch.chdir(REPO)
    scratch = _scratch(tmp_path)
    _, home = _close(tmp_path, scratch, "--friction", "none",
                     "--rule", "1 => host/tests/nope.py::test_x")
    out, _ = _close(tmp_path, scratch, "--friction", "none",
                    "--rule", "1 => host/tests/test_ship_loop.py:1")
    lines = (home / ".dark-army" / "ship-runs.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["rules"][0]["ok"] is True
    # A re-run that asks for a friction after one was recorded: still one line.
    _close(tmp_path, scratch, "--friction", "Friction: slow lane")
    out, _ = _close(tmp_path, scratch, "--friction", "Friction: other",
                    "--rule", "1 => host/tests/nope.py::test_x")
    assert "FRICTION already: Friction: slow lane" in out
    lines = (home / ".dark-army" / "ship-runs.jsonl").read_text().splitlines()
    row = json.loads(lines[0])
    assert len(lines) == 1 and row["rules"][0]["ok"] is False
    assert row["friction"]["title"] == "Friction: slow lane"


def test_digits_keep_titles_apart():
    assert loop.normalise("Friction: gate 3 flaky") != loop.normalise("gate 4 flaky")
    assert not loop.similar("gate 3 flaky", "gate 4 flaky")
    assert loop.similar("gate 3 flaky", "Friction: Gate 3 flaky")


def test_the_loopback_read_has_no_proxy_and_a_checked_port():
    assert "ProxyHandler({})" in LOOP.read_text()
    assert "urlopen(" not in LOOP.read_text()
    assert loop.api_port({"BOB_COMPANION_API_PORT": "20001"}) == "20001"
    for bad in ("", "x/../y", "80 80", "1.2"):
        assert loop.api_port({"BOB_COMPANION_API_PORT": bad}) == "19874"


def test_an_unknown_friction_is_retried_on_the_next_close(tmp_path):
    scratch = _scratch(tmp_path)
    first, home = _close(tmp_path, scratch, "--friction", "Friction: slow lane",
                         state="/nonexistent")
    assert any(ln.startswith("FRICTION unknown: ") for ln in first)
    second, _ = _close(tmp_path, scratch, "--friction", "Friction: slow lane")
    assert "FRICTION NEW: Friction: slow lane" in second
    lines = (home / ".dark-army" / "ship-runs.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["friction"]["status"] == "new"


def test_a_deleted_ledger_is_recreated_on_re_close(tmp_path):
    scratch = _scratch(tmp_path)
    _, home = _close(tmp_path, scratch, "--friction", "none")
    ledger = home / ".dark-army" / "ship-runs.jsonl"
    ledger.unlink()
    out, _ = _close(tmp_path, scratch, "--friction", "none")
    assert out[-1].startswith("RECORDED ") and "failed" not in out[-1]
    assert len(ledger.read_text().splitlines()) == 1


PACK_IMPLEMENT = (REPO / "host/dark_army_menubar/agent_pack/template/.claude/skills"
                  / "buildidea/references/implement.md")


def _git(cwd, *argv):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *argv],
                   cwd=str(cwd), check=True, capture_output=True)


def _main_and_worktree(tmp_path):
    main = tmp_path / "proj"
    main.mkdir()
    _git(main, "init", "-q")
    (main / "a.txt").write_text("a")
    _git(main, "add", "a.txt")
    _git(main, "commit", "-q", "-m", "one")
    tree = main / ".worktrees" / "card-1"
    _git(main, "worktree", "add", "-q", "-b", "card/1", str(tree))
    return main, tree


@pytest.mark.slow
def test_project_root_from_a_worktree_is_the_main_checkout(tmp_path, monkeypatch):
    main, tree = _main_and_worktree(tmp_path)
    monkeypatch.chdir(tree)
    assert loop.project_root() == os.path.realpath(str(main))
    monkeypatch.chdir(main)
    assert loop.project_root() == os.path.realpath(str(main))


@pytest.mark.slow
def test_dedup_without_root_matches_from_a_worktree(tmp_path, monkeypatch):
    main, tree = _main_and_worktree(tmp_path)
    state = _state(tmp_path, [{"title": "Friction: flaky timer test",
                               "root": os.path.realpath(str(main))}])
    monkeypatch.chdir(tree)
    out = _run(["dedup", "--title", "Friction: flaky timer test", "--state-file", state])
    assert out[0].startswith("DUPLICATE: ")


@pytest.mark.slow
def test_the_row_names_its_project(tmp_path, monkeypatch):
    main, tree = _main_and_worktree(tmp_path)
    scratch = _scratch(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.chdir(tree)
    argv = ["close", "--scratch", str(scratch), "--card", "A card",
            "--plan", "/p/plan.md", "--verify", "PASS", "--audit", "SHIP",
            "--integration", "none", "--security", "none", "--closed", "yes",
            "--check-file", "none", "--state-file", _state(tmp_path, []),
            "--friction", "none"]
    _run(argv, env={"HOME": str(home)})
    row = json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())
    assert row["project"] == os.path.realpath(str(main))
    assert row["v"] == 1
    assert row["root"] == os.path.realpath(str(tree))  # where the run ran


def test_loop_names_no_dark_army_only_file():
    text = LOOP.read_text()
    for name in ("issue_report", "first_run_walkthrough",
                 "test_title_rule_matches_loop_dedup"):
        assert name not in text, name


def test_pack_implement_runs_the_loop_at_handoff():
    text = PACK_IMPLEMENT.read_text()
    phase7 = text.split("## Phase 7: handoff", 1)[1]
    assert phase7.index("loop.py close") < phase7.index("close-out.sh")
    assert "FRICTION NEW" in phase7 and "Friction from:" in phase7
    audit = text.split("### Phase 6.7", 1)[1].split("### Phase 6.8", 1)[0]
    assert "RULE:" in audit


# --- failing tests and added tests on the record ----------------------------


def _ledger_rows(scratch, rows):
    with open(scratch / "ship-attempts.json", "a", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")


def _recorded(home):
    return json.loads((home / ".dark-army" / "ship-runs.jsonl").read_text())


@pytest.mark.parametrize("rows, expected, dropped", [
    # no red run: an empty record, which is not "not recorded"
    ([], {}, None),
    # the union per gate, first seen first; `all_failing_ids` wins over
    # `failing_ids`, which is read where it is the only key
    ([{"gate": "pytest-targeted", "failing_ids": ["t::b"],
       "all_failing_ids": ["t::b", "t::a"]},
      {"gate": "pytest-targeted", "failing_ids": ["t::a", "t::c"]},
      {"gate": "swift", "failing_ids": ["testX"]}],
     {"pytest-targeted": ["t::b", "t::a", "t::c"], "swift": ["testX"]}, None),
    # 200 ids a gate, 300 characters an id, and what was cut is counted
    ([{"gate": "pytest-full", "failing_ids": ["i%d" % n for n in range(205)]},
      {"gate": "swift", "failing_ids": ["x" * 400]}],
     {"pytest-full": ["i%d" % n for n in range(200)], "swift": ["x" * 300]}, 5),
])
def test_the_row_names_the_tests_that_failed(tmp_path, rows, expected, dropped):
    scratch = _scratch(tmp_path)
    _ledger_rows(scratch, rows)
    _, home = _close(tmp_path, scratch, "--friction", "none")
    row = _recorded(home)
    assert row["failed_tests"] == expected
    assert row.get("failed_tests_dropped") == dropped


def test_no_ledger_means_the_failures_were_not_recorded(tmp_path):
    scratch = tmp_path / "empty"
    scratch.mkdir()
    _, home = _close(tmp_path, scratch, "--friction", "none")
    row = _recorded(home)
    assert "failed_tests" not in row and "tests_added" not in row
    assert "test_proof" not in row


@pytest.mark.slow
def test_tests_added_counts_the_diff_and_untracked_files(tmp_path):
    proj = tmp_path / "proj"
    (proj / "tests").mkdir(parents=True)
    (proj / "AppTests").mkdir()
    _git(proj, "init", "-q")
    (proj / "tests/test_old.py").write_text(
        "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n")
    _git(proj, "add", ".")
    _git(proj, "commit", "-q", "-m", "one")
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(proj), text=True,
                          capture_output=True, check=True).stdout.strip()
    scratch = _scratch(tmp_path)
    (scratch / "pre-ship-head.txt").write_text(head + "\n")
    # one removed, three added in a tracked file
    (proj / "tests/test_old.py").write_text(
        "def test_one():\n    pass\n\n\nasync def test_three():\n    pass\n\n\n"
        "def test_four():\n    pass\n\n\ndef test_five():\n    pass\n")
    # untracked: Swift, both spellings, `@Test` on its own line counted once
    (proj / "AppTests/FooTests.swift").write_text(
        "func testA() {}\n@Test func b() {}\n@Test\nfunc testC() {}\n")
    # a Vitest file and a Blood file count too
    (proj / "web.test.ts").write_text('it("a", () => {})\ntest("b", () => {})\n')
    (proj / "loot_tests.blood").write_text('test "a find" {\n}\n')
    # not a test file, so its names are not tests
    (proj / "probe.py").write_text("def test_connection():\n    pass\n")
    out = _run(["tests-added", "--scratch", str(scratch), "--root", str(proj)])
    assert out == ["TESTS ADDED: 8 in 3 new file(s)"]
    assert loop.tests_added(str(scratch), str(proj)) == {"functions": 8, "files": 3}


def test_tests_added_without_a_baseline_is_unknown(tmp_path):
    out = _run(["tests-added", "--scratch", str(tmp_path)])
    assert out[0].startswith("TESTS ADDED: unknown")
