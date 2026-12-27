import XCTest
@testable import BobPanel

/// Lead Agents' Settings proposals, from the person's side: one line on
/// Needs you, a press that opens Settings at the row, and an Apply that sends
/// exactly what the row's own switch sends. The seams are `Inbox.items` and
/// `SettingsMenuModel.rows` with default settings, both pure.
final class SettingProposalTests: XCTestCase {

    private func rows() -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: DaemonClient.Settings(), context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), devices: Devices(),
            recordingShortcut: false)
    }

    private func compact(on: Bool = true) -> SettingProposal {
        SettingProposal(id: "p1", setting: "board_compact", on: on,
                        sentence: "Turn showing the board as lines \(on ? "on" : "off")?",
                        rowId: "toggle:set_board_compact",
                        action: "set_board_compact", askedAt: 100)
    }

    private func items(_ proposals: [SettingProposal],
                       acks: [InboxAckRecord] = []) -> [InboxItem] {
        Inbox.items(rows: [], prompts: [], cards: [], acks: acks,
                    proposals: proposals)
    }

    func testCompactCardsProposalIsOneNeedsYouEntry() {
        let out = items([compact()])
        XCTAssertEqual(out.count, 1)
        let entry = out[0]
        XCTAssertEqual(entry.wire, .settingProposed)
        XCTAssertEqual(entry.kind, .answer)
        XCTAssertEqual(entry.title, "Turn showing the board as lines on?")
        XCTAssertEqual(entry.target.key, "g:board_compact")
        XCTAssertEqual(entry.detail, Inbox.settingProposedDetail)
        XCTAssertEqual(entry.since, 100)
        XCTAssertEqual(entry.material, "p1")
    }

    func testApplySendsWhatTheCompactCardsRowSends() throws {
        let tree = rows()
        let command = try XCTUnwrap(
            SettingProposalRules.command(for: compact(), rows: tree))
        let row = try XCTUnwrap(SettingProposalRules.flatten(tree)
            .first { $0.id == "toggle:set_board_compact" })
        guard case .toggle(let action, _) = row.kind else {
            return XCTFail("the lines row is a toggle")
        }
        XCTAssertEqual(command.action, action)
        XCTAssertEqual(command.wanted, true)
        XCTAssertEqual(SettingProposalRules.command(for: compact(on: false),
                                                    rows: tree)?.wanted, false)
    }

    /// Apply in Needs you sends the row's own switch; a gone suggestion sends
    /// nothing and says so.
    @MainActor
    func testApplyInNeedsYouSendsTheRowsSwitchOnceAndOnlyWhileItIsThere() throws {
        var sent: [String] = []
        Panel.record = { action, _ in sent.append(action) }
        defer { Panel.record = nil }
        let client = DaemonClient()
        client.snapshot.settingAsks.proposals = [compact()]
        let actions = SettingsActions(client: client, state: SettingsWindowState())
        let needs = SettingProposalNeeds()
        let entry = try XCTUnwrap(items([compact()]).first)
        XCTAssertNil(needs.apply(entry), "no Settings, no Apply")
        needs.actions = actions
        let verb = try XCTUnwrap(needs.apply(entry))
        client.snapshot.settingAsks.proposals = []
        XCTAssertNil(needs.apply(entry))
        verb.action()
        XCTAssertEqual(sent, [])
        XCTAssertEqual(needs.refusals[entry.id], SettingProposalNeeds.gone)
    }

    func testAnActionOffTheTwinListOrAMissingRowGivesNoApply() {
        let tree = rows()
        // The kill switch is a custom row, and a toggle off the list is refused.
        var off = compact()
        off.rowId = "toggle:set_board_dispatch"
        off.action = "set_board_dispatch"
        off.setting = "board_dispatch"
        XCTAssertNil(SettingProposalRules.command(for: off, rows: tree))
        var missing = compact()
        missing.rowId = "toggle:nothing"
        XCTAssertNil(SettingProposalRules.command(for: missing, rows: tree))
        // A row on the list wearing another setting's id is not a match.
        var crossed = compact()
        crossed.setting = "cyber_cursor"
        XCTAssertNil(SettingProposalRules.command(for: crossed, rows: tree))
        XCTAssertNil(SettingProposalRules.command(for: compact(), rows: []))
    }

    func testTheTwinListHasSixRowsEachALiveToggle() {
        let tree = SettingProposalRules.flatten(rows())
        XCTAssertEqual(SettingProposalRules.settings.count, 6)
        for entry in SettingProposalRules.settings {
            XCTAssertTrue(tree.contains { row in
                if case .toggle(let action, _) = row.kind {
                    return action == entry.action && row.id == "toggle:" + action
                }
                return false
            }, entry.action)
        }
    }

    func testTheLocatorFindsTheRowsPageAndTheFooter() throws {
        let tree = rows()
        XCTAssertEqual(SettingsLocator.hit(rowId: "toggle:set_board_compact",
                                           rows: tree)?.section, .board)
        XCTAssertEqual(SettingsLocator.hit(rowId: "toggle:set_notification_sound",
                                           rows: tree)?.section, .general)
        let kill = try XCTUnwrap(
            SettingsLocator.hit(rowId: SettingsMenuModel.killRowId, rows: tree))
        XCTAssertEqual(kill.section, .thisMac)
        XCTAssertNil(SettingsLocator.hit(rowId: "toggle:nothing", rows: tree))
    }

    func testTheInventoryDropsDividersAndInfoAndNamesWhereTheRowSits() throws {
        let entries = SettingsLocator.entries(rows: rows())
        XCTAssertFalse(entries.isEmpty)
        XCTAssertFalse(entries.contains { $0.id.hasPrefix("info:") })
        let compactRow = try XCTUnwrap(
            entries.first { $0.id == "toggle:set_board_compact" })
        XCTAssertEqual(compactRow.section, "board")
        XCTAssertEqual(compactRow.kind, "toggle")
        XCTAssertNotNil(compactRow.on)
        XCTAssertTrue(entries.contains { $0.section == "footer" })
        XCTAssertEqual(SettingsInventoryPublisher.digest(entries),
                       SettingsInventoryPublisher.digest(entries))
    }

    func testTheOpenWatcherFirstFrameDoesNotActAFreshNewerSerialDoesAnOldOneDoesNot() {
        var rule = SettingsOpenWatcherRule()
        let replay = SettingOpenRequest(rowId: "toggle:set_board_compact",
                                        serial: 4, at: 990)
        XCTAssertNil(rule.rowToOpen(replay, now: 1_000), "first frame records")
        XCTAssertNil(rule.rowToOpen(replay, now: 1_001), "same serial: nothing")
        let fresh = SettingOpenRequest(rowId: "toggle:set_cyber_cursor",
                                       serial: 5, at: 1_005)
        XCTAssertEqual(rule.rowToOpen(fresh, now: 1_006), "toggle:set_cyber_cursor")
        let stale = SettingOpenRequest(rowId: "toggle:set_comm_chat",
                                       serial: 6, at: 1_006)
        XCTAssertNil(rule.rowToOpen(stale, now: 1_006 + 31))
    }

    func testDismissedViaAcksTheEntryIsGone() {
        let fp = InboxFingerprint.value(wire: .settingProposed, material: "p1")
        XCTAssertEqual(items([compact()], acks: [
            InboxAckRecord(key: "g:board_compact", kind: "setting_proposed", fp: fp),
        ]).count, 0)
        // A newer proposal has a new id, so the old dismissal does not hide it.
        var newer = compact()
        newer.id = "p2"
        XCTAssertEqual(items([newer], acks: [
            InboxAckRecord(key: "g:board_compact", kind: "setting_proposed", fp: fp),
        ]).count, 1)
    }

    func testAnAbsentSettingAsksDecodesToEmptyAndIsCarried() throws {
        let snap = try JSONDecoder().decode(Snapshot.self, from: Data(
            #"{"generated_at": 1}"#.utf8))
        XCTAssertEqual(snap.settingAsks, SettingAsksSection())
        XCTAssertTrue(snap.carried.contains(.settingAsks))
        XCTAssertFalse(snap.settingAsks.available)
        var held = Snapshot()
        held.settingAsks = SettingAsksSection(available: true, proposals: [compact()])
        var next = Snapshot()
        DaemonClient.copy(.settingAsks, from: held, into: &next)
        XCTAssertEqual(next.settingAsks.proposals.count, 1)
    }

    func testOneBadProposalNeverBlanksTheSection() throws {
        let json = """
        {"available": true, "inventory_digest": "d",
         "open": {"row_id": "toggle:x", "serial": 2, "at": 5},
         "proposals": [{"id": "p1", "setting": "board_compact", "on": true,
                        "sentence": "Turn showing the board as lines on?",
                        "row_id": "toggle:set_board_compact",
                        "action": "set_board_compact", "asked_at": 9},
                       "junk", {"id": 7}]}
        """
        let section = try JSONDecoder().decode(SettingAsksSection.self,
                                               from: Data(json.utf8))
        XCTAssertTrue(section.available)
        XCTAssertEqual(section.proposals.first?.sentence, "Turn showing the board as lines on?")
        XCTAssertEqual(section.open.serial, 2)
        XCTAssertEqual(section.inventoryDigest, "d")
        XCTAssertNotNil(section.proposal(setting: "board_compact"))
    }

    func testTheBarShowsOnlyProposalsWhoseRowIsOnTheShownPage() {
        let tree = rows()
        let all = [compact()]
        XCTAssertEqual(SettingProposalBar.proposals(all, rows: tree,
                                                    section: .board).count, 1)
        XCTAssertEqual(SettingProposalBar.proposals(all, rows: tree,
                                                    section: .general).count, 0)
    }

    func testAChangedSettingBringsTheBookedLookForwardAndALiveUpdateNeverDoes() {
        let now = Date()
        let slow = now.addingTimeInterval(SettingsInventoryPublisher.snapshotInterval)
        let soon = now.addingTimeInterval(SettingsInventoryPublisher.minInterval)
        XCTAssertTrue(SettingsInventoryPublisher.rebooks(due: nil, wanted: slow))
        XCTAssertTrue(SettingsInventoryPublisher.rebooks(due: slow, wanted: soon))
        XCTAssertFalse(SettingsInventoryPublisher.rebooks(due: soon, wanted: slow))
        XCTAssertFalse(SettingsInventoryPublisher.rebooks(
            due: slow, wanted: slow.addingTimeInterval(1)))
    }
}
