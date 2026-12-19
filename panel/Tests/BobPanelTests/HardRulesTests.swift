import XCTest
@testable import BobPanel

/// The hard rules the daemon reports (`docs/goal-readiness.md`, *Hard rules:
/// enforced or only asked for*): tolerant decoding, the Settings project row,
/// the maintenance rows and the window's grouping. Every sentence is the
/// daemon's; nothing here counts a rule.
final class HardRulesTests: XCTestCase {
    private let line = "3 rules are only asked for · 12 enforced · 40 left to judgement"

    private func enrollment(own: Bool = true, rules: String? = nil) throws -> Enrollment {
        let rulesJSON = rules ?? """
        {"total": 55, "enforced": 12, "judgment": 40, "prose_only": 3,
         "truncated": false, "line": "\(line)"}
        """
        let json = """
        {"available": true,
         "enrolled": [{"root": "/a/one", "label": "one"}, {"root": "/a/two", "label": "two"}],
         "checklist": {"available": true, "roots": [
           {"root": "/a/one", "own_checkout": \(own)}]},
         "readiness": {"available": true, "roots": [
           {"root": "/a/one", "score": 5, "total": 7, "warn": false,
            "line": "READY 5 of 7", "items": [], "rules": \(rulesJSON)}]}}
        """
        return try JSONDecoder().decode(Enrollment.self, from: Data(json.utf8))
    }

    // MARK: - Decoding

    func testReadinessDecodesWithRules() throws {
        let hit = try XCTUnwrap(try enrollment().readiness?.summary(for: "/a/one"))
        XCTAssertEqual(hit.rules?.proseOnly, 3)
        XCTAssertEqual(hit.rules?.line, line)
        XCTAssertEqual(hit.line, "READY 5 of 7")
    }

    func testReadinessDecodesWithoutRulesOrWithAnOddOne() throws {
        for json in [#"{"root": "/a", "score": 1, "line": "READY 1 of 7"}"#,
                     #"{"root": "/a", "score": 1, "line": "READY 1 of 7", "rules": "no"}"#,
                     #"{"root": "/a", "score": 1, "line": "READY 1 of 7", "rules": 7}"#] {
            let r = try JSONDecoder().decode(ProjectReadiness.self, from: Data(json.utf8))
            XCTAssertEqual(r.line, "READY 1 of 7")
            XCTAssertFalse(r.rules?.hasLine ?? false)
        }
    }

    func testSummaryDecodesFromAnEmptyObject() throws {
        let s = try JSONDecoder().decode(HardRulesSummary.self, from: Data("{}".utf8))
        XCTAssertEqual(s.proseOnly, 0)
        XCTAssertFalse(s.hasLine)
    }

    func testReportDecodesTolerantlyAndKeepsAnUnknownKind() throws {
        let empty = try JSONDecoder().decode(HardRulesReport.self, from: Data("{}".utf8))
        XCTAssertFalse(empty.available)
        XCTAssertTrue(empty.rules.isEmpty)
        let report = try JSONDecoder().decode(HardRulesReport.self, from: Data(#"""
        {"available": true, "line": "x", "rules": [
          {"text": "Never a", "source": "CLAUDE.md:1", "kind": "prose", "how": "Only asked for"},
          {"text": "Never b", "source": "CLAUDE.md:2", "kind": "deny", "how": "Blocked"},
          {"text": "Always c", "source": "CLAUDE.md:3", "kind": "judgment", "how": "Words"},
          {"text": "Never d", "source": "CLAUDE.md:4", "kind": "from-the-future"},
          {"text": 5}]}
        """#.utf8))
        XCTAssertEqual(report.rules.count, 5)
        XCTAssertEqual(report.rules.last?.text, "")
        XCTAssertEqual(report.proseOnlyCount, 1)
    }

    func testTheWindowGroupsOnlyAskedForFirstThenEnforcedThenJudgement() throws {
        let report = try JSONDecoder().decode(HardRulesReport.self, from: Data(#"""
        {"available": true, "rules": [
          {"text": "j", "source": "s:1", "kind": "judgment"},
          {"text": "h", "source": "s:2", "kind": "hook"},
          {"text": "p", "source": "s:3", "kind": "prose"},
          {"text": "c", "source": "s:4", "kind": "ci"}]}
        """#.utf8))
        XCTAssertEqual(report.groups.map(\.group.heading),
                       ["Only asked for", "Enforced", "Left to judgement"])
        XCTAssertEqual(report.groups[1].rules.map(\.text), ["h", "c"])
    }

    // MARK: - Settings rows

    func testTheProjectRowSaysTheLineAndOpensTheList() throws {
        let rows = SettingsMenuModel.flattened(SettingsMenuModel.projectRows(
            try enrollment(), unenrolArmed: nil, pack: DaemonClient.AgentPack(),
            packArmed: nil, stopSyncArmed: nil))
        let row = try XCTUnwrap(rows.first { $0.id == "custom:hardRules:/a/one" })
        XCTAssertEqual(row.title, "Hard rules · \(line)")
        XCTAssertEqual(row.kind, .custom(.hardRules(root: "/a/one")))
        let none = try XCTUnwrap(rows.first { $0.id == "custom:hardRules:/a/two" })
        XCTAssertEqual(none.title, "Hard rules · not measured yet")
    }

    func testMaintenanceShowsTheOwnCheckoutsLineAboveTheSwitch() throws {
        let rows = SettingsMenuModel.maintenanceRows(
            DaemonClient.Settings(), MaintenanceSection(),
            enrollment: try enrollment())
        XCTAssertEqual(rows[0].id, "info:maintenance-hardrules")
        XCTAssertEqual(rows[0].title, "Hard rules · \(line)")
        XCTAssertEqual(rows[1].title, "See the rules")
        XCTAssertEqual(rows[1].kind,
                       .custom(.hardRules(root: "/a/one", via: "maintenance")))
        XCTAssertEqual(rows[2].title, "Run maintenance at night")
    }

    func testMaintenanceOmitsBothWithNoOwnCheckout() throws {
        let rows = SettingsMenuModel.maintenanceRows(
            DaemonClient.Settings(), MaintenanceSection(),
            enrollment: try enrollment(own: false))
        XCTAssertEqual(rows.first?.title, "Run maintenance at night")
        XCTAssertFalse(rows.contains { $0.title == "See the rules" })
        let bare = SettingsMenuModel.maintenanceRows(
            DaemonClient.Settings(), MaintenanceSection())
        XCTAssertEqual(bare.first?.title, "Run maintenance at night")
    }

    func testTheSettingsPressRunsTheHandlerWithItsWhere() throws {
        // The press calls `onHardRules(root, via)`; via defaults to settings.
        XCTAssertEqual(SettingsRow.CustomAction.hardRules(root: "/r"),
                       .hardRules(root: "/r", via: "settings"))
    }

    func testRequestingTheListPostsTheRootAndWhere() {
        let exp = expectation(description: "posted")
        let token = NotificationCenter.default.addObserver(
            forName: .panelOpenHardRules, object: nil, queue: .main
        ) { note in
            XCTAssertEqual(note.object as? String, "/a/one")
            XCTAssertEqual(note.userInfo?["via"] as? String, "goal_card")
            exp.fulfill()
        }
        requestHardRules(root: "/a/one", via: "goal_card")
        wait(for: [exp], timeout: 2)
        NotificationCenter.default.removeObserver(token)
    }
}
