import XCTest
@testable import BobPanel

/// `BoardFacets` — who added a card and what the board's Filter keeps — and
/// its one use in `BoardVisible.compute` (`docs/card-sources.md`).
@MainActor
final class BoardFacetsTests: XCTestCase {
    private func card(_ id: String, _ column: BoardColumn, source: String = "",
                      kind: String = "", area: String = "", tool: String = "claude",
                      title: String = "") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column.rawValue
        card.project = "alpha"
        card.title = title.isEmpty ? "Card \(id)" : title
        card.source = source
        card.kind = kind
        card.area = area
        card.tool = tool
        return card
    }

    private func openState() -> BoardState {
        let state = BoardState()
        state.projectFilter = []
        state.query = ""
        state.facets = BoardFacets.Selection()
        return state
    }

    private var board: Board {
        var board = Board()
        board.available = true
        board.cards = [
            card("ab01", .prep, source: "owner"),
            card("w1", .prep, source: "workflow", area: "desk"),
            card("a1", .prep, source: "analytics", area: "ledger"),
            card("a2", .backlog, source: "analytics", kind: "scout", tool: "codex"),
            card("a3", .inProgress, source: "analytics"),
            card("a4", .done, source: "analytics"),
            card("p1", .prep, source: "papercut"),
            card("p2", .inProgress, source: "papercut"),
            card("w2", .done, source: "workflow"),
            card("u1", .backlog, source: ""),
        ]
        return board
    }

    func testDarkArmysOwnCardsWearOverwatch() {
        XCTAssertEqual(BoardFacets.authorFace("dark-army"), "overwatch")
        for other in ["user", "", "bob", "Dark-Army", "Dark Army", " dark-army",
                      "8f1c2a4e-5b6d-4e7f-9a0b-1c2d3e4f5a6b"] {
            XCTAssertEqual(BoardFacets.authorFace(other), "", other)
        }
    }

    func testBadgeWordsAndTheAddedLine() {
        XCTAssertEqual(BoardFacets.badge("owner"), "")
        XCTAssertEqual(BoardFacets.badge(""), "")
        XCTAssertEqual(BoardFacets.badge("workflow"), "FOLLOW-UP")
        XCTAssertEqual(BoardFacets.badge("analytics"), "ANALYTICS")
        XCTAssertEqual(BoardFacets.badge("papercut"), "PAPERCUT")
        XCTAssertEqual(BoardFacets.addedLine("owner"), "Added by you")
        XCTAssertEqual(BoardFacets.addedLine("workflow"), "Added by a Dark Army workflow")
        XCTAssertEqual(BoardFacets.addedLine("analytics"),
                       "Added by the daily analytics review")
        XCTAssertEqual(BoardFacets.addedLine("papercut"),
                       "Added by an agent's papercut report")
        XCTAssertEqual(BoardFacets.addedLine(""), "")
    }

    func testAddedWhenCarriesTheYearAndNothingForNoDate() {
        XCTAssertEqual(BoardFacets.addedWhen(0), "")
        let words = BoardFacets.addedWhen(1_797_197_114)
        XCTAssertTrue(words.hasPrefix("Added "), words)
        XCTAssertTrue(words.contains("2026"), words)
        XCTAssertNotEqual(words, BoardFacets.addedWhen(1_797_197_114 + 60))
    }

    func testAnEmptySelectionKeepsEverything() {
        let none = BoardFacets.Selection()
        XCTAssertTrue(none.isEmpty)
        XCTAssertTrue(BoardFacets.keeps(none, source: "", kind: "", area: "",
                                        tool: "", needsYou: false))
    }

    func testOrWithinAFacetAndAcrossFacets() {
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "analytics")
        sel.toggle(facet: .source, value: "workflow")
        XCTAssertTrue(BoardFacets.keeps(sel, source: "workflow", kind: "", area: "",
                                        tool: "claude", needsYou: false))
        XCTAssertFalse(BoardFacets.keeps(sel, source: "owner", kind: "", area: "",
                                         tool: "claude", needsYou: false))
        sel.toggle(facet: .tool, value: "codex")
        XCTAssertFalse(BoardFacets.keeps(sel, source: "workflow", kind: "", area: "",
                                         tool: "claude", needsYou: false))
        XCTAssertTrue(BoardFacets.keeps(sel, source: "analytics", kind: "", area: "",
                                        tool: "codex", needsYou: false))
    }

    func testWorkflowAndPapercutOrTogether() {
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "workflow")
        sel.toggle(facet: .source, value: "papercut")
        XCTAssertTrue(BoardFacets.keeps(sel, source: "papercut", kind: "", area: "",
                                        tool: "claude", needsYou: false))
        XCTAssertTrue(BoardFacets.keeps(sel, source: "workflow", kind: "", area: "",
                                        tool: "claude", needsYou: false))
        XCTAssertFalse(BoardFacets.keeps(sel, source: "analytics", kind: "", area: "",
                                         tool: "claude", needsYou: false))
    }

    func testAnUnknownSourceNeverMatchesAChosenSource() {
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "owner")
        XCTAssertFalse(BoardFacets.keeps(sel, source: "", kind: "", area: "",
                                         tool: "", needsYou: false))
    }

    func testKindValueFoldsBuild() {
        XCTAssertEqual(BoardFacets.kindValue(""), "build")
        XCTAssertEqual(BoardFacets.kindValue("ship"), "build")
        XCTAssertEqual(BoardFacets.kindValue("scout"), "scout")
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .kind, value: "build")
        XCTAssertTrue(BoardFacets.keeps(sel, source: "", kind: "", area: "",
                                        tool: "", needsYou: false))
        XCTAssertFalse(BoardFacets.keeps(sel, source: "", kind: "goal", area: "",
                                         tool: "", needsYou: false))
    }

    func testNeedsYouTruthTable() {
        XCTAssertFalse(BoardFacets.needsYou(decisionDue: false, manualCheckDue: false,
                                            awaitsReview: false, refused: false,
                                            startAsked: false))
        for i in 0..<5 {
            let f = (0..<5).map { $0 == i }
            XCTAssertTrue(BoardFacets.needsYou(decisionDue: f[0], manualCheckDue: f[1],
                                               awaitsReview: f[2], refused: f[3],
                                               startAsked: f[4]), "flag \(i)")
        }
    }

    func testToggleReportsTheNewStateAndChipsListTheChoices() {
        var sel = BoardFacets.Selection()
        XCTAssertTrue(sel.toggle(facet: .source, value: "analytics"))
        XCTAssertTrue(sel.toggle(facet: .needsYou, value: "needs_you"))
        XCTAssertEqual(sel.activeCount, 2)
        XCTAssertEqual(BoardFacets.chips(sel).map(\.label), ["Analytics review", "Needs you"])
        XCTAssertFalse(sel.toggle(facet: .source, value: "analytics"))
        sel.clear()
        XCTAssertTrue(sel.isEmpty)
        XCTAssertEqual(BoardFacets.noMatchLine(sel), "")
        sel.toggle(facet: .tool, value: "grok")
        XCTAssertFalse(BoardFacets.noMatchLine(sel).isEmpty)
    }

    func testTheAnalyticsEnumsAreClosed() {
        XCTAssertEqual(BoardFacets.eventValue(.source, "analytics"), "analytics")
        XCTAssertEqual(BoardFacets.eventValue(.source, "typed by a person"), "other")
        XCTAssertEqual(BoardFacets.eventValue(.area, "desk"), "desk")
        XCTAssertEqual(BoardFacets.eventValue(.area, "anything"), "other")
        XCTAssertEqual(BoardFacets.eventValue(.tool, "claude"), "claude")
        XCTAssertEqual(BoardFacets.eventValue(.tool, "x"), "other")
        XCTAssertEqual(BoardFacets.eventValue(.needsYou, "needs_you"), "none")
        XCTAssertEqual(BoardFacets.eventSource(""), "unknown")
        XCTAssertEqual(BoardFacets.eventSource("analytics"), "analytics")
        XCTAssertEqual(BoardFacets.eventValue(.source, "papercut"), "papercut")
        XCTAssertEqual(BoardFacets.eventSource("papercut"), "papercut")
        XCTAssertEqual(BoardFacets.eventFacet(.needsYou), "needs_you")
    }

    /// The success criterion: choosing the analytics source keeps exactly the
    /// analytics cards in every row.
    func testComputeWithTheAnalyticsSourceKeepsExactlyThoseCards() {
        let state = openState()
        state.facets.toggle(facet: .source, value: "analytics")
        let visible = BoardVisible.compute(board: board, state: state)
        for column in BoardColumn.allCases {
            XCTAssertTrue(visible.cards(column).allSatisfy { $0.source == "analytics" },
                          column.rawValue)
        }
        XCTAssertEqual(visible.cards(.prep).map(\.id), ["a1"])
        XCTAssertEqual(visible.cards(.backlog).map(\.id), ["a2"])
        XCTAssertEqual(visible.cards(.inProgress).map(\.id), ["a3"])
        XCTAssertEqual(visible.cards(.done).map(\.id), ["a4"])
        XCTAssertTrue(visible.narrowed)
    }

    /// The success criterion: choosing the papercut source keeps exactly the
    /// papercut cards, each wearing the PAPERCUT badge.
    func testComputeWithThePapercutSourceKeepsExactlyThoseCards() {
        let state = openState()
        state.facets.toggle(facet: .source, value: "papercut")
        let visible = BoardVisible.compute(board: board, state: state)
        for column in BoardColumn.allCases {
            XCTAssertTrue(visible.cards(column).allSatisfy { $0.source == "papercut" },
                          column.rawValue)
            XCTAssertTrue(visible.cards(column).allSatisfy {
                BoardFacets.badge($0.source) == "PAPERCUT" }, column.rawValue)
        }
        XCTAssertEqual(visible.cards(.prep).map(\.id), ["p1"])
        XCTAssertEqual(visible.cards(.backlog).map(\.id), [])
        XCTAssertEqual(visible.cards(.inProgress).map(\.id), ["p2"])
        XCTAssertEqual(visible.cards(.done).map(\.id), [])
        XCTAssertTrue(visible.narrowed)
    }

    func testRemovingTheChipBringsEverythingBack() {
        let state = openState()
        state.facets.toggle(facet: .source, value: "analytics")
        state.facets.toggle(facet: .source, value: "analytics")
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.cards(.prep).count, 4)
        XCTAssertFalse(visible.narrowed)
    }

    func testTheSearchStillNarrowsInsideTheFilter() {
        let state = openState()
        state.facets.toggle(facet: .source, value: "workflow")
        state.query = "ab01"   // an owner card: the Filter drops it before the search
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.cards(.prep).map(\.id), [])
        state.query = "Card w1"
        XCTAssertEqual(BoardVisible.compute(board: board, state: state)
                        .cards(.prep).map(\.id), ["w1"])
    }

    func testACardTokenQueryBypassesTheFacets() {
        let state = openState()
        state.facets.toggle(facet: .source, value: "analytics")
        state.query = "#card ab01"
        let visible = BoardVisible.compute(board: board, state: state)
        XCTAssertEqual(visible.cards(.prep).map(\.id), ["ab01"])
    }

    func testTheMemoRecomputesWhenOnlyTheFacetsChange() {
        let state = openState()
        let slot = BoardVisible.Slot()
        slot.refresh(board: board, state: state)
        XCTAssertEqual(slot.value.cards(.prep).count, 4)
        state.facets.toggle(facet: .source, value: "analytics")
        slot.refresh(board: board, state: state)
        XCTAssertEqual(slot.value.cards(.prep).map(\.id), ["a1"])
    }

    func testTheSourceDecodesTolerantly() throws {
        let json = #"{"id":"x","project":"p","title":"t","column_name":"prep","source":"analytics"}"#
        let card = try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
        XCTAssertEqual(card.source, "analytics")
        let older = #"{"id":"x","project":"p","title":"t","column_name":"prep"}"#
        XCTAssertEqual(try JSONDecoder().decode(BoardCard.self, from: Data(older.utf8)).source, "")
    }
}
