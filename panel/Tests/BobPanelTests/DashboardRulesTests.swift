import XCTest
@testable import BobPanel

final class DashboardRulesTests: XCTestCase {
    func testAnOlderDaemonDrawsNoGauges() {
        XCTAssertEqual(DashboardRules.gauges(vitals: VitalsSection(), power: PowerSection()), [])
    }

    func testGaugesInOrderWithDashesForUnmeasured() {
        let vitals = VitalsSection(available: true, cpuPct: nil, ramPct: 90,
                                   pingMs: 15, online: true)
        let gauges = DashboardRules.gauges(vitals: vitals, power: PowerSection())
        XCTAssertEqual(gauges.map(\.label), ["cpu", "ram", "net"])
        XCTAssertEqual(gauges[0].value, "—")
        XCTAssertNil(gauges[0].fill)
        XCTAssertEqual(gauges[1].value, "90%")
        XCTAssertTrue(gauges[1].hot)
        XCTAssertEqual(gauges[2].value, "15 ms")
        XCTAssertFalse(gauges[2].hot)
    }

    func testOfflineIsSaidAndHot() {
        let vitals = VitalsSection(available: true, cpuPct: 10, ramPct: 10,
                                   pingMs: nil, online: false)
        let net = DashboardRules.gauges(vitals: vitals, power: PowerSection())[2]
        XCTAssertEqual(net.value, "offline")
        XCTAssertTrue(net.hot)
    }

    func testBatteryLowOnlyHotOffPower() throws {
        var power = PowerSection()
        power.available = true
        power.present = true
        power.percent = 10
        power.source = "battery"
        let bat = try XCTUnwrap(DashboardRules.gauges(vitals: VitalsSection(), power: power).first)
        XCTAssertEqual(bat.label, "bat")
        XCTAssertTrue(bat.hot)
        power.source = "ac"
        XCTAssertFalse(DashboardRules.gauges(vitals: VitalsSection(), power: power)[0].hot)
    }

    func testStagesCountAndWarn() {
        let stages = DashboardRules.stages(columns: ["prep", "backlog", "ready", "done"])
        XCTAssertEqual(stages.map(\.count), [1, 2, 0, 1])
        XCTAssertTrue(stages[2].warn, "nothing running while Backlog waits")
        XCTAssertTrue(stages[3].warn, "Done waits on a review")
        XCTAssertFalse(DashboardRules.stages(columns: [])[2].warn)
    }

    func testSpendIsADashWhenUnmeasured() {
        XCTAssertEqual(DashboardRules.spend(FleetFigures()).value, "—")
    }

    func testPulse() {
        XCTAssertEqual(DashboardRules.pulse(connected: false, working: 3), .offline)
        XCTAssertEqual(DashboardRules.pulse(connected: true, working: 3), .live)
        XCTAssertEqual(DashboardRules.pulse(connected: true, working: 0), .quiet)
    }

    func testDashboardWinsTheBar() {
        XCTAssertEqual(BrandBarRules.shown(terminals: true, page: nil, pages: [],
                                           dashboard: true), .dashboard)
        XCTAssertEqual(BrandBarRules.View.dashboard.path, "~/dashboard")
    }
}
