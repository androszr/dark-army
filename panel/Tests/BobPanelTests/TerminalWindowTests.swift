import AppKit
import XCTest
@testable import BobPanel

/// A terminal in its own window, never ordered on screen, with a client that
/// is never started: one session in one place, closing ends nothing.
@MainActor
final class TerminalWindowTests: XCTestCase {
    private let windows = TerminalWindows.shared
    private var client: DaemonClient!

    override func setUp() async throws {
        _ = NSApplication.shared
        windows.ordersFront = false
        client = DaemonClient()
        var snap = Snapshot()
        snap.generatedAt = 1
        snap.agents.waiting = (1...7).map { n in
            var agent = Agent.stub(sessionId: "w\(n)")
            agent.nickname = "Agent \(n)"
            agent.ownTerminal = true
            agent.canClose = true
            return agent
        }
        client.apply(snap, normalized: "one", via: "test")
    }

    override func tearDown() async throws {
        windows.forceClose()
        windows.onOcclusionChange = nil
        windows.onCommand = nil
        windows.ordersFront = true
    }

    private func key(_ characters: String, code: UInt16, _ flags: NSEvent.ModifierFlags = [],
                     in window: NSWindow) throws -> NSEvent {
        try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown, location: .zero, modifierFlags: flags,
            timestamp: ProcessInfo.processInfo.systemUptime,
            windowNumber: window.windowNumber, context: nil, characters: characters,
            charactersIgnoringModifiers: characters, isARepeat: false, keyCode: code))
    }

    func testOneSessionHasOneWindowAndClosingPutsItBack() throws {
        XCTAssertNil(windows.open("w1", client: client))
        XCTAssertNil(windows.open("w1", client: client), "a second press shows the same one")
        XCTAssertEqual(windows.sessions, ["w1"])
        XCTAssertTrue(windows.holds("w1"))
        var changes = 0
        windows.onOcclusionChange = { changes += 1 }
        let window = try XCTUnwrap(windows.window("w1"))
        XCTAssertFalse(window.isReleasedWhenClosed)
        window.performClose(nil)
        window.close()
        XCTAssertEqual(windows.sessions, [])
        XCTAssertEqual(windows.returned, "w1", "its tab is shown again")
        XCTAssertGreaterThan(changes, 0)
    }

    func testTheSeventhIsRefusedInWords() {
        for n in 1...6 { XCTAssertNil(windows.open("w\(n)", client: client)) }
        XCTAssertEqual(windows.open("w7", client: client),
                       "Six terminals already have their own window. Close one of them first.")
        XCTAssertEqual(windows.sessions.count, 6)
        windows.forceClose()
        XCTAssertEqual(windows.sessions, [])
        XCTAssertFalse(windows.isVisiblyOnScreen)
    }

    func testTheSmallestWindow() throws {
        XCTAssertNil(windows.open("w1", client: client))
        windows.applyScale(100)
        XCTAssertEqual(windows.window("w1")?.contentMinSize, NSSize(width: 480, height: 320))
    }

    func testNoKeyReachesTheMainWindow() throws {
        XCTAssertNil(windows.open("w1", client: client))
        let window = try XCTUnwrap(windows.window("w1"))
        let own = try XCTUnwrap(windows.owner(of: window))
        XCTAssertNil(windows.owner(of: NSWindow()))
        var typed = 0
        let type: (NSEvent, NSWindow) -> NSEvent? = { event, _ in typed += 1; return event }
        // ⌘1 shows a place of the main window: taken, and nobody hears it.
        XCTAssertNil(own.key(try key("1", code: 18, .command, in: window), typed: type))
        // A letter is AppKit's; the triage rungs never see it.
        XCTAssertNotNil(own.key(try key("s", code: 1, in: window), typed: type))
        XCTAssertEqual(typed, 0, "no terminal has the caret")
        // The text size and New Terminal mean the same here.
        var heard: [WindowCommand] = []
        windows.onCommand = { heard.append($0) }
        XCTAssertNil(own.key(try key("=", code: 24, .command, in: window), typed: type))
        XCTAssertNil(own.key(try key("t", code: 17, .command, in: window), typed: type))
        XCTAssertEqual(heard, [.bigger, .newTerminal])
        // ⌘W is AppKit's: it closes this window.
        XCTAssertNotNil(own.key(try key("w", code: 13, .command, in: window), typed: type))
        let asked = own.desk.keyRequest
        XCTAssertNil(own.key(try key("W", code: 13, [.command, .shift], in: window), typed: type))
        XCTAssertEqual(own.desk.keyRequest, asked + 1, "⇧⌘W asks here")
        XCTAssertEqual(windows.sessions, ["w1"], "and closes nothing by itself")
    }
}
