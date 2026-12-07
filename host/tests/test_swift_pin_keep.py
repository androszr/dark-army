# host/tests/test_swift_pin_keep.py
"""The keep registry holds the project's written rules to a test that pins
each one, so a later batch of the Swift-pin programme cannot delete a pin by
accident. The seam is a root path: a fake tree with one kept function removed
reports exactly that node.
"""
from __future__ import annotations

from pathlib import Path

from tests import swift_pin_keep as keep

ROOT = Path(__file__).resolve().parents[2]
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")


def test_every_rule_the_project_names_as_byte_pinned_has_a_pin():
    rules = keep.claude_md_rules(CLAUDE)
    assert len(rules) >= 15, rules
    assert keep.problems(ROOT, rules, swift_text=False) == []


def test_every_pin_names_a_file_that_exists_and_says_the_rule():
    assert keep.INVARIANT_PINS
    assert all(entries for entries in keep.INVARIANT_PINS.values())
    assert keep.problems(ROOT, swift_text=False) == []


def test_a_rule_added_to_the_bullet_without_an_entry_is_reported():
    bullet = CLAUDE.replace("`BoardEpics`,", "`BoardEpics`, `BrandNewRule`,", 1)
    rules = keep.claude_md_rules(bullet)
    assert "BrandNewRule" in rules
    assert keep.problems(ROOT, rules, swift_text=False) == ["BrandNewRule: no INVARIANT_PINS entry"]


def test_the_one_swift_only_pin_is_on_disk_and_names_its_rule():
    rule = "Inbox.oneEntryPerSubject"
    only = {rule: ("ios/BobPhoneTests/PhoneInboxTests.swift",)}
    assert keep.problems(ROOT, [rule], only) == []


def _tree(tmp_path, body):
    tests = tmp_path / "host" / "tests"
    tests.mkdir(parents=True)
    (tests / "test_demo.py").write_text(body, encoding="utf-8")
    return tmp_path


PINS = {"DemoRule": ("host/tests/test_demo.py::test_kept_one",
                     "host/tests/test_demo.py")}


def test_a_fake_tree_with_every_kept_function_is_clean(tmp_path):
    root = _tree(tmp_path, "# DemoRule\ndef test_kept_one():\n    pass\n")
    assert keep.problems(root, ["DemoRule"], PINS) == []


def test_a_fake_tree_with_one_kept_function_removed_reports_exactly_that_node(
        tmp_path):
    root = _tree(tmp_path, "# DemoRule\ndef test_other():\n    pass\n")
    assert keep.problems(root, ["DemoRule"], PINS) == [
        "DemoRule: host/tests/test_demo.py::test_kept_one is gone"]


def test_a_pin_whose_file_is_gone_or_silent_is_reported(tmp_path):
    root = _tree(tmp_path, "def test_kept_one():\n    pass\n")
    assert keep.problems(root, ["DemoRule"], PINS) == [
        "DemoRule: host/tests/test_demo.py::test_kept_one does not name it",
        "DemoRule: host/tests/test_demo.py does not name it",
    ]
    (root / "host" / "tests" / "test_demo.py").unlink()
    assert keep.problems(root, ["DemoRule"], PINS)[0].endswith("does not exist")


def test_a_kept_test_is_told_by_file_node_and_every_parametrised_case():
    index = keep.pin_index()
    assert keep.is_pinned("tests/test_board_rows.py::test_anything", index)
    assert keep.is_pinned("tests/test_ui_counts.py::test_x", index)
    node = ("tests/test_live_activity.py::test_a_card_bound_to_a_stopped_session"
            "_takes_its_entry_the_phones_one_entry_rule")
    assert keep.is_pinned(node, index)
    assert keep.is_pinned(node + "[case]", index)
    assert not keep.is_pinned("tests/test_live_activity.py::test_other", index)
    assert not keep.is_pinned("tests/test_phone_url_guard.py::test_x", index)


def test_the_registry_names_the_rules_the_plan_promised():
    text = (Path(keep.__file__)).read_text(encoding="utf-8")
    for word in ("BoardRowFold", "CardActionWeight", "oneEntryPerSubject",
                 "X-Bob-Token", "product name", "cast roster"):
        assert word in text, word
