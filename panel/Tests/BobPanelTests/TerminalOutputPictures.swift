import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The terminals' output drawn to pictures beside the signed-off drawings,
/// only when `DARK_ARMY_LOOK_OUT` names a folder (`DARK_ARMY_LOOK_DRAWINGS`
/// names the drawings'): 16 states, dark and light, glass and solid. Invented
/// names, a client that is never started, fixed words fed to the real
/// terminal view with no connection.
@MainActor
final class TerminalOutputPictures: XCTestCase {
    private static let shots: [(name: String, drawing: String, size: NSSize)] = [
        ("view", "agents-terminals-view", NSSize(width: 1100, height: 688)),
        ("ask-bar", "agents-terminals-view", NSSize(width: 1100, height: 688)),
        ("view-floor", "agents-terminals-view--narrow", NSSize(width: 960, height: 600)),
        ("ask-bar-floor", "agents-terminals-view--narrow", NSSize(width: 960, height: 600)),
        ("view-git", "board-git-pane", NSSize(width: 1100, height: 560)),
        ("view-git-narrow", "board-git-pane--narrow", NSSize(width: 600, height: 560)),
        ("view-git-clean", "board-git-pane--states", NSSize(width: 960, height: 420)),
        ("view-git-failed", "board-git-pane--states", NSSize(width: 960, height: 420)),
        ("ask-folded", "agents-terminal-tab", NSSize(width: 1100, height: 688)),
        ("own-window", "agents-terminal-tab", NSSize(width: 840, height: 540)),
        ("typing", "agents-terminal-tab--states", NSSize(width: 480, height: 320)),
        ("reconnecting", "agents-terminal-tab--states", NSSize(width: 480, height: 320)),
        ("ended", "agents-terminal-tab--states", NSSize(width: 480, height: 320)),
        ("empty", "agents-terminals-empty", NSSize(width: 960, height: 600)),
        ("folder", "agents-terminals-empty--folder", NSSize(width: 960, height: 600)),
        ("new-terminal", "agents-new-terminal", NSSize(width: 400, height: 360)),
    ]
    private static let agents = [
        ("s1", "Ledger", "Closures", "trailhead-api", "waiting"),
        ("s2", "Cipher", "Widget", "pocket-weather", "waiting"),
        ("s3", "Vex", "Retry button", "magpie", "running"),
        ("s4", "Hex", "Machine box", "dark-army", "running"),
        ("s5", "Relay", "Code names", "dark-army", "sleeping"),
    ]
    private static let output = """
        > Add a migration for seasonal trail closures and check it on staging

        \u{1b}[32m●\u{1b}[0m Read(db/migrations/0040_trail_status.sql)
          Read 38 lines
        \u{1b}[32m●\u{1b}[0m Write(db/migrations/0041_trail_closures.sql)
          Wrote 52 lines
        \u{1b}[32m●\u{1b}[0m Bash(npm test -- closures)
          PASS src/trails/closures.test.ts (11 tests)
        """

    private var entries: [TerminalTabs.Entry] {
        Self.agents.enumerated().map { n, a in
            TerminalTabs.Entry(sessionId: a.0, project: a.3, cardTitle: a.2, nickname: a.1,
                               bucket: a.4, startedAt: Double(n))
        }
    }

    private func item(_ entry: TerminalTabs.Entry) -> TerminalTabItem {
        TerminalTabItem(
            id: entry.sessionId, slug: Cast.character(forNickname: entry.nickname),
            face: entry.state == .waiting ? .needsYou
                : entry.state == .working ? .working : .quiet,
            mark: entry.mark, monogram: ProjectRailRules.monogram(entry.project),
            label: TerminalTabWords.label(custom: "", nickname: entry.nickname,
                                          title: entry.title),
            who: entry.nickname, spoken: TerminalTabs.spoken(entry, selected: false),
            menu: TerminalTabMenu.items(hasCard: true, renamed: false))
    }

    private func client(heard: Bool = true) -> DaemonClient {
        let client = DaemonClient()
        var agent = Agent.stub(sessionId: "s1")
        agent.nickname = "Ledger"
        agent.ownTerminal = true
        agent.canType = true
        var asked = AgentQuestion()
        asked.id = "q1"
        asked.text = "Two trails share one closure. Which name stays?"
        asked.options = ["Keep the old name", "Take the new one"]
        agent.questions = [asked]
        var snap = Snapshot()
        snap.generatedAt = heard ? 1 : 0
        snap.agents.waiting = [agent]
        client.apply(snap, normalized: "one", via: "test")
        return client
    }

    private func frame(_ client: DaemonClient, asks: Bool, name: String = "Ledger",
                       project: String = "trailhead-api", card: String = "Seasonal trail closures",
                       link: TerminalFrameFacts.Link = .live, caret: Bool = false,
                       uses: Int = 0) -> some View {
        TerminalFrameView(
            facts: TerminalFrameFacts(name: name, project: project, card: card, link: link),
            caret: caret, uses: uses,
            ask: asks ? AskModel.ask(session: "s1", in: client.snapshot) : nil,
            onClose: {}, onReport: {}) {
                StillTerminal(text: Self.output, typing: caret)
                    .environment(\.colorScheme, .dark)
        }
    }

    private func pane(_ client: DaemonClient, entries: [TerminalTabs.Entry], git: Bool = false,
                      scope: Set<String> = [], roots: [String: String] = [:],
                      asks: Bool = false) -> some View {
        TerminalsPane(
            entries: entries, session: .constant("s1"), showGit: .constant(git),
            missionShown: false, scope: scope, tabDesk: TerminalTabDesk(),
            tabItem: { self.item($0) }, onNewTerminal: {}, arrival: .constant(nil),
            gitRoots: roots, client: client,
            mission: { EmptyView() }) { _ in self.frame(client, asks: asks) }
    }

    private final class Uses: ObservableObject { @Published var count = 0 }
    private struct Folding<Content: View>: View {
        @ObservedObject var uses: Uses
        let content: (Int) -> Content
        var body: some View { content(uses.count) }
    }

    private func view(_ name: String, uses: Uses) -> AnyView {
        let client = client()
        switch name {
        case "view", "view-floor": return AnyView(pane(client, entries: entries))
        case "ask-bar", "ask-bar-floor":
            return AnyView(pane(client, entries: entries, asks: true))
        case "view-git", "view-git-narrow":
            return AnyView(ProjectGitPane(client: client, root: "/d", project: "dark-army",
                                          still: Self.git, stillDiff: Self.gitDiff))
        case "view-git-clean", "view-git-failed":
            var page = ProjectGitPage()
            page.available = name == "view-git-clean"
            page.branch = "main"
            page.commits = Self.git?.commits ?? []
            page.reason = "Dark Army did not answer."
            return AnyView(ProjectGitPane(client: client, root: "/d", project: "dark-army",
                                          still: page))
        case "ask-folded":
            return AnyView(Folding(uses: uses) { self.frame(client, asks: true, uses: $0) })
        case "own-window": return AnyView(frame(client, asks: true))
        case "typing":
            return AnyView(frame(client, asks: false, name: "Vex", project: "magpie", card: "",
                                 caret: true))
        case "reconnecting":
            return AnyView(frame(client, asks: false, name: "Hex", project: "dark-army",
                                 card: "", link: .reconnecting))
        case "ended":
            return AnyView(frame(client, asks: false, name: "Relay", project: "dark-army",
                                 card: "", link: .ended))
        case "folder":
            return AnyView(pane(client, entries: [], scope: ["trailhead-api"]))
        case "new-terminal":
            return AnyView(AdhocTerminalSheet(
                projects: [EnrolledProject(root: "/m", label: "magpie")],
                tools: ["claude", "codex"], installed: ["claude": true, "codex": true],
                root: .constant("/m"), tool: .constant("claude"),
                localModel: .constant(""), refusal: "", working: false, start: {}))
        default: return AnyView(pane(client, entries: []))
        }
    }

    private static let git = try? JSONDecoder().decode(ProjectGitPage.self, from: Data("""
        {"available": true, "branch": "main", "files_total": 3, "files": [
         {"index": 0, "x": "M", "path": "panel/Sources/BobPanel/TerminalsPane.swift",
          "word": "changed", "added": 42, "removed": 18},
         {"index": 1, "x": "M", "path": "host/dark_army_daemon/terminals.py",
          "word": "changed", "added": 6, "removed": 2},
         {"index": 2, "x": "A", "path": "panel/Tests/TerminalTabsTests.swift",
          "word": "added", "added": 88, "removed": 0}],
         "upstream": "origin/main", "ahead": 1, "commits": [
         {"sha": "1a2b3c4", "subject": "Terminals: one line over the output", "at": 1,
          "pushed": false},
         {"sha": "5d6e7f8", "subject": "The tabs keep one width", "at": 1, "pushed": true}]}
        """.utf8))
    private static let gitDiff = try? JSONDecoder().decode(
        ProjectGitDiff.self, from: Data("""
        {"available": true, "index": 0, "truncated": true,
         "path": "panel/Sources/BobPanel/TerminalsPane.swift",
         "text": "@@ -12,4 +12,5 @@ struct TerminalsPane\\n     var body: some View {\\n-        tabs\\n+        tabs.frame(height: 36)\\n+        line\\n         output\\n     }"}
        """.utf8))

    func testDrawTheOutput() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var rows: [String] = []
        for shot in Self.shots {
            for light in [false, true] {
                for solid in [false, true] {
                    var look = LookOptions()
                    look.solidBars = solid
                    let uses = Uses()
                    let window = DemoWindow(size: shot.size,
                                            appearance: light ? .aqua : .darkAqua) {
                        view(shot.name, uses: uses).environment(\.lookOptions, look)
                    }
                    window.settle(0.5)
                    if shot.name == "ask-folded" {
                        uses.count += 1
                        window.settle(0.4)
                    }
                    let file = "\(shot.name)--\(light ? "light" : "dark")-"
                        + "\(solid ? "solid" : "glass").png"
                    try window.write(to: out.appendingPathComponent(file))
                    window.close()
                    let drawing = shot.drawing + (light ? "--light" : "") + ".webp"
                    rows.append("<h2>\(file) / \(drawing)</h2><img src=\"\(file)\">"
                                + "<img src=\"\(drawings)/\(drawing)\">")
                }
            }
        }
        XCTAssertEqual(rows.count, 64)
        try ("<!doctype html><meta charset=\"utf-8\"><title>Terminal output</title>"
             + "<style>img{max-width:48%;vertical-align:top}</style>" + rows.joined(separator: "\n"))
            .write(to: out.appendingPathComponent("index.html"), atomically: true, encoding: .utf8)
    }
}
