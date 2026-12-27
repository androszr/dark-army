import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The panel's endless decorations are played by Core Animation: they move,
/// they stop when told to, and the window's own views never run for a frame.
@MainActor
final class LayerLoopTests: XCTestCase {
    private func window(_ view: NSView) -> NSWindow {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 300, height: 20),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = view
        view.layoutSubtreeIfNeeded()
        return window
    }

    func testEachKindLoopsWhileMovingAndRestsWhenNot() {
        for kind in [LayerLoop.Kind.breath(corner: 4, low: 0.35, seconds: 2), .sweep] {
            let view = LayerLoopView(kind: kind)
            view.show(tint: .green, moving: true)
            XCTAssertFalse(view.isLooping, "nothing plays outside a window")
            let window = window(view)
            XCTAssertTrue(view.isLooping)
            view.show(tint: .green, moving: false)
            XCTAssertFalse(view.isLooping)
            view.show(tint: .green, moving: true)
            XCTAssertTrue(view.isLooping)
            window.contentView = NSView()
            XCTAssertFalse(view.isLooping)
            window.close()
        }
    }

    func testTheGlowCrossesTheWholeStripAtEveryWidth() throws {
        let view = LayerLoopView(kind: .sweep)
        view.show(tint: .green, moving: true)
        let window = window(view)
        defer { window.close() }
        for width in [300.0, 640.0] {
            window.setContentSize(NSSize(width: width, height: 20))
            view.layoutSubtreeIfNeeded()
            let glow = try XCTUnwrap(view.layer?.sublayers?.first)
            let loop = try XCTUnwrap(glow.animation(forKey: LayerLoopView.key) as? CABasicAnimation)
            XCTAssertEqual(loop.fromValue as? CGFloat, -LayerLoopView.sweepSpan / 2)
            XCTAssertEqual(loop.toValue as? CGFloat, width + LayerLoopView.sweepSpan / 2)
        }
    }

    func testAFrameOfTheCaretRunsNoSwiftUI() {
        final class Count { var bodies = 0 }
        struct Probe: View {
            let count: Count
            var body: some View {
                let _ = count.bodies += 1
                return CommCaret(size: 11)
            }
        }
        let count = Count()
        let host = NSHostingView(rootView: Probe(count: count))
        let window = window(host)
        defer { window.close() }
        window.orderFront(nil)
        // The caret rests where Reduce Motion is on, as on the CI runner.
        let moves = !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        XCTAssertTrue(PumpWait.until {
            func find(_ v: NSView) -> LayerLoopView? {
                (v as? LayerLoopView) ?? v.subviews.lazy.compactMap(find).first
            }
            return find(host)?.isLooping == moves
        })
        let before = count.bodies
        RunLoop.main.run(until: Date().addingTimeInterval(0.5))
        XCTAssertEqual(count.bodies, before)
    }
}
