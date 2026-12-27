import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// The made-up working day the Mac's front-page pictures are drawn from
/// (`panel/Tests/Fixtures/readme-day.json`), read by the phone, and the day
/// the other test classes share (`demo-shots.json`, `mainFrame()`).
///
/// `testDemoDayDecodesOnPhone`: the README's day must decode through the
/// phone's `Snapshot` with nobody waiting, and with one question in its
/// `asking` frame; the shared day must leave something under Needs you.
///
/// `testRenderPhoneShots` draws the README's iPhone screens
/// (`docs/images/SHOTS.md`, *The iPhone's screens*): the Dashboard, Agents,
/// the Board, the Chief Agent's chat and Cipher's sheet, with his question. It runs only when
/// `BOB_DEMO_SHOTS_OUT` is set (as `TEST_RUNNER_BOB_DEMO_SHOTS_OUT`) on a
/// throwaway simulator. The client is never started — a made-up pairing, no
/// poll — so nothing leaves the simulator; the tab and the sheet are chosen
/// through the router's own deep-link slot.
@MainActor
final class DemoShotsTests: XCTestCase {

    static let fixtureURL = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent()
        .appendingPathComponent("panel/Tests/Fixtures/demo-shots.json")

    /// The README's own calm day, read by this class alone: a new picture
    /// never changes what a behaviour test stands on.
    static let readmeDayURL = fixtureURL.deletingLastPathComponent()
        .appendingPathComponent("readme-day.json")

    static let timeKeys: Set<String> = ["generated_at", "last_event", "since",
                                        "started_at", "quiet_since",
                                        "at", "ts"]

    static func shifted(_ value: Any, by delta: Double) -> Any {
        if let dict = value as? [String: Any] {
            var out: [String: Any] = [:]
            for (key, inner) in dict {
                let isTime = timeKeys.contains(key) || key.hasSuffix("_at")
                    || key.hasSuffix("_since")
                if isTime, let number = inner as? NSNumber,
                   CFGetTypeID(number) != CFBooleanGetTypeID() {
                    out[key] = number.doubleValue + delta
                } else {
                    out[key] = shifted(inner, by: delta)
                }
            }
            return out
        }
        if let list = value as? [Any] {
            // `hour`'s rows carry their clock first, with no key of its own.
            if let first = list.first as? NSNumber, first.doubleValue > 1_000_000_000 {
                return [first.doubleValue + delta] + list.dropFirst()
            }
            return list.map { shifted($0, by: delta) }
        }
        return value
    }

    static func day(_ file: URL) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(contentsOf: file)) as? [String: Any])
    }

    /// How far the day's clocks move to stand at now.
    static func delta(of raw: [String: Any]) throws -> Double {
        let meta = try XCTUnwrap(raw["metadata"] as? [String: Any])
        let base = try XCTUnwrap((meta["base_epoch"] as? NSNumber)?.doubleValue)
        return Date().timeIntervalSince1970 - base
    }

    /// The day's usage limits, the ones the Mac's window draws.
    static func usage() throws -> [UsageBar] {
        let raw = try day(readmeDayURL)
        let limits = try XCTUnwrap((raw["usage"] as? [String: Any])?["limits"] as? [String: Any])
        let bars = shifted(try XCTUnwrap(limits["bars"]), by: try delta(of: raw))
        return try JSONDecoder().decode([UsageBar].self,
                                        from: JSONSerialization.data(withJSONObject: bars))
    }

    /// The day's own chat of one session, as a check-in would bring it.
    static func chat(_ session: String) throws -> ConversationPage {
        let raw = try day(readmeDayURL)
        let chats = try XCTUnwrap(raw["conversations"] as? [String: Any])
        let page = shifted(try XCTUnwrap(chats[session]), by: try delta(of: raw))
        return try JSONDecoder().decode(ConversationPage.self,
                                        from: JSONSerialization.data(withJSONObject: page))
    }

    /// The shared day's main frame, every clock moved to now.
    static func mainFrame() throws -> Snapshot { try frame(of: fixtureURL, asking: false) }

    /// The README's day. `asking` is the frame with Cipher's question open:
    /// that frame's waiting row stands in for the agent's working one.
    static func readmeFrame(asking: Bool = false) throws -> Snapshot {
        try frame(of: readmeDayURL, asking: asking)
    }

    private static func frame(of file: URL, asking: Bool) throws -> Snapshot {
        let raw = try day(file)
        let meta = try XCTUnwrap(raw["metadata"] as? [String: Any])
        XCTAssertEqual(meta["synthetic"] as? Bool, true)
        let frames = try XCTUnwrap(raw["frames"] as? [String: Any])
        var frame = try XCTUnwrap(frames["main"] as? [String: Any])
        if asking {
            var agents = try XCTUnwrap(frame["agents"] as? [String: Any])
            let over = try XCTUnwrap((frames["asking"] as? [String: Any])?["agents"] as? [String: Any])
            let waiting = try XCTUnwrap(over["waiting"] as? [[String: Any]])
            let ids = waiting.compactMap { $0["session_id"] as? String }
            agents["running"] = (agents["running"] as? [[String: Any]])?.filter {
                !ids.contains($0["session_id"] as? String ?? "")
            }
            agents["waiting"] = waiting
            frame["agents"] = agents
        }
        let main = shifted(frame, by: try delta(of: raw))
        return try JSONDecoder().decode(Snapshot.self,
                                        from: JSONSerialization.data(withJSONObject: main))
    }

    func testDemoDayDecodesOnPhone() throws {
        let snapshot = try Self.readmeFrame()
        XCTAssertEqual(snapshot.needsYouCount, 0)
        let fleet = snapshot.agents.running.count + snapshot.agents.waiting.count
            + snapshot.agents.sleeping.count
        XCTAssertEqual(fleet, 10)
        XCTAssertEqual(try Self.usage().count, 6)
        let asking = try Self.readmeFrame(asking: true)
        XCTAssertEqual(asking.needsYouCount, 1)
        XCTAssertEqual(asking.agents.waiting.first?.nickname, "Cipher")

        let shared = try Self.mainFrame()
        XCTAssertGreaterThanOrEqual(shared.needsYouCount, 1)
        XCTAssertEqual(shared.agents.running.count + shared.agents.waiting.count
            + shared.agents.sleeping.count, 6)
        XCTAssertEqual(shared.agents.waiting.first?.nickname, "Cipher")
    }

    func testRenderPhoneShots() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["BOB_DEMO_SHOTS_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set BOB_DEMO_SHOTS_OUT to render the README's iPhone screens.")
        }
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)

        // 9:41 on the phone's own clock, as on the Mac's pictures.
        let zone = NSTimeZone.default
        defer { NSTimeZone.default = zone }
        let utc = Int(Date().timeIntervalSince1970) % 86_400
        var offset = 9 * 3600 + 41 * 60 - utc
        if offset < -43_200 { offset += 86_400 }
        NSTimeZone.default = TimeZone(secondsFromGMT: offset / 60 * 60) ?? .current

        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let client = PhoneClient()
        client.snapshot = try Self.readmeFrame()
        client.usage = try Self.usage()
        client.status = .live
        client.clock.lastHeard = Date()
        client.standForTests(record: try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"sample","host":"127.0.0.1","port":1,"deviceId":"sample"}"#.utf8)))
        for session in ["demo-chief", "demo-cipher"] {
            client.conversationCache.apply(try Self.chat(session), session: session)
        }

        let window = UIWindow(windowScene: scene)
        window.windowLevel = .alert + 1
        window.overrideUserInterfaceStyle = .dark
        window.rootViewController = UIHostingController(rootView: ContentView(
            client: client, pairing: PairingStore(), outbox: OutboxStore()))
        window.makeKeyAndVisible()
        defer { window.isHidden = true }

        func wait(_ seconds: TimeInterval) {
            RunLoop.main.run(until: Date().addingTimeInterval(seconds))
        }
        // Past the Dashboard's decrypt, so the tabs draw settled.
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 0.6)
        try write(window, to: out.appendingPathComponent("phone-dashboard.png"))

        // The page's end: the road's last stages, who works, limits, the Mac.
        if let scroll = Self.tallest(in: window) {
            scroll.setContentOffset(CGPoint(x: 0, y: scroll.contentSize.height
                + scroll.adjustedContentInset.bottom - scroll.bounds.height), animated: false)
            wait(0.6)
            try write(window, to: out.appendingPathComponent("phone-dashboard-end.png"))
        }

        func tab(_ destination: PhoneTab, named file: String) throws {
            PhoneRouter.shared.go(destination)
            wait(1.2)
            try write(window, to: out.appendingPathComponent(file))
        }
        try tab(.fleet, named: "phone-fleet.png")
        try tab(.board, named: "phone-board.png")
        try tab(.chief, named: "phone-chief.png")

        client.snapshot = try Self.readmeFrame(asking: true)
        // The widget's own deep link: Cipher's sheet, opening on Main.
        let cipher = try XCTUnwrap(client.snapshot.agents.waiting
            .first { $0.nickname == "Cipher" })
        let url = try XCTUnwrap(URL(string: "\(FleetLinks.scheme)://fleet?session=\(cipher.sessionId)"))
        PhoneRouter.shared.open(url)
        wait(1.5)
        try write(window, to: out.appendingPathComponent("phone-cipher.png"))
    }

    private static func tallest(in view: UIView) -> UIScrollView? {
        ([view as? UIScrollView] + view.subviews.map { tallest(in: $0) }).compactMap { $0 }
            .filter { $0.window != nil && !$0.isHidden }
            .max { $0.contentSize.height < $1.contentSize.height }
    }

    /// The picture the simulator's own compositor makes, where glass blurs
    /// what lies behind it: the command that runs this test
    /// (`docs/images/SHOTS.md`) answers a `.want` file with a screenshot.
    /// Alone, the test draws the window itself, whose glass is clearer than
    /// a real phone's.
    private func write(_ window: UIWindow, to url: URL) throws {
        let files = FileManager.default
        try? files.removeItem(at: url)
        let want = url.deletingPathExtension().appendingPathExtension("want")
        try Data().write(to: want)
        for _ in 0..<50 where files.fileExists(atPath: want.path) {
            RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        }
        if files.fileExists(atPath: url.path), !files.fileExists(atPath: want.path) { return }
        try? files.removeItem(at: want)
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let renderer = UIGraphicsImageRenderer(bounds: window.bounds, format: format)
        let image = renderer.image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(to: url)
    }
}
