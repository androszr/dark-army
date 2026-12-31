import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The usage dial is compact: laid out the way the panel does, in an
/// `NSHostingView`, then measured.
@MainActor
final class UsageDialLayoutTests: XCTestCase {
    private func bars(_ json: String) throws -> [UsageBar] {
        try JSONDecoder().decode([UsageBar].self, from: Data(json.utf8))
    }

    private func main(withFable: Bool) throws -> UsageDialRules.Dial {
        var json = """
        {"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":9},
        {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":14}
        """
        if withFable {
            json += """
            ,{"kind":"weekly_scoped","provider":"claude","account":"main","account_label":"Main","title":"Current week (Fable)","percent":0}
            """
        }
        return UsageDialRules.dials(try bars("[\(json)]"))[0]
    }

    private func size(_ dial: UsageDialRules.Dial) -> NSSize {
        let host = NSHostingView(rootView: UsageDialView(dial: dial, place: .dashboard))
        host.frame = NSRect(x: 0, y: 0, width: 300, height: 10)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize
    }

    func testTheDialIsCompact() throws {
        XCTAssertEqual(UsageDialView.ring, 42)
        XCTAssertEqual(UsageDialView.width, 72)
        let fitting = size(try main(withFable: true))
        XCTAssertEqual(fitting.width, 72)
        XCTAssertLessThanOrEqual(fitting.height, 95)
    }

    func testAPerModelWeekAddsNoHeightToTheTile() throws {
        XCTAssertEqual(size(try main(withFable: true)).height,
                       size(try main(withFable: false)).height)
    }

    func testTheCentreHasRoomForAFullFigure() throws {
        // The toolbar's ring: a dash for a figure that is old or not there.
        func said(_ rest: String) throws -> String {
            LookRings.figure(UsageDialRules.live(try bars(#"[{"kind":"session"\#(rest)}]"#)[0]))
        }
        XCTAssertEqual(try said(#","percent":9"#), "9")
        XCTAssertEqual(try said(#","percent":9,"stale":true"#), "–")
        XCTAssertEqual(try said(""), "–")
        XCTAssertGreaterThanOrEqual(UsageDialRings.interior(UsageDialView.ring), 24)
    }

    func testFourDialsFitTheNarrowestRail() {
        XCTAssertGreaterThanOrEqual(Int((332 + 4) / (UsageDialView.width + 4)), 4)
        // The details stay while the pointer is on the dial or on them, the
        // step between the two included, and not once it has left both.
        let dial = CGRect(x: 100, y: 300, width: 72, height: 87)
        let card = CGRect(x: 0, y: 14, width: 326, height: 284)
        func stays(_ x: CGFloat, _ y: CGFloat, card: CGRect?) -> Bool {
            UsageDialRules.keepsOpen(pointer: CGPoint(x: x, y: y), dial: dial, details: card)
        }
        XCTAssertTrue(stays(130, 340, card: card))
        XCTAssertTrue(stays(130, 299, card: card))
        XCTAssertTrue(stays(20, 100, card: card))
        XCTAssertFalse(stays(20, 340, card: card))
        XCTAssertFalse(stays(20, 100, card: nil))
        // Two sets of details open at once, one pinned: a dial under either
        // is covered, and one under neither, or under closed ones, is not.
        func open(_ x: CGFloat) -> (UsageDialSpots, NSWindow) {
            let window = NSWindow(contentRect: CGRect(x: x, y: 100, width: 100, height: 100),
                                  styleMask: .borderless, backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.alphaValue = 0
            window.orderFrontRegardless()
            let spots = UsageDialSpots()
            spots.details = window.contentView
            return (spots, window)
        }
        let first = open(100), second = open(300)
        defer { first.1.close(); second.1.close() }
        withExtendedLifetime((first, second)) {
            XCTAssertTrue(UsageDialSpots.covered(CGPoint(x: 150, y: 150)))
            XCTAssertTrue(UsageDialSpots.covered(CGPoint(x: 350, y: 150)))
            XCTAssertFalse(UsageDialSpots.covered(CGPoint(x: 250, y: 150)))
            second.1.orderOut(nil)
            XCTAssertFalse(UsageDialSpots.covered(CGPoint(x: 350, y: 150)))
        }
    }

    private func fitting<V: View>(_ view: V) -> NSSize {
        let host = NSHostingView(rootView: view)
        host.frame = NSRect(x: 0, y: 0, width: 600, height: 40)
        host.layoutSubtreeIfNeeded()
        return host.fittingSize
    }

    func testADatedResetLineFitsTheTile() {
        // The tile is 72pt wide with 4pt either side.
        for line in ["resets 22 Dec", "resets 28 Mar", "resets 19:20"] {
            let text = Text(line).font(UsageDialView.subline).lineLimit(1)
            // At its natural width, then as far as the tile lets it shrink.
            XCTAssertLessThanOrEqual(fitting(text.fixedSize()).width * UsageDialView.sublineScale, 64, line)
        }
        // The details cut nothing either: a reset and a pace too long to
        // share a line take one each, and a long address wraps.
        func details(_ percent: Int, email: String = "a@b.example") throws -> CGFloat {
            let at = Date().timeIntervalSince1970 + 43 * 3600
            let bar = #"[{"kind":"weekly_all","provider":"claude","account":"main","title":"Week","percent":\#(percent),"resets_at":\#(at)}]"#
            let dial = UsageDialRules.dials(try bars(bar))[0]
            XCTAssertNotNil(UsageDialRules.pace(try XCTUnwrap(dial.outer)))
            return fitting(UsageDialDetails(dial: dial, email: email)).height
        }
        // 74% of the week gone: 74 reads "on pace", 40 the longest words.
        XCTAssertGreaterThan(try details(40), try details(74))
        XCTAssertGreaterThan(try details(74, email: String(repeating: "long.name.", count: 8)), try details(74))
    }

}
