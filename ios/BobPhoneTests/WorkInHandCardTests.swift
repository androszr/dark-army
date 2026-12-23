import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The "Work in hand" card as the phone draws it (`docs/comm-composer.md`,
/// *Work in hand*).
@MainActor
final class WorkInHandCardTests: XCTestCase {
    private func reading(_ title: String, needs: Int = 0) -> WorkInHandReading {
        let needRows = (0..<needs).map { i in
            "{\"title\":\"Push it \(i)?\",\"state\":\"needs\",\"press\":\"answer\",\"ask_id\":\"a\"}"
        }.joined(separator: ",")
        let json = """
            {"rev":"9a","at":\(Date().timeIntervalSince1970),"body":{
             "counts":{"needs":\(needs),"building":1,"held":1,"slots":4,"queued":6},
             "needs":[\(needRows)],
             "building":[{"title":"\(title)","card_id":"c1","state":"building","who":"Bravo","press":"open"}],
             "free":3,
             "queue":[{"title":"Waits for a free slot","unblocks":0,"count":6,"rows":[
               {"title":"Next card","card_id":"c2","press":"open"}]}],
             "queue_more":5}}
            """
        let object = try! JSONSerialization.jsonObject(with: Data(json.utf8))
        return WorkInHand.merged(WorkInHand.payload(fromJSON: object), into: nil)!
    }

    private func card(_ work: WorkInHandReading, newest: Bool = true) -> WorkInHandCard {
        WorkInHandCard(reading: work, counts: [:], newest: newest,
                       turnAt: Date().timeIntervalSince1970, linkDown: false,
                       entries: [], session: "s", openCard: { _ in }, openSession: { _ in },
                       openBoard: {}, live: { [] }, answer: { _, _ in "" })
    }

    private func size(_ view: some View) -> CGSize {
        let host = UIHostingController(rootView: view)
        return host.sizeThatFits(in: CGSize(width: 358, height: 4000))
    }

    func testALongNameDrawsWholeAtTheLargestTextSize() {
        let long = String(repeating: "A long card name. ", count: 9)
        XCTAssertGreaterThan(size(card(reading(long))).height,
                             size(card(reading("Short"))).height + 16)
        XCTAssertGreaterThan(
            size(card(reading(long)).environment(\.dynamicTypeSize, .accessibility5)).height,
            size(card(reading(long))).height)
    }

    func testTheOnlyButtonsAreOpenAnswerAndOpenTheBoard() {
        XCTAssertEqual(Set(WorkInHandCard.buttonWords(reading("A", needs: 2).body)),
                       ["Open", "Answer", "Open the board"])
    }

    func testTargetsAreAtLeastFortyFourPoints() {
        XCTAssertGreaterThanOrEqual(WorkInHandCard.minTarget, 44)
    }

    func testNothingMovesUnderReduceMotion() {
        XCTAssertFalse(WorkInHandCard.pulses(live: true, reduceMotion: true))
        XCTAssertNil(WorkInHandCard.fade(reduceMotion: true))
        XCTAssertTrue(WorkInHandCard.pulses(live: true, reduceMotion: false))
    }

    func testAnOlderCardFoldsAndIsShorter() {
        XCTAssertLessThan(size(card(reading("A", needs: 2), newest: false)).height,
                          size(card(reading("A", needs: 2))).height / 2)
    }

    func testThereIsNoScrollViewInside() {
        let host = UIHostingController(rootView: card(reading("A", needs: 1)))
        host.view.frame = CGRect(x: 0, y: 0, width: 358, height: 900)
        host.view.layoutIfNeeded()
        func scrolls(_ view: UIView) -> Bool {
            view is UIScrollView || view.subviews.contains(where: scrolls)
        }
        XCTAssertFalse(scrolls(host.view))
    }

    func testAnswerTakesTheQueueItemByIdAndTheOutlineFollowsNeeds() {
        let entry = CommChat.QueueEntry(id: "a", who: "Lead", question: "Push?",
                                        options: [CommChat.ShapeOption(label: "Yes")])
        XCTAssertEqual(WorkInHandCard.entry(for: "a", among: [entry])?.id, "a")
        XCTAssertNil(WorkInHandCard.entry(for: "z", among: [entry]))
        XCTAssertTrue(WorkInHandCard.urgent(reading("A", needs: 1).body, newest: true))
        XCTAssertFalse(WorkInHandCard.urgent(reading("A").body, newest: true))
    }

    func testAPageCarriesTheWork() throws {
        let page = try JSONDecoder().decode(ConversationPage.self, from: Data("""
            {"available": true, "work": {"rev": "1f", "at": 60, "body": {"counts": {"queued": 2}}},
             "turns": [{"seq": 3, "kind": "agent", "text": "b",
                        "shape": {"kind": "work", "counts": {"queued": 4}}}]}
            """.utf8))
        XCTAssertEqual(page.work?.rev, "1f")
        XCTAssertEqual(page.turns[0].shape?.counts, ["queued": 4])
    }

    func testAReaderAboveStaysWhenTheCardGrowsAndFolds() {
        let held = CommChat.BottomSpot(height: 2000, gap: 900, frame: 600)
        let grown = CommChat.BottomSpot(height: 2300, gap: 1200, frame: 600)
        XCTAssertEqual(CommChat.bottomStep(old: held, new: grown, following: false), .stay)
        XCTAssertEqual(CommChat.bottomStep(old: grown, new: held, following: false), .stay)
    }
}
