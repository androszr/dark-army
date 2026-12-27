"""Quick decisions: the phone walks Done and planned cards one at a time.

The rules (`ios/BobPhone/QuickDecisions.swift`) read `BoardCard`, so their
table is the XCTest twin `ios/BobPhoneTests/QuickDecisionsTests.swift`; here
the source rules: every verb the screen sends is an action both phone doors
already carry (never a new LAN action), the screen is wired in the Xcode
project and reached from the Needs you tab, and its text is in full at a 44pt
floor.
Contract: `docs/phone-contract.md`, *Quick decisions walks Done and planned
cards one at a time*.
"""
from __future__ import annotations

import re
from pathlib import Path

from dark_army_daemon.api_server import ApiServer
from tests.xcode_project import member_problems

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
RULE = PHONE / "QuickDecisions.swift"
VIEW = PHONE / "QuickDecisionsView.swift"
NEEDS = PHONE / "NeedsYouView.swift"
ACTIONS = PHONE / "Actions.swift"
XCTEST = ROOT / "ios" / "BobPhoneTests" / "QuickDecisionsTests.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"


def _sent_actions() -> set[str]:
    """The `PhoneActions.<name>` the rule sends, resolved to their wire words."""
    names = set(re.findall(r"PhoneActions\.(\w+)", RULE.read_text() + VIEW.read_text()))
    table = dict(re.findall(r'static let (\w+) = "(\w+)"', ACTIONS.read_text()))
    return {table[name] for name in names}


def test_every_verb_is_an_action_both_doors_already_carry():
    sent = _sent_actions()
    assert sent == {"board_review_merge", "board_merge_fix", "board_dispatch",
                    "board_approve_plan"}
    for verb in sent:
        assert verb in ApiServer.LAN_ACTIONS, verb
        assert verb in ApiServer.REMOTE_ACTIONS, verb


def test_the_screen_adds_no_request_of_its_own():
    text = VIEW.read_text()
    # Two existing reads on appear, and one held send for the presses; Skip
    # sends nothing.
    assert "client.fetchCard(" in text and "client.workRecord(" in text
    assert text.count("client.enqueueHeld(") == 1
    assert "client.enqueue(" not in text and "client.post(" not in text
    assert "URLSession" not in text and "X-Bob-Token" not in text


def test_the_rule_reads_the_boards_own_gates():
    rule = RULE.read_text()
    for needle in ("PhoneCardSwipe.primary", "PhoneCardSwipe.canStart",
                   "CardMerge.reviewMergeOffered", "CardMerge.fixOffered",
                   "board.mergeWritable"):
        assert needle in rule, needle
    assert "needsYouIds" in rule


def test_a_press_is_held_with_undo_then_queued():
    view = VIEW.read_text()
    assert "Arm" not in view
    assert "await CardPress.hold(" in view and "client.enqueueHeld(" in view
    assert ".holding(words: CardVerbWords.held(verb)" in view
    assert "CardPress.undo(card: id)" in view
    assert "ReceiptLedger.faceNeededLine" in view


def test_the_entry_is_on_needs_you_and_on_a_quiet_dashboard():
    needs = NEEDS.read_text()
    assert "QuickDecisionsView(client: client)" in needs
    assert "AskRules.decideTitle(" in needs
    assert 'LookVerb(id: "decide"' in needs
    dashboard = NEEDS.with_name("DashboardView.swift").read_text()
    assert "QuickDecisionsView(client: client)" in dashboard
    assert "if waiting == 0 {" in dashboard


def test_text_is_in_full_and_tap_targets_are_44pt():
    for path in (RULE, VIEW):
        text = path.read_text()
        assert ".lineLimit(" not in text, path.name
        assert ".minimumScaleFactor(" not in text, path.name
    view = VIEW.read_text()
    assert '.navigationTitle("Decide")' in view
    for floor in re.findall(r"minHeight:\s*(\d+)", view):
        assert int(floor) >= 44


def test_the_files_are_members_of_the_right_targets():
    # Membership read from the project's records (`tests/xcode_project.py`),
    # not its comment strings.
    assert member_problems({
        "BobPhone/QuickDecisions.swift": frozenset({"BobPhone"}),
        "BobPhone/QuickDecisionsView.swift": frozenset({"BobPhone"}),
        "BobPhone/DecisionWalk.swift": frozenset({"BobPhone"}),
        "BobPhoneTests/QuickDecisionsTests.swift": frozenset({"BobPhoneTests"}),
    }) == []
    assert XCTEST.is_file()


def test_the_contract_names_the_screen():
    text = CONTRACT.read_text()
    assert "## Quick decisions walks Done and planned cards one at a time" in text
