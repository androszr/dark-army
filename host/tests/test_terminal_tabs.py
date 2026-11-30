"""The Terminals view's rules are one file on both clients.

`TerminalTabs.swift` (who is listed, the order, the chosen project and tab,
the words) is copied byte-equal into the phone, so the Mac's Terminals view
and the phone's Terminals screen cannot drift apart.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = ROOT / "panel" / "Sources" / "BobPanel" / "TerminalTabs.swift"
PHONE = ROOT / "ios" / "BobPhone" / "TerminalTabs.swift"


def test_the_two_copies_are_byte_equal():
    assert MAC.read_bytes() == PHONE.read_bytes()


def test_the_phone_project_compiles_the_copy_and_the_screen():
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    for name in ("TerminalTabs.swift", "TerminalsView.swift"):
        assert project.count(f"/* {name} in Sources */") == 2, name


def test_the_mission_tabs_file_is_byte_equal_and_compiled_on_the_phone():
    mac = ROOT / "panel" / "Sources" / "BobPanel" / "MissionTabs.swift"
    phone = ROOT / "ios" / "BobPhone" / "MissionTabs.swift"
    assert mac.read_bytes() == phone.read_bytes()
    project = (ROOT / "ios" / "BobPhone.xcodeproj" / "project.pbxproj").read_text()
    assert project.count("/* MissionTabs.swift in Sources */") == 2
