import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Menu, Your Mac and the pages behind it, beside their
/// drawings (`tools/phone_look_pictures.py --test MenuPicturesTests`), skipped
/// unless `DARK_ARMY_LOOK_OUT` is set. A made-up day on top of
/// `demo-shots.json`; the client runs no poll and nothing is paired, so nothing
/// leaves the simulator.
@MainActor
final class MenuPicturesTests: XCTestCase {

    private enum Page {
        case menu, yourMac, macNow, maintenance, advanced, notYet
    }

    private struct Shot {
        let name: String
        var page = Page.yourMac
        var opens: MacPageOpens?
        var olderMac = false
        var away = false
        var silent = false
        var oneAccount = false
        var failed = false
        var building = false
        var readOnly = false
    }

    private static func glass(pressedAt: Double) -> [Shot] {
        [
            Shot(name: "menu", page: .menu),
            Shot(name: "menu-older-mac", page: .menu, olderMac: true),
            Shot(name: "your-mac"),
            Shot(name: "your-mac-away", away: true),
            Shot(name: "your-mac-silent", silent: true),
            Shot(name: "your-mac-one-account", oneAccount: true),
            Shot(name: "mac-now", page: .macNow),
            Shot(name: "rebuild-question", opens: .question),
            Shot(name: "rebuild-progress", opens: .steps(pressedAt), building: true),
            Shot(name: "rebuild-failed", opens: .steps(pressedAt), failed: true),
            Shot(name: "maintenance", page: .maintenance),
            Shot(name: "maintenance-read-only", page: .maintenance, readOnly: true),
            Shot(name: "advanced", page: .advanced),
            Shot(name: "flag", page: .advanced, opens: .flag("new-trail-search")),
            Shot(name: "not-yet", page: .notYet),
        ]
    }

    /// Drawn again in the solid, contrast and largest-text runs.
    private static let repeated = ["menu", "your-mac", "your-mac-silent", "advanced"]

    func testRenderTheMenu() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the Menu.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        let all = Self.glass(pressedAt: Date().timeIntervalSince1970 - 60)
        let shots = variant == "glass"
            ? all : all.filter { Self.repeated.contains($0.name) }
        for light in [false, true] {
            for shot in shots {
                let file = "\(shot.name)--\(light ? "light" : "dark")--\(variant).png"
                try await render(shot, light: light, solid: variant == "solid",
                                 contrast: variant == "contrast",
                                 to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the made-up day

    private func decode<T: Decodable>(_ type: T.Type, _ raw: String) throws -> T {
        try JSONDecoder().decode(type, from: Data(raw.utf8))
    }

    private func snapshot(_ shot: Shot) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        var s = try DemoShotsTests.mainFrame()
        s.power = try decode(PowerSection.self,
            #"{"available": true, "present": true, "percent": 82, "source": "ac"}"#)
        s.vitals = try decode(VitalsSection.self,
            #"{"available": true, "cpu_pct": 23, "ram_pct": 61, "online": true, "ping_ms": 18}"#)
        let finished = shot.failed
            ? #""last_outcome": "failed", "last_finished_at": \#(now), "last_error": "swift build stopped: two errors in BoardView.swift""#
            : #""last_outcome": "ok", "last_finished_at": \#(now - 5400)"#
        s.rebuild = try decode(RebuildSection.self,
            #"{"available": true, "label": "Rebuild & Reload", "rebuilding": \#(shot.building), \#(finished)}"#)
        if shot.olderMac {
            s.board = try decode(Board.self, #"{"available": true}"#)
            return s
        }
        var board = s.board
        board.plansSupported = true
        board.planApprovalSupported = true
        board.scoutReportsSupported = true
        board.autopilotSupported = true
        board.manualChecksSupported = true
        board.historyWeekSupported = true
        board.accessLogSupported = true
        board.maintenanceSupported = true
        board.maintenanceWritable = !shot.readOnly
        board.rebuildAwaySupported = true
        board.cards += try decode([BoardCard].self, """
        [{"id": "w1", "title": "Widget colours", "project": "pocket-weather", "column_name": "backlog",
          "plan_path": "plans/widget-colours.md"},
         {"id": "g1", "title": "Faster search", "project": "trailhead-api", "column_name": "in_progress",
          "kind": "goal"},
         {"id": "c1", "title": "Check the new sign-in by hand", "project": "inkwell", "column_name": "done",
          "manual_check_due": true, "manual_steps": "Open it", "updated_at": \(now - 3600)},
         {"id": "c2", "title": "Read the export once", "project": "inkwell", "column_name": "done",
          "manual_check_due": true, "manual_steps": "Open it", "updated_at": \(now - 7200)}]
        """)
        s.board = board
        s.magpie = try decode(MagpieSection.self, """
        {"supported": true, "enabled": true, "installed": true,
         "sends": [{"id": "m1", "send_id": "m1", "url": "https://example.com/post",
                    "title": "A post", "state": "filed", "at": "\(ISO8601DateFormatter().string(from: Date()))"}]}
        """)
        let mainOnly = #"{"id": "main", "label": "Main", "main": true, "ready": true, "badge": "ready", "state_word": "Ready", "five_hour_pct": 34, "reading_line": "34% of five hours used", "sessions_line": "3 sessions"}"#
        let others = shot.oneAccount ? "" : """
        , {"id": "a1", "label": "Spare", "ready": true, "badge": "ready", "state_word": "Ready",
           "five_hour_pct": 8, "reading_line": "8% of five hours used", "sessions_line": "No sessions"},
          {"id": "a2", "label": "Night", "badge": "waiting", "state_word": "Waiting for a reading",
           "reading_line": "No reading yet", "sessions_line": "No sessions"}
        """
        s.accounts = try decode(AccountsSection.self, """
        {"available": true, "enabled": true, "choice": "main", "five_hour_percent": 90,
         "seven_day_percent": 97, "five_hour_choices": [80, 85, 90], "seven_day_choices": [95, 97],
         "handoff_enabled": true, "accounts": [\(mainOnly)\(others)]}
        """)
        s.maintenance = try decode(MaintenanceSection.self, """
        {"available": true, "enabled": true, "hour": 3, "chores": [
          {"id": "docs", "title": "Tidy up old copies", "enabled": true, "line": "Last night, freed 2 GB"},
          {"id": "sweep", "title": "Try the backups", "enabled": true, "line": "Last night, all fine"},
          {"id": "crew", "title": "Look for slow tests", "enabled": true, "line": "Found 1, now a card"},
          {"id": "updates", "title": "Check for updates", "enabled": false, "line": "Off"}]}
        """)
        s.flags = try decode(FlagsSection.self, """
        {"available": true, "revision": 1, "projects": [
          {"root": "/sample/trailhead-api", "project": "trailhead-api", "version": "1.4.0"},
          {"root": "/sample/inkwell", "project": "inkwell", "version": "0.9.0"}],
         "flags": [
          {"key": "new-trail-search", "summary": "New trail search", "description": "Ranks trails by distance and season.",
           "location": "api/search.py", "on": [0], "why": ["switched on for this project", "not for this project"]},
          {"key": "share-as-picture", "summary": "Share as picture", "on": [], "why": ["switched off", "switched off"]}]}
        """)
        return s
    }

    // MARK: - one picture

    private struct Stage: View {
        let shot: Shot
        let client: PhoneClient
        @State private var part: String?

        var body: some View {
            NavigationStack {
                switch shot.page {
                case .menu:
                    MenuView(client: client, pairing: PairingStore(), outbox: OutboxStore(),
                             onForget: {}, open: .constant(nil), settings: .constant(false),
                             front: .constant(.dashboard), host: .dashboard, close: {})
                case .yourMac:
                    YourMacView(client: client, part: $part)
                case .macNow:
                    MacNowView(client: client)
                case .maintenance:
                    MaintenanceView(client: client)
                case .advanced:
                    AdvancedPage(client: client)
                case .notYet:
                    FetchedNotYet(title: "Goals", page: "Goals", client: client)
                }
            }
        }
    }

    private func render(_ shot: Shot, light: Bool, solid: Bool, contrast: Bool,
                        to url: URL) async throws {
        let client = PhoneClient()
        client.receipts.forget()
        defer { client.receipts.forget() }
        client.snapshot = try snapshot(shot)
        client.status = shot.silent ? .unreachable : .live
        client.clock.lastHeard = Date().addingTimeInterval(shot.silent ? -720 : 0)
        client.via = shot.away ? .relay : .lan
        AwayState.shared.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        defer { AwayState.shared.leaseExpiresAt = 0 }
        let week = (0..<23).map { #"{"card_id": "h\#($0)", "sessions": []}"# }
            .joined(separator: ",")
        client.readMemo.hold(try decode(HistoryWeekReport.self,
                                        #"{"available": true, "cards": [\#(week)]}"#),
                             for: ReadMemo.key("history_week"))

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = light ? .light : .dark
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(
            Stage(shot: shot, client: client)
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice(
                defaults: UserDefaults(suiteName: "menu-pictures")!))
            .environment(\.macPageOpens, shot.opens)
            .environment(\.lookOptions, LookOptions(solidBars: solid, moreContrast: contrast))
            .environment(\.signalGlassAllowed, !solid)))
        window.makeKeyAndVisible()
        defer {
            window.rootViewController?.dismiss(animated: false)
            window.rootViewController = UIViewController()
            window.isHidden = true
            window.windowScene = nil
        }
        try await Task.sleep(nanoseconds: 2_500_000_000)
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
        let image = renderer.image { _ in
            window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }
}
