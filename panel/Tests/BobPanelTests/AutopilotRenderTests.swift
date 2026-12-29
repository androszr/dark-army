import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// Pictures of the Autopilot page and of a goal's card, drawn only when
/// `DARK_ARMY_LOOK_OUT` names a folder. Made-up projects; the client is never
/// started.
@MainActor
final class AutopilotRenderTests: XCTestCase {
    private typealias F = AutopilotFixtures

    func testDrawAutopilot() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        defer { DemoWindow.stopAccessibility() }
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var index = "<!doctype html><meta charset=\"utf-8\"><title>Autopilot</title>"
            + "<style>body{font:13px sans-serif}img{max-width:48%;vertical-align:top}</style>"
        let snapshot = try F.snapshot()
        let client = F.client(snapshot)

        func draw(_ name: String, size: NSSize, drawing: String, holds phrase: String,
                  detail: String = "All projects", framed: Bool = true, solidToo: Bool = false,
                  content: AnyView) throws {
            for light in [false, true] {
                for solid in solidToo ? [false, true] : [false] {
                    var look = LookOptions()
                    look.solidBars = solid
                    let window = DemoWindow(size: size, appearance: light ? .aqua : .darkAqua) {
                        HStack(spacing: 0) {
                            if framed {
                                WindowSidebar(
                                    client: client, board: BoardState(), place: .autopilot,
                                    folded: false, needs: NeedsYou(items: [F.asking]),
                                    terminalCount: 3, topInset: 0, onPlace: { _ in },
                                    onAgent: { _, _ in })
                                    .frame(width: WindowLayout.sidebar)
                            }
                            VStack(spacing: 0) {
                                if framed {
                                    LookToolbar(title: "Autopilot", detail: detail) { EmptyView() }
                                        .frame(height: Look.Size.toolbar)
                                }
                                content
                            }
                        }
                        .environment(\.lookOptions, look)
                        .background(Look.canvas)
                    }
                    window.settle(0.8)
                    XCTAssertTrue(window.words().contains(phrase), "\(name): \(window.words())")
                    let file = "\(name)-\(light ? "light" : "dark")\(solid ? "-solid" : "").png"
                    try window.write(to: out.appendingPathComponent(file))
                    window.close()
                    DemoWindow.stopAccessibility()
                    index += "<h3>\(file)</h3><img src=\"\(file)\">"
                    if !drawings.isEmpty {
                        index += "<img src=\"\(drawings)/\(drawing)\(light ? "--light" : "").webp\">"
                    }
                }
            }
        }

        let whole = NSSize(width: 1_440, height: 900)
        let small = NSSize(width: 960, height: 600)
        let page = try F.state(try F.page())
        let pane = AutopilotFrameTests.pane(page, client, needs: [F.asking])
        try draw("autopilot", size: whole, drawing: "pages-autopilot", holds: "Needs you",
                 solidToo: true, content: AnyView(pane))
        try draw("autopilot-narrow", size: small, drawing: "pages-autopilot--narrow",
                 holds: "Needs you", content: AnyView(pane))
        let stopped = AutopilotPageState(presses: LibraryFixtures.presses())
        stopped.apply(list: nil)
        try draw("autopilot-stopped", size: whole, drawing: "pages-empty-states-pages",
                 holds: "The goals did not load",
                 content: AnyView(AutopilotFrameTests.pane(stopped, client)))
        let lessons = try F.state(try F.page())
        lessons.lessonsShown = true
        lessons.lessons.take(try F.lessons())
        try draw("autopilot-lessons", size: whole, drawing: "pages-autopilot--lessons",
                 holds: "Earlier versions", detail: "Lessons for every pilot",
                 content: AnyView(AutopilotFrameTests.pane(lessons, client, needs: [F.asking])))
        let card = try XCTUnwrap(snapshot.board.cards.first { $0.id == "g1" })
        try draw("goal-card", size: NSSize(width: 720, height: 620),
                 drawing: "pages-goal-mission-map", holds: "Mission", framed: false,
                 content: AnyView(GoalMissionBand(client: client, card: card, page: page)
                    .padding(Look.Size.edge)
                    .frame(maxHeight: .infinity, alignment: .top)))
        try index.write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }
}
