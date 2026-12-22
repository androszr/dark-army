import XCTest
@testable import BobPanel

final class AwayLinkBannerTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!

    private func devices(_ json: String) throws -> Devices {
        try JSONDecoder().decode(Devices.self, from: Data(json.utf8))
    }

    func testAnOlderDaemonDrawsNothing() throws {
        XCTAssertNil(try devices(#"{"available": true}"#).awayOutage)
    }

    func testAPublishedOutageDecodesWhole() throws {
        let outage = try devices(
            #"{"away_outage": {"reason": "no_answer", "line": "Down.", "since": 100}}"#
        ).awayOutage
        XCTAssertEqual(outage?.reason, "no_answer")
        XCTAssertEqual(outage?.line, "Down.")
        XCTAssertEqual(outage?.since, 100)
    }

    func testAPartialOrBrokenSectionNeverBlanksTheDevices() throws {
        let partial = try devices(#"{"port": 7, "away_outage": {"line": "Down."}}"#)
        XCTAssertEqual(partial.port, 7)
        XCTAssertEqual(partial.awayOutage?.line, "Down.")
        XCTAssertEqual(partial.awayOutage?.since, 0)
        XCTAssertNil(try devices(#"{"port": 7, "away_outage": {}}"#).awayOutage)
        XCTAssertEqual(try devices(#"{"port": 7, "away_outage": 3}"#).port, 7)
    }

    func testTheSinceLineNamesTheMomentAndTheAge() {
        XCTAssertEqual(AwayLinkBanner.sinceLine(
            since: 50_400, now: 50_400 + 420, timeZone: utc), "Since 14:00 · 7m")
        XCTAssertEqual(AwayLinkBanner.sinceLine(
            since: 50_400, now: 50_400 + 72_000, timeZone: utc), "Since 14:00 · 20h")
        XCTAssertEqual(AwayLinkBanner.sinceLine(
            since: 50_400, now: 50_400 + 90_000, timeZone: utc), "Since 1 Jan 14:00 · 25h")
        XCTAssertEqual(AwayLinkBanner.sinceLine(since: 0, now: 10, timeZone: utc), "")
    }

    func testTheButtonOpensTheRelayAddressRow() {
        XCTAssertEqual(AwayLinkBanner.button, "Relay address…")
        XCTAssertEqual(AwayLinkBanner.settingsRow, "custom:relayAddress")
    }

    func testTheSettingsRowNamesABadAddress() throws {
        var device = PairedDevice(id: "phone", name: "Kitchen")
        device.relay = true
        let health = try JSONDecoder().decode(
            RelayHealth.self, from: Data(#"{"state": "bad-address"}"#.utf8))
        XCTAssertEqual(
            SettingsMenuModel.awayHealthLine(device, health: health),
            "away link off: the saved relay address cannot work — fix it under Relay address…")
    }
}
