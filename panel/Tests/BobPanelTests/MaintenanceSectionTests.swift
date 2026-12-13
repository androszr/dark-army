import XCTest
@testable import BobPanel

/// The `maintenance` section decodes tolerantly (docs/maintenance-runs.md):
/// absent is `available == false`, one ragged chore drops that chore and
/// never the frame, and an unknown key changes nothing.
final class MaintenanceSectionTests: XCTestCase {
    func testAbsentSectionDecodesUnavailable() throws {
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data("{}".utf8))
        XCTAssertFalse(snap.maintenance.available)
        XCTAssertTrue(snap.maintenance.chores.isEmpty)
        XCTAssertTrue(snap.carried.contains(.maintenance))
    }

    func testPresentSectionIsNotCarried() throws {
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data(#"""
        {"maintenance": {"available": true, "enabled": true, "hour": 2,
         "window_hours": 4, "chores": [
           {"id": "docs", "title": "Docs check", "enabled": true,
            "line": "Has not run yet. Ready"}]}}
        """#.utf8))
        XCTAssertFalse(snap.carried.contains(.maintenance))
        XCTAssertTrue(snap.maintenance.available)
        XCTAssertTrue(snap.maintenance.enabled)
        XCTAssertEqual(snap.maintenance.hour, 2)
        XCTAssertEqual(snap.maintenance.chore(id: "docs")?.line,
                       "Has not run yet. Ready")
    }

    func testRaggedChoreIsDroppedNotTheFrame() throws {
        let section = try JSONDecoder().decode(MaintenanceSection.self, from: Data(#"""
        {"available": true, "chores": [
          {"title": "no id at all"},
          {"id": 7, "line": 3},
          {"id": "sweep", "title": "Leftover folders", "enabled": "yes"},
          "not even an object"]}
        """#.utf8))
        XCTAssertEqual(section.chores.map(\.id), ["sweep"])
        XCTAssertEqual(section.chore(id: "sweep")?.enabled, false)
        XCTAssertEqual(section.chore(id: "sweep")?.line, "")
    }

    func testUnknownKeysAreIgnoredAndDefaultsHold() throws {
        let section = try JSONDecoder().decode(MaintenanceSection.self, from: Data(#"""
        {"available": true, "somethingNew": [1, 2], "chores": []}
        """#.utf8))
        XCTAssertTrue(section.available)
        XCTAssertFalse(section.enabled)
        XCTAssertEqual(section.hour, 3)
        XCTAssertEqual(section.windowHours, 4)
    }
}
