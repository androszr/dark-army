import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The demo day with three Claude accounts' limits and long project names.
@MainActor
func crowdedClient() throws -> DaemonClient {
    let client = DaemonClient()
    var snapshot = try madeUpSnapshot()
    let names = ["a-very-long-project-name-that-never-ends-at-all",
                 "another-equally-long-project-name-for-the-sidebar"]
    if let project = snapshot.board.projects.first {
        for (at, name) in names.enumerated() {
            var next = project
            next.name = name
            next.root = "\(project.root)-\(at)"
            snapshot.board.projects.append(next)
        }
    }
    client.snapshot = snapshot
    var bars: [[String: Any]] = []
    for account in ["", "work", "client"] {
        for (kind, label, percent) in [("session", "5h", 78), ("weekly_all", "7d", 41)] {
            bars.append(["kind": kind, "label": label, "percent": percent,
                         "provider": "claude", "account": account,
                         "account_label": account.isEmpty ? "Main" : account,
                         "title": label,
                         "resets_at": Date().timeIntervalSince1970 + 7_200])
        }
    }
    bars.append(["kind": "session", "label": "5h", "percent": 22, "provider": "codex",
                 "title": "5h"])
    client.usage = try DemoShotsTests.decode(["limits": ["bars": bars]],
                                             as: UsageReport.self).bars
    client.visible = true
    client.connected = true
    return client
}

/// Every button the accessibility tree names, in the window's own points,
/// from the top-left corner.
@MainActor
func buttons(in window: DemoWindow) -> [(label: String, frame: CGRect)] {
    window.elements().compactMap { element in
        guard element.accessibilityRole?() == .button,
              let screen: NSRect = element.accessibilityFrame?(),
              screen.width > 1, screen.height > 1 else { return nil }
        let inside = window.window.convertFromScreen(screen)
        let label = (element.accessibilityLabel?() ?? nil) ?? ""
        return (label, CGRect(x: inside.minX, y: window.size.height - inside.maxY,
                              width: inside.width, height: inside.height))
    }
}

/// Two buttons on the same pixels, neither inside the other.
func overlaps(_ all: [(label: String, frame: CGRect)]) -> [String] {
    var out: [String] = []
    for (i, a) in all.enumerated() {
        for b in all.dropFirst(i + 1) {
            let cross = a.frame.intersection(b.frame)
            guard !cross.isNull, cross.width > 2, cross.height > 2,
                  !a.frame.insetBy(dx: -1, dy: -1).contains(b.frame),
                  !b.frame.insetBy(dx: -1, dy: -1).contains(a.frame) else { continue }
            out.append("\(a.label) \(a.frame) / \(b.label) \(b.frame)")
        }
    }
    return out
}

/// The outermost scroll areas, in the window's own points from the top-left
/// corner. One inside another may hold lanes scrolled out of sight.
@MainActor
func scrollAreas(in window: DemoWindow) -> [CGRect] {
    var out: [CGRect] = []
    func walk(_ view: NSView) {
        guard !view.isHidden else { return }
        if view is NSScrollView {
            let inside = view.convert(view.bounds, to: nil)
            out.append(CGRect(x: inside.minX, y: window.size.height - inside.maxY,
                              width: inside.width, height: inside.height))
            return
        }
        view.subviews.forEach(walk)
    }
    if let content = window.window.contentView { walk(content) }
    return out
}

/// A width a test drags, and the view held to it at the window's left.
private final class WidthHolder: ObservableObject {
    @Published var width: CGFloat
    init(_ width: CGFloat) { self.width = width }
}

private struct Resized<Content: View>: View {
    @ObservedObject var holder: WidthHolder
    @ViewBuilder var content: () -> Content

    var body: some View {
        content()
            .frame(width: holder.width)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }
}

@MainActor
final class WindowOverlapTests: XCTestCase {
    override func setUp() async throws { _ = NSApplication.shared }
    override func tearDown() async throws { DemoWindow.stopAccessibility() }

    func testTheToolbarHoldsTogetherAtItsFloor() throws {
        let client = try crowdedClient()
        let width = WindowLayout.toolbarFloor
        let size = NSSize(width: width, height: 120)
        var bar = PlaceBar(title: "Terminals",
                           detail: "All projects · 24 open · sorted by name, turned round",
                           search: .board)
        // The board's View menu, its icon alone this narrow.
        bar.menu = PlaceMenu(title: "View", symbol: "slider.horizontal.3",
                             rows: [("epics", "Show cards in epics", true)],
                             parts: [("Sort cards by", [("sort:name", "Name", true)]),
                                     ("", [("turn", "Turn the order round", false)])],
                             shrinks: true, pick: { _ in })
        // Ship's box and the arrow beside New card are there too.
        var out = DeployProject()
        out.project = "alpha"
        out.branches = [DeployBranch()]
        client.snapshot.board.deploy = DeployGroup(available: true, projects: [out])
        let state = BoardState()
        state.projectFilter = []
        state.draftNotice = "The list changed; nothing was deleted."
        // The board's Cards | Lines, which a narrow bar leaves out.
        bar.segments = [("cards", "Cards"), ("lines", "Lines")]
        bar.segment = .constant("cards")
        let shown = WidthHolder(width)
        let window = DemoWindow(size: NSSize(width: 900, height: size.height)) {
            Resized(holder: shown) { VStack(spacing: 0) {
                WindowToolbar(client: client, bar: bar, board: state,
                              needs: 12, folded: false,
                              canBack: true, canForward: true, columnOpen: false,
                              columnWaiting: true, columnHint: "Show the Chief Agent",
                              searchRequest: 0, onBack: {}, onForward: {}, onLabel: {},
                              onColumn: {}, onNewCard: {}, onFind: {}, onShortcuts: {},
                              onFlags: {}, onSettings: {}, onSearchFocus: { _ in },
                              onNewTerminal: {}, listShown: .constant(false),
                              list: { AnyView(EmptyView()) })
                Spacer(minLength: 0)
            } }
        }
        defer { window.close() }
        DemoWindow.startAccessibility()
        /// The one window dragged to `width`: every button inside it, none on
        /// another.
        func holds(_ width: CGFloat, filtered: Bool) {
            state.projectFilter = filtered ? ["alpha"] : []
            shown.width = width
            let segments = width >= WindowLayout.menuBarSegmentsFrom
            window.rest(hold: 0.09) {
                let end = buttons(in: window).map(\.frame.maxX).max() ?? 0
                return abs(end - width) < 40 && window.says("Lines") == segments
            }
            let how = "\(width) \(filtered ? "one project" : "all projects")"
            let all = buttons(in: window)
            XCTAssertGreaterThan(all.count, 4, how)
            XCTAssertTrue(window.says("View"), "the menu is still named, \(how)")
            XCTAssertEqual(window.says("Lines"), segments, how)
            XCTAssertEqual(overlaps(all), [], how)
            for button in all {
                XCTAssertGreaterThanOrEqual(button.frame.minX, -1, "\(how) \(button.label)")
                XCTAssertLessThanOrEqual(button.frame.maxX, width + 1,
                                         "\(how) \(button.label) \(button.frame)")
            }
        }
        // The narrowest of each of the bar's steps: a wider bar of the same
        // step only has more room. No width twice running, so each is waited
        // for by where the bar ends.
        for filtered in [false, true] {
            holds(width, filtered: filtered)
            holds(WindowLayout.compactToolbarBelow, filtered: filtered)
            holds(WindowLayout.menuBarSegmentsFrom, filtered: filtered)
        }
    }

    /// The goal, the project and Ship on the board, with names of forty
    /// letters, at every width the plan names and at the largest text.
    func testTheBoardsLinesAndShipHoldTogether() throws {
        let name = "a-project-name-of-forty-letters-altogether"
        var shown = try madeUpSnapshot().board
        for at in shown.cards.indices {
            shown.cards[at].project = name
            shown.cards[at].root = "/sample/one"
            shown.cards[at].isolation = "on"
        }
        for n in 1...2 {
            var goal = BoardCard()
            goal.id = "goal\(n)"
            goal.title = "A goal whose name is forty letters, number \(n)"
            goal.kind = "goal"
            goal.goalOn = true
            goal.project = name
            goal.column = "in_progress"
            shown.cards.append(goal)
        }
        var figures = QueueLine(project: name, queued: 3, queueLimit: 20, taken: 1, places: 4)
        figures.root = "/sample/one"
        shown.queueLines = [figures]
        shown.parallelChoices = [1, 2, 3, 4]
        var out = DeployProject()
        out.root = "/sample/one"
        out.project = name
        out.mergeOffered = true
        var branch = DeployBranch()
        branch.name = "idea/" + name
        branch.subject = name
        out.branches = [branch]
        shown.deploy = DeployGroup(available: true, projects: [out])
        let largest = PanelScale.factor(PanelScale.steps.last?.percent ?? 100)
        DemoWindow.startAccessibility()
        for width: CGFloat in [960, 1_100, 1_440, 960 / largest] {
            for ship in [false, true] {
                let client = DaemonClient()
                client.snapshot.board = shown
                let state = BoardState()
                state.query = ""
                state.projectFilter = [name]
                state.shipOpen = ship
                let window = DemoWindow(size: NSSize(width: width, height: 800)) {
                    BoardView(client: client, state: state, onStartProject: { _ in },
                              onSetLimit: { _, _ in }, onSetIsolation: { _, _ in },
                              onOpenGoal: { _ in })
                }
                defer { window.close() }
                window.rest { window.says("Close Ship") == ship }
                let all = buttons(in: window)
                XCTAssertGreaterThan(all.count, 3)
                // Lying over the columns it covers what stands under it.
                if !(ship && BoardShip.over(width)) { XCTAssertEqual(overlaps(all), [], "\(width) \(ship)") }
                for button in all {
                    XCTAssertLessThanOrEqual(button.frame.maxX, width + 1,
                                             "\(width) \(button.label) \(button.frame)")
                }
            }
        }
    }

    func testADraggedColumnLeavesTheToolbarItsFloor() {
        for window: CGFloat in [1_100, 1_280, 1_600] {
            for sidebar: CGFloat in [80, WindowLayout.sidebar, WindowLayout.sidebarMax] {
                let column = WindowLayout.dockedColumn(dragged: WindowLayout.columnMax,
                                                       window: window, sidebar: sidebar)
                XCTAssertGreaterThanOrEqual(column, WindowLayout.columnSqueezed)
                XCTAssertGreaterThanOrEqual(
                    window - sidebar - WindowLayout.inset - 1 - column,
                    WindowLayout.toolbarFloor - 1, "\(window) \(sidebar)")
            }
        }
    }

    /// The window's buttons are not scaled with the text, so the folded
    /// sidebar clears them at every panel size.
    func testTheFoldedSidebarClearsTheWindowButtonsAtEveryTextSize() {
        for step in PanelScale.steps {
            let scale = PanelScale.factor(step.percent)
            let width = WindowLayout.foldedSidebar(trafficLightsRight: 79, scale: scale)
            XCTAssertGreaterThanOrEqual(width * scale, 79 + WindowLayout.inset - 0.5,
                                        "\(step.percent)")
        }
    }
}
