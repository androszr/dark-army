import XCTest
@testable import BobPhone

/// The one message field's decisions (`MessageFieldRules`): the round button,
/// the words around the field, the plus menu, the lines and the count.
final class MessageFieldRulesTests: XCTestCase {
    private typealias R = MessageFieldRules

    func testTheRoundButton() {
        func b(_ words: Bool, _ picture: Bool, _ status: String, _ listening: Bool = false) -> R.Round {
            R.button(hasWords: words, hasPicture: picture, status: status, listening: listening)
        }
        XCTAssertEqual(b(true, false, "thinking"), .send)
        XCTAssertEqual(b(false, true, "ready"), .send)
        XCTAssertEqual(b(false, false, "thinking"), .stop)
        XCTAssertEqual(b(false, false, "ready"), .talk)
        XCTAssertEqual(b(true, false, "ready", true), .stopDictating)
        XCTAssertEqual(b(false, false, "off"), .send)
        XCTAssertFalse(R.canSend(hasWords: true, hasPicture: false, status: "starting",
                                 length: 3, uploading: false))
        XCTAssertFalse(R.canSend(hasWords: true, hasPicture: false, status: "ready",
                                 length: 3, uploading: true))
        XCTAssertNotNil(R.blockedReason(length: 2001, uploading: false))
    }

    func testThePlaceholders() {
        func p(_ chief: Bool, _ status: String, question: Bool = false, silent: Bool = false) -> String {
            R.placeholder(name: "Alpha", chief: chief, status: status,
                          questionOpen: question, macSilent: silent)
        }
        XCTAssertEqual(p(true, "ready"), "Message or hold to talk")
        XCTAssertEqual(p(false, "ready"), "Message Alpha")
        XCTAssertEqual(p(true, "starting"), "Message Alpha")
        XCTAssertEqual(p(false, "off"), "Alpha is off")
        XCTAssertEqual(p(false, "ended"), "Alpha is ended")
        XCTAssertEqual(p(false, "ready", question: true), CommChat.ownWordsPlaceholder)
        XCTAssertEqual(p(true, "ready", question: true, silent: true), "Will send when your Mac is back")
    }

    func testTheMenuAndThePhrases() {
        let empty = R.menu(chief: true, draftEmpty: true)
        let full = R.menu(chief: true, draftEmpty: false)
        func fills(_ rows: [R.Row]) -> Int {
            rows.filter { if case .phrase(_, _, true) = $0 { return true }; return false }.count
        }
        XCTAssertEqual(fills(empty), 1, "Fix it is offered on an empty field")
        XCTAssertEqual(fills(full), 0, "and only there")
        XCTAssertEqual(Array(empty.suffix(6)),
                       [.divider, .addPhoto, .takePicture, .newCard, .divider, .clearChat])
        XCTAssertEqual(R.menu(chief: false, draftEmpty: true).first,
                       .phrase(label: "Needs me", line: "What needs me right now?", fills: false))
        XCTAssertTrue(R.isPhrase("Proceed with your recommendation."))
        XCTAssertFalse(R.isPhrase("Proceed with your recommendation, but slowly."))
    }

    func testTheLinesAndTheCount() {
        func n(_ available: Double, focused: Bool = true, draft: Bool = true,
               ax: Bool = false, full: Bool = false, height: Double = 22) -> Int {
            R.lines(focused: focused, hasDraft: draft, accessibility: ax, full: full,
                    available: available, lineHeight: height, extra: 0)
        }
        XCTAssertEqual(n(347), 8)
        XCTAssertEqual(n(270), 4)
        XCTAssertEqual(n(347, focused: false), 3)
        XCTAssertEqual(n(347, focused: false, draft: false), 1)
        XCTAssertEqual(n(347, ax: true, height: 53), 4)
        XCTAssertEqual(n(347, full: true), 15)
        XCTAssertEqual(R.count(length: 30, lines: 3, shown: 8), "")
        XCTAssertEqual(R.count(length: 500, lines: 12, shown: 8), "500")
        XCTAssertEqual(R.count(length: 1600, lines: 3, shown: 8), "1,600 / 2,000")
    }
}
