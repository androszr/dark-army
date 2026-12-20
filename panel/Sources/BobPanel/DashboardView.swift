import SwiftUI

/// The dashboard: one page across both of the window's halves — the board's
/// and the rail's — with what needs a decision, the live fleet, the
/// pipeline, the budgets and the machine itself, each a jump to where it is
/// handled.
///
/// It reads the snapshot the panel already holds and decides nothing
/// (`DashboardRules`); every press is handed back to `PanelView`, which owns
/// navigation, so the dashboard never re-implements opening a row or a card.
/// The board and the rail stay mounted underneath while it is up.
struct DashboardView: View {
    @ObservedObject var client: DaemonClient
    /// Needs you, as the Inbox tab lists it — the same one computation.
    let inbox: [InboxItem]
    /// The live fleet across every project, as the Agents table sorts it.
    let live: [SectionRow]
    /// Lead Agents' own live sessions — its main terminal and the Comm
    /// tab's extra tabs — which `live` leaves out.
    var missions: [SectionRow] = []
    var onOpenItem: (InboxItem) -> Void
    var onOpenAgent: (SectionRow) -> Void
    /// A live-fleet row's `open ↗`: the session's own terminal — the
    /// Terminals view on a hosted tab, a jump to its window otherwise.
    var onOpenTerminal: (SectionRow) -> Void = { _ in }
    var onBoard: () -> Void
    var onInbox: () -> Void
    var onTerminals: () -> Void
    var onPage: (PanelView.Tab) -> Void
    /// Opens the Terminals view on Lead Agents' terminals.
    var onMission: () -> Void = {}
    /// The project rail's choice (`BoardPanelMirror.projectFilter`): empty
    /// is All. The rail is covered while the dashboard is up, so the
    /// headline's picker writes it back through `onScope` — the one choice,
    /// never a copy of its own.
    var scope: Set<String> = []
    /// Every project the board knows, for `DashboardRules.scopeLabel`.
    var projectNames: [String] = []
    /// The picker's choice: `""` is All, else that one project (the rail's
    /// own Show only).
    var onScope: (String) -> Void = { _ in }

    /// The last hour of machine readings, polled from
    /// `/api/vitals-history` while the dashboard is on screen.
    @State private var history = VitalsHistory()
    /// What is using the Mac, process by process, polled from
    /// `/api/processes` every 5 s while the dashboard is on screen. Until
    /// it answers (or from an older daemon) the per-session resources box
    /// stands in.
    @State private var census: ProcessCensus? = nil
    /// "show all" pressed on Decide now / the live fleet.
    @State private var inboxExpanded = false
    @State private var fleetExpanded = false
    @State private var resourcesExpanded = false
    /// The *what is using this Mac* box opens folded: a chevron in its
    /// header unfolds it.
    @State private var processesFolded = true
    /// Test speed on the local-model box: pressed and waiting, and the
    /// daemon's own words when it declined.
    @State private var speedTesting = false
    @State private var speedNote = ""
    /// The pipeline and the session → card map, worked out once per change
    /// of the cards and the scope rather than on every body evaluation.
    @State private var cardCache = DashboardCardCache()

    /// Everything the page derives from its inputs, worked out once per
    /// body evaluation and handed to each box — never re-derived per box.
    private struct Figures {
        let snapshot: Snapshot
        /// Needs you and the live fleet under the rail's choice. `inbox`
        /// and `live` stay whole: the bar's count and the rail read them too.
        let shownInbox: [InboxItem]
        let shownLive: [SectionRow]
        /// The scope narrows the page: the boxes with no project dimension
        /// say they still cover every project.
        let narrowed: Bool
        /// Sessions working, counted from the same rows the live-fleet panel
        /// lists — Lead Agents and its tabs left out (`FleetFold.live`),
        /// so the tile and the list cannot disagree. Fleet-wide: it is the
        /// connection's light.
        let working: Int
        /// The working tile's count: the scoped rows, so tile and list agree.
        let scopedWorking: Int
        /// Every working session and helper, Lead Agents' included —
        /// the headline's number.
        let withMission: Int
        /// The working tile: its number, Lead Agents' working sessions
        /// and the helpers in it (Lead Agents counted under All only).
        let tileWorking: Int
        let tileMissions: Int
        let tileHelpers: Int
        let stages: [DashboardRules.Stage]
    }

    private func figures() -> Figures {
        let snap = client.snapshot
        // Under All the scoped lists are the whole lists (`inScope` keeps
        // everything when nothing is chosen), so they are not copied.
        let shownInbox = scope.isEmpty ? inbox : DashboardRules.scoped(inbox, selected: scope)
        let shownLive = scope.isEmpty ? live : DashboardRules.scoped(live, selected: scope)
        let working = DashboardRules.workingCount(live.map(\.category),
                                                  helpers: live.map(\.agent.subagents))
        let scopedWorking = scope.isEmpty ? working
            : DashboardRules.workingCount(shownLive.map(\.category),
                                          helpers: shownLive.map(\.agent.subagents))
        // Lead Agents and its helpers are working too: the headline and
        // the tile count them under All (it is nobody's project), each
        // session once — a Lead Agents with helpers is on both lists.
        let seen = Set(live.map(\.id))
        let extra = scope.isEmpty ? missions.filter { !seen.contains($0.id) } : []
        let counted = (scope.isEmpty ? live : shownLive) + extra
        let missionIds = Set(missions.map(\.id))
        return Figures(
            snapshot: snap,
            shownInbox: shownInbox,
            shownLive: shownLive,
            narrowed: DashboardRules.scopeLabel(selected: scope, allNames: projectNames)
                != "All projects",
            working: working,
            scopedWorking: scopedWorking,
            withMission: DashboardRules.workingCount(
                live.map(\.category) + missions.filter { !seen.contains($0.id) }.map(\.category),
                helpers: live.map(\.agent.subagents)
                    + missions.filter { !seen.contains($0.id) }.map(\.agent.subagents)),
            tileWorking: DashboardRules.workingCount(counted.map(\.category),
                                                     helpers: counted.map(\.agent.subagents)),
            tileMissions: counted.filter {
                $0.category == .running && missionIds.contains($0.id)
            }.count,
            tileHelpers: counted.reduce(0) { $0 + max(0, $1.agent.subagents) },
            stages: cardCache.stages(board: snap.board, scope: scope, working: working,
                                     scopedWorking: scopedWorking))
    }

    var body: some View {
        let f = figures()
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                headline(f)
                machine(f)
                if let census, census.available {
                    processes(f, census)
                } else {
                    resources(f)
                }
                tiles(f)
                // What needs a person and what is running share the left
                // column; Lead Agents and the limits sit on the right.
                HStack(alignment: .top, spacing: 14) {
                    VStack(spacing: 14) {
                        decisions(f)
                        fleet(f)
                    }
                    .frame(minWidth: 0, maxWidth: .infinity)
                    VStack(spacing: 14) {
                        missionControl(f)
                        limits(f)
                        localModelBox(f)
                    }
                    .frame(minWidth: 0, maxWidth: .infinity)
                }
                pipeline(f)
                jumps
            }
            .padding(16)
            .frame(maxWidth: 1600, alignment: .leading)
            .frame(maxWidth: .infinity)
        }
        .background(Theme.bg)
        // The dashboard is mounted only while it is open, so this runs only
        // then — and only while the window is visible; a hidden window
        // cancels the loop and a shown one restarts it.
        .task(id: client.visible) {
            guard client.visible else { return }
            while !Task.isCancelled {
                if let fresh = await client.vitalsHistory() { history = fresh }
                try? await Task.sleep(nanoseconds: 15_000_000_000)
            }
        }
        .task(id: client.visible) {
            guard client.visible else { return }
            while !Task.isCancelled {
                if let fresh = await client.processCensus() { census = fresh }
                try? await Task.sleep(nanoseconds: 5_000_000_000)
            }
        }
    }

    // MARK: - headline: the live light

    private func headline(_ f: Figures) -> some View {
        HStack(spacing: 14) {
            LivePulse(state: DashboardRules.pulse(connected: client.connected,
                                                  working: f.working))
            Text(pulseWords(f))
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(client.connected ? Theme.phosphor : Theme.alarm)
            // The scope is named in the top bar's prompt (`~/dashboard/` +
            // `ProjectScopeLabel`) and chosen here, the board's rail being
            // covered by this page.
            scopePicker
            Spacer(minLength: 8)
            if client.connected {
                lastChangeStamp(f.snapshot.generatedAt)
            }
        }
    }

    /// Which project the page is about: All, or one project — History's
    /// picker's shape, writing the rail's choice (`onScope`).
    private var scopePicker: some View {
        let label = DashboardRules.scopeLabel(selected: scope, allNames: projectNames)
        let all = label == "All projects"
        return Menu {
            Button("All projects") { onScope("") }
            ForEach(projectNames, id: \.self) { name in
                Button(projectFilterDisplayName(name)) { onScope(name) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(all ? "all projects" : label)
                    .font(Theme.mono(11))
                    .foregroundStyle(all ? Theme.dim : Theme.phosphor)
                    .lineLimit(1)
                Text("▾").font(Theme.mono(9)).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .overlay(Capsule().strokeBorder(all ? Theme.line : Theme.phosphor, lineWidth: 1))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Project")
        .accessibilityValue(label)
    }

    /// When the picture last changed, its "ago" ticking whenever its words
    /// change (`DashboardAgeClock`) — a leaf clock, drawn only while the
    /// window can be seen.
    @ViewBuilder
    private func lastChangeStamp(_ stamp: Double) -> some View {
        if client.visible {
            TimelineView(DashboardAgeClock(since: stamp)) { context in
                lastChangeText(stamp, now: context.date.timeIntervalSince1970)
            }
        } else {
            lastChangeText(stamp, now: Date().timeIntervalSince1970)
        }
    }

    @ViewBuilder
    private func lastChangeText(_ stamp: Double, now: Double) -> some View {
        if let words = DashboardRules.lastChange(generatedAt: stamp, now: now) {
            Text(words)
                .font(Theme.mono(10).monospacedDigit())
                .foregroundStyle(Theme.dim)
                .lineLimit(1)
        }
    }

    // MARK: - machine: the last hour

    private func machine(_ f: Figures) -> some View {
        let snapshot = f.snapshot
        return DashPanel(title: "machine · last hour", symbol: "waveform.path.ecg",
                  ink: Theme.phosphor, tag: f.narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil) {
            if MachineChartRules.collecting(history) {
                // A first launch, or an older daemon with no history: the
                // current reading, and a sentence saying the chart is coming.
                VStack(alignment: .leading, spacing: 8) {
                    MachineStrip(gauges: DashboardRules.gauges(vitals: snapshot.vitals,
                                                               power: snapshot.power))
                    Text("collecting — the chart fills over the next hour")
                        .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
                .padding(12)
            } else {
                HStack(alignment: .top, spacing: 22) {
                    ForEach(MachineChartRules.series(history), id: \.label) { series in
                        MachineChart(series: series)
                            .frame(minWidth: 0, maxWidth: .infinity)
                    }
                }
                .padding(.horizontal, 14).padding(.top, 12).padding(.bottom, 10)
            }
        }
    }

    // MARK: - resources: who is using the machine

    /// Each session's share of the processor and its memory, heaviest
    /// first, named by its agent and card (`vitals.top`,
    /// `fleet_load.owner_rows`). A row's process tree is everything the
    /// assistant ran — a build or a test run counts against its session.
    @ViewBuilder
    private func resources(_ f: Figures) -> some View {
        let owners = scopedOwners(f.snapshot)
        if f.snapshot.vitals.available, !owners.isEmpty {
            let shown = Array(owners.prefix(resourcesExpanded ? owners.count : 6))
            let peak = max(1.0, owners.compactMap(\.rowPct).max() ?? 1.0)
            let cpu = owners.compactMap(\.cpuPct).reduce(0, +)
            let ram = owners.map(\.ramMb).reduce(0, +)
            DashPanel(title: "resources · now", symbol: "cpu", ink: Theme.phosphor,
                      tag: "agents use \(VitalsOwner.cpuText(owners.allSatisfy { $0.cpuPct == nil } ? nil : cpu)) of all cpu · \(VitalsOwner.ramText(ram))"
                        + (f.narrowed ? " · " + DashboardRules.scopeLabel(
                            selected: scope, allNames: projectNames) : ""),
                      trailing: nil, onTrailing: nil) {
                VStack(spacing: 0) {
                    ForEach(shown) { owner in
                        resourceRow(owner, peak: peak)
                    }
                    showAll(total: owners.count,
                            more: resourcesExpanded ? 0 : max(0, owners.count - 6),
                            expanded: $resourcesExpanded, canFold: owners.count > 6)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .padding(.vertical, 4)
            }
        }
    }

    // MARK: - processes: what is using the Mac, inside and outside

    /// Every session's processes and Dark Army's own, and every other app
    /// with its helpers folded under it (`process_census.py`). The whole
    /// Mac, whatever the rail narrows.
    private func processes(_ f: Figures, _ census: ProcessCensus) -> some View {
        DashPanel(title: "what is using this Mac · now", symbol: "cpu",
                  ink: Theme.phosphor, tag: f.narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil, folded: $processesFolded) {
            ProcessesBoxBody(census: census,
                             gpuPct: f.snapshot.vitals.gpuPct,
                             label: { ownerLabel($0) },
                             onOpen: { openOwner($0) })
        }
    }

    /// A session row's words on the processes box: the resources row's own.
    private func ownerLabel(_ session: String) -> ProcessOwnerLabel {
        let agent = client.snapshot.agents.row(session: session)?.0
        let row = liveRow(session)
        let isMission = row.map { r in missions.contains { $0.id == r.id } } ?? false
        let card = cardCache.card(forSession: session, board: client.snapshot.board)
            ?? client.snapshot.board.cards.first { $0.reviewSessionId == session }
        let what = isMission ? missionWhat(session, row: row)
            : card?.title ?? agent.map(doing) ?? "session ended"
        return ProcessOwnerLabel(who: agent.map(name) ?? String(session.prefix(6)),
                                 project: agent?.project ?? "",
                                 what: what, canOpen: row != nil)
    }

    private func openOwner(_ session: String) {
        guard let row = liveRow(session) else { return }
        if missions.contains(where: { $0.id == row.id }) { onMission() } else { onOpenAgent(row) }
    }

    /// The resources rows under the rail's choice (`DashboardRules.scopedOwners`).
    private func scopedOwners(_ snapshot: Snapshot) -> [VitalsOwner] {
        let owners = snapshot.vitals.top
        guard !scope.isEmpty else { return owners }
        var projects: [String: String] = [:]
        for owner in owners where !owner.isDarkArmy {
            if let agent = snapshot.agents.row(session: owner.sessionId)?.0 {
                projects[owner.sessionId] = agent.project
            }
        }
        return DashboardRules.scopedOwners(owners, selected: scope, projects: projects,
                                           missions: Set(missions.map(\.agent.sessionId)))
    }

    /// The live row a resources line opens, from the fleet or Lead
    /// Agents' own sessions.
    private func liveRow(_ session: String) -> SectionRow? {
        live.first { $0.agent.sessionId == session }
            ?? missions.first { $0.agent.sessionId == session }
    }

    /// A Lead Agents row on the resources list says which tab it is
    /// and what that tab is on — the Lead Agents box's own words.
    private func missionWhat(_ session: String, row: SectionRow?) -> String {
        let mission = client.snapshot.mission
        let tab = DashboardRules.missionTab(
            sessionId: session, mainSessionId: mission.sessionId,
            mainName: mission.mainName, tabs: mission.tabs)
        let line = row.map { DashboardRules.missionLine(title: $0.agent.name,
                                                        activity: $0.agent.agentActivity) }
        return ["Lead Agents", tab, line].compactMap { $0 }.joined(separator: " · ")
    }

    private func resourceRow(_ owner: VitalsOwner, peak: Double) -> some View {
        let agent = owner.isDarkArmy ? nil
            : client.snapshot.agents.row(session: owner.sessionId)?.0
        let row = owner.isDarkArmy ? nil : liveRow(owner.sessionId)
        let isMission = row.map { r in missions.contains { $0.id == r.id } } ?? false
        let who = owner.isDarkArmy ? "Dark Army"
            : agent.map(name) ?? String(owner.sessionId.prefix(6))
        let project = owner.isDarkArmy ? "itself" : agent?.project ?? ""
        // A review run is no card's own session: it is named by the card it
        // reviews (`review_session_id`), never by its long prompt.
        let card = owner.isDarkArmy ? nil
            : cardCache.card(forSession: owner.sessionId, board: client.snapshot.board)
                ?? client.snapshot.board.cards.first { $0.reviewSessionId == owner.sessionId }
        let what = owner.isDarkArmy ? "daemon, menu bar and panel"
            : isMission ? missionWhat(owner.sessionId, row: row)
            : card?.title ?? agent.map(doing) ?? "session ended"
        let heavy = (owner.cpuPct ?? 0) >= 25
        return Button {
            guard let row else { return }
            if isMission { onMission() } else { onOpenAgent(row) }
        } label: {
            HStack(spacing: 8) {
                Text(who)
                    .font(Theme.mono(11, weight: .bold))
                    .foregroundStyle(Theme.phosphorBright)
                    .frame(width: 90, alignment: .leading)
                    .lineLimit(1)
                Text(project)
                    .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    .frame(width: 90, alignment: .leading)
                    .lineLimit(1)
                Text(what)
                    .font(Theme.mono(10)).foregroundStyle(Theme.phosphorBright)
                    .lineLimit(1)
                    .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
                // The bar is the share against the heaviest row, so the
                // biggest user always reads as the full bar.
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Theme.rule)
                        Capsule().fill(heavy ? Theme.amber : Theme.phosphor)
                            .frame(width: geo.size.width
                                   * CGFloat(min(1, (owner.rowPct ?? 0) / peak)))
                    }
                }
                .frame(width: 110, height: 5)
                Text(VitalsOwner.cpuText(owner.rowPct))
                    .font(Theme.mono(10).monospacedDigit())
                    .foregroundStyle(heavy ? Theme.amber : Theme.phosphorBright)
                    .frame(width: 48, alignment: .trailing)
                Text(VitalsOwner.ramText(owner.ramMb))
                    .font(Theme.mono(10).monospacedDigit())
                    .foregroundStyle(Theme.dim)
                    .frame(width: 64, alignment: .trailing)
            }
            .padding(.horizontal, 12).padding(.vertical, 5)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .disabled(row == nil)
        .accessibilityLabel("\(who), \(what): \(VitalsOwner.cpuText(owner.rowPct)) of one core, "
                            + "\(VitalsOwner.ramText(owner.ramMb)) of memory, "
                            + "\(owner.processes) process\(owner.processes == 1 ? "" : "es")")
    }

    private func pulseWords(_ f: Figures) -> String {
        guard client.connected else { return "offline — Dark Army is not answering" }
        let across = f.narrowed ? " across all projects" : ""
        return f.withMission > 0 ? "live · \(f.withMission) working" + across : "live · quiet" + across
    }

    // MARK: - headline figures
    //
    // The pipeline's stages: `DashboardCardCache.stages`, once per change.

    private func tiles(_ f: Figures) -> some View {
        let snapshot = f.snapshot
        let narrowed = f.narrowed
        let spend = DashboardRules.spend(snapshot.fleetFigures, section: snapshot.spend)
        let done = f.stages.first { $0.column == "done" }?.count ?? 0
        let waiting = f.shownInbox.count
        let elsewhere = DashboardRules.elsewhere(total: inbox.count, shown: waiting)
        let idle = scope.isEmpty ? snapshot.counts.idle
            : f.shownLive.filter { $0.category == .sleeping }.count
        return HStack(alignment: .top, spacing: 10) {
            Tile(label: "needs you", value: "\(waiting)",
                 line: elsewhere ?? (waiting == 0 ? "nothing waiting" : "oldest first below"),
                 symbol: "bell",
                 // Amber while anything waits anywhere: a scope never makes
                 // a waiting person look calm.
                 tone: DashboardRules.tone(warn: !inbox.isEmpty, empty: inbox.isEmpty),
                 action: onInbox)
            Tile(label: "working", value: "\(f.tileWorking)",
                 line: DashboardRules.workingLine(
                    missions: f.tileMissions, helpers: f.tileHelpers, idle: idle),
                 symbol: "sparkles",
                 tone: DashboardRules.tone(warn: false, empty: f.tileWorking == 0),
                 action: { onPage(.agents) })
            Tile(label: "to review", value: "\(done)",
                 line: "finished cards in Done", symbol: "checklist",
                 tone: DashboardRules.tone(warn: done > 0, empty: done == 0),
                 action: onBoard)
            Tile(label: "spend today", value: spend.value,
                 line: narrowed ? spend.line + " · all projects" : spend.line,
                 symbol: "dollarsign",
                 tone: DashboardRules.tone(warn: false, empty: spend.empty),
                 spark: spend.bars, action: { onPage(.history) })
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - decide now (the Inbox tab, wide)

    private func decisions(_ f: Figures) -> some View {
        let items = f.shownInbox
        let cut = DashboardRules.shown(count: items.count, cap: 8, expanded: inboxExpanded)
        let elsewhere = DashboardRules.elsewhere(total: inbox.count, shown: items.count)
        return DashPanel(title: "decide now", symbol: "signpost.right",
                  ink: inbox.isEmpty ? Theme.phosphor : Theme.amber,
              trailing: "open inbox", onTrailing: onInbox) {
            if items.isEmpty {
                Text(inbox.isEmpty ? "Nothing is waiting on you."
                                   : "Nothing is waiting on you here.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .padding(12)
            } else {
                ForEach(items[..<cut.rows]) { item in
                    Button { onOpenItem(item) } label: {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text(item.kind.word.lowercased())
                                .font(Theme.mono(9, weight: .bold))
                                .foregroundStyle(Theme.amber)
                                .frame(width: 60, alignment: .leading)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.title)
                                    .font(Theme.prose(12, weight: .semibold))
                                    .foregroundStyle(Theme.phosphorBright)
                                    .lineLimit(1)
                                Text(item.project.isEmpty ? item.detail
                                     : item.project + " · " + item.detail)
                                    .font(Theme.mono(10))
                                    .foregroundStyle(Theme.dim)
                                    .lineLimit(1)
                            }
                            Spacer(minLength: 4)
                            if item.since > 0 {
                                waitClock(since: item.since)
                            }
                            Text("open ↗").font(Theme.mono(10)).foregroundStyle(Theme.phosphor)
                        }
                        .padding(.horizontal, 12).padding(.vertical, 7)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Open \(item.title)" + waited(item.since))
                    Divider()
                }
                showAll(total: items.count, more: cut.more, expanded: $inboxExpanded,
                        canFold: items.count > 8)
            }
            if let elsewhere {
                // Nothing waiting is hidden silently by the scope.
                Button(elsewhere + " →", action: onInbox)
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .clickable()
                    .padding(12)
                    .accessibilityHint("Opens Inbox")
            }
        }
    }

    /// How long a Decide now entry has waited, `12s` / `5m` / `1h` on the
    /// fleet's own clock (`InboxView.waitedText`'s shape). A leaf: only this
    /// `Text` rides the clock — on the second hand while under a minute,
    /// then only when its words change (`DashboardAgeClock`) — and only
    /// while the window can be seen (`TimelineView` keeps firing behind a
    /// hidden one).
    @ViewBuilder
    private func waitClock(since: Double) -> some View {
        if client.visible {
            TimelineView(DashboardAgeClock(since: since)) { context in
                ageText(FleetAge.text(startedAt: since, now: context.date.timeIntervalSince1970))
            }
        } else {
            ageText(FleetAge.text(startedAt: since, now: Date().timeIntervalSince1970))
        }
    }

    /// How long a live-fleet session has run, `ProcessTable.ageCell`'s three
    /// branches: ticking while seen, one reading while hidden, a dash undated.
    @ViewBuilder
    private func runClock(startedAt: Double?) -> some View {
        if let start = startedAt, start > 0, client.visible {
            TimelineView(DashboardAgeClock(since: start)) { context in
                ageText(FleetAge.text(startedAt: start, now: context.date.timeIntervalSince1970))
            }
        } else if let start = startedAt, start > 0 {
            ageText(FleetAge.text(startedAt: start, now: Date().timeIntervalSince1970))
        } else {
            ageText(FleetAge.text(startedAt: nil, now: 0))
        }
    }

    private func ageText(_ label: String) -> some View {
        Text(label)
            .font(Theme.mono(10).monospacedDigit())
            .foregroundStyle(label == "—" ? Theme.faint : Theme.dim)
            .frame(minWidth: FleetAge.width, alignment: .trailing)
    }

    /// The spoken age for a row's label, read once at the draw, not per tick.
    private func waited(_ since: Double?) -> String {
        let spoken = FleetAge.spoken(startedAt: since, now: Date().timeIntervalSince1970)
        return spoken.isEmpty ? "" : ", " + spoken
    }

    /// The foot of a capped list: "show all N" while rows are left over,
    /// "show fewer" once opened past the cap.
    @ViewBuilder
    private func showAll(total: Int, more: Int, expanded: Binding<Bool>,
                         canFold: Bool) -> some View {
        if more > 0 || (expanded.wrappedValue && canFold) {
            Button(more > 0 ? "show all \(total)" : "show fewer") {
                expanded.wrappedValue.toggle()
            }
            .buttonStyle(.plain)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.phosphor)
            .clickable()
            .padding(12)
        }
    }

    // MARK: - live fleet (the Agents tab, all projects)

    private func fleet(_ f: Figures) -> some View {
        let rows = f.shownLive
        let cut = DashboardRules.shown(count: rows.count, cap: 10, expanded: fleetExpanded)
        return DashPanel(title: "live fleet", symbol: "terminal", ink: Theme.phosphor,
              trailing: "terminals", onTrailing: onTerminals) {
            if rows.isEmpty {
                Text(live.isEmpty ? "No session is running."
                                  : "No session is running here.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .padding(12)
            } else {
                ForEach(rows[..<cut.rows]) { row in
                  HStack(spacing: 0) {
                    Button { onOpenAgent(row) } label: {
                        HStack(spacing: 8) {
                            Circle()
                                .fill(row.category == .waiting ? Theme.amber
                                      : row.category == .running ? Theme.phosphor : Theme.dim)
                                .frame(width: 7, height: 7)
                            Text(name(row.agent))
                                .font(Theme.mono(11, weight: .bold))
                                .foregroundStyle(Theme.phosphorBright)
                                .frame(width: 90, alignment: .leading)
                                .lineLimit(1)
                            Text(row.agent.project)
                                .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                                .frame(width: 90, alignment: .leading)
                                .lineLimit(1)
                            Text(doing(row.agent))
                                .font(Theme.mono(10)).foregroundStyle(Theme.phosphorBright)
                                .lineLimit(1)
                            if LocalMark.shown(row.agent) {
                                // The daemon says which sessions run on the
                                // local model; nothing is inferred here.
                                Text(LocalMark.word(row.agent))
                                    .font(Theme.mono(9, weight: .bold))
                                    .foregroundStyle(Theme.phosphor)
                                    .padding(.horizontal, 3)
                                    .overlay(Rectangle().strokeBorder(Theme.phosphor.opacity(0.6),
                                                                      lineWidth: 1))
                                    .accessibilityLabel(LocalMark.spoken(row.agent))
                            }
                            Spacer(minLength: 4)
                            estimate(for: row.agent, board: f.snapshot.board)
                            runClock(startedAt: row.agent.startedAt)
                            if let ctx = row.agent.metrics.ctxUsedPct {
                                Text("\(Int(ctx.rounded()))%")
                                    .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                            }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 6)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("\(name(row.agent)), \(doing(row.agent))"
                                        + waited(row.agent.startedAt))
                    // The way into the session's terminal, beside the row
                    // rather than inside its button (a button in a button
                    // takes no press of its own).
                    if row.agent.ownTerminal || row.agent.canJump {
                        Button { onOpenTerminal(row) } label: {
                            Text("open ↗").font(Theme.mono(10)).foregroundStyle(Theme.phosphor)
                                .padding(.trailing, 12).padding(.vertical, 6)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel("Open \(name(row.agent))'s terminal")
                    }
                  }
                }
                showAll(total: rows.count, more: cut.more, expanded: $fleetExpanded,
                        canFold: rows.count > 10)
            }
        }
    }

    private func name(_ agent: Agent) -> String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private func doing(_ agent: Agent) -> String {
        if !agent.cardTitle.isEmpty { return agent.cardTitle }
        if !agent.name.isEmpty { return agent.name }
        return agent.agentActivity
    }

    /// The bound card's estimated-progress ring and figure — the session
    /// row's own (`ProcessRow.estimateSlot`), here with its percent beside
    /// it. Nothing where the card is not running or has too little history.
    @ViewBuilder
    private func estimate(for agent: Agent, board: Board) -> some View {
        if let est = cardCache.card(forSession: agent.sessionId, board: board)?.runEstimate {
            HStack(spacing: 4) {
                EstimateRing(fraction: RunEstimate.fraction(est), over: est.over,
                             size: ProcessRow.estimateSize)
                Text(est.over ? "over" : RunEstimate.percent(est))
                    .font(Theme.mono(10).monospacedDigit())
                    .foregroundStyle(est.over ? Theme.amber : Theme.dim)
            }
            .help(RunEstimate.line(est) ?? "")
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(RunEstimate.spoken(est))
        }
    }

    // MARK: - Lead Agents (its own sessions, left out of the fleet)

    private func missionControl(_ f: Figures) -> some View {
        let mission = f.snapshot.mission
        let narrowed = f.narrowed
        return DashPanel(title: "lead agents · "
                            + DashboardRules.missionCount(missions.count),
                         symbol: "dot.radiowaves.left.and.right", ink: Theme.phosphor,
                         tag: narrowed ? "all projects" : nil,
                         trailing: "open", onTrailing: onMission) {
            if missions.isEmpty {
                Text("No Lead Agents is open.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .padding(12)
            } else {
                ForEach(missions) { row in
                    let tab = DashboardRules.missionTab(
                        sessionId: row.agent.sessionId, mainSessionId: mission.sessionId,
                        mainName: mission.mainName, tabs: mission.tabs)
                    let line = DashboardRules.missionLine(title: row.agent.name,
                                                          activity: row.agent.agentActivity)
                    Button(action: onMission) {
                        HStack(spacing: 8) {
                            Circle()
                                .fill(row.category == .waiting ? Theme.amber
                                      : row.category == .running ? Theme.phosphor : Theme.dim)
                                .frame(width: 7, height: 7)
                            Text(tab)
                                .font(Theme.mono(11, weight: .bold))
                                .foregroundStyle(Theme.phosphorBright)
                                .frame(width: 60, alignment: .leading)
                                .lineLimit(1)
                            Text(line)
                                .font(Theme.mono(10)).foregroundStyle(Theme.phosphorBright)
                                .lineLimit(1)
                            Spacer(minLength: 4)
                        }
                        .padding(.horizontal, 12).padding(.vertical, 6)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Lead Agents \(tab), \(line)")
                }
            }
        }
    }

    // MARK: - budgets (the rail's usage band)

    private func limits(_ f: Figures) -> some View {
        DashPanel(title: "limits", symbol: "gauge.with.needle", ink: Theme.phosphor,
                  tag: f.narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil) {
            UsageRow(client: client).padding(12)
        }
    }

    // MARK: - the local model

    /// Ollama on this Mac: its state, the model loaded, today's and the
    /// month's figures — every sentence the daemon's (`LocalModelSection`).
    /// Drawn only where the daemon sends the section. A down Ollama is
    /// plain words in the ordinary dim ink, never an error colour.
    @ViewBuilder
    private func localModelBox(_ f: Figures) -> some View {
        let local = f.snapshot.localModel
        if !local.state.isEmpty {
            DashPanel(title: "local model", symbol: "cpu", ink: Theme.phosphor,
                      tag: f.narrowed ? "all projects" : nil,
                      trailing: nil, onTrailing: nil) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(local.headline)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(local.state == "up" ? Theme.phosphorBright : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    if !local.contextWarning.isEmpty {
                        Text(local.contextWarning)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.today.words.isEmpty {
                        Text(local.today.words)
                            .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.month.words.isEmpty {
                        Text(local.month.words)
                            .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    HStack(spacing: 10) {
                        Button(speedTesting || local.speedTest.running
                               ? "Testing\u{2026}" : "Test speed") {
                            testSpeed()
                        }
                        .buttonStyle(.plain)
                        .font(Theme.mono(10, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .disabled(local.state != "up" || speedTesting
                                  || local.speedTest.running)
                        .clickable(local.state == "up")
                        Text(local.speedTest.words)
                            .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !speedNote.isEmpty {
                        Text(speedNote)
                            .font(Theme.mono(10)).foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.savingsNote.isEmpty {
                        Text("Money saved is " + local.savingsNote + ".")
                            .font(Theme.mono(9)).foregroundStyle(Theme.faint)
                    }
                }
                .padding(12)
            }
        }
    }

    private func testSpeed() {
        speedTesting = true
        speedNote = ""
        Task { @MainActor in
            let result = await client.localSpeedTest()
            speedTesting = false
            if !result.ok { speedNote = result.detail }
            await client.refresh()
        }
    }

    // MARK: - pipeline

    private func pipeline(_ f: Figures) -> some View {
        DashPanel(title: "pipeline", symbol: "arrow.triangle.branch", ink: Theme.phosphor,
                  trailing: "board", onTrailing: onBoard) {
            HStack(alignment: .top, spacing: 8) {
                ForEach(f.stages, id: \.column) { stage in
                    Button(action: onBoard) {
                        HStack(alignment: .center, spacing: 12) {
                            IconBadge(symbol: Self.stageSymbol(stage.column),
                                      tone: DashboardRules.tone(warn: stage.warn,
                                                                empty: stage.count == 0),
                                      size: .stage)
                            VStack(alignment: .leading, spacing: 3) {
                                HStack(alignment: .firstTextBaseline) {
                                    Text(stage.name).font(Theme.prose(12, weight: .semibold))
                                        .foregroundStyle(Theme.phosphorBright)
                                    Spacer()
                                    Text("\(stage.count)").font(Theme.mono(20, weight: .bold))
                                        .foregroundStyle(stage.warn ? Theme.amber : Theme.phosphorBright)
                                        .monospacedDigit()
                                }
                                Text(stage.note).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                                    .lineLimit(1)
                                if let closed = stage.closed {
                                    Text(closed).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                                        .lineLimit(1)
                                }
                            }
                        }
                        .padding(10)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.corner)
                            .stroke(stage.warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("\(stage.name), \(stage.count), \(stage.note)"
                                        + (stage.closed.map { ", " + $0 } ?? ""))
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(12)
        }
    }

    private static func stageSymbol(_ column: String) -> String {
        switch column {
        case "prep": return "square.and.pencil"
        case "backlog": return "square.stack.3d.up"
        case "in_progress": return "arrow.triangle.2.circlepath"
        case "deploy": return "arrow.up.circle"
        case "live": return "dot.radiowaves.left.and.right"
        default: return "flag"
        }
    }

    // MARK: - quick jumps

    private var jumps: some View {
        GlassGroup(spacing: 8) {
        HStack(spacing: 8) {
            Text("jump").font(Theme.mono(10)).foregroundStyle(Theme.dim)
            JumpButton(title: "board", action: onBoard)
            JumpButton(title: "inbox", action: onInbox)
            JumpButton(title: "agents", action: { onPage(.agents) })
            JumpButton(title: "map", action: { onPage(.map) })
            JumpButton(title: "terminals", action: onTerminals)
            JumpButton(title: "reports", action: { onPage(.reports) })
            JumpButton(title: "history", action: { onPage(.history) })
            Spacer()
        }
        }
    }
}

/// The dashboard's age clocks (`FleetAge.text`: `12s` / `5m` / `1h`) on
/// `Clocks.SecondHand`'s whole-second beat, but waking only when the words
/// can have changed: every second under a minute, then near each minute,
/// then near each hour, since `since`. Every entry is a whole second, so
/// each drawn value is the one the second hand would have drawn at that
/// instant; the seconds between them would have drawn the same words.
struct DashboardAgeClock: TimelineSchedule {
    /// The start being aged, seconds since 1970.
    let since: Double

    func entries(from start: Date, mode: TimelineScheduleMode) -> AnyIterator<Date> {
        var last: Date?
        let since = self.since
        return AnyIterator {
            let next = last.map { Self.nextTick(after: $0, since: since) } ?? start
            last = next
            return next
        }
    }

    /// The next whole second after `last` at which the age's words may
    /// change. Up to two seconds early at a minute or hour edge (then each
    /// second until it turns), never late: a missed edge would hold a stale
    /// "4m" for a minute.
    static func nextTick(after last: Date, since: Double) -> Date {
        let oneSecond = Clocks.wholeSecond(after: last)
        let elapsed = last.timeIntervalSince1970 - since
        guard elapsed >= 60 else { return oneSecond }
        let s = Int(elapsed)
        let edge = s < 3600 ? since + Double((s / 60 + 1) * 60)
                            : since + Double((s / 3600 + 1) * 3600)
        let early = Clocks.wholeSecond(after: Date(timeIntervalSince1970: edge - 2))
        return max(early, oneSecond)
    }
}

/// The green light that says the picture is live: a dot whose ring breathes
/// out while the fleet works, holds still while it is quiet, and turns red
/// when the daemon stops answering. Honours Reduce Motion — the ring stays,
/// the breathing stops.
struct LivePulse: View {
    let state: DashboardRules.Pulse
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var beat = false

    private var ink: Color { state == .offline ? Theme.alarm : Theme.phosphor }
    private var animates: Bool { state == .live && !reduceMotion }

    var body: some View {
        ZStack {
            Circle()
                .stroke(ink.opacity(animates ? (beat ? 0 : 0.7) : 0.35), lineWidth: 2)
                .frame(width: 18, height: 18)
                .scaleEffect(animates ? (beat ? 1.6 : 0.7) : 1)
            Circle()
                .fill(ink)
                .frame(width: 9, height: 9)
                .shadow(color: ink.opacity(0.8), radius: animates ? 5 : 2)
        }
        .frame(width: 28, height: 28)
        .onAppear { restart() }
        .onChange(of: animates) { _, _ in restart() }
        .accessibilityElement()
        .accessibilityLabel(state == .offline ? "Offline" : state == .live ? "Live, working" : "Live, quiet")
    }

    private func restart() {
        beat = false
        guard animates else { return }
        let beatForever = Animation.easeOut(duration: 1.4).repeatForever(autoreverses: false)
        Motion.animate(beatForever, reduced: reduceMotion) {
            beat = true
        }
    }
}

/// CPU, memory, internet and battery as a row of small meters.
struct MachineStrip: View {
    let gauges: [DashboardRules.Gauge]
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        HStack(spacing: 14) {
            ForEach(gauges, id: \.label) { gauge in
                HStack(spacing: 6) {
                    Text(gauge.label).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    if let fill = gauge.fill {
                        ZStack(alignment: .leading) {
                            Capsule().fill(Theme.rule).frame(width: 44, height: 5)
                            Capsule().fill(gauge.hot ? Theme.amber : Theme.phosphor)
                                .frame(width: max(2, 44 * fill), height: 5)
                                .animation(Motion.animation(.easeInOut(duration: 0.6), reduced: reduceMotion), value: fill)
                        }
                    }
                    Text(gauge.value).font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(gauge.hot ? Theme.amber : Theme.phosphorBright)
                        .monospacedDigit()
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("\(gauge.label) \(gauge.value)")
            }
        }
    }
}

private struct Tile: View {
    let label: String
    let value: String
    let line: String
    let symbol: String
    let tone: DashboardRules.IconTone
    /// The spend tile's five days, oldest first; empty draws none.
    var spark: [Double] = []
    let action: () -> Void

    private var warn: Bool { tone == .warn }

    var body: some View {
        Button(action: action) {
            HStack(alignment: .top, spacing: 12) {
                VStack(alignment: .leading, spacing: 4) {
                    Text(label.uppercased()).font(Theme.mono(9, weight: .semibold))
                        .foregroundStyle(warn ? Theme.amber : Theme.dim)
                    Text(value).font(Theme.mono(26, weight: .bold))
                        .foregroundStyle(warn ? Theme.amber : Theme.phosphorBright)
                        .monospacedDigit()
                        .contentTransition(.numericText())
                    Text(line).font(Theme.mono(10)).foregroundStyle(Theme.dim).lineLimit(1)
                    if spark.count > 1 {
                        HStack(alignment: .bottom, spacing: 8) {
                            Sparkline(values: spark)
                            Text("\(spark.count) days").font(Theme.mono(9))
                                .foregroundStyle(Theme.dim)
                        }
                        .padding(.top, 2)
                    }
                }
                Spacer(minLength: 4)
                IconBadge(symbol: symbol, tone: tone, size: .tile)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .padding(12)
            .background(RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.card))
            .overlay(RoundedRectangle(cornerRadius: Theme.corner)
                .stroke(warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(label) \(value), \(line)")
    }
}

/// The spend tile's five bars, today's (the last) bright.
private struct Sparkline: View {
    let values: [Double]

    var body: some View {
        let top = max(values.max() ?? 0, 0.01)
        HStack(alignment: .bottom, spacing: 2) {
            ForEach(Array(values.enumerated()), id: \.offset) { index, value in
                let today = index == values.count - 1
                Rectangle()
                    .fill(today ? Theme.phosphorBright : Theme.phosphor.opacity(0.55))
                    .frame(width: 5, height: max(1, 22 * value / top))
            }
        }
        .frame(height: 22, alignment: .bottom)
        .accessibilityHidden(true)
    }
}

/// An SF Symbol in a tinted circle: the ink at about 12% for the fill, a
/// 1 px ring at about 35% and a faint glow. Ink is phosphor, amber when the
/// box warns, and dim on a neutral fill for the empty state.
struct IconBadge: View {
    enum Size {
        case tile, header, stage

        var diameter: CGFloat {
            switch self {
            case .tile: return 48
            case .header: return 24
            case .stage: return 36
            }
        }

        var symbol: CGFloat {
            switch self {
            case .tile: return 22
            case .header: return 12
            case .stage: return 17
            }
        }
    }

    let symbol: String
    let tone: DashboardRules.IconTone
    let size: Size

    private var ink: Color {
        switch tone {
        case .warn: return Theme.amber
        case .empty: return Theme.dim
        case .normal: return Theme.phosphor
        }
    }

    var body: some View {
        ZStack {
            Circle().fill(tone == .empty ? Theme.well : ink.opacity(0.12))
            Circle().strokeBorder(tone == .empty ? Theme.rule : ink.opacity(0.35),
                                  lineWidth: 1)
            Image(systemName: symbol)
                .font(.system(size: size.symbol, weight: .regular))
                .foregroundStyle(ink)
        }
        .frame(width: size.diameter, height: size.diameter)
        .shadow(color: tone == .empty ? .clear : ink.opacity(0.15),
                radius: size.diameter / 8)
        .accessibilityHidden(true)
    }
}

/// One small line chart of the machine panel: its label, the newest
/// reading, a dim note, the hour as a line over a faint fill, a dashed 85%
/// line where there is one with the part above it amber, and offline
/// stretches as amber gaps. Draws `MachineChartRules.Series` and decides
/// nothing.
private struct MachineChart: View {
    let series: MachineChartRules.Series

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(series.label).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .lineLimit(1)
                Text(series.now).font(Theme.mono(15, weight: .bold))
                    .foregroundStyle(Theme.phosphorBright)
                    .monospacedDigit()
                    .lineLimit(1)
                Spacer(minLength: 4)
                Text(series.note).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    .lineLimit(1)
                    .truncationMode(.head)
            }
            Canvas { context, size in draw(in: &context, size: size) }
                .frame(height: 48)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.rule).frame(height: 1)
                }
            HStack {
                Text("−60m")
                Spacer()
                Text("now")
            }
            .font(Theme.mono(10)).foregroundStyle(Theme.dim)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(series.label) over the last hour, now \(series.now), \(series.note)")
    }

    private func draw(in context: inout GraphicsContext, size: CGSize) {
        let w = size.width
        let h = size.height
        let top = max(series.top, 1)
        func point(_ p: MachineChartRules.Point) -> CGPoint {
            let y = h - 2 - CGFloat(min(max(p.y, 0), top) / top) * (h - 6)
            return CGPoint(x: CGFloat(p.x) * w, y: y)
        }
        func line(_ run: [MachineChartRules.Point]) -> Path {
            var path = Path()
            for (i, p) in run.enumerated() {
                i == 0 ? path.move(to: point(p)) : path.addLine(to: point(p))
            }
            return path
        }
        func area(_ run: [MachineChartRules.Point], down to: CGFloat) -> Path {
            var path = line(run)
            if let first = run.first, let last = run.last {
                path.addLine(to: CGPoint(x: point(last).x, y: to))
                path.addLine(to: CGPoint(x: point(first).x, y: to))
                path.closeSubpath()
            }
            return path
        }
        let stroke = StrokeStyle(lineWidth: 1.5, lineCap: .round, lineJoin: .round)
        // Offline stretches first, under the line.
        for gap in series.gaps {
            let x0 = CGFloat(gap.lowerBound) * w
            let x1 = CGFloat(gap.upperBound) * w
            context.fill(Path(CGRect(x: x0, y: 0, width: max(1, x1 - x0), height: h)),
                         with: .color(Theme.amber.opacity(0.10)))
            var base = Path()
            base.move(to: CGPoint(x: x0, y: h - 1))
            base.addLine(to: CGPoint(x: x1, y: h - 1))
            context.stroke(base, with: .color(Theme.amber),
                           style: StrokeStyle(lineWidth: 1.5, dash: [2, 3]))
        }
        for run in series.runs {
            if run.count == 1, let only = run.first {
                let c = point(only)
                context.fill(Path(ellipseIn: CGRect(x: c.x - 1.5, y: c.y - 1.5,
                                                    width: 3, height: 3)),
                             with: .color(Theme.phosphor))
                continue
            }
            context.fill(area(run, down: h), with: .color(Theme.phosphor.opacity(0.12)))
            context.stroke(line(run), with: .color(Theme.phosphor), style: stroke)
        }
        guard let threshold = series.threshold else { return }
        let ty = point(MachineChartRules.Point(x: 0, y: threshold)).y
        var dashed = Path()
        dashed.move(to: CGPoint(x: 0, y: ty))
        dashed.addLine(to: CGPoint(x: w, y: ty))
        context.stroke(dashed, with: .color(Theme.dim.opacity(0.7)),
                       style: StrokeStyle(lineWidth: 1, dash: [3, 3]))
        for run in series.runs {
            for hot in MachineChartRules.above(run, threshold: threshold) {
                context.fill(area(hot, down: ty), with: .color(Theme.amber.opacity(0.18)))
                context.stroke(line(hot), with: .color(Theme.amber), style: stroke)
            }
        }
    }
}

private struct DashPanel<Content: View>: View {
    let title: String
    let symbol: String
    let ink: Color
    /// Dim small print after the title: "all projects" on a box with no
    /// project dimension while the rail narrows the page.
    var tag: String? = nil
    let trailing: String?
    let onTrailing: (() -> Void)?
    /// A box that folds: a chevron leads its header, a press on the header
    /// folds or unfolds it, and a folded box shows its header alone.
    var folded: Binding<Bool>? = nil
    @ViewBuilder var content: Content
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var isFolded: Bool { folded?.wrappedValue ?? false }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                if folded != nil {
                    Image(systemName: isFolded ? "chevron.right" : "chevron.down")
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(Theme.dim)
                        .frame(width: 10)
                }
                IconBadge(symbol: symbol, tone: ink == Theme.amber ? .warn : .normal,
                          size: .header)
                Text("> " + title).font(Theme.mono(12, weight: .bold)).foregroundStyle(ink)
                if let tag {
                    Text(tag).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
                Spacer()
                if let trailing, let onTrailing {
                    Button(trailing + " →", action: onTrailing)
                        .buttonStyle(.plain)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.phosphor)
                        .clickable()
                }
            }
            .padding(.horizontal, 12).padding(.vertical, 9)
            .contentShape(Rectangle())
            .onTapGesture {
                guard let folded else { return }
                Motion.animate(.easeInOut(duration: 0.15), reduced: reduceMotion) {
                    folded.wrappedValue.toggle()
                }
            }
            .clickable(folded != nil)
            .help(folded == nil ? "" : (isFolded ? "Expand" : "Collapse"))
            if !isFolded {
                Divider()
                content
            }
        }
        .background(RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: Theme.corner).stroke(Theme.rule, lineWidth: 1))
    }
}

private struct JumpButton: View {
    let title: String
    let action: () -> Void

    var body: some View {
        Button(title, action: action)
            .buttonStyle(GlassOutlineButtonStyle(
                outline: AlarmOutline(color: Theme.phosphor, size: 10), size: 10))
            .clickable()
    }
}
