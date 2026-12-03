import XCTest
@testable import BobPhone

final class ListSearchTests: XCTestCase {
    func testEmptyAndBlankQueriesMatchEverything() {
        XCTAssertTrue(ListSearch.matches(query: "", fields: ["anything"]))
        XCTAssertTrue(ListSearch.matches(query: "   ", fields: []))
        XCTAssertFalse(ListSearch.isSearching("  "))
    }

    func testMatchesAnyShownFieldCaseInsensitively() {
        let fields = ["Vex", "dark-army", "waiting"]
        XCTAssertTrue(ListSearch.matches(query: "VEX", fields: fields))
        XCTAssertTrue(ListSearch.matches(query: " dark ", fields: fields))
        XCTAssertTrue(ListSearch.matches(query: "wait", fields: fields))
        XCTAssertFalse(ListSearch.matches(query: "zzqx", fields: fields))
    }

    func testDiacriticsFold() {
        XCTAssertTrue(ListSearch.matches(query: "cafe", fields: ["café"]))
    }

    func testFilterKeepsOrderAndSaysWhenNothingMatches() {
        let rows = ["alpha", "beta", "alphabet"]
        XCTAssertEqual(ListSearch.filter(rows, query: "alpha") { [$0] },
                       ["alpha", "alphabet"])
        XCTAssertEqual(ListSearch.filter(rows, query: "") { [$0] }, rows)
        XCTAssertTrue(ListSearch.filter(rows, query: "zzqx") { [$0] }.isEmpty)
        XCTAssertEqual(ListSearch.noMatchLine(query: " zzqx "),
                       "“zzqx” matches nothing in this list.")
    }

    func testNeedsYouHapticOnlyOnARiseFromASeenCount() {
        XCTAssertFalse(NeedsYouHaptic.rises(previous: nil, current: 4))
        XCTAssertFalse(NeedsYouHaptic.rises(previous: 2, current: 2))
        XCTAssertFalse(NeedsYouHaptic.rises(previous: 3, current: 1))
        XCTAssertTrue(NeedsYouHaptic.rises(previous: 0, current: 1))
    }

    func testBoardSearchFindsACardByIdPrefix() {
        XCTAssertTrue(BoardSearch.matches(query: "#4C78", title: "t", summary: "",
                                          project: "p", id: "4c7814f0"))
        XCTAssertFalse(BoardSearch.matches(query: "#7814", title: "t", summary: "",
                                           project: "p", id: "4c7814f0"))
        XCTAssertTrue(BoardSearch.matches(query: "#", title: "t", summary: "",
                                          project: "p", id: "x"))
    }

    func testIdQueryAcceptsCardWordAndFallsBackToTitles() {
        XCTAssertTrue(BoardSearch.matches(query: "#card 4c78", title: "t", summary: "",
                                          project: "p", id: "4c7814f0"))
        // `#123` is not an id here, so it still finds a title that says it.
        XCTAssertTrue(BoardSearch.matches(query: "#123", title: "Fix #123 crash",
                                          summary: "", project: "p", id: "ffff"))
        // Not hex: an ordinary words query.
        XCTAssertNil(BoardSearch.idPrefix("#nope"))
        XCTAssertTrue(BoardSearch.matches(query: "#nope", title: "see #nope",
                                          summary: "", project: "p", id: "ffff"))
        XCTAssertFalse(BoardSearch.matches(query: "#abc", title: "t", summary: "",
                                           project: "p", id: "ffff"))
        XCTAssertTrue(BoardSearch.noMatchLine(query: "#abc").contains("no title"))
    }
}
