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
    /// Mission Control's own live sessions — its main terminal and the Comm
    /// tab's extra tabs — which `live` leaves out.
    var missions: [SectionRow] = []
    var onOpenItem: (InboxItem) -> Void
    var onOpenAgent: (SectionRow) -> Void
    var onBoard: () -> Void
    var onInbox: () -> Void
    var onTerminals: () -> Void
    var onPage: (PanelView.Tab) -> Void
    /// Opens the Terminals view on Mission Control's terminals.
    var onMission: () -> Void = {}
    /// The project rail's choice (`BoardPanelMirror.projectFilter`): empty
    /// is All. Read, never written — the rail is the one selector.
    var scope: Set<String> = []
    /// Every project the board knows, for `DashboardRules.scopeLabel`.
    var projectNames: [String] = []

    /// The last hour of machine readings, polled from
    /// `/api/vitals-history` while the dashboard is on screen.
    @State private var history = VitalsHistory()
    /// "show all" pressed on Decide now / the live fleet.
    @State private var inboxExpanded = false
    @State private var fleetExpanded = false

    private var snapshot: Snapshot { client.snapshot }

    /// Needs you and the live fleet under the rail's choice. `inbox` and
    /// `live` stay whole: the bar's count and the rail read them too.
    private var shownInbox: [InboxItem] { DashboardRules.scoped(inbox, selected: scope) }
    private var shownLive: [SectionRow] { DashboardRules.scoped(live, selected: scope) }

    /// The scope narrows the page: the boxes with no project dimension say
    /// they still cover every project.
    private var narrowed: Bool {
        DashboardRules.scopeLabel(selected: scope, allNames: projectNames) != "All projects"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                headline
                machine
                tiles
                // What needs a person and what is running share the left
                // column; Mission Control and the limits sit on the right.
                HStack(alignment: .top, spacing: 14) {
                    VStack(spacing: 14) {
                        decisions
                        fleet
                    }
                    .frame(minWidth: 0, maxWidth: .infinity)
                    VStack(spacing: 14) {
                        missionControl
                        limits
                    }
                    .frame(minWidth: 0, maxWidth: .infinity)
                }
                pipeline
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
    }

    // MARK: - headline: the live light

    private var headline: some View {
        HStack(spacing: 14) {
            LivePulse(state: DashboardRules.pulse(connected: client.connected,
                                                  working: working))
            Text(pulseWords)
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(client.connected ? Theme.phosphor : Theme.alarm)
            Spacer(minLength: 8)
            // The scope itself is named in the top bar's prompt
            // (`~/dashboard/` + `ProjectScopeLabel`), as on the board.
            if client.connected {
                lastChangeStamp
            }
        }
    }

    /// When the picture last changed, ticking its "ago" each second — a
    /// leaf clock, drawn only while the window can be seen.
    @ViewBuilder
    private var lastChangeStamp: some View {
        let stamp = snapshot.generatedAt
        if client.visible {
            TimelineView(Clocks.SecondHand()) { context in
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

    private var machine: some View {
        DashPanel(title: "machine · last hour", symbol: "waveform.path.ecg",
                  ink: Theme.phosphor, tag: narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil) {
            if MachineChartRules.collecting(history) {
                // Just restarted, or an older daemon with no history: the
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

    /// Sessions working, counted from the same rows the live-fleet panel
    /// lists — Mission Control and its tabs left out (`FleetFold.live`), so
    /// the tile and the list cannot disagree.
    /// The pulse's count stays fleet-wide — it is the connection's light.
    private var working: Int {
        DashboardRules.workingCount(live.map(\.category), helpers: live.map(\.agent.subagents))
    }

    /// The working tile's count: the scoped rows, so tile and list agree.
    private var scopedWorking: Int {
        DashboardRules.workingCount(shownLive.map(\.category),
                                    helpers: shownLive.map(\.agent.subagents))
    }

    private var pulseWords: String {
        guard client.connected else { return "offline — Dark Army is not answering" }
        let across = narrowed ? " across all projects" : ""
        return working > 0 ? "live · \(working) working" + across : "live · quiet" + across
    }

    // MARK: - headline figures

    /// All: today's store-wide counts, untouched. A scope: counted from the
    /// scoped cards the panel holds (`done=review`, so Done there means
    /// "awaiting review"), the Live cards taken off Done by id.
    private var stages: [DashboardRules.Stage] {
        let board = snapshot.board
        guard !scope.isEmpty else {
            return DashboardRules.stages(
                counts: board.counts.isEmpty
                    ? DashboardRules.columnCounts(board.cards.map(\.column)) : board.counts,
                openCounts: board.openCounts,
                working: working,
                deploy: board.deploy.projects.reduce(0) { $0 + $1.cards.count },
                live: board.live.cards.count,
                liveDone: board.live.doneRecorded)
        }
        let offDone = Set(board.live.offDone)
        let deployed = board.deploy.projects
            .filter { DashboardRules.inScope($0.project, selected: scope) }
        return DashboardRules.stages(
            counts: DashboardRules.scopedCounts(
                cards: board.cards.filter { !offDone.contains($0.id) }, selected: scope),
            openCounts: nil,
            working: scopedWorking,
            deploy: deployed.reduce(0) { $0 + $1.cards.count },
            live: board.live.cards
                .filter { DashboardRules.inScope($0.project, selected: scope) }.count)
    }

    private var tiles: some View {
        let spend = DashboardRules.spend(snapshot.fleetFigures, section: snapshot.spend)
        let done = stages.first { $0.column == "done" }?.count ?? 0
        let waiting = shownInbox.count
        let elsewhere = DashboardRules.elsewhere(total: inbox.count, shown: waiting)
        let idle = scope.isEmpty ? snapshot.counts.idle
            : shownLive.filter { $0.category == .sleeping }.count
        return HStack(alignment: .top, spacing: 10) {
            Tile(label: "needs you", value: "\(waiting)",
                 line: elsewhere ?? (waiting == 0 ? "nothing waiting" : "oldest first below"),
                 symbol: "bell",
                 // Amber while anything waits anywhere: a scope never makes
                 // a waiting person look calm.
                 tone: DashboardRules.tone(warn: !inbox.isEmpty, empty: inbox.isEmpty),
                 action: onInbox)
            Tile(label: "working", value: "\(scopedWorking)",
                 line: DashboardRules.workingLine(
                    helpers: scope.isEmpty ? snapshot.counts.subagents : nil, idle: idle),
                 symbol: "sparkles",
                 tone: DashboardRules.tone(warn: false, empty: scopedWorking == 0),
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

    private var decisions: some View {
        let items = shownInbox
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
    /// `Text` rides the second hand, and only while the window can be seen
    /// (`TimelineView` keeps firing behind a hidden one).
    @ViewBuilder
    private func waitClock(since: Double) -> some View {
        if client.visible {
            TimelineView(Clocks.SecondHand()) { context in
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
            TimelineView(Clocks.SecondHand()) { context in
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

    private var fleet: some View {
        let rows = shownLive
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
                            Spacer(minLength: 4)
                            estimate(for: row.agent)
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
    private func estimate(for agent: Agent) -> some View {
        if let est = snapshot.board.card(forSession: agent.sessionId)?.runEstimate {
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

    // MARK: - Mission Control (its own sessions, left out of the fleet)

    private var missionControl: some View {
        let mission = snapshot.mission
        return DashPanel(title: "mission control · "
                            + DashboardRules.missionCount(missions.count),
                         symbol: "dot.radiowaves.left.and.right", ink: Theme.phosphor,
                         tag: narrowed ? "all projects" : nil,
                         trailing: "open", onTrailing: onMission) {
            if missions.isEmpty {
                Text("No Mission Control is open.")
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
                    .accessibilityLabel("Mission Control \(tab), \(line)")
                }
            }
        }
    }

    // MARK: - budgets (the rail's usage band)

    private var limits: some View {
        DashPanel(title: "limits", symbol: "gauge.with.needle", ink: Theme.phosphor,
                  tag: narrowed ? "all projects" : nil,
                  trailing: nil, onTrailing: nil) {
            UsageRow(client: client).padding(12)
        }
    }

    // MARK: - pipeline

    private var pipeline: some View {
        DashPanel(title: "pipeline", symbol: "arrow.triangle.branch", ink: Theme.phosphor,
                  trailing: "board", onTrailing: onBoard) {
            HStack(alignment: .top, spacing: 8) {
                ForEach(stages, id: \.column) { stage in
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
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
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
            Divider()
            content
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
            .buttonStyle(AlarmOutline(color: Theme.phosphor, size: 10))
            .clickable()
    }
}
