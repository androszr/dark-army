import SwiftUI

/// The dashboard: the wide pane's page, fitted to one screen — a strip of
/// five counts, the Map beside what needs the person, what is under way, what
/// landed and the limits, then the machine and who is using it.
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
    /// Dismiss on the needs-you box, built by the panel; this view calls its
    /// closures and writes nothing.
    var dismiss: NeedsDismissControls? = nil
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
    /// The project rail's choice (`BoardPanelMirror.projectFilter`): empty
    /// is All. The band writes it back through `onScope`, never keeping a
    /// copy of its own.
    var scope: Set<String> = []
    /// Every project the board knows, for `DashboardRules.scopeLabel`.
    var projectNames: [String] = []
    /// The band's "+2 elsewhere": `""` is All, the rail's own choice.
    var onScope: (String) -> Void = { _ in }
    /// Set by ⇧⌘M: the Map opens expanded, once.
    var mapAsked: Binding<Bool> = .constant(false)
    /// A box's laid-out width ("cell.working", "machine"), for the test that
    /// holds the page to a narrow pane.
    var onBoxWidth: (String, CGFloat) -> Void = { _, _ in }
    /// Who holds the keyboard among the band's cards, shared with the window.
    var band = AskBandState()
    var presses: AskPresses = .shared
    /// Every finished card the board offers: it opens the board on its own
    /// question, and sends nothing.
    var onReviewMergeAll: () -> Void = {}
    /// The needs cell and the band's "Next waiting": the window's own ⌘J.
    var onNextWaiting: () -> Void = {}
    /// "All 6": the coral count's list.
    var onAllWaiting: () -> Void = {}
    /// The testing machines tile: their page.
    var onTestMachines: () -> Void = {}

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
    private func takeMapAsk() {
        guard mapAsked.wrappedValue else { return }
        mapExpanded = true
        mapAsked.wrappedValue = false
    }
    /// The Map box's measured width; 0 until the first layout lands.
    @State private var mapWidth: CGFloat = 0
    /// The Map box: the road first, the org chart behind **Team**; and the
    /// stage pressed open on it.
    @State private var mapSide = DashboardRoadBox.Side.work
    @State private var roadStage: WorkRoad.Stage?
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
                    askBand(f)
                    let road = WorkRoad.joined(f.snapshot.workRoad, selected: scope)
                    if let road, mapExpanded {
                        roadBox(f, road)
                    } else if mapExpanded {
                        mapPanel(f)
                    } else if let road {
                        roadBox(f, road)
                        gauges(f, proxy)
                        DashPanel(title: "limits", symbol: "gauge.with.needle",
                                  ink: Theme.phosphor, tag: f.narrowed ? "all projects" : nil,
                                  trailing: nil, onTrailing: nil) {
                            UsageDialRow(client: client, place: .dashboard)
                                .padding(.horizontal, 12).padding(.vertical, 8)
                        }
                        TestMachinesTile(snapshot: f.snapshot, open: onTestMachines)
                        bottomRow(f)
                        belowTheFold(f)
                    } else {
                        strip(f, proxy)
                        mainRow(f)
                        TestMachinesTile(snapshot: f.snapshot, open: onTestMachines)
                        bottomRow(f)
                        belowTheFold(f)
                    }
                }
                .padding(DashboardDense.pagePad)
                .frame(maxWidth: 1600, alignment: .leading)
                .frame(maxWidth: .infinity)
            }
        }
        // The band's own canvas, so its ink reads on it in either look.
        .background(Look.canvas)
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
        .onChange(of: mapAsked.wrappedValue, initial: true) { _, _ in takeMapAsk() }
    }

    @ViewBuilder
    private func belowTheFold(_ f: Figures) -> some View {
        if let census, census.available {
            processes(f, census)
        } else {
            resources(f)
        }
        localModelBox(f)
    }

    // MARK: - what needs you

    private func askBand(_ f: Figures) -> some View {
        AskBand(items: f.shownInbox,
                elsewhere: max(0, inbox.count - f.shownInbox.count),
                snapshot: f.snapshot, link: client.link,
                working: max(0, f.tileWorking - f.tileHelpers),
                nextFinish: AskBandRules.nextFinish(f.cards),
                headOnly: mapExpanded, dismiss: dismiss, state: band, presses: presses,
                onOpen: { open($0, place: "needs_you_row") },
                onBoard: onBoard, onNext: onNextWaiting, onAll: onAllWaiting,
                onEverywhere: { onScope("") })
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
                    DashShowAll(total: owners.count, cap: 6, expanded: $resourcesExpanded,
                                size: 10, padding: 12)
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
        if let row = liveRow(session) { onOpenAgent(row) }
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
            if let row { onOpenAgent(row) }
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

    // MARK: - the strip: five counts, each one press from what it counts

    private func strip(_ f: Figures, _ proxy: ScrollViewProxy) -> some View {
        let queue = DashboardDense.reviewQueue(f.cards)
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
            DashStripCell(cell: cell) {
                countPress("needs_you_cell", "open")
                // With nothing waiting the press still goes to the board.
                if inbox.isEmpty { onInbox() } else { onNextWaiting() }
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
        countPress(place, AskRowVerb.word(for: item.wire) == "Answer" ? "answer" : "open")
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
            underWay: DashboardDense.underWay(f.cards),
            landed: DashboardDense.landed(f.cards),
            face: { session in
                guard let (agent, bucket) = agents.row(session: session) else { return nil }
                return (Cast.character(for: agent), Cast.state(forBucket: bucket))
            },
            onCardVerb: { card, verb in
                press(card, verb,
                      place: card.column == "in_progress" ? "under_way_row" : "landed_row")
            },
            dispatchEnabled: f.snapshot.board.dispatchEnabled,
            limits: AnyView(UsageDialRow(client: client, place: .dashboard)),
            limitsTag: f.narrowed ? "all projects" : nil)
    }

    // MARK: - the bottom row: machine, using this Mac

    private func bottomRow(_ f: Figures) -> some View {
        // Too narrow for two thirds and one: the machine box takes its own
        // line, above who is using it.
        ViewThatFits(in: .horizontal) {
            DashThirds {
                machineBox(f)
                usingBox(f)
            }
            VStack(spacing: DashboardDense.rowGap) {
                machineBox(f)
                usingBox(f)
            }
        }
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
            .background(widthReader("using"))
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
            orgChart(side)
        }
        .clipped()
        .id("dash.map")
    }

    private func orgChart(_ side: CGFloat) -> some View {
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

    // MARK: - the road

    /// Where work waits, across the page (`docs/fleet-map-contract.md`, *The
    /// road*). Its cards are read again from the snapshot at each press.
    private func roadBox(_ f: Figures, _ road: WorkRoad.Road) -> some View {
        let agents = f.snapshot.agents
        let cards = Dictionary(f.cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let side = min(mapWidth > 0 ? mapWidth : 640, 900)
        return DashboardRoadBox(
            road: road, expanded: mapExpanded, side: $mapSide, chosen: $roadStage,
            face: { row in
                guard let card = cards[row.id] else { return nil }
                let session = card.column == "done" ? card.reviewSessionId : card.sessionId
                guard let (agent, bucket) = agents.row(session: session),
                      bucket != "finished" else { return nil }
                return (Cast.character(for: agent),
                        bucket == "waiting" ? .needsYou : bucket == "running" ? .working : .quiet)
            },
            verbs: { stage in
                guard stage != .tests else { return [] }
                var verbs = [LookVerb(id: "road-board", title: "Open the board", role: .plain) {
                    countRoad(stage.rawValue, "board", road)
                    onBoard()
                }]
                // The board's button asks about every project, so this one says so.
                let offered = ReviewMergeAll.ids(f.snapshot.board.cards).count
                if stage == .merge, offered > 0 {
                    verbs.insert(LookVerb(id: "road-merge-all",
                                          title: "Review & merge all \(offered)" + (f.narrowed ? " in every project" : ""),
                                          role: .main) {
                        countRoad(stage.rawValue, "review_merge_all", road)
                        onReviewMergeAll()
                    }, at: 0)
                }
                return verbs
            },
            rowVerb: { row in
                guard let card = cards[row.id],
                      let verb = DashboardDense.verb(
                        for: card, dispatchEnabled: f.snapshot.board.dispatchEnabled),
                      let words = Self.roadVerbs[verb] else { return nil }
                return LookVerb(id: "road-\(row.id)", title: words, role: .outlined) {
                    countRoad(verb == .answer ? "building" : verb == .reviewMerge ? "merge" : "queue",
                              "row_verb", road)
                    onCardVerb(card, verb)
                }
            },
            open: { row in
                countRoad(roadStage?.rawValue ?? "map", "card", road)
                // The panel reads the card again and says so when it has gone.
                if let card = cards[row.id] { onCardVerb(card, .refine) } else { onBoard() }
            },
            count: { stage, verb in countRoad(stage, verb, road) },
            onExpand: { mapExpanded.toggle() },
            team: AnyView(orgChart(mapExpanded ? side : mapWidth > 0 ? mapWidth : 640)))
            .id("dash.map")
    }

    /// The verbs a road row may carry; every other card only opens.
    private static let roadVerbs: [CardActionWeight.Verb: String] = [
        .answer: "Answer", .start: "Start", .reviewMerge: "Review & merge"]

    private func countRoad(_ stage: String, _ verb: String, _ road: WorkRoad.Road) {
        PanelAnalytics.track("work_road_pressed",
                             ["stage": stage, "verb": verb, "slow": road.slow == stage])
    }

    /// Who works, this Mac and today's spend: what the road leans on.
    private func gauges(_ f: Figures, _ proxy: ScrollViewProxy) -> some View {
        let running = f.shownLive.filter { $0.category == .running }
        // A reviewer or a merge helper works on a card too.
        let helping = Set(f.snapshot.board.cards.flatMap { [$0.reviewSessionId, $0.mergeFixSessionId] })
        let off = running.filter {
            f.snapshot.board.card(forSession: $0.agent.sessionId) == nil
                && !helping.contains($0.agent.sessionId)
        }.count
        let spend = DashboardRules.spend(f.snapshot.fleetFigures, section: f.snapshot.spend)
        let machine = DashboardRules.gauges(vitals: f.snapshot.vitals, power: f.snapshot.power)
        let cpu = machine.first { $0.label == "cpu" }
        let all: [DashboardGauge] = [
            DashboardGauge(name: "Agents working", value: "\(running.count)",
                           note: off > 0 ? "\(off) on no card" : running.isEmpty ? "" : "all on cards") {
                countPress("working_cell", "open")
                onTerminals()
            },
            DashboardGauge(name: "This Mac", value: cpu?.value ?? "No reading",
                           note: cpu == nil ? "" : "busy", warn: cpu?.hot ?? false) {
                countPress("machine_cell", "scroll")
                proxy.scrollTo("dash.machine", anchor: .top)
            },
            DashboardGauge(name: f.narrowed ? "Spend today, all projects" : "Spend today",
                           value: spend.empty ? "Not measured" : spend.value) {
                countPress("spend_cell", "open")
                onPage(.history)
            },
        ]
        return HStack(spacing: DashboardDense.rowGap) {
            ForEach(all.indices, id: \.self) { all[$0].frame(minWidth: DashboardGauge.minWidth) }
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

/// The machine panel's readings, one line each: the name, the hour as a line
/// and the newest figure. Two columns where each has `columnWidth`
/// (`MachineChartRules.columns`), else one, the left rows first. The line
/// gives way; the name and the figure are never cut.
struct MachineRows: View {
    static let sidePadding: CGFloat = 12
    static let gap: CGFloat = 8
    static let columnGap: CGFloat = 16
    static let columnWidth: CGFloat = 220
    static let rowSpacing: CGFloat = 3
    /// The least a figure is given: "7826 rpm" is 55.
    static let figureWidth: CGFloat = 56

    let series: [MachineChartRules.Series]

    static func labelText(_ text: String) -> some View {
        Text(text).font(Theme.mono(10)).foregroundStyle(Theme.dim).fixedSize()
    }

    static func valueText(_ text: String) -> some View {
        Text(text).font(Theme.mono(11, weight: .bold)).foregroundStyle(Theme.phosphorBright)
            .monospacedDigit().fixedSize()
    }

    var body: some View {
        let split = MachineChartRules.columns(series)
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .top, spacing: Self.columnGap) {
                column(split.left)
                    .frame(minWidth: Self.columnWidth, idealWidth: Self.columnWidth,
                           maxWidth: .infinity)
                column(split.right)
                    .frame(minWidth: Self.columnWidth, idealWidth: Self.columnWidth,
                           maxWidth: .infinity)
            }
            column(split.left + split.right)
        }
        .padding(.horizontal, Self.sidePadding).padding(.vertical, 8)
    }

    private func column(_ rows: [MachineChartRules.Series]) -> some View {
        VStack(spacing: Self.rowSpacing) {
            ForEach(rows, id: \.label) { MachineChart(series: $0) }
        }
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
                .frame(height: 22)
                .frame(minWidth: 0, maxWidth: .infinity)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(Theme.rule).frame(height: 1)
                }
            MachineRows.valueText(series.now)
                .frame(minWidth: MachineRows.figureWidth, alignment: .trailing)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(series.spoken) over the last hour, now \(series.now), \(series.note)")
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
