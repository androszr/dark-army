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

    func testTheTopBarRingIs14PointsWithItsFigureBeside() throws {
        let one = try twoAccounts()[0]
        XCTAssertEqual(UsageBarRing.side, 14)
        XCTAssertEqual(UsageBarRing.stroke, 2)
        XCTAssertEqual(UsageBarRing.dot, 3)
        XCTAssertEqual(UsageBarRing.figureFont, Theme.mono(10, weight: .medium).monospacedDigit())
        let size = fitting(UsageBarRing(ring: one, email: ""))
        XCTAssertEqual(size.height, 14)
        XCTAssertGreaterThanOrEqual(size.width, 14 + 2 + 6)
        XCTAssertLessThanOrEqual(size.width, 14 + 2 + 7)
    }

    func testFourTopBarRingsFitIn136Points() throws {
        let rings = try twoAccounts()
        XCTAssertEqual(rings.count, 4)
        let size = fitting(UsageTopBarRings.row(shown: rings, more: 0, emails: [:]))
        XCTAssertLessThanOrEqual(size.width, 136)
        XCTAssertEqual(size.height, UsageBarRing.height)
    }

    func testFourFullTopBarRingsFitIn164Points() throws {
        let full = UsageDialRules.windowRings(UsageDialRules.dials(try bars("""
        [{"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":100},
         {"kind":"weekly_all","provider":"claude","account":"main","account_label":"Main","title":"Current week (all models)","percent":100},
         {"kind":"session","provider":"claude","account":"bob","account_label":"bob","title":"Current session","percent":100},
         {"kind":"weekly_all","provider":"claude","account":"bob","account_label":"bob","title":"Current week (all models)","percent":100}]
        """)))
        XCTAssertEqual(full.count, 4)
        let size = fitting(UsageTopBarRings.row(shown: full, more: 0, emails: [:]))
        XCTAssertLessThanOrEqual(size.width, 164)
    }

    func testTheRingRowIsNoTallerThanTheStatusTally() throws {
        let row = fitting(UsageTopBarRings.row(shown: try twoAccounts(), more: 1, emails: [:]))
        let tally = fitting(Text("1 working").font(Theme.mono(11))).height + 8
        XCTAssertLessThanOrEqual(row.height, tally)
    }

    func testAWindowWithoutAFigureShowsADash() throws {
        let stale = UsageDialRules.windowRings(UsageDialRules.dials(try bars("""
        [{"kind":"session","provider":"claude","account":"main","account_label":"Main","title":"Current session","percent":9,"stale":true}]
        """)))
        XCTAssertEqual(stale.count, 1)
        let size = fitting(UsageBarRing(ring: stale[0], email: ""))
        XCTAssertEqual(size.height, 14)
        XCTAssertLessThanOrEqual(size.width, 14 + 2 + 7)
    }

    func testADatedResetLineFitsTheTile() {
        // The tile is 72pt wide with 4pt either side.
        for line in ["resets 22 Dec", "resets 28 Mar", "resets 19:20"] {
            let text = Text(line).font(UsageDialView.subline).lineLimit(1)
            // At its natural width, then as far as the tile lets it shrink.
            XCTAssertLessThanOrEqual(fitting(text.fixedSize()).width * UsageDialView.sublineScale, 64, line)
        }
    }

    // MARK: - the top bar's "+" beside the rings

    private struct Spot: Equatable {
        let label: String
        let frame: NSRect
    }

    /// A `BrandBar` hosted at `width` with every door wired, read through the
    /// accessibility tree. Frames are in the bar's own points.
    private func bar(width: CGFloat, accounts: Int, rebuild: Bool = false,
                     back: Bool = false, busy: Bool = false,
                     speedUp: Bool = false, terminals: Bool = false) throws -> [Spot] {
        _ = NSApplication.shared
        let enhanced = NSAccessibility.Attribute(rawValue: "AXEnhancedUserInterface")
        NSApp.accessibilitySetValue(true, forAttribute: enhanced)
        defer { NSApp.accessibilitySetValue(false, forAttribute: enhanced) }
        let json = ["main", "bob", "work"].prefix(accounts).map { account in
            """
            {"kind":"session","provider":"claude","account":"\(account)","account_label":"\(account)","title":"Current session","percent":9},
            {"kind":"weekly_all","provider":"claude","account":"\(account)","account_label":"\(account)","title":"Current week (all models)","percent":14}
            """
        }.joined(separator: ",")
        let client = DaemonClient()
        client.usage = try bars("[\(json)]")
        client.connected = true
        var board = Board()
        board.available = true
        board.dispatchEnabled = true
        if speedUp {
            board.speedUp = [try JSONDecoder().decode(SpeedUp.self, from: Data(
                #"{"project":"p","root":"/p","line":"Sped up: 6 of 8 running, ends in 42 min"}"#.utf8))]
            board.speedUpStopWritable = true
        }
        client.snapshot.board = board
        if busy {
            client.snapshot.counts.working = 3
            client.snapshot.counts.idle = 4
        }
        client.context.canRebuild = rebuild
        client.context.buildStale = rebuild
        let state = BoardState()
        state.projectFilter = ["a-very-long-project-name-that-goes-on-and-on"]
        let view = BrandBar(client: client, board: state, attention: 2,
                            onKeys: {}, onRail: {}, onFlags: {},
                            terminalsShown: terminals,
                            onTerminals: {}, terminalCount: 12,
                            pages: PanelView.Tab.tucked, onPage: { _ in },
                            onBoard: {}, onDashboard: {},
                            onBackToDashboard: back ? {} : nil,
                            onNewTerminal: {})
        let host = NSHostingView(rootView: view.frame(width: width))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: 60),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFrontRegardless()
        defer { window.orderOut(nil) }
        // Read until the bar is built and two looks agree: a busy machine takes
        // more than one turn to build the tree and settle the layout.
        var last: [Spot] = []
        PumpWait.until(step: 0.2) {
            let now = Self.read(host, in: window)
            let settled = now == last && now.contains { $0.label.contains("Settings") }
            last = now
            return settled
        }
        return last
    }

    private static func read(_ host: NSView, in window: NSWindow) -> [Spot] {
        var queue: [AnyObject] = [host]
        var out: [Spot] = []
        var index = 0
        while index < queue.count, index < 5000 {
            let element = queue[index]
            index += 1
            queue += (element.accessibilityChildren?() ?? nil ?? []).map { $0 as AnyObject }
            guard let object = element as? NSObject else { continue }
            var words = ""
            for name in ["accessibilityLabel", "accessibilityTitle", "accessibilityValue"]
            where words.isEmpty && object.responds(to: NSSelectorFromString(name)) {
                let said = object.perform(NSSelectorFromString(name))?.takeUnretainedValue()
                words = (said as? NSAttributedString)?.string ?? (said as? String) ?? ""
            }
            guard !words.isEmpty, let frame: NSRect = element.accessibilityFrame?() else { continue }
            out.append(Spot(label: words, frame: frame.offsetBy(dx: -window.frame.minX, dy: 0)))
        }
        return out
    }

    private func spot(_ spots: [Spot], _ starts: String,
                      file: StaticString = #filePath, line: UInt = #line) throws -> NSRect {
        try XCTUnwrap(spots.first { $0.label.hasPrefix(starts) || $0.label.contains(starts) },
                      "\(starts) not on the bar: \(spots.map(\.label))",
                      file: file, line: line).frame
    }

    private func checkPlus(_ spots: [Spot], width: CGFloat, rings: Bool,
                           file: StaticString = #filePath, line: UInt = #line) throws {
        let plus = try spot(spots, "New terminal", file: file, line: line)
        let settings = try spot(spots, "Settings", file: file, line: line)
        let rail = try spot(spots, "Fleet rail", file: file, line: line)
        XCTAssertEqual(plus.width, SettingsButton.hit, accuracy: 0.5, file: file, line: line)
        XCTAssertEqual(plus.height, SettingsButton.hit, accuracy: 0.5, file: file, line: line)
        XCTAssertGreaterThanOrEqual(plus.minX, 0, file: file, line: line)
        XCTAssertLessThanOrEqual(plus.maxX, rail.minX, file: file, line: line)
        // Nothing overflows either way: the bar's own margin on the right, and
        // clear of the window's close, minimise and zoom buttons on the left.
        XCTAssertLessThanOrEqual(settings.maxX, width - 14 + 0.5, file: file, line: line)
        let first = try XCTUnwrap(spots.filter { $0.frame.width > 0 && $0.frame.width < width / 2 }
            .map(\.frame.minX).min(), file: file, line: line)
        XCTAssertGreaterThanOrEqual(first, BrandBarRules.trafficLightsInset - 0.5,
                                    file: file, line: line)
        if rings {
            // Each drawn ring says "… % used"; the rest are "+n".
            let drawn = spots.filter {
                $0.label.contains("% used") || $0.label.contains("usage windows")
            }
            XCTAssertFalse(drawn.isEmpty, "\(spots.map(\.label))", file: file, line: line)
            for ring in drawn {
                XCTAssertGreaterThanOrEqual(plus.minX, ring.frame.maxX - 0.5, file: file, line: line)
                XCTAssertGreaterThanOrEqual(ring.frame.minX, 0, file: file, line: line)
            }
        }
    }

    func testThePlusIsWholeInTheNarrowestBar() throws {
        let width = PanelPlacement.minWidth
        try checkPlus(try bar(width: width, accounts: 3), width: width, rings: true)
    }

    func testThePlusIsWholeInTheNarrowestBarWithNoRings() throws {
        let width = PanelPlacement.minWidth
        try checkPlus(try bar(width: width, accounts: 0), width: width, rings: false)
    }

    func testThePlusIsWholeInTheNarrowestBarWithRebuildShowing() throws {
        let width = PanelPlacement.minWidth
        let spots = try bar(width: width, accounts: 3, rebuild: true)
        try checkPlus(spots, width: width, rings: true)
        let rebuild = try spot(spots, "Rebuild")
        XCTAssertGreaterThanOrEqual(rebuild.minX, try spot(spots, "New terminal").maxX)
    }

    func testAWideBarKeepsEveryViewSegment() throws {
        let spots = try bar(width: 1600, accounts: 3)
        for segment in ["Dashboard", "Board", "Terminals", "Reports", "Autopilot",
                        "History", "Scouting"] {
            XCTAssertLessThanOrEqual(try spot(spots, segment).maxX, 1600)
        }
        XCTAssertFalse(spots.contains { $0.label.hasPrefix("View:") })
    }

    func testANarrowBarFoldsTheViewsIntoOneMenu() throws {
        let spots = try bar(width: PanelPlacement.minWidth, accounts: 3)
        XCTAssertTrue(spots.contains { $0.label.hasPrefix("View") },
                      "\(spots.map(\.label))")
    }

    func testABusyNarrowBarKeepsThePlusAndSettingsWithBackAndRebuild() throws {
        for width in [PanelPlacement.minWidth, 640] {
            let spots = try bar(width: width, accounts: 3, rebuild: true,
                                back: true, busy: true)
            try checkPlus(spots, width: width, rings: false)
            XCTAssertGreaterThanOrEqual(try spot(spots, "Back to").minX, 0)
            let rebuild = try spot(spots, "Rebuild")
            XCTAssertGreaterThanOrEqual(rebuild.minX, try spot(spots, "New terminal").maxX - 0.5)
            XCTAssertLessThanOrEqual(rebuild.maxX, try spot(spots, "Fleet rail").minX + 0.5)
        }
    }

    func testASpeedUpNeverPushesThePlusOrSettingsOffANarrowBar() throws {
        for width in [PanelPlacement.minWidth, 640] {
            for terminals in [false, true] {
                let spots = try bar(width: width, accounts: 3, rebuild: true, back: true,
                                    busy: true, speedUp: true, terminals: terminals)
                try checkPlus(spots, width: width, rings: false)
                XCTAssertLessThanOrEqual(try spot(spots, "Stop the speed-up").maxX,
                                         try spot(spots, "New terminal").minX)
            }
        }
    }

    func testABusyTallyNeverFoldsTheViewsWhereTheyFit() throws {
        for width in [CGFloat(1280), 1440] {
            let spots = try bar(width: width, accounts: 3, busy: true)
            XCTAssertFalse(spots.contains { $0.label.hasPrefix("View:") }, "\(width)")
            XCTAssertLessThanOrEqual(try spot(spots, "Scouting").maxX, width)
            XCTAssertLessThanOrEqual(try spot(spots, "Settings").maxX, width)
        }
    }
}
