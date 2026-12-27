import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Pictures of the Library, drawn only when `DARK_ARMY_LOOK_OUT` names a
/// folder. Made-up projects; the client is never started.
@MainActor
final class LibraryRenderTests: XCTestCase {
    private var originalRoot: URL!
    private var tempRoot: URL!

    private func plan(_ title: String) -> String {
        """
        # \(title)

        **In one line:** The forecast page keeps yesterday's reading when the network drops.

        ## What you will see

        - The last forecast stays on screen with the time it was read.
        - A quiet line says the network is gone, and leaves when it returns.

        ## How it works

        The reply is kept on disk and read before the first request.

        ## Files to change

        - `Sources/Forecast/Store.swift`
        """
    }

    private func seed(_ source: LibrarySource, verdict: String,
                      root: String) async throws -> (LibraryState, DaemonClient) {
        typealias F = LibraryFixtures
        let day = { (name: String) in root + "/plans/" + name + ".md" }
        let waiting = [("c1", "Keep the last forecast when offline", "pocket-weather",
                        "2026-12-24-offline"),
                       ("c2", "Group the trails by how long they take", "trailhead-api",
                        "2026-12-22-group"),
                       ("c3", "Say which shop had the lowest price", "magpie",
                        "2026-12-21-lowest"),
                       ("c4", "Draw the rain radar on the hour", "pocket-weather",
                        "2026-12-19-radar")]
        let cards = waiting.map {
            F.card($0.0, title: $0.1, project: $0.2, root: root, plan: day($0.3))
        }
        var rows = waiting.map {
            F.row(day($0.3), title: $0.1, project: $0.2, day: String($0.3.prefix(10)),
                  card: $0.0, root: root)
        }
        rows += [("Cache the trail maps", "trailhead-api", "2026-12-18-maps"),
                 ("Round temperatures the way people read them", "pocket-weather",
                  "2026-12-15-round"),
                 ("Stop asking for the location twice", "pocket-weather", "2026-12-09-twice"),
                 ("Show when a price last changed", "magpie", "2026-12-03-changed")].map {
            F.row(day($0.2), title: $0.0, project: $0.1, day: String($0.2.prefix(10)),
                  root: root)
        }
        try FileManager.default.createDirectory(atPath: root + "/plans",
                                                withIntermediateDirectories: true)
        for row in rows {
            try plan(row["title"] as? String ?? "")
                .write(toFile: row["path"] as? String ?? "", atomically: true, encoding: .utf8)
        }
        let index = try F.index(rows)
        let client = DaemonClient()
        client.snapshot.board = try F.board(cards)
        let state = LibraryState(source: source, presses: F.presses())
        await state.loadPlans { index }
        let reports = try F.reports([
            F.report(root + "/r1.md", question: "Why is the first load slow?",
                     verdict: verdict, recommendation: verdict.isEmpty ? "needs-decision" : "build",
                     day: "2026-12-24", at: 3),
            F.report(root + "/r2.md", question: "Can the radar tiles be shared?",
                     verdict: "Yes, between the two maps.", project: "pocket-weather",
                     day: "2026-12-20", at: 2),
            F.report(root + "/r3.md", question: "Which shops change prices most?",
                     verdict: "Two of the nine, on Mondays.", project: "magpie",
                     day: "2026-12-12", at: 1),
        ])
        await state.loadReports { reports }
        if source == .reports {
            state.choose(report: root + "/r1.md")
            let body = try F.reportBody(
                root + "/r1.md", verdict: verdict,
                follow: ["Keep the last reply on disk", "Measure the first load again"],
                body: "## What was found\n\nThe app asks for every trail before it draws the "
                    + "first one.\n\n## What was not checked\n\nA slow network.\n")
            await state.loadReport { _ in body }
        } else if !source.showsPlans {
            try await seedProjects(state, client)
        } else {
            state.choose(plan: index.rows[0])
            await state.loadPlanDocument()
        }
        return (state, client)
    }

    /// Two projects' notes and rules, and six links.
    private func seedProjects(_ state: LibraryState, _ client: DaemonClient) async throws {
        typealias F = LibraryFixtures
        client.snapshot.enrollment = try F.enrollment(
            [(root: "/pw", name: "pocket-weather"), (root: "/ta", name: "trailhead-api"),
             (root: "/mg", name: "magpie")], words: 2)
        await state.loadNotes(["/pw", "/ta", "/mg"]) { root in
            root == "/mg" ? F.notes(root, []) : F.notes(root, [
                ("forecast source", "Open-Meteo, hourly. No key needed."),
                ("audience", "People checking rain before a walk, mostly on a phone."),
                ("never", "Ask for precise location. City level is enough for a forecast."),
            ])
        }
        await state.loadRules("/pw") { F.rules($0, words: 2, enforced: 4, judgment: 9) }
        state.chosenRules = "/pw"
        let links = [("Why small apps last", "running", "Magpie is reading it."),
                     ("A page behind a login", "refused", "Magpie does not take that address."),
                     ("How maps draw labels", "queued", "Waiting in Magpie's queue."),
                     ("A field guide to widgets", "failed", "Magpie could not file it."),
                     ("Offline tiles, done right", "filed", "Filed into the knowledge base.")]
        client.snapshot.magpie = try F.magpie(links.enumerated().map { index, link in
            ["id": "s-\(index)", "url": "https://example.org/\(index)", "title": link.0,
             "state": link.1, "detail": link.2, "at": "2026-12-25T1\(index):20:00+01:00"]
        })
        state.chosenLink = "s-3"
    }

    func testDrawTheLibrary() async throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        originalRoot = PanelPlacement.root
        tempRoot = try LibraryFixtures.folder()
        PanelPlacement.root = tempRoot
        defer {
            PanelPlacement.root = originalRoot
            try? FileManager.default.removeItem(at: tempRoot)
        }
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var page = "<!doctype html><meta charset=\"utf-8\"><title>The Library</title>"
            + "<style>body{font:13px sans-serif}img{max-width:48%;vertical-align:top}</style>"
        let now = DateComponents(calendar: .current, year: 2026, month: 12, day: 25,
                                 hour: 12).date ?? Date()

        func draw(_ name: String, size: NSSize, source: LibrarySource, verdict: String,
                  drawing: String, holds phrase: String,
                  solidToo: Bool = false) async throws {
            let (state, client) = try await seed(source, verdict: verdict,
                                                 root: tempRoot.path)
            for light in [false, true] {
                for solid in solidToo ? [false, true] : [false] {
                    var look = LookOptions()
                    look.solidBars = solid
                    let window = DemoWindow(size: size,
                                            appearance: light ? .aqua : .darkAqua) {
                        HStack(spacing: 0) {
                            WindowSidebar(
                                client: client, board: BoardState(), place: .library,
                                folded: false, needs: NeedsYou(items: []), terminalCount: 3,
                                topInset: 0, onPlace: { _ in }, onAgent: { _, _ in })
                                .frame(width: WindowLayout.sidebar)
                            VStack(spacing: 0) {
                                LibraryBar(state: state, client: client)
                                LibraryView(state: state, client: client, scope: [],
                                            reads: false, now: now)
                            }
                        }
                        .environment(\.lookOptions, look)
                        .background(Look.canvas)
                    }
                    window.settle(0.8)
                    let words = window.labels()
                    XCTAssertTrue(words.contains(phrase), "\(name): \(words)")
                    let file = "\(name)-\(light ? "light" : "dark")\(solid ? "-solid" : "").png"
                    try window.write(to: out.appendingPathComponent(file))
                    window.close()
                    DemoWindow.stopAccessibility()
                    page += "<h3>\(file)</h3><img src=\"\(file)\">"
                    if !drawings.isEmpty {
                        page += "<img src=\"\(drawings)/\(drawing)\(light ? "--light" : "").webp\">"
                    }
                }
            }
        }

        let whole = NSSize(width: 1_440, height: 900)
        try await draw("library-plans", size: whole, source: .plans,
                       verdict: "The list is read whole.", drawing: "pages-library", holds: "Waiting for your approval")
        try await draw("library-approve", size: whole, source: .approve,
                       verdict: "The list is read whole.", drawing: "pages-library", holds: "Approve the plan")
        try await draw("library-reports", size: whole, source: .reports,
                       verdict: "The list is read whole.", drawing: "pages-library",
                       holds: "The list is read whole.", solidToo: true)
        try await draw("library-report-unclear", size: whole, source: .reports,
                       verdict: "", drawing: "pages-library",
                       holds: "No clear answer yet")
        try await draw("library-plans-narrow", size: NSSize(width: 960, height: 600),
                       source: .plans, verdict: "x", drawing: "pages-library--narrow",
                       holds: "Approve the plan")

        let small = NSSize(width: 960, height: 600)
        for (name, size, source, drawing, phrase) in [
            ("library-knowledge", whole, LibrarySource.knowledge, "pages-library--knowledge", "Confirm"),
            ("library-rules", whole, .rules, "pages-library--rules", "Ask for a check"),
            ("library-magpie", whole, .magpie, "pages-magpie-on-mac", "Open Magpie"),
            ("library-rules-narrow", small, .rules, "pages-library--rules", "Ask for a check"),
            ("library-magpie-narrow", small, .magpie, "pages-magpie-on-mac", "Open Magpie"),
        ] {
            try await draw(name, size: size, source: source, verdict: "x", drawing: drawing,
                           holds: phrase)
        }
        let (held, client) = try await seed(.knowledge, verdict: "x", root: tempRoot.path)
        held.choose(note: NoteID(root: "/pw", key: "never"))
        for light in [false, true] {
            let window = DemoWindow(size: NSSize(width: 720, height: 720),
                                    appearance: light ? .aqua : .darkAqua) {
                LibraryWindowRoot(state: held, client: client, reads: false, now: now,
                                  onOpenCard: { _ in }, onShowOnBoard: { _ in }, onRules: { _ in })
            }
            window.settle(0.8)
            XCTAssertTrue(window.labels().contains("Mark as archived"), window.labels())
            let file = "reader-window-\(light ? "light" : "dark").png"
            try window.write(to: out.appendingPathComponent(file))
            window.close()
            page += "<h3>\(file)</h3><img src=\"\(file)\">"
        }

        // The piece's own states.
        let link = WindowLink.live
        let empty = LookEmptyPage(symbol: "doc.text", title: "No plans yet",
                                  detail: "Agents write one before they build.",
                                  verb: LookVerb(id: "board", title: "Open the Board",
                                                 role: .outlined, action: {}))
        var failed = Fetched<Int>()
        failed.take(nil, isEmpty: { _ in false })
        var old = Fetched<Int>()
        old.take(1, isEmpty: { _ in false }, now: now)
        old.take(nil, isEmpty: { _ in false })
        var none = Fetched<Int>()
        none.take(0, isEmpty: { $0 == 0 })
        for light in [false, true] {
            let window = DemoWindow(size: NSSize(width: 520, height: 900),
                                    appearance: light ? .aqua : .darkAqua) {
                VStack(spacing: 24) {
                    ForEach(Array([Fetched<Int>(), failed, none, old].enumerated()),
                            id: \.offset) { _, fetched in
                        FetchedPage(thing: "The plans", reading: "Reading the plans",
                                    state: fetched, link: link, empty: empty,
                                    retry: {}) { _ in
                            Text("The list stays on screen.").lookFont(.body)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .padding(Look.Size.edge)
                .background(Look.canvas)
            }
            window.settle(0.8)
            let file = "piece-states-\(light ? "light" : "dark").png"
            try window.write(to: out.appendingPathComponent(file))
            window.close()
            page += "<h3>\(file)</h3><img src=\"\(file)\">"
            if !drawings.isEmpty {
                page += "<img src=\"\(drawings)/pages-empty-states-pages\(light ? "--light" : "").webp\">"
            }
        }
        try page.write(to: out.appendingPathComponent("index.html"),
                       atomically: true, encoding: .utf8)
    }
}

/// The window's toolbar as the Library fills it, for a picture.
private struct LibraryBar: View {
    @ObservedObject var state: LibraryState
    let client: DaemonClient

    var body: some View {
        var bar = PlaceBar(title: "Library", detail: "All projects")
        bar.search = .page(state.search)
        bar.freshness = state.freshness
        if state.sourcesInMenu {
            bar.menu = PlaceMenu(title: state.source.title, symbol: state.source.symbol,
                                 rows: [], pick: { _ in })
        }
        bar.buttons = [LookBarButton(id: "refresh", symbol: "arrow.clockwise",
                                     label: "Refresh", action: {})]
        return WindowToolbar(
            client: client, bar: bar, board: BoardState(),
            needs: 0, folded: false, canBack: true, canForward: false,
            columnOpen: false, columnWaiting: false,
            columnHint: "Show the Chief Agent column", searchRequest: 0,
            onBack: {}, onForward: {}, onLabel: {}, onColumn: {}, onNewCard: {},
            onFind: {}, onShortcuts: {}, onFlags: {}, onSettings: {},
            onSearchFocus: { _ in }, onNewTerminal: {}, listShown: .constant(false),
            list: { AnyView(EmptyView()) })
    }
}
