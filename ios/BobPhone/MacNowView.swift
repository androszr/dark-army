import SwiftUI

/// What the Mac is doing: its machine line, who is using it and the local
/// model, behind Your Mac's first card.
struct MacNowView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    /// "Show all" pressed on the resources box.
    @State private var resourcesExpanded = false

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                machine
                resources
                localModel
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "What your Mac is doing")
        }, bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
    }

    /// Lead Agents' own live sessions, its main terminal first.
    static func missionRows(_ snapshot: Snapshot) -> [FleetView.Row] {
        let a = snapshot.agents
        let main = snapshot.mission.sessionId
        let tabs = snapshot.mission.tabs.map(\.sessionId)
        let rows = a.waiting.map { FleetView.Row(agent: $0, category: .waiting) }
            + a.running.map { FleetView.Row(agent: $0, category: .running) }
            + a.sleeping.map { FleetView.Row(agent: $0, category: .sleeping) }
        return rows.filter {
            CommRules.isMissionRow(sessionId: $0.agent.sessionId, originBy: $0.agent.originBy,
                                   missionSessionId: main, tabSessionIds: tabs)
        }
        .sorted { lhs, _ in lhs.agent.sessionId == main }
    }

    // MARK: - machine

    @ViewBuilder
    private var machine: some View {
        let power = MacPower.line(available: snapshot.power.available,
                                  present: snapshot.power.present,
                                  percent: snapshot.power.percent,
                                  source: snapshot.power.source,
                                  charge: snapshot.power.charge)
        let vitals = MacVitals.line(available: snapshot.vitals.available,
                                    cpuPct: snapshot.vitals.cpuPct,
                                    gpuPct: snapshot.vitals.gpuPct,
                                    ramPct: snapshot.vitals.ramPct,
                                    pingMs: snapshot.vitals.pingMs,
                                    online: snapshot.vitals.online)
        if power != nil || vitals != nil {
            LookCard {
                VStack(alignment: .leading, spacing: 4) {
                    if let vitals { fact(vitals, ink: Look.text) }
                    if let power { fact(power, ink: Look.muted) }
                }
            }
        }
    }

    private func fact(_ words: String, ink: LookColor) -> some View {
        Text(words)
            .lookFont(.detail)
            .monospacedDigit()
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func heading(_ words: String) -> some View {
        Text(words)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }

    // MARK: - resources: who is using the Mac

    /// Each session's share of the Mac's processor and its memory, heaviest
    /// first, named by its agent and card (`vitals.top`,
    /// `fleet_load.owner_rows`).
    @ViewBuilder
    private var resources: some View {
        let owners = snapshot.vitals.top
        if snapshot.vitals.available, !owners.isEmpty {
            let shown = Array(owners.prefix(resourcesExpanded ? owners.count : 5))
            let peak = max(1.0, owners.compactMap(\.rowPct).max() ?? 1.0)
            heading("Who is using it")
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    ForEach(shown) { owner in
                        resourceRow(owner, peak: peak)
                    }
                    if owners.count > 5 {
                        LookVerbButton(verb: LookVerb(
                            id: "show-all",
                            title: resourcesExpanded ? "Show fewer" : "Show all \(owners.count)",
                            role: .plain,
                            action: { resourcesExpanded.toggle() }), wide: true)
                    }
                }
            }
        }
    }

    /// A Lead Agents row on the resources list says which tab it is and what
    /// that tab is on.
    private func missionWhat(_ session: String) -> String {
        let mission = snapshot.mission
        let tab = DashboardRules.missionTab(
            sessionId: session, mainSessionId: mission.sessionId,
            mainName: mission.mainName, tabs: mission.tabs)
        let row = Self.missionRows(snapshot).first { $0.agent.sessionId == session }
        let line = row.map { DashboardRules.missionLine(title: $0.agent.name,
                                                        running: $0.category == .running) }
        return ["Lead Agents", tab, line].compactMap { $0 }.joined(separator: " · ")
    }

    private func name(_ agent: Agent) -> String {
        agent.nickname.isEmpty ? String(agent.sessionId.prefix(6)) : agent.nickname
    }

    private func doing(_ agent: Agent) -> String {
        if !agent.cardTitle.isEmpty { return agent.cardTitle }
        if !agent.name.isEmpty { return agent.name }
        return agent.currentTool.isEmpty ? "—" : agent.currentTool
    }

    private func resourceRow(_ owner: VitalsOwner, peak: Double) -> some View {
        let found = owner.isDarkArmy ? nil : snapshot.agents.row(session: owner.sessionId)
        let agent = found?.0
        let category = found.flatMap { Category(rawValue: $0.1) }
        let isMission = Self.missionRows(snapshot)
            .contains { $0.agent.sessionId == owner.sessionId }
        let who = owner.isDarkArmy ? "Dark Army"
            : agent.map(name) ?? String(owner.sessionId.prefix(6))
        // A review run is no card's own session: it is named by the card it
        // reviews (`review_session_id`), never by its long prompt.
        let card = owner.isDarkArmy ? nil
            : snapshot.board.card(forSession: owner.sessionId)
                ?? snapshot.board.cards.first { $0.reviewSessionId == owner.sessionId }
        let what = owner.isDarkArmy ? "itself · daemon, menu bar, panel"
            : isMission ? missionWhat(owner.sessionId)
            : [agent?.project ?? "", card?.title ?? agent.map(doing) ?? "session ended"]
                .filter { !$0.isEmpty }.joined(separator: " · ")
        let heavy = (owner.cpuPct ?? 0) >= 25
        return DecryptButton(action: {
            if let agent, let category { sheets.show(.agent(agent, category)) }
        }) {
            VStack(alignment: .leading, spacing: 4) {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                    Text(who)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text(VitalsOwner.cpuText(owner.rowPct))
                        .lookFont(.detail)
                        .monospacedDigit()
                        .foregroundStyle(heavy ? Look.warning : Look.text)
                    Text(VitalsOwner.ramText(owner.ramMb))
                        .lookFont(.detail)
                        .monospacedDigit()
                        .foregroundStyle(Look.muted)
                }
                Text(what)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                // Against the heaviest row: the biggest user is the full bar.
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Look.raised)
                        Capsule().fill(heavy ? Look.warning : Look.accent)
                            .frame(width: geo.size.width
                                   * CGFloat(min(1, (owner.rowPct ?? 0) / peak)))
                    }
                }
                .frame(height: 4)
            }
            .multilineTextAlignment(.leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(who), \(what): \(VitalsOwner.cpuText(owner.rowPct)) of one core, "
                            + "\(VitalsOwner.ramText(owner.ramMb)) of memory")
    }

    // MARK: - local model

    /// Ollama on the Mac: its state, the model loaded and today's and the
    /// month's figures — every sentence the Mac's (`LocalModelSection`).
    /// Absent where the Mac sends none; no Test speed button here (the Mac
    /// measures it).
    @ViewBuilder
    private var localModel: some View {
        let local = snapshot.localModel
        if !local.state.isEmpty {
            heading("Local model")
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    Text(local.headline)
                        .lookFont(.strong)
                        .foregroundStyle(local.state == "up" ? Look.text : Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    if !local.contextWarning.isEmpty {
                        fact(local.contextWarning, ink: Look.warning)
                    }
                    if !local.today.words.isEmpty { fact(local.today.words, ink: Look.muted) }
                    if !local.month.words.isEmpty { fact(local.month.words, ink: Look.muted) }
                    if !local.speedWords.isEmpty { fact(local.speedWords, ink: Look.muted) }
                    if !local.savingsNote.isEmpty {
                        fact("Money saved is " + local.savingsNote + ".", ink: Look.muted)
                    }
                }
                .accessibilityElement(children: .combine)
            }
        }
    }
}
