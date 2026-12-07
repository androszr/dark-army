# host/tests/test_swift_pin_audit.py
"""The pure parts of the Swift-pin audit: the static rule, the classifier,
the merge of trace and static, the 30% arithmetic and the marker check.

No pytest subprocess: the static rule runs over the small modules in
`tests/fixtures/swift_pin_audit/` (not collected: `sample_*.py`), and the
tool's functions take plain dicts. The real run is `tools/swift_pin_audit.py
report`, whose acceptance is in the plan.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from tests import swift_pin_static, swift_pin_trace

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "swift_pin_audit"

_spec = importlib.util.spec_from_file_location(
    "swift_pin_audit_tool", ROOT / "tools" / "swift_pin_audit.py")
audit = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(audit)


@pytest.fixture(scope="module")
def analyser():
    return swift_pin_static.Analyser(FIXTURES)


def _reads(analyser, module, name, cls=None):
    return analyser.reads(FIXTURES / f"{module}.py", name, cls)


def test_a_swift_file_named_only_in_a_comment_or_docstring_is_not_a_reader(analyser):
    assert _reads(analyser, "sample_comment_only",
                  "test_names_a_swift_file_only_in_a_comment") is False


def test_a_module_level_read_makes_one_test_of_two_a_reader(analyser):
    assert _reads(analyser, "sample_module_read",
                  "test_uses_the_module_level_read") is True
    assert _reads(analyser, "sample_module_read", "test_does_not") is False


def test_a_reader_through_a_fixture_parameter_is_a_reader(analyser):
    assert _reads(analyser, "sample_fixture_read",
                  "test_reads_through_the_fixture") is True
    assert _reads(analyser, "sample_fixture_read", "test_takes_no_fixture") is False


def test_a_name_imported_from_another_test_module_carries_its_read(analyser):
    assert _reads(analyser, "sample_cross_module",
                  "test_uses_the_imported_read") is True


def test_a_sweep_decorator_reaches_the_swift_it_globs(analyser):
    assert _reads(analyser, "sample_sweep", "test_each_file") is True


def test_a_class_with_a_base_and_a_fixture_by_name_are_unsure(analyser):
    assert _reads(analyser, "sample_unsure", "test_in_a_subclass",
                  "TestBased") is None
    assert _reads(analyser, "sample_unsure",
                  "test_fetches_a_fixture_by_name") is None


def test_a_byte_pin_is_told_by_its_helper_import(analyser):
    path = FIXTURES / "sample_byte_pin.py"
    assert analyser.byte_pins(path, "test_the_copies_agree") is True
    assert analyser.byte_pins(path, "test_plain") is False


@pytest.mark.parametrize("kwargs, expected", [
    (dict(reader=False, kept=True, runs=True, cases=9, twin=True), "N"),
    (dict(reader=True, kept=True, runs=True, cases=9, twin=True), "A"),
    (dict(reader=True, kept=False, runs=True, cases=9, twin=True), "R"),
    (dict(reader=True, kept=False, runs=False, cases=9, twin=True), "D"),
    (dict(reader=True, kept=False, runs=False, cases=4, twin=True), "B"),
    (dict(reader=True, kept=False, runs=False, cases=1, twin=False), "C"),
])
def test_the_classifier_takes_the_first_category_in_precedence(kwargs, expected):
    assert audit.classify(**kwargs) == expected


def test_a_parametrised_invariant_pin_stays_a_keep():
    assert audit.classify(reader=True, kept=True, runs=False, cases=84,
                          twin=False) == "A"


@pytest.mark.parametrize("readers", [0, 1, 10, 229, 2700, 3109])
def test_the_target_is_seventy_percent_of_the_readers_floored(readers):
    assert audit.target_readers(readers) == int(0.7 * readers)


def test_a_test_is_a_reader_by_trace_by_static_or_by_an_unsure_module_read():
    assert audit.is_reader(True, False, False) is True
    assert audit.is_reader(False, True, False) is True
    assert audit.is_reader(False, None, True) is True
    assert audit.is_reader(False, None, False) is False
    assert audit.is_reader(False, False, True) is False


def test_trace_lines_from_two_workers_merge_without_double_counting(tmp_path):
    line = {"kind": "test", "nodeid": "tests/test_a.py::test_one", "files": ["x"],
            "spawned": [], "duration": 0.5, "outcome": "passed"}
    other = dict(line, nodeid="tests/test_b.py::test_two", duration=0.25)
    (tmp_path / "trace-gw0.jsonl").write_text(
        json.dumps(line) + "\n"
        + json.dumps({"kind": "collect", "module": "tests/test_a.py",
                      "files": ["m"]}) + "\n")
    (tmp_path / "trace-gw1.jsonl").write_text(
        json.dumps(other) + "\n" + json.dumps(line) + "\n")
    tests, collected = audit.read_trace(tmp_path)
    assert sorted(tests) == ["tests/test_a.py::test_one", "tests/test_b.py::test_two"]
    assert collected == {"tests/test_a.py": {"m"}}


def _row(nodeid, category, duration=1.0, **over):
    return {"nodeid": nodeid, "category": category, "duration": duration,
            "marked": True, "reader": category != "N", "static": True,
            "trace_files": [], **over}


def test_the_summary_counts_each_test_once_and_shares_the_runtime():
    rows = [_row("tests/a.py::t1", "C", 3.0), _row("tests/a.py::t2", "N", 1.0),
            _row("tests/b.py::t3", "A", 0.0)]
    summary = audit.summarise(rows)
    assert summary["counts"] == {"A": 1, "R": 0, "B": 0, "C": 1, "D": 0, "N": 1}
    assert summary["traced_readers"] == 2
    assert summary["target_readers"] == 1 and summary["must_go"] == 1
    assert summary["runtime_share"]["readers_of_suite"] == 0.75
    assert summary["per_file"]["tests/a.py"]["C"] == 1


def test_compare_prints_readers_then_and_now_and_the_reduction():
    base = {"traced_readers": 1000, "must_go": 300, "target_readers": 700}
    lines = audit.compare_lines(base, {"traced_readers": 770})
    assert lines[0] == "readers-then: 1000" and lines[1] == "readers-now: 770"
    assert "reduction: 230" in lines[2]


def test_check_marker_names_an_unmarked_reader_and_passes_a_consistent_pair(
        tmp_path, capsys):
    good = {"tests": [_row("tests/a.py::t1", "C"), _row("tests/a.py::t2", "N",
                                                         marked=False, static=False)]}
    bad = {"tests": [_row("tests/a.py::t1", "C", marked=False)]}
    path = tmp_path / "report.json"
    path.write_text(json.dumps(good))
    assert audit.main(["check-marker", "--report", str(path)]) == 0
    path.write_text(json.dumps(bad))
    assert audit.main(["check-marker", "--report", str(path)]) == 1
    assert "unmarked reader: tests/a.py::t1" in capsys.readouterr().out


def test_check_marker_flags_a_marked_test_nothing_calls_a_reader():
    row = _row("tests/a.py::t1", "N", marked=True, static=None)
    assert audit.check_marker({"tests": [row]}) == [
        "marked with no evidence: tests/a.py::t1 (static None)"]


def test_a_node_id_splits_into_file_class_function_and_case():
    assert audit.split_nodeid("tests/a.py::TestX::test_y[one-two]") == (
        "tests/a.py", "TestX", "test_y", "one-two")
    assert audit.split_nodeid("tests/a.py::test_y") == ("tests/a.py", None, "test_y", "")


def test_the_trace_names_app_source_only(monkeypatch):
    app = swift_pin_trace._APP_FOLDERS[0] + "A" + swift_pin_trace._SUFFIXES[0]
    assert swift_pin_trace.app_source(app) is not None
    assert swift_pin_trace.app_source(str(ROOT / "host" / "setup.py")) is None
    assert swift_pin_trace.app_source(3) is None


def test_a_test_that_reads_through_product_code_is_listed_by_name():
    listed = swift_pin_static.INDIRECT_READERS
    assert "test_release_version.py" in listed
    analyser = swift_pin_static.Analyser(Path(__file__).parent)
    name = "test_the_real_phone_project_declares_one_marketing_version"
    assert analyser.reads(Path(__file__).parent / "test_release_version.py",
                          name) is True
