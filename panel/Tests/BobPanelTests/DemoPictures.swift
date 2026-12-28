import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The Mac screens of the README, each the whole window as `main.swift`
/// builds it, at three pixels a point (`docs/images/SHOTS.md`).
///
/// `DemoShotsTests.testRenderDemoShots` calls `render` after its own layers.
/// Every place is reached through `WindowNav`, never by a click at a
/// measured point, so a screen that moves is drawn again by the same command.
@MainActor
enum DemoPictures {
    static let pixelsPerPoint: CGFloat = 3

    struct Stage {
        /// The day while everybody works, the one most pictures show.
        let client: DaemonClient
        /// The same day with Cipher's question open.
        let askingClient: DaemonClient
        let firstRunClient: DaemonClient
        let out: URL
    }

    /// One window size for every page, so the pictures share one scale.
    static let windowSize = NSSize(width: 1280, height: 800)

    static func render(_ stage: Stage) throws {
        let frame = DemoWindowFrame.measured()
        func shoot(_ file: String, client: DaemonClient? = nil, at spot: WindowSpot,
                   size: NSSize? = nil, column: Bool? = nil, settle: TimeInterval = 1.6,
                   board: BoardState? = nil,
                   then: (DemoWindow, WindowNav) throws -> Void = { _, _ in }) throws {
            let nav = WindowNav()
            nav.column = ChiefColumnState(flips: (column ?? ChiefColumnState.defaultOpen(spot.place))
                == ChiefColumnState.defaultOpen(spot.place) ? [] : [spot.place])
            nav.sidebarFolded = false
            nav.sidebarWidth = WindowLayout.sidebar
            nav.trafficLightsRight = frame.lightsRight
            let window = scaled(size ?? windowSize, frame: frame) {
                PanelView(client: client ?? stage.client, keys: KeyRouter(), focus: FocusRouter(),
                          board: board ?? BoardState(), nav: nav)
                    .signalLook(client ?? stage.client)
            }
            defer { window.close() }
            // The window opens on the Dashboard while something waits; then a
            // person goes on.
            window.settle(0.5)
            if let agent = spot.agent {
                nav.openAgent(agent, on: spot.place)
            } else {
                nav.go(spot.place)
            }
            window.settle(settle)
            try then(window, nav)
            window.settle(0.6)
            try write(window, to: stage.out.appendingPathComponent(file))
        }

        let mission = stage.client.snapshot.mission
        let cipher = stage.askingClient.snapshot.agents.waiting.first?.sessionId
        // The Dashboard from above: the sidebar folded and the height ending
        // the window under the testing machines.
        try shoot("mac-dashboard.png", at: WindowSpot(.dashboard), size: NSSize(width: 1080, height: 818),
                  column: false) { _, nav in nav.sidebarFolded = true }
        try shoot("mac-limits.png", at: WindowSpot(.dashboard), size: NSSize(width: 1240, height: 685),
                  column: false) { window, _ in window.scroll(to: 380) }
        try shoot("mac-board.png", at: WindowSpot(.board), size: NSSize(width: 1280, height: 748),
                  board: openBoard())
        // The picture shows this one down to `AGENT_SHOWN_PT` (`demo_shots.py`).
        try shoot("mac-agent.png", client: stage.askingClient, at: WindowSpot(.sessions, agent: cipher),
                  size: NSSize(width: 1280, height: 740))
        MissionTabChoice.shared.selected = ProjectRailRules.chiefTab(in: mission)?.id ?? ""
        try shoot("mac-chief.png", at: WindowSpot(.chief))
        MissionTabChoice.shared.selected = ""
        try shoot("mac-machines.png", at: WindowSpot(.testMachines),
                  size: NSSize(width: 1280, height: 710))
        try shoot("mac-first-run.png", client: stage.firstRunClient, at: WindowSpot(.dashboard),
                  size: NSSize(width: 1100, height: 668), column: false)
    }

    /// The board with Done unfolded, so the card being merged is in view.
    private static func openBoard() -> BoardState {
        let state = BoardState()
        state.columnFlips = ["done"]
        return state
    }

    /// An open card on its Plan tab, pressed by its label.
    static func card(client: DaemonClient, state: BoardState, title: String, to url: URL) throws {
        let window = scaled(NSSize(width: CardWindowMetrics.minWidth, height: 688), frame: nil) {
            DemoWindowChrome(title: title) { CardWindowRoot(client: client, state: state) }
        }
        defer { window.close() }
        window.settle(0.8)
        XCTAssertTrue(window.press { $0 == "Plan" }, "the Plan tab must be pressable by its label")
        window.settle(0.8)
        // Past the list of files, to the plan's own words.
        window.scroll(to: 131)
        window.settle(0.4)
        try write(window, to: url)
    }

    /// A window of `size` points drawn at `pixelsPerPoint`: the app's own
    /// text-size canvas (`ScaleHostView`) makes up what the display lacks, so
    /// nothing is enlarged after it was drawn.
    static func scaled<Content: View>(_ size: NSSize, frame: DemoWindowFrame?,
                                      @ViewBuilder content: () -> Content) -> DemoWindow {
        let factor = pixelsPerPoint / (NSScreen.main?.backingScaleFactor ?? 2)
        let framed = content()
            .frame(width: size.width, height: size.height, alignment: .top)
            .overlay(alignment: .topLeading) { frame?.lights }
            .environment(\.colorScheme, .dark)
        return DemoWindow(size: NSSize(width: size.width * factor, height: size.height * factor),
                          active: true) {
            DemoScaled(content: framed, factor: factor)
        }
    }

    static func write(_ window: DemoWindow, to url: URL) throws {
        let wanted = Int(window.size.width * (NSScreen.main?.backingScaleFactor ?? 2))
        // The window server may answer once with a small preview of a window it
        // has not drawn in full yet; it is asked again, never enlarged.
        var image = window.picture()
        for _ in 0..<10 where image?.width != wanted {
            window.window.display()
            window.settle(0.3)
            image = window.picture()
        }
        let drawn = try XCTUnwrap(image, "the window server gave no picture")
        XCTAssertEqual(drawn.width, wanted, "drawn at \(pixelsPerPoint) pixels a point")
        let rep = NSBitmapImageRep(cgImage: drawn)
        let srgb = rep.converting(to: .sRGB, renderingIntent: .default) ?? rep
        try XCTUnwrap(srgb.representation(using: .png, properties: [:])).write(to: url)
    }
}

private struct DemoScaled<Content: View>: NSViewRepresentable {
    let content: Content
    let factor: CGFloat

    func makeNSView(context: Context) -> ScaleHostView {
        let host = ScaleHostView(hosting: NSHostingView(rootView: content))
        host.factor = factor
        return host
    }

    func updateNSView(_ view: ScaleHostView, context: Context) {}
}

/// Where the system puts a window's three buttons, read off a real window
/// with the app's own style. That window is never ordered in.
struct DemoWindowFrame {
    var buttons: [NSRect]
    var lightsRight: CGFloat { buttons.map(\.maxX).max() ?? 71 }

    @MainActor
    static func measured() -> DemoWindowFrame {
        let window = NSWindow(contentRect: NSRect(x: -20_000, y: -20_000, width: 1000, height: 700),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable,
                                          .fullSizeContentView],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.toolbar = NSToolbar(identifier: "demo-shots")
        window.toolbarStyle = .unified
        window.layoutIfNeeded()
        let height = window.frame.height
        let kinds: [NSWindow.ButtonType] = [.closeButton, .miniaturizeButton, .zoomButton]
        return DemoWindowFrame(buttons: kinds.compactMap { kind in
            guard let button = window.standardWindowButton(kind) else { return nil }
            let rect = button.convert(button.bounds, to: nil)
            return NSRect(x: rect.minX, y: height - rect.maxY,
                          width: rect.width, height: rect.height)
        })
    }

    private static let colours = [Color(red: 1.0, green: 0.37, blue: 0.34),
                                  Color(red: 1.0, green: 0.74, blue: 0.18),
                                  Color(red: 0.16, green: 0.78, blue: 0.25)]

    var lights: some View {
        ZStack(alignment: .topLeading) {
            ForEach(Array(buttons.enumerated()), id: \.offset) { index, rect in
                let side = min(rect.width, rect.height)
                Circle().fill(Self.colours[index % 3])
                    .frame(width: side, height: side)
                    .offset(x: rect.midX - side / 2, y: rect.midY - side / 2)
            }
        }
        .allowsHitTesting(false)
    }
}
