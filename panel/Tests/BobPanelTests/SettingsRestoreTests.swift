import XCTest
@testable import BobPanel

/// Settings ▸ Advanced ▸ Restore settings from the last-good copy: the decode
/// of the menu bar's `settings_restore` block and the row it draws.
@MainActor
final class SettingsRestoreTests: XCTestCase {
    private func settings(_ block: [String: Any]?) -> DaemonClient.Settings {
        guard let block else { return DaemonClient.Settings() }
        return DaemonClient.Settings(["settings_restore": block],
                                     base: DaemonClient.Settings())
    }

    private func tree(_ s: DaemonClient.Settings, armed: String? = nil) -> [SettingsRow] {
        SettingsMenuModel.rows(
            settings: s, context: DaemonClient.PanelContext(),
            enrollment: Enrollment(), recordingShortcut: false,
            unenrolArmed: nil, restoreSettingsArmed: armed)
    }

    private func row(_ t: [SettingsRow], _ id: String) -> SettingsRow? {
        SettingsMenuModel.flattened(t).first { $0.id == id }
    }

    private let full: [String: Any] = [
        "available": true, "readable": true, "same": false,
        "prev_keys": 40, "current_keys": 2, "stamp": "s1",
        "consent_back": ["the relay's live link"], "note": "",
    ]

    func testDecodeFullBlock() {
        let r = DaemonClient.SettingsRestore(full, base: DaemonClient.SettingsRestore())
        XCTAssertTrue(r.available)
        XCTAssertEqual(r.prevKeys, 40)
        XCTAssertEqual(r.currentKeys, 2)
        XCTAssertEqual(r.stamp, "s1")
        XCTAssertEqual(r.consentBack, ["the relay's live link"])
    }

    func testAbsentBlockLeavesTheRowOut() {
        XCTAssertFalse(DaemonClient.Settings().settingsRestore.available)
        XCTAssertNil(row(tree(settings(nil)), SettingsMenuModel.restoreRowId))
    }

    func testRaggedBlockKeepsDefaultsForThatKeyOnly() {
        var ragged = full
        ragged["prev_keys"] = "forty"
        let r = DaemonClient.SettingsRestore(ragged, base: DaemonClient.SettingsRestore())
        XCTAssertEqual(r.prevKeys, 0)
        XCTAssertEqual(r.currentKeys, 2)
        XCTAssertTrue(r.available)
    }

    func testRowSitsInAdvancedAfterOpenLog() {
        let t = tree(settings(full))
        guard let adv = t.first(where: { $0.id == "submenu:advanced" }),
              case .submenu(_, let inner) = adv.kind else {
            return XCTFail("no Advanced submenu")
        }
        let ids = inner.map(\.id)
        let log = ids.firstIndex(of: "send:open_log")!
        XCTAssertEqual(ids[log + 1], SettingsMenuModel.restoreRowId)
        let r = inner[log + 1]
        XCTAssertEqual(r.title, SettingsMenuModel.restoreTitle)
        XCTAssertEqual(r.kind, .custom(.restoreSettings(stamp: "s1")))
        XCTAssertTrue(r.tooltip.contains("the relay's live link"))
    }

    func testArmedTitleNamesBothCountsAndTheRestart() {
        let r = row(tree(settings(full), armed: "s1"), SettingsMenuModel.restoreRowId)!
        XCTAssertTrue(r.title.contains("40"), r.title)
        XCTAssertTrue(r.title.contains("2"), r.title)
        XCTAssertTrue(r.title.contains("restart"), r.title)
    }

    func testAnOldArmedStampDrawsUnarmed() {
        let r = row(tree(settings(full), armed: "old"), SettingsMenuModel.restoreRowId)!
        XCTAssertEqual(r.title, SettingsMenuModel.restoreTitle)
    }

    func testUnreadableIsGreyedWithItsReason() {
        var b = full
        b["readable"] = false
        let t = tree(settings(b))
        XCTAssertTrue(row(t, SettingsMenuModel.restoreRowId)!.disabled)
        XCTAssertEqual(row(t, SettingsMenuModel.restoreReasonRowId)?.title,
                       SettingsMenuModel.restoreUnreadable)
    }

    func testSameIsGreyedWithItsReason() {
        var b = full
        b["same"] = true
        let t = tree(settings(b))
        XCTAssertTrue(row(t, SettingsMenuModel.restoreRowId)!.disabled)
        XCTAssertEqual(row(t, SettingsMenuModel.restoreReasonRowId)?.title,
                       SettingsMenuModel.restoreSame)
    }

    func testTheNoteIsAnInfoRow() {
        var b = full
        b["note"] = "The last-good copy changed since the row was drawn."
        XCTAssertEqual(row(tree(settings(b)), SettingsMenuModel.restoreNoteRowId)?.title,
                       "The last-good copy changed since the row was drawn.")
    }

    func testFirstPressArmsAndAnotherCustomPressDisarms() {
        let state = SettingsWindowState()
        let actions = SettingsActions(client: DaemonClient(), state: state)
        actions.handleCustom(.restoreSettings(stamp: "s"))
        XCTAssertEqual(state.restoreSettingsArmed, "s")
        actions.handleCustom(.copyDeskToken)
        XCTAssertNil(state.restoreSettingsArmed)
    }

    /// The Chief Agent's hand-off press (`pressRow`) can never start a restore.
    func testAHandOffPressNeverArmsOrFiresTheRestore() {
        let client = DaemonClient()
        client.context.settings = settings(full)
        let state = SettingsWindowState()
        let actions = SettingsActions(client: client, state: state)
        // The row is on the page, so the refusal is the guard's, not a miss.
        XCTAssertNotNil(SettingsLocator.hit(rowId: SettingsMenuModel.restoreRowId,
                                            rows: actions.rows()))
        for _ in 0..<2 {
            XCTAssertFalse(actions.pressRow(id: SettingsMenuModel.restoreRowId, wanted: nil))
            XCTAssertNil(state.restoreSettingsArmed)
        }
    }
}
