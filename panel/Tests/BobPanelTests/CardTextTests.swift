import XCTest
@testable import BobPanel

final class CardTextTests: XCTestCase {
    func testLabelledLines() throws {
        let a = try XCTUnwrap(CardText.labelled("VERDICT: SHIP"))
        XCTAssertEqual(a.label, "VERDICT")
        XCTAssertEqual(a.value, "SHIP")
        let b = try XCTUnwrap(CardText.labelled("**Asked:** fix the thing"))
        XCTAssertEqual(b.label, "Asked")
        XCTAssertEqual(b.value, "fix the thing")
        XCTAssertNil(CardText.labelled("https://example.com"))
        XCTAssertNil(CardText.labelled("- Item: value"))
        XCTAssertNil(CardText.labelled("this is prose, with a colon: inside"))
        XCTAssertNil(CardText.labelled("a:b"))
    }

    func testSeparatedGivesEachFieldItsOwnBlock() {
        let src = "**Asked:** a\n**Changed:**\n- x\n- y\n**Verified:** ok"
        XCTAssertEqual(CardText.separated(src),
                       "**Asked:** a\n\n**Changed:**\n\n- x\n- y\n\n**Verified:** ok")
    }

    func testSeparatedLeavesFencedCodeAlone() {
        let src = "```\nKey: v\nOther: w\n```"
        XCTAssertEqual(CardText.separated(src), src)
    }

    func testPartsSplitFieldsFromMarkdown() {
        let msg = "VERDICT: SHIP\nIntent: tidy\nDoor: two-way\n\nReview findings:\n- one\n- two"
        XCTAssertEqual(CardText.parts(msg), [
            .fields([.init(label: "VERDICT", value: "SHIP"),
                     .init(label: "Intent", value: "tidy"),
                     .init(label: "Door", value: "two-way")]),
            .markdown("Review findings:\n- one\n- two"),
        ])
    }

    func testPlainMessageIsOneMarkdownPart() {
        XCTAssertEqual(CardText.parts("just words"), [.markdown("just words")])
        XCTAssertEqual(CardText.parts(""), [])
    }
}
