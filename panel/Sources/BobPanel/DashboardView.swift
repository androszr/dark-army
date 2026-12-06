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
    var onOpenItem: (InboxItem) -> Void
    var onOpenAgent: (SectionRow) -> Void
    var onBoard: () -> Void
    var onInbox: () -> Void
    var onTerminals: () -> Void
    var onPage: (PanelView.Tab) -> Void

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                headline
                tiles
                HStack(alignment: .top, spacing: 14) {
                    decisions
                        .frame(minWidth: 0, maxWidth: .infinity)
                    VStack(spacing: 14) {
                        fleet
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
    }

    // MARK: - headline: the live light and the machine

    private var headline: some View {
        HStack(spacing: 14) {
            LivePulse(state: DashboardRules.pulse(connected: client.connected,
                                                  working: snapshot.counts.working))
            Text(pulseWords)
                .font(Theme.mono(12, weight: .semibold))
                .foregroundStyle(client.connected ? Theme.phosphor : Theme.alarm)
            Spacer(minLength: 8)
            MachineStrip(gauges: DashboardRules.gauges(vitals: snapshot.vitals,
                                                       power: snapshot.power))
        }
    }

    private var pulseWords: String {
        guard client.connected else { return "offline — Dark Army is not answering" }
        let working = snapshot.counts.working
        return working > 0 ? "live · \(working) working" : "live · quiet"
    }

    // MARK: - headline figures

    private var tiles: some View {
        let spend = DashboardRules.spend(snapshot.fleetFigures)
        let stages = DashboardRules.stages(columns: snapshot.board.cards.map(\.column))
        let done = stages.first { $0.column == "done" }?.count ?? 0
        return HStack(spacing: 10) {
            Tile(label: "needs you", value: "\(inbox.count)",
                 line: inbox.isEmpty ? "nothing waiting" : "oldest first below",
                 warn: !inbox.isEmpty, action: onInbox)
            Tile(label: "working", value: "\(snapshot.counts.working)",
                 line: "\(snapshot.counts.subagents) helpers · \(snapshot.counts.idle) idle",
                 warn: false, action: { onPage(.agents) })
            Tile(label: "to review", value: "\(done)",
                 line: "finished cards in Done", warn: done > 0, action: onBoard)
            Tile(label: "spend today", value: spend.value, line: spend.line,
                 warn: false, action: { onPage(.history) })
        }
    }

    // MARK: - decide now (the Inbox tab, wide)

    private var decisions: some View {
        DashPanel(title: "decide now", ink: inbox.isEmpty ? Theme.phosphor : Theme.amber,
              trailing: "open inbox", onTrailing: onInbox) {
            if inbox.isEmpty {
                Text("Nothing is waiting on you.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .padding(12)
            } else {
                ForEach(inbox.prefix(8)) { item in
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
                            Text("open ↗").font(Theme.mono(10)).foregroundStyle(Theme.phosphor)
                        }
                        .padding(.horizontal, 12).padding(.vertical, 7)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("Open \(item.title)")
                    Divider()
                }
                if inbox.count > 8 {
                    Text("+ \(inbox.count - 8) more in Inbox")
                        .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                        .padding(12)
                }
            }
        }
    }

    // MARK: - live fleet (the Agents tab, all projects)

    private var fleet: some View {
        DashPanel(title: "live fleet", ink: Theme.phosphor,
              trailing: "terminals", onTrailing: onTerminals) {
            if live.isEmpty {
                Text("No session is running.")
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    .padding(12)
            } else {
                ForEach(live.prefix(10)) { row in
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
                    .accessibilityLabel("\(name(row.agent)), \(doing(row.agent))")
                }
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

    // MARK: - budgets (the rail's usage band)

    private var limits: some View {
        DashPanel(title: "limits", ink: Theme.phosphor, trailing: nil, onTrailing: nil) {
            UsageRow(client: client).padding(12)
        }
    }

    // MARK: - pipeline

    private var pipeline: some View {
        let stages = DashboardRules.stages(columns: snapshot.board.cards.map(\.column))
        return DashPanel(title: "pipeline", ink: Theme.phosphor,
                     trailing: "board", onTrailing: onBoard) {
            HStack(spacing: 8) {
                ForEach(stages, id: \.column) { stage in
                    Button(action: onBoard) {
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(stage.name).font(Theme.prose(12, weight: .semibold))
                                    .foregroundStyle(Theme.phosphorBright)
                                Spacer()
                                Text("\(stage.count)").font(Theme.mono(20, weight: .bold))
                                    .foregroundStyle(stage.warn ? Theme.amber : Theme.phosphorBright)
                            }
                            Text(stage.note).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                                .lineLimit(1)
                        }
                        .padding(10)
                        .background(RoundedRectangle(cornerRadius: Theme.corner)
                            .stroke(stage.warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel("\(stage.name), \(stage.count), \(stage.note)")
                }
            }
            .padding(12)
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
    let warn: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 3) {
                Text(label.uppercased()).font(Theme.mono(9, weight: .semibold))
                    .foregroundStyle(warn ? Theme.amber : Theme.dim)
                Text(value).font(Theme.mono(26, weight: .bold))
                    .foregroundStyle(warn ? Theme.amber : Theme.phosphorBright)
                    .monospacedDigit()
                    .contentTransition(.numericText())
                Text(line).font(Theme.mono(10)).foregroundStyle(Theme.dim).lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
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

private struct DashPanel<Content: View>: View {
    let title: String
    let ink: Color
    let trailing: String?
    let onTrailing: (() -> Void)?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("> " + title).font(Theme.mono(12, weight: .bold)).foregroundStyle(ink)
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
