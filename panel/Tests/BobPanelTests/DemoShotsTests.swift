import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The front page's pictures, drawn by the panel's own views from one
/// made-up working day (`Fixtures/readme-day.json`).
///
/// `testDemoDayDecodes` always runs: the fixture must decode through the
/// real `Snapshot` and tell the story the pictures promise. So does
/// `testTheOpenCardWindowHoldsNothingBack`: the widget card, opened the way
/// a click on the board opens it, holds nothing back from Save. The render only
/// runs when `tools/demo_shots.py panel` sets `BOB_DEMO_SHOTS_OUT`; it hosts
/// `PanelView` and the card window in borderless off-screen windows and
/// never calls `DaemonClient.start()` — `visible` and `boardOpen` are never
/// written, and `DemoShotsProtocol` answers every `URLSession.shared` request
/// from the fixture, so nothing reaches the running Dark Army. The request
/// log proves it: no `/api/events`, no write. The card window's layer opens
/// its card through `BoardState.openEditor`, the person's own route, so the
/// editor holds the card's text; its MORE and PLAN folds are pressed by their
/// labels, and each must then report itself open.
final class DemoShotsTests: XCTestCase {

    // MARK: - The fixture

    static let fixtureURL = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("Fixtures/demo-shots.json")

    /// The README's own calm day. No other test reads it, so a new picture
    /// never changes what a behaviour test stands on; `fixtureURL` is theirs.
    static let readmeDayURL = fixtureURL.deletingLastPathComponent()
        .appendingPathComponent("readme-day.json")

    /// Every clock in the day is written against `metadata.base_epoch`;
    /// moving them all by the same amount makes "waiting 2m" read as two
    /// minutes on whatever day the pictures are taken.
    static let timeKeys: Set<String> = ["generated_at", "last_event", "since",
                                        "started_at", "quiet_since",
                                        "at", "ts"]

    static func isTimeKey(_ key: String) -> Bool {
        timeKeys.contains(key) || key.hasSuffix("_at") || key.hasSuffix("_since")
    }

    static func shifted(_ value: Any, by delta: Double) -> Any {
        if let dict = value as? [String: Any] {
            var out: [String: Any] = [:]
            for (key, inner) in dict {
                if isTimeKey(key), let number = inner as? NSNumber,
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

    /// Replace every project folder in the day with a real folder, in memory
    /// only — the card window reads the plan through `BoardDocuments`, which
    /// resolves inside the card's own root on disk.
    static func rerooted(_ value: Any, from: String, to: String) -> Any {
        if let dict = value as? [String: Any] {
            return dict.mapValues { rerooted($0, from: from, to: to) }
        }
        if let list = value as? [Any] { return list.map { rerooted($0, from: from, to: to) } }
        if let text = value as? String, text.hasPrefix(from) {
            return to + text.dropFirst(from.count)
        }
        return value
    }

    struct Day {
        let root: [String: Any]
        let now: Double

        var main: Any { frame("main") }
        var firstRun: Any { frame("first_run") }

        /// The same morning with one question open: `main`, with the frame
        /// `asking`'s waiting row in place of that agent's working one.
        var asking: Any {
            guard var out = main as? [String: Any], var agents = out["agents"] as? [String: Any],
                  let over = (frame("asking") as? [String: Any])?["agents"] as? [String: Any],
                  let waiting = over["waiting"] as? [[String: Any]] else { return main }
            let ids = Set(waiting.compactMap { $0["session_id"] as? String })
            let running = (agents["running"] as? [[String: Any]]) ?? []
            agents["running"] = running.filter { !ids.contains($0["session_id"] as? String ?? "") }
            agents["waiting"] = waiting
            out["agents"] = agents
            return out
        }

        func frame(_ name: String) -> Any {
            ((root["frames"] as? [String: Any]) ?? [:])[name] ?? [:]
        }

        var metadata: [String: Any] { (root["metadata"] as? [String: Any]) ?? [:] }
        var projects: [String] { (metadata["projects"] as? [String]) ?? [] }
        var documents: [String: String] { (root["documents"] as? [String: String]) ?? [:] }
    }

    static func loadDay(_ file: URL = fixtureURL,
                        now: Double = Date().timeIntervalSince1970) throws -> Day {
        let raw = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(contentsOf: file)) as? [String: Any])
        let meta = try XCTUnwrap(raw["metadata"] as? [String: Any])
        XCTAssertEqual(meta["synthetic"] as? Bool, true)
        let base = try XCTUnwrap((meta["base_epoch"] as? NSNumber)?.doubleValue)
        let shiftedRoot = try XCTUnwrap(shifted(raw, by: now - base) as? [String: Any])
        return Day(root: shiftedRoot, now: now)
    }

    static func decode<T: Decodable>(_ value: Any, as type: T.Type) throws -> T {
        try JSONDecoder().decode(type, from: JSONSerialization.data(withJSONObject: value))
    }

    // MARK: - Always: the story decodes

    func testDemoDayDecodes() throws {
        let day = try Self.loadDay(Self.readmeDayURL)
        let main = try Self.decode(day.main, as: Snapshot.self)
        let first = try Self.decode(day.firstRun, as: Snapshot.self)
        let asking = try Self.decode(day.asking, as: Snapshot.self)

        // The fleet: four building and one reviewing, nobody waiting on you,
        // Ledger resting beside the Chief Agent, a Lead, the Delivery Lead and
        // Scout, one done.
        XCTAssertEqual(main.agents.running.count, 5)
        XCTAssertEqual(main.agents.waiting.count, 0)
        XCTAssertEqual(asking.agents.running.count, 4)
        XCTAssertEqual(main.agents.sleeping.count, 5)
        XCTAssertEqual(ProjectRailRules.chiefTab(in: main.mission)?.sessionId, "demo-chief")
        XCTAssertEqual(main.testMachines.machines.count, 3)
        XCTAssertEqual(main.workRoad.projects.count, 3)
        XCTAssertEqual(main.agents.finished.count, 1)
        XCTAssertEqual(asking.agents.waiting.first?.nickname, "Cipher")
        XCTAssertEqual(asking.agents.waiting.first?.questionList.first?.options.count, 3)

        // The board: fourteen cards, two to three to four to five.
        let cards = main.board.cards
        XCTAssertEqual(cards.count, 14)
        let perColumn = ["prep", "backlog", "in_progress", "done"].map { column in
            cards.filter { $0.column == column }.count
        }
        XCTAssertEqual(perColumn, [2, 3, 4, 5])
        let widget = try XCTUnwrap(cards.first { $0.title == "Widget for tomorrow's forecast" })
        XCTAssertFalse(widget.planPath.isEmpty)
        XCTAssertNotNil(cards.first { $0.column == "in_progress" && $0.runFigures != nil })
        // One Prep card came from a Dark Army workflow (its FOLLOW-UP badge).
        XCTAssertEqual(cards.filter { $0.source == "workflow" }.map(\.title),
                       ["Rate-limit headers on public endpoints"])

        // Nothing on any row could open a terminal socket or name a process.
        let rows = main.agents.running + asking.agents.waiting + main.agents.sleeping
            + main.agents.finished
        XCTAssertTrue(rows.allSatisfy { $0.pid == nil && !$0.ownTerminal && !$0.channel
            && !$0.canStop && !$0.canClose && !$0.canJump && !$0.canTerminalInput })
        XCTAssertEqual(rows.filter(\.canType).map(\.nickname), ["Cipher"])

        // The inbox holds Cipher's one question and nothing the calm day left.
        let asks = asking.agents.waiting.map { SectionRow(agent: $0, category: .waiting) }
        XCTAssertEqual(Inbox.items(rows: asks, prompts: asking.permissions,
                                   cards: asking.board.cards, now: day.now).count, 1)

        // The first-run frame shows the checklist with one step done.
        XCTAssertEqual(FirstRunChecklist.decide(enrollment: first.enrollment, completed: false),
                       .show)
        XCTAssertEqual(FirstRunChecklist.decide(enrollment: main.enrollment, completed: false),
                       .unsupported)
        try checkSharedDay()
    }

    /// The day the other test classes read: somebody waits, three things ask.
    private func checkSharedDay() throws {
        let day = try Self.loadDay()
        let main = try Self.decode(day.main, as: Snapshot.self)

        // The fleet: three working, one waiting on you, two resting, one done.
        XCTAssertEqual(main.agents.running.count, 3)
        XCTAssertEqual(main.agents.waiting.count, 1)
        XCTAssertEqual(main.agents.sleeping.count, 2)
        XCTAssertEqual(main.agents.finished.count, 1)
        XCTAssertEqual(main.agents.waiting.first?.nickname, "Cipher")
        XCTAssertEqual(main.agents.waiting.first?.questionList.first?.options.count, 3)

        // The board: eleven cards, two to three to four to two.
        let cards = main.board.cards
        XCTAssertEqual(cards.count, 11)
        let perColumn = ["prep", "backlog", "in_progress", "done"].map { column in
            cards.filter { $0.column == column }.count
        }
        XCTAssertEqual(perColumn, [2, 3, 4, 2])
        let widget = try XCTUnwrap(cards.first { $0.title == "Widget for tomorrow's forecast" })
        XCTAssertFalse(widget.planPath.isEmpty)
        XCTAssertNotNil(cards.first { $0.column == "in_progress" && $0.runFigures != nil })
        // Forge parked a one-way decision on his card, and one Prep card
        // came from a Dark Army workflow (its FOLLOW-UP badge).
        XCTAssertEqual(cards.filter(\.decisionDue).map(\.title), ["Paginate the trails list"])
        XCTAssertEqual(cards.filter { $0.source == "workflow" }.map(\.title),
                       ["Rate-limit headers on public endpoints"])

        // The inbox: Cipher's answer, the Done card's look and Forge's
        // parked card decision (an ANSWER entry, `decision`) — three things.
        let waitingRows = main.agents.waiting.map { SectionRow(agent: $0, category: .waiting) }
        let inbox = Inbox.items(rows: waitingRows, prompts: main.permissions,
                                cards: cards, now: day.now)
        XCTAssertEqual(inbox.count, 3)
    }

    /// The card window in the board picture is a saved, titled card. Opened
    /// the way a click on the board opens it, its editor holds the card's
    /// title and nothing holds Save — no "Name it first" beside a dim button.
    @MainActor
    func testTheOpenCardWindowHoldsNothingBack() throws {
        let day = try Self.loadDay(Self.readmeDayURL)
        let main = try Self.decode(day.main, as: Snapshot.self)
        let card = try XCTUnwrap(main.board.cards.first {
            $0.title == "Widget for tomorrow's forecast" })
        let state = BoardState()
        state.openEditor(card, client: DaemonClient())
        XCTAssertTrue(state.isOpen(card.id))
        let model = try XCTUnwrap(state.cardModel(card.id))
        XCTAssertEqual(model.editor.draft.title, card.title)
        XCTAssertTrue(model.editor.draft.expanded)
        XCTAssertNil(model.saveHoldReason,
                     "a saved, titled card holds nothing back from Save")
    }

    // MARK: - On request: the agent's evidence on a finished card

    /// The seam this card's own `evidence.md` was made through
    /// (`docs/agent-checks.md`): the "Checked by the assistant" block under a
    /// close note, drawn by the panel's own `CardEvidenceView` with a fixture
    /// `CardEvidence` holding one picture, into `BOB_DEMO_SHOTS_OUT`.
    @MainActor
    func testRenderEvidenceBlock() throws {
        guard let outPath = ProcessInfo.processInfo.environment["BOB_DEMO_SHOTS_OUT"],
              !outPath.isEmpty else {
            throw XCTSkip("Set BOB_DEMO_SHOTS_OUT (tools/demo_shots.py panel) to render.")
        }
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        NSApp.appearance = NSAppearance(named: .darkAqua)

        // The attached picture: a small made-up screenshot, written beside.
        let picture = out.appendingPathComponent("fixture-sheet.png")
        let rep = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: 360, pixelsHigh: 140, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0))
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        NSColor(calibratedRed: 0.08, green: 0.12, blue: 0.1, alpha: 1).setFill()
        NSRect(x: 0, y: 0, width: 360, height: 140).fill()
        NSColor(calibratedRed: 0.3, green: 0.9, blue: 0.5, alpha: 1).setFill()
        NSRect(x: 16, y: 96, width: 200, height: 22).fill()
        NSRect(x: 16, y: 60, width: 288, height: 14).fill()
        NSRect(x: 16, y: 32, width: 150, height: 14).fill()
        NSGraphicsContext.restoreGraphicsState()
        try XCTUnwrap(rep.representation(using: .png, properties: [:])).write(to: picture)

        let text = """
        # The strip fits

        - **Card:** Fit the strip
        - **Driver:** test-harness render
        - **Result:** passed

        ## Checks

        1. `swift test --filter DemoShotsTests` - passed - the sheet drew

        ## Files

        - fixture-sheet.png
        """
        let evidence = CardEvidence(
            available: true, path: out.appendingPathComponent("evidence.md").path,
            text: text,
            files: [CardEvidenceFile(name: "fixture-sheet.png", path: picture.path),
                    CardEvidenceFile(name: "missing.png", path: out.appendingPathComponent("missing.png").path)])
        let window = DemoWindow(size: NSSize(width: 520, height: 420)) {
            CardEvidenceView(evidence: evidence)
                .padding(14)
                .frame(maxHeight: .infinity, alignment: .top)
                .background(Color(nsColor: Theme.nsBg))
        }
        defer { window.close() }
        window.settle(1.2)
        let shot = out.appendingPathComponent("evidence-block.png")
        try window.write(to: shot)
        let size = (try FileManager.default.attributesOfItem(atPath: shot.path)[.size]
            as? NSNumber)?.intValue ?? 0
        XCTAssertGreaterThan(size, 1000, "the evidence render must be written and non-empty")
    }

    // MARK: - On request: the render

    @MainActor
    func testRenderDemoShots() throws {
        guard let outPath = ProcessInfo.processInfo.environment["BOB_DEMO_SHOTS_OUT"],
              !outPath.isEmpty else {
            throw XCTSkip("Set BOB_DEMO_SHOTS_OUT (tools/demo_shots.py panel) to render.")
        }
        let out = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)

        // The pictures are the same on every Mac: English dates, whatever the
        // machine's own language. The argument domain is volatile — nothing
        // is written to anyone's preferences.
        UserDefaults.standard.setVolatileDomain(
            ["AppleLocale": "en_GB", "AppleLanguages": ["en-GB"]],
            forName: UserDefaults.argumentDomain)
        // A quarter to ten in the morning, whenever the pictures are taken.
        let utc = Int(Date().timeIntervalSince1970) % 86_400
        var offset = 9 * 3600 + 41 * 60 - utc
        if offset < -43_200 { offset += 86_400 }
        let minutes = abs(offset) / 60
        // The system's own zone too: some of the app's clocks read that one.
        setenv("TZ", String(format: "GMT%@%02d%02d", offset < 0 ? "-" : "+",
                            minutes / 60, minutes % 60), 1)
        NSTimeZone.resetSystemTimeZone()
        NSTimeZone.default = TimeZone(secondsFromGMT: offset / 60 * 60) ?? .current

        let day = try Self.loadDay(Self.readmeDayURL)

        // Real project folders, so the card window can read its plan.
        let demoRoot = FileManager.default.temporaryDirectory
            .appendingPathComponent("dark-army-demo-\(UUID().uuidString)/demo-root")
        defer { try? FileManager.default.removeItem(at: demoRoot.deletingLastPathComponent()) }
        for project in day.projects {
            try FileManager.default.createDirectory(
                at: demoRoot.appendingPathComponent(project), withIntermediateDirectories: true)
        }
        for (relative, text) in day.documents {
            let file = demoRoot.appendingPathComponent("pocket-weather")
                .appendingPathComponent(relative)
            try FileManager.default.createDirectory(
                at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            try text.write(to: file, atomically: true, encoding: .utf8)
        }
        // `BoardDocuments` resolves symlinks; hand it the resolved form.
        let realRoot = demoRoot.resolvingSymlinksInPath().path
        let codeFolder = "/" + "Users/you/Code"
        let mainFrame = Self.rerooted(day.asking, from: codeFolder, to: realRoot)
        let calmFrame = Self.rerooted(day.main, from: codeFolder, to: realRoot)
        let firstFrame = Self.rerooted(day.firstRun, from: codeFolder, to: realRoot)

        DemoShotsProtocol.serve(state: calmFrame, root: day.root)
        XCTAssertTrue(URLProtocol.registerClass(DemoShotsProtocol.self))
        defer { URLProtocol.unregisterClass(DemoShotsProtocol.self) }

        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        NSApp.appearance = NSAppearance(named: .darkAqua)

        let client = DaemonClient()
        client.connected = true
        var snapshot = try Self.decode(mainFrame, as: Snapshot.self)
        snapshot.agentsStamp = snapshot.generatedAt
        client.snapshot = snapshot
        client.usage = try Self.decode(day.root["usage"] ?? [:], as: UsageReport.self).bars
        var context = DaemonClient.PanelContext()
        if let ctx = day.root["context"] as? [String: Any] {
            context.grokPercent = (ctx["grokPercent"] as? NSNumber)?.doubleValue
            context.build = ctx["build"] as? String ?? ""
        }
        // A first launch that went well, for the checklist's launch line.
        context.settings.launch = DaemonClient.LaunchReport(
            hooks: .init(status: "changed"),
            loginItem: .init(status: "changed"))
        // As the app starts: every terminal reads as a chat.
        context.settings.commChat = true
        client.context = context

        // The README's day: the same client on the frame where nobody waits.
        let calm = DaemonClient()
        calm.connected = true
        var calmSnapshot = try Self.decode(calmFrame, as: Snapshot.self)
        calmSnapshot.agentsStamp = calmSnapshot.generatedAt
        calm.snapshot = calmSnapshot
        calm.usage = client.usage
        calm.context = context

        let board = BoardState()
        board.columnFlips = ["done"]
        let keys = KeyRouter()
        let focus = FocusRouter()

        // The window, on Inbox (the default tab).
        let panelSize = NSSize(width: 1180, height: 748)
        let nav = WindowNav()
        let panel = DemoWindow(size: panelSize) {
            DemoWindowChrome(title: "Dark Army") {
                PanelView(client: client, keys: keys, focus: focus, board: board, nav: nav)
            }
        }
        defer { panel.close() }
        panel.settle(0.8)
        try panel.write(to: out.appendingPathComponent("window-inbox.png"))

        // The Agents list, before a row is opened.
        nav.go(.sessions)
        panel.settle(0.5)
        try panel.write(to: out.appendingPathComponent("window-agents.png"))

        // The same window on Agents, with the waiting agent open.
        let cipher = try XCTUnwrap(snapshot.agents.waiting.first { $0.nickname == "Cipher" })
        NotificationCenter.default.post(name: .panelShowSession, object: cipher.sessionId,
                                        userInfo: ["provider": cipher.provider])
        panel.settle(0.8)
        XCTAssertTrue(keys.detailOpen, "Cipher's detail must be open for the question shot")
        try panel.write(to: out.appendingPathComponent("window-agents-cipher.png"))

        // Lead Agents, then History.
        nav.closeAgent()
        nav.go(.leads)
        panel.settle(0.6)
        try panel.write(to: out.appendingPathComponent("window-comm.png"))
        nav.go(.history)
        panel.settle(0.6)
        try panel.write(to: out.appendingPathComponent("window-history.png"))

        // The whole board, wider, for the board shot: all four rows at once.
        let boardSize = NSSize(width: 1640, height: 1000)
        // No title: the shot crops the rail away, and a centred title would
        // sit off-centre over what is left.
        let boardNav = WindowNav()
        boardNav.go(.board)
        let boardWindow = DemoWindow(size: boardSize) {
            DemoWindowChrome(title: "") {
                PanelView(client: client, keys: KeyRouter(), focus: FocusRouter(),
                          board: { let s = BoardState(); s.columnFlips = ["done"]; return s }(),
                          nav: boardNav)
            }
        }
        defer { boardWindow.close() }
        boardWindow.settle(0.8)
        try boardWindow.write(to: out.appendingPathComponent("window-board.png"))
        // The same two places on the wide window.
        boardNav.go(.leads)
        boardWindow.settle(0.6)
        try boardWindow.write(to: out.appendingPathComponent("window-comm-wide.png"))
        boardNav.go(.history)
        boardWindow.settle(0.6)
        try boardWindow.write(to: out.appendingPathComponent("window-history-wide.png"))

        // The card window for the widget card, its plan read from disk.
        let widget = try XCTUnwrap(snapshot.board.cards.first {
            $0.title == "Widget for tomorrow's forecast" })
        let resolved = try XCTUnwrap(BoardDocuments.resolve(widget.planPath, root: widget.root))
        XCTAssertFalse((BoardDocuments.read(resolved) ?? "").isEmpty, "the plan must load")
        // Opened the person's way, so the editor holds the card's own text.
        let cardState = BoardState()
        cardState.openEditor(widget, client: client)
        let cardModel = try XCTUnwrap(cardState.cardModel(widget.id))
        XCTAssertEqual(cardModel.editor.draft.title, widget.title)
        XCTAssertNil(cardModel.saveHoldReason,
                     "a saved, titled card holds nothing back from Save")
        let cardWindow = DemoWindow(size: NSSize(width: CardWindowMetrics.minWidth,
                                                 height: 700)) {
            DemoWindowChrome(title: widget.title) {
                CardPage(client: client, state: cardState, model: cardModel,
                         feed: CardSheetFeed(client: client, cardId: widget.id))
            }
        }
        defer { cardWindow.close() }
        cardWindow.settle(0.8)
        try cardWindow.write(to: out.appendingPathComponent("card-window-shut.png"))
        // The plan is the card window's Plan tab (`CardSections.tabs`),
        // pressed by its label as VoiceOver would; the window must then show
        // the plan tab's own controls, not the Summary it opened on.
        let isPlanTab: (String) -> Bool = { $0 == "Plan" }
        XCTAssertTrue(cardWindow.press(isPlanTab), "the Plan tab must be pressable by its label")
        cardWindow.settle(0.8)
        let shown = cardWindow.labels()
        XCTAssertTrue(shown.contains("Approve the plan"), shown)
        try cardWindow.write(to: out.appendingPathComponent("card-window.png"))
        DemoWindow.stopAccessibility()

        // The first-run checklist, in a fresh window on the first-run frame.
        var first = try Self.decode(firstFrame, as: Snapshot.self)
        first.agentsStamp = first.generatedAt
        XCTAssertEqual(FirstRunChecklist.decide(enrollment: first.enrollment, completed: false),
                       .show)
        let firstClient = DaemonClient()
        firstClient.connected = true
        firstClient.snapshot = first
        firstClient.usage = client.usage
        firstClient.context = context
        let firstWindow = DemoWindow(size: panelSize) {
            DemoWindowChrome(title: "Dark Army") {
                PanelView(client: firstClient, keys: KeyRouter(), focus: FocusRouter(),
                          board: BoardState())
            }
        }
        defer { firstWindow.close() }
        firstWindow.settle(0.8)
        let railWidth: CGFloat = 520
        try firstWindow.write(to: out.appendingPathComponent("rail-first-run.png"),
                              rect: NSRect(x: panelSize.width - railWidth, y: 0,
                                           width: railWidth, height: panelSize.height))

        // The README's own pictures, at three pixels a point.
        try DemoPictures.render(.init(client: calm, askingClient: client, firstRunClient: firstClient, out: out))
        try DemoPictures.card(client: calm, state: cardState, title: widget.title,
                              to: out.appendingPathComponent("mac-card.png"))
        DemoWindow.stopAccessibility()

        // Nothing reached the running app: no event stream, no write.
        let log = DemoShotsProtocol.seen
        try (log.joined(separator: "\n") + "\n")
            .write(to: out.appendingPathComponent("requests.txt"), atomically: true,
                   encoding: .utf8)
        XCTAssertFalse(log.contains { $0.contains("/api/events") }, "\(log)")
        XCTAssertFalse(log.contains { !$0.hasPrefix("GET ") }, "\(log)")
    }
}

/// The macOS title bar is outside a window's content view, so a capture of
/// the content has none. This draws one — the three lights and the title —
/// so the pictures read as a Mac window, not a floating panel.
struct DemoWindowChrome<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                Color(nsColor: Theme.nsBg)
                HStack(spacing: 8) {
                    Circle().fill(Color(red: 1.0, green: 0.37, blue: 0.34))
                    Circle().fill(Color(red: 1.0, green: 0.74, blue: 0.18))
                    Circle().fill(Color(red: 0.16, green: 0.78, blue: 0.25))
                }
                .frame(width: 52, height: 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.leading, 12)
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .padding(.horizontal, 80)
            }
            .frame(height: 28)
            content
        }
        // A real window has the desktop behind its glass; the off-screen one
        // has nothing, so the Signal canvas stands in for it.
        .background(Color(nsColor: Theme.nsBg))
        .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
    }
}

/// Answers every request from the fixture and writes down what was asked.
/// Anything the day does not hold is a 404 with `{}` — never a pass-through.
private final class DemoShotsProtocol: URLProtocol {
    private static let lock = NSLock()
    private static var requests: [String] = []
    private static var bodies: [String: Data] = [:]
    /// The day's chats by session: the whole journal to a first read, and
    /// nothing new to every read after it.
    private static var chats: [String: [String: Any]] = [:]

    static var seen: [String] { lock.lock(); defer { lock.unlock() }; return requests }

    static func serve(state: Any, root: [String: Any]) {
        lock.lock(); defer { lock.unlock() }
        requests = []
        var map: [String: Data] = [:]
        map["/api/state"] = try? JSONSerialization.data(withJSONObject: state)
        map["/api/usage"] = try? JSONSerialization.data(withJSONObject: root["usage"] ?? [:])
        let board = ((state as? [String: Any])?["board"] as? [String: Any]) ?? [:]
        let done = ((board["cards"] as? [[String: Any]]) ?? []).filter {
            ($0["column_name"] as? String) == "done" }
        map["/api/board?column=done"] = try? JSONSerialization.data(
            withJSONObject: ["available": true, "cards": done])
        map["/api/vitals-history"] = try? JSONSerialization.data(
            withJSONObject: root["vitals_history"] ?? [:])
        map["/api/test-machines"] = try? JSONSerialization.data(
            withJSONObject: root["test_machines_page"] ?? [:])
        map["/api/board-source"] = Data(#"{"source": "local"}"#.utf8)
        chats = (root["conversations"] as? [String: [String: Any]]) ?? [:]
        bodies = map
    }

    private static func chat(_ url: URL?) -> Data? {
        guard let url, url.path == "/api/conversation",
              let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems,
              let session = items.first(where: { $0.name == "session" })?.value,
              var page = chats[session] else { return nil }
        if (items.first { $0.name == "since" }?.value ?? "0") != "0" { page["turns"] = [Any]() }
        return try? JSONSerialization.data(withJSONObject: page)
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let url = request.url
        var key = url?.path ?? ""
        if let query = url?.query, !query.isEmpty { key += "?" + query }
        Self.lock.lock()
        Self.requests.append((request.httpMethod ?? "GET") + " " + key)
        let body = Self.bodies[key] ?? Self.chat(url)
        Self.lock.unlock()
        let status = body == nil ? 404 : 200
        let response = HTTPURLResponse(url: url ?? URL(string: "about:blank")!,
                                       statusCode: status, httpVersion: "HTTP/1.1",
                                       headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body ?? Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}
