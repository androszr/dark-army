import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The cyber composer on a real window: typed words stay in the field and in
/// the binding, and the placeholder hides as soon as there is a letter.
final class CyberComposerTypingTests: XCTestCase {
    private struct Host: View {
        @State var text = ""
        @State var focused = false
        let seen: (String) -> Void
        var body: some View {
            CyberTextFieldMac(text: $text, placeholder: "Message Mission Control",
                              focused: $focused)
                .onChange(of: text) { _, new in seen(new) }
                .frame(width: 400)
                .padding(20)
        }
    }

    private func spin(_ seconds: Double = 0.15) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func field(in view: NSView) -> CyberFieldNSView? {
        if let f = view as? CyberFieldNSView { return f }
        for sub in view.subviews { if let f = field(in: sub) { return f } }
        return nil
    }

    @MainActor
    func testTypedWordsStayAndThePlaceholderHides() throws {
        var bound = ""
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 120),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: Host(seen: { bound = $0 }))
        window.makeKeyAndOrderFront(nil)
        spin()
        let f = try XCTUnwrap(field(in: window.contentView!))
        XCTAssertTrue(window.makeFirstResponder(f.textView))
        spin()
        for word in ["hello", " ", "world"] {
            f.textView.insertText(word, replacementRange: f.textView.selectedRange())
            spin()
        }
        XCTAssertEqual(f.textView.string, "hello world")
        XCTAssertEqual(bound, "hello world")
        XCTAssertTrue(f.placeholder.isHidden, "the placeholder hides once there is a letter")
        XCTAssertTrue(window.firstResponder === f.textView, "typing keeps the caret in the field")
        // A later SwiftUI update must not write a stale draft over the words.
        f.textView.insertText("!", replacementRange: f.textView.selectedRange())
        spin()
        XCTAssertEqual(f.textView.string, "hello world!")
        window.orderOut(nil)
    }

    /// A click makes the text view first responder before the binding hears
    /// of it; an update in that gap must not take the caret back out (the
    /// focus ping-pong that flickered the composer and the panel).
    @MainActor
    func testACaretTakenByAppKitIsNotPushedBackOut() throws {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 120),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: Host(seen: { _ in }))
        window.makeKeyAndOrderFront(nil)
        spin()
        let f = try XCTUnwrap(field(in: window.contentView!))
        XCTAssertTrue(window.makeFirstResponder(f.textView))
        // Typing straight away forces SwiftUI updates before `onFocus` lands.
        f.textView.insertText("a", replacementRange: f.textView.selectedRange())
        f.textView.insertText("\n", replacementRange: f.textView.selectedRange())
        f.textView.insertText("b", replacementRange: f.textView.selectedRange())
        for _ in 0..<8 {
            spin(0.05)
            XCTAssertTrue(window.firstResponder === f.textView, "the caret never leaves the field")
        }
        XCTAssertTrue(window.firstResponder === f.textView, "the caret stays in the field")
        XCTAssertEqual(f.textView.string, "a\nb")
        window.orderOut(nil)
    }

    /// Measuring a height never re-wraps the words on screen, and a second
    /// line makes the field taller.
    @MainActor
    func testMeasuringLeavesTheLiveTextAlone() {
        let f = CyberFieldNSView(frame: NSRect(x: 0, y: 0, width: 300, height: 20))
        f.textView.string = "one"
        f.layout()
        let live = f.textView.textContainer?.containerSize.width
        let one = f.fittingHeight(width: 300)
        _ = f.fittingHeight(width: 12)
        XCTAssertEqual(f.textView.textContainer?.containerSize.width, live,
                       "a probe at another width leaves the live container as it was")
        f.textView.string = "one\ntwo"
        XCTAssertGreaterThan(f.fittingHeight(width: 300), one)
    }
}
