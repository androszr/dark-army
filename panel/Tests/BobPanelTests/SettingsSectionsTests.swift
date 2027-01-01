import XCTest
@testable import BobPanel

/// What the daemon is told about where a row stands, what a sidebar row
/// counts, what moves with a master switch, and how a page's lines are drawn.
/// Where every row is *drawn* is `SettingsHomesTests`.
final class SettingsSectionsTests: XCTestCase {

    // MARK: - Fixtures

    private func rows(
        settings: DaemonClient.Settings = DaemonClient.Settings(),
        context: DaemonClient.PanelContext = DaemonClient.PanelContext(),
        enrollment: Enrollment = Enrollment(),
        devices: Devices = Devices(),
        security: SecuritySection = SecuritySection()
    ) -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: settings, context: context, enrollment: enrollment,
            devices: devices, recordingShortcut: false,
            security: security)
    }

    private func modelSettings() -> DaemonClient.Settings {
        DaemonClient.Settings(SettingsMenuModelTests.modelsRaw, base: DaemonClient.Settings())
    }

    private func enrolledOne() -> Enrollment {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/Users/me/proj", label: "proj")]
        return enrollment
    }

    /// One paired phone with every away-path fact stated, so every Devices
    /// row the tree can emit is emitted.
    private func pairedEverything() throws -> Devices {
        var devices = Devices()
        devices.available = true
        devices.lanEnabled = true
        devices.remoteStated = true
        devices.relayWSStated = true
        var phone = PairedDevice(id: "abc", name: "Kitchen")
        phone.relay = true
        phone.leaseDays = 7
        phone.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        phone.lockScreenActions = true
        devices.devices = [phone]
        let json = #"{"device_id": "abc", "action": "board_start", "at": 1000, "ok": true}"#
        devices.remoteActivity = [try JSONDecoder().decode(RemoteAction.self,
                                                           from: Data(json.utf8))]
        return devices
    }

    /// The four permutations `SettingsSearchTests` walks, plus the models table.
    private func permutations() throws -> [[SettingsRow]] {
        var built = DaemonClient.PanelContext()
        built.build = "built 5 Sep 14:02"
        var rebuildable = DaemonClient.PanelContext()
        rebuildable.canRebuild = true
        rebuildable.build = "built 5 Sep 14:02"
        var remoteOn = DaemonClient.Settings()
        remoteOn.remoteAccess = true
        remoteOn.relayWS = true
        return [
            rows(),
            rows(context: built),
            rows(context: rebuildable),
            rows(settings: remoteOn, enrollment: enrolledOne(), devices: try pairedEverything()),
            rows(settings: modelSettings(), enrollment: enrolledOne()),
        ]
    }

    private func hits(_ query: String, in tree: [SettingsRow]) -> [SettingsSearch.Hit] {
        SettingsSearch.hits(pages: SettingsHomes.pages(tree), query: query)
    }

    private func entries(_ tree: [SettingsRow],
                         _ section: SettingsSectionID) -> [SettingsEntry] {
        SettingsHomes.pages(tree).first { $0.id == section }!.groups.flatMap(\.entries)
    }

    // MARK: - The wire keeps the old words

    func testTheIdsSectionsKindsAndOrderSentAreTheOldWindows() {
        let now = Dictionary(uniqueKeysWithValues: SettingsInventories.all())
        for (name, rows) in SettingsRowsFixture.all {
            let old = rows.filter { $0.kind != "group" && $0.kind != "info" }
                .map { "\($0.id) \($0.section) \($0.kind)" }
            let sent = SettingsLocator.entries(rows: now[name] ?? [])
                .map { "\($0.id) \($0.section) \($0.kind)" }
            XCTAssertEqual(sent, old, name)
        }
    }

    func testTheGuardedRowsStillSayTheirOldWord() {
        let sent = SettingsLocator.entries(rows: SettingsInventories.everything())
        for id in ["send:rebuild", SettingsMenuModel.restoreRowId,
                   SettingsMenuModel.deskTokenRowId] {
            XCTAssertEqual(sent.first { $0.id == id }?.section, "advanced", id)
        }
    }

    func testThePlaceSentIsTheOneDrawn() {
        let sent = SettingsLocator.entries(rows: rows())
        XCTAssertEqual(sent.first { $0.id == "toggle:set_notification_sound" }?.crumb,
                       "General ▸ Notifications")
    }

    // MARK: - The sidebar's counts

    func testTheCountIsTheProposalsAndOnSecurityTheAlerts() {
        let two = SecuritySection(available: true,
                                  alerts: [AccessAlert(id: "a"), AccessAlert(id: "b")])
        XCTAssertEqual(SettingsSections.badge(for: .security, security: two), "2")
        XCTAssertEqual(SettingsSections.badge(for: .security, security: two,
                                              proposals: [.security]), "3")
        XCTAssertEqual(SettingsSections.badge(for: .board, security: two,
                                              proposals: [.board, .general, .board]), "2")
        XCTAssertNil(SettingsSections.badge(for: .board, security: two))
        XCTAssertNil(SettingsSections.badge(
            for: .security, security: SecuritySection(available: false,
                                                      alerts: [AccessAlert(id: "a")])))
    }

    // MARK: - Dependents

    func testEveryDependentNamesAnIdTheTreeCarries() throws {
        var remoteOn = DaemonClient.Settings()
        remoteOn.remoteAccess = true
        var devices = try pairedEverything()
        devices.lanEnabled = false // so `info:away-needs-lan` is emitted
        let tree = rows(settings: remoteOn, devices: devices)
        let ids = Set(SettingsMenuModel.structureIds(tree))
        for (master, dependents) in SettingsSections.dependents {
            XCTAssertTrue(ids.contains(master), "master \(master) is not in the tree")
            for id in dependents {
                XCTAssertTrue(ids.contains(id), "dependent \(id) is not in the tree")
                XCTAssertEqual(SettingsSections.master(of: id), master)
            }
        }
        XCTAssertNil(SettingsSections.master(of: "toggle:set_channel"))
    }

    // MARK: - Hits and crumbs

    func testOutrightFindsOneRowUnderBoardFinishing() {
        let found = hits("outright", in: rows())
        XCTAssertEqual(found.map(\.entry.id), ["toggle:set_board_close_terminal"])
        XCTAssertEqual(found.first?.crumb, "Board ▸ Finishing")
        XCTAssertEqual(found.first?.section, .board)
        XCTAssertNil(found.first?.projectRoot)
    }

    func testAHeadingNoLongerDrawnStillFindsItsRows() {
        let found = hits("notif", in: rows())
        XCTAssertTrue(found.map(\.entry.id).contains("toggle:set_notification_sound"))
        XCTAssertFalse(found.map(\.entry.id).contains("submenu:notifications"))
    }

    func testAProjectRowCarriesTheProjectsLabelInTheTrailAndItsRootOffTheId() {
        let found = hits("un-enrol", in: rows(enrollment: enrolledOne()))
        let unenrol = found.first { $0.entry.id == "custom:unenrol:/Users/me/proj" }
        XCTAssertNotNil(unenrol)
        XCTAssertEqual(unenrol?.crumb, "Projects ▸ proj")
        XCTAssertEqual(unenrol?.section, .projects)
        XCTAssertEqual(unenrol?.projectRoot, "/Users/me/proj")
    }

    /// Two projects sharing a label keep their own roots: the root comes off
    /// the `submenu:project:<root>` id, never the label.
    func testTwoProjectsSharingALabelKeepTheirOwnRoots() {
        var enrollment = Enrollment()
        enrollment.available = true
        enrollment.enrolled = [EnrolledProject(root: "/a/app", label: "app"),
                               EnrolledProject(root: "/b/app", label: "app")]
        let found = hits("knowledge", in: rows(enrollment: enrollment))
            .filter { $0.entry.id.hasPrefix("custom:knowledge:") }
        XCTAssertEqual(found.map(\.projectRoot), ["/a/app", "/b/app"])
        // The enrol row after the projects belongs to none of them.
        let enrol = hits("enrol a folder", in: rows(enrollment: enrollment))
            .filter { $0.entry.id == "custom:enrolFolder" }
        XCTAssertNil(enrol.first?.projectRoot)
        XCTAssertEqual(enrol.first?.crumb, "Projects")
    }

    func testAModelNameFindsOneHitPerSlotUnderModelsAndTheAssistant() {
        let found = hits("gpt-6-astra", in: rows(settings: modelSettings()))
        XCTAssertEqual(found.count, 3)
        for hit in found {
            XCTAssertEqual(hit.crumb, "Models ▸ codex")
            XCTAssertEqual(hit.section, .models)
        }
    }

    func testQuitIsFoundOnThisMac() {
        let found = hits("quit", in: rows()).filter { $0.entry.id == "send:quit_app" }
        XCTAssertEqual(found.map(\.section), [.thisMac])
        XCTAssertEqual(found.first?.crumb, "This Mac ▸ Stop")
    }

    func testAnEmptyOrWhitespaceQueryFindsNothing() {
        XCTAssertTrue(hits("", in: rows()).isEmpty)
        XCTAssertTrue(hits("   \n\t", in: rows()).isEmpty)
    }

    func testHitsFollowPageOrder() {
        // "on" is everywhere: the hits must come page by page, in order.
        let found = hits("on", in: rows(settings: modelSettings(), enrollment: enrolledOne()))
        let order = found.map { SettingsSectionID.allCases.firstIndex(of: $0.section)! }
        XCTAssertEqual(order, order.sorted())
    }

    // MARK: - Drawn lines

    /// Agents per project is one line: its submenu's title and explanation
    /// over the four picks, drawn as a segmented control.
    func testAPickRunUnderASubmenuIsOneLineHeadedByIt() {
        let starting = SettingsHomes.pages(rows()).first { $0.id == .board }!.groups[0]
        let lines = SettingsPageView.groupLines(starting)
        guard case .picks(let heading, let action, let run) = lines.dropFirst().first else {
            return XCTFail("the second line is not the dial: \(lines)")
        }
        XCTAssertEqual(heading?.id, "submenu:agents-per-project")
        XCTAssertEqual(action, "set_board_parallel")
        XCTAssertEqual(run.count, SettingsMenuModel.parallelOptions().count)
        XCTAssertLessThanOrEqual(run.count, SettingsControls.segmentedLimit)
        XCTAssertEqual(lines.map(\.id).first, "toggle:set_board_dispatch")
    }

    func testAPhonesAwayLengthsAreOneSegmentedLineTickedFromTheGrant() throws {
        var remoteOn = DaemonClient.Settings()
        remoteOn.remoteAccess = true
        let lines = SettingsControls.lines(entries(
            rows(settings: remoteOn, devices: try pairedEverything()), .devices))
        let away = lines.compactMap { line -> [SettingsEntry]? in
            if case .choices(nil, let run, true) = line { return run }
            return nil
        }
        XCTAssertEqual(away.count, 1)
        XCTAssertEqual(away.first?.map(\.row.title),
                       SettingsMenuModel.awayDayChoices.map(SettingsMenuModel.grantWords))
        XCTAssertEqual(away.first?.filter(\.row.checked).map(\.id), ["custom:away-days:abc:7"])
    }

    func testThePackProfileInForceIsChecked() {
        var settings = DaemonClient.Settings()
        settings.agentPack.available = true
        settings.agentPack.projects = [DaemonClient.AgentPackProject(
            ["root": "/Users/me/proj", "profile": "web+mac",
             "kinds": ["web", "mac"], "last_result": "ok"])]
        let flat = SettingsMenuModel.flattened(rows(settings: settings, enrollment: enrolledOne()))
        XCTAssertEqual(flat.filter(\.checked).map(\.id),
                       ["custom:packKind:/Users/me/proj:web",
                        "custom:packKind:/Users/me/proj:mac"])
        // `checked` is a drawing hint, never part of the id.
        XCTAssertTrue(flat.contains { $0.id == "custom:packKind:/Users/me/proj:ios" })
        XCTAssertTrue(flat.contains { $0.title == "Agent pack: Web and Mac app" })
    }

    func testTheIdsAreTheSameWithOrWithoutATickedChoice() throws {
        var remoteOn = DaemonClient.Settings()
        remoteOn.remoteAccess = true
        var devices = try pairedEverything()
        let before = SettingsMenuModel.structureIds(rows(settings: remoteOn, devices: devices))
        devices.devices[0].leaseDays = 3
        let after = SettingsMenuModel.structureIds(rows(settings: remoteOn, devices: devices))
        XCTAssertEqual(before, after)
    }

    func testFactsThatAreSentencesAreProse() {
        XCTAssertTrue(SettingsControls.isProseFact("info:lan-exposure"))
        XCTAssertTrue(SettingsControls.isProseFact("info:pack-self:/x"))
        XCTAssertFalse(SettingsControls.isProseFact("info:build"))
        XCTAssertFalse(SettingsControls.isProseFact("info:project-root:/x"))
        XCTAssertFalse(SettingsControls.isProseFact("info:device-id:abc"))
        XCTAssertTrue(SettingsControls.isProseFact("info:scratch-total"))
    }

    func testTheSidebarArrowsWrap() {
        XCTAssertEqual(SettingsSidebar.step(from: .general, by: -1), .advanced)
        XCTAssertEqual(SettingsSidebar.step(from: .advanced, by: 1), .general)
        XCTAssertEqual(SettingsSidebar.step(from: .board, by: 1), .accounts)
    }

    // MARK: - Accounts (docs/launch-accounts.md)

    func testTheSwitchDimsTheChoiceAndTheListButNotAddAnAccount() {
        var raw: [String: Any] = ["launch_accounts_enabled": false]
        raw["launch_accounts"] = [["id": "work", "label": "Work",
                                   "config_dir": "~/.claude-work"]]
        let tree = rows(settings: DaemonClient.Settings(raw, base: DaemonClient.Settings()))
        let page = SettingsHomes.pages(tree).first { $0.id == .accounts }!
        let master = "toggle:set_launch_accounts_enabled"
        let governed = page.groups.reduce(into: Set<String>()) {
            $0.formUnion(SettingsPageView.dependentLines(
                SettingsPageView.groupLines($1), master: master))
        }
        XCTAssertTrue(governed.contains("submenu:new-sessions-use"))
        XCTAssertFalse(governed.contains(master))
        XCTAssertFalse(governed.contains(SettingsMenuModel.addAccountRowId))
    }
}
