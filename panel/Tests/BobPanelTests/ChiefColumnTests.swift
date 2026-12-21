import XCTest
@testable import BobPanel

/// The Chief column's own rules (`ChiefColumn.swift`): what it draws and when.
final class ChiefColumnTests: XCTestCase {
    func testNeedsYouIsAListOnlyWhileSomethingWaits() {
        XCTAssertFalse(ChiefColumnRules.listsNeeds(count: 0))
        XCTAssertTrue(ChiefColumnRules.listsNeeds(count: 1))
    }

    // MARK: each fact once (24 Dec 2026)

    func testWhileHeAsksTheColumnSaysNeedsYouExactlyOnce() {
        // The person's screenshot: one question from him, nothing else in
        // the inbox, one delegate question queued behind his.
        let signals = ChiefColumnRules.needsSignals(mood: .needsYou, inbox: 0, chiefAsking: true,
                                                    tally: 1, delegateAsks: 1)
        XCTAssertEqual(signals, ["tally"])
    }

    func testAnotherAgentWaitingIsListedBesideTheTally() {
        let signals = ChiefColumnRules.needsSignals(mood: .needsYou, inbox: 1, chiefAsking: true,
                                                    tally: 2, delegateAsks: 0)
        XCTAssertEqual(signals, ["tally", "needs"])
    }

    func testTheHeaderNeverRepeatsHisQuestion() {
        XCTAssertNotEqual(ChiefColumnRules.headline(.needsYou), ChiefBannerRules.line(.needsYou))
        XCTAssertFalse(ChiefColumnRules.headerAlerts(.needsYou))
    }

    func testTheNeedsSectionStepsAsideForHisQuestionAlone() {
        XCTAssertEqual(ChiefColumnRules.needsSection(inbox: 0, chiefAsking: true), .hidden)
        XCTAssertEqual(ChiefColumnRules.needsSection(inbox: 0, chiefAsking: false), .nothing)
        XCTAssertEqual(ChiefColumnRules.needsSection(inbox: 2, chiefAsking: true), .list)
    }

    func testTheQueueWaitsBehindHisQuestion() {
        XCTAssertFalse(ChiefColumnRules.showsAsks(count: 0, chiefAsking: false))
        XCTAssertTrue(ChiefColumnRules.showsAsks(count: 1, chiefAsking: false))
        XCTAssertFalse(ChiefColumnRules.showsAsks(count: 1, chiefAsking: true))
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

    func testTheHeaderSaysWhatTheBannerSaid() {
        for mood in [ChiefBannerRules.Mood.browsing, .working, .coffee, .offDuty] {
            XCTAssertEqual(ChiefColumnRules.headline(mood), ChiefBannerRules.line(mood))
        }
    }

    func testFourRowsShowBeforeTheListScrolls() {
        // About four inbox entries (an entry is ~58pt) and a column that
        // leaves the chat the larger share of a 700pt window.
        XCTAssertGreaterThanOrEqual(ChiefColumnRules.needsMaxHeight, 4 * 52)
        XCTAssertLessThanOrEqual(ChiefColumnRules.needsMaxHeight, 260)
    }

    func testTheRailHasNoTabStripToCycle() {
        // The four old tabs stay as values the code reads; the strip is gone.
        XCTAssertEqual(PanelView.Tab.primary, [.inbox, .agents, .map, .chief])
        XCTAssertTrue(PanelView.Tab.agents.showsFleet)
    }

    func testThePaletteOffersTheNewViewsNotTheOldTabs() {
        let names = CommandPalette.views.map(\.name)
        XCTAssertTrue(names.contains("Dashboard"))
        XCTAssertTrue(names.contains("Chief"))
        for gone in ["Inbox", "Agents", "Map"] { XCTAssertFalse(names.contains(gone)) }
    }
}
