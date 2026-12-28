import SwiftUI
import XCTest
@testable import BobPanel

/// Reopening a finished card asks what should change: the shared rule, the
/// tolerant decode, and the draft that survives a refused send.
@MainActor
final class AnotherPassTests: XCTestCase {
    func testTheButtonSaysWhetherWordsGo() {
        XCTAssertEqual(AnotherPass.button(text: "", column: "done"), "Skip and reopen")
        XCTAssertEqual(AnotherPass.button(text: "  \n ", column: "done"), "Skip and reopen")
        XCTAssertEqual(AnotherPass.button(text: "Bigger", column: "done"), "Reopen")
        XCTAssertEqual(AnotherPass.button(text: "", column: "backlog"), "Save")
        XCTAssertEqual(AnotherPass.button(text: "Bigger", column: "prep"), "Save")
    }

    func testFieldsAreEmptyForASkipAndCarryWordsOtherwise() {
        XCTAssertEqual(AnotherPass.fields(text: "", stored: ""), [:])
        XCTAssertEqual(AnotherPass.fields(text: " same ", stored: "same"), [:])
        XCTAssertEqual(AnotherPass.fields(text: "a\r\nb", stored: ""),
                       ["change_request": "a\nb"])
        XCTAssertEqual(AnotherPass.fields(text: "", stored: "old"),
                       ["change_request": ""])
        XCTAssertEqual(AnotherPass.moveFields(to: "backlog", text: "", stored: ""),
                       ["column_name": "backlog"])
    }

    func testOnlyLeavingDoneForPrepOrBacklogAsks() {
        let columns = ["prep", "backlog", "in_progress", "done"]
        for from in columns {
            for to in columns {
                XCTAssertEqual(AnotherPass.asks(from: from, to: to),
                               from == "done" && (to == "prep" || to == "backlog"),
                               "\(from) -> \(to)")
            }
        }
    }

    func testTheLimitCountsScalarsAsTheDaemonDoes() {
        XCTAssertFalse(AnotherPass.over(String(repeating: "x", count: 3900)))
        XCTAssertTrue(AnotherPass.over(String(repeating: "x", count: 3901)))
        XCTAssertTrue(AnotherPass.over(String(repeating: "e\u{301}", count: 1951)))
        XCTAssertNil(AnotherPass.tooLong(String(repeating: "x", count: 3900)))
        XCTAssertEqual(AnotherPass.tooLong(String(repeating: "x", count: 3901)),
                       "1 character too long. The most is 3900.")
        XCTAssertEqual(AnotherPass.tooLong(String(repeating: "x", count: 3912)),
                       "12 characters too long. The most is 3900.")
        XCTAssertEqual(AnotherPass.cleaned("a\u{0}b\tc"), "a b c")
    }

    func testADraftGivesWayToNewerStoredWords() {
        let draft = AnotherPass.Draft(text: "typed", over: "old")
        XCTAssertEqual(AnotherPass.prefill(draft: draft, stored: "old"), "typed")
        XCTAssertEqual(AnotherPass.prefill(draft: draft, stored: "newer"), "newer")
        XCTAssertEqual(AnotherPass.prefill(draft: draft, stored: ""), "")
        XCTAssertEqual(AnotherPass.prefill(draft: nil, stored: "old"), "old")
    }

    func testAfterASavedEditTheNextEditOpensOnTheWaitingWords() {
        let typed = AnotherPass.Draft(text: " newer ", over: "old")
        let kept = AnotherPass.settled(draft: typed, stored: "newer", done: false)
        XCTAssertNil(kept)
        XCTAssertEqual(AnotherPass.prefill(draft: kept, stored: "newer"), "newer")
    }

    func testWordsMovingUnderAnOpenBoxReplaceTheDraft() {
        let typed = AnotherPass.Draft(text: "typed", over: "old")
        XCTAssertEqual(
            AnotherPass.settled(draft: typed, stored: "theirs", done: false),
            AnotherPass.Draft(text: "theirs", over: "theirs"))
        XCTAssertNotNil(
            AnotherPass.settled(draft: typed, stored: "typed", done: true))
    }

    func testLongWaitingWordsStayBounded() {
        func height(_ words: String) -> CGFloat {
            NSHostingView(rootView: WaitingWords(words: words).frame(width: 400))
                .fittingSize.height
        }
        let long = String(repeating: "a line\n", count: 140)
        XCTAssertLessThan(height("one line"), height(long))
        XCTAssertEqual(height(long), height(long + long), accuracy: 0.5)
        XCTAssertLessThan(height(long), 150)
    }

    func testACardWithoutTheKeyDecodesEmpty() throws {
        let bare = try JSONDecoder().decode(BoardCard.self, from: Data("{}".utf8))
        XCTAssertEqual(bare.changeRequest, "")
        let asked = try JSONDecoder().decode(
            BoardCard.self, from: Data(#"{"change_request":"Bigger"}"#.utf8))
        XCTAssertEqual(asked.changeRequest, "Bigger")
    }

    private func card() -> BoardCard {
        var card = BoardCard()
        card.id = "c1"
        card.column = BoardColumn.done.rawValue
        return card
    }

    func testAskingDisarmsAndTheAskGoesAwayWithAPress() {
        let state = BoardState()
        state.armClearDone(scope: BulkClearDoneScope(board: Board()), at: .foot)
        state.askReopen(card())
        XCTAssertEqual(state.reopenAsk, "c1")
        XCTAssertEqual(state.clearDoneGate, .idle)
        state.disarm()
        XCTAssertNil(state.reopenAsk)
    }

    func testARefusedSendKeepsTheDraftAndLeavesTheAskOpen() throws {
        XCTAssertTrue(URLProtocol.registerClass(AnotherPassRefusal.self))
        defer { URLProtocol.unregisterClass(AnotherPassRefusal.self) }
        let state = BoardState()
        let client = DaemonClient()
        state.askReopen(card())
        let draft = AnotherPass.Draft(text: "Bigger", over: "")
        state.reopenDrafts["c1"] = draft
        state.sendChangeRequest(card(), text: "Bigger", client: client)
        PumpWait.until(timeout: 5) { state.refusals["c1"] == "a merge is running" }
        XCTAssertEqual(state.refusals["c1"], "a merge is running")
        XCTAssertEqual(state.reopenAsk, "c1")
        XCTAssertEqual(state.reopenDrafts["c1"], draft)
    }
}

private final class AnotherPassRefusal: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let post = request.httpMethod == "POST"
        let response = HTTPURLResponse(url: request.url!, statusCode: post ? 409 : 503,
                                       httpVersion: "HTTP/1.1", headerFields: [:])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(
            (post ? #"{"ok":false,"detail":"a merge is running"}"# : "{}").utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}
