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

    func testTheCentreHasRoomForAFullFigure() {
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

    private func twoAccounts() throws -> [UsageDialRules.WindowRing] {
        UsageDialRules.windowRings(UsageDialRules.dials(try bars("""
        [{"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":9},
         {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":14},
         {"kind":"session","provider":"claude","account":"bob","account_label":"bob","title":"Current session","percent":30},
         {"kind":"weekly_all","provider":"claude","account":"bob","account_label":"bob","title":"Current week (all models)","percent":52}]
        """)))
    }

    func testTheTopBarRingIs22Points() throws {
        let one = try twoAccounts()[0]
        XCTAssertEqual(UsageBarRing.side, 22)
        let size = fitting(UsageBarRing(ring: one, email: ""))
        XCTAssertEqual(size.width, 22)
        XCTAssertEqual(size.height, 22)
    }

    func testFourTopBarRingsFitIn112Points() throws {
        let rings = try twoAccounts()
        XCTAssertEqual(rings.count, 4)
        let size = fitting(UsageTopBarRings.row(shown: rings, more: 0, emails: [:]))
        XCTAssertLessThanOrEqual(size.width, 112)
        XCTAssertEqual(size.height, 22)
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
