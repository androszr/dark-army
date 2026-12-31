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

/// Agents: the one roster in four groups, *Waiting for you* first
/// (`AgentsRules`, `docs/phone-contract.md`, *Agents*). The agent that has
/// waited longest is on top, whatever else is running; the leads that do not
/// ask have rows of their own at the foot.
///
/// Rows are keyed by session id, never by bucket, and no row moves while its
/// menu, its question or its Undo is open.
struct FleetView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    /// *Only with a terminal*: the page's own choice, never saved. A link
    /// naming the old Terminals page turns it on.
    @Binding var terminalsOnly: Bool
    /// Opens a lead's chat on its tab (`""` is the main one).
    var openLeads: (String) -> Void = { _ in }
    /// Opens the Scout Agent's or the Delivery Agent's own page.
    var openStanding: (StandingAgent) -> Void = { _ in }
    var openBoard: () -> Void = {}
    /// Whether Catch up is pushed here.
    var catchUpOpen: Binding<Bool> = .constant(false)
    @ObservedObject private var presses = LookPresses.shared
    @ObservedObject private var agentPresses = AgentPresses.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var ask: LookAsk?
    @State private var startingTerminal = false
    /// The new agent to open once the New terminal sheet has gone.
    @State private var startedSession = ""
    /// The Agents row's line; no number before the first read.
    @State private var catchUpLine = AgentsFoot.unread
    /// Why a row is held in place (`menu`, `ask`, `undo`), and where.
    @State private var pins: [String: Pin] = [:]
    /// The last reading `StandingWatch` wrote: each shown row's group, key
    /// and end words, in order; nil until its first.
    @State private var standing: [String]?

    private struct Pin: Equatable {
        var at = Date().timeIntervalSince1970
        let key: String
        let anchor: AgentsRules.Anchor
    }

    private var snapshot: Snapshot { client.snapshot }

    struct Row: Identifiable {
        let agent: Agent
        let category: Category
        var id: String { "\(category.rawValue)/\(agent.sessionId)" }
    }

    var body: some View {
        // The ages and a menu's hold are time passing, which publishes
        // nothing. The clock that reads them stands behind the list and never
        // around it: a clock enclosing a `List` whose rows hold clocks of
        // their own, as the line shown during a pull does, lays the whole
        // list out on each of their ticks
        // (`docs/machine-load.md`, *Rules that keep Dark Army quick*).
        list(now: Date().timeIntervalSince1970)
        .background {
            StandingWatch(client: client, every: 10, read: standingNow, standing: $standing)
        }
        .safeAreaInset(edge: .bottom) { undoBar }
        .lookAsk($ask)
        .onChange(of: ask?.id) { _, id in if id == nil { pins["ask"] = nil } }
        .onChange(of: presses.current?.id) { old, id in
            holdUndo(id)
            // "I am caught up" left the bar, written or taken back.
            if old == CatchUpPress.id { Task { await countCatchUp() } }
        }
        // A half sheet that is not a route; the router keeps its one.
        .sheet(isPresented: $startingTerminal, onDismiss: {
            guard !startedSession.isEmpty else { return }
            TerminalSwitcher.open(startedSession, client: client, sheets: sheets)
            startedSession = ""
        }) {
            NewTerminalSheet(client: client, sheets: sheets,
                             activeProject: activeProject,
                             open: { startedSession = $0 })
                .lookSheet()
        }
        .navigationDestination(isPresented: catchUpOpen) {
            CatchUpView(client: client)
                .toolbar(.hidden, for: .navigationBar)
                .background(SwipeBackKeeper())
                .onAppear { PhoneAnalytics.shared.pushOverlay("sheet_catch_up") }
                .onDisappear { PhoneAnalytics.shared.popOverlay("sheet_catch_up") }
        }
        // The one write-back that forgets a project that has gone lives on
        // `PhoneProjectChoice.sync(board:)`, run once from `ContentView`.
        .task {
            await client.fetchLog(force: true)
            await countCatchUp()
        }
        .onChange(of: catchUpOpen.wrappedValue) { _, open in
            if !open { Task { await countCatchUp() } }
        }
    }

    // MARK: - the list

    private func list(now: Double) -> some View {
        // Read, so that a changed reading draws the list again. The times
        // drawn are `now`'s, never the watch's last.
        _ = standing
        let roster = makeRoster()
        let shown = steadied(roster, now: now)
        let asks = asks()
        return List {
            header
                .agentsPageRow(bottom: 6)
            filterLine(roster)
            if client.refreshing {
                AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                 spoken: "Checking with the Mac")
                    .id("refresh")
                    .listRowInsets(EdgeInsets())
                    .listRowSeparator(.hidden)
                    .listRowBackground(Look.canvas.adaptive)
            }
            emptiness(roster: roster, shown: shown)
            ForEach(AgentsRules.Group.allCases, id: \.self) { group in
                let members = shown[group] ?? []
                if !members.isEmpty {
                    AgentsHeading(title: group.title)
                        .agentsPageRow(top: 10, bottom: 4)
                    ForEach(members, id: \.key) { member in
                        row(member, in: members, shown: shown, asks: asks, now: now)
                    }
                }
            }
            AgentsFoot(line: catchUpLine, catchUp: { catchUpOpen.wrappedValue = true })
                .agentsPageRow(top: 14, bottom: 8)
        }
        .listStyle(.plain)
        .environment(\.defaultMinListRowHeight, 1)
        .scrollContentBackground(.hidden)
        .background(Look.canvas)
        .tint(Theme.phosphor)
        // A moved row slides; under Reduce Motion it is simply there.
        .animation(Motion.animation(.easeInOut(duration: 0.3), reduced: reduceMotion),
                   value: order(shown))
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await client.fetchLog(force: true)
            await countCatchUp()
        }
    }

    /// The rows as drawn: filtered, with the held ones in their places.
    private func steadied(_ roster: [AgentsRules.Group: [AgentsRules.Member]],
                          now: Double) -> [AgentsRules.Group: [AgentsRules.Member]] {
        AgentsRules.steady(
            AgentsRules.filtered(roster, project: activeProject, terminals: terminalSessions),
            anchors: anchors(at: now))
    }

    /// What the watch compares: the order and words that time alone changes.
    /// No time of day goes in, so an unchanged page writes nothing.
    private func standingNow(at date: Date) -> [String] {
        let now = date.timeIntervalSince1970
        let shown = steadied(makeRoster(), now: now)
        return AgentsRules.Group.allCases.flatMap { group in
            (shown[group] ?? []).map { member in
                let found = member.leadTab == nil
                    ? Self.found(member.sessionId, in: snapshot) : nil
                let card = found.flatMap { client.boardCard(forSession: $0.agent.sessionId) }
                let end = endWord(member, found: found, card: card, now: now)
                return "\(group.rawValue)/\(member.key)/\(end.words)"
            }
        }
    }

    /// What is new since the last "I am caught up", off the two reads the
    /// page itself makes.
    private func countCatchUp() async {
        let marks = CatchUpMarks(defaults: .standard,
                                 generation: PhoneRouter.shared.generation)
        let mark = marks.mark
        guard let page = await client.fetchCatchUp(query: "limit=100&cursor=\(mark.cursor)"),
              page.available else { return }
        let rows = CatchUpTimeline.rows(log: client.log, decisions: page.items, mark: mark)
        catchUpLine = CatchUpTimeline.summary(
            count: CatchUpTimeline.newCount(rows), more: page.nextCursor != nil, mark: mark,
            now: Date(), calendar: .current)
    }

    private var header: some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            Text("Agents")
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
            AgentsFilterButton(
                projects: choice.names(board: snapshot.board), active: activeProject,
                terminalsOnly: terminalsOnly, offersTerminal: offersTerminal,
                choose: chooseProject, toggleTerminals: toggleTerminals,
                newTerminal: { startingTerminal = true },
                catchUp: { catchUpOpen.wrappedValue = true })
        }
    }

    /// What the filter hides, said while one is on.
    @ViewBuilder
    private func filterLine(_ roster: [AgentsRules.Group: [AgentsRules.Member]]) -> some View {
        let project = activeProject
        let line = AgentsRules.filterLine(project: project, terminals: terminalsOnly)
        if !line.isEmpty {
            let branch = project.isEmpty ? "" : snapshot.agents.checkoutBranch(project)
            let outside = AgentsRules.outsideLine(
                AgentsRules.waitingOutside(roster, project: project, terminals: terminalSessions),
                project: project, terminals: terminalsOnly)
            VStack(alignment: .leading, spacing: 4) {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    if !project.isEmpty {
                        DecryptButton(project) { choice.handle(.open(project), on: .fleet) }
                            .buttonStyle(.look(.plain))
                            .accessibilityHint("Opens this project's page")
                    }
                    if !dynamicTypeSize.isAccessibilitySize { Spacer(minLength: 0) }
                    DecryptButton("Clear", action: clearFilter)
                        .buttonStyle(.look(.plain))
                        .accessibilityHint("Shows every agent")
                }
                if !branch.isEmpty {
                    Text("On branch \(branch)")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !outside.isEmpty {
                    Text(outside)
                        .lookFont(.detail)
                        .foregroundStyle(Look.needsYou)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .agentsPageRow(bottom: 4)
        }
    }

    @ViewBuilder
    private func emptiness(roster: [AgentsRules.Group: [AgentsRules.Member]],
                           shown: [AgentsRules.Group: [AgentsRules.Member]]) -> some View {
        let agents = roster.values.joined().contains { $0.leadTab == nil || $0.group == .waiting }
        if snapshot.generatedAt == 0 {
            LookEmptyPage(symbol: "antenna.radiowaves.left.and.right", title: "Connecting",
                          detail: "Connecting to your Mac…")
                .agentsPageRow(top: 24, bottom: 24)
        } else if !activeProject.isEmpty || terminalsOnly, shown.values.allSatisfy(\.isEmpty) {
            LookEmptyPage(symbol: "line.3.horizontal.decrease", title: "Nothing matches",
                          detail: "The filter hides every agent.",
                          verb: LookVerb(id: "clear", title: "Clear", role: .main,
                                         action: clearFilter))
                .agentsPageRow(top: 24, bottom: 24)
        } else if !agents {
            LookEmptyPage(symbol: "person.2", title: "No agents here",
                          detail: "Start a card, or open a terminal on your Mac.",
                          verb: LookVerb(id: "choose", title: "Choose a card", role: .main,
                                         action: openBoard))
                .agentsPageRow(top: 24, bottom: 24)
        }
    }

    // MARK: - a row

    @ViewBuilder
    private func row(_ member: AgentsRules.Member, in members: [AgentsRules.Member],
                     shown: [AgentsRules.Group: [AgentsRules.Member]],
                     asks: [String: String], now: Double) -> some View {
        let first = member.key == members.first?.key
        let last = member.key == members.last?.key
        let found = Self.found(member.sessionId, in: snapshot)
        if let tab = member.leadTab {
            slice(AgentRow(facts: leadFacts(member, tab: tab, agent: found?.agent, asks: asks,
                                            now: now),
                           opens: {
                               if let agent = StandingAgent.row(tab) {
                                   openStanding(agent)
                               } else {
                                   openLeads(tab)
                               }
                           }),
                  first: first, last: last)
        } else if let found {
            agentRow(member, agent: found.agent, category: found.category, first: first,
                     last: last, asks: asks, now: now)
        }
    }

    /// One row's share of its group's card: the list row's own root, so the
    /// swipe and the menu hang off it.
    private func slice(_ row: AgentRow, first: Bool, last: Bool) -> some View {
        VStack(spacing: 0) {
            row
            if !last { MacDivider() }
        }
        .agentsCardRow(first: first, last: last)
    }

    private func agentRow(_ member: AgentsRules.Member, agent: Agent, category: Category,
                          first: Bool, last: Bool, asks: [String: String],
                          now: Double) -> some View {
        let card = client.boardCard(forSession: agent.sessionId)
        let facts = agentFacts(member, agent: agent, category: category, card: card,
                               asks: asks, now: now)
        let session = agent.sessionId
        let view = AgentRow(
            facts: facts,
            opens: {
                pins["menu"] = nil
                if terminalsOnly {
                    TerminalSwitcher.open(session, client: client, sheets: sheets)
                } else {
                    sheets.show(.agent(agent, category))
                }
            },
            putAway: { agentPresses.putAway(session: session, client: client) },
            noted: {
                agentPresses.keep(session: session, client: client)
                if let id = agentPresses.note(for: session, client: client)?.id, !id.isEmpty {
                    client.receipts.read(id)
                }
            })
        return slice(view, first: first, last: last).agentRowActions(
            client: client, agent: agent, category: category, card: card, row: view,
            name: facts.title,
            ask: { question in
                pin("ask", member.key)
                ask = question
            },
            menuShown: { open in
                if open {
                    pin("menu", member.key)
                } else {
                    // An Undo takes the row over where the menu held it.
                    holdUndo(presses.current?.id)
                    pins["menu"] = nil
                }
            })
    }

    private func name(_ agent: Agent) -> String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private func agentFacts(_ member: AgentsRules.Member, agent: Agent, category: Category,
                            card: BoardCard?, asks: [String: String],
                            now: Double) -> AgentRowFacts {
        let cardLine = AgentDetailView.cardLine(card: card, sessionId: agent.sessionId)
        let title = !cardLine.isEmpty ? cardLine
            : (!agent.cardTitle.isEmpty ? agent.cardTitle : agent.name)
        let live = category == .waiting || category == .running || category == .sleeping
        var marks: [String] = []
        if agent.tabGone { marks.append("tab gone") }
        if LocalMark.shown(agent) { marks.append(LocalMark.word(agent)) }
        let refusal = agentPresses.note(for: agent.sessionId, client: client)
        return AgentRowFacts(
            title: name(agent),
            detail: AgentsRules.detail(
                ask: asks[agent.sessionId] ?? "", summary: agent.lastSummary, card: title,
                withWho: category == .sleeping ? agent.withWho : "",
                helpers: live ? agent.liveHelpers : 0, marks: marks),
            face: Cast.character(for: agent),
            state: member.group == .waiting ? .needsYou
                : (member.group == .working ? .working : .quiet),
            end: endWord(member, found: Row(agent: agent, category: category), card: card,
                         now: now),
            note: refusal?.text ?? "", noteID: refusal?.id ?? "")
    }

    private func leadFacts(_ member: AgentsRules.Member, tab: String, agent: Agent?,
                           asks: [String: String], now: Double) -> AgentRowFacts {
        if let standing = StandingAgent.row(tab) {
            return standingFacts(standing, member, agent: agent, asks: asks, now: now)
        }
        let mission = snapshot.mission
        let extra = tab.isEmpty ? nil : mission.tabs.first { $0.id == tab }
        let found = Self.found(member.sessionId, in: snapshot)
        let titles = MissionTabRules.titles(
            mainSession: mission.sessionId, tabs: mission.tabs,
            row: { Self.found($0, in: snapshot)?.agent.name })
        let label = MissionTabRules.label(tab, tabs: mission.tabs,
                                          mainName: mission.mainName, titles: titles)
        let status = CommRules.status(
            available: mission.available, alive: extra?.alive ?? mission.alive,
            exited: extra == nil ? mission.exited : false,
            sessionId: extra?.sessionId ?? mission.sessionId,
            rowState: found?.category.rawValue ?? "")
        let waiting = member.group == .waiting
        return AgentRowFacts(
            title: label,
            detail: AgentsRules.leadDetail(
                ask: waiting ? asks[member.sessionId] ?? "" : "",
                topic: MissionTabRules.topic(agent?.name ?? ""), label: label,
                status: status, helpers: agent?.liveHelpers ?? 0),
            face: agent.map { Cast.character(for: $0) } ?? Cast.character(forNickname: label),
            state: waiting ? .needsYou : (status == "thinking" ? .working : .quiet),
            end: endWord(member, found: nil, card: nil, now: now))
    }

    /// The Scout Agent's row (his day) or the Delivery Agent's (how the work
    /// flows), unless it asks.
    private func standingFacts(_ standing: StandingAgent, _ member: AgentsRules.Member,
                               agent: Agent?, asks: [String: String],
                               now: Double) -> AgentRowFacts {
        let waiting = member.group == .waiting
        let ask = waiting ? asks[member.sessionId] ?? "" : ""
        return AgentRowFacts(
            title: standing.title,
            detail: ask.isEmpty ? standing.line(snapshot) : ask,
            face: agent.map { Cast.character(for: $0) }
                ?? Cast.character(forNickname: standing.title),
            state: waiting ? .needsYou : (member.bucket == "running" ? .working : .quiet),
            end: endWord(member, found: nil, card: nil, now: now))
    }

    /// The word at a row's end at `now`: what the row draws and what the
    /// watch compares. A lead's row says only how long it has waited.
    private func endWord(_ member: AgentsRules.Member, found: Row?, card: BoardCard?,
                         now: Double) -> AgentsRules.EndWord {
        let waited = AskRules.waited(since: member.waitingSince, now: now)
        guard member.leadTab == nil, let found else {
            return AgentsRules.EndWord(words: member.group == .waiting ? waited : "",
                                       tone: .needsYou)
        }
        let agent = found.agent
        // Until the Mac confirms a press, the row wears the queue's word.
        if let mark = client.queueMark(for: agent.sessionId) {
            return AgentsRules.EndWord(words: Receipt.spoken(mark: mark))
        }
        let estimate = card?.runEstimate
        return AgentsRules.endWord(
            group: member.group, bucket: found.category.rawValue, finishWord: agent.finishWord,
            waited: waited,
            left: AgentsRules.timeLeft(remainingSeconds: estimate?.remainingSeconds,
                                       over: estimate?.over ?? false),
            running: AskRules.waited(since: agent.startedAt ?? 0, now: now))
    }

    // MARK: - the roster

    /// Every agent row and every lead, grouped by `AgentsRules`.
    private func makeRoster() -> [AgentsRules.Group: [AgentsRules.Member]] {
        Self.roster(snapshot: snapshot, asking: Set(asks().keys))
    }

    static func roster(snapshot: Snapshot,
                       asking: Set<String>) -> [AgentsRules.Group: [AgentsRules.Member]] {
        let mission = snapshot.mission
        var leads: [AgentsRules.Lead] = []
        if mission.available {
            leads.append(AgentsRules.Lead(tab: "", sessionId: mission.sessionId))
            leads += mission.tabs.filter { StandingAgent.of($0, in: mission) == nil }.map {
                AgentsRules.Lead(tab: $0.id, sessionId: $0.sessionId, chief: $0.chief)
            }
            // Always there and always last: the page is where each is started.
            leads += StandingAgent.rows(in: mission).map { agent in
                AgentsRules.Lead(
                    tab: agent.rowTab,
                    sessionId: mission.tabs.first {
                        StandingAgent.of($0, in: mission) == agent
                    }?.sessionId ?? "")
            }
        }
        // A lead's own row is off `rows` while it waits or rests, so its facts
        // are read off the buckets.
        let leadRows = leads.compactMap { found($0.sessionId, in: snapshot) }
        let members = (leadRows + rows(snapshot: snapshot)).map { row in
            member(row, generatedAt: snapshot.generatedAt)
        }
        return AgentsRules.arrange(rows: members, leads: leads, asking: asking)
    }

    /// A session's row in any bucket. `Agents.row(session:)` leaves out the
    /// abandoned, which Agents draws too.
    static func found(_ session: String, in snapshot: Snapshot) -> Row? {
        if let (agent, bucket) = snapshot.agents.row(session: session),
           let category = Category(rawValue: bucket) {
            return Row(agent: agent, category: category)
        }
        guard !session.isEmpty,
              let agent = snapshot.agents.abandoned.first(where: { $0.sessionId == session })
        else { return nil }
        return Row(agent: agent, category: .abandoned)
    }

    private static func member(_ row: Row, generatedAt: Double) -> AgentsRules.Member {
        let agent = row.agent
        let since = AgentsRules.since(quietSince: agent.quietSince, generatedAt: generatedAt,
                                      idleSeconds: agent.idleSeconds)
        return AgentsRules.Member(
            key: agent.sessionId, sessionId: agent.sessionId, bucket: row.category.rawValue,
            project: agent.project, waitingSince: since, startedAt: agent.startedAt,
            restedAt: agent.finishedAt > 0 ? agent.finishedAt
                : (since > 0 ? since : agent.startedAt ?? 0))
    }

    /// What Needs you says of each session that has an entry there.
    private func asks() -> [String: String] {
        client.decisionItems.reduce(into: [:]) { out, item in
            if !item.sessionId.isEmpty, out[item.sessionId] == nil {
                out[item.sessionId] = item.detail
            }
        }
    }

    // MARK: - holding rows still

    private func anchors(at now: Double) -> [String: AgentsRules.Anchor] {
        Dictionary(
            pins.filter { AgentsRules.pinHolds(reason: $0.key, since: $0.value.at, now: now) }
                .map { ($0.value.key, $0.value.anchor) },
            uniquingKeysWith: { a, _ in a })
    }

    private func pin(_ reason: String, _ key: String) {
        let shown = steadied(makeRoster(), now: Date().timeIntervalSince1970)
        guard let anchor = AgentsRules.anchor(of: key, in: shown) else { return }
        pins[reason] = Pin(key: key, anchor: anchor)
    }

    private func holdUndo(_ id: String?) {
        guard let id, let session = AgentPresses.session(ofPressId: id) else {
            pins["undo"] = nil
            return
        }
        pin("undo", session)
    }

    private func order(_ groups: [AgentsRules.Group: [AgentsRules.Member]]) -> [String] {
        AgentsRules.Group.allCases.flatMap { group in
            (groups[group] ?? []).map { "\(group.rawValue)/\($0.key)" }
        }
    }

    @ViewBuilder
    private var undoBar: some View {
        if let press = presses.current, press.id.hasPrefix(AgentPresses.prefix) {
            LookUndoBar(words: press.words, since: press.since) { agentPresses.undo() }
                .padding(8)
                .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                    .fill(Look.card))
                .lookContrastEdge(RoundedRectangle(cornerRadius: Look.Radius.card,
                                                   style: .continuous))
                .padding(.horizontal, Look.Size.edge)
                .padding(.bottom, 6)
        }
    }

    // MARK: - rows other screens read

    /// Every bucket's rows, **less the Team agents'**: they live in Dark
    /// Army's own checkout and would otherwise be listed as work on that
    /// project (`CommRules.isMissionRow`), helpers or not. The Dashboard,
    /// Search and the project page read these.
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
            !CommRules.isMissionRow(sessionId: $0.agent.sessionId,
                                    originBy: $0.agent.originBy,
                                    missionSessionId: mission,
                                    tabSessionIds: tabs)
        }
    }

    /// The state word and the sentence word, both findable (Search).
    static func stateWords(_ category: Category) -> String {
        switch category {
        case .waiting: return "wait waiting needs you"
        case .running: return "run running working"
        case .sleeping: return "slp sleeping"
        case .finished: return "done finished"
        case .abandoned: return "dead stopped"
        }
    }

    // MARK: - the filter

    /// The one shared choice, resolved on *read* because the first body
    /// evaluation after a relaunch happens before any change is delivered.
    private var activeProject: String {
        choice.active(board: snapshot.board)
    }

    /// The sessions with a hosted terminal, nil while the filter is off.
    private var terminalSessions: Set<String>? {
        terminalsOnly ? Set(TerminalSwitcher.entries(snapshot).map(\.sessionId)) : nil
    }

    /// Whether *New terminal…* is offered: absent, never inert.
    private var offersTerminal: Bool {
        PhoneAdhocTerminal.shouldOffer(
            parityWritable: snapshot.board.parityVerbsWritable,
            dispatchEnabled: snapshot.board.dispatchEnabled,
            enrollmentAvailable: snapshot.enrollment.available,
            enrolled: snapshot.enrollment.enrolled,
            tools: snapshot.board.tools)
    }

    private func chooseProject(_ name: String) {
        choice.handle(.choose(name), on: .fleet)
        PhoneAnalytics.shared.agentsFilterChanged(kind: "project", on: !name.isEmpty)
    }

    private func toggleTerminals() {
        terminalsOnly.toggle()
        PhoneAnalytics.shared.agentsFilterChanged(kind: "terminal", on: terminalsOnly)
    }

    private func clearFilter() {
        choice.handle(.choose(""), on: .fleet)
        terminalsOnly = false
        PhoneAnalytics.shared.agentsFilterChanged(kind: "cleared", on: false)
    }
}

/// The project chip strip, the Board's and the Dashboard's switch: `ALL` pinned outside the sideways scroll, one chip per name,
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
    /// The strip pinned above a page (the Board's, the Dashboard's): a row as tall as one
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
