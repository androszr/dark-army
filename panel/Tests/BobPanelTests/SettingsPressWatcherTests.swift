import XCTest
@testable import BobPanel

/// A Settings row pressed on a Chief Agent hand-off: the first frame replays
/// nothing, a fresh increasing serial presses once, a stale one never.
final class SettingsPressWatcherTests: XCTestCase {
    func testTheFirstFrameRecordsAndPressesNothing() {
        var rule = SettingsPressWatcherRule()
        let old = SettingPressRequest(rowId: "toggle:set_board_compact", wanted: "on",
                                      serial: 5, at: 100)
        XCTAssertNil(rule.rowToPress(old, now: 101))
        XCTAssertNil(rule.rowToPress(old, now: 101))
    }

    func testAFreshPressActsOnceAndAStaleOneNever() {
        var rule = SettingsPressWatcherRule()
        _ = rule.rowToPress(SettingPressRequest(serial: 1, at: 0), now: 0)
        let press = SettingPressRequest(rowId: "custom:killSwitch", serial: 2, at: 100)
        XCTAssertEqual(rule.rowToPress(press, now: 105)?.rowId, "custom:killSwitch")
        XCTAssertNil(rule.rowToPress(press, now: 106))
        let stale = SettingPressRequest(rowId: "send:x", serial: 3, at: 100)
        XCTAssertNil(rule.rowToPress(stale, now: 100 + SettingsOpenWatcherRule.freshSeconds + 1))
    }

    func testAnOlderDaemonDecodesToNothing() throws {
        let section = try JSONDecoder().decode(
            SettingAsksSection.self, from: Data(#"{"available": true}"#.utf8))
        XCTAssertEqual(section.press, SettingPressRequest())
        let full = try JSONDecoder().decode(SettingAsksSection.self, from: Data(
            #"{"available": true, "press": {"row_id": "toggle:a", "wanted": "off", "serial": 9, "at": 1.5}}"#.utf8))
        XCTAssertEqual(full.press, SettingPressRequest(rowId: "toggle:a", wanted: "off",
                                                       serial: 9, at: 1.5))
    }
}
