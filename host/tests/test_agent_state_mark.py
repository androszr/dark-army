# host/tests/test_agent_state_mark.py
"""One agent-state mark, the same shape and colour wherever an agent appears.

`AgentStateMark` (the glyph and word per live bucket) and `StateMarkView` (the
one place a state colour is chosen) are copied byte-equal into the phone, the
rule is run under `swiftc` (`test_comm_rules.py`'s idiom), and the surfaces
that draw it are pinned by source: each draws the mark, none chooses a state
colour itself, and the signals that only repeated it are gone while the ones
that say something else stay.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests import swift_build
from tests.xcode_project import member_problems

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"

MAC_SURFACES = ("ProcessTable", "ProjectTabs", "TerminalsPane", "TerminalTabView",
                "FleetMapView", "AgentDetailPane", "BoardCardView", "BoardCardSheet",
                "FleetTileView")
# Needs you draws faces whose ring says the state since the redesign's step 3.
PHONE_SURFACES = ("ProcessTable", "AgentDetailView")


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _surfaces() -> list[Path]:
    return ([MAC / f"{name}.swift" for name in MAC_SURFACES]
            + [PHONE / f"{name}.swift" for name in PHONE_SURFACES])


# --- the byte-pinned pairs -------------------------------------------------------


@pytest.mark.parametrize("name", ["AgentStateMark", "StateMarkView", "TerminalTabs"])
def test_the_two_copies_are_byte_equal(name):
    assert (MAC / f"{name}.swift").read_bytes() == (PHONE / f"{name}.swift").read_bytes(), (
        f"ios/BobPhone/{name}.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side.")


def test_the_phone_project_compiles_the_rule_the_view_and_their_test():
    assert member_problems({
        "BobPhone/AgentStateMark.swift": frozenset({"BobPhone"}),
        "BobPhone/StateMarkView.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/AgentStateMarkTests.swift": frozenset({"BobPhoneTests"}),
    }) == []
    project = _text(ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj")
    assert project.count("AgentStateMark.swift in Sources") >= 2
    assert project.count("StateMarkView.swift in Sources") >= 2


def test_the_rule_imports_foundation_and_never_swiftui():
    rule = _text(MAC / "AgentStateMark.swift")
    assert "import Foundation" in rule
    assert "SwiftUI" not in rule
    # the one table of glyphs
    assert "◦" not in _text(MAC / "TerminalTabs.swift")


def test_the_terminal_tabs_forward_and_hold_no_literal_of_their_own():
    tabs = _text(MAC / "TerminalTabs.swift")
    for literal in ('"!"', '"▸"', '"◦"', '"needs you"', '"working"', '"idle"',
                    '"✗"', '"failed"', '"failure"'):
        assert literal not in tabs, literal
    assert "var glyph: String { mark.glyph }" in tabs
    assert "var word: String { mark.word }" in tabs


def test_the_state_view_names_only_what_both_clients_have():
    view = _text(MAC / "StateMarkView.swift")
    assert ".accessibilityHidden(true)" in view
    for banned in ("AppKit", "UIKit", "NSColor", "UIColor", "Theme.alarm", "Theme.amber"):
        assert banned not in view, banned


# --- the rule, run under swiftc --------------------------------------------------

HARNESS = r'''
import Foundation
let buckets = ["waiting", "running", "sleeping", "finished", "abandoned", "", "nonsense"]
var out: [[String]] = []
for bucket in buckets {
    if let mark = AgentStateMark(bucket: bucket) {
        out.append([bucket, mark.glyph, mark.word])
    } else {
        out.append([bucket, "nil", "nil"])
    }
}
out.append(["labelled", AgentStateMark.waiting.labelled("NEEDS YOU"), ""])
for bucket in ["waiting", "running", "sleeping", "finished"] {
    for reason in ["failure", "question", "turn", ""] {
        let key = bucket + "/" + reason
        if let mark = AgentStateMark(bucket: bucket, waitingReason: reason) {
            out.append([key, mark.glyph, mark.word])
        } else {
            out.append([key, "nil", "nil"])
        }
    }
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
'''


@pytest.fixture(scope="module")
def table(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("state-mark-probe")
    source = tmp / "MarkProbe.swift"
    source.write_text(_text(MAC / "AgentStateMark.swift") + "\n" + HARNESS)
    executable = tmp / "MarkProbe"
    swift_build.build([], name=executable.name, harness=source.read_text(encoding="utf-8"),
                      harness_name=source.name, timeout=180, missing="skip",
                      into=executable.parent)
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=30)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def test_the_rule_maps_the_three_live_buckets_and_nothing_else(table):
    rows = {row[0]: row[1:] for row in table}
    assert rows["waiting"] == ["!", "needs you"]
    assert rows["running"] == ["▸", "working"]
    assert rows["sleeping"] == ["◦", "idle"]
    for other in ("finished", "abandoned", "", "nonsense"):
        assert rows[other] == ["nil", "nil"], other
    glyphs = {rows[b][0] for b in ("waiting", "running", "sleeping")}
    assert len(glyphs) == 3
    assert rows["labelled"][0] == "! NEEDS YOU"


def test_only_a_waiting_failure_wears_the_failed_mark(table):
    rows = {row[0]: row[1:] for row in table}
    assert rows["waiting/failure"] == ["✗", "failed"]
    for reason in ("question", "turn", ""):
        assert rows[f"waiting/{reason}"] == ["!", "needs you"], reason
    assert rows["running/failure"] == ["▸", "working"]
    assert rows["sleeping/failure"] == ["◦", "idle"]
    assert rows["finished/failure"] == ["nil", "nil"]
    glyphs = {rows[k][0] for k in ("waiting/failure", "waiting/turn",
                                   "running/", "sleeping/")}
    assert len(glyphs) == 4


# --- every listed surface draws the mark, none picks a colour -------------------


def test_every_surface_draws_the_mark():
    for path in _surfaces():
        text = _text(path)
        assert "StateMarkView(" in text or ".labelled(" in text or "StateMarkView.colour" in text, path


def test_the_drawing_surfaces_name_the_view_or_the_labelled_words():
    for path in _surfaces():
        if path.name == "BoardCardView.swift":
            assert ".labelled(" in _text(path), path
        else:
            assert "StateMarkView(" in _text(path), path


def test_one_colour_function_chooses_a_state_colour():
    view = _text(MAC / "StateMarkView.swift")
    assert view.count("static func colour(_ mark: AgentStateMark) -> Color") == 1
    for path in _surfaces():
        text = _text(path)
        for chooser in ('bucket == "waiting" ? Theme.needsYou',
                        'bucket == "waiting" ? Color.red',
                        'category == .waiting ? Theme.needsYou',
                        'category == .waiting ? Theme.alarm',
                        'category == .waiting ? Color.red'):
            assert chooser not in text, (path.name, chooser)
    terminals = _text(MAC / "TerminalsPane.swift")
    assert "StateMarkView.colour(state.mark)" in terminals
    # The tabs themselves draw the mark, which chooses its own colour.
    assert "StateMarkView(mark: item.mark" in _text(MAC / "TerminalTabView.swift")


def test_the_card_line_decorates_at_the_text_only_so_the_words_stay_pinned():
    card = _text(MAC / "BoardCardView.swift")
    assert "AgentStateMark.waiting.labelled(word)" in card
    assert "AgentStateMark.working.labelled(word)" in card
    assert "ForEach(lineMarks, id: \\.text)" in card
    spoken = card[card.index("lineSpoken"):]
    assert "labelled" not in spoken.split("\n    }\n")[0]


# --- what went, and what deliberately stayed ---------------------------------


def test_removal_of_the_signals_that_only_repeated_the_mark():
    table = _text(MAC / "ProcessTable.swift")
    assert "attention && category != .waiting" in table
    assert "attention || category == .waiting" not in table
    phone = _text(PHONE / "ProcessTable.swift")
    assert "Rectangle().fill(Color.red).frame(width: 2)" not in phone
    assert "Rectangle().fill(Theme.needsYou).frame(width: 2)" not in phone
    assert "Circle()" not in _text(MAC / "ProjectTabs.swift")
    assert "Circle().fill(Color.red)" not in _text(MAC / "TerminalsPane.swift")
    assert "Circle().fill(Theme.needsYou)" not in _text(MAC / "TerminalsPane.swift")
    assert "Theme.amber.opacity(0.55)" not in _text(MAC / "FleetMapView.swift")


def test_keeps_the_list_accents_and_the_hidden_mark():
    assert ".accessibilityHidden(true)" in _text(MAC / "StateMarkView.swift")


def test_keeps_the_edge_on_a_working_row_that_holds_an_ask():
    table = _text(MAC / "ProcessTable.swift")
    assert "Rectangle().fill(Theme.needsYou).frame(width: 2)" in table


def test_the_mark_slot_is_reserved_in_the_header_and_every_row():
    table = _text(MAC / "ProcessTable.swift")
    assert "Color.clear.frame(width: ProcessRow.markSlot, height: 14)" in table
    assert ".frame(width: Self.markSlot)" in table
    phone = _text(PHONE / "ProcessTable.swift")
    assert "Color.clear.frame(width: PhoneProcessRow.markSlot, height: 12)" in phone
    assert "Text(stateLabel)" in phone


def test_the_docs_name_the_rule():
    for rel in ("docs/panel-window-contract.md", "docs/context-panel.md",
                "docs/phone-contract.md", "CLAUDE.md"):
        assert "AgentStateMark" in _text(ROOT / rel), rel
