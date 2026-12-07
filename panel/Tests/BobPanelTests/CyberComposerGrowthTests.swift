import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The composer grows with what is typed, up to `maxLines`, and scrolls
/// inside itself past that — every line typed is on screen somewhere.
final class CyberComposerGrowthTests: XCTestCase {
    private struct Host: View {
        @State var text = ""
        @State var focused = false
        var body: some View {
            VStack(spacing: 0) {
                Color.clear
                HStack(alignment: .bottom) {
                    CyberTextFieldMac(text: $text, placeholder: "Message", focused: $focused)
                        .padding(10)
                }
            }
            .frame(width: 420, height: 500)
        }
    }

    /// Wait until the field is `height` tall (within `accuracy`) — the state
    /// the check is about — then until it holds still.
    @MainActor
    private func grows(_ f: CyberFieldNSView, to height: CGFloat, accuracy: CGFloat) {
        XCTAssertTrue(PumpWait.until { abs(f.bounds.height - height) <= accuracy },
                      "the field never grew to \(height)pt (is \(f.bounds.height)pt)")
        XCTAssertTrue(PumpWait.quiet(host: f.window?.contentView) { Int(f.bounds.height) },
                      "the field never held still")
    }

    private func field(in view: NSView) -> CyberFieldNSView? {
        if let f = view as? CyberFieldNSView { return f }
        for sub in view.subviews { if let f = field(in: sub) { return f } }
        return nil
    }

    @MainActor
    func testTheFieldGrowsLineByLineThenScrollsInside() throws {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: 500),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: Host())
        window.makeKeyAndOrderFront(nil)
        XCTAssertTrue(PumpWait.until { self.field(in: window.contentView!) != nil },
                      "the composer never drew its field")
        let f = try XCTUnwrap(field(in: window.contentView!))
        XCTAssertTrue(window.makeFirstResponder(f.textView))
        let line = f.lineHeight
        f.textView.insertText("one", replacementRange: f.textView.selectedRange())
        grows(f, to: line, accuracy: 2)
        XCTAssertEqual(f.bounds.height, line, accuracy: 2, "one line is one line tall")
        for n in 2...6 {
            f.textView.insertText("\nline \(n)", replacementRange: f.textView.selectedRange())
            grows(f, to: line * CGFloat(n), accuracy: 3)
            XCTAssertEqual(f.bounds.height, line * CGFloat(n), accuracy: 3,
                           "\(n) lines make the field \(n) lines tall")
        }
        for n in 7...14 {
            f.textView.insertText("\nline \(n)", replacementRange: f.textView.selectedRange())
        }
        grows(f, to: line * CGFloat(f.maxLines), accuracy: 3)
        XCTAssertEqual(f.bounds.height, line * CGFloat(f.maxLines), accuracy: 3,
                       "the field stops at maxLines")
        let text = f.textView.string
        let last = try XCTUnwrap(f.rect(ofCharacter: text.count - 1, in: text),
                                 "the last letter typed is in sight, not scrolled out")
        XCTAssertTrue(f.convert(f.bounds, to: f.overlay).insetBy(dx: -1, dy: -1).contains(last),
                      "the last line sits inside the field: \(last)")
        XCTAssertNil(f.rect(ofCharacter: 0, in: text),
                     "the first line has scrolled up inside the field")
        window.orderOut(nil)
    }
}
