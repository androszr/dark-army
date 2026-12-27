import XCTest
@testable import BobPanel

/// The Chief column's own rules (`ChiefColumn.swift`): what it draws and when.
final class ChiefColumnTests: XCTestCase {
    // MARK: each fact once (24 Dec 2026)

    private func queued(_ id: String, lane: String = "blocking") -> ChiefAsk {
        ChiefAsk(id: id, who: "Vex", question: "Q \(id)?", options: [.init(label: "Yes")],
                 lane: lane)
    }

    func testWhileHeAsksHisCardIsTheOneSignalAndTheQueueWaitsUnderIt() {
        let two = [queued("a"), queued("b", lane: "risky")]
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .needsYou, chiefAsking: true,
                                                     asks: two), ["card"])
        XCTAssertTrue(ChiefQueueRules.folds(two, behindHis: true))
        XCTAssertEqual(ChiefQueueRules.foldedWords(two, behindHis: true), "Also queued \u{00B7} 2")
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .working, chiefAsking: false,
                                                     asks: two), ["queue"])
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .working, chiefAsking: false,
                                                     asks: [queued("n", lane: "next")]), [])
    }

    func testHisQuestionStandsWhereTheMiddleDoesNotAskIt() {
        XCTAssertTrue(ChiefColumnRules.showsOwnQuestion(asking: true, middleShowsChat: false))
        XCTAssertFalse(ChiefColumnRules.showsOwnQuestion(asking: true, middleShowsChat: true))
        XCTAssertFalse(ChiefColumnRules.showsOwnQuestion(asking: false, middleShowsChat: false))
    }

    func testHisChatWearsNoPillWhileHeAsks() {
        XCTAssertFalse(ChiefColumnRules.showsPhaseBar(.needsYou))
        XCTAssertTrue(ChiefColumnRules.showsPhaseBar(.working))
    }

    func testHisChatIsMountedInOnePlace() {
        // The middle shows his chat only on his tab, with chat picked.
        XCTAssertTrue(ChiefPlacement.middleShowsChat(missionShown: true, chiefSelected: true,
                                                     preference: true, flipped: false))
        XCTAssertFalse(ChiefPlacement.middleShowsChat(missionShown: true, chiefSelected: true,
                                                      preference: true, flipped: true))
        XCTAssertFalse(ChiefPlacement.middleShowsChat(missionShown: true, chiefSelected: false,
                                                      preference: true, flipped: false))
        XCTAssertFalse(ChiefPlacement.middleShowsChat(missionShown: false, chiefSelected: true,
                                                      preference: true, flipped: false))
        for middle in [true, false] {
            XCTAssertNotEqual(ChiefPlacement.columnMountsChat(middleShowsChat: middle), middle)
            // The slot agrees: his chat is in the column only when the middle has it not.
            let slot = ChiefPlacement.slot(middleShowsChief: middle, middleShowsChat: middle,
                                           chatPinnedHere: false)
            XCTAssertEqual(slot == .chat, ChiefPlacement.columnMountsChat(middleShowsChat: middle))
        }
    }

    func testTheMiddleChatCanBePickedAndTheTerminalForced() {
        for pref in [true, false] {
            XCTAssertTrue(CommChat.showsChat(preference: pref, phone: false,
                                             flipped: ChiefPlacement.flippedForChat(preference: pref)))
            XCTAssertFalse(CommChat.showsChat(preference: pref, phone: false,
                                              flipped: ChiefPlacement.flippedForTerminal(preference: pref)))
        }
    }

    func testTheTranscriptKeepsAOneLineStubOfTheOpenQuestion() {
        let q = "Commit is e8751a1 on main. What next?"
        let turn = "**Next** · \(q)\n- Finish off — nothing more\n- Push this"
        let stub = CommAskStub.line(turn, open: [q])
        XCTAssertNotNil(stub)
        XCTAssertTrue(stub!.hasPrefix("Asked: "))
        XCTAssertFalse(stub!.contains("\n"))
        XCTAssertFalse(stub!.contains("Finish off"))
        // No open question, or another one: the turn draws in full.
        XCTAssertNil(CommAskStub.line(turn, open: []))
        XCTAssertNil(CommAskStub.line(turn, open: ["Which project should it go in?"]))
        // Too short to match by.
        XCTAssertNil(CommAskStub.line("Ok? yes", open: ["Ok?"]))
        let long = String(repeating: "word ", count: 60) + "?"
        XCTAssertLessThan(CommAskStub.line(long, open: [long])!.count, 130)
    }

    func testAStandingChatsDockCarriesNoCloseTerminalFooter() {
        XCTAssertTrue(CommAskStub.answersOnly(standing: true))
        XCTAssertFalse(CommAskStub.answersOnly(standing: false))
    }

    func testTheHeadSaysWhatHeIsDoing() {
        let table: [(ChiefBannerRules.Mood, String, LookFace.State)] = [
            (.needsYou, "Asking you", .quiet), (.browsing, "Browsing", .working),
            (.working, "Working", .working), (.coffee, "Having a coffee", .quiet),
            (.offDuty, "Off duty", .quiet),
        ]
        for (mood, words, face) in table {
            XCTAssertEqual(ChiefColumnRules.headline(mood), words)
            XCTAssertEqual(ChiefColumnRules.face(mood), face, words)
        }
    }

    func testTheRailHasNoTabStripToCycle() {
        // The four old tabs stay as values the code reads; the strip is gone.
        XCTAssertEqual(PanelView.Tab.primary, [.inbox, .agents, .map, .chief])
        XCTAssertTrue(PanelView.Tab.agents.showsFleet)
    }

    func testThePaletteOffersTheNewViewsNotTheOldTabs() {
        let names = CommandPalette.views.map(\.name)
        XCTAssertTrue(names.contains("dashboard"))
        XCTAssertTrue(names.contains("chief"))
        for gone in ["Inbox", "Agents", "Map"] { XCTAssertFalse(names.contains(gone)) }
    }

    // MARK: the chat's height under the queue

    func testTheChatFillsWhatTheQueueLeaves() {
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 800, queue: 0), 800)
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 800, queue: 200), 600)
    }

    func testALongQueueLeavesTheChatItsMinimum() {
        XCTAssertEqual(ChiefColumnRules.chatMinHeight, 360)
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 800, queue: 700), 360)
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 800, queue: 2000), 360)
    }

    func testAShortViewportGivesTheChatAllOfIt() {
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 300, queue: 0), 300)
        XCTAssertEqual(ChiefColumnRules.chatHeight(viewport: 300, queue: 100), 300)
    }

    // MARK: his tab on screen, walked through every top view

    private struct Stop {
        let name: String
        var tab: PanelView.Tab = .inbox
        var selected: String? = nil
        var terminals = false
        var missionShown = false
        var dashboard = false
    }

    func testHisChatIsInExactlyOnePlaceAtEveryStop() {
        let home = Stop(name: "his tab", terminals: true, missionShown: true)
        let away = [
            // The dashboard covers the view and leaves its flags set.
            Stop(name: "dashboard", terminals: true, missionShown: true, dashboard: true),
            Stop(name: "board"),
            Stop(name: "terminals, projects", terminals: true),
            Stop(name: "reports", tab: .reports),
            Stop(name: "autopilot", tab: .autopilot),
            Stop(name: "history", tab: .history),
            Stop(name: "scouting", tab: .scouting),
            Stop(name: "an agent's detail", tab: .agents, selected: "s-1"),
        ]
        for asTerminal in [false, true] {
            for stop in [home] + away.flatMap({ [$0, home] }) {
                let pane = RailLayout.leftPane(tab: stop.tab, selected: stop.selected,
                                               terminals: stop.terminals)
                let onScreen = ChiefPlacement.missionOnScreen(
                    pane: pane, missionShown: stop.missionShown, dashboardOpen: stop.dashboard)
                let middle = ChiefPlacement.middleShowsChat(
                    missionShown: onScreen, chiefSelected: true,
                    preference: true, flipped: asTerminal)
                let slot = ChiefPlacement.slot(
                    middleShowsChief: ChiefPlacement.middleShowsChief(
                        missionShown: onScreen, chiefSelected: true),
                    middleShowsChat: middle, chatPinnedHere: false)
                let onHisTab = stop.name == home.name
                XCTAssertEqual(slot, onHisTab ? .team : .chat, "\(stop.name) \(asTerminal)")
                // The middle's pane is mounted while the view is open under
                // a cover; `covered` is what takes his chat out of it.
                let mounted = pane == .terminals && stop.missionShown
                let middleMounts = mounted && !asTerminal && !stop.dashboard
                if !asTerminal {
                    XCTAssertNotEqual(middleMounts, slot == .chat, stop.name)
                }
            }
        }
    }

    func testThePanelSpellsTheOnScreenRuleInOnePlace() throws {
        let source = try String(contentsOf: URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .appendingPathComponent("Sources/BobPanel/PanelView.swift"), encoding: .utf8)
        XCTAssertFalse(source.contains("terminalsOpen && terminalsMission"))
        XCTAssertEqual(source.components(separatedBy: "ChiefPlacement.missionOnScreen(").count, 2)
        XCTAssertTrue(source.contains("covered: dashboardOpen"))
    }
}
