import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of the Agents list beside its drawing
/// (`tools/phone_look_pictures.py --test AgentsPicturesTests`), skipped unless
/// `DARK_ARMY_LOOK_OUT` is set. The client is never started and nothing is
/// paired; every name and line is invented.
@MainActor
final class AgentsPicturesTests: XCTestCase {

    private enum Kind: Equatable {
        case list, foot, held, refused, project, terminals, empty, connecting, away, olderMac
    }

    private static let shots: [(String, Kind)] = [
        ("list", .list), ("list-foot", .foot), ("list-held", .held), ("list-refused", .refused),
        ("list-project", .project), ("list-terminals", .terminals), ("list-empty", .empty),
        ("list-connecting", .connecting), ("list-away", .away), ("list-older-mac", .olderMac),
    ]
    private static let repeated: Set<String> = ["list", "list-foot", "list-held", "list-refused"]

    func testRenderTheAgents() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to draw Agents.")
        }
        let variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        UIView.setAnimationsEnabled(false)
        defer { UIView.setAnimationsEnabled(true) }

        for light in [false, true] {
            for (name, kind) in Self.shots
            where variant == "glass" || Self.repeated.contains(name) {
                let file = "\(name)--\(light ? "light" : "dark")--\(variant).png"
                try render(kind, light: light, solid: variant == "solid",
                           to: out.appendingPathComponent(file))
            }
        }
    }

    // MARK: - the invented Mac

    private static func row(_ id: String, _ nickname: String, _ project: String,
                            _ summary: String, _ more: [String: Any] = [:]) -> [String: Any] {
        var row: [String: Any] = [
            "session_id": id, "nickname": nickname, "project": project,
            "last_summary": summary, "can_hide": true, "can_low_priority": true,
            "can_close": true, "own_terminal": true,
            "started_at": Date().timeIntervalSince1970 - 1500,
        ]
        for (key, value) in more { row[key] = value }
        return row
    }

    private static func frame(_ kind: Kind) throws -> Snapshot {
        let now = Date().timeIntervalSince1970
        if kind == .connecting {
            return try decode([:])
        }
        var waiting = [
            row("s-cipher", "Cipher", "pocket-weather", "Asks about the forecast source",
                ["quiet_since": now - 250,
                 "question": ["text": "Asks about the forecast source", "id": "q1"]]),
            row("s-vex", "Vex", "trailhead-api", "Wants to run a command",
                ["quiet_since": now - 130]),
            row("s-lead2", "Hex", "dark-army", "Asks which card goes first",
                ["quiet_since": now - 70, "own_terminal": false]),
        ]
        let running = [
            row("s-hex", "Hex", "trailhead-api", "Checking the trail search", ["subagents": 2]),
            row("s-alpha", "Alpha", "pocket-weather", "Drawing the offline picture",
                ["own_terminal": false]),
            row("s-lead", "Alpha", "dark-army", "Sorting the board"),
        ]
        var resting = [
            row("s-done", "Relay", "pocket-weather", "Finished the welcome text",
                ["finish_word": "done", "finished_at": now - 600, "can_dismiss": true,
                 "can_close": false]),
        ]
        var sleeping = [row("s-idle", "Mira", "trailhead-api", "", ["quiet_since": now - 900])]
        if kind == .olderMac {
            waiting = Array(waiting.prefix(2))
        }
        // With somebody waiting the top bar says that; only a quiet Mac says
        // it is reached from away.
        if kind == .away {
            waiting = []
        }
        var agents: [String: Any] = [
            "waiting": waiting, "running": running, "sleeping": sleeping, "finished": resting,
        ]
        if kind == .empty {
            agents = [:]
            resting = []
            sleeping = []
        }
        var object: [String: Any] = [
            "generated_at": now,
            "agents": agents,
            "board": [
                "available": true,
                "projects": [["name": "pocket-weather", "root": "/sample/weather"],
                             ["name": "trailhead-api", "root": "/sample/trail"]],
                "cards": [[
                    "id": "c1", "title": "Trail search", "session_id": "s-hex",
                    "column_name": "in_progress", "project": "trailhead-api",
                    "run_estimate": ["progress": 0.5, "remaining_seconds": 500, "over": false,
                                     "expected_seconds": 1000, "basis": 4],
                ]],
            ],
        ]
        if kind != .olderMac && kind != .empty {
            let asking = kind == .away ? [] : [["id": "t2", "session_id": "s-lead2",
                                                 "alive": true, "name": "Hex"]]
            object["mission"] = [
                "available": true, "alive": true, "session_id": "s-lead",
                "main_name": "Alpha",
                "tabs": asking,
            ]
        }
        return try decode(object)
    }

    private static func decode(_ object: [String: Any]) throws -> Snapshot {
        try JSONDecoder().decode(Snapshot.self,
                                 from: JSONSerialization.data(withJSONObject: object))
    }

    // MARK: - one picture

    private func render(_ kind: Kind, light: Bool, solid: Bool, to url: URL) throws {
        let defaults = UserDefaults.standard
        let kept = defaults.string(forKey: PhoneProjectChoice.storeKey)
        defaults.set(kind == .project ? "pocket-weather" : "",
                     forKey: PhoneProjectChoice.storeKey)
        defer { defaults.set(kept, forKey: PhoneProjectChoice.storeKey) }

        let client = PhoneClient()
        // Nothing an earlier run left in this phone's stores is drawn.
        AgentPresses.shared.forget()
        client.receipts.forget()
        client.snapshot = try Self.frame(kind)
        // Before the first picture the app's own page covers every tab while
        // it is still connecting; Agents' own state is what shows once the
        // first try has failed.
        client.status = kind == .connecting ? .unreachable : .live
        client.clock.lastHeard = Date()
        if kind == .away {
            AwayState.shared.via = .relay
            AwayState.shared.leaseExpiresAt = Date().timeIntervalSince1970 + 3600
        }
        defer {
            AwayState.shared.via = .lan
            AwayState.shared.leaseExpiresAt = 0
            LookPresses.shared.undo()
            client.receipts.forget()
            AgentPresses.shared.forget()
        }
        // The longest-waiting row, so the words are at the top at any size.
        if kind == .refused {
            let receipt = client.receipts.open(
                action: PhoneActions.hideSession, scope: "s-cipher",
                fields: ["session_id": "s-cipher"], effect: .rowGone(sessionId: "s-cipher"),
                pairingToken: "sample")
            client.receipts.refuse(receipt.id, detail: "That agent cannot be hidden now.")
        }

        let content = ContentView(client: client, pairing: PairingStore(), outbox: OutboxStore())
            .environment(\.lookOptions, LookOptions(solidBars: solid))
            .environment(\.signalGlassAllowed, !solid)
            .environment(\.phoneClassicTabs, solid)
        let window = try show(content, scheme: light ? .light : .dark)
        defer { close(window) }
        wait(0.5)
        if kind == .terminals {
            PhoneRouter.shared.open(try XCTUnwrap(URL(string: "bobphone://terminals")))
        } else {
            PhoneRouter.shared.go(.fleet)
        }
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 1.0)
        if kind == .held {
            Task { @MainActor in
                _ = await AgentPresses.shared.press(.hide, session: "s-hex", name: "Hex",
                                                    client: client)
            }
            wait(1.0)
        }
        if kind == .foot { try scrollToFoot(in: window) }
        try XCTUnwrap(picture(window).pngData()).write(to: url)
    }

    /// Scrolls until the end stops moving: a lazy list only learns its
    /// length as it goes.
    private func scrollToFoot(in window: UIWindow) throws {
        let list = try XCTUnwrap(scrolls(in: window).max {
            $0.contentSize.height < $1.contentSize.height
        })
        var last = -CGFloat.greatestFiniteMagnitude
        for _ in 0..<40 {
            let end = max(0, list.contentSize.height - list.bounds.height
                + list.adjustedContentInset.bottom)
            if abs(end - last) < 1 && abs(list.contentOffset.y - end) < 1 { return }
            last = end
            list.setContentOffset(CGPoint(x: 0, y: end), animated: false)
            wait(0.5)
        }
        XCTFail("the foot kept moving")
    }

    // MARK: - the window

    private func show(_ view: some View, scheme: UIUserInterfaceStyle) throws -> UIWindow {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = scheme
        LookVariant.dress(window)
        window.rootViewController = UIHostingController(rootView: AnyView(view))
        window.makeKeyAndVisible()
        return window
    }

    private func close(_ window: UIWindow) {
        (window.rootViewController as? UIHostingController<AnyView>)?.rootView = AnyView(EmptyView())
        wait(0.5)
        window.rootViewController?.dismiss(animated: false)
        window.isHidden = true
        window.rootViewController = nil
        wait(0.3)
    }

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func scrolls(in view: UIView) -> [UIScrollView] {
        (view as? UIScrollView).map { [$0] } ?? view.subviews.flatMap { scrolls(in: $0) }
    }

    private func picture(_ window: UIWindow) -> UIImage {
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        return UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
    }
}
