import AppKit
import SwiftUI

/// The project rail down the window's left edge: one tile per project on the
/// board's list, an **ALL** tile on top and **+** at the foot (1 Dec 2026).
/// It is the window's project selection — the board shows what it selects,
/// and Fleet's project tab follows a single choice (`PanelView`).
///
/// The rail exists because the prompt's scope stopped being legible once
/// several projects ran in parallel: `{dark-army,model-trains,+2}` hid the
/// projects added on purpose, showed no state, and ⌘1…⌘9 followed a list
/// that re-sorted by activity. So, three rules:
///
/// - **Order is the board's own list order and never activity.** A tile's
///   place, and so its ⌘ number, changes only when the list does — the
///   person's muscle memory is the point.
/// - **State rides on the tile** as the shared state mark (`StateMarkView`):
///   `!` beside the count of sessions waiting on a person, `▸` while any
///   session works.
/// - **Two verbs, two gestures**: a click shows that project alone (a click
///   on the one already shown alone goes back to all); ⇧- or ⌘-click adds it
///   to, or takes it from, what is shown.
///
/// **+** opens the existing picker (`ProjectPickerView`): search, Hidden,
/// the folders not yet enrolled, Add a project.
enum ProjectRailRules {
    struct Tile: Equatable, Identifiable {
        var name: String
        var root: String
        var monogram: String
        var working = 0
        var needsYou = 0
        var selected = false
        /// 1…9 for the first nine tiles, nil after.
        var number: Int?
        var id: String { name }
    }

    /// One tile per named project on the list, first occurrence wins, in the
    /// list's own order. `waiting` and `working` are one entry per session,
    /// named by its project.
    static func tiles(onBoard: [BoardProject], waiting: [String],
                      working: [String], selected: Set<String>) -> [Tile] {
        func count(_ list: [String], _ name: String) -> Int {
            list.reduce(0) { $0 + ($1 == name ? 1 : 0) }
        }
        var seen = Set<String>()
        var out: [Tile] = []
        for project in onBoard where !project.name.isEmpty && !seen.contains(project.name) {
            seen.insert(project.name)
            out.append(Tile(name: project.name, root: project.root,
                            monogram: monogram(project.name),
                            working: count(working, project.name),
                            needsYou: count(waiting, project.name),
                            selected: selected.contains(project.name),
                            number: out.count < 9 ? out.count + 1 : nil))
        }
        return out
    }

    /// One bucket's sessions split between the project tiles and the
    /// **Lead Agents** tile (7 Dec 2026). Lead Agents lives in Dark
    /// Army's own checkout, so its row names that project; counted there,
    /// its question lit the project's red badge while the work waiting was
    /// Lead Agents'. Matched by `CommRules.isMissionRow`, the rule the
    /// Fleet lists already use to keep it out of the project.
    ///
    /// The **Support Agents** tab's session (2026-12-20) counts on its own
    /// tile above, never on Lead Agents'.
    static func split(_ rows: [Agent], mission: MissionSection)
        -> (projects: [String], mission: Int, support: Int, chief: Int,
            delivery: Int, scout: Int) {
        let tabIds = mission.tabs.map(\.sessionId)
        let supportIds = Set(mission.tabs.filter(\.support).map(\.sessionId)
            .filter { !$0.isEmpty })
        let chiefIds = Set(mission.tabs.filter(\.chief).map(\.sessionId)
            .filter { !$0.isEmpty })
        let scoutIds = Set(mission.tabs.filter(\.scout).map(\.sessionId)
            .filter { !$0.isEmpty })
        let deliveryIds = Set(mission.tabs.filter(\.delivery).map(\.sessionId)
            .filter { !$0.isEmpty })
        var projects: [String] = []
        var deliveryCount = 0
        var missionCount = 0
        var scoutCount = 0
        var supportCount = 0
        var chiefCount = 0
        for row in rows {
            if chiefIds.contains(row.sessionId) {
                chiefCount += 1
            } else if deliveryIds.contains(row.sessionId) {
                deliveryCount += 1
            } else if supportIds.contains(row.sessionId) {
                supportCount += 1
            } else if scoutIds.contains(row.sessionId) {
                scoutCount += 1
            } else if CommRules.isMissionRow(sessionId: row.sessionId, originBy: row.originBy,
                                      missionSessionId: mission.sessionId,
                                      tabSessionIds: tabIds) {
                missionCount += 1
            } else {
                projects.append(row.project)
            }
        }
        return (projects, missionCount, supportCount, chiefCount, deliveryCount, scoutCount)
    }

    /// The live **Chief Agent** tab, if one is open.
    static func chiefTab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.chief && $0.alive }
    }

    /// Whether the chosen tab is the Chief Agent's.
    static func isChief(_ selected: String, mission: MissionSection) -> Bool {
        let id = MissionTabRules.selection(selected, tabs: mission.tabs)
        return !id.isEmpty && mission.tabs.contains { $0.id == id && $0.chief }
    }

    /// Whether the Chief Agent is the conversation on show.
    static func chiefShown(missionShown: Bool, selected: String,
                           mission: MissionSection) -> Bool {
        missionShown && isChief(selected, mission: mission)
    }

    /// The live **Delivery Agent** tab, if one is open.
    static func deliveryTab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.delivery && $0.alive }
    }

    /// Whether the chosen tab is the Delivery Agent's.
    static func isDelivery(_ selected: String, mission: MissionSection) -> Bool {
        let id = MissionTabRules.selection(selected, tabs: mission.tabs)
        return !id.isEmpty && mission.tabs.contains { $0.id == id && $0.delivery }
    }

    /// The live **Scout Agent** tab, if one is open.
    static func scoutTab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.scout && $0.alive }
    }

    /// Whether the chosen tab is the Scout Agent's.
    static func isScout(_ selected: String, mission: MissionSection) -> Bool {
        let id = MissionTabRules.selection(selected, tabs: mission.tabs)
        return !id.isEmpty && mission.tabs.contains { $0.id == id && $0.scout }
    }

    /// The live **Support Agents** tab, if one is open.
    static func supportTab(in mission: MissionSection) -> MissionTab? {
        mission.tabs.first { $0.support && $0.alive }
    }

    /// Whether Support Agents is the conversation on show: Lead
    /// Agents' terminals fill the window and the chosen tab is a support
    /// one.
    static func supportShown(missionShown: Bool, selected: String,
                             mission: MissionSection) -> Bool {
        missionShown && isSupport(selected, mission: mission)
    }

    /// Whether the chosen tab is one of Support Agents'.
    static func isSupport(_ selected: String, mission: MissionSection) -> Bool {
        let id = MissionTabRules.selection(selected, tabs: mission.tabs)
        return !id.isEmpty && mission.tabs.contains { $0.id == id && $0.support }
    }

    /// The tabs Comm's strip draws: Support Agents' own while one of
    /// them is chosen, else main and Lead Agents' extras — the two
    /// never share a strip, as they never share a tab budget.
    static func stripIds(selected: String, mission: MissionSection) -> [String] {
        if isChief(selected, mission: mission) {
            return mission.tabs.filter(\.chief).map(\.id)
        }
        if isDelivery(selected, mission: mission) {
            return mission.tabs.filter(\.delivery).map(\.id)
        }
        if isSupport(selected, mission: mission) {
            return mission.tabs.filter(\.support).map(\.id)
        }
        if isScout(selected, mission: mission) {
            return mission.tabs.filter(\.scout).map(\.id)
        }
        return [""] + mission.tabs
            .filter { !$0.support && !$0.chief && !$0.delivery && !$0.scout }.map(\.id)
    }

    /// Support Agents' own budget, the daemon's `MAX_SUPPORT_TABS`.
    static let maxSupportTabs = 2

    /// Two capitals: the first letters of the first two words (split on
    /// `-`, `_`, `.` and spaces), or the first two letters of a one-word
    /// name. `dark-army` → `DA`, `fit-app` → `FA`, `jar` → `JA`.
    static func monogram(_ name: String) -> String {
        let words = name.split(whereSeparator: { "-_. ".contains($0) })
            .map(String.init).filter { !$0.isEmpty }
        let letters: String
        if words.count >= 2 {
            letters = String(words[0].prefix(1)) + String(words[1].prefix(1))
        } else {
            letters = String((words.first ?? name).prefix(2))
        }
        return letters.uppercased()
    }

    /// Open the **+** tile's picker from elsewhere — the ⌘K palette's
    /// *More projects…*, the same list ⌘P opens.
    static let openPicker = Foundation.Notification.Name("bob.panelOpenProjectPicker")
    static func requestPicker() {
        NotificationCenter.default.post(name: openPicker, object: nil)
    }

    enum Press: Equatable { case solo, toggle }

    /// What a press on a tile does to the selection. `solo` on the project
    /// already shown alone clears the selection (back to all); `toggle` adds
    /// or removes it, and removing the last one is all again.
    static func selection(after press: Press, on name: String,
                          current: Set<String>) -> Set<String> {
        switch press {
        case .solo:
            return current == [name] ? [] : [name]
        case .toggle:
            var next = current
            if next.contains(name) { next.remove(name) } else { next.insert(name) }
            return next
        }
    }

    /// Whether the ALL tile is lit: nothing narrows the board, or every
    /// project on the list is selected.
    static func allLit(selected: Set<String>, names: [String]) -> Bool {
        projectFilterShowsAll(selected: selected, allNames: names)
    }

    /// The Fleet tab a rail selection turns to: the one project chosen, when
    /// Fleet has a tab for it; nil for several, for all, or for a project
    /// with nothing on Fleet.
    static func fleetTab(for selected: Set<String>, in tabs: [ProjectTab]) -> ProjectTab? {
        guard selected.count == 1, let name = selected.first else { return nil }
        let tab = ProjectTab.project(name)
        return tabs.contains(tab) ? tab : nil
    }

    /// What the other views turn to when the rail's selection changes
    /// (1 Dec 2026): the rail is the window's project, not the board's
    /// alone. A nil field leaves that view where it is.
    struct Follow: Equatable {
        /// The Terminals view's project tab.
        var terminalsProject: String?
        /// The Reports tab's project row; "" is ALL.
        var reportsProject: String?
        /// History's project; "" is All.
        var historyRoot: String?
    }

    /// One project chosen turns every view that has it to it; ALL turns the
    /// views that have an "all" back to it; several leave Terminals be and turn
    /// History to all — neither shows a set. A view never turns to a project it
    /// cannot show: Terminals needs a hosted session there.
    static func follow(selected: Set<String>, projects: [BoardProject],
                       terminalProjects: [String]) -> Follow {
        if selected.isEmpty {
            return Follow(reportsProject: "", historyRoot: "")
        }
        // History answers for one project or for all of them.
        guard selected.count == 1, let name = selected.first else { return Follow(historyRoot: "") }
        let root = projects.first { $0.name == name }?.root ?? ""
        return Follow(
            terminalsProject: terminalProjects.contains(name) ? name : nil,
            reportsProject: name,
            historyRoot: root.isEmpty ? nil : root)
    }

    /// The terminals the Terminals view lists under a rail choice (1 Dec
    /// 2026): only the chosen projects' terminals, every one under ALL.
    /// Lead Agents is never among them — it has its own tile at the
    /// rail's foot.
    static func terminalsInScope(_ entries: [TerminalTabs.Entry],
                                 selected: Set<String>) -> [TerminalTabs.Entry] {
        selected.isEmpty ? entries : entries.filter { selected.contains($0.project) }
    }

    /// The git switch's folders under a rail choice, the same way.
    static func gitRootsInScope(_ roots: [String: String],
                                selected: Set<String>) -> [String: String] {
        selected.isEmpty ? roots : roots.filter { selected.contains($0.key) }
    }

    /// A tile's hover words (Q4): the project's whole name — the caption
    /// under the square is cut to the rail's width — and its key while it
    /// has one, `dark-army — ⌘1`.
    static func tooltip(_ tile: Tile) -> String {
        tile.number.map { "\(tile.name) — ⌘\($0)" } ?? tile.name
    }

    /// The rail's captions, never below the `micro` role (Q4).
    static let captionSize: CGFloat = Theme.Text.micro.size

    /// What VoiceOver says for a tile.
    static func spoken(_ tile: Tile) -> String {
        var parts = [tile.name]
        if tile.needsYou > 0 {
            parts.append("\(tile.needsYou) need\(tile.needsYou == 1 ? "s" : "") you")
        }
        if tile.working > 0 { parts.append("\(tile.working) working") }
        if tile.selected { parts.append("shown") }
        return parts.joined(separator: ", ")
    }
}

private extension View {
    /// Every press on the rail: plain, with the pointing hand.
    func railPress() -> some View {
        buttonStyle(.plain).clickable()
    }
}
