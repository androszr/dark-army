import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The jump to the newest message: `ChatJump`'s numbers moved on a real
/// scroll view of this process, and which chat ⌘↓ is for.
@MainActor
final class ChatNewestJumpTests: XCTestCase {
    private var windows: [NSWindow] = []

    override func tearDown() async throws {
        windows.forEach { $0.close() }
        windows = []
        try await super.tearDown()
    }

    private final class Flipped: NSView {
        override var isFlipped: Bool { true }
    }

    private func scroll(height: CGFloat = 9_000) -> NSScrollView {
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 300, height: 400))
        scroll.documentView = Flipped(frame: NSRect(x: 0, y: 0, width: 300, height: height))
        let window = NSWindow(contentRect: scroll.frame, styleMask: [.borderless],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = scroll
        window.orderFront(nil)
        windows.append(window)
        return scroll
    }

    private func at(_ scroll: NSScrollView) -> Double { Double(scroll.contentView.bounds.origin.y) }

    func testTheGlideTakesThreeQuartersOfAScreenAndLandsOnTheEnd() {
        let scroll = scroll(), jumper = ChatJumper()
        var landed: Bool?
        jumper.go(in: scroll, reduced: false, layout: {}) { landed = $0 }
        XCTAssertTrue(jumper.running)
        XCTAssertEqual(at(scroll), 8_600 - ChatJump.runwayScreens * 400, accuracy: 1)
        // A message lands on the way: the end is where it is by then.
        scroll.documentView?.setFrameSize(NSSize(width: 300, height: 9_200))
        XCTAssertTrue(PumpWait.until(timeout: 3) { landed != nil })
        XCTAssertEqual(landed, true)
        XCTAssertEqual(at(scroll), 8_800, accuracy: 0.5)
        let offsets = jumper.steps.map(\.at)
        XCTAssertEqual(offsets, offsets.sorted(), "the glide went back")
        jumper.cancel()
    }

    func testReducedMotionStandsAtTheEndAtOnce() {
        let scroll = scroll(), jumper = ChatJumper()
        var landed: Bool?
        jumper.go(in: scroll, reduced: true, layout: {}) { landed = $0 }
        XCTAssertEqual(landed, true)
        XCTAssertEqual(at(scroll), 8_600, accuracy: 0.5)
        jumper.cancel()
    }

    func testTheReadersOwnWheelEndsTheGlide() throws {
        let scroll = scroll(), jumper = ChatJumper()
        var landed: Bool?
        jumper.go(in: scroll, reduced: false, layout: {}) { landed = $0 }
        let cg = try XCTUnwrap(CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                                       wheel1: 20, wheel2: 0, wheel3: 0))
        // Over the middle of the window, as `locationInWindow` reads it back.
        let window = try XCTUnwrap(scroll.window)
        let spot = window.convertPoint(toScreen: NSPoint(x: 150, y: 200))
        cg.location = CGPoint(x: spot.x, y: (NSScreen.screens.first?.frame.height ?? 0) - spot.y)
        let event = try XCTUnwrap(NSEvent(cgEvent: cg))
        try XCTSkipUnless(event.window === window, "the event names no window here")
        XCTAssertNotNil(jumper.wheel(event), "the reader's wheel was taken from them")
        XCTAssertEqual(landed, false)
        XCTAssertFalse(jumper.running)
    }

    func testTheKeyIsForTheChatWithTheCaretThenTheMainPane() {
        let newest = ChatNewest()
        let main = CommReader(), side = CommReader()
        let mainField = FieldHandle(), sideField = FieldHandle()
        newest.join(side, sideField, column: true)
        newest.join(main, mainField, column: false)
        XCTAssertFalse(newest.can, "nothing is scrolled up")
        side.left()
        XCTAssertTrue(newest.target === side)
        main.left()
        XCTAssertTrue(newest.target === main, "the main pane goes before the column")
        sideField.focused = true
        XCTAssertTrue(newest.target === side, "the caret decides")
        sideField.wordsAfterCaret = true
        XCTAssertNil(newest.target, "the key goes to the end of the words first")
        newest.leave(side)
        XCTAssertTrue(newest.target === main)
        var pressed: [String] = []
        main.jump = { pressed.append($0) }
        main.press(via: "key")
        main.jumping = true
        main.press(via: "key")
        XCTAssertEqual(pressed, ["key"], "a second press on the way does nothing")
    }

    func testWhatTheWheelSaysOnTheWayIsNotTheReader() {
        let reader = CommReader()
        reader.jumping = true
        reader.left()
        XCTAssertTrue(reader.atBottom)
    }
}
