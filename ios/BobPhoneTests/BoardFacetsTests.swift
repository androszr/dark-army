import XCTest
@testable import BobPhone

/// `BoardFacets` on the phone — the byte-equal copy of the Mac's rule — and
/// the Board tab's partition with the facet predicate beside the search.
final class BoardFacetsTests: XCTestCase {
    private func card(_ id: String, _ column: String, source: String = "",
                      kind: String = "", tool: String = "claude") -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.column = column
        card.title = "Card \(id)"
        card.source = source
        card.kind = kind
        card.tool = tool
        return card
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

    func testOrWithinAFacetAndAcrossFacets() {
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "analytics")
        XCTAssertTrue(BoardFacets.keeps(sel, source: "analytics", kind: "", area: "",
                                        tool: "claude", needsYou: false))
        XCTAssertFalse(BoardFacets.keeps(sel, source: "", kind: "", area: "",
                                         tool: "claude", needsYou: false))
        sel.toggle(facet: .needsYou, value: "needs_you")
        XCTAssertFalse(BoardFacets.keeps(sel, source: "analytics", kind: "", area: "",
                                         tool: "claude", needsYou: false))
        XCTAssertTrue(BoardFacets.keeps(sel, source: "analytics", kind: "", area: "",
                                        tool: "claude", needsYou: true))
    }

    /// The success criterion on the phone: the analytics source keeps exactly
    /// the analytics cards in every column.
    func testTheAnalyticsSourceKeepsExactlyThoseCardsInEveryColumn() {
        let cards = [
            card("o1", "prep", source: "owner"),
            card("a1", "prep", source: "analytics"),
            card("w1", "backlog", source: "workflow"),
            card("a2", "backlog", source: "analytics"),
            card("a3", "done", source: "analytics"),
            card("u1", "done", source: ""),
        ]
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "analytics")
        let visible = BoardVisibleCards<BoardCard>(
            columns: ["prep", "backlog", "in_progress", "done"],
            cards: { id in cards.filter { $0.column == id } },
            keepProject: { _ in true },
            keepSearch: { c in
                BoardSearch.matches(query: "", title: c.title, summary: c.summary,
                                    project: c.project, id: c.id)
                    && BoardFacets.keeps(sel, source: c.source, kind: c.kind,
                                         area: c.area, tool: c.tool, needsYou: false)
            })
        XCTAssertEqual(visible.visible(in: "prep").map(\.id), ["a1"])
        XCTAssertEqual(visible.visible(in: "backlog").map(\.id), ["a2"])
        XCTAssertEqual(visible.visible(in: "in_progress").map(\.id), [])
        XCTAssertEqual(visible.visible(in: "done").map(\.id), ["a3"])
        XCTAssertTrue(visible.anyVisible)
    }

    /// The success criterion on the phone: the papercut source keeps exactly
    /// the papercut cards in every column.
    func testThePapercutSourceKeepsExactlyThoseCardsInEveryColumn() {
        let cards = [
            card("o1", "prep", source: "owner"),
            card("p1", "prep", source: "papercut"),
            card("w1", "backlog", source: "workflow"),
            card("p2", "in_progress", source: "papercut"),
            card("a1", "done", source: "analytics"),
            card("p3", "done", source: "papercut"),
        ]
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "papercut")
        let visible = BoardVisibleCards<BoardCard>(
            columns: ["prep", "backlog", "in_progress", "done"],
            cards: { id in cards.filter { $0.column == id } },
            keepProject: { _ in true },
            keepSearch: { c in
                BoardSearch.matches(query: "", title: c.title, summary: c.summary,
                                    project: c.project, id: c.id)
                    && BoardFacets.keeps(sel, source: c.source, kind: c.kind,
                                         area: c.area, tool: c.tool, needsYou: false)
            })
        XCTAssertEqual(visible.visible(in: "prep").map(\.id), ["p1"])
        XCTAssertEqual(visible.visible(in: "backlog").map(\.id), [])
        XCTAssertEqual(visible.visible(in: "in_progress").map(\.id), ["p2"])
        XCTAssertEqual(visible.visible(in: "done").map(\.id), ["p3"])
        XCTAssertTrue(visible.anyVisible)
    }

    func testTheSourceDecodesTolerantly() throws {
        let json = #"{"id":"x","project":"p","title":"t","column_name":"prep","source":"workflow"}"#
        let decoded = try JSONDecoder().decode(BoardCard.self, from: Data(json.utf8))
        XCTAssertEqual(decoded.source, "workflow")
        let older = #"{"id":"x","project":"p","title":"t","column_name":"prep"}"#
        XCTAssertEqual(try JSONDecoder().decode(BoardCard.self, from: Data(older.utf8)).source, "")
    }

    func testTheChipsListTheChoicesAndTheEventWordsAreClosed() {
        var sel = BoardFacets.Selection()
        sel.toggle(facet: .source, value: "workflow")
        sel.toggle(facet: .tool, value: "codex")
        XCTAssertEqual(BoardFacets.chips(sel).map(\.label), ["Dark Army workflow", "Codex"])
        XCTAssertEqual(BoardFacets.eventValue(.source, "typed words"), "other")
        XCTAssertEqual(BoardFacets.eventValue(.source, "papercut"), "papercut")
        XCTAssertEqual(BoardFacets.eventValue(.tool, "grok"), "grok")
        XCTAssertEqual(BoardFacets.eventSource(""), "unknown")
    }
}
