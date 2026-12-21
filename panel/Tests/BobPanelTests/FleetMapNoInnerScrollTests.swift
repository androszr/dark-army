import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The dashboard's Map has no scroll of its own: the pane draws at its
/// natural height inside the page's one scroll.
final class FleetMapNoInnerScrollTests: XCTestCase {
    private static let stations = [FleetStation(id: "you", label: "you"),
                                   FleetStation(id: "tools", label: "tools"),
                                   FleetStation(id: "files", label: "files")]

    @MainActor
    private func host(available: Bool) -> (NSHostingView<AnyView>, NSWindow) {
        _ = NSApplication.shared
        let pane = FleetMapPane(
            agents: [],
            activity: FleetActivitySection(available: available,
                                           stations: available ? Self.stations : []),
            board: Board(), mission: MissionSection(), project: nil,
            visible: false, reduceMotion: true, selected: nil, onSelect: { _ in })
            .environment(\.fleetRailWidth, 664)
        let host = NSHostingView(rootView: AnyView(pane))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 700, height: 900),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        PumpWait.until(timeout: 5, step: 0.01) { host.layoutSubtreeIfNeeded(); return true }
        host.layoutSubtreeIfNeeded()
        return (host, window)
    }

    private static func scrollView(in view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView { return scroll }
        return view.subviews.lazy.compactMap { Self.scrollView(in: $0) }.first
    }

    @MainActor
    func testTheMapHostsNoScrollView() {
        let (host, window) = host(available: true)
        defer { window.close() }
        XCTAssertNil(Self.scrollView(in: host))
    }

    @MainActor
    func testTheMapReportsItsWholeHeight() {
        let (host, window) = host(available: true)
        defer { window.close() }
        let want = FleetMap.layout(width: 640, leads: 0, groupSizes: [],
                                   stations: FleetMap.rowStations(Self.stations).count).height
        XCTAssertGreaterThanOrEqual(Double(host.fittingSize.height), want)
    }

    @MainActor
    func testNoActivityStillHasAHeight() {
        let (host, window) = host(available: false)
        defer { window.close() }
        XCTAssertGreaterThanOrEqual(host.fittingSize.height, 80)
    }
}
