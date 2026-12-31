import XCTest
@testable import BobPanel

/// The panel's own usage notes (`PanelUsage`, `PanelUsageRules`): the screen
/// derivation, dwell and its origin, the verbs, the composer's end, Settings,
/// failures and the hold. A fake clock and a recording sink stand in for the
/// network; nothing here posts.
@MainActor
final class PanelUsageTests: XCTestCase {
    private var now = Date(timeIntervalSince1970: 1_800_000_000)
    private var sent: [(String, [String: Any])] = []

    private func usage() -> PanelUsage {
        sent = []
        return PanelUsage(clock: { [unowned self] in self.now },
                          sink: { [unowned self] in self.sent.append(($0, $1)) })
    }

    private func advance(_ seconds: TimeInterval) { now = now.addingTimeInterval(seconds) }

    private func string(_ i: Int, _ key: String) -> String? { sent[i].1[key] as? String }
    private func int(_ i: Int, _ key: String) -> Int? { sent[i].1[key] as? Int }

    // MARK: screens

    func testScreenForEveryPane() {
        func screen(_ pane: RailLayout.LeftPane, dash: Bool = false, tab: DetailTab = .summary,
                    mission: Bool = false, git: Bool = false) -> PanelScreen {
            PanelUsageRules.screen(dashboardOpen: dash, pane: pane, detailTab: tab,
                                   terminalsMission: mission, terminalsGit: git)
        }
        XCTAssertEqual(screen(.board), .board)
        XCTAssertEqual(screen(.detail("s"), tab: .summary), .detailSummary)
        XCTAssertEqual(screen(.detail("s"), tab: .chat), .detailChat)
        XCTAssertEqual(screen(.detail("s"), tab: .card), .detailCard)
        XCTAssertEqual(screen(.detail("s"), tab: .terminal), .detailTerminal)
        XCTAssertEqual(screen(.history), .history)
        XCTAssertEqual(screen(.reports), .reports)
        XCTAssertEqual(screen(.autopilot), .autopilot)
        XCTAssertEqual(PanelUsageRules.screen(
            dashboardOpen: false, pane: .autopilot, detailTab: .summary, terminalsMission: false,
            terminalsGit: false, lessons: true), .autopilotLessons)
        XCTAssertEqual(screen(.testMachines), .testMachines)
        XCTAssertEqual(screen(.terminals), .terminals)
        XCTAssertEqual(screen(.terminals, mission: true), .comm)
        XCTAssertEqual(screen(.terminals, git: true), .terminalsGit)
        for pane: RailLayout.LeftPane in [.board, .detail("s"), .history, .terminals] {
            XCTAssertEqual(screen(pane, dash: true), .dashboard)
        }
        XCTAssertEqual(PanelUsageRules.rail(tab: "Inbox", hidden: false), .inbox)
        XCTAssertEqual(PanelUsageRules.rail(tab: "Map", hidden: false), .map)
        XCTAssertEqual(PanelUsageRules.rail(tab: "Agents", hidden: false), .agents)
        XCTAssertEqual(PanelUsageRules.rail(tab: "Inbox", hidden: true), .hidden)
        XCTAssertEqual(PanelUsageRules.rail(tab: "Agents", hidden: false, chiefQueue: true),
                       .chiefQueue)
        XCTAssertEqual(PanelUsageRules.rail(tab: "Agents", hidden: true, chiefQueue: true), .hidden)
        XCTAssertEqual(PanelUsageRules.screen(
            dashboardOpen: false, pane: .terminals, detailTab: .summary, terminalsMission: true,
            terminalsGit: false, chiefQueue: true), .chiefQueue)
    }

    func testBoardToTerminalAndBackEmitsTwoDwells() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        advance(30)
        u.show(screen: .detailTerminal, rail: .agents)
        advance(30)
        u.show(screen: .board, rail: .agents)
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(sent[0].0, "panel_screen_viewed")
        XCTAssertEqual(string(0, "screen"), "board")
        XCTAssertEqual(string(0, "previous"), "other")
        XCTAssertEqual(int(0, "duration_seconds"), 30)
        XCTAssertEqual(string(0, "via"), "launch")
        XCTAssertEqual(string(1, "screen"), "detail_terminal")
        XCTAssertEqual(string(1, "previous"), "board")
        XCTAssertEqual(int(1, "duration_seconds"), 30)
        XCTAssertEqual(string(1, "ended"), "screen")
    }

    func testAHalfSecondDwellIsNotSent() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        advance(0.5)
        u.show(screen: .history, rail: .agents)
        XCTAssertTrue(sent.isEmpty)
    }

    func testAClickThroughNeverBecomesTheNextPrevious() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        advance(10)
        u.show(screen: .history, rail: .agents)
        advance(0.4)
        u.show(screen: .reports, rail: .agents)
        advance(10)
        u.show(screen: .board, rail: .agents)
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(string(1, "screen"), "reports")
        XCTAssertEqual(string(1, "previous"), "board")
    }

    func testViaReadsTheStampOnlyForASecond() {
        var u = usage()
        u.show(screen: .board, rail: .agents)
        advance(5)
        u.stamp(.key)
        advance(0.5)
        u.show(screen: .history, rail: .agents)
        advance(5)
        u.show(screen: .board, rail: .agents)
        XCTAssertEqual(string(1, "via"), "key")

        u = usage()
        u.show(screen: .board, rail: .agents)
        advance(5)
        u.stamp(.key)
        advance(2)
        u.show(screen: .history, rail: .agents)
        advance(5)
        u.show(screen: .board, rail: .agents)
        XCTAssertEqual(string(1, "via"), "click")

        u = usage()
        u.show(screen: .board, rail: .agents)
        advance(5)
        u.stamp(.palette)
        u.show(screen: .reports, rail: .agents)
        advance(5)
        u.show(screen: .board, rail: .agents)
        XCTAssertEqual(string(1, "via"), "palette")
    }

    func testAwayClosesTheDwellAndBackReopensItByReturn() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        advance(20)
        u.away()
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(string(0, "ended"), "away")
        advance(600)        // time away counts for nothing
        u.back()
        advance(7)
        u.show(screen: .history, rail: .agents)
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(string(1, "via"), "return")
        XCTAssertEqual(int(1, "duration_seconds"), 7)
    }

    func testARailChangeEndsTheDwellWithRail() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        advance(4)
        u.show(screen: .board, rail: .inbox)
        XCTAssertEqual(string(0, "ended"), "rail")
        XCTAssertEqual(string(0, "rail"), "agents")
    }

    func testNavigationDerivesTheScreenFromWhatIsDrawn() {
        let u = usage()
        u.navigation(dashboardOpen: false, pane: .detail("s"), terminalsMission: false,
                     terminalsGit: false, railTab: "Agents", railHidden: false)
        advance(5)
        u.detailTab(.terminal)
        advance(5)
        u.navigation(dashboardOpen: false, pane: .board, terminalsMission: false,
                     terminalsGit: false, railTab: "Agents", railHidden: false)
        XCTAssertEqual(sent.map { $0.1["screen"] as? String },
                       ["detail_summary", "detail_terminal"])
    }

    // MARK: keys and verbs

    func testArrowsCountAndShortcutsAreNamed() {
        let u = usage()
        u.show(screen: .board, rail: .agents)
        u.key(.down)
        u.key(.down)
        u.key(.up)
        XCTAssertTrue(sent.isEmpty)
        u.key(.stop)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent[0].0, "panel_shortcut_used")
        XCTAssertEqual(string(0, "shortcut"), "stop")
        advance(3)
        u.show(screen: .history, rail: .agents)
        XCTAssertEqual(int(1, "arrow_moves"), 3)
        XCTAssertNil(PanelUsageRules.shortcut(for: .left))
    }

    func testSessionVerbVia() {
        let u = usage()
        u.sessionVerb(.dismiss)
        u.key(.dismiss)
        u.sessionVerb(.dismiss)
        u.sessionVerb(.inboxDismiss, via: .inbox)
        let vias = sent.compactMap { $0.1["via"] as? String }
        XCTAssertEqual(vias, ["button", "key", "inbox"])
    }

    func testCardWindowVerbsAreCountedIntoItsClose() {
        let u = usage()
        u.cardWindowOpened("a", column: "backlog")
        u.cardVerb(.start, via: .cardWindow, column: "backlog")
        u.cardVerb(.start, via: .tile, column: "backlog")
        advance(12)
        u.cardWindowClosed("a", messagesShown: true, unsentKept: true)
        XCTAssertEqual(sent.map(\.0), ["card_verb_pressed", "card_verb_pressed", "card_window_closed"])
        XCTAssertEqual(string(0, "via"), "card_window")
        XCTAssertEqual(string(1, "via"), "tile")
        XCTAssertEqual(int(2, "verbs"), 1)
        XCTAssertEqual(int(2, "duration_seconds"), 12)
        XCTAssertEqual(string(2, "column"), "backlog")
        XCTAssertEqual(sent[2].1["messages_shown"] as? Bool, true)
        XCTAssertEqual(sent[2].1["unsent_kept"] as? Bool, true)
        u.cardWindowClosed("a")
        XCTAssertEqual(sent.count, 3)
    }

    func testAnUnknownColumnReadsAsOther() {
        XCTAssertEqual(PanelUsageRules.column("dark-army"), "other")
        XCTAssertEqual(PanelUsageRules.column(nil), "other")
        XCTAssertEqual(PanelUsageRules.column("in_progress"), "in_progress")
    }

    // MARK: the composer

    func testSavedThenClosedEmitsOneEvent() {
        let u = usage()
        u.composerOpened(resumed: false)
        u.composerPrepared()
        advance(40)
        u.composerSaved()
        u.composerClosed(kept: false)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(string(0, "outcome"), "saved")
        XCTAssertEqual(sent[0].1["prepared"] as? Bool, true)
        XCTAssertEqual(int(0, "duration_seconds"), 40)
    }

    func testKeptDraftLeftAndCarriedFlags() {
        var u = usage()
        u.composerOpened(resumed: true)
        u.composerSaveRefused()
        u.composerSaveRefused()
        u.composerClosed(kept: true)
        XCTAssertEqual(string(0, "outcome"), "kept_draft")
        XCTAssertEqual(sent[0].1["resumed"] as? Bool, true)
        XCTAssertEqual(int(0, "failed_saves"), 2)
        u = usage()
        u.composerOpened(resumed: false)
        u.composerClosed(kept: false)
        XCTAssertEqual(string(0, "outcome"), "left")
        u.composerClosed(kept: false)
        XCTAssertEqual(sent.count, 1)
    }

    // MARK: Settings

    func testSettingsSectionsAndChanges() {
        let u = usage()
        u.settingsOpened(section: "general")
        advance(5)
        u.stampSettings(.key)
        u.settingsSection("models")
        advance(8)
        u.settingsClosed()
        XCTAssertEqual(sent.map { $0.1["section"] as? String }, ["general", "models"])
        XCTAssertEqual(string(0, "via"), "open")
        XCTAssertEqual(string(1, "via"), "key")
        XCTAssertEqual(int(1, "duration_seconds"), 8)
        u.settingChanged("set_board_compact", control: .toggle, on: false)
        u.settingChanged("set_model", control: .pick)
        u.settingChanged("Some Title", control: .action)
        XCTAssertEqual(sent[2].1["on"] as? Bool, false)
        XCTAssertNil(sent[3].1["on"])
        XCTAssertEqual(string(4, "setting"), "other")
        XCTAssertEqual(string(2, "where"), "settings")
        u.settingChanged("set_board_show_epics", control: .toggle, on: false,
                         from: .viewMenu)
        XCTAssertEqual(string(5, "where"), "view_menu")
        u.settingChanged("set_board_compact", control: .toggle, on: true, from: .needsYou)
        XCTAssertEqual(string(6, "where"), "needs_you")
    }

    func testIdentifierMatchesThePythonPattern() {
        XCTAssertEqual(PanelUsageRules.identifier("set_board_compact"), "set_board_compact")
        for bad in ["Board", "a:b", "/x", String(repeating: "a", count: 49), "a", "1abc", ""] {
            XCTAssertNil(PanelUsageRules.identifier(bad), bad)
        }
        XCTAssertNotNil(PanelUsageRules.identifier(String(repeating: "a", count: 48)))
    }

    // MARK: failures

    func testReasonTable() {
        let table: [(Int, RequestReason)] = [
            (0, .noAnswer), (401, .refused), (403, .refused), (409, .conflict),
            (413, .tooLarge), (429, .rate), (500, .server), (503, .server), (404, .other)]
        for (code, reason) in table { XCTAssertEqual(PanelUsageRules.reason(status: code), reason) }
    }

    func testAFailureIsThrottledPerKindAndReasonAndTrackEventIsNeverReported() {
        let u = usage()
        u.requestFailed(kind: "board_start", code: 409)
        u.requestFailed(kind: "board_start", code: 409)
        u.requestFailed(kind: "board_start", code: 500)
        u.requestFailed(kind: "track_event", code: 0)
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(string(0, "reason"), "conflict")
        XCTAssertEqual(sent[0].1["write"] as? Bool, true)
        advance(601)
        u.requestFailed(kind: "board_start", code: 409)
        XCTAssertEqual(sent.count, 3)
        u.requestFailed(kind: "/Users/x/repo", code: 409)
        XCTAssertEqual(string(3, "kind"), "other")
        u.readFailed(.history, code: 0)
        XCTAssertEqual(string(4, "kind"), "history")
        XCTAssertEqual(sent[4].1["write"] as? Bool, false)
    }

    func testAFailureCarriesTheKindOfRefusalAndTheThrottleSplitsOnIt() {
        let u = usage()
        u.requestFailed(kind: "board_dispatch", code: 409, refusal: "busy")
        u.requestFailed(kind: "board_dispatch", code: 409, refusal: "busy")
        u.requestFailed(kind: "board_dispatch", code: 409, refusal: "stale")
        u.requestFailed(kind: "board_dispatch", code: 409)
        u.requestFailed(kind: "board_dispatch", code: 500, refusal: "busy")
        XCTAssertEqual(sent.count, 4)
        XCTAssertEqual(string(0, "refusal"), "busy")
        XCTAssertEqual(string(0, "reason"), "conflict")
        XCTAssertEqual(string(1, "refusal"), "stale")
        XCTAssertEqual(string(2, "refusal"), "other")
        // Not a 409: no kind of refusal to name.
        XCTAssertEqual(string(3, "refusal"), "none")
    }

    func testRetryAndMergeAreCounted() {
        let u = usage()
        u.retryPressed(kind: "board_dispatch", refusal: "busy")
        u.saveMerged("merged")
        XCTAssertEqual(sent[0].0, "panel_retry_pressed")
        XCTAssertEqual(string(0, "kind"), "board_dispatch")
        XCTAssertEqual(string(0, "refusal"), "busy")
        XCTAssertEqual(sent[1].0, "card_save_merged")
        XCTAssertEqual(string(1, "outcome"), "merged")
    }

    func testConnectionRestoredAfterAMinuteOnlyWhileVisible() {
        var u = usage()
        u.connection(connected: true, visible: true)
        u.connection(connected: false, visible: true)
        advance(60)
        u.requestFailed(kind: "board_start", code: 0)
        u.requestFailed(kind: "board_start", code: 0)
        u.connection(connected: true, visible: true)
        XCTAssertEqual(sent.last?.0, "panel_connection_restored")
        XCTAssertEqual(int(sent.count - 1, "duration_seconds"), 60)
        XCTAssertEqual(int(sent.count - 1, "failed"), 1)

        u = usage()
        u.connection(connected: true, visible: true)
        u.connection(connected: false, visible: false)
        advance(60)
        u.connection(connected: true, visible: true)
        XCTAssertTrue(sent.isEmpty)
    }

    // MARK: window

    func testWindowShownAndHidden() {
        let u = usage()
        u.windowShown()
        advance(100)
        u.stampHidden(.escape)
        u.windowHidden()
        advance(1)
        u.stampShown(.dock)
        u.windowShown()
        XCTAssertEqual(sent.map(\.0), ["panel_window_shown", "panel_window_hidden", "panel_window_shown"])
        XCTAssertEqual(string(0, "how"), "launch")
        XCTAssertEqual(sent[0].1["cold"] as? Bool, true)
        XCTAssertEqual(string(1, "how"), "escape")
        XCTAssertEqual(int(1, "duration_seconds"), 100)
        XCTAssertEqual(string(2, "how"), "dock")
        XCTAssertEqual(sent[2].1["cold"] as? Bool, false)
    }

    func testWindowShownAgainWithoutHiddenCountsOnce() {
        let u = usage()
        u.windowShown()
        advance(100)
        u.away()
        advance(1)
        u.windowShown()
        XCTAssertEqual(sent.filter { $0.0 == "panel_window_shown" }.count, 1)
    }

    // MARK: the hold

    func testHeldEventsTrimToOneHundredDropTheOldAndDrainInOrder() {
        var held = PanelUsageRules.HeldEvents()
        let start = now
        for i in 0..<120 {
            held.append(PanelUsageRules.Held(event: "e\(i)", props: [:], made: start), now: start)
        }
        XCTAssertEqual(held.count, 100)
        let drained = held.drain(now: start)
        XCTAssertEqual(drained.first?.event, "e20")
        XCTAssertEqual(drained.last?.event, "e119")
        XCTAssertEqual(held.count, 0)

        held.append(PanelUsageRules.Held(event: "old", props: [:], made: start), now: start)
        let later = start.addingTimeInterval(3601)
        held.append(PanelUsageRules.Held(event: "new", props: [:], made: later), now: later)
        XCTAssertEqual(held.drain(now: later).map(\.event), ["new"])
    }
}
