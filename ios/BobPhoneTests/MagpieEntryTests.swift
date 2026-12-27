import XCTest
@testable import BobPhone

final class MagpieEntryTests: XCTestCase {
    func testTheFieldSaysWhichOfTheTwoItWillDo() {
        let cases: [(String, MagpieEntry.Kind)] = [
            ("", .nothing), ("   ", .nothing),
            ("https://example.com/a", .link), ("  http://example.com  ", .link),
            ("example.com", .nearlyLink), ("example.com/a", .nearlyLink),
            ("example.com/http-guide", .nearlyLink), ("www.httpbin.org", .nearlyLink),
            ("docs.python.org/3/library/http.client.html", .nearlyLink),
            ("https://", .nearlyLink), ("ftp://example.com/x", .nearlyLink),
            ("what did we decide about the widget.", .question),
            ("why", .question), ("widgets.", .question),
            ("read https://example.com for me", .question),
        ]
        for (text, kind) in cases {
            XCTAssertEqual(MagpieEntry.kind(text), kind, text)
        }
        XCTAssertEqual(MagpieEntry.line(.link), "Magpie reads this link")
        XCTAssertEqual(MagpieEntry.line(.question),
                       "Magpie answers from your notes. This uses Claude.")
        XCTAssertEqual(MagpieEntry.line(.nearlyLink),
                       "This looks like a link. Start it with https:// to send it.")
        XCTAssertEqual(MagpieEntry.verb(.link), "Send the link")
        XCTAssertEqual(MagpieEntry.verb(.question), "Ask")
    }

    func testAQuestionIsCappedAndCountedNearTheEnd() {
        XCTAssertFalse(MagpieEntry.tooLong(String(repeating: "a", count: 2000)))
        XCTAssertTrue(MagpieEntry.tooLong(String(repeating: "a", count: 2001)))
        XCTAssertEqual(MagpieEntry.counter("short"), "")
        XCTAssertEqual(MagpieEntry.counter(String(repeating: "a", count: 1900)), "1900 / 2000")
        let long = "why " + String(repeating: "a", count: 2000)
        XCTAssertEqual(MagpieEntry.line(for: long), "Too long to send: 2,000 characters at most.")
        // The cap is the question's: a long web link still goes.
        let link = "https://example.com/" + String(repeating: "a", count: 2000)
        XCTAssertFalse(MagpieEntry.tooLong(link))
        XCTAssertEqual(MagpieEntry.line(for: link), "Magpie reads this link")
    }

    func testTheBusyWordsLeaveWhenTheAnswerIsIn() {
        XCTAssertEqual(MagpieEntry.keptNote(MagpieEntry.busyLine, running: false), "")
        XCTAssertEqual(MagpieEntry.keptNote(MagpieEntry.busyLine, running: true), MagpieEntry.busyLine)
        XCTAssertEqual(MagpieEntry.keptNote("Magpie is not installed", running: false),
                       "Magpie is not installed")
    }

    func testPasteFillsOnlyAnEmptyFieldAndOnlyWithAWebLink() {
        XCTAssertEqual(MagpieEntry.pasted(" https://example.com/a\n", into: ""), "https://example.com/a")
        XCTAssertNil(MagpieEntry.pasted("https://example.com/a", into: "what did we"))
        XCTAssertNil(MagpieEntry.pasted("mailto:a@example.com", into: ""))
        XCTAssertNil(MagpieEntry.pasted("some copied words", into: ""))
        XCTAssertNil(MagpieEntry.pasted(nil, into: ""))
    }

    func testEverySentWebLinkOpensAndNothingElseDoes() {
        XCTAssertEqual(MagpieEntry.page("https://example.com/a")?.absoluteString,
                       "https://example.com/a")
        XCTAssertNil(MagpieEntry.page("javascript:alert(1)"))
    }

    func testASourceOpensOnlyOnOneExactTitle() {
        let recent = [(title: "A post", url: "https://example.com/a"),
                      (title: "A post", url: "https://example.com/a"),
                      (title: "Twice", url: "https://example.com/1"),
                      (title: "Twice", url: "https://example.com/2")]
        XCTAssertEqual(MagpieEntry.match(source: "A post", recent: recent),
                       "https://example.com/a")
        XCTAssertNil(MagpieEntry.match(source: "Twice", recent: recent))
        XCTAssertNil(MagpieEntry.match(source: "A pos", recent: recent))
        XCTAssertNil(MagpieEntry.match(source: "", recent: recent))
    }
}
