import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The chat's layout memo (`CommMeasuredOnce`) and the ticking rows that no
/// longer lay out (6 Dec 2026): a re-layout elsewhere in the chat must not
/// ask a settled message for its size again, and must when its words change.
@MainActor
final class CommMeasuredOnceTests: XCTestCase {

    /// A child that counts how often it is measured.
    private struct Counting: Layout {
        static var calls = 0
        func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
            Self.calls += 1
            return CGSize(width: proposal.width ?? 100, height: 40)
        }
        func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                           cache: inout ()) {
            for s in subviews { s.place(at: bounds.origin, proposal: proposal) }
        }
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

    private func relayouts(memo: Bool, keys: [String]) -> Int {
        let host = NSHostingView(rootView: Host(tick: 0, key: keys[0], memo: memo))
        host.frame = NSRect(x: 0, y: 0, width: 400, height: 300)
        host.layoutSubtreeIfNeeded()
        Counting.calls = 0
        for (i, key) in keys.enumerated() {
            host.rootView = Host(tick: i + 1, key: key, memo: memo)
            host.layoutSubtreeIfNeeded()
        }
        return Counting.calls
    }

    func testASettledMessageIsNotMeasuredAgainWhenASiblingChanges() {
        let keys = Array(repeating: "the same answer", count: 12)
        let bare = relayouts(memo: false, keys: keys)
        let held = relayouts(memo: true, keys: keys)
        XCTAssertGreaterThan(bare, 0, "the control must re-measure, or this test proves nothing")
        XCTAssertEqual(held, 0, "a memoised message was measured again (\(held)×, bare \(bare)×)")
    }

    func testNewWordsAreMeasuredAgain() {
        let held = relayouts(memo: true, keys: ["one", "two", "three"])
        XCTAssertGreaterThan(held, 0, "changed words must be measured afresh")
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
