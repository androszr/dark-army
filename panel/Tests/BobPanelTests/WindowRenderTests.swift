import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The frame drawn to pictures, only when `DARK_ARMY_LOOK_OUT` names a folder:
/// twelve whole windows (dark) and six pieces (dark and light), each in glass
/// and solid, from made-up data, and an index page with each picture beside
/// its drawing.
@MainActor
final class WindowRenderTests: XCTestCase {
    private enum Situation { case live, silent, welcome }

    private func client(_ situation: Situation) throws -> DaemonClient {
        let client = try crowdedClient()
        client.snapshot = try madeUpSnapshot()
        if situation == .welcome {
            // A first run: nothing enrolled, nothing filed, nobody working.
            let frame: [String: Any] = [
                "generated_at": Date().timeIntervalSince1970,
                "enrollment": ["available": true, "enrolled": [Any](), "pending": [Any](),
                               "other": 0,
                               "checklist": ["available": true, "roots": [Any]()]],
            ]
            var first = try DemoShotsTests.decode(frame, as: Snapshot.self)
            first.agentsStamp = first.generatedAt
            client.snapshot = first
        }
        if situation == .silent {
            client.connected = false
            client.refreshLink(now: Date().addingTimeInterval(60))
        }
        return client
    }

    private struct Window {
        let name: String
        let drawing: String
        let size: NSSize
        var place: WindowPlace = .dashboard
        var situation: Situation = .live
        var agent = false
        var chief = false
        var columnHidden = false
        /// The place's own docked panel, closed until somebody opens it.
        var sideOpen = false
    }

    func testDrawTheFrame() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        // The drawings stand beside the pictures when their folder is named.
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var page = "<!doctype html><meta charset=\"utf-8\"><title>The window's frame</title>"
            + "<style>body{font:13px sans-serif}img{max-width:48%;vertical-align:top}</style>"
        func list(_ name: String, _ drawing: String) {
            var beside = ""
            if !drawings.isEmpty, !drawing.isEmpty {
                let path = URL(fileURLWithPath: drawings).appendingPathComponent(drawing)
                XCTAssertTrue(FileManager.default.fileExists(atPath: path.path), drawing)
                beside = "<img src=\"\(path.absoluteString)\">"
            }
            page += "<figure><figcaption>\(name) / \(drawing)</figcaption>"
                + "<img src=\"\(name)\"> \(beside)</figure>"
        }

        let wide = NSSize(width: 1440, height: 900)
        let floor = NSSize(width: 960, height: 600)
        let windows = [
            Window(name: "wide", drawing: "shell-window-wide", size: wide),
            Window(name: "board", drawing: "shell-view-switch", size: wide, place: .board),
            Window(name: "agent-split", drawing: "shell-wide-pane",
                   size: NSSize(width: 1600, height: 1000), place: .board, agent: true),
            Window(name: "floor", drawing: "shell-window--min", size: floor),
            Window(name: "floor-chief", drawing: "shell-window-narrow-chief",
                   size: floor, chief: true),
            Window(name: "column-hidden", drawing: "shell-column-hidden", size: wide,
                   columnHidden: true),
            Window(name: "silent", drawing: "shell-offline", size: wide, situation: .silent),
            Window(name: "floor-silent", drawing: "shell-offline--narrow", size: floor,
                   situation: .silent),
            Window(name: "welcome", drawing: "shell-first-run", size: wide,
                   situation: .welcome),
            // The two agents' windows, which have no drawing of their own: the
            // panel open, closed, and floating over a narrow window.
            Window(name: "delivery-open", drawing: "", size: wide, place: .delivery,
                   sideOpen: true),
            Window(name: "scout-closed", drawing: "", size: wide, place: .scout),
            Window(name: "scout-narrow", drawing: "", size: floor, place: .scout,
                   chief: true),
        ]
        for shot in windows {
            for solid in [false, true] {
                let client = try client(shot.situation)
                let nav = WindowNav()
                nav.go(shot.place)
                nav.column = ChiefColumnState(flips: shot.columnHidden ? [.dashboard]
                                                  : shot.sideOpen ? [shot.place] : [])
                if shot.agent {
                    nav.openAgent(try XCTUnwrap(client.snapshot.agents.running.first?.id))
                }
                var look = LookOptions()
                look.solidBars = solid
                let window = DemoWindow(size: shot.size) {
                    PanelView(client: client, board: BoardState(), nav: nav)
                        .environment(\.lookOptions, look)
                }
                window.settle(0.5)
                if shot.chief {
                    nav.column.overlayOpen = true
                    window.settle(0.5)
                }
                let name = "\(shot.name)-\(solid ? "solid" : "glass").png"
                try window.write(to: out.appendingPathComponent(name))
                window.close()
                list(name, shot.drawing.isEmpty ? "" : "\(shot.drawing).webp")
            }
        }
        try drawPieces(out: out, list: list)
        try page.write(to: out.appendingPathComponent("index.html"),
                       atomically: true, encoding: .utf8)
    }

    private func drawPieces(out: URL, list: (String, String) -> Void) throws {
        let client = try client(.live)
        let rows = client.snapshot.agents.waiting.map { SectionRow(agent: $0, category: .waiting) }
        let needs = NeedsYou.build(rows: rows, prompts: client.snapshot.permissions,
                                   cards: client.snapshot.board.cards,
                                   now: client.snapshot.agentsStamp,
                                   fleet: client.snapshot.agents)
        let banners = try self.client(.silent)
        banners.snapshot.board.dispatchEnabled = false
        banners.snapshot.reconcilerAvailable = false
        let bar = PlaceBar(title: "Dashboard", detail: "All projects · live")
        let entries = CommandPalette.entries(
            selected: "Vex",
            agents: (client.snapshot.agents.running + client.snapshot.agents.waiting).map {
                CommandPalette.AgentFact(id: $0.id, name: $0.nickname,
                                         project: $0.project, state: "working")
            },
            cards: client.snapshot.board.cards.map {
                CommandPalette.CardFact(id: $0.id, root: $0.root, title: $0.title,
                                        column: BoardColumn(rawValue: $0.column)?.title ?? $0.column,
                                        project: $0.project)
            },
            projects: client.snapshot.board.projects.enumerated().map {
                CommandPalette.ProjectFact(name: $0.element.name, number: $0.offset + 1)
            },
            settings: SettingsSectionID.allCases.map { (id: $0.rawValue, title: $0.title) })
        let pieces: [(name: String, drawing: String, size: NSSize, view: () -> AnyView)] = [
            ("toolbar", "shell-top-bar", NSSize(width: 960, height: Look.Size.toolbar), {
                AnyView(WindowToolbar(
                    client: client, bar: bar, board: BoardState(),
                    needs: needs.count, folded: false, canBack: true, canForward: false,
                    columnOpen: true, columnWaiting: false,
                    columnHint: "Hide the Chief Agent column", searchRequest: 0,
                    onBack: {}, onForward: {}, onLabel: {}, onColumn: {}, onNewCard: {},
                    onFind: {}, onShortcuts: {}, onFlags: {}, onSettings: {},
                    onSearchFocus: { _ in }, onNewTerminal: {}, listShown: .constant(false),
                    list: { AnyView(EmptyView()) }))
            }),
            ("sidebar", "shell-project-rail", NSSize(width: WindowLayout.sidebar, height: 820), {
                AnyView(WindowSidebar(
                    client: client, board: BoardState(), place: .dashboard, folded: false,
                    needs: needs, terminalCount: 3, topInset: 0,
                    onPlace: { _ in }, onAgent: { _, _ in }))
            }),
            ("needs-list", "shell-status-tally", NSSize(width: NeedsYouList.width, height: 300), {
                AnyView(NeedsYouList(needs: needs, agents: client.snapshot.agents,
                                     open: { _ in }, close: {}))
            }),
            ("banners", "shell-banners", NSSize(width: 960, height: 240), {
                AnyView(VStack(spacing: 0) {
                    WindowBanners(client: banners)
                    Spacer(minLength: 0)
                })
            }),
            ("palette", "shell-command-palette",
             NSSize(width: CommandPaletteView.width, height: CommandPaletteView.height), {
                AnyView(CommandPaletteView(entries: entries, choose: { _ in }, close: {}))
            }),
            ("shortcuts", "shell-keyboard--sheet", NSSize(width: ShortcutSheet.width, height: 560), {
                AnyView(ShortcutSheet(close: {}))
            }),
        ]
        for piece in pieces {
            for light in [false, true] {
                for solid in [false, true] {
                    var look = LookOptions()
                    look.solidBars = solid
                    let window = DemoWindow(size: piece.size,
                                            appearance: light ? .aqua : .darkAqua) {
                        piece.view()
                            .environment(\.lookOptions, look)
                            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
                            // A light piece stands on a light page: the
                            // frame's own ground follows the appearance.
                            .background(light ? Color(white: 0.95) : Theme.bg)
                    }
                    window.settle(0.5)
                    let name = "\(piece.name)-\(light ? "light" : "dark")-\(solid ? "solid" : "glass").png"
                    try window.write(to: out.appendingPathComponent(name))
                    window.close()
                    list(name, "\(piece.drawing)\(light ? "--light" : "").webp")
                }
            }
        }
    }
}
