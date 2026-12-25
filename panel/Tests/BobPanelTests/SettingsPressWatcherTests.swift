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

    /// A hand-off never changes whether the Chief Agent may restart Dark Army.
    @MainActor
    func testTheChiefsRebuildSwitchIsNeverPressed() {
        let actions = SettingsActions(client: DaemonClient(), state: SettingsWindowState())
        // The row is on the page, so the refusal is the guard's, not a miss.
        XCTAssertNotNil(SettingsLocator.hit(rowId: "toggle:set_chief_rebuilds",
                                            rows: actions.rows()))
        for wanted in [true, false, nil] as [Bool?] {
            XCTAssertFalse(actions.pressRow(id: "toggle:set_chief_rebuilds", wanted: wanted))
        }
    }

    /// A hand-off never turns fast track on or off.
    @MainActor
    func testTheFastTrackSwitchIsNeverPressed() {
        let actions = SettingsActions(client: DaemonClient(), state: SettingsWindowState())
        XCTAssertNotNil(SettingsLocator.hit(rowId: "toggle:set_fast_track",
                                            rows: actions.rows()))
        for wanted in [true, false, nil] as [Bool?] {
            XCTAssertFalse(actions.pressRow(id: "toggle:set_fast_track", wanted: wanted))
        }
    }
}
