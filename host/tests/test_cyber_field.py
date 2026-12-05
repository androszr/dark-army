# host/tests/test_cyber_field.py
"""The cyber composer (5 Dec 2026, plans/2026-12-05-comm-cyber-composer.md).

`CyberField.swift` is one Foundation-only file, byte-equal on the Mac and the
phone, run here under `swiftc`. The field draws the hosted terminal's cyber
cursor and decrypting letters; a send plays the terminal's Enter episode over
the whole dock; the chats no longer draw a "thinking" row under the replies.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PANEL = REPO / "panel" / "Sources" / "BobPanel"
PHONE = REPO / "ios" / "BobPhone"
PROJECT = REPO / "ios" / "BobPhone.xcodeproj" / "project.pbxproj"


def test_the_mac_and_the_phone_share_one_file():
    panel = (PANEL / "CyberField.swift").read_text()
    phone = (PHONE / "CyberField.swift").read_text()
    assert panel == phone, (
        "ios/BobPhone/CyberField.swift has drifted from the panel's copy — "
        "mirror the edit onto the other side; never re-baseline one side.")
    assert "import Foundation" in panel
    assert "SwiftUI" not in panel.split("enum CyberField")[1]
    assert "import AppKit" not in panel and "import UIKit" not in panel


def test_the_phone_project_compiles_the_new_files():
    project = PROJECT.read_text()
    for name in ("CyberField.swift", "CyberComposer.swift"):
        assert f"/* {name} in Sources */ = {{isa = PBXBuildFile;" in project
        assert f"/* {name} in Sources */,\n" in project


def test_both_comm_composers_are_the_cyber_field():
    comm = (PHONE / "CommView.swift").read_text()
    assert "CyberTextField(text: $draft" in comm
    assert "CyberDockRain(sentAt: sentAt" in comm
    assert "CyberEdgeSweep(sentAt: sentAt)" in comm
    mac = (PANEL / "MissionChatPane.swift").read_text()
    assert "CyberTextFieldMac(text: $draft" in mac
    assert "CyberDockRainMac(sentAt: sentAt" in mac
    assert "CyberEdgeSweepMac(sentAt: sentAt)" in mac
    # The pinned composer under an agent's chat on the phone, and only it.
    box = (PHONE / "AnswerBox.swift").read_text()
    assert "if part == .composer {\n            CyberTextField(" in box


def test_a_send_stamps_the_episode_and_clears_it_after():
    for path in (PHONE / "CommView.swift", PANEL / "MissionChatPane.swift"):
        text = path.read_text()
        assert "sentAt = stamp" in text
        assert "CyberField.enterTime + 0.1" in text
        assert "if sentAt == stamp { sentAt = nil }" in text


def test_the_thinking_row_under_the_replies_is_gone():
    for path in (PHONE / "CommChatView.swift", PANEL / "MissionChatPane.swift"):
        text = path.read_text()
        assert "if running { thinking }" not in text
        assert "private var thinking: some View" not in text


def test_the_overlays_take_no_touch_and_respect_reduce_motion():
    phone = (PHONE / "CyberComposer.swift").read_text()
    mac = (PANEL / "CyberComposer.swift").read_text()
    assert phone.count(".allowsHitTesting(false)") == 2
    assert mac.count(".allowsHitTesting(false)") == 2
    assert "layer2.isUserInteractionEnabled = false" in phone
    assert "override func hitTest(_ point: NSPoint) -> NSView? { nil }" in mac
    assert phone.count("if let sentAt, !reduceMotion") == 2
    assert mac.count("if let sentAt, !reduceMotion") == 2
    assert "UIAccessibility.isReduceMotionEnabled" in phone
    assert "accessibilityDisplayShouldReduceMotion" in mac


def test_the_layer_ticks_only_while_there_is_something_to_draw():
    phone = (PHONE / "CyberComposer.swift").read_text()
    mac = (PANEL / "CyberComposer.swift").read_text()
    wanted = ("caret && !reduced || !decodes.isEmpty || scatterStart != nil")
    assert wanted in phone and wanted in mac


SWIFT_HARNESS = r'''
let d = CyberField.decodes(old: "", new: "ab c", held: [], now: 1)
precondition(d.map { $0.index } == [0, 1, 3])
precondition(CyberField.rain(elapsed: 0.5, cols: 30, rows: 3).allSatisfy { $0.row < 3 && $0.col < 30 })
precondition(CyberField.rain(elapsed: 2, cols: 30, rows: 3).isEmpty)
precondition(CyberField.sweep(elapsed: 0.5, width: 200, cell: 8) != nil)
precondition(CyberField.mask(seed: 7).nonzeroBitCount >= 4)
print("ok")
'''


@pytest.mark.skipif(shutil.which("swiftc") is None, reason="needs swiftc")
def test_the_rules_run(tmp_path):
    main = tmp_path / "main.swift"
    main.write_text(SWIFT_HARNESS)
    out = tmp_path / "cyber"
    subprocess.run(["swiftc", "-O", str(PANEL / "CyberField.swift"), str(main), "-o", str(out)],
                   check=True, capture_output=True, timeout=300)
    assert subprocess.run([str(out)], capture_output=True, text=True,
                          check=True).stdout.strip() == "ok"
