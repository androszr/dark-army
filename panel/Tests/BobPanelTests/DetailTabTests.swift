import XCTest
@testable import BobPanel

/// The tabs of an agent's page, tabled: which are offered, which is drawn,
/// and when the live screen is attached. The views read these rules and
/// re-derive none of them.
final class DetailTabTests: XCTestCase {
    func testTheOfferedTabsFollowTheRow() {
        let cases: [(hosted: Bool, carded: Bool, readable: Bool, tabs: [DetailTab])] = [
            (true, true, true, [.summary, .card, .chat, .terminal]),
            (true, false, true, [.summary, .chat, .terminal]),
            (false, true, true, [.summary, .card, .chat]),
            (false, false, true, [.summary, .chat]),
            (false, true, false, [.summary, .card]),
            (false, false, false, [.summary]),
        ]
        for row in cases {
            XCTAssertEqual(DetailTab.tabs(hosted: row.hosted, carded: row.carded,
                                          readable: row.readable), row.tabs)
            // A remembered tab that is not offered draws Summary.
            for tab in DetailTab.allCases {
                XCTAssertEqual(DetailTab.pane(hosted: row.hosted, tab: tab, carded: row.carded,
                                              readable: row.readable),
                               row.tabs.contains(tab) ? tab : .summary)
            }
        }
        XCTAssertEqual(DetailTab.defaultTab, .summary)
        XCTAssertEqual(DetailTab.allCases.map(\.title), ["Summary", "Card", "Chat", "Terminal"])
    }

    func testAConversationIsReadWhereItsJournalIs() {
        XCTAssertTrue(DetailTab.readable(hosted: true, provider: "local"))
        XCTAssertTrue(DetailTab.readable(hosted: false, provider: "Claude"))
        XCTAssertFalse(DetailTab.readable(hosted: false, provider: "local"))
    }

    /// Not drawing the pane is the disconnect: Chat never attaches it.
    func testOnlyTheTerminalTabOfAHostedRowAttaches() {
        for tab in DetailTab.allCases {
            XCTAssertEqual(DetailTab.terminalAttached(hosted: true, tab: tab), tab == .terminal)
            XCTAssertFalse(DetailTab.terminalAttached(hosted: false, tab: tab))
        }
    }
}

/// Where a terminal the Mac is not drawing is, tabled.
final class TerminalWhereaboutsTests: XCTestCase {

    /// A hosted row is never "elsewhere" at all, whatever its origin.
    func testAHostedRowIsTheEditorCaseByConvention() {
        XCTAssertEqual(TerminalWhereabouts.of(originBy: "adhoc", hosted: true), .editor)
    }

    /// An ad-hoc terminal Dark Army no longer holds is gone, not in an editor.
    func testAnUnhostedAdhocRowIsGone() {
        XCTAssertEqual(TerminalWhereabouts.of(originBy: "adhoc", hosted: false), .gone)
    }

    /// Every other origin — a card start, a refine, a consult, no stamp —
    /// keeps today's wording: those may genuinely be in an editor window.
    func testEveryOtherOriginIsTheEditor() {
        for by in ["", "card-start", "card-refine", "card-consult", "nonsense"] {
            XCTAssertEqual(TerminalWhereabouts.of(originBy: by, hosted: false), .editor, by)
        }
    }

    func testTheWordsNeverSendSomebodyToAnEditorForAGoneTerminal() {
        XCTAssertEqual(TerminalWhereabouts.gone.label, "terminal gone")
        XCTAssertFalse(TerminalWhereabouts.gone.hint.contains("editor"))
        XCTAssertEqual(TerminalWhereabouts.editor.label, "runs in its own terminal")
        XCTAssertTrue(TerminalWhereabouts.editor.hint.contains("find it where you started it"))
    }

    /// A lost tab is not an editor to go and find, and it has not ended.
    func testALostTabIsNotInTheEditor() {
        XCTAssertEqual(
            TerminalWhereabouts.of(originBy: "card-start", hosted: false, tabGone: true),
            .lost)
        XCTAssertEqual(
            TerminalWhereabouts.of(originBy: "card-start", hosted: true, tabGone: false),
            .editor)
        XCTAssertEqual(TerminalWhereabouts.lost.label, "tab gone")
        XCTAssertFalse(TerminalWhereabouts.lost.hint.contains("editor"))
        XCTAssertFalse(TerminalWhereabouts.lost.hint.contains("ended"))
    }

    /// A session in a plain Terminal window says so, whatever stamped it; a
    /// lost tab and a hosted terminal still win over it.
    func testATerminalWindowIsItsOwnPlace() {
        for by in ["", "card-start", "card-refine", "adhoc"] {
            XCTAssertEqual(
                TerminalWhereabouts.of(originBy: by, hosted: false, terminalApp: true),
                .window, by)
        }
        XCTAssertEqual(
            TerminalWhereabouts.of(originBy: "card-start", hosted: false,
                                   tabGone: true, terminalApp: true),
            .lost)
        XCTAssertEqual(
            TerminalWhereabouts.of(originBy: "card-start", hosted: true,
                                   terminalApp: true),
            .editor)
        XCTAssertEqual(TerminalWhereabouts.window.label, "runs in a Terminal window")
        XCTAssertTrue(TerminalWhereabouts.window.hint.contains("cannot type into it"))
        XCTAssertFalse(TerminalWhereabouts.window.hint.contains("editor"))
    }
}

/// The words of the Card tab's card.
final class CardBriefBandTests: XCTestCase {
    private func card(_ json: String) throws -> BoardCard {
        try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
    }

    func testLinesInOrderSkippingEmptyFields() throws {
        let full = try card(#"{"id":"a","summary":" Sum ","prompt":"Do it","plan_path":"/x/plans/2026-12-01-p.md"}"#)
        let lines = CardBriefBand.lines(full)
        XCTAssertEqual(lines.map(\.0), ["summary", "instructions", "plan"])
        XCTAssertEqual(lines.map(\.1), ["Sum", "Do it", "2026-12-01-p.md"])
        let bare = try card(#"{"id":"a","summary":"  "}"#)
        XCTAssertTrue(CardBriefBand.lines(bare).isEmpty)
    }
}
