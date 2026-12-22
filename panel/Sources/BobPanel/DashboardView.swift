import SwiftUI

/// The dashboard: the wide pane's page, fitted to one screen — a strip of
/// five counts, the Map beside what needs the person, what is under way and
/// what landed, then the limits, the machine and who is using it.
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
    /// A card verb on the strip or the stack: the panel opens the card
    /// window and arms what the board would (`CardVerbRoute`). The dashboard
    /// writes nothing itself.
    var onCardVerb: (BoardCard, CardActionWeight.Verb) -> Void = { _, _ in }
    /// The Map (`FleetMapPane`), built by the panel because every press on
    /// it is the panel's own navigation. The flag says whether the Map is
    /// expanded to fill the wide pane (`map_full`) or one panel of the page
    /// (`dashboard`).
    var mapPane: (_ expanded: Bool) -> AnyView = { _ in AnyView(EmptyView()) }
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
    /// A box's laid-out width ("cell.working", "machine"), for the test that
    /// holds the page to a narrow pane.
    var onBoxWidth: (String, CGFloat) -> Void = { _, _ in }

    /// The last hour of machine readings, polled from
    /// `/api/vitals-history` while the dashboard is on screen.
    @State private var history = VitalsHistory()
    /// What is using the Mac, process by process, polled from
    /// `/api/processes` every 5 s while the dashboard is on screen. Until
    /// it answers (or from an older daemon) the per-session resources box
    /// stands in.
    @State private var census: ProcessCensus? = nil
    /// The Map's **expand**: it fills the wide pane, the page's other boxes
    /// stepping aside until **collapse**.
    @State private var mapExpanded = false
    /// The Map box's measured width; 0 until the first layout lands.
    @State private var mapWidth: CGFloat = 0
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
        /// lists — Lead Agents and its tabs left out (`FleetFold.live`).
        /// Fleet-wide: it is the connection's light.
        let working: Int
        /// Every working session and helper, Lead Agents' included —
        /// the headline's number.
        let withMission: Int
        /// The working cell: its number and the helpers in it (Lead Agents
        /// counted under All only).
        let tileWorking: Int
        let tileHelpers: Int
        /// The board's cards under the rail's choice, in board order.
        let cards: [BoardCard]
    }

    private func figures() -> Figures {
        let snap = client.snapshot
        // Under All the scoped lists are the whole lists (`inScope` keeps
        // everything when nothing is chosen), so they are not copied.
        let shownInbox = scope.isEmpty ? inbox : DashboardRules.scoped(inbox, selected: scope)
        let shownLive = scope.isEmpty ? live : DashboardRules.scoped(live, selected: scope)
        let working = DashboardRules.workingCount(live.map(\.category),
                                                  helpers: live.map(\.agent.subagents))
        // Lead Agents and its helpers are working too: the headline and
        // the tile count them under All (it is nobody's project), each
        // session once — a Lead Agents with helpers is on both lists.
        let seen = Set(live.map(\.id))
        let extra = scope.isEmpty ? missions.filter { !seen.contains($0.id) } : []
        let counted = (scope.isEmpty ? live : shownLive) + extra
        return Figures(
            snapshot: snap,
            shownInbox: shownInbox,
            shownLive: shownLive,
            narrowed: DashboardRules.scopeLabel(selected: scope, allNames: projectNames)
                != "All projects",
            working: working,
            withMission: DashboardRules.workingCount(
                live.map(\.category) + missions.filter { !seen.contains($0.id) }.map(\.category),
                helpers: live.map(\.agent.subagents)
                    + missions.filter { !seen.contains($0.id) }.map(\.agent.subagents)),
            tileWorking: DashboardRules.workingCount(counted.map(\.category),
                                                     helpers: counted.map(\.agent.subagents)),
            tileHelpers: counted.reduce(0) { $0 + max(0, $1.agent.subagents) },
            cards: scope.isEmpty ? snap.board.cards
                : DashboardRules.scoped(snap.board.cards, selected: scope))
    }

    var body: some View {
        let f = figures()
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: DashboardDense.rowGap) {
                    headline(f)
                        .frame(height: DashboardDense.headlineHeight)
                    if mapExpanded {
                        mapPanel(f)
                    } else {
                        strip(f, proxy)
                        mainRow(f)
                        bottomRow(f)
                        // Below the fold.
                        if let census, census.available {
                            processes(f, census)
                        } else {
                            resources(f)
                        }
                        localModelBox(f)
                    }
                }
                .padding(DashboardDense.pagePad)
                .frame(maxWidth: 1600, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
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
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(DashboardRules.gauges(vitals: snapshot.vitals,
                                                  power: snapshot.power),
                            id: \.label) { gauge in
                        HStack(spacing: MachineRows.gap) {
                            MachineRows.labelText(gauge.label)
                            Spacer(minLength: 0)
                            MachineRows.valueText(gauge.value)
                        }
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel("\(gauge.label) \(gauge.value)")
                    }
                    Text("collecting — the chart fills over the next hour")
                        .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(.horizontal, MachineRows.sidePadding).padding(.vertical, 8)
            } else {
                MachineRows(series: MachineChartRules.series(history))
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

    private func resourceRow(_ owner: VitalsOwner, peak: Double,
                             compact: Bool = false) -> some View {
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
            if compact {
                // A third of the page: no project column and no bar.
                DashCompactSessionRow(who: who, what: what,
                                      cpu: VitalsOwner.cpuText(owner.rowPct),
                                      ram: VitalsOwner.ramText(owner.ramMb), heavy: heavy)
            } else {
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

    // MARK: - the strip: five counts, each one press from what it counts

    private func strip(_ f: Figures, _ proxy: ScrollViewProxy) -> some View {
        let queue = DashboardDense.reviewQueue(f.cards)
        let oldest = DashboardDense.oldestAsk(f.shownInbox)
        let cells = DashboardDense.cells(
            waiting: f.shownInbox.count,
            elsewhere: max(0, inbox.count - f.shownInbox.count),
            anyWaiting: !inbox.isEmpty,
            sessions: max(0, f.tileWorking - f.tileHelpers),
            helpers: f.tileHelpers,
            review: queue.count,
            spend: DashboardRules.spend(f.snapshot.fleetFigures, section: f.snapshot.spend),
            gauges: DashboardRules.gauges(vitals: f.snapshot.vitals, power: f.snapshot.power),
            narrowed: f.narrowed)
        func row(_ shown: [DashboardDense.Cell]) -> some View {
            HStack(spacing: 8) {
                ForEach(shown, id: \.kind) { cell in
                    cellView(cell)
                        .frame(minWidth: DashboardDense.cellMinWidth,
                               idealWidth: DashboardDense.cellMinWidth, maxWidth: .infinity)
                        .background(widthReader("cell.\(cell.label.lowercased())"))
                }
            }
        }
        @ViewBuilder
        func cellView(_ cell: DashboardDense.Cell) -> some View {
        switch cell.kind {
        case .needs:
            DashStripCell(cell: cell, rows: f.shownInbox
                .filter { $0.id != oldest?.id }
                .map { item in
                    DashListRow(id: item.id, title: item.title) {
                        open(item, place: "list_row")
                    }
                }, onList: { countPress("needs_you_cell", "list") }, onMore: onBoard) {
                if let oldest {
                    open(oldest, place: "needs_you_cell")
                } else {
                    // Nothing in the scope: what waits elsewhere,
                    // or the board.
                    countPress("needs_you_cell", "open")
                    onInbox()
                }
            }
        case .working:
            DashStripCell(cell: cell) {
                countPress("working_cell", "scroll")
                proxy.scrollTo("dash.map", anchor: .top)
            }
        case .review:
            DashStripCell(cell: cell, rows: queue.map { card in
                DashListRow(id: card.id, title: card.title) {
                    press(card, .reviewMerge, place: "list_row")
                }
            }, onList: { countPress("review_cell", "list") }, onMore: onBoard) {
                if let first = queue.first {
                    press(first, .reviewMerge, place: "review_cell")
                } else {
                    countPress("review_cell", "open")
                    onBoard()
                }
            }
        case .spend:
            DashStripCell(cell: cell) {
                countPress("spend_cell", "open")
                onPage(.history)
            }
        case .machine:
            DashStripCell(cell: cell) {
                countPress("machine_cell", "scroll")
                proxy.scrollTo("dash.machine", anchor: .top)
            }
        }
        }
        // Five across where they fit their words, else three over two.
        return ViewThatFits(in: .horizontal) {
            row(cells)
            VStack(spacing: 8) {
                row(Array(cells.prefix(3)))
                row(Array(cells.dropFirst(3)))
            }
        }
    }

    private func countPress(_ place: String, _ verb: String) {
        PanelAnalytics.track("dashboard_item_pressed", ["place": place, "verb": verb])
    }

    private func open(_ item: InboxItem, place: String) {
        countPress(place, DashboardDense.needsWord(for: item.wire) == "Answer" ? "answer" : "open")
        onOpenItem(item)
    }

    private func press(_ card: BoardCard, _ verb: CardActionWeight.Verb, place: String) {
        let word: String
        switch verb {
        case .reviewMerge: word = "review_merge"
        case .done: word = "done"
        case .start, .startHere: word = "start"
        case .answer: word = "answer"
        case .refine, .fix, .delete: word = "open"
        }
        countPress(place, word)
        onCardVerb(card, verb)
    }

    // MARK: - the main row: the Map beside the three lists

    private func mainRow(_ f: Figures) -> some View {
        // The ideal width is the Map's minimum, not its last measurement, or
        // a narrowed window would flip to the fallback and stay there.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: DashboardDense.rowGap) {
                mapPanel(f)
                    .frame(minWidth: DashboardDense.mapMinWidth,
                           idealWidth: DashboardDense.mapMinWidth, maxWidth: .infinity)
                stack(f).frame(width: DashboardDense.stackWidth)
            }
            VStack(spacing: DashboardDense.rowGap) {
                mapPanel(f)
                stack(f)
            }
        }
    }

    private func stack(_ f: Figures) -> some View {
        let agents = f.snapshot.agents
        return DashboardStack(
            needs: f.shownInbox,
            underWay: DashboardDense.underWay(f.cards),
            landed: DashboardDense.landed(f.cards),
            face: { session in
                guard let (agent, bucket) = agents.row(session: session) else { return nil }
                return (Cast.character(for: agent), Cast.state(forBucket: bucket))
            },
            onOpenItem: { open($0, place: "needs_you_row") },
            onCardVerb: { card, verb in
                press(card, verb,
                      place: card.column == "in_progress" ? "under_way_row" : "landed_row")
            },
            dispatchEnabled: f.snapshot.board.dispatchEnabled)
    }

    // MARK: - the bottom row: limits, machine, using this Mac

    private func bottomRow(_ f: Figures) -> some View {
        // Too narrow for three boxes side by side: the limits take their own
        // line and the other two share the next.
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: DashboardDense.rowGap) {
                limitsBox(f)
                    .frame(minHeight: DashboardDense.bottomRowHeight, alignment: .top)
                machineBox(f)
                usingBox(f)
            }
            VStack(alignment: .leading, spacing: DashboardDense.rowGap) {
                limitsBox(f)
                HStack(alignment: .top, spacing: DashboardDense.rowGap) {
                    machineBox(f)
                    usingBox(f)
                }
            }
        }
    }

    private func limitsBox(_ f: Figures) -> some View {
        limits(f).frame(width: DashboardDense.limitsWidth)
    }

    private func machineBox(_ f: Figures) -> some View {
        machine(f)
            .frame(minWidth: DashboardDense.boxMinWidth,
                   idealWidth: DashboardDense.boxMinWidth, maxWidth: .infinity)
            .frame(minHeight: DashboardDense.bottomRowHeight, alignment: .top)
            .background(widthReader("machine"))
            .id("dash.machine")
    }

    private func usingBox(_ f: Figures) -> some View {
        heaviestSessions(f)
            .frame(minWidth: DashboardDense.boxMinWidth,
                   idealWidth: DashboardDense.boxMinWidth, maxWidth: .infinity)
            .frame(minHeight: DashboardDense.bottomRowHeight, alignment: .top)
    }

    private func widthReader(_ name: String) -> some View {
        GeometryReader { geo in
            Color.clear.onAppear { onBoxWidth(name, geo.size.width) }
                .onChange(of: geo.size.width) { _, width in onBoxWidth(name, width) }
        }
    }

    /// The five sessions using this Mac the most, under the rail's choice.
    private func heaviestSessions(_ f: Figures) -> some View {
        let owners = f.snapshot.vitals.available ? Array(scopedOwners(f.snapshot).prefix(5)) : []
        let peak = max(1.0, owners.compactMap(\.rowPct).max() ?? 1.0)
        return DashPanel(title: "using this Mac", symbol: "cpu", ink: Theme.phosphor,
                         tag: f.narrowed ? "selected project" : nil,
                         trailing: nil, onTrailing: nil) {
            VStack(spacing: 0) {
                if owners.isEmpty {
                    Text(!f.snapshot.vitals.available ? "no reading yet"
                         : f.narrowed ? "no sessions in this project" : "no sessions running")
                        .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(12)
                }
                ForEach(owners) { owner in
                    resourceRow(owner, peak: peak, compact: true)
                }
            }
            .padding(.vertical, 4)
        }
    }

    // MARK: - row helpers

    private func name(_ agent: Agent) -> String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private func doing(_ agent: Agent) -> String {
        if !agent.cardTitle.isEmpty { return agent.cardTitle }
        if !agent.name.isEmpty { return agent.name }
        return agent.agentActivity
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

    // MARK: - the Map

    /// The org chart, the view the rail's Map tab drew, as the page's centre
    /// panel. It draws at its natural height inside the page's one scroll: the
    /// box measures only its width (`DashMapWidth`), never a fixed height, so
    /// the map has no scroll of its own. `fleetRailWidth` is the pane's side +
    /// 24: the box's whole width beside the lists (640 until a measurement
    /// lands), 900 at most expanded.
    private func mapPanel(_ f: Figures) -> some View {
        let side: CGFloat = mapExpanded ? min(mapWidth > 0 ? mapWidth : 900, 900)
            : (mapWidth > 0 ? mapWidth : 640)
        return DashPanel(title: "map", symbol: "point.3.connected.trianglepath.dotted",
                  ink: Theme.phosphor,
                  tag: f.narrowed ? "selected project" : nil,
                  trailing: mapExpanded ? "collapse" : "expand",
                  onTrailing: { mapExpanded.toggle() }) {
            mapPane(mapExpanded)
                .environment(\.fleetRailWidth, side + 24)
                // Without `minWidth: 0` a box drawn at its last width
                // could grow and never shrink again.
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .top)
                .background(GeometryReader { geo in
                    Color.clear.preference(key: DashMapWidth.self, value: geo.size.width)
                })
                .onPreferenceChange(DashMapWidth.self) { width in
                    if abs(mapWidth - width) > 0.5 { mapWidth = width }
                }
        }
        .clipped()
        .id("dash.map")
    }

    // MARK: - limits (one usage dial per account)

    private func limits(_ f: Figures) -> some View {
        DashPanel(title: "limits", symbol: "gauge.with.needle", ink: Theme.phosphor,
                  tag: f.narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil) {
            UsageDialRow(client: client, place: .dashboard).padding(12)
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

/// The spend cell's five bars, today's (the last) bright.
struct DashSparkline: View {
    let values: [Double]

    var body: some View {
        let top = max(values.max() ?? 0, 0.01)
        HStack(alignment: .bottom, spacing: 2) {
            ForEach(Array(values.enumerated()), id: \.offset) { index, value in
                let today = index == values.count - 1
                Rectangle()
                    .fill(today ? Theme.phosphorBright : Theme.phosphor.opacity(0.55))
                    .frame(width: 5, height: max(1, 18 * value / top))
            }
        }
        .frame(height: 18, alignment: .bottom)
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

/// The machine panel's readings, one line each, one under the other: the
/// name, the hour as a line and the newest figure. The line gives way; the
/// name and the figure are never cut.
struct MachineRows: View {
    static let sidePadding: CGFloat = 12
    static let gap: CGFloat = 8

    let series: [MachineChartRules.Series]

    static func labelText(_ text: String) -> some View {
        Text(text).font(Theme.mono(10)).foregroundStyle(Theme.dim).fixedSize()
    }

    static func valueText(_ text: String) -> some View {
        Text(text).font(Theme.mono(11, weight: .bold)).foregroundStyle(Theme.phosphorBright)
            .monospacedDigit().fixedSize()
    }

    var body: some View {
        VStack(spacing: 2) {
            ForEach(series, id: \.label) { MachineChart(series: $0) }
        }
        .padding(.horizontal, Self.sidePadding).padding(.vertical, 8)
    }
}

/// One reading of the machine panel: its label, the hour as a line over a
/// faint fill, a dashed 85% line where there is one with the part above it
/// amber, offline stretches as amber gaps, and the newest figure. The peak
/// note is spoken. Draws `MachineChartRules.Series` and decides nothing.
struct MachineChart: View {
    let series: MachineChartRules.Series

    var body: some View {
        HStack(spacing: MachineRows.gap) {
            MachineRows.labelText(series.label)
                .frame(minWidth: 88, alignment: .leading)
            Canvas { context, size in draw(in: &context, size: size) }
                .frame(height: 18)
                .frame(minWidth: 0, maxWidth: .infinity)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.rule).frame(height: 1)
                }
            MachineRows.valueText(series.now)
                .frame(minWidth: 52, alignment: .trailing)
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

/// A session's line where the panel is a third of the page: who, on what,
/// its processor and memory.
struct DashCompactSessionRow: View {
    let who: String
    let what: String
    let cpu: String
    let ram: String
    let heavy: Bool

    var body: some View {
        HStack(spacing: 6) {
            Text(who)
                .font(Theme.mono(10, weight: .bold))
                .foregroundStyle(Theme.phosphorBright)
                .frame(width: 56, alignment: .leading)
                .lineLimit(1)
            Text(what)
                .font(Theme.mono(9)).foregroundStyle(Theme.dim)
                .lineLimit(1)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            Text(cpu)
                .font(Theme.mono(9).monospacedDigit())
                .foregroundStyle(heavy ? Theme.amber : Theme.phosphorBright)
                .fixedSize()
            Text(ram)
                .font(Theme.mono(9).monospacedDigit())
                .foregroundStyle(Theme.dim)
                .fixedSize()
        }
        .padding(.horizontal, 12).padding(.vertical, 4)
        .contentShape(Rectangle())
    }
}

/// The Map box's width, read from a background reader (never its height).
private struct DashMapWidth: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

struct DashPanel<Content: View>: View {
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
                Motion.animate(.easeInOut(duration: 0.15), reduced: reduceMotion) { folded.wrappedValue.toggle() }
            }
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
