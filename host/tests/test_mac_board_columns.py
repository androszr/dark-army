"""The Mac board's columns: byte pins with the iPhone, and source rules."""

from __future__ import annotations

from pathlib import Path

from tests.swift_source import block, code, read, squashed

ROOT = Path(__file__).resolve().parents[2]
PANEL = ROOT / "panel" / "Sources" / "BobPanel"
PHONE = ROOT / "ios" / "BobPhone"
NEW = ("BoardColumnsRule.swift", "BoardColumnsView.swift", "BoardStageRule.swift",
       "BoardQueueRules.swift", "BoardQueueRow.swift", "EpicHeading.swift")


def test_the_queue_rules_are_the_iphones_byte_for_byte():
    start = "enum BoardQueueRules {"
    mac, phone = (read(home / "BoardQueueRules.swift") for home in (PANEL, PHONE))
    assert mac[mac.index(start):] == phone[phone.index(start):]


def test_what_waits_first_is_the_iphones_rule():
    needle = "static func order(_ ids: [String], waiting: Set<String>) -> [String]"
    mac = block(read(PANEL / "BoardStageRule.swift"), needle)
    phone = block(read(PHONE / "BoardStage.swift"), needle)
    assert squashed(mac) == squashed(phone)


def test_the_new_files_use_the_new_look_alone():
    for name in NEW:
        assert "Theme." not in code(read(PANEL / name)), name


def test_the_queues_figures_are_the_macs_own():
    """How many may wait comes from the board, never from a number here."""
    row = code(read(PANEL / "BoardQueueRow.swift"))
    assert "figures.queueLimit" in row
    assert "of 20" not in row
