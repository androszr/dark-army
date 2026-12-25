import SwiftUI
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

    func testASilentMacIsSaidAsLastHeard() {
        XCTAssertEqual(ChatPageRules.lastHeard(PillRule.ageWords(asOf: 1000, now: 1720)),
                       "Last heard 12 min ago")
        XCTAssertEqual(ChatPageRules.lastHeard(PillRule.ageWords(asOf: 0, now: 1720)),
                       "Not answering")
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

/// Words the Mac refused keep a page, and a several-part pick starts unfilled.
@MainActor
final class RefusedWordsPageTests: XCTestCase {
    private func shows(sentTo: String, session: String, holds: Bool, home: String?,
                       page: String) -> Bool {
        ChatPageRules.showsMessage(sentTo: sentTo, session: session, holdsWords: holds,
                                   home: home, page: page,
                                   pages: page == "chief" ? ["chief"] : ["lead:", "lead:b"])
    }

    func testRefusedWordsFollowTheirPageAcrossSessions() {
        XCTAssertTrue(shows(sentTo: "old", session: "new", holds: true, home: "chief", page: "chief"))
        XCTAssertFalse(shows(sentTo: "old", session: "new", holds: false, home: "chief", page: "chief"))
        XCTAssertTrue(shows(sentTo: "old", session: "new", holds: true, home: "lead:b", page: "lead:b"))
        XCTAssertFalse(shows(sentTo: "old", session: "new", holds: true, home: "lead:b", page: "lead:"))
        // A closed lead tab's words go to the main lead's page.
        XCTAssertTrue(shows(sentTo: "old", session: "new", holds: true, home: "lead:gone", page: "lead:"))
        XCTAssertFalse(shows(sentTo: "old", session: "new", holds: true, home: nil, page: "lead:"))
    }

    func testAnOldRefusedMessageStaysOnTheListAndOffThePill() {
        var old = Receipt(id: "typed", action: PhoneActions.terminalInput, scope: "s",
                          fields: ["session_id": "s", "text": "keep me"],
                          effect: .rowGone(sessionId: "s"), pairingToken: "p")
        old.state = .refused
        old.createdAt = 0
        XCTAssertEqual(ReceiptLedger.listRows(in: [old], now: 100_000).map(\.id), ["typed"])
        XCTAssertTrue(ReceiptLedger.queueRows(in: [old], now: 100_000).isEmpty)
    }

    func testAPickThenSendOptionIsNotFilledBeforeAPick() {
        let options = [LookOption(id: "0", label: "A", detail: "", recommended: true)]
        XCTAssertEqual(LookOptionButton.look(of: options[0], in: options, chosen: nil,
                                             pickFirst: true), .plain)
        XCTAssertEqual(LookOptionButton.look(of: options[0], in: options, chosen: nil), .filled)
    }

    func testTheChiefsLabelSharesHisRowOnAWidePhone() {
        func height(_ width: CGFloat) -> CGFloat {
            let bar = LookTopBar(
                lead: .menu({}), title: "Chief Agent", detail: "Waiting for you",
                pill: LookPill(kind: .needsYou(1)) {},
                face: LookTopFace(slug: "chief", state: .needsYou))
            return UIHostingController(rootView: bar)
                .sizeThatFits(in: CGSize(width: width, height: 800)).height
        }
        XCTAssertEqual(height(402), height(1000), accuracy: 0.5)
        XCTAssertEqual(height(440), height(1000), accuracy: 0.5)
        XCTAssertEqual(height(393), height(1000), accuracy: 0.5)
        // Too narrow for one row: the label goes under and the name stays
        // on its one line (54 for the row, 8, and the label).
        XCTAssertLessThan(height(375), 115)
    }
}
