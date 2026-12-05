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
}
