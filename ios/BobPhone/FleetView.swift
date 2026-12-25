import SwiftUI

/// The resolution step between the project a person picked and the projects
/// actually on screen — the phone's answer to the Mac's `fallbackTab`.
///
/// Pure, and kept in this file on purpose: `ios/BobPhone.xcodeproj` has no
/// `PBXFileSystemSynchronizedRootGroup`, so a new `.swift` file would parse
/// under the floor test and never reach the app target.
enum FleetProjects {
    /// Today's `projects` body, lifted: unique, non-empty, sorted.
    static func names(_ projects: [String]) -> [String] {
        Array(Set(projects.filter { !$0.isEmpty })).sorted()
    }

    /// The project to actually show. `""` is `ALL` and always valid; a name
    /// still listed is kept; anything else falls back to `ALL`, so the lists
    /// come back and the highlighted chip always matches what is drawn.
    ///
    /// `heard` is the offline keep, and it is **not** `names.isEmpty`: an
    /// empty `names` is also a real published state — every row carrying an
    /// empty `project`, which the daemon keeps and the Mac draws under
    /// `Other` — and a stale choice must still be forgotten there. What the
    /// keep actually asks is whether the phone has heard anything at all
    /// (`!allRows.isEmpty`); offline, a home/away transport switch and the
    /// first launch before the first snapshot all answer no, and none of them
    /// may erase a choice somebody made.
    static func resolve(selected: String, in names: [String], heard: Bool) -> String {
        if selected.isEmpty { return selected }
        if !heard { return selected }
        return names.contains(selected) ? selected : ""
    }
}

/// What every chip on the shared strip says about its project, ported from
/// the Mac's project rail (1 Dec 2026): the **`!` mark beside the count** of
/// sessions waiting on a person and the **`▸` mark** while a session works — on Fleet,
/// Board and Worktrees alike, so the strip reads the same on every tab —
/// and the rail's second press, which on the phone opens the project's own
/// screen (`ProjectScreen`); ALL is its own pinned chip.
///
/// Pure, and kept in this file for `FleetProjects`' reason. Lead
/// Agents' sessions are nobody's project work (`CommRules.isMissionRow`),
/// so they never count.
enum ProjectChipFacts {
    struct Live: Equatable {
        /// Waiting sessions per project, one entry per session.
        var waiting: [String: Int] = [:]
        /// Projects with at least one session at work.
        var working: Set<String> = []
    }

    /// The live facts from the snapshot's buckets, Lead Agents' rows
    /// dropped, rows with no project dropped.
    static func live(_ agents: Agents, mission: String, tabs: [String]) -> Live {
        func keep(_ agent: Agent) -> Bool {
            !agent.project.isEmpty
                && !CommRules.isMissionRow(sessionId: agent.sessionId,
                                           originBy: agent.originBy,
                                           missionSessionId: mission,
                                           tabSessionIds: tabs)
        }
        var out = Live()
        for agent in agents.waiting where keep(agent) {
            out.waiting[agent.project, default: 0] += 1
        }
        for agent in agents.running where keep(agent) {
            out.working.insert(agent.project)
        }
        return out
    }

    /// What a press on a chip means.
    enum Press: Equatable {
        /// Make this the one choice on every tab (`""` is ALL).
        case choose(String)
        /// The chosen project pressed again: open its screen.
        case open(String)
    }

    /// A press on a chip: ALL always chooses; a name that is already the one
    /// shown opens its screen (the Mac rail's second press, which there goes
    /// back to all); any other name is chosen.
    static func press(_ name: String, active: String) -> Press {
        if name.isEmpty { return .choose("") }
        return name == active ? .open(name) : .choose(name)
    }

    /// "dark-army, 3 agents, 2 need you, working" — the chip's own facts.
    static func spoken(title: String, count: Int, noun: (one: String, many: String),
                       waiting: Int, working: Bool) -> String {
        var parts = [title, count == 1 ? "1 \(noun.one)" : "\(count) \(noun.many)"]
        if waiting > 0 { parts.append("\(waiting) need\(waiting == 1 ? "s" : "") you") }
        if working { parts.append("working") }
        return parts.joined(separator: ", ")
    }
}

extension Snapshot {
    /// The strip's live facts for this snapshot (`ProjectChipFacts.live`).
    var projectChipFacts: ProjectChipFacts.Live {
        ProjectChipFacts.live(agents, mission: mission.sessionId,
                              tabs: mission.tabs.map(\.sessionId))
    }
}

/// The host Mac's CPU, GPU, memory and internet in words — the one rule the
/// Fleet line and its spoken label share. Pure, in this file for
/// `MacPower`'s reason. `nil` draws nothing: an older Mac (`available`
/// false). An unmeasured figure is left out, never said as zero.
enum MacVitals {
    static func line(available: Bool, cpuPct: Int?, gpuPct: Int? = nil, ramPct: Int?,
                     pingMs: Int?, online: Bool) -> String? {
        guard available else { return nil }
        var parts: [String] = []
        if let cpuPct { parts.append("cpu \(cpuPct)%") }
        if let gpuPct { parts.append("gpu \(gpuPct)%") }
        if let ramPct { parts.append("ram \(ramPct)%") }
        if online, let pingMs {
            parts.append("net \(pingMs) ms")
        } else {
            parts.append("net offline")
        }
        return "mac " + parts.joined(separator: " · ")
    }
}

/// The host Mac's battery in words — the one rule the Fleet line and its
/// spoken label share.
///
/// Pure, and kept in this file for `FleetProjects`' reason: a new `.swift`
/// file would never reach the app target. `nil` means draw nothing: an
/// older Mac (`available` false), a desktop (`present` false) or a battery
/// line with no percent.
enum MacPower {
    static func line(available: Bool, present: Bool, percent: Int?,
                     source: String, charge: String) -> String? {
        guard available, present, let percent else { return nil }
        let head = "mac battery \(percent)%"
        guard let word = word(source: source, charge: charge) else { return head }
        return "\(head) · \(word)"
    }

    /// The `charge` word first; where the Mac named none, the source.
    static func word(source: String, charge: String) -> String? {
        switch charge {
        case "charging": return "charging"
        case "discharging": return "on battery"
        case "charged": return "charged"
        case "not_charging": return "on power, not charging"
        case "finishing": return "finishing charge"
        default: break
        }
        switch source {
        case "ac": return "on power"
        case "battery": return "on battery"
        default: return nil
        }
    }
}

/// Fleet, drawn as the Mac's process table.
///
/// One merged table rather than three hardcoded sections. Order is `started_at`
/// descending, undated rows last, session id breaking ties — the panel's
/// `byStart` rule, and the reason "a waiter is never moved to the top" is
/// structural here rather than promised: status is not a term in the sort, so a
/// row that starts waiting goes red in its own slot and stays there.
struct FleetView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    /// The page's headline where this list is a tab's root.
    var headline: String? = nil
    /// Opens the leads' chat; `nil` where this list is not the way in.
    var openLeads: (() -> Void)? = nil
    private var snapshot: Snapshot { client.snapshot }
    /// The `>` line's words (`ListSearch`): a filter over the rows already
    /// held, no request.
    @State private var query = ""

    struct Row: Identifiable {
        let agent: Agent
        let category: Category
        var id: String { "\(category.rawValue)/\(agent.sessionId)" }
    }

    var body: some View {
        // The rows and every fold of them, once per body.
        let fold = makeFold()
        List {
            if let headline {
                Text(headline)
                    .lookFont(.headline)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                    .listRowInsets(EdgeInsets(top: 0, leading: Look.Size.edge,
                                              bottom: 6, trailing: Look.Size.edge))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if let openLeads {
                LookRow(symbol: "person.2.wave.2", title: "Lead Agents",
                        detail: "Talk to your leads", opens: openLeads)
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            if client.refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            // The host Mac's battery: a label, never a control. Absent on
            // a desktop and on an older Mac.
            if let line = MacPower.line(available: snapshot.power.available,
                                        present: snapshot.power.present,
                                        percent: snapshot.power.percent,
                                        source: snapshot.power.source,
                                        charge: snapshot.power.charge) {
                CommentLine(text: line)
                    .accessibilityLabel(line)
                    .id("power")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            // CPU, GPU, memory and the internet round trip: a label too.
            if let line = MacVitals.line(available: snapshot.vitals.available,
                                         cpuPct: snapshot.vitals.cpuPct,
                                         gpuPct: snapshot.vitals.gpuPct,
                                         ramPct: snapshot.vitals.ramPct,
                                         pingMs: snapshot.vitals.pingMs,
                                         online: snapshot.vitals.online) {
                CommentLine(text: line)
                    .accessibilityLabel(line)
                    .id("vitals")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            // The historical episode list lives beside the fleet, not above
            // the decisions: Needs you is what blocks you now, and a button
            // over that list was one more thing between you and it.
            DecryptButton(action: { sheets.show(.catchUp()) }) { Text("Catch up across projects") }
            .buttonStyle(.plain)
            // `ALL` must always be pressable while anything else is selected,
            // or a stale choice with no projects listed would leave no route
            // back to every agent.
            if !projects.isEmpty || !activeProject.isEmpty {
                projectStrip(fold)
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            // The branch the picked project's own checkout is on — the Mac's
            // project line says the same. Absent for ALL and an older Mac.
            let branch = activeProject.isEmpty
                ? "" : client.snapshot.agents.checkoutBranch(activeProject)
            if !branch.isEmpty {
                Text("branch \(branch)")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .listRowInsets(EdgeInsets(top: 2, leading: 16, bottom: 2, trailing: 16))
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
                    .accessibilityLabel("On branch \(branch)")
            }
            ListSearchLine(query: $query, label: "Search the fleet",
                           hint: "Narrows the agents to those whose name, project, card or state contain the words")
                .listRowInsets(EdgeInsets(top: 8, leading: 0, bottom: 4, trailing: 0))
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            PhoneProcessHeader()
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            group("AUTOPILOT", rows: fold.pilot)
            if fold.live.isEmpty && fold.pilot.isEmpty && fold.noRowsLine != nil {
                CommentLine(text: fold.noRowsLine ?? "")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Theme.bg)
            }
            ForEach(fold.live) { row in
                DecryptButton(action: { sheets.show(.agent(row.agent, row.category)) }) {
                    PhoneProcessRow(agent: row.agent, category: row.category,
                                    cardLine: cardLine(for: row.agent),
                                    estimate: client.boardCard(forSession: row.agent.sessionId)?.runEstimate)
                }
                .buttonStyle(.plain)
                .agentRowActions(client: client, agent: row.agent, category: row.category,
                                 card: client.boardCard(forSession: row.agent.sessionId))
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            }
            group("FINISHED", rows: fold.finished)
            RecentlySection(client: client)
            group("DEAD", rows: fold.abandoned)
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        // The one write-back that forgets a project that has gone lives on
        // `PhoneProjectChoice.sync(board:)`, run once from `ContentView`.
        // The diary is asked for the moment the tab is on screen, not on the
        // next 30 s tick — this is the tab a person opens to catch up.
        .task { await client.fetchLog(force: true) }
    }

    /// The agent sheet's title line for this row's session.
    private func cardLine(for agent: Agent) -> String {
        AgentDetailView.cardLine(card: client.boardCard(forSession: agent.sessionId),
                                 sessionId: agent.sessionId)
    }

    @ViewBuilder
    private func group(_ title: String, rows: [Row]) -> some View {
        if !rows.isEmpty {
            PhoneSectionHeader(title: title)
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            ForEach(rows) { row in
                DecryptButton(action: { sheets.show(.agent(row.agent, row.category)) }) {
                    PhoneProcessRow(agent: row.agent, category: row.category,
                                    cardLine: cardLine(for: row.agent),
                                    estimate: client.boardCard(forSession: row.agent.sessionId)?.runEstimate)
                }
                .buttonStyle(.plain)
                .agentRowActions(client: client, agent: row.agent, category: row.category,
                                 card: client.boardCard(forSession: row.agent.sessionId))
                .listRowInsets(EdgeInsets())
                .listRowSeparator(.hidden)
                .listRowBackground(Theme.bg)
            }
        }
    }

    /// The shared strip (`PhoneProjectStrip`, below), fed Fleet's own facts:
    /// live rows per project, and every tab's live marks — the waiting
    /// count with its `!` mark and the `▸` working mark (`ProjectChipFacts`).
    private func projectStrip(_ fold: Fold) -> some View {
        PhoneProjectStrip(names: projects, active: activeProject,
                          total: fold.allLiveCount, counts: fold.liveCounts,
                          live: snapshot.projectChipFacts,
                          noun: (one: "agent", many: "agents"),
                          addable: addable, onShow: onShow,
                          onHide: PhoneProjectShow.onHide(board: snapshot.board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.fleet.rawValue),
                          surface: PhoneTab.fleet.rawValue,
                          press: { choice.handle($0, on: .fleet) })
    }

    /// The + at the end of the strip: only where the Mac honours it.
    private var addable: [BoardProject] {
        PhoneProjectShow.addable(board: snapshot.board, choice: choice)
    }

    private var onShow: ((BoardProject) -> Void)? {
        PhoneProjectShow.onShow(board: snapshot.board, client: client, choice: choice,
                                surface: PhoneTab.fleet.rawValue)
    }

    // MARK: - Rows

    /// Every bucket's rows, **less Lead Agents'**: its session lives
    /// in Dark Army's own checkout and would otherwise be listed as work on
    /// that project; its home is the Comm tab (`CommRules.isMissionRow`).
    private var allRows: [Row] { Self.rows(snapshot: snapshot) }

    /// The same rows for the project screen's SESSIONS group.
    static func rows(snapshot: Snapshot) -> [Row] {
        let a = snapshot.agents
        let mission = snapshot.mission.sessionId
        let tabs = snapshot.mission.tabs.map(\.sessionId)
        let rows = a.waiting.map { Row(agent: $0, category: .waiting) }
            + a.running.map { Row(agent: $0, category: .running) }
            + a.sleeping.map { Row(agent: $0, category: .sleeping) }
            + a.finished.map { Row(agent: $0, category: .finished) }
            + a.abandoned.map { Row(agent: $0, category: .abandoned) }
        return rows.filter {
            !CommRules.staysOffFleet(sessionId: $0.agent.sessionId,
                                     originBy: $0.agent.originBy,
                                     missionSessionId: mission,
                                     tabSessionIds: tabs,
                                     helpers: $0.agent.liveHelpers,
                                     waiting: $0.category == .waiting)
        }
    }

    /// Everything the list draws, folded once per body from one pass over the
    /// rows: the live, finished and dead groups (filtered, searched, sorted),
    /// the chips' live counts and the empty-list sentence.
    struct Fold {
        /// A running goal's pilot: live, but asleep until Dark Army wakes it,
        /// so it has its own group above the working rows.
        var pilot: [Row] = []
        var live: [Row] = []
        var finished: [Row] = []
        var abandoned: [Row] = []
        /// Live rows before the project filter - what the chips count.
        var allLiveCount = 0
        var liveCounts: [String: Int] = [:]
        var noRowsLine: String?
    }

    private func makeFold() -> Fold {
        let all = allRows
        var allLive: [Row] = []
        var finished: [Row] = []
        var abandoned: [Row] = []
        var counts: [String: Int] = [:]
        for row in all {
            switch row.category {
            case .waiting, .running, .sleeping:
                allLive.append(row)
                counts[row.agent.project, default: 0] += 1
            case .finished: finished.append(row)
            case .abandoned: abandoned.append(row)
            }
        }
        let searching = ListSearch.isSearching(query)
        var lines: [String: String] = [:]
        if searching {
            for row in all { lines[row.agent.sessionId] = cardLine(for: row.agent) }
        }
        func shown(_ rows: [Row]) -> [Row] {
            sorted(searched(filtered(rows), lines: lines))
        }
        var fold = Fold()
        fold.live = shown(allLive)
        // A running goal's pilot is drawn in its own AUTOPILOT group; it still
        // counts on the chips as the live row it is.
        fold.pilot = fold.live.filter { $0.agent.goalPilot }
        fold.live.removeAll { $0.agent.goalPilot }
        fold.finished = shown(finished)
        fold.abandoned = shown(abandoned)
        fold.allLiveCount = allLive.count
        fold.liveCounts = counts
        // The sentence for an empty live list: the no-match line only when
        // the search left nothing in live, finished and dead together;
        // nothing when the match sits in a lower group.
        if !(searching && !all.isEmpty) {
            fold.noRowsLine = "no agents here"
        } else {
            fold.noRowsLine = fold.finished.isEmpty && fold.abandoned.isEmpty
                ? ListSearch.noMatchLine(query: query) : nil
        }
        return fold
    }

    /// The search line, over what the row shows: its name, project, card and
    /// the state word (`wait` / `run` / … and the spoken one).
    private func searched(_ rows: [Row], lines: [String: String]) -> [Row] {
        ListSearch.filter(rows, query: query) { row in
            [row.agent.nickname, String(row.agent.sessionId.prefix(6)), row.agent.name,
             row.agent.cardTitle, row.agent.project, lines[row.agent.sessionId] ?? "",
             Self.stateWords(row.category)]
        }
    }

    /// The row's STATE column word and the sentence word, both findable.
    static func stateWords(_ category: Category) -> String {
        switch category {
        case .waiting: return "wait waiting needs you"
        case .running: return "run running working"
        case .sleeping: return "slp sleeping"
        case .finished: return "done finished"
        case .abandoned: return "dead stopped"
        }
    }

    private func filtered(_ rows: [Row]) -> [Row] {
        activeProject.isEmpty ? rows : rows.filter { $0.agent.project == activeProject }
    }

    /// Newest first, undated to the bottom, session id breaking ties — Swift's
    /// sort promises no stability, so the tiebreak is not optional.
    private func sorted(_ rows: [Row]) -> [Row] {
        rows.sorted { lhs, rhs in
            let l = lhs.agent.startedAt
            let r = rhs.agent.startedAt
            switch (l, r) {
            case let (l?, r?) where l != r: return l > r
            case (nil, _?): return false
            case (_?, nil): return true
            default: return lhs.agent.sessionId < rhs.agent.sessionId
            }
        }
    }

    /// The chips are the board's open projects, the same on every tab. A
    /// session in a folder not on that list is drawn under ALL only, as on
    /// the Mac.
    private var projects: [String] {
        choice.names(board: snapshot.board)
    }

    /// What is actually being shown — the one shared choice, resolved on
    /// *read* because the first body evaluation after a relaunch happens
    /// before any change is delivered.
    private var activeProject: String {
        choice.active(board: snapshot.board)
    }
}

/// The project chip strip, shared by Fleet and Board so the two tabs filter
/// the same way: `ALL` pinned outside the sideways scroll, one chip per name,
/// the highlighted chip always the one resolved by `FleetProjects.resolve`.
/// It owns no selection — the one shared `PhoneProjectChoice` holds it and
/// passes the resolved name in as `active`; a press hands the facts back
/// (`ProjectChipFacts.Press`), and `ALL` is its own pinned chip.
struct PhoneProjectStrip: View {
    let names: [String]
    /// What is actually shown, never the stored name.
    let active: String
    /// The `ALL` chip's number: every item before the filter.
    let total: Int
    let counts: [String: Int]
    /// The waiting count with its `!` mark and the `▸` working mark per chip (the Mac rail's
    /// tile marks), the same on every tab.
    var live = ProjectChipFacts.Live()
    /// What a count counts, for the spoken label ("3 agents", "1 open card").
    let noun: (one: String, many: String)
    /// The enrolled projects the board's list does not show, and what a
    /// choice from the + does. Both are given only where the Mac honours
    /// `board_project_show`; absent otherwise, never inert.
    var addable: [BoardProject] = []
    var onShow: ((BoardProject) -> Void)?
    /// A chip's long-press **Hide from the list**, by the chip's name
    /// (`PhoneProjectShow.onHide`): off the strip here and off the Mac's
    /// rail until the + brings it back. Absent where the Mac does not honour
    /// the hide, and never on ALL.
    var onHide: ((String) -> Void)?
    /// Which surface this strip is (`PhoneTab.rawValue`): the Mac's refusal of
    /// a + is drawn only on the surface whose press raised it.
    var surface = ""
    /// The strip pinned above a list (the Board's): a row as tall as one
    /// 44pt tap target, the chips drawn slimmer inside it, and the chosen
    /// chip brought into view. Off everywhere else.
    var pinned = false
    let press: (ProjectChipFacts.Press) -> Void

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @EnvironmentObject private var choice: PhoneProjectChoice

    /// `ALL` pinned outside the scroll, so the way back from a selection that
    /// hides everything is never off screen.
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            strip
            if onShow != nil, !choice.refusal(on: surface).isEmpty {
                Text(choice.refusal(on: surface))
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 12)
                    .accessibilityLabel("Dark Army says: \(choice.refusal(on: surface))")
            }
        }
    }

    private var strip: some View {
        HStack(spacing: 8) {
            chip(title: "ALL", name: "", waiting: 0, working: false, count: total)
            Rectangle().fill(Theme.rule).frame(width: 1, height: 18)
            ScrollViewReader { proxy in
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(names, id: \.self) { name in
                            chip(title: name, name: name,
                                 waiting: live.waiting[name, default: 0],
                                 working: live.working.contains(name),
                                 count: counts[name, default: 0])
                                .id("chip:" + name)
                        }
                        PhoneProjectPlus(addable: addable, onShow: onShow)
                    }
                }
                .onAppear { reveal(shownChip, proxy) }
                .onChange(of: shownChip) { _, name in reveal(name, proxy) }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, pinned ? 0 : 6)
    }

    /// The chip the pinned strip keeps on screen, "" for none. Empty until
    /// the names arrive, so a cold launch reveals it then.
    private var shownChip: String { pinned && names.contains(active) ? active : "" }

    /// The smallest sideways scroll that shows the chip: one already on
    /// screen does not move under the finger.
    private func reveal(_ name: String, _ proxy: ScrollViewProxy) {
        guard !name.isEmpty else { return }
        DispatchQueue.main.async {
            proxy.scrollTo("chip:" + name)
        }
    }

    private func chip(title: String, name: String, waiting: Int, working: Bool,
                      count: Int) -> some View {
        // Against what is *shown*, not what is stored: a stale stored name
        // would otherwise leave every chip unlit, `ALL` included.
        let on = active == name
        return DecryptButton {
            // The shown project pressed again opens its screen; ALL is its
            // own chip.
            press(ProjectChipFacts.press(name, active: active))
        } label: {
            HStack(spacing: 5) {
                Text(pinned && name.isEmpty ? "All" : title)
                    .font(pinned ? Theme.prose(15, weight: .semibold)
                          : Theme.prose(14, weight: on ? .semibold : .regular))
                    // The strip scrolls sideways; a cap here hides nothing.
                    .lineLimit(dynamicTypeSize.isAccessibilitySize ? nil : 1)
                    .fixedSize(horizontal: false, vertical: true)
                Text("\(count)")
                    .font(Theme.mono(10).monospacedDigit())
                    .foregroundStyle(Theme.faint)
                if working {
                    // At work: the shared `▸` mark, as on the Mac rail.
                    StateMarkView(mark: .working)
                }
                if waiting > 0 {
                    // Never colour alone: `!` is a shape and the count a
                    // number, and the row's own `wait` word and the bar's
                    // "n need you" say it too.
                    HStack(spacing: 2) {
                        StateMarkView(mark: .waiting)
                        Text("\(waiting)")
                            .font(Theme.mono(10, weight: .semibold).monospacedDigit())
                            .foregroundStyle(Theme.text)
                    }
                    .accessibilityHidden(true)
                }
                if pinned && on && !name.isEmpty {
                    // The chosen project pressed again opens its screen.
                    Image(systemName: "chevron.right")
                        .lookFont(.fine, .semibold)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, pinned ? 14 : 10)
            .padding(.vertical, 6)
            // A floor, never a cap: the chip's own text grows past it.
            // Pinned, the outline hugs the text and only the tap area below
            // keeps the floor.
            .frame(minHeight: pinned ? nil : 44)
            .background {
                if pinned {
                    Capsule().fill(on ? Look.accentSoft : Look.card)
                } else {
                    Rectangle().fill(on ? Theme.card : Color.clear)
                }
            }
            .overlay {
                if !pinned { Rectangle().stroke(on ? Theme.accent : Theme.control) }
            }
            .foregroundStyle(pinned ? AnyShapeStyle(on ? Look.accent : Look.text)
                             : AnyShapeStyle(on ? Theme.phosphor : Theme.faint))
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .modifier(ProjectChipHideMenu(name: name, onHide: onHide))
        // On the `Button`, so `.combine`: `.ignore` would drop the press.
        .accessibilityElement(children: .combine)
        .accessibilityLabel(ProjectChipFacts.spoken(title: title, count: count, noun: noun,
                                                    waiting: waiting, working: working))
        .accessibilityHint(on && !name.isEmpty ? "Tap again to open this project's screen" : "")
        .accessibilityAddTraits(on ? [.isButton, .isSelected] : .isButton)
    }
}
