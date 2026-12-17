# host/tests/test_scouting_rules.py
"""The Scouting page's ticking rule, the same on the Mac and the phone.

`ScoutingRules` is copied byte-equal from `enum ScoutingRules {` down into the
phone, the phone file and its test are in the project, and the rule is run
under `swiftc` against a table (`test_agent_state_mark.py`'s idiom).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.xcode_project import member_problems

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel" / "ScoutingRules.swift"
PHONE = ROOT / "ios" / "BobPhone" / "ScoutingRules.swift"
MARK = "\nenum ScoutingRules {"


def _from_the_enum(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text[text.index(MARK):]


def test_the_two_copies_are_byte_equal_from_the_enum_down():
    assert _from_the_enum(MAC) == _from_the_enum(PHONE), (
        "ios/BobPhone/ScoutingRules.swift has drifted from the panel's copy "
        "— mirror the edit onto the other side.")


def test_the_rule_imports_foundation_and_never_a_ui_framework():
    for path in (MAC, PHONE):
        text = path.read_text(encoding="utf-8")
        assert "import Foundation" in text
        for banned in ("SwiftUI", "AppKit", "UIKit"):
            assert banned not in text, (path, banned)


def test_the_phone_project_compiles_the_files_and_the_test():
    assert member_problems({
        "BobPhone/ScoutingRules.swift": frozenset({"BobPhone"}),
        "BobPhone/ScoutingModels.swift": frozenset({"BobPhone"}),
        "BobPhone/ScoutingScreen.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/ScoutingRulesTests.swift": frozenset({"BobPhoneTests"}),
    }) == []


def test_the_tab_walks_with_the_tucked_pages():
    view = (ROOT / "panel/Sources/BobPanel/PanelView.swift").read_text()
    assert 'case scouting = "Scouting"' in view
    assert ("static let tucked: [Tab] = "
            "[.reports, .autopilot, .history, .scouting]") in view


HARNESS = r'''
import Foundation
var out: [String: Any] = [:]
out["max"] = ScoutingRules.maxPlan
out["selectable"] = ["open", "planned", ""].map { ScoutingRules.selectable(state: $0) }
out["toggle_on"] = Array(ScoutingRules.toggled(["a/x"], "b/y")).sorted()
out["toggle_off"] = Array(ScoutingRules.toggled(["a/x", "b/y"], "a/x")).sorted()
out["prune"] = Array(ScoutingRules.pruned(["a/x", "b/y"], open: ["b/y", "c/z"])).sorted()
out["enabled"] = [0, 1, 8, 9].map { ScoutingRules.createEnabled(count: $0) }
out["create"] = [ScoutingRules.createTitle(count: 2, armed: false),
                 ScoutingRules.createTitle(count: 2, armed: true),
                 ScoutingRules.createTitle(count: 1, armed: true)]
out["delete"] = [ScoutingRules.deleteTitle(count: 3, armed: false),
                 ScoutingRules.deleteTitle(count: 3, armed: true),
                 ScoutingRules.deleteTitle(count: 1, armed: true)]
out["priority"] = ["high", "medium", "low", "?"].map { ScoutingRules.priorityWord($0) }
out["kind"] = ["direction", "feature", "polish", "", "later"].map { ScoutingRules.kindWord($0) }
out["joined"] = ScoutingRules.joined(["c", "a"], order: ["a", "b", "c"])
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


@pytest.fixture(scope="module")
def table(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("scouting-rules-probe")
    executable = tmp / "ScoutingProbe"
    swift_build.build([MAC], name=executable.name, harness=HARNESS,
                      harness_name="main.swift", timeout=180, missing="skip",
                      into=executable.parent)
    ran = subprocess.run([str(executable)], capture_output=True, text=True,
                         timeout=30)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def test_the_rule_run_under_swiftc(table):
    assert table["max"] == 8
    assert table["selectable"] == [True, False, False]
    assert table["toggle_on"] == ["a/x", "b/y"]
    assert table["toggle_off"] == ["b/y"]
    assert table["prune"] == ["b/y"]
    assert table["enabled"] == [False, True, True, False]
    assert table["create"] == ["Create plans (2)", "Confirm: plan 2 ideas",
                               "Confirm: plan 1 idea"]
    assert table["delete"] == ["Delete (3)", "Confirm: delete 3 ideas",
                               "Confirm: delete 1 idea"]
    assert table["priority"] == ["HIGH", "MEDIUM", "LOW", "UNRANKED"]
    assert table["joined"] == "a,c"
    assert table["kind"] == ["DIRECTION", "FEATURE", "POLISH", "", ""]


def test_the_daemons_batch_limit_is_the_rules_limit():
    from dark_army_daemon import board
    assert board.MAX_BATCH_CARDS == 8
