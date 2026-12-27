import XCTest
@testable import BobPanel

/// A changed setting is sent at once; Undo sends the old value back.
@MainActor
final class SettingsUndoTests: XCTestCase {

    private var sent: [(String, String)] = []
    private var client: DaemonClient!
    private var state: SettingsWindowState!
    private var actions: SettingsActions!

    override func setUp() async throws {
        sent = []
        Panel.record = { [unowned self] action, value in
            sent.append((action, value.map { "\($0)" } ?? ""))
        }
        client = DaemonClient()
        state = SettingsWindowState()
        actions = SettingsActions(client: client, state: state)
        var context = DaemonClient.PanelContext()
        context.settings = DaemonClient.Settings(["notification_sound": true],
                                                 base: DaemonClient.Settings())
        client.context = context
    }

    override func tearDown() async throws {
        state.undo.keep()
        Panel.record = nil
    }

    private func row(_ id: String) throws -> SettingsRow {
        try XCTUnwrap(SettingsMenuModel.flattened(actions.rows()).first { $0.id == id })
    }

    private func settle(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    func testASwitchIsSentAtOnceAndUndoSendsTheOldValue() throws {
        let sound = try row("toggle:set_notification_sound")
        guard case .toggle(let action, let isOn) = sound.kind else { return XCTFail() }
        actions.change(row: sound, to: .bool(!isOn))
        XCTAssertEqual(sent.map(\.0), [action])
        XCTAssertEqual(state.undo.presses.current?.words,
                       "Sound turned \(isOn ? "off" : "on")")
        state.undo.undo()
        XCTAssertEqual(sent.map(\.0), [action, action])
        XCTAssertEqual(actions.toggleIsOn(action: action, model: isOn), isOn)
        XCTAssertFalse(state.undo.isOffered)
    }

    func testLettingItRunOutKeepsTheNewValue() throws {
        let presses = LookPresses(seconds: 0.1, count: { _ in })
        let undo = SettingsUndo(presses: presses)
        var reverted = false
        undo.offer(id: "a|change", words: "A") { reverted = true }
        XCTAssertTrue(undo.isOffered)
        settle(0.5)
        XCTAssertFalse(undo.isOffered)
        undo.undo()
        XCTAssertFalse(reverted)
    }

    func testClosingTheWindowKeepsTheNewValue() throws {
        let sound = try row("toggle:set_notification_sound")
        actions.change(row: sound, to: .bool(false))
        state.undo.keep()
        XCTAssertFalse(state.undo.isOffered)
        state.undo.undo()
        XCTAssertEqual(sent.count, 1)
    }

    func testASecondChangeReplacesTheFirst() throws {
        var reverted: [String] = []
        state.undo.offer(id: "a|change", words: "A") { reverted.append("a") }
        state.undo.offer(id: "b|change", words: "B") { reverted.append("b") }
        state.undo.undo()
        XCTAssertEqual(reverted, ["b"])
    }

    func testAChoiceUndoesToTheOneChosenBefore() throws {
        let big = try row("pick:set_panel_scale:125")
        guard case .pick(_, let value, _) = big.kind else { return XCTFail() }
        actions.change(row: big, to: value)
        XCTAssertTrue(state.undo.isOffered)
        state.undo.undo()
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(sent.last?.1, "100")
    }

    func testAThresholdIsOneRunAndItsWordsNameOneNumber() throws {
        var context = DaemonClient.PanelContext()
        context.settings = DaemonClient.Settings(["launch_accounts_enabled": true],
                                                 base: DaemonClient.Settings())
        client.context = context
        let accounts = SettingsHomes.pages(actions.rows()).first { $0.id == .accounts }!
        let lines = accounts.groups.flatMap { SettingsPageView.groupLines($0) }
        let five = lines.contains { line in
            if case .picks(let heading, _, let run) = line {
                return heading?.id == "submenu:account-five-hour" && run.count > 1
            }
            return false
        }
        XCTAssertTrue(five)
        let pick = try XCTUnwrap(SettingsMenuModel.flattened(actions.rows()).first {
            $0.id.hasPrefix("pick:set_account_thresholds:") && $0.title == "80%"
        })
        guard case .pick(_, let value, _) = pick.kind else { return XCTFail() }
        actions.change(row: pick, to: value)
        XCTAssertEqual(state.undo.presses.current?.words, "Five-hour window is 80%")
    }

    func testTheSwitchOnDevicesOffersNoUndo() throws {
        let lan = try row("toggle:set_lan_access")
        actions.change(row: lan, to: .bool(true))
        XCTAssertEqual(sent.count, 1)
        XCTAssertFalse(state.undo.isOffered)
    }
}
