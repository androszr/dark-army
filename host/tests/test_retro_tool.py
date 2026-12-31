"""The weekly retrospective's tool (`tools/retro.py`) and its procedure."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "tools/retro.py"
_spec = importlib.util.spec_from_file_location("retro_tool", TOOL)
retro = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(retro)

WINDOW = {"from": 1000.0, "to": 2000.0}


def _row(at=1500, closed=True, check=False, dispatches=None, friction=None, rules=None):
    return {"v": 1, "at": at, "closed": closed, "check_file": check,
            "dispatches": dispatches or {"initial": 1}, "verify": "PASS",
            "friction": friction or {"title": "", "status": "none"},
            "rules": rules or []}


def _figs(rows, outcomes=None, runs=None, events=None):
    return retro.figures(rows, outcomes or {"rework_rate": 0.25, "submitted_cards": 4},
                         runs if runs is not None else [], events or [], WINDOW)


def test_figures_from_synthetic_inputs():
    rows = [_row(check=True), _row(check=False, dispatches={"initial": 1, "verify": 2}),
            _row(at=5)]  # outside the window
    runs = [{"phase": "build", "amount": 2.0, "currency": "USD", "cost_coverage": "complete"},
            {"phase": "build", "amount": 4.0, "currency": "USD", "cost_coverage": "partial"}]
    fig = _figs(rows, runs=runs)
    assert fig["manual_check_rate"] == {"value": 0.5, "n": 2}
    assert fig["repair_rounds"] == {"median": 1.0, "max": 2, "n": 2}
    assert fig["verdict_mix"]["counts"]["verify"] == {"PASS": 2}
    assert fig["cost_per_phase"]["phases"]["build"]["USD"] == {"total": 6.0, "runs": 2}
    assert fig["cost_per_phase"]["coverage"] == {"complete": 1, "partial": 1}
    assert fig["rework_rate"] == {"value": 0.25, "n": 4}
    assert retro.is_unavailable(fig["tests_proven_share"])
    proven = {"new": 8, "before": 5, "planted": 1}
    shown = _figs([dict(_row(), test_proof=proven), _row()])
    assert shown["tests_proven_share"] == {"value": 0.75, "n": 8}


def test_a_failed_outcomes_fetch_is_unavailable_never_zero():
    def boom(root, window, env):
        raise OSError("daemon down")
    rows, summary, runs, ev, _ = retro.collect("/r", WINDOW, {"HOME": "/nonexistent"},
                                            fetch=boom, events=lambda e, w: [])
    assert retro.is_unavailable(summary) and "daemon down" in summary["unavailable"]
    fig = retro.figures([], summary, runs, ev, WINDOW)
    assert retro.is_unavailable(fig["rework_rate"])
    assert retro.is_unavailable(fig["cost_per_phase"])


def test_an_absent_ledger_is_unavailable(tmp_path):
    rows, *_ = retro.collect("/r", WINDOW, {"HOME": str(tmp_path)},
                             fetch=lambda r, w, e: ({}, []), events=lambda e, w: [])
    assert retro.is_unavailable(rows)
    fig = retro.figures(rows, {}, [], [], WINDOW)
    assert retro.is_unavailable(fig["manual_check_rate"])
    assert retro.is_unavailable(fig["repair_rounds"])


def test_api_error_loops_count_only_sessions_with_three_errors():
    ev = [{"kind": "session_error", "session_id": "a"}] * 3 + \
         [{"kind": "session_error", "session_id": "b"}] * 2 + \
         [{"kind": "session_start", "session_id": "c"}] * 5
    fig = _figs([_row()], events=ev)["api_error_loops"]
    assert fig["value"] == 1 and fig["sessions"] == ["a"]
    assert fig["label"] == "last day, machine-wide"


def test_the_default_window_follows_the_newest_figures(tmp_path):
    old = tmp_path / "scout" / "2026-01-01-weekly-retrospective"
    new = tmp_path / "scout" / "2026-02-01-weekly-retrospective"
    for folder, to in ((old, 100.0), (new, 5000.0)):
        folder.mkdir(parents=True)
        (folder / "figures.json").write_text(json.dumps(
            {"window": {"from": to - 10, "to": to}, "figures": {}}))
    doc = retro.run(["--root", str(tmp_path), "--to", "9000",
                     "--out", str(tmp_path / "f.json"), "--markdown", str(tmp_path / "f.md")],
                    env={"HOME": str(tmp_path)},
                    fetch=lambda r, w, e: ({}, []), events=lambda e, w: [])
    assert doc["window"]["from"] == 5000.0
    assert (tmp_path / "f.md").read_text().startswith("| Figure")


def _with_manual(rate, n):
    return {"manual_check_rate": {"value": rate, "n": n}}


def test_a_worsened_manual_rate_ranks_and_small_n_does_not():
    ranked = retro.trends(_with_manual(0.6, 5), _with_manual(0.2, 5))
    assert ranked[0]["metric"] == "manual_check_rate" and ranked[0]["rank"] == 1
    assert retro.trends(_with_manual(0.6, 2), _with_manual(0.2, 5)) == []
    assert retro.trends(_with_manual(0.1, 5), _with_manual(0.2, 5)) == []


def test_a_recurring_friction_title_ranks_first():
    now = _with_manual(0.6, 5)
    now["friction"] = {"n": 2, "titles": [{"title": "Friction: slow lane", "count": 2}]}
    ranked = retro.trends(now, _with_manual(0.2, 5))
    assert ranked[0]["metric"] == "friction"
    assert ranked[1]["metric"] == "manual_check_rate"


def test_friction_duplicates_count_as_recurrences():
    rows = [_row(friction={"title": "Friction: slow lane", "status": "new"}),
            _row(friction={"title": "friction: Slow lane", "status": "duplicate"})]
    fig = _figs(rows)["friction"]
    assert fig["titles"][0]["count"] == 2


def test_markdown_has_one_line_per_trend():
    now = _with_manual(0.6, 5)
    ranked = retro.trends(now, _with_manual(0.2, 5))
    md = retro.markdown(now, _with_manual(0.2, 5), ranked)
    assert sum(1 for ln in md.splitlines() if ln.startswith("- #")) == len(ranked) == 1


def test_an_old_row_missing_rules_is_still_read():
    row = {"at": 1500, "closed": True}
    fig = _figs([row])
    assert fig["manual_check_rate"]["n"] == 1
    assert retro.is_unavailable(fig["rules"])


def test_the_tool_imports_only_the_standard_library():
    tree = ast.parse(TOOL.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert names <= set(sys.stdlib_module_names) | {"__future__"}


def test_scout_carries_the_retrospective_exception(tmp_path):
    retro_md = (REPO / ".claude/skills/scout/references/retro.md").read_text()
    for needle in ("tools/retro.py", "loop.py dedup", 'kind: "scout"', "at most three"):
        assert needle in retro_md
    assert "references/retro.md" in (REPO / ".claude/skills/scout/references/scout.md").read_text()
    # The report shape the procedure asks for passes the scout checker.
    spec = importlib.util.spec_from_file_location(
        "scout_check", REPO / ".claude/skills/scout/scout_check.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    now = _with_manual(0.6, 5)
    md = retro.markdown(now, _with_manual(0.2, 5), retro.trends(now, _with_manual(0.2, 5)))
    report = ("# Weekly retrospective\n\n- **Card:** Scout: Weekly retrospective\n"
              "- **Project:** dark-army\n- **Question:** What got worse this week?\n"
              "- **Verdict:** manual_check_rate rose\n- **Confidence:** medium\n"
              "- **Recommendation:** needs-decision\n- **Sources:** tools/retro.py\n\n"
              "## Question\nWhat got worse?\n\n## What was found\nSee evidence.\n\n"
              "## Evidence\n" + md + "\n## Recommendation\nFile the cards.\n\n"
              "## Open questions\nNone.\n")
    assert check.check(report) == []


def test_retro_reads_loopback_without_proxy_and_checks_the_port():
    assert "ProxyHandler({})" in TOOL.read_text()
    assert "urlopen(" not in TOOL.read_text()
    assert retro.api_port({"BOB_COMPANION_API_PORT": "20001"}) == "20001"
    assert retro.api_port({"BOB_COMPANION_API_PORT": "evil:1/x"}) == "19874"


def test_friction_grouping_keeps_digits():
    rows = [_row(friction={"title": "Friction: gate 3 flaky", "status": "new"}),
            _row(friction={"title": "Friction: gate 4 flaky", "status": "new"})]
    assert len(_figs(rows)["friction"]["titles"]) == 2


def test_rows_for_keeps_this_project_and_legacy_rows():
    root = "/work/proj"
    mine = dict(_row(), project=root)
    tree = dict(_row(), root=root + "/.worktrees/card-x")
    other = dict(_row(), project="/work/other")
    legacy = _row()
    named_tree = dict(_row(), project=root + "/.worktrees/card-y")
    kept = retro.rows_for([mine, tree, other, legacy, named_tree], root)
    assert kept == [mine, tree, legacy, named_tree]
    marker = retro.unavailable("ledger absent")
    assert retro.rows_for(marker, root) is marker


# --- the procedure figure ---------------------------------------------------

def _reading(**rules):
    return {"v": 1, "rules": rules}


def _procedure_fig(procedures):
    return retro.figures([], {}, [], [], WINDOW, procedures=procedures)["procedure"]


def test_procedure_figure_is_the_share_that_kept_all_with_missed_counts():
    fig = _procedure_fig([
        _reading(impact_before_edit="kept", close_out="kept"),
        _reading(impact_before_edit="missed", close_out="kept"),
        _reading(impact_before_edit="missed", close_out="missed"),
        _reading(close_out="not_applicable")])  # none applied: left out
    assert fig["n"] == 3
    assert abs(fig["value"] - 1 / 3) < 1e-9
    assert fig["missed"] == {"impact_before_edit": 2, "close_out": 1}


def test_procedure_figure_is_unavailable_never_zero():
    assert retro.is_unavailable(_procedure_fig([]))
    assert retro.is_unavailable(_procedure_fig(None))
    assert retro.is_unavailable(_procedure_fig(
        [_reading(close_out="not_applicable")]))


def test_a_failing_procedure_seam_is_unavailable_never_zero(tmp_path):
    def boom(root, window, env):
        raise OSError("daemon down")
    doc = retro.run(["--root", str(tmp_path), "--from", "1000", "--to", "2000",
                     "--previous", "", "--out", str(tmp_path / "f.json"),
                     "--markdown", str(tmp_path / "f.md")],
                    env={"HOME": str(tmp_path)}, procedures=boom,
                    fetch=lambda r, w, e: ({}, []), events=lambda e, w: [])
    fig = doc["figures"]["procedure"]
    assert retro.is_unavailable(fig) and "daemon down" in fig["unavailable"]


def test_procedure_missing_share_ranks_when_it_rises_with_enough_runs():
    def with_share(value, n):
        return {"procedure": {"value": value, "n": n, "missed": {}}}
    ranked = retro.trends(with_share(0.4, 5), with_share(0.8, 5))
    assert ranked[0]["metric"] == "procedure_missing_share"
    assert retro.trends(with_share(0.4, 2), with_share(0.8, 5)) == []


def test_the_markdown_has_a_procedure_row_with_missed_counts():
    fig = _procedure_fig([_reading(close_out="missed"),
                          _reading(close_out="kept")])
    md = retro.markdown({"procedure": fig}, None, [])
    (row,) = [ln for ln in md.splitlines() if ln.startswith("| procedure ")]
    assert "0.5 (n=2); missed: close_out x1" in row


def test_fetch_procedures_keeps_in_window_readings_only():
    reading = _reading(close_out="kept")

    def get(path, q):
        if path == "/api/outcomes":
            return {"summary": {}, "cards": [{"card_id": "a"}, {"card_id": "b"},
                                             {"card_id": "c"}]}
        records = {"a": {"recorded_at": 1500, "procedure": reading},
                   "b": {"recorded_at": 5, "procedure": reading},
                   "c": {"recorded_at": 1500, "procedure": None}}
        return {"record": records[q["card"]]}
    got = retro.fetch_procedures("/r", WINDOW, {}, get=get)
    assert got == [reading]


# --- failed tool calls per run (the frozen run-health readings) ---

def _entry(failed, at=1500, root="/r"):
    reading = {} if failed is None else {"failed_calls": failed}
    return {"card_id": "c", "root": root, "at": at, "reading": reading}


def _fig_with(readings):
    return retro.figures([_row()], {}, [], [], WINDOW, readings)


def test_failed_calls_median_max_and_n_over_the_window():
    fig = _fig_with([_entry(0), _entry(5), _entry(30), _entry(None),
                     _entry(99, at=5)])["failed_calls"]
    assert fig == {"median": 5, "max": 30, "n": 3}


def test_failed_calls_unavailable_never_zero(tmp_path):
    assert retro.is_unavailable(_fig_with([_entry(None)])["failed_calls"])
    assert retro.is_unavailable(_fig_with([])["failed_calls"])
    assert retro.is_unavailable(
        retro.figures([], {}, [], [], WINDOW)["failed_calls"])
    *_, readings = retro.collect(
        "/r", WINDOW, {"HOME": str(tmp_path)},
        fetch=lambda r, w, e: ({}, []), events=lambda e, w: [])
    assert retro.is_unavailable(readings)
    assert "run-health" in readings["unavailable"]
    assert retro.is_unavailable(_fig_with(readings)["failed_calls"])


def test_failed_calls_reads_the_ledger_file_and_filters_by_root(tmp_path):
    home = tmp_path / ".dark-army"
    home.mkdir()
    (home / "run-health.json").write_text(json.dumps({"entries": [
        _entry(30, root="/elsewhere"), _entry(12, root="/r/.worktrees/card-x"),
        _entry(7, root="/r")]}))
    *_, readings = retro.collect(
        "/r", WINDOW, {"HOME": str(tmp_path)},
        fetch=lambda r, w, e: ({}, []), events=lambda e, w: [])
    assert sorted(e["reading"]["failed_calls"] for e in readings) == [7, 12]
    (home / "run-health.json").write_text("{not json")
    assert retro.read_run_health({"HOME": str(tmp_path)}) == []


def test_failed_calls_a_risen_median_ranks_and_has_a_markdown_row():
    before = _fig_with([_entry(5), _entry(5), _entry(5)])
    now = _fig_with([_entry(12), _entry(12), _entry(12)])
    ranked = retro.trends(now, before)
    assert [t["metric"] for t in ranked] == ["failed_calls_median"]
    assert "failed_calls" in retro.markdown(now, before, ranked)


def test_test_work_per_card_figures():
    rows = [dict(_row(), gate_attempts={"pytest-full": 2, "phone": 3},
                 gate_seconds={"pytest-full": {"cpu": 600, "runs": 2}},
                 tests_added={"functions": 4, "files": 0}),
            dict(_row(), gate_attempts={"pytest-touched": 1}),
            dict(_row(at=5), gate_attempts={"pytest-full": 9})]
    fig = _figs(rows)
    assert fig["full_runs_per_card"] == {"value": 1.0, "n": 2}
    assert fig["phone_runs_per_card"] == {"value": 3.0, "n": 1}
    assert fig["suite_cpu_per_card"] == {"value": 10.0, "n": 1}
    assert fig["tests_added_per_card"] == {"value": 4.0, "n": 1}
    md = retro.markdown(fig, None, [])
    assert "| full_runs_per_card | 1 (n=2) |" in md
    assert "| tests_added_per_card | 4 (n=1) |" in md


def test_test_work_figures_are_unavailable_never_zero():
    names = ("full_runs_per_card", "phone_runs_per_card",
             "suite_cpu_per_card", "tests_added_per_card")
    for fig in (_figs([_row()]), _figs(retro.unavailable("ledger absent"))):
        for name in names:
            assert retro.is_unavailable(fig[name]), name


def test_a_week_that_removed_tests_is_no_base_for_a_rise():
    def week(added):
        return _figs([dict(_row(), tests_added={"functions": added, "files": 0})
                      for _ in range(retro.MIN_N)])
    risen = [t["metric"] for t in retro.trends(week(9), week(3))]
    assert risen == ["tests_added_per_card"]
    assert retro.trends(week(2), week(-30)) == []


def test_the_test_budget_figure_and_unavailable_without_one(tmp_path):
    assert retro.is_unavailable(retro.budget_figure(str(tmp_path)))
    path = tmp_path / "host/tests/budget/budget.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"suites": {"panel": {"promise": 1, "ceiling": 3}}}')
    figure = retro.budget_figure(str(tmp_path))
    assert figure["value"]["panel"] == {"count": 0, "ceiling": 3, "promise": 1}
