import XCTest
@testable import BobPhone

/// The scanner keeps looking after a code that did not connect, and one code
/// held in front of the camera is tried once.
final class ScanGateTests: XCTestCase {

    @MainActor
    func testABadCodeThenAGoodOneAreBothDelivered() {
        let scanner = ScannerController()
        var delivered: [String] = []
        scanner.onCode = { delivered.append($0) }
        scanner.take("a bad code")
        // What `PairingView.scan` does with a code that did not pair.
        scanner.gate.refuse("a bad code")
        scanner.take("a good code")
        XCTAssertEqual(delivered, ["a bad code", "a good code"])
    }

    func testTheSameBadCodeFiftyTimesIsSentOnce() {
        let gate = ScanGate()
        var sent = 0
        for turn in 0..<50 {
            if gate.take("bad") { sent += 1 }
            if turn == 3 { gate.refuse("bad") }
        }
        XCTAssertEqual(sent, 1)
    }

    func testNothingIsSentWhileOneIsInFlight() {
        let gate = ScanGate()
        XCTAssertTrue(gate.take("first"))
        XCTAssertFalse(gate.take("second"))
        gate.release("first")
        XCTAssertTrue(gate.take("second"))
    }

    func testTryAgainFreesThatOneCode() {
        let gate = ScanGate()
        XCTAssertTrue(gate.take("a"))
        gate.refuse("a")
        XCTAssertTrue(gate.take("b"))
        gate.refuse("b")
        gate.free("a")
        XCTAssertFalse(gate.take("b"))
        XCTAssertTrue(gate.take("a"))
    }

    func testThePageGoingClearsIt() {
        let gate = ScanGate()
        XCTAssertTrue(gate.take("a"))
        gate.refuse("a")
        gate.clear()
        XCTAssertTrue(gate.take("a"))
    }

    func testOnlyAnUnansweredMacOffersTryAgain() {
        XCTAssertEqual(ScanNote.about(ScanNote.unreached).title, "Your Mac did not answer")
        XCTAssertTrue(ScanNote.about(ScanNote.unreached).retry)
        for words in [ScanNote.expired, ScanNote.used, ScanNote.notOurs, "the Mac is full"] {
            XCTAssertFalse(ScanNote.about(words).retry)
        }
        XCTAssertEqual(ScanNote.about("the Mac is full").title, "the Mac is full")
    }
}
