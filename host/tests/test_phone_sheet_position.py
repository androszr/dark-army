"""The agent sheet's "2 of 5" position mark: the source pins.

`ios/BobPhone/AgentSheetSwipe.swift` holds the Foundation-only rules — where
the agent sits in the Needs you order, the words drawn and spoken, and when
the mark yields to the text size. The phone job runs their table
(`AgentSheetSwipeTests.swift`); the pins here hold the sheet's header to them.
"""
from pathlib import Path

from tests.test_detail_tabs import _block

ROOT = Path(__file__).resolve().parents[2]
PHONE = ROOT / "ios" / "BobPhone"
HOST = PHONE / "PhoneSheetHost.swift"
CONTRACT = ROOT / "docs" / "phone-contract.md"
ACCESSIBILITY = ROOT / "host" / "tests" / "test_phone_accessibility.py"


def test_the_header_draws_the_mark_as_a_run_of_the_title():
    text = HOST.read_text()
    for call in ("AgentSheetSwipe.position(", "AgentSheetSwipe.mark(",
                 "AgentSheetSwipe.spokenMark(", "AgentSheetSwipe.showsMark("):
        assert text.count(call) == 1, call
    assert text.count("accessibilitySize: dynamicTypeSize.isAccessibilitySize") == 1
    header = _block(text, "private var header: some View")
    assert header.count("titleText(position)") == 1
    assert header.count(".accessibilityLabel(spokenTitle(position))") == 1
    assert "Text(router.top?.title" not in header
    # UI audit B1: one 44×44 xmark, spoken as Close, top-trailing.
    assert 'Image(systemName: "xmark")' in header
    assert ".frame(width: 44, height: 44)" in header
    assert '.accessibilityLabel("Close")' in header
    assert ".accessibilityHidden" not in header
    assert text.count("DecryptCaption(") == 1
    title = _block(text, "private func titleText(")
    assert title.count("+ Text(") == 1
    assert title.count("Theme.dim") == 1


def test_the_budget_rule_adds_no_clip_and_the_kept_pins_hold():
    text = HOST.read_text()
    assert ".lineLimit(" not in text and ".dynamicTypeSize(" not in text
    assert text.count(".id(router.topState?.id)") == 1
    assert text.count("static let MAX_DEPTH = 3") == 1
    assert "DetailTab" not in text
    assert text.count("AgentSheetSwipe.order([client.decisionItems])") == 1


def test_the_contract_and_the_reflow_list_name_the_header():
    assert CONTRACT.read_text().count(
        "The sheet's header says where you are in Needs you") == 1
    assert '"PhoneSheetHost.swift"' in ACCESSIBILITY.read_text()
