"""`tools/suite_cost.py`: test work per card before and after, and the tests
seen red most."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools/suite_cost.py"
_spec = importlib.util.spec_from_file_location("suite_cost_tool", TOOL)
suite_cost = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(suite_cost)

#: Two cards from before the small run existed, one after, one with neither
#: a measurement nor the new keys.
BEFORE = [
    {"card": "old one", "gate_attempts": {"pytest-full": 3, "phone": 2}},
    {"card": "old two", "gate_attempts": {"pytest-full": 1,
                                          "pytest-targeted": 2}},
]
AFTER = [
    {"card": "new one",
     "gate_attempts": {"pytest-touched": 2, "pytest-full": 1},
     "gate_seconds": {"pytest-full": {"cpu": 600, "wall": 60, "runs": 1},
                      "pytest-touched": {"cpu": 120, "wall": 30, "runs": 2}},
     "tests_added": {"functions": 6, "files": 1},
     "failed_tests": {"pytest-touched": ["t::a", "t::b"]}},
    {"card": "new two", "gate_attempts": {"pytest-touched": 1},
     "failed_tests": {"pytest-touched": ["t::a"]}},
]


def test_before_is_estimated_and_after_is_measured():
    got = suite_cost.report(BEFORE + AFTER)
    before, after = got["before"], got["after"]
    assert before["cards"] == 2 and after["cards"] == 2
    assert before["full_runs"] == 2.0 and after["full_runs"] == 0.5
    assert before["small_runs"] == 1.0 and after["small_runs"] == 1.5
    assert before["phone_cards"] == 1 and before["phone_runs"] == 2.0
    assert after["phone_runs"] is None
    # measured: (600 + 120) s over the one measured card
    assert after["cpu_minutes"] == 12.0 and after["cpu_cards"] == 1
    # estimated: full 600 s a run; nothing measured for phone or targeted
    assert before["cpu_minutes"] == 20.0 and before["cpu_estimated"] is True
    assert after["cpu_estimated"] is False
    assert before["tests_added"] is None and after["tests_added"] == 6.0


@pytest.mark.parametrize("rows, phrase", [
    ([], "too few yet (0 of 20)"),
    (BEFORE + AFTER, "too few yet (2 of 20)"),
    ([{"gate_attempts": {"pytest-full": 1}}] * 20
     + [{"gate_attempts": {"pytest-touched": 1}}] * 20, None),
])
def test_a_small_side_says_so(rows, phrase):
    text = suite_cost.report_text(suite_cost.report(rows))
    assert "before" in text and "after" in text
    if phrase:
        assert phrase in text
    else:
        assert "too few yet" not in text


def test_rows_with_neither_new_key_are_not_recorded_rather_than_zero():
    text = suite_cost.report_text(suite_cost.report(BEFORE))
    assert "not recorded" in text
    assert suite_cost.failing(BEFORE) == {"cards_recorded": 0, "tests": []}


def test_failing_lists_the_tests_red_on_the_most_cards():
    got = suite_cost.failing(BEFORE + AFTER)
    assert got["cards_recorded"] == 2
    assert [(t["id"], t["cards"]) for t in got["tests"]] == [("t::a", 2),
                                                            ("t::b", 1)]


def test_deploy_runs_count_a_guard_without_a_suite_as_reused(tmp_path):
    rows = [
        {"gate": "pytest-full", "dispatch": 1, "exit": 0},
        {"gate": "swift", "dispatch": 1, "exit": 0},
        {"gate": "pytest-guard", "dispatch": 2, "exit": 0},
        {"gate": "pytest-full", "dispatch": 3, "exit": 75},  # waited out
    ]
    (tmp_path / "ship-attempts.json").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")
    assert suite_cost.deploy_runs(str(tmp_path)) == {
        "host_run": 1, "host_reused": 1, "panel_run": 1}
    assert suite_cost.deploy_runs(str(tmp_path / "missing")) is None


def test_the_command_reads_this_project_from_a_temp_home(tmp_path, capsys):
    home = tmp_path / ".dark-army"
    home.mkdir()
    rows = [dict(r, project=str(tmp_path / "proj")) for r in BEFORE]
    rows.append({"project": "/elsewhere", "gate_attempts": {"pytest-full": 9}})
    (home / "ship-runs.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n")
    env = {"HOME": str(tmp_path)}
    root = ["--root", str(tmp_path / "proj")]
    assert suite_cost.main(["report", "--json"] + root, env=env) == 0
    assert json.loads(capsys.readouterr().out)["before"]["cards"] == 2
    assert suite_cost.main(["report"] + root, env=env) == 0
    assert "deploy runs: none recorded" in capsys.readouterr().out
    assert suite_cost.main(["failing"] + root, env=env) == 0
    assert "no card has recorded" in capsys.readouterr().out
    assert suite_cost.main(["report"], env={"HOME": str(tmp_path / "no")}) == 1


def test_the_tool_imports_only_the_standard_library():
    tree = ast.parse(TOOL.read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree)
             if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree)
              if isinstance(n, ast.ImportFrom) and n.module}
    assert names <= set(sys.stdlib_module_names)
