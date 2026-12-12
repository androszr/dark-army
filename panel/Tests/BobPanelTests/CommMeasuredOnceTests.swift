import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The chat's layout memo (`CommMeasuredOnce`) and the ticking rows that no
/// longer lay out (6 Dec 2026): a re-layout elsewhere in the chat must not
/// ask a settled message for its size again, and must when its words change.
///
/// The host sits in a real (offscreen, never ordered front) window: on this OS
/// a windowless `NSHostingView` does not re-lay out `ScrollView` content on
/// `layoutSubtreeIfNeeded()`, so the counts read zero and the test proved
/// nothing (the 8 Dec 2026 failure). And the figure that matters is the
/// requests made *outside* a placement: SwiftUI sizes a placed `Layout` child
/// itself, beyond the memo's reach, so each placement's measure is subtracted.
@MainActor
final class CommMeasuredOnceTests: XCTestCase {

    /// A child that counts how often it is measured and how often it is placed.
    private struct Counting: Layout {
        static var measures = 0
        static var placements = 0
        func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
            Self.measures += 1
            return CGSize(width: proposal.width ?? 100, height: 40)
        }
        func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) {
            Self.placements += 1
            for s in subviews { s.place(at: bounds.origin, proposal: proposal) }
        }
    }

    private var window: NSWindow?

    override func tearDown() {
        window?.close()
        window = nil
        super.tearDown()
    }

    /// A sibling that changes, as the working row's words used to.
    private struct Host: View {
        var tick: Int
        var key: String
        var memo: Bool
        /// The chat pane's own shape (`MissionChatPane.messages`): a scroll
        /// view over an eager stack in flexible frames, a bubble beside its
        /// clock gutter, and a row below whose words change.
        var body: some View {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Text("12:00").frame(width: 40, alignment: .leading)
                        Group {
                            if memo {
                                Counting { Color.red }.measuredOnce(key)
                            } else {
                                Counting { Color.red }
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                    }
                    Text(String(repeating: "word ", count: tick % 7 + 1))
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 14)
                .frame(maxWidth: 860)
                .frame(maxWidth: .infinity)
            }
            .defaultScrollAnchor(.bottom)
        }
    }

    private func relayouts(memo: Bool, keys: [String]) -> (asked: Int, placed: Int) {
        _ = NSApplication.shared
        window?.close()
        let host = NSHostingView(rootView: Host(tick: 0, key: keys[0], memo: memo))
        host.frame = NSRect(x: 0, y: 0, width: 400, height: 300)
        let win = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 400, height: 300),
                           styleMask: [.borderless], backing: .buffered, defer: false)
        win.isReleasedWhenClosed = false
        win.contentView = host
        window = win
        host.layoutSubtreeIfNeeded()
        Counting.measures = 0
        Counting.placements = 0
        for (i, key) in keys.enumerated() {
            host.rootView = Host(tick: i + 1, key: key, memo: memo)
            host.layoutSubtreeIfNeeded()
        }
        return (asked: Counting.measures - Counting.placements, placed: Counting.placements)
    }

    func testASettledMessageIsNotMeasuredAgainWhenASiblingChanges() {
        let keys = Array(repeating: "the same answer", count: 12)
        let bare = relayouts(memo: false, keys: keys)
        let held = relayouts(memo: true, keys: keys)
        XCTAssertGreaterThan(bare.placed, 0, "layout did not run — the harness proves nothing")
        XCTAssertGreaterThan(held.placed, 0, "layout did not run — the harness proves nothing")
        XCTAssertGreaterThan(bare.asked, 0, "the control must re-measure, or this test proves nothing")
        XCTAssertEqual(held.asked, 0,
                       "a memoised message was measured again (\(held.asked)×, bare \(bare.asked)×)")
    }

    func testNewWordsAreMeasuredAgain() {
        let held = relayouts(memo: true, keys: ["one", "two", "three"])
        XCTAssertGreaterThan(held.placed, 0, "layout did not run — the harness proves nothing")
        XCTAssertGreaterThan(held.asked, 0, "changed words must be measured afresh")
    }

    func testTheWorkingRowsRoomFitsTheWidestVerbAndALongClock() {
        let font = NSFont.monospacedSystemFont(ofSize: 11, weight: .regular)
        let verb = ("\(CommWorkingRow.widestVerb)..." as NSString).size(withAttributes: [.font: font]).width
        let clockFont = NSFont.monospacedSystemFont(ofSize: 10, weight: .regular)
        let clock = (CommWorkingRow.clock(59 * 60 + 59) as NSString).size(withAttributes: [.font: clockFont]).width
        XCTAssertLessThanOrEqual(verb + 10 + clock, CommWorkingRow.wordsWidth)
        XCTAssertEqual(CommWorkingRow.widestVerb, "reading the board")
    }
}
