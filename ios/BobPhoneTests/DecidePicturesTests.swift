import SwiftUI
import UIKit
import XCTest
@testable import BobPhone

/// Pictures of Quick decisions, the list of checks and one check over
/// invented data, written only where `DARK_ARMY_LOOK_OUT` is set
/// (`tools/phone_look_pictures.py`). The client has no channel to the Mac.
@MainActor
final class DecidePicturesTests: XCTestCase {
    private var client: PhoneClient!
    private var window: UIWindow?
    private var variant = "glass"
    private var out = URL(fileURLWithPath: "/")
    private var scheme: UIUserInterfaceStyle = .dark

    /// Also drawn solid, with more contrast and at the largest text.
    private static let starred: Set<String> = [
        "decide-finished", "decide-done", "checks", "check",
    ]

    private func wait(_ seconds: TimeInterval) {
        RunLoop.main.run(until: Date().addingTimeInterval(seconds))
    }

    private func until(_ met: () -> Bool) {
        for _ in 0..<80 where !met() { wait(0.1) }
    }

    // MARK: Sample data

    private func card(_ id: String, _ column: String, _ title: String,
                      change: (inout BoardCard) -> Void = { _ in }) -> BoardCard {
        var card = BoardCard()
        card.id = id
        card.title = title
        card.project = "trailhead"
        card.column = column
        card.tool = "claude"
        if column != "prep" { card.planPath = "plans/sample.md" }
        change(&card)
        return card
    }

    private func finished(_ id: String = "c1", _ title: String = "Faster trail search") -> BoardCard {
        card(id, "done", title) {
            $0.worktreeBranch = "card/\(id)"
            $0.reviewMergeOffered = true
            $0.sessionId = "s-\(id)"
            $0.summary = "Search results now appear in under half a second, even with 10,000 trails."
        }
    }

    private func planned() -> BoardCard {
        card("p1", "backlog", "Sign in with a sample key") {
            $0.summary = "A person can sign in with the key printed on the sample card."
        }
    }

    private func fresh(_ cards: [BoardCard]) throws {
        client = PhoneClient()
        client.receipts.forget()
        client.standForTests(record: try JSONDecoder().decode(PairingRecord.self, from: Data(
            #"{"token":"t","host":"127.0.0.1","port":1,"deviceId":"d"}"#.utf8)))
        var snapshot = try DemoShotsTests.mainFrame()
        snapshot.board.cards = cards + [
            card("w1", "in_progress", "The widget on the home page") { $0.beingWorked = true },
            card("q1", "prep", "Tags for the toy notes"),
        ]
        snapshot.board.available = true
        snapshot.board.mergeWritable = true
        snapshot.board.dispatchEnabled = true
        snapshot.board.planApprovalSupported = true
        snapshot.board.manualOutcomeWritable = true
        let agent = #"""
        {"session_id":"s-c1","nickname":"Vex","work_report":{"labelled":true,
        "headline":"Search results now appear in under half a second, even with 10,000 trails.",
        "changed":["The search keeps a small index on disk."],
        "verified":["Searched 10,000 sample trails."],
        "unchecked":["Search for a trail with a typo in it"],
        "why_not_automated":"feel: typing on a real phone."}}
        """#
        snapshot.agents.running.append(try JSONDecoder().decode(Agent.self,
                                                                from: Data(agent.utf8)))
        client.snapshot = snapshot
        client.status = .live
        client.clock.lastHeard = Date()
        CardPress.presses = LookPresses(hold: VerdictHold(seconds: 60))
    }

    private func entry(_ path: String, _ check: String, _ status: String,
                       project: String = "inkwell", hours: Double = 1) -> ManualCheckEntry {
        var entry = ManualCheckEntry()
        entry.path = path
        entry.check = check
        entry.status = status
        entry.project = project
        entry.created = ISO8601DateFormatter().string(
            from: Date().addingTimeInterval(-hours * 3600))
        entry.stepsPreview = "1. Open it.\n2. Look.\n3. Say what you saw."
        if status == "passed" { entry.outcome = "Looked right." }
        return entry
    }

    private var entries: [ManualCheckEntry] {
        var out = [entry("o1", "Sign in on a real iPhone", "open"),
                   entry("o2", "Read the widget in sunlight", "open",
                         project: "pocket-weather", hours: 30)]
        out += (1...14).map { entry("p\($0)", "Sample check \($0) on the iPhone", "passed") }
        out.append(entry("f1", "The lock screen card at night", "failed"))
        out += (1...12).map { entry("u\($0)", "Merged without a look \($0)", "unchecked") }
        return out
    }

    private func list(_ checks: [ManualCheckEntry]?) -> (String) async -> ManualChecksReport? {
        { words in
            guard let checks else { return nil }
            var report = ManualChecksReport()
            report.available = true
            report.checks = words.isEmpty ? checks
                : checks.filter { $0.check.lowercased().contains(words.lowercased()) }
            return report
        }
    }

    private func checkDocument() -> (String) async -> ManualCheckDocument? {
        { _ in
            var document = ManualCheckDocument()
            document.available = true
            document.text = """
            ## Steps
            1. Open inkwell and press Sign in
            2. Look at the phone when Face ID asks
            3. You should land on your notes, not on the welcome page

            Why not automated: a test cannot use Face ID.
            """
            return document
        }
    }

    private func reader() -> ManualCheckReaderView {
        ManualCheckReaderView(client: client,
                              entry: entry("o1", "Sign in on a real iPhone", "open"),
                              readText: checkDocument(), onRecorded: {})
    }

    // MARK: Drawing

    private func show<V: View>(_ view: V) throws -> UIWindow {
        close()
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first)
        let made = UIWindow(windowScene: scene)
        made.frame = CGRect(x: 0, y: 0, width: 402, height: 874)
        made.windowLevel = .alert + 1
        made.overrideUserInterfaceStyle = scheme
        if variant == "text" {
            made.traitOverrides.preferredContentSizeCategory = .accessibilityExtraExtraExtraLarge
        }
        if variant == "contrast" { made.traitOverrides.accessibilityContrast = .high }
        let solid = variant == "solid"
        let page = NavigationStack { view }.environmentObject(PhoneSheetRouter())
        let sized = variant == "text"
            ? AnyView(page.environment(\.dynamicTypeSize, .accessibility5)) : AnyView(page)
        made.rootViewController = UIHostingController(rootView: AnyView(
            sized.environment(\.lookOptions, LookOptions(solidBars: solid))
                .environment(\.signalGlassAllowed, !solid)))
        made.makeKeyAndVisible()
        window = made
        wait(DecryptMotion.screenDuration + DecryptMotion.finalHold + 0.8)
        return made
    }

    private func close() {
        window?.isHidden = true
        window?.rootViewController = nil
        window = nil
    }

    private func save(_ name: String) throws {
        guard variant == "glass" || Self.starred.contains(name), let window else { return }
        let light = scheme == .light ? "light" : "dark"
        let format = UIGraphicsImageRendererFormat()
        format.scale = window.screen.scale
        format.preferredRange = .standard
        let image = UIGraphicsImageRenderer(bounds: window.bounds, format: format).image { _ in
            _ = window.drawHierarchy(in: window.bounds, afterScreenUpdates: true)
        }
        try XCTUnwrap(image.pngData()).write(
            to: out.appendingPathComponent("\(name)--\(light)--\(variant).png"))
    }

    private func activate(_ prefix: String) throws {
        let window = try XCTUnwrap(window)
        var found: NSObject?
        BoardStageScreenTests.elements(window) { object in
            if found == nil, object.accessibilityLabel?.hasPrefix(prefix) == true,
               object.accessibilityTraits.contains(.button) { found = object }
        }
        XCTAssertTrue(try XCTUnwrap(found, "no button \(prefix)").accessibilityActivate(), prefix)
        wait(0.8)
    }

    // MARK: The shots

    private func decideShots() throws {
        try fresh([finished(), finished("c2", "Trail photos load once"), planned()])
        _ = try show(QuickDecisionsView(client: client))
        try save("decide-finished")
        try activate(QuickDecisions.spoken(.reviewMerge))
        try save("decide-undo")
        CardPress.presses.undo()

        try fresh([planned()])
        _ = try show(QuickDecisionsView(client: client))
        try save("decide-planned")

        try fresh([finished()])
        client.status = .unreachable
        client.clock.lastHeard = Date().addingTimeInterval(-720)
        _ = try show(QuickDecisionsView(client: client))
        try save("decide-away")

        try fresh([])
        _ = try show(QuickDecisionsView(client: client))
        try save("decide-empty")

        // Merge one, skip one, start one; then the Mac refuses the merge.
        try fresh([finished(), finished("c2", "Trail photos load once"), planned()])
        CardPress.presses = LookPresses(hold: VerdictHold(seconds: 0.2))
        _ = try show(QuickDecisionsView(client: client))
        try activate(QuickDecisions.spoken(.reviewMerge))
        until { !client.receipts.receipts.isEmpty }
        wait(0.6)
        try activate(QuickDecisions.skipSpoken)
        try activate(QuickDecisions.spoken(.start))
        until { client.receipts.receipts.count == 2 }
        wait(0.6)
        let merge = try XCTUnwrap(client.receipts.receipts.first {
            $0.action == PhoneActions.boardReviewMerge
        })
        client.receipts.refuse(merge.id, detail: "A review is already running for this project.")
        wait(0.8)
        heard()
        try save("decide-done")
        try activate("Faster trail search")
        heard()
        try save("decide-refused")
    }

    /// The Mac was heard just now, so no page says it is silent.
    private func heard() {
        // A press's send to the sample address fails and leaves the client
        // saying unreachable.
        client.status = .live
        client.clock.lastHeard = Date()
        client.snapshot.generatedAt = Date().timeIntervalSince1970
        wait(0.8)
    }

    private func checkShots() throws {
        try fresh([])
        _ = try show(ManualChecksView(client: client, read: list(entries)))
        try save("checks")

        try fresh([])
        _ = try show(ManualChecksView(client: client, read: list(entries), searching: "the"))
        wait(0.6)
        try save("checks-search")

        try fresh([])
        _ = try show(ManualChecksView(client: client, read: list(nil)))
        try save("checks-failed-load")

        try fresh([])
        _ = try show(ManualChecksView(client: client, read: list(entries.filter {
            $0.status == "passed"
        })))
        try save("checks-empty")

        try fresh([])
        _ = try show(reader())
        try activate("Open inkwell")
        try save("check")
        try activate("Failed")
        try save("check-failed")

        try fresh([])
        _ = try show(reader())
        _ = client.receipts.enqueue(
            action: PhoneActions.boardManualOutcome, scope: "o1",
            fields: ["path": "o1", "status": "passed", "note": ""], effect: .none,
            pairingToken: "t", authorised: false)
        wait(0.8)
        try save("check-queued")

        try fresh([])
        client.snapshot.board.manualOutcomeWritable = false
        _ = try show(reader())
        try save("check-older-mac")
    }

    func testRenderTheDecidePictures() throws {
        let env = ProcessInfo.processInfo.environment
        guard let outPath = env["DARK_ARMY_LOOK_OUT"], !outPath.isEmpty else {
            throw XCTSkip("Set DARK_ARMY_LOOK_OUT to render the pictures.")
        }
        variant = env["DARK_ARMY_LOOK_VARIANT"] ?? "glass"
        out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let spoken = SpokenScreen.set(true)
        UIView.setAnimationsEnabled(false)
        defer {
            close()
            CardPress.presses.undo()
            CardPress.presses = LookPresses.shared
            client?.receipts.forget()
            UIView.setAnimationsEnabled(true)
            SpokenScreen.set(spoken ?? false)
        }
        for light in [false, true] {
            scheme = light ? .light : .dark
            try decideShots()
            try checkShots()
        }
    }
}
