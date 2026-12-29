import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Pictures of History and Scouting, drawn only when `DARK_ARMY_LOOK_OUT`
/// names a folder. Made-up projects; the client is never started.
@MainActor
final class HistoryScoutingRenderTests: XCTestCase {
    private typealias F = HistoryScoutingFixtures

    private func scouting(ticked: Bool) throws -> ScoutingPageState {
        let page = ScoutingPageState(presses: LibraryFixtures.presses())
        var list = try ScoutingPageTests.list([0, 1, 2], planned: 1, titles: [
            0: "Retry with growing waits before showing an error",
            1: "Say which links will never work",
            2: "Read the page again when the phone reconnects"])
        list.sources[0].inspiration = "Good apps hide the first failure: they wait and try again."
        list.pending = [try LibraryFixtures.decode([
            "card_id": "p1", "title": "example.net/maps-offline", "line": "Vex is reading it"])]
        list.scout = try LibraryFixtures.decode([
            "supported": true, "on": true, "hour": 7, "day": "Sun 27 Dec",
            "line": "Read 4 pages. 3 new ideas, one worth a plan.",
            "sources": [["id": "a", "title": "example.net/trails"],
                        ["id": "b", "title": "example.org/toy-trains"]]])
        page.take(list)
        if ticked { page.selection = Set(page.order) }
        return page
    }

    func testDrawHistoryAndScouting() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var page = "<!doctype html><meta charset=\"utf-8\"><title>History and Scouting</title>"
            + "<style>body{font:13px sans-serif}img{max-width:48%;vertical-align:top}</style>"

        func draw(_ name: String, size: NSSize, place: WindowPlace, client: DaemonClient,
                  drawing: String, holds phrase: String, solidToo: Bool = false,
                  ready: (() -> Void)? = nil, content: AnyView) throws {
            for light in [false, true] {
                for solid in solidToo ? [false, true] : [false] {
                    var look = LookOptions()
                    look.solidBars = solid
                    let window = DemoWindow(size: size, appearance: light ? .aqua : .darkAqua) {
                        HStack(spacing: 0) {
                            WindowSidebar(
                                client: client, board: BoardState(), place: place,
                                folded: false, needs: NeedsYou(items: []), terminalCount: 3,
                                topInset: 0, onPlace: { _ in }, onAgent: { _, _ in })
                                .frame(width: WindowLayout.sidebar)
                            VStack(spacing: 0) {
                                LookToolbar(title: place.title, detail: "All projects") { EmptyView() }
                                    .frame(height: Look.Size.toolbar)
                                content
                            }
                        }
                        .environment(\.lookOptions, look)
                        .background(Look.canvas)
                    }
                    window.settle(0.4)
                    ready?()
                    window.settle(0.6)
                    let words = window.words()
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
        let small = NSSize(width: 960, height: 600)
        let client = try F.client()
        try draw("history", size: whole, place: .history, client: client,
                 drawing: "pages-history", holds: "What to do next", solidToo: true,
                 content: AnyView(F.history(client)))
        try draw("history-narrow", size: small, place: .history, client: client,
                 drawing: "pages-history--narrow", holds: "What to do next",
                 content: AnyView(F.history(client)))
        let failed = try F.client()
        failed.insightsRefreshReason = "The insights are unavailable (HTTP 500)."
        failed.insightsRefreshFailed = true
        failed.historyLoad = .failed("")
        try draw("history-failed", size: whole, place: .history, client: failed,
                 drawing: "pages-empty-states-pages", holds: "The history did not load",
                 content: AnyView(F.history(failed)))
        let report = try F.insights()
        try draw("findings", size: NSSize(width: 960, height: 420), place: .history, client: client,
                 drawing: "pages-history-findings", holds: "Review & merge all",
                 content: AnyView(InsightsFindings(
                    findings: report.findings, open: "", range: report.range, onFinding: { _ in },
                    onOpenCard: { _ in }, onShowCard: { _ in }, onToggle: { _ in })
                    .padding(Look.Size.edge)
                    .frame(maxHeight: .infinity, alignment: .top)))
        for (name, size, ticked) in [("scouting", whole, false), ("scouting-ticked", whole, true),
                                     ("scouting-narrow", small, true)] {
            let state = try scouting(ticked: ticked)
            try draw(name, size: size, place: .scout, client: client,
                     drawing: size == small ? "pages-scouting--narrow" : "pages-scouting",
                     holds: ticked ? "3 ideas ticked" : "Retry with growing waits",
                     solidToo: name == "scouting",
                     ready: { state.openSources = ["2026-12-20-scouting-maps"] },
                     content: AnyView(F.scouting(state)))
        }
        try page.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }
}
