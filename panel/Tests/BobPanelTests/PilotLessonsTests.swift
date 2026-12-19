import XCTest
@testable import BobPanel

/// The Pilot lessons page's decode and its few rules (`PilotLessonsModels.swift`).
final class PilotLessonsTests: XCTestCase {

    private func decode<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(json.utf8))
    }

    func testAnEmptyObjectDecodesToTheDefaults() throws {
        let report = try decode(PilotLessonsReport.self, "{}")
        XCTAssertFalse(report.available)
        XCTAssertEqual(report.version, 0)
        XCTAssertEqual(report.text, "")
        XCTAssertEqual(report.limit, 8000)
        XCTAssertEqual(report.keep, 30)
        XCTAssertTrue(report.versions.isEmpty)
    }

    func testAVersionRowMissingItsLabelStillDecodes() throws {
        let report = try decode(PilotLessonsReport.self, """
        {"available": true, "version": 2, "text": "t",
         "versions": [{"version": 2, "chars": 1, "text": "t", "current": true}]}
        """)
        XCTAssertEqual(report.versions.count, 1)
        XCTAssertEqual(report.versions[0].label, "")
        XCTAssertTrue(report.versions[0].current)
    }

    func testReturningToThePageKeepsAnUnsavedEdit() {
        var loaded = PilotLessonsReport()
        loaded.available = true
        loaded.version = 3
        loaded.text = "### 2026-12-18 — a goal"
        XCTAssertTrue(PilotLessonsRules.rereadOnAppear(loaded: nil, draft: ""))
        XCTAssertTrue(PilotLessonsRules.rereadOnAppear(loaded: loaded, draft: loaded.text))
        XCTAssertFalse(PilotLessonsRules.rereadOnAppear(
            loaded: loaded, draft: loaded.text + "\n- half typed"))
    }

    func testAResultDecodesOnARefusalToo() throws {
        let result = try decode(PilotLessonsResult.self, #"{"ok": false, "detail": "no"}"#)
        XCTAssertFalse(result.ok)
        XCTAssertEqual(result.detail, "no")
        XCTAssertEqual(result.version, 0)
    }

    func testCountMatchesPythonsLenOnAnEmoji() {
        // Python: len("👨‍👩‍👧") == 5 (three people and two joiners); a Swift
        // `String.count` says 1.
        let family = "👨‍👩‍👧"
        XCTAssertEqual(PilotLessonsRules.count(family), 5)
        XCTAssertEqual(PilotLessonsRules.count("😀"), 1)
        XCTAssertEqual(PilotLessonsRules.count("abc"), 3)
    }

    func testTheCounterText() {
        XCTAssertEqual(PilotLessonsRules.counter(""), "0 / 8,000")
        XCTAssertEqual(PilotLessonsRules.counter(String(repeating: "x", count: 1234)),
                       "1,234 / 8,000")
    }

    func testOverCapIsStrictlyPastTheLimit() {
        XCTAssertFalse(PilotLessonsRules.overCap(String(repeating: "x", count: 8000)))
        XCTAssertTrue(PilotLessonsRules.overCap(String(repeating: "x", count: 8001)))
        XCTAssertTrue(PilotLessonsRules.overCapLine(String(repeating: "x", count: 8001))
            .contains("8,001"))
    }

    func testCanSave() {
        XCTAssertFalse(PilotLessonsRules.canSave(draft: "a", loaded: "a", busy: false))
        XCTAssertTrue(PilotLessonsRules.canSave(draft: "b", loaded: "a", busy: false))
        XCTAssertFalse(PilotLessonsRules.canSave(draft: "b", loaded: "a", busy: true))
        XCTAssertFalse(PilotLessonsRules.canSave(
            draft: String(repeating: "x", count: 8001), loaded: "a", busy: false))
    }

    func testCanRestore() {
        XCTAssertTrue(PilotLessonsRules.canRestore(dirty: false, busy: false, current: false))
        XCTAssertFalse(PilotLessonsRules.canRestore(dirty: true, busy: false, current: false))
        XCTAssertFalse(PilotLessonsRules.canRestore(dirty: false, busy: true, current: false))
        XCTAssertFalse(PilotLessonsRules.canRestore(dirty: false, busy: false, current: true))
    }
}
