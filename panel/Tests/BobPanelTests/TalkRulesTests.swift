import XCTest
@testable import BobPanel

final class TalkRulesTests: XCTestCase {
    private func turn(_ seq: Int, _ kind: String, _ text: String) -> CommChat.Turn {
        CommChat.Turn(seq: seq, kind: kind, ts: 0, text: text)
    }

    // MARK: next

    func testPressWhileListeningIsNoOpAutorepeat() {
        XCTAssertEqual(TalkRules.next(.listening, .pressed), .listening)
    }

    func testPressFromABubbleStartsListening() {
        XCTAssertEqual(TalkRules.next(.reply, .pressed), .listening)
    }

    func testReleaseWithNoWordsIsEmpty() {
        XCTAssertEqual(TalkRules.next(.listening, .released(heard: false)), .empty)
    }

    func testReleaseWithWordsSends() {
        XCTAssertEqual(TalkRules.next(.listening, .released(heard: true)), .sending)
    }

    func testStrayReleaseChangesNothing() {
        XCTAssertEqual(TalkRules.next(.reply, .released(heard: true)), .reply)
    }

    func testOffOpensOnce() {
        XCTAssertEqual(TalkRules.decision(status: "off", rowSeen: false, alreadyOpened: false), .open)
        XCTAssertEqual(TalkRules.decision(status: "ended", rowSeen: false, alreadyOpened: false), .open)
        XCTAssertEqual(TalkRules.decision(status: "off", rowSeen: false, alreadyOpened: true), .wait)
    }

    func testStartingWithNoRowWaits() {
        XCTAssertEqual(TalkRules.decision(status: "starting", rowSeen: false, alreadyOpened: true), .wait)
        XCTAssertEqual(TalkRules.decision(status: "ready", rowSeen: false, alreadyOpened: true), .wait)
        XCTAssertFalse(TalkRules.readyToSend(status: "ready", rowSeen: false))
    }

    func testReadyWithTheRowSends() {
        XCTAssertEqual(TalkRules.decision(status: "ready", rowSeen: true, alreadyOpened: false), .send)
        XCTAssertEqual(TalkRules.decision(status: "thinking", rowSeen: true, alreadyOpened: false), .send)
        XCTAssertTrue(TalkRules.readyToSend(status: "thinking", rowSeen: true))
    }

    func testOlderMacIsUnavailable() {
        XCTAssertEqual(TalkRules.decision(status: "older Mac", rowSeen: false, alreadyOpened: false), .unavailable)
        XCTAssertEqual(TalkRules.next(.sending, .decided(.unavailable)), .refused)
    }

    func testDecisionsMovePhase() {
        XCTAssertEqual(TalkRules.next(.sending, .decided(.open)), .starting)
        XCTAssertEqual(TalkRules.next(.starting, .decided(.send)), .sending)
    }

    func testRefusalsAreRefused() {
        XCTAssertEqual(TalkRules.next(.sending, .sendRefused), .refused)
        XCTAssertEqual(TalkRules.next(.starting, .openRefused), .refused)
        XCTAssertEqual(TalkRules.next(.starting, .startTimedOut), .refused)
    }

    func testSentWaits() {
        XCTAssertEqual(TalkRules.next(.sending, .sent), .waiting)
    }

    func testWaitingBucketWithNoReplyIsAsking() {
        XCTAssertEqual(TalkRules.next(.waiting, .answer(bucket: "waiting", hasReply: false, userSeen: true)), .asking)
        // Before our own line reached the journal a stale bucket asks nothing.
        XCTAssertEqual(TalkRules.next(.waiting, .answer(bucket: "waiting", hasReply: false, userSeen: false)), .waiting)
    }

    func testNotRunningWithAReplyIsReply() {
        XCTAssertEqual(TalkRules.next(.waiting, .answer(bucket: "sleeping", hasReply: true, userSeen: true)), .reply)
        XCTAssertEqual(TalkRules.next(.waiting, .answer(bucket: "running", hasReply: true, userSeen: true)), .waiting)
    }

    func testSentMovesFromStartingToWaiting() {
        XCTAssertEqual(TalkRules.next(.starting, .sent), .waiting)
        XCTAssertEqual(TalkRules.next(.sending, .sent), .waiting)
        XCTAssertEqual(TalkRules.next(.reply, .sent), .reply)
    }

    func testAHoverPausesTheClockOnlyForABoundedTime() {
        XCTAssertTrue(TalkRules.shouldPause(hovering: true, pausedFor: 0))
        XCTAssertTrue(TalkRules.shouldPause(hovering: true, pausedFor: 29.75))
        XCTAssertFalse(TalkRules.shouldPause(hovering: true, pausedFor: TalkRules.maxHoverPauseSeconds))
        XCTAssertFalse(TalkRules.shouldPause(hovering: false, pausedFor: 0))
    }

    func testReplyTimeoutSaysStillWorking() {
        XCTAssertEqual(TalkRules.next(.waiting, .answerTimedOut), .reply)
        XCTAssertTrue(TalkRules.stillWorkingLine.hasPrefix("Still working"))
    }

    func testOutcomes() {
        XCTAssertEqual(TalkRules.outcome(for: .waiting), "sent")
        XCTAssertEqual(TalkRules.outcome(for: .empty), "empty")
        XCTAssertEqual(TalkRules.outcome(for: .refused), "refused")
        XCTAssertNil(TalkRules.outcome(for: .listening))
    }

    // MARK: reply text

    func testReplyTextIgnoresTurnsBelowTheBaselineAndToolTurns() {
        let turns = [
            turn(1, "user", "old question"),
            turn(2, "agent", "old answer"),
            turn(5, "user", "new question"),
            turn(6, "tool", "Read x"),
            turn(7, "agent", "First."),
            turn(8, "agent", "Second."),
        ]
        XCTAssertEqual(TalkRules.replyText(turns: turns, baseline: 5), "First.\n\nSecond.")
        XCTAssertEqual(TalkRules.replyText(turns: turns, baseline: 3), "First.\n\nSecond.")
        XCTAssertTrue(TalkRules.userTurnSeen(turns: turns, baseline: 5))
    }

    func testReplyTextNeedsOurUserTurnFirst() {
        let turns = [turn(5, "agent", "a late word from the last turn")]
        XCTAssertEqual(TalkRules.replyText(turns: turns, baseline: 5), "")
        XCTAssertFalse(TalkRules.userTurnSeen(turns: turns, baseline: 5))
    }

    // MARK: bubble

    func testBubbleKeepsAShortReply() {
        let b = TalkRules.bubble(reply: "Two things need you.", maxLines: 4, maxChars: 320)
        XCTAssertEqual(b, TalkRules.Bubble(text: "Two things need you.", truncated: false))
    }

    func testBubbleCutsAtFourLines() {
        let b = TalkRules.bubble(reply: "a\nb\nc\nd\ne", maxLines: 4, maxChars: 320)
        XCTAssertEqual(b.text, "a\nb\nc\nd…")
        XCTAssertTrue(b.truncated)
    }

    func testBubbleCutsAtAWordWithinTheCharacterCap() {
        let reply = String(repeating: "word ", count: 100)
        let b = TalkRules.bubble(reply: reply, maxLines: 4, maxChars: 320)
        XCTAssertTrue(b.truncated)
        XCTAssertTrue(b.text.hasSuffix("word…"))
        XCTAssertLessThanOrEqual(b.text.count, 321)
    }

    func testBubbleDropsBlankLinesAndEmptyReply() {
        XCTAssertEqual(TalkRules.bubble(reply: "a\n\n\nb", maxLines: 4, maxChars: 320).text, "a\nb")
        XCTAssertEqual(TalkRules.bubble(reply: "", maxLines: 4, maxChars: 320).text, "")
    }

    // MARK: placement and time

    func testPillOriginCentresUnderTheAnchor() {
        let screen = CGRect(x: 0, y: 0, width: 1440, height: 875)
        let anchor = CGRect(x: 1000, y: 875, width: 100, height: 24)
        let origin = TalkRules.pillOrigin(anchor: anchor, screen: screen,
                                          size: CGSize(width: 360, height: 50))
        XCTAssertEqual(origin.x, 1050 - 180)
        XCTAssertEqual(origin.y, 875 - 6 - 50)
    }

    func testPillOriginClampsAtBothEdges() {
        let screen = CGRect(x: 0, y: 0, width: 1440, height: 875)
        let size = CGSize(width: 360, height: 50)
        let left = TalkRules.pillOrigin(anchor: CGRect(x: 10, y: 875, width: 40, height: 24),
                                        screen: screen, size: size)
        XCTAssertEqual(left.x, 8)
        let right = TalkRules.pillOrigin(anchor: CGRect(x: 1420, y: 875, width: 40, height: 24),
                                         screen: screen, size: size)
        XCTAssertEqual(right.x, 1440 - 360 - 8)
    }

    func testPillOriginWithNoAnchorIsTopRight() {
        let screen = CGRect(x: 0, y: 0, width: 1440, height: 875)
        let origin = TalkRules.pillOrigin(anchor: nil, screen: screen,
                                          size: CGSize(width: 360, height: 50))
        XCTAssertEqual(origin.x, 1440 - 360 - 12)
        XCTAssertEqual(origin.y, 875 - 6 - 50)
    }

    func testAnchorParsesFourFiniteNumbersOnly() {
        XCTAssertEqual(TalkRules.anchor(from: [1.0, 2.0, 3.0, 4.0]),
                       CGRect(x: 1, y: 2, width: 3, height: 4))
        XCTAssertNil(TalkRules.anchor(from: [1.0, 2.0, 3.0]))
        XCTAssertNil(TalkRules.anchor(from: [1.0, 2.0, "3", 4.0]))
        XCTAssertNil(TalkRules.anchor(from: [1.0, 2.0, Double.nan, 4.0]))
        XCTAssertNil(TalkRules.anchor(from: nil))
    }

    func testReadingSecondsBounds() {
        XCTAssertEqual(TalkRules.readingSeconds(chars: 0), 6)
        XCTAssertEqual(TalkRules.readingSeconds(chars: 80), 8)
        XCTAssertEqual(TalkRules.readingSeconds(chars: 100_000), 30)
    }

    func testMayRecogniseNeverFallsBackToTheNetwork() {
        XCTAssertFalse(TalkRules.mayRecognise(onDevice: false))
        XCTAssertTrue(TalkRules.mayRecognise(onDevice: true))
    }

    func testTailKeepsTheEndOfLongWords() {
        let words = String(repeating: "alpha ", count: 40)
        let tail = TalkRules.tail(of: words)
        XCTAssertTrue(tail.hasPrefix("…"))
        XCTAssertLessThanOrEqual(tail.count, 122)
        XCTAssertEqual(TalkRules.tail(of: "short"), "short")
    }
}
