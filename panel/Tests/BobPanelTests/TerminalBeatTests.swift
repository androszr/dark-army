import XCTest
@testable import BobPanel

/// One voice for the terminal that is read: who it names, and what it sends.
@MainActor
final class TerminalBeatTests: XCTestCase {
    private var sent: [String] = []
    private lazy var beat = TerminalBeat { [unowned self] in self.sent.append($0) }
    private let terminal = UUID(), chat = UUID(), second = UUID()

    private func turn() { RunLoop.main.run(until: Date().addingTimeInterval(0.05)) }

    func testOnePaneIsSaidOnceAndTakenBackWhenItGoes() {
        beat.note(visible: true, inGrace: false)
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        XCTAssertEqual(sent, ["a"], "the same input sends nothing new")
        beat.gone(terminal)
        turn()
        XCTAssertEqual(sent, ["a", ""])
    }

    func testATerminalBesideAChat() {
        beat.note(visible: true)
        beat.shown(chat, session: "chief", kind: .chat, window: "")
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        XCTAssertEqual(beat.said, "a", "with none used the terminal is read")
        beat.used(chat)
        XCTAssertEqual(beat.said, "chief")
        beat.used(terminal)
        XCTAssertEqual(beat.said, "a")
        XCTAssertEqual(sent, ["chief", "a", "chief", "a"])
    }

    func testTheWindowWithTheKeysThenTheOneBefore() {
        beat.note(visible: true)
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        beat.shown(second, session: "b", kind: .terminal, window: "b")
        beat.used(terminal)
        beat.key("b")
        XCTAssertEqual(beat.said, "b")
        beat.key("")
        XCTAssertEqual(beat.said, "a")
        // The main window shows no terminal: the other one is read.
        beat.gone(terminal)
        XCTAssertEqual(beat.said, "b")
        beat.gone(second)
        beat.closed("b")
        turn()
        XCTAssertEqual(sent.last, "")
    }

    /// A closed window's session is not read, though its view never said it went.
    func testAClosedWindowIsNotReadEvenWhereItsViewStays() {
        beat.note(visible: true)
        beat.shown(second, session: "b", kind: .terminal, window: "b")
        beat.key("b")
        XCTAssertEqual(beat.said, "b")
        beat.closed("b")
        turn()
        XCTAssertEqual(sent, ["b", ""])
        beat.used(second)
        XCTAssertEqual(beat.said, "")
        XCTAssertTrue(beat.panes.isEmpty)
    }

    func testHiddenAndCoveredSayNothingIsRead() {
        beat.note(visible: true)
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        beat.note(inGrace: true)
        XCTAssertEqual(sent, ["a", ""])
        beat.note(inGrace: false)
        beat.note(visible: false)
        XCTAssertEqual(sent, ["a", "", "a", ""])
        beat.used(terminal)
        XCTAssertEqual(sent.count, 4, "nothing is said while hidden")
    }

    func testAHandOverIsNeverSilentBetween() {
        beat.note(visible: true)
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        // The new pane first, then the old one goes.
        beat.shown(second, session: "b", kind: .terminal, window: "")
        beat.gone(terminal)
        turn()
        // The old one first, the new one in the same pass.
        beat.gone(second)
        beat.shown(terminal, session: "c", kind: .terminal, window: "")
        turn()
        XCTAssertFalse(sent.contains(""), "\(sent)")
        XCTAssertEqual(sent.last, "c")
    }

    func testItIsSaidAgainWhileItIsRead() {
        XCTAssertEqual(TerminalBeat.everyNanoseconds, 2_000_000_000)
        // Two voices in one wait: the hidden one, started first, would have
        // spoken again before the one that is read.
        var hidden: [String] = []
        let asleep = TerminalBeat { hidden.append($0) }
        asleep.note(visible: true)
        asleep.shown(second, session: "b", kind: .terminal, window: "")
        asleep.note(visible: false)
        beat.note(visible: true)
        beat.shown(terminal, session: "a", kind: .terminal, window: "")
        PumpWait.until(timeout: 5) { sent.count > 1 }
        turn()
        XCTAssertEqual(sent, ["a", "a"])
        XCTAssertEqual(hidden, ["b", ""], "asleep while hidden")
        beat.note(visible: false)
        XCTAssertEqual(sent, ["a", "a", ""])
    }
}
