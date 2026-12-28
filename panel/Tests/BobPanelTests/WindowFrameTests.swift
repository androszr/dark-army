import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The demo day's made-up fleet and board.
@MainActor
func madeUpSnapshot() throws -> Snapshot {
    let day = try DemoShotsTests.loadDay()
    return try DemoShotsTests.decode(day.main, as: Snapshot.self)
}

/// A window already on the Board: it opens on the Dashboard by itself.
@MainActor
func boardNav() -> WindowNav {
    let nav = WindowNav()
    nav.go(.board)
    return nav
}

/// The frame mounted off screen with a client that was never started.
@MainActor
final class WindowFrameTests: XCTestCase {
    private func mount(_ place: WindowPlace, size: NSSize,
                       nav: WindowNav, solid: Bool = false) throws -> (NSWindow, NSView) {
        _ = NSApplication.shared
        let client = DaemonClient()
        client.snapshot = try madeUpSnapshot()
        // A name long enough to need cutting.
        if var project = client.snapshot.board.projects.first {
            project.name = "a-very-long-project-name-that-never-ends-at-all"
            client.snapshot.board.projects.append(project)
        }
        nav.go(place)
        var look = LookOptions()
        look.solidBars = solid
        let view = PanelView(client: client, board: BoardState(), nav: nav)
            .environment(\.lookOptions, look)
        let host = NSHostingView(rootView: view)
        host.sizingOptions = []
        let window = NSWindow(contentRect: NSRect(origin: NSPoint(x: -20_000, y: -20_000), size: size),
                              styleMask: [.titled, .resizable, .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.toolbar = NSToolbar(identifier: "bob-window-test")
        window.toolbarStyle = .unified
        window.contentView = host
        window.orderBack(nil)
        RunLoop.main.run(until: Date().addingTimeInterval(0.4))
        host.layoutSubtreeIfNeeded()
        return (window, host)
    }

    override func tearDown() async throws { DemoWindow.stopAccessibility() }

    /// Every place at the floor, chief, leads and support included: no
    /// button, scroll area, toolbar part or sidebar row leaves the window or
    /// sits on another. A page that asks for more than it was given is pushed
    /// over an edge and fails here.
    func testEveryPlaceIsDrawnWholeAtTheFloor() throws {
        XCTAssertEqual(PanelPlacement.minWidth, 960)
        XCTAssertEqual(PanelPlacement.minHeight, 600)
        XCTAssertEqual(WindowLayout.minWidth, 960)
        XCTAssertEqual(WindowLayout.minHeight, 600)
        _ = NSApplication.shared
        let size = NSSize(width: 960, height: 600)
        for (place, solid) in WindowPlace.allCases.map({ ($0, false) }) + [(.dashboard, true)] {
            let client = try crowdedClient()
            // The Chief Agent's and support's places follow the tab shown, so
            // the fleet needs one of each and it has to be the chosen one.
            client.snapshot.mission.tabs = [
                MissionTab(id: "chief", alive: true, chief: true),
                MissionTab(id: "support", alive: true, support: true),
                MissionTab(id: "delivery", alive: true, delivery: true),
                MissionTab(id: "scout", alive: true, scout: true),
            ]
            let choice = MissionTabChoice.shared
            let chosen = choice.selected
            choice.selected = [.chief, .support, .delivery, .scout].contains(place)
                ? place.rawValue : ""
            defer { choice.selected = chosen }
            let nav = WindowNav()
            nav.go(place)
            var look = LookOptions()
            look.solidBars = solid
            let window = DemoWindow(size: size) {
                PanelView(client: client, board: BoardState(), nav: nav)
                    .environment(\.lookOptions, look)
            }
            defer { window.close() }
            window.settle(0.6)
            XCTAssertEqual(nav.spot.place, place)
            let all = buttons(in: window)
            XCTAssertGreaterThan(all.count, 8, place.rawValue)
            let sidebar = WindowLayout.foldedSidebar(trafficLightsRight: nav.trafficLightsRight,
                                                     scale: 1) + WindowLayout.inset
            let bar = all.filter { $0.frame.minX >= sidebar && $0.frame.midY < Look.Size.toolbar }
            // The places, projects and agents scroll above the pinned More
            // rows: each counts for the part of it the scroll area shows, and
            // that area must end before the pinned rows begin.
            let more = ["Autopilot", "History", "Testing Machines"]
            let list = try XCTUnwrap(scrollAreas(in: window).first { $0.maxX <= sidebar + 1 },
                                     place.rawValue)
            let rows = all.filter { $0.frame.maxX <= sidebar + 1 }.compactMap { row in
                if more.contains(where: { row.label.hasPrefix($0) }) { return row }
                let shown = row.frame.intersection(list)
                return shown.isNull || shown.height < 1 ? nil : (label: row.label, frame: shown)
            }
            let pinned = rows.filter { row in more.contains { row.label.hasPrefix($0) } }
            XCTAssertEqual(pinned.count, 3, place.rawValue)
            XCTAssertTrue(pinned.allSatisfy { $0.frame.minY >= list.maxY - 1 }, place.rawValue)
            XCTAssertGreaterThan(bar.count, 3, place.rawValue)
            XCTAssertEqual(overlaps(bar), [], place.rawValue)
            XCTAssertEqual(overlaps(rows), [], place.rawValue)
            for button in bar + rows {
                XCTAssertGreaterThanOrEqual(button.frame.minY, -1, "\(place) \(button.label)")
                XCTAssertLessThanOrEqual(button.frame.maxY, size.height + 1,
                                         "\(place) \(button.label) \(button.frame)")
                XCTAssertLessThanOrEqual(button.frame.maxX, size.width + 1,
                                         "\(place) \(button.label) \(button.frame)")
            }
            // The Board's lanes scroll sideways, so a card in a lane further
            // along is past the right edge; its left edge and its scroll
            // area are held like any other page's.
            for button in all {
                XCTAssertGreaterThanOrEqual(button.frame.minX, -1,
                                            "\(place) \(button.label) \(button.frame)")
                if place != .board {
                    XCTAssertLessThanOrEqual(button.frame.maxX, size.width + 1,
                                             "\(place) \(button.label) \(button.frame)")
                }
            }
            for area in scrollAreas(in: window) {
                XCTAssertGreaterThanOrEqual(area.minX, -1, "\(place) scroll area \(area)")
                XCTAssertLessThanOrEqual(area.maxX, size.width + 1,
                                         "\(place) scroll area \(area)")
            }
        }
    }

    /// The toolbar is drawn under the title bar: a press there must reach the
    /// view's own controls.
    func testAPressInTheTitleBarRowReachesTheContent() throws {
        let (window, host) = try mount(.board, size: NSSize(width: 1280, height: 800), nav: WindowNav())
        defer { window.close() }
        let frame = try XCTUnwrap(host.superview)
        // The middle of the toolbar row, 26pt under the top edge.
        let point = NSPoint(x: 900, y: frame.bounds.height - 26)
        let hit = frame.hitTest(point)
        XCTAssertTrue(hit?.isDescendant(of: host) == true, "hit \(String(describing: hit))")
    }
}

/// An off-screen frame reads nothing from the Dark Army running on this Mac.
@MainActor
final class WindowNeverStartedClientTests: XCTestCase {
    func testAClientNobodyStartedAsksNobody() {
        let client = DaemonClient()
        XCTAssertEqual(client.request("/api/vitals-history").url?.port, 0)
        // Hidden, `start()` opens no stream and still marks the app's client.
        client.visible = false
        client.start()
        // Closed until the menu bar vouches for the port: a desk token.
        XCTAssertEqual(client.request("/api/state").url?.port, 0)
        client.context.deskToken = "desk"
        XCTAssertEqual(client.request("/api/state").url?.port, 19874)
        client.cardHold.thread.store([], for: "k")
        client.context.apiBlocked = "taken"
        XCTAssertEqual(client.request("/api/state").url?.port, 0)
        XCTAssertNil(client.cardHold.thread.value(for: "k"))
        // A menu bar from before the token sends none, and is still ours.
        client.context = DaemonClient.PanelContext()
        client.context.olderApp = true
        XCTAssertEqual(client.request("/api/state").url?.port, 19874)
    }
}
