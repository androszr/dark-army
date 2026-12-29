# host/tests/test_card_merge_rule.py
"""Which review-and-merge controls a Done card offers — the pinned pair.

`plans/2026-10-03-review-and-merge-done-card.md`. `CardMerge` is one rule the
Mac's tile, the Mac's card window and the phone's card screen read, and its
two copies — `panel/Sources/BobPanel/CardMerge.swift` and
`ios/BobPhone/CardMerge.swift` — are byte-equal from `enum CardMerge {` down.
This file pins that, tables the rule by *running* it under `swiftc`, and pins
what the Swift tests cannot see: that all three surfaces draw through it and
re-derive none of it, that `CardActionWeight` is untouched, and that the
phone's controls sit behind the Mac's markers and never in the poll
(`host/tests/test_card_sections.py`'s shape).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.swift_source import (
    block as _block, code as _code, read as _read, squashed as _squashed)
from tests import swift_build
from tests import card_screen

from tests import mac_card_window

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"
RULE = PANEL / "CardMerge.swift"
PHONE_RULE = PHONE / "CardMerge.swift"
TILE = PANEL / "BoardCardView.swift"
SHEET = mac_card_window.VIEW
PHONE_VIEW = PHONE / "CardDetailView.swift"
SWIFT_TESTS = ROOT / "panel" / "Tests" / "BobPanelTests" / "BoardMergeVerbTests.swift"

ENUM = "enum CardMerge {"

#: The table, as the plan states it, run under swiftc: a probe is
#: `offered:column:branch:state:due:offers`, `fix:state:offers`, `review:column:branch:running:due:offers`,
#: `merge:state:armed`, `fixlabel:armed`, `verdict:verdict:running:current`.
TABLE = (
    ("offered:done:card/x::false:true", "true"),
    ("offered:done:card/x:blocked:false:true", "true"),
    ("offered:done:card/x:conflict:false:true", "true"),
    ("offered:done:card/x:checks_failed:false:true", "true"),
    ("offered:done:card/x:folder_dirty:false:true", "true"),
    ("offered:done:card/x:merging:false:true", "false"),
    ("offered:done:card/x:merged:false:true", "false"),
    ("offered:done:card/x::true:true", "false"),
    ("offered:done:card/x::false:false", "false"),
    ("offered:done:::false:true", "false"),
    ("offered:backlog:card/x::false:true", "false"),
    ("offered:in_progress:card/x::false:true", "false"),
    ("fix:conflict:true", "true"),
    ("fix:conflict:false", "false"),
    ("fix:checks_failed:true", "true"),
    ("fix:blocked:true", "false"),
    ("fix:unsaved:true", "true"),
    ("fix:unsaved:false", "false"),
    ("fix:folder_dirty:true", "true"),
    ("fix:folder_dirty:false", "false"),
    ("fix::true", "false"),
    ("review:done:card/x:false:false:true", "true"),
    ("review:done:card/x:false:true:true", "false"),
    ("review:done:card/x:false:false:false", "false"),
    ("review:done:card/x:true:false:true", "false"),
    ("review:done::false:false:true", "false"),
    ("merge::false", "Merge"),
    ("merge::true", "Merge into main?"),
    ("merge:merging:false", "Merging…"),
    ("fixlabel:false", "Fix"),
    ("fixlabel:true", "Fix the merge?"),
    ("verdict:ship:false:true", "Review: SHIP"),
    ("verdict:stop:false:false", "Review: STOP — reviewed at an earlier version"),
    ("verdict::true:true", "Review running…"),
    ("verdict::false:true", "nil"),
)


# --- the rule is pure and spelled the same on both sides ------------------------


def test_the_rule_is_pure_and_names_its_statics():
    src = _read(RULE)
    block = _code(_block(src, ENUM))
    for needle in (
            "static func offered(column: String, branch: String, mergeState: String,",
            "manualDue: Bool, daemonOffers: Bool) -> Bool",
            "static func fixOffered(mergeState: String, daemonOffers: Bool,",
            "fixRunning: Bool = false) -> Bool",
            "static func statusWord(mergeState: String, fixRunning: Bool = false) -> String?",
            "static func branchLine(branch: String, mergeState: String) -> String?",
            "static func reviewOffered(column: String, branch: String,",
            "static func mergeLabel(mergeState: String, armed: Bool) -> String",
            "static func fixLabel(armed: Bool) -> String",
            "static func verdictLine(verdict: String, running: Bool, current: Bool) -> String?"):
        assert needle in block, needle
    # Foundation only: the phone compiles the same block with no panel type.
    assert "import SwiftUI" not in _code(src)
    assert "BoardColumn" not in _code(src)
    assert "ProgressView" not in src


def test_the_phone_copy_is_written_exactly_as_the_panels():
    panel = _read(RULE)
    phone = _read(PHONE_RULE)
    assert panel[panel.index(ENUM):] == phone[phone.index(ENUM):]
    assert _squashed(_block(panel, ENUM)) == _squashed(_block(phone, ENUM))


def test_a_doctored_copy_is_noticed():
    panel = _block(_read(RULE), ENUM)
    doctored = panel.replace('"Merge"', '"Merge now"', 1)
    assert doctored != panel
    assert _squashed(doctored) != _squashed(panel)


# --- the table, by running the rule -----------------------------------------------


@pytest.mark.slow
def test_the_table_by_running_the_rule(tmp_path):
    block = _block(_read(RULE), ENUM)
    harness = (
        "import Foundation\n" + block + "\n"
        "func b(_ s: String) -> Bool { s == \"true\" }\n"
        "for c in CommandLine.arguments.dropFirst() {\n"
        "    let p = c.components(separatedBy: \":\")\n"
        "    switch p[0] {\n"
        "    case \"offered\":\n"
        "        print(CardMerge.offered(column: p[1], branch: p[2], mergeState: p[3], manualDue: b(p[4]), daemonOffers: b(p[5])))\n"
        "    case \"fix\":\n"
        "        print(CardMerge.fixOffered(mergeState: p[1], daemonOffers: b(p[2])))\n"
        "    case \"review\":\n"
        "        print(CardMerge.reviewOffered(column: p[1], branch: p[2], reviewRunning: b(p[3]), manualDue: b(p[4]), daemonOffers: b(p[5])))\n"
        "    case \"merge\":\n"
        "        print(CardMerge.mergeLabel(mergeState: p[1], armed: b(p[2])))\n"
        "    case \"fixlabel\":\n"
        "        print(CardMerge.fixLabel(armed: b(p[1])))\n"
        "    case \"verdict\":\n"
        "        print(CardMerge.verdictLine(verdict: p[1], running: b(p[2]), current: b(p[3])) ?? \"nil\")\n"
        "    default: print(\"?\")\n"
        "    }\n"
        "}\n")
    path = tmp_path / "MergeProbe.swift"
    executable = tmp_path / "MergeProbe"
    path.write_text(harness)
    swift_build.build([], name=executable.name, harness=path.read_text(encoding="utf-8"),
                      harness_name=path.name, timeout=180, missing="skip",
                      into=executable.parent)
    ran = subprocess.run([str(executable), *(probe for probe, _ in TABLE)],
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split("\n")[:-1] == [want for _, want in TABLE]


def test_the_swift_tests_table_it():
    tests = _read(SWIFT_TESTS)
    for needle in ("CardMerge.offered(", "CardMerge.fixOffered(",
                   "CardMerge.reviewOffered(", "CardMerge.mergeLabel(",
                   "CardMerge.fixLabel(", "CardMerge.verdictLine(",
                   "CardChangesReport"):
        assert needle in tests, needle
    assert tests.count("func test") >= 10


# --- all three surfaces draw through the rule and re-derive none of it ------------


def test_all_three_surfaces_read_the_rule():
    """The board and the card window read the offers in one place
    (`CardOffers`), the phone on its own screen."""
    board = PANEL / "BoardCardActions.swift"
    for path in (board, PHONE_VIEW):
        text = _code(card_screen.source() if path == PHONE_VIEW else _read(path))
        assert "CardMerge.offered(" in text, path.name
        assert "CardMerge.fixOffered(" in text, path.name
        assert "CardMerge.reviewOffered(" in text, path.name
    for path in (SHEET, PHONE_VIEW):
        text = _code(card_screen.source() if path == PHONE_VIEW else _read(path))
        assert "CardMerge.verdictLine(" in text, path.name
    # No surface spells the labels or the states itself.
    for path in (TILE, board, SHEET, PHONE_VIEW):
        text = _code(card_screen.source() if path == PHONE_VIEW else _read(path))
        assert '"Merge into main?"' not in text, path.name
        assert '"Fix the merge?"' not in text, path.name
        assert '"Review: ' not in text, path.name


def test_one_file_sends_the_three_verbs_for_the_board_and_the_window():
    board = _code(_read(PANEL / "BoardCardActions.swift"))
    assert "client.boardMerge(id, expectedTip: tip)" in board
    # A merge from the card window is of the changes that were read there.
    assert "readTip: changes?.branchTip" in _read(PANEL / "CardWindowView.swift")
    assert "client.boardMergeFix(id)" in board
    assert "client.boardReviewRun(id)" in board
    # A merge nobody reviewed asks first.
    assert "if verb == .merge && card.reviewVerdict.isEmpty {" in board
    sheet = _code(_read(SHEET))
    for verb in ("client.boardMerge(", "client.boardMergeFix(", "client.boardReviewRun("):
        assert verb not in sheet, verb
    client = _code(_read(PANEL / "BoardClient.swift"))
    for needle in ('"action": "board_merge"', '"action": "board_merge_fix"',
                   '"action": "board_review_run"', '"/api/card-changes?card='):
        assert needle in client, needle


def test_the_action_weight_rule_is_untouched():
    weight = _read(PANEL / "CardActionWeight.swift")
    assert "case merge" not in weight
    # Review & merge (15 Nov 2026) is the Done verb where offered, and Fix
    # (30 Nov 2026) leads it while a merge stands stopped.
    # 13 Dec 2026: `answer` joined the enum (a card waiting on a decision).
    # 16 Dec 2026: so did `delete` (a Prep card whose refinement found nothing to plan).
    assert "enum Verb: String { case refine, start, startHere, done, reviewMerge, fix, answer, delete, mergeNext }" in weight


def test_the_phone_holds_merge_and_fix_and_sends_through_the_queue():
    view = _code(card_screen.source())
    held = view.split("private func holdVerb(", 1)[1].split("\n    }\n", 1)[0]
    assert "action = PhoneActions.boardMerge\n" in held
    assert "action = PhoneActions.boardMergeFix" in held
    assert "client.enqueueHeld(action: action, fields: fields, scope: id)" in held
    # Run review is sent at once: it is neither held nor asked about.
    rule = _read(PHONE / "CardBarRule.swift")
    assert "case .reviewRun, .takeOut, .moveUp, .moveDown: return .now" in rule
    assert "send(PhoneActions.boardReviewRun," in view
    # Behind the Mac's markers.
    assert "board.mergeWritable" in view and "board.reviewRunWritable" in view
    assert "board.cardChangesSupported" in view
    # The branch tip is echoed when the page was read.
    assert 'PhoneCardAck.mergeFields(live, tip: changes?.branchTip ?? "")' in held


def test_the_changes_page_is_fetched_on_open_and_never_on_the_poll():
    view = _code(_read(PHONE_VIEW))
    assert view.count("client.fetchCardChanges(") == 1
    assert "client.fetchCardChangeDiff(" in view
    key = _block(view, "private var changesFetchKey: String {")
    assert "tab == .work" in key and '"closed"' in key
    client = _read(PHONE / "Client.swift")
    assert "func fetchCardChanges(" in client
    assert 'kind: "card_changes"' in client
    # Never from the poll, the background check-in or the widget.
    for name in ("BobPhoneApp.swift", "BackgroundRefresh.swift"):
        assert "fetchCardChanges" not in _read(PHONE / name), name
    widget = ROOT / "ios" / "BobPhoneWidget"
    for path in widget.rglob("*.swift"):
        assert "fetchCardChanges" not in path.read_text(), path.name
    poll = _block(client, "func poll(")
    assert "CardChanges" not in poll
