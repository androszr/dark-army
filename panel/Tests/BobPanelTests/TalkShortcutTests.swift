import AppKit
import XCTest
@testable import BobPanel

final class TalkShortcutTests: XCTestCase {
    private let control = NSEvent.ModifierFlags.control.rawValue
    private let option = NSEvent.ModifierFlags.option.rawValue
    private let shift = NSEvent.ModifierFlags.shift.rawValue
    private let command = NSEvent.ModifierFlags.command.rawValue

    func testCarbonModifiersForEachFlag() {
        XCTAssertEqual(TalkShortcut.carbonModifiers(command), 256)
        XCTAssertEqual(TalkShortcut.carbonModifiers(shift), 512)
        XCTAssertEqual(TalkShortcut.carbonModifiers(option), 2048)
        XCTAssertEqual(TalkShortcut.carbonModifiers(control), 4096)
    }

    func testCarbonModifiersCombine() {
        XCTAssertEqual(TalkShortcut.carbonModifiers(control | option), 4096 | 2048)
        XCTAssertEqual(TalkShortcut.carbonModifiers(0), 0)
        XCTAssertEqual(TalkShortcut.carbonModifiers(control | option | shift | command),
                       4096 | 2048 | 512 | 256)
    }

    func testStandardComboIsControlOptionSpace() {
        XCTAssertEqual(TalkShortcut.Combo.standard.keyCode, 49)
        XCTAssertEqual(TalkShortcut.Combo.standard.modifiers, control | option)
    }

    func testAcceptsARealKeyWithAModifier() {
        XCTAssertTrue(TalkShortcut.accepts(keyCode: 49, modifiers: control | option))
        XCTAssertTrue(TalkShortcut.accepts(keyCode: 0, modifiers: command))
    }

    func testAcceptsRefusesAModifierOnlyCombo() {
        for code in [54, 55, 56, 57, 58, 59, 60, 61, 62, 63] {
            XCTAssertFalse(TalkShortcut.accepts(keyCode: code, modifiers: control | option), "\(code)")
        }
    }

    func testAcceptsRefusesABareKey() {
        XCTAssertFalse(TalkShortcut.accepts(keyCode: 49, modifiers: 0))
        XCTAssertFalse(TalkShortcut.accepts(keyCode: 128, modifiers: control))
    }

    func testClashIsTrueForTheInputSourceBinding() {
        let table: [String: Any] = [
            "61": ["enabled": true, "value": ["parameters": [32, 49, 786_432]]],
        ]
        XCTAssertTrue(TalkShortcut.clash(symbolic: table, combo: .standard))
    }

    func testClashIsFalseWhenDisabled() {
        let table: [String: Any] = [
            "61": ["enabled": false, "value": ["parameters": [32, 49, 786_432]]],
        ]
        XCTAssertFalse(TalkShortcut.clash(symbolic: table, combo: .standard))
    }

    func testClashIsFalseForAnEmptyTable() {
        XCTAssertFalse(TalkShortcut.clash(symbolic: [:], combo: .standard))
    }

    func testClashIsFalseForADifferentKey() {
        let table: [String: Any] = [
            "60": ["enabled": true, "value": ["parameters": [65535, 49, 262_144]]],
        ]
        XCTAssertFalse(TalkShortcut.clash(symbolic: table, combo: .standard))
        let other = TalkShortcut.Combo(keyCode: 40, modifiers: control | option, label: "⌃⌥K")
        let same: [String: Any] = [
            "61": ["enabled": true, "value": ["parameters": [32, 49, 786_432]]],
        ]
        XCTAssertFalse(TalkShortcut.clash(symbolic: same, combo: other))
    }

    func testLabelsNameNonLetterKeysAndNeverTruncate() {
        let all = NSEvent.ModifierFlags([.control, .option, .shift, .command]).rawValue
        XCTAssertEqual(TalkShortcut.label(keyCode: 49, modifiers: control | option, chars: " "), "⌃⌥Space")
        XCTAssertEqual(TalkShortcut.label(keyCode: 49, modifiers: all, chars: " "), "⌃⌥⇧⌘Space")
        XCTAssertEqual(TalkShortcut.label(keyCode: 36, modifiers: command, chars: "\r"), "⌘↩")
        XCTAssertEqual(TalkShortcut.label(keyCode: 123, modifiers: control, chars: ""), "⌃←")
        XCTAssertEqual(TalkShortcut.label(keyCode: 111, modifiers: option, chars: ""), "⌥F12")
        XCTAssertEqual(TalkShortcut.label(keyCode: 40, modifiers: control, chars: "k"), "⌃K")
        XCTAssertEqual(TalkShortcut.label(keyCode: 10, modifiers: control, chars: ""), "⌃key10")
        for code in TalkShortcut.keyNames.keys {
            XCTAssertLessThanOrEqual(TalkShortcut.label(keyCode: code, modifiers: all, chars: "").count,
                                     TalkShortcut.maxLabel)
        }
    }

    func testComboDecodesTolerantly() {
        let combo = TalkShortcut.Combo(raw: ["key_code": 40, "modifiers": 786_432, "label": "⌃⌥K"])
        XCTAssertEqual(combo?.keyCode, 40)
        XCTAssertNil(TalkShortcut.Combo(raw: ["key_code": 40]))
        XCTAssertNil(TalkShortcut.Combo(raw: "nonsense"))
    }

    func testSettingsDecodeTalkKeysAndKeepTheBaseWhenAbsent() {
        let on = DaemonClient.Settings(["talk_enabled": true,
                                        "talk_shortcut": ["key_code": 40, "modifiers": 786_432, "label": "⌃⌥K"]],
                                       base: DaemonClient.Settings())
        XCTAssertTrue(on.talkEnabled)
        XCTAssertEqual(on.talkShortcut.keyCode, 40)
        let kept = DaemonClient.Settings(["talk_shortcut": "garbage"], base: on)
        XCTAssertTrue(kept.talkEnabled)
        XCTAssertEqual(kept.talkShortcut.keyCode, 40)
        XCTAssertFalse(DaemonClient.Settings().talkEnabled)
        XCTAssertEqual(DaemonClient.Settings().talkShortcut, .standard)
    }

    func testTheGroupDrawsTheSwitchTheKeyAndTheRefusals() {
        var settings = DaemonClient.Settings()
        settings.talkEnabled = true
        let rows = SettingsMenuModel.talkRows(settings, recordingTalkShortcut: false,
                                              consent: .denied, clash: true,
                                              registrationRefusal: "Another app already uses ⌃⌥Space.")
        let ids = rows.map(\.id)
        XCTAssertEqual(ids.first, "toggle:set_talk_enabled")
        XCTAssertTrue(ids.contains("custom:recordTalkShortcut"))
        XCTAssertTrue(ids.contains("info:talk-clash"))
        XCTAssertTrue(ids.contains("info:talk-registration"))
        XCTAssertTrue(ids.contains("custom:openPrivacySettings"))
        let quiet = SettingsMenuModel.talkRows(settings, recordingTalkShortcut: true,
                                               consent: .granted, clash: false)
        XCTAssertEqual(quiet.map(\.id), ["toggle:set_talk_enabled", "toggle:set_talk_to_chief", "toggle:set_speak_replies", "custom:recordTalkShortcut"])
        XCTAssertEqual(quiet[3].title, "Press the new shortcut…")
    }
}
