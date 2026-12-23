import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The "Work in hand" card as the Mac draws it (`docs/comm-composer.md`,
/// *Work in hand*).
@MainActor
final class WorkInHandCardTests: XCTestCase {
    private func reading(_ title: String, at: Double = Date().timeIntervalSince1970,
                         needs: Int = 0) -> WorkInHandReading {
        let needRows = (0..<needs).map { i in
            "{\"title\":\"Push it \(i)?\",\"note\":\"Lead asks\",\"state\":\"needs\",\"press\":\"answer\",\"ask_id\":\"a\"}"
        }.joined(separator: ",")
        let json = """
            {"rev":"9a","at":\(at),"body":{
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

    private func env(_ work: WorkInHandReading?, linkDown: Bool = false,
                     entries: [CommChat.QueueEntry] = []) -> ChatCardEnv {
        ChatCardEnv(session: "s", speaker: "Chief Agent", entries: entries,
                    selection: CommTranscriptSelection(), openCard: { _ in },
                    live: { [] }, answer: { _, _ in "" },
                    work: work, linkDown: linkDown, visible: true)
    }

    private func host(_ env: ChatCardEnv, newest: Bool = true,
                      counts: [String: Int] = [:]) -> NSHostingView<some View> {
        let view = NSHostingView(rootView: WorkInHandCard(
            env: env, counts: counts, newest: newest,
            turnAt: Date().timeIntervalSince1970).frame(width: 560))
        view.layoutSubtreeIfNeeded()
        return view
    }

    private func height(_ env: ChatCardEnv, newest: Bool = true) -> CGFloat {
        host(env, newest: newest).fittingSize.height
    }

    func testALongNameDrawsWhole() {
        let long = String(repeating: "A long card name. ", count: 9)
        XCTAssertGreaterThanOrEqual(long.count, 160)
        XCTAssertGreaterThan(height(env(reading(long))), height(env(reading("Short"))) + 14)
    }

    func testTheOnlyButtonsAreOpenAnswerAndOpenTheBoard() {
        let words = WorkInHandCard.buttonWords(reading("A", needs: 2).body)
        XCTAssertEqual(Set(words), ["Open", "Answer", "Open the board"])
    }

    func testThereIsNoScrollViewInside() {
        func scrolls(_ view: NSView) -> Bool {
            view is NSScrollView || view.subviews.contains(where: scrolls)
        }
        XCTAssertFalse(scrolls(host(env(reading("A", needs: 1)))))
    }

    func testNothingMovesUnderReduceMotion() {
        XCTAssertFalse(WorkInHandCard.pulses(live: true, visible: true, reduceMotion: true))
        XCTAssertNil(WorkInHandCard.fade(reduceMotion: true))
        XCTAssertFalse(WorkInHandCard.pulses(live: true, visible: false, reduceMotion: false))
        XCTAssertTrue(WorkInHandCard.pulses(live: true, visible: true, reduceMotion: false))
    }

    func testAnOlderCardFoldsAndIsShorter() {
        let e = env(reading("A", needs: 2))
        XCTAssertLessThan(height(e, newest: false), height(e) / 2)
    }

    func testNotReachingIsSaidOnlyWhenTheLinkIsDown() {
        XCTAssertNil(WorkInHandCard.linkNote(newest: true, linkDown: false))
        XCTAssertNil(WorkInHandCard.linkNote(newest: false, linkDown: true))
        XCTAssertEqual(WorkInHandCard.linkNote(newest: true, linkDown: true),
                       WorkInHand.notReaching)
    }

    func testAnswerTakesTheQueueItemById() {
        let options = [CommChat.ShapeOption(label: "Yes")]
        let entry = CommChat.QueueEntry(id: "a", who: "Lead", question: "Push?", options: options)
        let parts = CommChat.QueueEntry(id: "b", who: "Lead", question: "Two?", options: options,
                                        parts: 2)
        XCTAssertEqual(WorkInHandCard.entry(for: "a", among: [entry, parts])?.id, "a")
        XCTAssertNil(WorkInHandCard.entry(for: "b", among: [entry, parts]))
        XCTAssertNil(WorkInHandCard.entry(for: "z", among: [entry]))
    }

    func testTheOutlineIsUrgentOnlyWhileSomethingNeedsYou() {
        XCTAssertTrue(WorkInHandCard.urgent(reading("A", needs: 1).body, newest: true))
        XCTAssertFalse(WorkInHandCard.urgent(reading("A").body, newest: true))
        XCTAssertFalse(WorkInHandCard.urgent(reading("A", needs: 1).body, newest: false))
    }

    func testAReaderAboveStaysWhenTheCardGrowsAndFolds() {
        let held = CommChat.BottomSpot(height: 2000, gap: 900, frame: 600)
        let grown = CommChat.BottomSpot(height: 2300, gap: 1200, frame: 600)
        let folded = CommChat.BottomSpot(height: 1700, gap: 600, frame: 600)
        XCTAssertEqual(CommChat.bottomStep(old: held, new: grown, following: false), .stay)
        XCTAssertEqual(CommChat.bottomStep(old: grown, new: folded, following: false), .stay)
        XCTAssertEqual(CommChat.bottomStep(old: held, new: grown, following: true), .follow)
    }

    func testAPageCarriesTheWorkAndTheNewestMarkIsFound() {
        let page = CommChatPage(json: [
            "work": ["rev": "1f", "at": 60, "body": ["counts": ["queued": 2]]],
            "turns": [
                ["seq": 1, "kind": "agent", "text": "a", "shape": ["kind": "work", "above": ""]],
                ["seq": 3, "kind": "agent", "text": "b",
                 "shape": ["kind": "work", "counts": ["queued": 4]]],
            ]])
        XCTAssertEqual(page.work?.rev, "1f")
        XCTAssertEqual(page.turns[1].shape?.counts, ["queued": 4])
        XCTAssertEqual(CommChat.newestWork(in: CommChat.chatBubbles(page.turns)), 3)
    }

    func testALaterBriefingQuestionKeepsTheWorkCardsAnswer() {
        let ask = CommChat.QueueEntry(id: "a", who: "Lead", question: "Push it?",
                                      options: [CommChat.ShapeOption(label: "Yes", detail: "")],
                                      parts: 0)
        func bubble(_ id: Int, _ json: String) -> CommChat.Bubble {
            let turn = try! JSONDecoder().decode(CommChat.Shape.self, from: Data(json.utf8))
            return CommChat.chatBubbles([CommChat.Turn(seq: id, kind: "agent", ts: 1, text: "x",
                                                       tool: "", brief: "", shape: turn)])[0]
        }
        let work = bubble(1, "{\"kind\":\"work\"}")
        let later = bubble(2, "{\"kind\":\"briefing\",\"rows\":[{\"mark\":\"\u{2753}\",\"who\":\"Lead\"}]}")
        let bubbles = [work, later]
        let kept = ChatCardEnv.entries(for: work.shape!, all: [ask], after: 1, in: bubbles)
        XCTAssertNotNil(WorkInHandCard.entry(for: "a", among: kept))
        let question = bubble(1, "{\"kind\":\"question\"}")
        XCTAssertTrue(ChatCardEnv.entries(for: question.shape!, all: [ask], after: 1,
                                          in: bubbles).isEmpty)
        XCTAssertGreaterThan(height(env(reading("A", needs: 1), entries: kept)), 0)
    }

    func testLiveEndsTwoMinutesAfterTheLastReading() {
        let held = reading("A", at: 1000)
        XCTAssertTrue(WorkInHandCard.shownLive(held, newest: true, linkDown: false, now: 1060))
        XCTAssertFalse(WorkInHandCard.shownLive(held, newest: true, linkDown: false, now: 1200))
        XCTAssertFalse(WorkInHandCard.shownLive(held, newest: true, linkDown: true, now: 1060))
        XCTAssertFalse(WorkInHandCard.shownLive(nil, newest: true, linkDown: false, now: 1060))
    }

}
