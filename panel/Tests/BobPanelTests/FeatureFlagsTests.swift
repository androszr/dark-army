import XCTest
@testable import BobPanel

/// Feature flags on the panel: the section decodes raggedly (absent keys
/// default, one bad element drops itself), a present non-object section
/// rejects the frame, and `FlagRules.enabled` is the audience filter over the
/// daemon's own `on`. The Python twin is `feature_flags.enabled`; the table is
/// the same (`host/tests/test_feature_flag_rules.py`).
final class FeatureFlagsTests: XCTestCase {

    private func section(_ json: String) throws -> FlagsSection {
        try JSONDecoder().decode(FlagsSection.self, from: Data(json.utf8))
    }

    private func snapshot(_ json: String) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self, from: Data(json.utf8))
    }

    func testAnAbsentSectionIsUnavailableAndDoesNotThrow() throws {
        let snap = try snapshot(#"{"counts": {}}"#)
        XCTAssertFalse(snap.flags.available)
        XCTAssertTrue(snap.flags.flags.isEmpty)
    }

    func testAnAbsentSectionIsCarriedNotBlanked() throws {
        let snap = try snapshot(#"{"counts": {}}"#)
        XCTAssertTrue(snap.carried.contains(.flags))
    }

    func testAnEmptyObjectDecodesWithDefaults() throws {
        let sec = try section("{}")
        XCTAssertFalse(sec.available)
        XCTAssertEqual(sec.maxFlags, 64)
        XCTAssertEqual(sec.ownRoot, "")
    }

    func testOneMalformedFlagElementIsDroppedAndTheRestKept() throws {
        let sec = try section("""
        {"available": true, "projects": [{"root": "/a", "project": "a"}],
         "flags": [{"key": "good", "enabled": true, "on": [0]}, 7,
                   "text", {"key": "also", "on": "oops"}]}
        """)
        XCTAssertTrue(sec.available)
        XCTAssertEqual(sec.flags.map(\.key), ["good", "also"])
        XCTAssertEqual(sec.flags[1].on, [])
        XCTAssertEqual(sec.flags[0].on, [0])
    }

    func testAMalformedProjectElementIsDropped() throws {
        let sec = try section(#"{"projects": [null, {"root": "/a"}, 3]}"#)
        XCTAssertEqual(sec.projects.map(\.root), ["/a"])
    }

    func testAPresentButNonObjectSectionRejectsTheFrame() {
        XCTAssertThrowsError(try snapshot(#"{"flags": [1, 2]}"#))
        XCTAssertThrowsError(try snapshot(#"{"flags": "no"}"#))
    }

    func testAPresentSectionDecodesIntoTheSnapshot() throws {
        let snap = try snapshot(#"""
        {"flags": {"available": true, "revision": 3, "own_root": "/a",
                   "flags": [{"key": "k", "summary": "on · every project",
                              "from_version": "1.2.0", "revision": 2}]}}
        """#)
        XCTAssertTrue(snap.flags.available)
        XCTAssertEqual(snap.flags.revision, 3)
        XCTAssertEqual(snap.flags.flag(key: "k")?.fromVersion, "1.2.0")
        XCTAssertEqual(snap.flags.flag(key: "k")?.summary, "on · every project")
        XCTAssertFalse(snap.carried.contains(.flags))
    }

    func testFlagReportDecodesWithAbsentKeys() throws {
        let report = try JSONDecoder().decode(FlagReport.self, from: Data("""
        {"projects": [{"root": "/a", "flags": [{"key": "k", "on": true}, 5]},
                      {"project": "no-root"}]}
        """.utf8))
        XCTAssertFalse(report.available)
        XCTAssertEqual(report.projects.count, 2)
        XCTAssertEqual(report.projects[0].flags.count, 1)
        XCTAssertEqual(report.projects[0].flags[0].why, "")
        XCTAssertTrue(report.projects[0].flags[0].on)
    }

    // MARK: - FlagRules

    private func table() throws -> FlagsSection {
        try section("""
        {"available": true, "own_root": "/a",
         "projects": [{"root": "/a"}, {"root": "/b"}],
         "flags": [
           {"key": "everyone", "on": [0]},
           {"key": "mac-only", "on": [0, 1], "audiences": ["mac"]},
           {"key": "phone-only", "on": [0], "audiences": ["phone:d1"]},
           {"key": "person", "on": [0], "audiences": ["person:Ana"]},
           {"key": "nowhere", "on": []}]}
        """)
    }

    func testAnUnknownKeyOrRootIsOff() throws {
        let sec = try table()
        XCTAssertFalse(FlagRules.enabled("nope", root: "/a", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("everyone", root: "/zzz", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("nowhere", root: "/a", audience: "mac", in: sec))
    }

    func testAnEmptyAudienceListMeansEveryone() throws {
        let sec = try table()
        XCTAssertTrue(FlagRules.enabled("everyone", root: "/a", audience: "mac", in: sec))
        XCTAssertTrue(FlagRules.enabled("everyone", root: "/a", audience: "phone:d9", in: sec))
        XCTAssertFalse(FlagRules.enabled("everyone", root: "/b", audience: "mac", in: sec))
    }

    func testAnAudienceMustMatch() throws {
        let sec = try table()
        XCTAssertTrue(FlagRules.enabled("mac-only", root: "/b", audience: "mac", in: sec))
        XCTAssertFalse(FlagRules.enabled("mac-only", root: "/a", audience: "phone:d1", in: sec))
        XCTAssertTrue(FlagRules.enabled("phone-only", root: "/a", audience: "phone:d1", in: sec))
        XCTAssertFalse(FlagRules.enabled("phone-only", root: "/a", audience: "mac", in: sec))
    }

    func testAPersonLabelIsNeverTheMac() throws {
        let sec = try table()
        XCTAssertFalse(FlagRules.enabled("person", root: "/a", audience: "mac", in: sec))
        XCTAssertTrue(FlagRules.enabled("person", root: "/a", audience: "person:Ana", in: sec))
    }

    // MARK: - The draft

    func testADraftRoundTripsAFlagsAudiences() throws {
        let sec = try section("""
        {"flags": [{"key": "k", "projects": ["/a"], "revision": 4,
                    "audiences": ["mac", "phone:d1", "person:Ana", "person:Bo"]}]}
        """)
        let draft = FlagDraft(flag: sec.flags[0])
        XCTAssertFalse(draft.everyProject)
        XCTAssertEqual(draft.revision, 4)
        XCTAssertEqual(draft.audienceList,
                       ["mac", "phone:d1", "person:Ana", "person:Bo"])
    }
}
