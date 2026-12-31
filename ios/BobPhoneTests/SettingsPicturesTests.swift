import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of Settings, the pages behind it and the access log, beside their
/// drawings (`tools/phone_look_pictures.py --test SettingsPicturesTests`),
/// skipped unless `DARK_ARMY_LOOK_OUT` is set. A made-up day on top of
/// `demo-shots.json`; the client runs no poll and nothing is paired, so
/// nothing leaves the simulator.
@MainActor
final class SettingsPicturesTests: XCTestCase {

    private enum Page {
        case settings, connection, look, widget, about, bot, key, log
    }

    private struct Shot {
        let name: String
        var page = Page.settings
        var alerts = 0
        var unsent = false
        var away = false
        var silent = false
        var olderMac = false
        var asks = false
        var botOn = true
        var refused = false
        var suffix = ""
        var outcome = SettingsRules.KeyOutcome.none
        var draft = ""
        var held = false
        var empty = false
        var failed = false
    }

    private static let glass: [Shot] = [
        Shot(name: "settings"),
        Shot(name: "settings-alert", alerts: 2),
        Shot(name: "settings-unsent", unsent: true),
        Shot(name: "settings-away", away: true),
        Shot(name: "settings-silent", silent: true),
        Shot(name: "settings-older-mac", olderMac: true),
        Shot(name: "forget-question", asks: true),
        Shot(name: "connection-details", page: .connection, unsent: true, away: true),
        Shot(name: "look", page: .look),
        Shot(name: "widget", page: .widget),
        Shot(name: "about", page: .about),
        Shot(name: "bot", page: .bot),
        Shot(name: "bot-off", page: .bot, botOn: false),
        Shot(name: "bot-refused", page: .bot, refused: true),
        Shot(name: "key", page: .key),
        Shot(name: "key-saved", page: .key, suffix: "1234", outcome: .saved),
        Shot(name: "key-refused", page: .key, outcome: .failed, draft: "not-a-real-key"),
        Shot(name: "access-log", page: .log, alerts: 2),
        Shot(name: "access-log-held", page: .log, alerts: 2, held: true),
        Shot(name: "access-log-empty", page: .log, empty: true),
        Shot(name: "access-log-failed", page: .log, failed: true),
        Shot(name: "access-log-older-mac", page: .log, olderMac: true),
    ]

    /// Drawn again in the solid, contrast and largest-text runs.
    private static let repeated = ["settings", "settings-silent", "bot", "access-log"]

    func testRenderSettings() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw Settings.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        let shots = variant == "glass"
            ? Self.glass : Self.glass.filter { Self.repeated.contains($0.name) }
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

    private func alerts(_ count: Int, now: Double) throws -> [AccessAlert] {
        let all = try decode([AccessAlert].self, """
        [{"id": "a1", "ts": \(now - 600), "door": "lan", "door_word": "Wi-Fi",
          "text": "Somebody tried to pair a device over Wi-Fi and was refused."},
         {"id": "a2", "ts": \(now - 90000), "door": "relay", "door_word": "relay",
          "text": "Five refused requests in one minute over the relay."}]
        """)
        return Array(all.prefix(count))
    }

    private func snapshot(_ shot: Shot) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        var s = try DemoShotsTests.mainFrame()
        var board = s.board
        board.accessLogSupported = !shot.olderMac
        s.board = board
        s.security = SecuritySection(available: !shot.olderMac,
                                     alerts: try alerts(shot.alerts, now: now))
        if shot.olderMac {
            s.devices = try decode(PhoneDevices.self, #"{"devices": []}"#)
            return s
        }
        let read = shot.botOn ? #"{"mode": "forever", "until": 0}"# : #"{"mode": "off", "until": 0}"#
        let write = shot.botOn
            ? #"{"mode": "1h", "until": \#(now + 42 * 60)}"# : #"{"mode": "off", "until": 0}"#
        s.devices = try decode(PhoneDevices.self, """
        {"devices": [{"id": "bot-1", "name": "Helper bot",
                      "bot_access": {"read": \(read), "write": \(write)}}]}
        """)
        return s
    }

    private func report(_ shot: Shot, now: Double) throws -> AccessLogReport {
        if shot.empty {
            return try decode(AccessLogReport.self, #"{"available": true, "entries": []}"#)
        }
        return try decode(AccessLogReport.self, """
        {"available": true, "entries": [
          {"id": "e1", "ts": \(now - 600), "kind": "refused", "door": "lan",
           "text": "A pairing attempt was refused."},
          {"id": "e2", "ts": \(now - 1800), "kind": "burst", "door": "relay",
           "text": "Five refused requests in one minute.", "device_id": "invented-7"},
          {"id": "e3", "ts": \(now - 90000), "kind": "refused", "door": "upload",
           "text": "A picture upload was refused."},
          {"id": "e4", "ts": \(now - 93600), "kind": "refused", "door": "lan",
           "text": "A request without a key was refused."}]}
        """)
    }

    private static let facts = ConnectionFacts(
        address: "192.0.2.10:45871", fallbacks: ["198.51.100.4:45871"],
        deviceId: "invented-device-1", oldKey: false, hasRelay: true)

    // MARK: - one picture

    private struct Stage: View {
        let shot: Shot
        let client: PhoneClient
        let outbox: OutboxStore
        let log: Fetched<AccessLogReport>
        let figures: [AccessLogEntry]

        var body: some View {
            NavigationStack {
                page
            }
            .environment(\.phoneOutbox, outbox)
        }

        @ViewBuilder
        private var page: some View {
            switch shot.page {
            case .settings:
                ProfileView(client: client, pairing: PairingStore(),
                            receipts: client.receipts, onForget: {},
                            seedNotices: .on, seedFacts: SettingsPicturesTests.facts,
                            seedAsk: shot.asks)
            case .connection:
                ConnectionDetailsPage(client: client, facts: SettingsPicturesTests.facts,
                                      figures: figures)
            case .look:
                LookPage()
            case .widget:
                WidgetPage(client: client)
            case .about:
                AboutPage(client: client)
            case .bot:
                BotAccessPage(client: client, seedRefusal: shot.refused
                              ? ["write": "the Mac did not change it"] : [:])
            case .key:
                KeyPage(store: KeyStoreOps(suffix: { shot.suffix }, save: { _ in false },
                                           remove: {}),
                        seed: shot.outcome, seedDraft: shot.draft)
            case .log:
                AccessLogView(client: client, seed: log)
            }
        }
    }

    private func render(_ shot: Shot, light: Bool, solid: Bool, contrast: Bool,
                        to url: URL) async throws {
        let now = Date().timeIntervalSince1970
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("settings-pictures-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let outbox = OutboxStore(root: folder)
        if shot.unsent {
            for (id, title) in [("u1", "A widget for tomorrow"), ("u2", "Faster search")] {
                _ = outbox.enqueue(id: id, title: title, summary: "", prompt: "",
                                   tool: "claude", model: "", project: "pocket-weather",
                                   root: "/sample/pocket-weather", workflow: "",
                                   remotePaths: [], localPhotos: [])
            }
        }
        let client = PhoneClient()
        client.receipts.forget()
        defer { client.receipts.forget() }
        client.snapshot = try snapshot(shot)
        client.status = shot.silent ? .unreachable : .live
        client.clock.lastHeard = Date().addingTimeInterval(shot.silent ? -720 : 0)
        client.via = shot.away ? .relay : .lan
        AwayState.shared.leaseExpiresAt = shot.away ? now + 3 * 86400 : 0
        defer { AwayState.shared.leaseExpiresAt = 0 }

        var log = Fetched<AccessLogReport>()
        if shot.failed {
            log = Fetched(state: .failed(reason: AccessLogView.fetchFailedLine),
                          reason: AccessLogView.fetchFailedLine)
        } else {
            log = Fetched(state: shot.empty ? .empty : .shown(try report(shot, now: now),
                                                              old: nil))
        }
        let figures = try decode([AccessLogEntry].self, """
        [{"id": "t1", "ts": \(now - 3600), "kind": "timing",
          "text": "Away answers took 0.4 s on average over the last hour."}]
        """)
        if shot.held {
            VerdictHold.answers.hold(requestId: SettingsRules.alertScope("a1"),
                                     behavior: "send") {}
        }
        defer { VerdictHold.answers.drop(prefix: SettingsRules.alertScope("")) }

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = light ? .light : .dark
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(
            Stage(shot: shot, client: client, outbox: outbox, log: log, figures: figures)
            .environmentObject(PhoneSheetRouter())
            .environmentObject(PhoneProjectChoice(
                defaults: UserDefaults(suiteName: "settings-pictures")!))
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
