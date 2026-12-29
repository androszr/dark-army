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
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .working, chiefAsking: false,
                                                     asks: two), ["queue"])
        // A waiting question that is not urgent counts too.
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .working, chiefAsking: false,
                                                     asks: [queued("n", lane: "next")]), ["queue"])
        var asleep = queued("s")
        asleep.snoozedUntil = 1
        XCTAssertEqual(ChiefColumnRules.needsSignals(mood: .working, chiefAsking: false,
                                                     asks: [asleep]), [])
    }

    func testTheQueueSaysHowManyWait() {
        let waiting = ChiefPaneRules.queue(awake: 3, snoozed: 0, known: true)
        XCTAssertEqual(ChiefPaneRules.words(waiting), "Queue \u{00B7} 3")
        XCTAssertEqual(waiting.spoken, "Queue, 3 questions wait")
        let none = ChiefPaneRules.queue(awake: 0, snoozed: 0, known: true)
        XCTAssertEqual(ChiefPaneRules.words(none), "Queue \u{00B7} 0")
        XCTAssertFalse(none.calls)
        XCTAssertEqual(ChiefPaneRules.words(ChiefPaneRules.queue(awake: 2, snoozed: 1, known: true)),
                       "Queue \u{00B7} 2 \u{00B7} 1 snoozed")
        let putOff = ChiefPaneRules.queue(awake: 0, snoozed: 1, known: true)
        XCTAssertEqual(ChiefPaneRules.words(putOff), "Queue \u{00B7} 0 \u{00B7} 1 snoozed")
        XCTAssertFalse(putOff.calls)
        XCTAssertEqual(ChiefPaneRules.words(ChiefPaneRules.queue(awake: 3, snoozed: 1, known: false)),
                       "Queue")
        // Coral: only the side not chosen, while awake questions wait, he
        // does not ask and Increase Contrast is off.
        XCTAssertTrue(ChiefSideRules.coral(calls: true, chosen: false, asking: false, contrast: false))
        XCTAssertFalse(ChiefSideRules.coral(calls: false, chosen: false, asking: false, contrast: false))
        XCTAssertFalse(ChiefSideRules.coral(calls: true, chosen: true, asking: false, contrast: false))
        XCTAssertFalse(ChiefSideRules.coral(calls: true, chosen: false, asking: true, contrast: false))
        XCTAssertFalse(ChiefSideRules.coral(calls: true, chosen: false, asking: false, contrast: true))
    }

    func testAPressAboutAQuestionLandsOnTheQueue() {
        XCTAssertEqual(ChiefSideRules.landing(asking: true, awake: 2), .chat)
        XCTAssertEqual(ChiefSideRules.landing(asking: false, awake: 2), .queue)
        // Snoozed only and nothing: no awake question.
        XCTAssertEqual(ChiefSideRules.landing(asking: false, awake: 0), .chat)
    }

    @MainActor
    func testHisQuestionStandsWhereTheMiddleDoesNotAskIt() {
        // His own page is his over a closed conversation too: switch there,
        // list alone in the column. No other place becomes his by it.
        let offDuty = MissionSection(available: true)
        XCTAssertTrue(ChiefPlacement.chiefSelected(at: .chief, chosen: "chief", mission: offDuty))
        XCTAssertFalse(ChiefPlacement.chiefSelected(at: .leads, chosen: "chief", mission: offDuty))
        XCTAssertTrue(ChiefColumnRules.showsOwnQuestion(asking: true, onHisPage: false))
        XCTAssertFalse(ChiefColumnRules.showsOwnQuestion(asking: true, onHisPage: true))
        XCTAssertFalse(ChiefColumnRules.showsOwnQuestion(asking: false, onHisPage: false))
    }

    func testHisChatWearsNoPillWhileHeAsks() {
        XCTAssertFalse(ChiefColumnRules.showsPhaseBar(.needsYou))
        XCTAssertTrue(ChiefColumnRules.showsPhaseBar(.working))
    }

    func testHisChatIsMountedInOnePlace() {
        // The middle shows his chat only on his tab, with chat picked.
        func middle(_ shown: Bool = true, _ chief: Bool = true, flipped: Bool = false,
                    side: ChiefSide = .chat) -> ChiefPlacement.Middle {
            ChiefPlacement.middle(missionShown: shown, chiefSelected: chief,
                                  preference: true, flipped: flipped, side: side)
        }
        XCTAssertEqual(middle(), .chat)
        XCTAssertEqual(middle(flipped: true), .terminal)
        XCTAssertEqual(middle(true, false), .none)
        XCTAssertEqual(middle(false), .none)
        // The Queue side takes the middle from the chat and the terminal.
        XCTAssertEqual(middle(side: .queue), .queue)
        XCTAssertEqual(middle(flipped: true, side: .queue), .queue)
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

    func testThePaletteOffersTheNewViewsNotTheOldTabs() {
        let names = CommandPalette.views.map(\.name)
        XCTAssertTrue(names.contains("dashboard"))
        XCTAssertTrue(names.contains("chief"))
        for gone in ["Inbox", "Agents", "Map"] { XCTAssertFalse(names.contains(gone)) }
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
        for (asTerminal, side) in [(false, ChiefSide.chat), (true, .chat),
                                   (false, .queue)] {
            for stop in [home] + away.flatMap({ [$0, home] }) {
                let pane = RailLayout.leftPane(tab: stop.tab, selected: stop.selected,
                                               terminals: stop.terminals)
                let onScreen = ChiefPlacement.missionOnScreen(
                    pane: pane, missionShown: stop.missionShown, dashboardOpen: stop.dashboard)
                let middle = ChiefPlacement.middle(
                    missionShown: onScreen, chiefSelected: true,
                    preference: true, flipped: asTerminal, side: side) == .chat
                // The column draws the list on his page and his chat elsewhere.
                let list = ChiefPlacement.middleShowsChief(
                    missionShown: onScreen, chiefSelected: true)
                XCTAssertFalse(middle && !list, "his chat twice at \(stop.name)")
                let onHisTab = stop.name == home.name
                XCTAssertEqual(list, onHisTab, "\(stop.name) \(asTerminal)")
                // The middle's pane is mounted while the view is open under
                // a cover; `covered` is what takes his chat out of it.
                let mounted = pane == .terminals && stop.missionShown
                let middleMounts = mounted && !asTerminal && !stop.dashboard
                if !asTerminal, side == .chat {
                    XCTAssertEqual(middleMounts, list, stop.name)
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
