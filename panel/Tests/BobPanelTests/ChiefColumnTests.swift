import XCTest
@testable import BobPanel

/// The Chief column's own rules (`ChiefColumn.swift`): what it draws and when.
final class ChiefColumnTests: XCTestCase {
    func testNeedsYouIsAListOnlyWhileSomethingWaits() {
        XCTAssertFalse(ChiefColumnRules.listsNeeds(count: 0))
        XCTAssertTrue(ChiefColumnRules.listsNeeds(count: 1))
    }

    func testTheQueueIsASectionOnlyWhileItHoldsADelegatesQuestion() {
        // His own question is never a section of its own: it is the dock's.
        XCTAssertFalse(ChiefColumnRules.showsAsks([]))
    }

    // MARK: one question, one place (21 Dec 2026)

    func testHisQuestionIsCountedNotCopied() {
        XCTAssertEqual(ChiefColumnRules.needsCount(inbox: 0, chiefAsking: true), 1)
        XCTAssertEqual(ChiefColumnRules.needsCount(inbox: 2, chiefAsking: true), 3)
        XCTAssertEqual(ChiefColumnRules.needsCount(inbox: 2, chiefAsking: false), 2)
        // His question alone draws no list: the inbox does not hold it.
        XCTAssertFalse(ChiefColumnRules.listsNeeds(count: 0))
    }

    func testNothingNeedsYouNeverStandsBesideHisQuestion() {
        XCTAssertFalse(ChiefColumnRules.saysNothing(inbox: 0, chiefAsking: true))
        XCTAssertTrue(ChiefColumnRules.saysNothing(inbox: 0, chiefAsking: false))
        XCTAssertFalse(ChiefColumnRules.saysNothing(inbox: 1, chiefAsking: false))
    }

    func testHisLinePointsAtTheChatAndNeverCarriesTheWords() {
        XCTAssertNil(ChiefColumnRules.chiefLine(chiefAsking: false, chatHere: true))
        let below = ChiefColumnRules.chiefLine(chiefAsking: true, chatHere: true) ?? ""
        let middle = ChiefColumnRules.chiefLine(chiefAsking: true, chatHere: false) ?? ""
        XCTAssertTrue(below.contains("below"))
        XCTAssertTrue(middle.contains("middle"))
        XCTAssertNotEqual(below, middle)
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
        for mood in [ChiefBannerRules.Mood.needsYou, .browsing, .working, .coffee, .offDuty] {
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
