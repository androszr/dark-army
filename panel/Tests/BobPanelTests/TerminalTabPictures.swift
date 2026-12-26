import AppKit
import SwiftUI
import XCTest
@testable import BobPanel

/// The terminal tabs drawn to pictures beside the signed-off drawings, only
/// when `DARK_ARMY_LOOK_OUT` names a folder (`DARK_ARMY_LOOK_DRAWINGS` names
/// the drawings'). Invented names from the drawings, a client that is never
/// started, a still text where the terminal stands.
@MainActor
final class TerminalTabPictures: XCTestCase {
    private let wide = NSSize(width: 1100, height: 320)
    private let floor = NSSize(width: 960, height: 600)

    private static let agents: [(id: String, name: String, card: String, project: String,
                                 bucket: String)] = [
        ("s1", "Ledger", "Closures", "trailhead-api", "waiting"),
        ("s2", "Cipher", "Widget", "pocket-weather", "waiting"),
        ("s3", "Vex", "Retry button", "magpie", "running"),
        ("s4", "Hex", "Machine box", "dark-army", "running"),
        ("s5", "Relay", "Code names", "dark-army", "sleeping"),
    ]

    private func entries(_ count: Int) -> [TerminalTabs.Entry] {
        (0..<count).map { n in
            let a = Self.agents[n % Self.agents.count]
            return TerminalTabs.Entry(
                sessionId: n < Self.agents.count ? a.id : "\(a.id)-\(n)",
                project: a.project, cardTitle: a.card, nickname: a.name,
                bucket: a.bucket, startedAt: Double(n))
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

    private var stillText: some View {
        Text("> Add a migration for seasonal trail closures\nRead(db/migrations/0040.sql)")
            .font(Theme.mono(11))
            .foregroundStyle(Theme.dim)
            .padding(16)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private func pane(count: Int, desk: TerminalTabDesk,
                      refusal: TerminalTabRefusal?) -> some View {
        let list = entries(count)
        return TerminalsPane(
            entries: list, project: .constant(nil), session: .constant("s1"),
            showGit: .constant(false), missionShown: .constant(false),
            tabDesk: desk, tabItem: { self.item($0) }, daemonRefusal: refusal,
            onNewTerminal: {}, gitRoots: [:], client: DaemonClient(), onClose: {},
            mission: { EmptyView() }) { _ in self.stillText }
    }

    /// The question's card under its tab: a pop-up is a window of its own.
    private func asking(_ ask: TerminalCloseRule.Ask, tab: Int,
                        desk: TerminalTabDesk) -> some View {
        let words: TerminalCloseRule.Words
        switch ask {
        case .close(let it), .stop(let it): words = it
        case .refuse: words = TerminalCloseRule.Words(title: "", detail: "", verb: "")
        }
        return ZStack(alignment: .topLeading) {
            pane(count: 5, desk: desk, refusal: nil)
            LookAskCard(ask: LookAsk(id: "a", title: words.title, detail: words.detail,
                                     act: words.verb, keep: TerminalCloseRule.keep,
                                     perform: {}), close: {})
                .background(RoundedRectangle(cornerRadius: 12).fill(Look.bar))
                .offset(x: 12 + CGFloat(tab) * 199, y: 72)
        }
    }

    private func lead(chief: Bool) -> some View {
        let client = DaemonClient()
        var mission = client.snapshot.mission
        mission.available = true
        mission.mainName = "Lead \u{00B7} dark-army"
        var magpie = MissionTab(id: "magpie", alive: false)
        magpie.name = "Lead \u{00B7} magpie"
        var releases = MissionTab(id: "releases", alive: false)
        releases.name = "Releases"
        releases.localModel = "qwen"
        var boss = MissionTab(id: "chief", alive: false, chief: true)
        boss.name = "Chief Agent"
        mission.tabs = [magpie, releases, boss]
        client.snapshot.mission = mission
        MissionTabChoice.shared.selected = chief ? "chief" : ""
        return MissionTerminalColumn(client: client)
    }

    func testDrawTheTabs() throws {
        guard let folder = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_OUT"],
              !folder.isEmpty else {
            throw XCTSkip("DARK_ARMY_LOOK_OUT names no folder")
        }
        _ = NSApplication.shared
        let chosen = MissionTabChoice.shared.selected
        defer { MissionTabChoice.shared.selected = chosen }
        let out = URL(fileURLWithPath: folder)
        try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
        let drawings = ProcessInfo.processInfo.environment["DARK_ARMY_LOOK_DRAWINGS"] ?? ""
        var page = "<!doctype html><meta charset=\"utf-8\"><title>Terminal tabs</title>"
            + "<style>body{font:13px sans-serif;background:#222;color:#eee}"
            + "img{max-width:48%;vertical-align:top}</style>"

        func shot(_ name: String, _ drawing: String, size: NSSize, light: Bool, solid: Bool,
                  _ view: () -> AnyView) throws {
            var look = LookOptions()
            look.solidBars = solid
            let window = DemoWindow(size: size, appearance: light ? .aqua : .darkAqua) {
                view().environment(\.lookOptions, look)
            }
            window.settle(0.6)
            let file = "\(name)--\(light ? "light" : "dark")-\(solid ? "solid" : "glass").png"
            try window.write(to: out.appendingPathComponent(file))
            window.close()
            var beside = ""
            if !drawings.isEmpty {
                let sheet = "\(drawing)\(light ? "--light" : "").webp"
                let path = URL(fileURLWithPath: drawings).appendingPathComponent(sheet)
                XCTAssertTrue(FileManager.default.fileExists(atPath: path.path), sheet)
                beside = "<img src=\"\(path.absoluteString)\">"
            }
            page += "<figure><figcaption>\(file) / \(drawing)</figcaption>"
                + "<img src=\"\(file)\"> \(beside)</figure>"
        }

        for solid in [false, true] {
            try shot("tabs", "agents-terminals-view", size: wide, light: false, solid: solid) {
                AnyView(pane(count: 5, desk: TerminalTabDesk(), refusal: nil))
            }
            try shot("tabs-floor", "agents-terminals-view--narrow", size: floor,
                     light: false, solid: solid) {
                AnyView(pane(count: 5, desk: TerminalTabDesk(), refusal: nil))
            }
            try shot("lead-tabs", "agents-lead-tabs", size: wide, light: false, solid: solid) {
                AnyView(lead(chief: false))
            }
            try shot("lead-tabs-floor", "agents-lead-tabs--narrow", size: floor,
                     light: false, solid: solid) {
                AnyView(lead(chief: false))
            }
            try shot("chief-tab", "agents-lead-tabs", size: wide, light: false, solid: solid) {
                AnyView(lead(chief: true))
            }
            for light in [false, true] {
                try shot("tabs-many", "agents-terminals-view--narrow", size: floor,
                         light: light, solid: solid) {
                    AnyView(pane(count: 9, desk: TerminalTabDesk(), refusal: nil))
                }
                try shot("tab-rename", "agents-lead-tabs--states", size: wide,
                         light: light, solid: solid) {
                    let desk = TerminalTabDesk()
                    desk.renaming = "s2"
                    return AnyView(pane(count: 5, desk: desk, refusal: nil))
                }
                try shot("tab-refused", "agents-lead-tabs--states", size: wide,
                         light: light, solid: solid) {
                    AnyView(pane(count: 5, desk: TerminalTabDesk(), refusal: TerminalTabRefusal(
                        id: "s3", words: "Vex: the terminal did not answer.", retry: true)))
                }
                var closable = Agent.stub(sessionId: "s3")
                closable.canClose = true
                try shot("close-ask", "agents-armed-verbs", size: wide,
                         light: light, solid: solid) {
                    AnyView(asking(TerminalCloseRule.ask(agent: closable, card: nil,
                                                         permissionOpen: false, name: "Vex"),
                                   tab: 2, desk: TerminalTabDesk()))
                }
                var working = Agent.stub(sessionId: "s3")
                working.canStop = true
                try shot("stop-ask", "agents-armed-verbs", size: wide,
                         light: light, solid: solid) {
                    AnyView(asking(TerminalCloseRule.ask(agent: working, card: nil,
                                                         permissionOpen: false, name: "Vex"),
                                   tab: 2, desk: TerminalTabDesk()))
                }
            }
        }
        try page.write(to: out.appendingPathComponent("index.html"), atomically: true,
                       encoding: .utf8)
        let written = try FileManager.default.contentsOfDirectory(atPath: out.path)
            .filter { $0.hasSuffix(".png") }
        XCTAssertEqual(written.count, 30)
    }
}
