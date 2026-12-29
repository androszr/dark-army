import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The question above the message field: it keeps its height from one
/// question to the next, never passes its share of the pane, and says the
/// answer went in.
@MainActor
final class ChatAskBarTests: XCTestCase {
    private final class Asking: ObservableObject {
        @Published var words: Int? = 6
    }

    private struct Hosted: View {
        @ObservedObject var asking: Asking
        let cap: Double

        var body: some View {
            VStack(spacing: 0) {
                ChatAskBar(hasAsk: asking.words != nil, cap: cap, key: "\(asking.words ?? 0)") {
                    VStack(spacing: 0) {
                        ForEach(0..<(asking.words ?? 1), id: \.self) { _ in
                            Color.clear.frame(height: 20)
                        }
                    }
                }
                Spacer(minLength: 0)
            }
            .frame(width: 400, height: 600)
        }
    }

    private func mount(_ asking: Asking, cap: Double) -> (NSView, NSWindow) {
        let host = NSHostingView(rootView: Hosted(asking: asking, cap: cap))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 600),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        addTeardownBlock { @MainActor in window.close() }
        return (host, window)
    }

    private func height(_ view: NSView) -> CGFloat {
        if let scroll = view as? NSScrollView { return scroll.frame.height }
        return view.subviews.map(height).max() ?? 0
    }

    func testTheHeightIsHeldFromOneQuestionToTheNext() {
        let asking = Asking()
        let (host, window) = mount(asking, cap: 400)
        defer { window.orderOut(nil) }
        XCTAssertTrue(PumpWait.until { self.height(host) > 100 }, "the question never drew")
        PumpWait.turn(0.2)
        let first = height(host)
        asking.words = 2
        PumpWait.turn(0.4)
        XCTAssertEqual(height(host), first, accuracy: 1, "a shorter question moved the chat")
        asking.words = nil
        PumpWait.turn(0.3)
        XCTAssertEqual(height(host), first, accuracy: 1, "the answered line moved the chat")
        XCTAssertTrue(PumpWait.until(timeout: CommChat.askSettle + 5) { self.height(host) == 0 },
                      "the bar never let go")
    }

    func testALongQuestionStaysInsideItsShareOfThePane() {
        let asking = Asking()
        asking.words = 40
        let (host, window) = mount(asking, cap: 220)
        defer { window.orderOut(nil) }
        XCTAssertTrue(PumpWait.until { self.height(host) > 60 })
        PumpWait.turn(0.3)
        XCTAssertLessThanOrEqual(height(host), 220)
    }
}
