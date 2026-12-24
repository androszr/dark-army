import XCTest
@testable import BobPanel

/// The fleet rail's width and hidden state (UI audit B4): dragged between
/// 360 and 640, kept under two **new** `panel-position.json` keys that
/// default on read, merge-written beside every other key. The temp `root`
/// swap keeps the real `~/.dark-army/panel-position.json` untouched.
final class FleetRailLayoutTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    override func setUpWithError() throws {
        originalRoot = PanelPlacement.root
        tempRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("bob-fleetrail-tests-\(UUID().uuidString)",
                                    isDirectory: true)
        try FileManager.default.createDirectory(at: tempRoot,
                                                withIntermediateDirectories: true)
        PanelPlacement.root = tempRoot
    }

    override func tearDownWithError() throws {
        PanelPlacement.root = originalRoot
        try? FileManager.default.removeItem(at: tempRoot)
    }

    private func writeRaw(_ body: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: body)
        try data.write(to: PanelPlacement.path)
    }

    private func readRaw() throws -> [String: Any] {
        let data = try Data(contentsOf: PanelPlacement.path)
        return try JSONSerialization.jsonObject(with: data) as? [String: Any] ?? [:]
    }

    func testTheBoundsAndTheStandard() {
        XCTAssertEqual(FleetRailLayout.min, 300)
        XCTAssertEqual(FleetRailLayout.max, 560)
        XCTAssertEqual(FleetRailLayout.standard, 340)
        XCTAssertEqual(FleetRailLayout.clamped(100), 300)
        XCTAssertEqual(FleetRailLayout.clamped(900), 560)
        XCTAssertEqual(FleetRailLayout.clamped(480.4), 480)
        // The column is on the right: dragging the divider left widens it.
        XCTAssertEqual(FleetRailLayout.dragged(from: 400, by: -60), 460)
        XCTAssertEqual(FleetRailLayout.dragged(from: 400, by: 400), 300)
    }

    /// A width an older build saved past today's widest reads as the widest.
    func testAnOldWideColumnReadsAsTheWidest() throws {
        try writeRaw(["fleet_rail_width": 600])
        XCTAssertEqual(PanelPlacement.fleetRailWidth(), 560)
    }

    /// An older file — frames and folds, no rail keys — opens on the
    /// standard width with the rail drawn.
    func testAnOlderFileWithoutTheKeysReadsTheDefaults() throws {
        try writeRaw(["frames": ["1": [0, 0, 1200, 800]], "board_row_flips": ["done"]])
        XCTAssertNil(PanelPlacement.fleetRailWidth())
        XCTAssertEqual(FleetRailLayout.stored(), FleetRailLayout.standard)
        XCTAssertFalse(PanelPlacement.fleetRailHidden())
    }

    func testAbsentFileReadsTheDefaults() {
        XCTAssertNil(PanelPlacement.fleetRailWidth())
        XCTAssertFalse(PanelPlacement.fleetRailHidden())
    }

    func testGarbageReadsAsTheDefault() throws {
        for bad: Any in ["wide", true, 120, 9000, ["x"]] {
            try writeRaw(["fleet_rail_width": bad, "fleet_rail_hidden": 1])
            XCTAssertNil(PanelPlacement.fleetRailWidth(), "\(bad)")
            XCTAssertFalse(PanelPlacement.fleetRailHidden(), "a 1 is not a boolean")
        }
    }

    func testSavesMergeAndTheDefaultsRemoveTheirKeys() throws {
        try writeRaw(["board_row_flips": ["done"], "future_key": 7])
        PanelPlacement.saveFleetRailWidth(500)
        PanelPlacement.saveFleetRailHidden(true)
        var body = try readRaw()
        XCTAssertEqual(body["fleet_rail_width"] as? Double, 500)
        XCTAssertEqual(body["fleet_rail_hidden"] as? Bool, true)
        XCTAssertEqual(body["board_row_flips"] as? [String], ["done"])
        XCTAssertEqual(body["future_key"] as? Int, 7)
        XCTAssertEqual(PanelPlacement.fleetRailWidth(), 500)
        XCTAssertTrue(PanelPlacement.fleetRailHidden())

        PanelPlacement.saveFleetRailWidth(FleetRailLayout.standard)
        PanelPlacement.saveFleetRailHidden(false)
        body = try readRaw()
        XCTAssertNil(body["fleet_rail_width"])
        XCTAssertNil(body["fleet_rail_hidden"])
        XCTAssertEqual(body["future_key"] as? Int, 7)
    }
}
