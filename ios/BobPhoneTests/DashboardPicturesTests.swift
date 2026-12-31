import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Dashboard, Needs you and what hangs off them, beside their
/// drawings (`tools/phone_look_pictures.py --test DashboardPicturesTests`),
/// skipped unless `DARK_ARMY_LOOK_OUT` is set. A made-up day; the client is
/// never started and nothing is paired, so nothing leaves the simulator.
@MainActor
final class DashboardPicturesTests: XCTestCase {

    private enum Page { case dashboard, needsYou, usage, notSent, notification, mac }

    private struct Shot {
        let name: String
        var page = Page.dashboard
        var waiting = 3
        var speedUp = false
        var held = false
        var silent = false
        var slow = false
        var dismissed = false
        var menu = false
        var loaded = true
        /// The road of a busy day, and one of its stages pressed open.
        var road = false
        var stage: WorkRoad.Stage?
        /// The project chosen on the switch, `""` for All.
        var project = ""
    }

    private static let glass: [Shot] = [
        Shot(name: "dashboard"),
        Shot(name: "dashboard-road", waiting: 0, road: true),
        Shot(name: "dashboard-road-asks", waiting: 2, road: true, project: "pocket-weather"),
        Shot(name: "road-stage", waiting: 0, road: true, stage: .merge),
        Shot(name: "road-deploy", waiting: 0, road: true, stage: .main),
        Shot(name: "dashboard-speed-up", waiting: 1, speedUp: true),
        Shot(name: "dashboard-nothing", waiting: 0),
        Shot(name: "dashboard-held", held: true),
        Shot(name: "dashboard-offline", silent: true),
        Shot(name: "dashboard-slow", slow: true),
        // One agent waiting, so the parked question and every choice of it fit.
        Shot(name: "needs-you", page: .needsYou, waiting: 1),
        Shot(name: "needs-you-held", page: .needsYou, held: true),
        Shot(name: "needs-you-dismissed", page: .needsYou, dismissed: true),
        Shot(name: "needs-you-menu", page: .needsYou, menu: true),
        Shot(name: "needs-you-empty", page: .needsYou, waiting: 0),
        Shot(name: "usage", page: .usage),
        Shot(name: "usage-not-loaded", page: .usage, loaded: false),
        Shot(name: "not-sent", page: .notSent),
        Shot(name: "notification", page: .notification),
        Shot(name: "mac", page: .mac),
    ]

    /// Drawn again in the solid, contrast and largest-text runs.
    private static let repeated = ["dashboard", "needs-you", "dashboard-held", "dashboard-road", "road-stage"]

    func testRenderTheDashboard() async throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw the Dashboard.")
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

    private func snapshot(_ shot: Shot) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        func agent(_ id: String, _ name: String, _ project: String,
                   _ extra: String = "") -> String {
            #"{"session_id":"\#(id)","nickname":"\#(name)","project":"\#(project)","can_type":true,"idle_seconds":240\#(extra)}"#
        }
        var waiting: [String] = []
        var permissions = ""
        var cards = ""
        if shot.waiting > 0 {
            waiting.append(agent("cipher", "Cipher", "pocket-weather",
                #","quiet_since":\#(now - 240),"question":{"id":"q","text":"Which forecast source should the widget use first?","options":["Open-Meteo (Recommended)","WeatherKit"],"details":["Free, no key."]},"questions":[{"id":"q","text":"Which forecast source should the widget use first?","options":["Open-Meteo (Recommended)","WeatherKit"],"details":["Free, no key."]}]"#))
        }
        if shot.waiting > 1 {
            waiting.append(agent("ledger", "Ledger", "trailhead-api",
                                 #","quiet_since":\#(now - 120)"#))
            permissions = #"{"request_id":"r1","session_id":"ledger","tool_name":"Bash","description":"npm run migrate"}"#
            cards = #","cards":[{"id":"m1","title":"Check the new sign-in by hand","project":"inkwell","column_name":"done","manual_check_due":true,"manual_steps":"Open it","updated_at":\#(now - 3600)}]"#
        }
        let running = ["Vex", "Mira", "Nova", "Flint"].map {
            agent($0.lowercased(), $0, "pocket-weather")
        }.joined(separator: ",")
        let sleeping = [agent("s1", "Juno", "inkwell"), agent("s2", "Ash", "inkwell")]
            .joined(separator: ",")
        let speed = shot.speedUp
            ? #","speed_up":[{"project":"pocket-weather","root":"/sample","line":"5 agents at once until 18:00"}],"speed_up_stop_writable":true"# : ""
        func rows(_ hours: [Double], _ line: String, _ first: String) -> String {
            hours.enumerated().map { at, h in
                let title = ["Passkeys on the sign-in page", "Failed links get a Retry button",
                             "Weather widget for the Home Screen, with a forecast for the week"][at % 3]
                return #"{"id":"\#(first)\#(at)","title":"\#(title)","since":\#(now - h * 3600),"line":"\#(line)"}"#
            }.joined(separator: ",")
        }
        if shot.road {
            cards = #","cards":[{"id":"b0","title":"Built now","project":"pocket-weather","column_name":"in_progress","session_id":"vex"},{"id":"b1","title":"Built now","project":"pocket-weather","column_name":"in_progress","session_id":"mira"}]"#
        }
        // A question parked on a card, with its choices.
        let parks = ["dashboard-road-asks", "needs-you"].contains(shot.name)
        if parks {
            let parked = #"{"id":"d1","title":"Cache the forecast","project":"pocket-weather","column_name":"in_progress","decision_question":"Where should the forecast be cached? The widget reads it while the app is closed.","decision_choices":{"question":"Where should the forecast be cached?","more":true,"risky":false,"options":[{"label":"On the phone","detail":"Works offline.","answer":"On the phone"},{"label":"Only in memory","detail":"","answer":"Only in memory"}]}}"#
            cards = cards.isEmpty ? #","cards":[\#(parked)]"#
                : String(cards.dropLast()) + "," + parked + "]"
        }
        let writable = parks ? #","decision_answer_writable":true"# : ""
        let road = !shot.road ? "" : """
        "work_road": {"available": true, "projects": [{"project": "pocket-weather", "slow": "merge",
          "title": "Stuck at Review & merge",
          "line": "13 finished cards wait to reach main. Until some land, no queued card starts by itself.",
          "prep": 273,
          "queue": {"count": 18, "ready": 10, "held": "Paused: 6 finished cards are waiting to merge.",
                    "cards": [\(rows([30, 30, 30, 20, 15, 11, 11, 11, 10, 9, 9, 6, 4, 2], "Ready to start", "q"))]},
          "building": {"count": 2, "limit": 3, "cards": [\(rows([20, 2], "", "b"))]},
          "tests": {"ahead": 7, "running": true, "slow": true, "line": "A run usually waits 17 min"},
          "merge": {"count": 13, "hours": 16,
                    "cards": [\(rows([14, 11, 8, 6, 5, 5, 4, 4, 3, 2, 2, 1, 0.1], "Waits for another card: both change the same part of the code.", "d"))]},
          "main": {"landed": 19, "finished": 29, "cards": [\(rows([1, 2], "", "m"))],
                   "deploy": {"known": true, "count": 26, "other": 9,
                              "cards": [\(rows((0..<26).map { 15 - Double($0) * 0.55 }, "", "o"))]}}}]},
        """
        let raw = """
        {"generated_at": \(now), \(road)
         "agents": {"waiting": [\(waiting.joined(separator: ","))],
                    "running": [\(running)], "sleeping": [\(sleeping)]},
         "permissions": [\(permissions)],
         "inbox": {"available": true},
         "power": {"available": true, "present": true, "percent": 82, "source": "ac"},
         "vitals": {"available": true, "cpu_pct": 23, "ram_pct": 61, "online": true, "ping_ms": 18},
         "board": {"available": true,
                    "projects": [{"name": "inkwell", "root": "/sample/inkwell"},
                                 {"name": "pocket-weather", "root": "/sample/weather"},
                                 {"name": "trailhead-api", "root": "/sample/trailhead"}]\(cards)\(speed)\(writable)}}
        """
        return try JSONDecoder().decode(Snapshot.self, from: Data(raw.utf8))
    }

    private func usage() throws -> [UsageBar] {
        let now = Date().timeIntervalSince1970
        let raw = """
        [{"kind":"session","provider":"claude","percent":34,"resets_at":\(now + 3600),"group":"session","source":"statusline"},
         {"kind":"weekly_all","provider":"claude","percent":51,"resets_at":\(now + 3 * 86400),"group":"weekly","source":"statusline"},
         {"kind":"codex_weekly","provider":"codex","label":"7d","title":"Codex week","percent":78,"resets_at":\(now + 4 * 86400),"group":"weekly"}]
        """
        return try JSONDecoder().decode([UsageBar].self, from: Data(raw.utf8))
    }

    // MARK: - one picture

    private struct OnSheet<Content: View>: View {
        @State private var shown = false
        @ViewBuilder let content: () -> Content
        var body: some View {
            Look.canvas.color(.dark, moreContrast: false)
                .ignoresSafeArea()
                .sheet(isPresented: $shown) { content() }
                .onAppear { shown = true }
        }
    }

    private func render(_ shot: Shot, light: Bool, solid: Bool, contrast: Bool,
                        to url: URL) async throws {
        // The page reads the stored choice; put back what was there.
        let defaults = UserDefaults.standard
        let kept = defaults.string(forKey: PhoneProjectChoice.storeKey)
        defaults.set(shot.project, forKey: PhoneProjectChoice.storeKey)
        defer { defaults.set(kept, forKey: PhoneProjectChoice.storeKey) }

        let client = PhoneClient()
        client.receipts.forget()
        client.snapshot = try snapshot(shot)
        client.usage = shot.loaded ? try usage() : []
        client.status = shot.silent ? .unreachable : .live
        client.lastError = shot.silent ? "Your Mac did not answer." : ""
        client.clock.lastHeard = Date().addingTimeInterval(shot.silent || shot.slow ? -720 : 0)
        let record = try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"sample","host":"127.0.0.1","port":1,"deviceId":"sample"}"#.utf8))
        client.standForTests(record: record)
        defer {
            VerdictHold.answers.drop(prefix: "answer:")
            LookPresses.shared.undo()
            client.receipts.forget()
        }

        if shot.held, let item = client.decisionItems.first(where: { $0.sessionId == "cipher" }),
           let question = AskPress.question(session: "cipher", snapshot: client.snapshot) {
            await AskPress.shared.answer(item, question: question, index: 0, client: client)
        }
        if shot.dismissed, let item = client.decisionItems.first(where: { $0.cardId == "m1" }) {
            await AskPress.shared.dismiss([item], client: client)
        }
        if shot.page == .notSent {
            // Three stopped presses, so Discard all stands under them.
            for action in [PhoneActions.boardDispatch, PhoneActions.boardReviewMerge,
                           PhoneActions.boardRefine] {
                let receipt = client.receipts.open(action: action,
                                                   scope: "sample", fields: [:],
                                                   effect: .rowGone(sessionId: "sample"),
                                                   pairingToken: "sample")
                client.receipts.refuse(receipt.id, detail: "The checks are still running.")
            }
        }

        let choice = PhoneProjectChoice(defaults: UserDefaults(suiteName: "dashboard-pictures")!)
        let outbox = OutboxStore()
        let view: AnyView
        var opening: Task<Void, Never>?
        defer { opening?.cancel() }
        switch shot.page {
        case .dashboard where shot.stage != nil:
            let stage = shot.stage ?? .merge
            view = AnyView(OnSheet {
                RoadStageSheet(stage: stage, client: client, project: "",
                               onCard: { _ in }, onBoard: {})
            })
        case .dashboard:
            view = AnyView(ContentView(client: client, pairing: PairingStore(), outbox: outbox))
        case .needsYou:
            view = AnyView(NavigationStack { NeedsYouView(client: client) })
        case .usage:
            view = AnyView(OnSheet { UsageSheet(client: client) })
        case .notSent:
            view = AnyView(OnSheet { UnsentSheet(client: client, outbox: outbox) })
        case .notification:
            var entry = NotificationLogEntry(id: "sample")
            entry.receiptId = "sample"
            entry.sessionId = "cipher"
            entry.seenAt = Date().timeIntervalSince1970
            entry.title = "Cipher asks"
            client.notificationLog.absorb([entry], token: "sample")
            let route = PendingReceipt(receiptId: "sample", sequence: 1,
                                       generation: "sample")
            // Held mid-try, so the opening state is the one drawn.
            let model = NotificationDestinationModel(
                route: route, log: client.notificationLog,
                snapshot: { client.snapshot }, isLive: { false }, accepts: { true },
                refresh: { try? await Task.sleep(nanoseconds: 30_000_000_000) },
                fetch: { _ in nil })
            model.open()
            opening = Task { @MainActor in _ = await model.resolve() }
            view = AnyView(NotificationDestinationView(route: route, client: client,
                                                       model: model))
        case .mac:
            view = AnyView(NavigationStack { MacNowView(client: client) })
        }

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = light ? .light : .dark
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(view
            .environmentObject(PhoneSheetRouter())
            .environmentObject(choice)
            .environment(\.lookOptions, LookOptions(solidBars: solid, moreContrast: contrast))
            .environment(\.signalGlassAllowed, !solid)
            .environment(\.phoneClassicTabs, solid)))
        window.makeKeyAndVisible()
        defer {
            window.rootViewController?.dismiss(animated: false)
            window.rootViewController = UIViewController()
            window.isHidden = true
            window.windowScene = nil
        }
        // Held cards and the Dismiss bar last five seconds: drawn inside them.
        try await Task.sleep(nanoseconds: shot.held || shot.dismissed
            ? 1_500_000_000 : 3_000_000_000)
        if shot.menu {
            openMenu(in: window)
            try await Task.sleep(nanoseconds: 1_500_000_000)
            XCTAssertTrue(scene.windows.contains { shows("Dismiss all", in: $0) },
                          "the menu did not open")
        }
        // A menu may stand in a window of its own, above this one.
        let drawn = shot.menu
            ? scene.windows.filter { !$0.isHidden && $0.windowLevel >= window.windowLevel }
                .sorted { $0.windowLevel < $1.windowLevel }
            : [window]
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds)
        let image = renderer.image { _ in
            for one in drawn {
                one.drawHierarchy(in: one.bounds, afterScreenUpdates: true)
            }
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }

    /// Opens the top bar's "…" menu. SwiftUI's button carries no label of
    /// its own, so it is found by place: the top trailing menu source. The
    /// present call is UIKit's own, there for the pictures alone.
    private func openMenu(in window: UIWindow) {
        var found: [(view: UIView, menu: UIContextMenuInteraction)] = []
        func walk(_ view: UIView) {
            for case let menu as UIContextMenuInteraction in view.interactions {
                found.append((view, menu))
            }
            view.subviews.forEach(walk)
        }
        walk(window)
        let top = found.filter {
            let frame = $0.view.convert($0.view.bounds, to: window)
            return frame.midX > window.bounds.midX && frame.minY < 200
        }
        guard let target = top.first else {
            return XCTFail("no menu button; \(found.count) menu sources")
        }
        let present = NSSelectorFromString("_presentMenuAtLocation:")
        guard target.menu.responds(to: present),
              let method = target.menu.method(for: present) else {
            return XCTFail("the menu cannot be presented")
        }
        typealias Present = @convention(c) (AnyObject, Selector, CGPoint) -> Void
        unsafeBitCast(method, to: Present.self)(
            target.menu, present,
            CGPoint(x: target.view.bounds.midX, y: target.view.bounds.midY))
    }

    private func shows(_ words: String, in view: UIView) -> Bool {
        if let label = view as? UILabel, label.text == words { return true }
        return view.subviews.contains { shows(words, in: $0) }
    }
}
