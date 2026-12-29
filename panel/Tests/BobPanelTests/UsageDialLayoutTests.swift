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
    }

}
