import SwiftUI

/// The words and figures the phone's dashboard and its pages draw, decided
/// off the snapshot alone. Foundation-only so the tests drive it without a screen.
enum DashboardRules {
    /// One pipeline stage: its column, its name, its count and its note.
    struct Stage: Equatable {
        let column: String
        let name: String
        let count: Int
        /// Amber: work is stuck here waiting on a person, or nothing is
        /// running while planned work waits.
        let warn: Bool
        let note: String
    }

    /// The board's counts by column from the cards themselves — the fallback
    /// for a board that publishes no `counts`. `ready` is Backlog's older id.
    static func columnCounts(_ columns: [String]) -> [String: Int] {
        var counts: [String: Int] = [:]
        for column in columns {
            counts[column == "ready" ? "backlog" : column, default: 0] += 1
        }
        return counts
    }

    /// Prep → Backlog → In progress → Done → Deploy, the panel's sentences.
    /// `working` is the fleet's working sessions: with no card running they
    /// are work off the board, not an idle pipeline.
    static func stages(counts: [String: Int], working: Int, deploy: Int = 0,
                       queued: Int = 0) -> [Stage] {
        func value(_ column: String) -> Int {
            if column == "backlog" { return counts["backlog"] ?? counts["ready"] ?? 0 }
            return counts[column] ?? 0
        }
        let prep = value("prep")
        let backlog = value("backlog")
        let running = value("in_progress")
        let done = value("done")
        let inProgress: (warn: Bool, note: String)
        if running > 0 {
            inProgress = (false, "assistants on cards")
        } else if working > 0 {
            inProgress = (false, working == 1 ? "1 session off the board"
                                              : "\(working) sessions off the board")
        } else if backlog > 0 {
            inProgress = (true, "idle while Backlog waits")
        } else {
            inProgress = (false, "nothing running")
        }
        return [
            Stage(column: "prep", name: "Prep", count: prep, warn: false,
                  note: "to refine into a plan"),
            Stage(column: "backlog", name: "Backlog", count: backlog, warn: false,
                  note: queued > 0 ? "planned, \(queued) of them queued"
                                  : "planned, ready to START"),
            Stage(column: "in_progress", name: "In progress", count: running,
                  warn: inProgress.warn, note: inProgress.note),
            Stage(column: "done", name: "Done", count: done, warn: done > 0,
                  note: done > 0 ? "awaiting your review" : "nothing to review"),
            Stage(column: "deploy", name: "Deploy", count: max(0, deploy), warn: false,
                  note: deploy > 0 ? "merged, not on the remote" : "nothing to push"),
        ]
    }

    /// The day's spend row: the Mac's own figure and what kind of figure it
    /// is. Nil where the Mac sends none.
    static func spendRow(_ spend: SpendSection) -> (title: String, detail: String)? {
        guard spend.available else { return nil }
        let title: String
        if let usd = spend.todayUsd {
            title = "Spend today, \(CostRules.dayMoney(usd))"
        } else {
            title = spend.counting ? "Spend today" : "Spend today, not priced"
        }
        return (title, spend.counting ? CostRules.stillCounting : CostRules.listPricesShort)
    }

    /// What a Lead Agents session is on: its title with the `[Lead]:`
    /// prefix taken off, else what its bucket says.
    static func missionLine(title: String, running: Bool) -> String {
        var text = title.trimmingCharacters(in: .whitespaces)
        for prefix in ["[Lead]:", "[Lead]", "[MC]:", "[MC]"] where text.hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
            break
        }
        // `LA Alpha: what it is on` (or a bare `LA Alpha`): the daemon's own
        // name for the tab (`mission.row_name`). The tab is shown beside the
        // line, so the face comes off; a bare one says nothing yet.
        if text.hasPrefix("LA ") {
            let rest = text.dropFirst(3)
            if let colon = rest.firstIndex(of: ":"), !rest[..<colon].contains(" ") {
                text = String(rest[rest.index(after: colon)...])
                    .trimmingCharacters(in: .whitespaces)
            } else if !rest.contains(" ") {
                text = ""
            }
        }
        if text.isEmpty || text == "Lead Agents" || text == "Lead Agents - Ready" {
            return running ? "working on a request" : "waiting for a message"
        }
        return text
    }

    /// The tab a Lead Agents session sits in: the main terminal (its
    /// given name, else "main"), or an extra tab (its name, else "tab N").
    static func missionTab(sessionId: String, mainSessionId: String,
                           mainName: String, tabs: [MissionTab]) -> String {
        if sessionId == mainSessionId { return mainName.isEmpty ? "main" : mainName }
        if let i = tabs.firstIndex(where: { $0.sessionId == sessionId }) {
            return tabs[i].name.isEmpty ? "tab \(i + 2)" : tabs[i].name
        }
        return "tab"
    }

    /// The Mac's one row: what is wrong with it, else that it is fine; nil
    /// where the Mac sends no figures.
    static func mac(online: Bool?, cpu: Int?, ram: Int?, battery: Int?,
                    source: String) -> (title: String, detail: String)? {
        guard online != nil || battery != nil else { return nil }
        let title: String
        if online == false {
            title = "Mac has no internet"
        } else if let battery, source == "battery", battery <= 20 {
            title = "Mac is on battery, \(battery)%"
        } else if (cpu ?? 0) >= 85 || (ram ?? 0) >= 90 {
            title = "Mac is busy"
        } else {
            title = "Mac is fine"
        }
        var parts: [String] = []
        switch source {
        case "ac": parts.append("Plugged in")
        case "battery": parts.append("On battery")
        default: break
        }
        if let cpu { parts.append("\(cpu)% busy") }
        return (title, parts.joined(separator: " · "))
    }
}

/// Whether the Mac is not answering, as the top bar reads it (`PillRule`):
/// the Dashboard and Needs you say it from this one place.
@MainActor
enum MacSilent {
    static func now(_ client: PhoneClient, at now: Date) -> Bool {
        let away = client.via == .relay
        let standing = LinkStanding.at(now, status: client.status,
                                       lastHeard: client.lastHeard, away: away)
        let state = PillRule.state(
            silent: standing != .fine, pictured: client.snapshot.generatedAt != 0,
            asOf: 0, needsYou: client.needsYouCount, unsent: 0, away: away,
            unpaired: client.status == .unpaired)
        if case .notAnswering = state { return true }
        return false
    }

    /// Which silence it is: a try that failed, or an answer that is slow.
    static func kind(_ client: PhoneClient) -> MacSilence {
        MacSilence.of(unreachable: client.status == .unreachable,
                      lastError: client.lastError)
    }
}

/// What is being retried, what happens to a press meanwhile, and Try now.
struct MacSilentCard: View {
    @ObservedObject var client: PhoneClient

    var body: some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ClockReader(clock: client.clock) {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text(retryWords(now: context.date))
                            .lookFont(.lead)
                            .monospacedDigit()
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Text(MacSilent.kind(client).sentence)
                    .lookFont(.detail)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text("You can still read everything below. An answer you press waits up to 15 minutes, then asks you to send it again.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                LookVerbButton(verb: LookVerb(
                    id: "try-now", title: "Try now", symbol: "arrow.clockwise",
                    role: .main,
                    action: {
                        PhoneAnalytics.shared.retryPressed()
                        Task { await client.refreshNow() }
                    }), wide: true)
            }
        }
    }

    private func retryWords(now: Date) -> String {
        guard let next = client.link.nextAttemptAt else { return "Trying now" }
        let left = Int(next.timeIntervalSince(now).rounded(.up))
        if left <= 0 { return "Trying now" }
        return left == 1 ? "Trying again in 1 second" : "Trying again in \(left) seconds"
    }
}

/// The phone's dashboard: the first tab, and the answer comes first
/// (`docs/phone-contract.md`, *The answer comes first*). One plain headline,
/// the longest-waiting ask with its buttons, the other entries as rows, then
/// who is working, the limits and the Mac.
///
/// It decides nothing and opens nothing its own way: an ask is pressed
/// through `AskPress`, a row opens through `PhoneInboxRoute`, a tab through
/// `PhoneRouter`. The full Needs you list is pushed on this tab's own stack.
/// The Board's project strip is pinned on top: the road and who is working
/// follow the choice. What waits for the person, the limits and the Mac never
/// do, so a waiting agent is never hidden.
struct DashboardView: View {
    @Environment(\.phoneSheets) private var sheets
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    @ObservedObject private var press = AskPress.shared
    /// Allow and Deny held behind Undo, keyed by request id.
    @ObservedObject private var verdicts = VerdictHold.shared
    /// The full Needs you list, pushed on this tab.
    @State private var showingInbox = false
    @State private var showingMac = false
    @State private var showingCosts = false
    @State private var quickOpen = false
    /// The stage of the road pressed open, in a sheet of its own; and the
    /// card pressed there, opened once that sheet has gone.
    @State private var roadStage: WorkRoad.Stage?
    @State private var roadCard: BoardCard?
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var lookOptions
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// Rows shown under the lead ask before the list is pushed instead.
    private static let rowCap = 5

    private var snapshot: Snapshot { client.snapshot }

    var body: some View {
        // Read once a body and handed down, never inside a filter's closure.
        let active = Self.shownProject(choice, board: snapshot.board)
        return VStack(spacing: 0) {
            projectStrip(active: active)
            ScrollView {
                ClockReader(clock: client.clock) {
                    TimelineView(.periodic(from: .now, by: 5)) { context in
                        content(now: context.date, active: active)
                    }
                }
                .padding(Look.Size.edge)
                // The column is the screen's width, never its widest row's: a
                // vertical ScrollView sizes a VStack to its widest child and
                // centres it, so one row too wide for the phone pushed the whole
                // page off the left edge and left a gap on the right.
                .containerRelativeFrame(.horizontal, alignment: .leading)
            }
            // A wider frame once must not leave a sideways offset behind.
            .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
            // The pull every other tab has: one fresh poll of the Mac.
            .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        }
        .background(Look.canvas)
        .navigationDestination(isPresented: $showingInbox) {
            NeedsYouView(client: client)
        }
        .navigationDestination(isPresented: $showingMac) {
            YourMacView(client: client, part: .constant(nil), reports: true)
        }
        .navigationDestination(isPresented: $showingCosts) {
            CostsView(client: client)
        }
        .navigationDestination(isPresented: $quickOpen) {
            QuickDecisionsView(client: client)
        }
        .sheet(item: $roadStage, onDismiss: {
            guard let card = roadCard else { return }
            roadCard = nil
            sheets?.show(.card(card))
        }) { stage in
            RoadStageSheet(stage: stage, client: client, project: active,
                           onCard: { card in
                roadCard = card
                roadStage = nil
            }, onBoard: {
                roadStage = nil
                PhoneRouter.shared.go(.board)
            })
        }
        .onChange(of: snapshot.permissions.map(\.requestId)) { _, ids in
            verdicts.keep(only: ids)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Dashboard")
    }

    // MARK: - the project switch

    /// The project the page narrows to. All with no usable board, where no
    /// strip is drawn to switch back; the stored choice is kept.
    static func shownProject(_ choice: PhoneProjectChoice, board: Board) -> String {
        board.available ? choice.active(board: board) : ""
    }

    /// The Board's own strip, outside the scroll and the five-second clock. It
    /// counts live agents, and is never dimmed with an old picture.
    @ViewBuilder
    private func projectStrip(active: String) -> some View {
        let board = snapshot.board
        let names = choice.names(board: board)
        if board.available && (!names.isEmpty || !active.isEmpty) {
            let surface = PhoneTab.dashboard.rawValue
            let live = Self.rows(snapshot, project: "")
            let leads = Set(MacNowView.missionRows(snapshot).map(\.agent.sessionId))
            PhoneProjectStrip(names: names, active: active,
                              total: live.count,
                              counts: BoardProjects.counts(live
                                  .filter { !leads.contains($0.agent.sessionId) }
                                  .map(\.agent.project)),
                              live: snapshot.projectChipFacts,
                              noun: (one: "agent", many: "agents"),
                              addable: PhoneProjectShow.addable(board: board, choice: choice),
                              onShow: PhoneProjectShow.onShow(board: board, client: client,
                                                              choice: choice, surface: surface),
                              onHide: PhoneProjectShow.onHide(board: board, client: client,
                                                              choice: choice, surface: surface),
                              surface: surface,
                              pinned: true,
                              press: { press in
                                  noteProjectPress(press, active: active)
                                  choice.handle(press, on: .dashboard)
                              })
            .background(Look.canvas)
        }
    }

    /// A chip tap that changes the project is counted: one or ALL, never a name.
    private func noteProjectPress(_ press: ProjectChipFacts.Press, active: String) {
        guard case .choose(let name) = press, name != active else { return }
        PhoneAnalytics.shared.dashboardProjectChosen(scope: name.isEmpty ? "all" : "one")
    }

    private func content(now: Date, active: String) -> some View {
        let silent = MacSilent.now(client, at: now)
        let count = press.waitingCount(client)
        let increased = contrast == .increased || lookOptions.moreContrast
        let opacity = silent && !increased ? (scheme == .dark ? 0.8 : 0.9) : 1.0
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            Text(AskRules.headline(count: count, offline: silent,
                                   slow: MacSilent.kind(client) == .slow))
                .lookFont(.headline)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if !active.isEmpty { caption("Across all projects") }
            if silent { MacSilentCard(client: client) }
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                PhoneSpeedUpStrip(client: client)
                asks(now: now)
                decide(waiting: count)
                road(now: now, project: active)
                workingNow(project: active)
                if !active.isEmpty { caption("The whole Mac, all projects") }
                rows
            }
            .opacity(opacity)
        }
    }

    private func caption(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - what waits

    /// Pressed asks first (held, or sent and not confirmed), then the one
    /// waiting longest with its buttons, then the rest as rows in list order.
    @ViewBuilder
    private func asks(now: Date) -> some View {
        let listed = client.decisionItems.filter { !press.isHidden($0, client: client) }
        let pressed = listed.filter {
            if case .open = press.state($0, client: client) { return false }
            return AskPress.shape($0, snapshot: snapshot) != .row
        }
        let open = listed.filter { item in !pressed.contains { $0.id == item.id } }
        let lead = AskRules.lead(open) { AskPress.shape($0, snapshot: snapshot) }
        let others = open.filter { $0.id != lead?.id }
        ForEach(pressed + (lead.map { [$0] } ?? [])) { item in
            AskCard(item: item, client: client, press: press,
                    open: PhoneInboxRoute.opens(item, snapshot: snapshot)
                        ? { openItem(item) } : nil)
        }
        if !others.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(others.prefix(Self.rowCap))) { item in
                        AskRow(item: item, client: client,
                               opens: PhoneInboxRoute.opens(item, snapshot: snapshot)
                                   ? { openItem(item) } : nil)
                    }
                    if others.count > Self.rowCap {
                        LookRow(symbol: "list.bullet", title: "All in Needs you",
                                detail: "", opens: { showingInbox = true })
                    }
                }
            }
        }
    }

    private func openItem(_ item: PhoneInboxItem) {
        guard let sheets else { return }
        PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets,
                             choice: choice, on: .dashboard)
    }

    /// The way into Quick decisions while nothing waits.
    @ViewBuilder
    private func decide(waiting: Int) -> some View {
        if waiting == 0 {
            let items = QuickDecisions.items(board: snapshot.board, needsYouIds: [])
            let done = items.filter { $0.group == .done }.count
            let title = AskRules.decideTitle(done: done, planned: items.count - done)
            if !title.isEmpty {
                LookCard {
                    LookRow(symbol: "rectangle.stack", title: title, detail: "",
                            opens: { quickOpen = true })
                }
            }
        }
    }

    // MARK: - the road

    /// Where work waits, top to bottom (`docs/fleet-map-contract.md`, *The
    /// road*). Unlike the asks it follows the project choice: it is about the
    /// work, and a chosen project's pile would drown in the others'.
    @ViewBuilder
    private func road(now: Date, project: String) -> some View {
        if let road = RoadStageSheet.road(snapshot, project: project) {
            LookCard {
                WorkRoadView(road: road, now: now.timeIntervalSince1970, chosen: nil,
                             mayStandWide: false,
                             face: { RoadStageSheet.face($0, in: snapshot) }) { roadStage = $0 }
            }
        }
    }

    // MARK: - working now

    /// Who the page calls live under a choice, newest first. Under All: the
    /// fleet (`FleetView.rows`' rule) plus the Team agents' own, each session
    /// once, so they and their helpers count as working. Under a project:
    /// that project's rows, and no Team agent, which belongs to none.
    static func rows(_ snapshot: Snapshot, project: String) -> [FleetView.Row] {
        let live = FleetView.rows(snapshot: snapshot).filter {
            $0.category == .waiting || $0.category == .running || $0.category == .sleeping
        }
        .sorted { ($0.agent.startedAt ?? 0) > ($1.agent.startedAt ?? 0) }
        let mission = MacNowView.missionRows(snapshot)
        guard project.isEmpty else {
            let leads = Set(mission.map(\.agent.sessionId))
            return live.filter {
                !leads.contains($0.agent.sessionId)
                    && BoardProjects.matches(project: $0.agent.project, active: project)
            }
        }
        let seen = Set(live.map(\.agent.sessionId))
        return live + mission.filter { !seen.contains($0.agent.sessionId) }
    }

    /// Working agents plus their helpers — the one working number
    /// (`Counts.workingWithHelpers`), for a list of rows.
    private func workingCount(_ rows: [FleetView.Row]) -> Int {
        rows.filter { $0.category == .running }.count
            + rows.reduce(0) { $0 + max(0, $1.agent.subagents) }
    }

    @ViewBuilder
    private func workingNow(project: String) -> some View {
        let live = Self.rows(snapshot, project: project)
        if live.isEmpty && !project.isEmpty {
            caption("No agent in \(project) right now")
        }
        if !live.isEmpty {
            let faces = Array(live.filter { $0.category == .running }.prefix(4))
            let working = workingCount(live)
            let resting = live.filter { $0.category == .sleeping }.count
            HStack(alignment: .firstTextBaseline) {
                Text("Working now")
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                DecryptButton(action: { PhoneRouter.shared.go(.fleet) }) {
                    Text("All \(live.count)")
                        .lookFont(.strong)
                        .foregroundStyle(Look.accent)
                        .frame(minWidth: Look.Size.target, minHeight: Look.Size.target,
                               alignment: .trailing)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("All \(live.count) agents")
            }
            DecryptButton(action: { PhoneRouter.shared.go(.fleet) }) {
                LookCard {
                    AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize,
                                  spacing: 8) {
                        if !faces.isEmpty {
                            HStack(spacing: 8) {
                                ForEach(faces, id: \.agent.sessionId) { row in
                                    LookFace(slug: Cast.character(for: row.agent),
                                             state: .working)
                                }
                            }
                            .accessibilityHidden(true)
                        }
                        VStack(alignment: .trailing, spacing: 1) {
                            Text("\(working) working")
                                .lookFont(.strong)
                                .foregroundStyle(Look.text)
                            Text("\(resting) resting")
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                        }
                        .frame(maxWidth: .infinity, alignment: .trailing)
                    }
                }
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityHint("Opens Agents")
        }
    }

    // MARK: - limits and the Mac

    private var limitsLine: String {
        var providers: [String] = []
        for bar in client.usage where !providers.contains(bar.provider) {
            providers.append(bar.provider)
        }
        return providers.compactMap { provider in
            let bars = client.usage.filter {
                $0.provider == provider && ComposerUsageRule.isMainAccount($0)
            }
            guard let percent = UsageWords.headline(bars)?.percent else { return nil }
            return "\(PhoneProviderMark.label(for: provider)) \(Int(percent))%"
        }
        .joined(separator: " · ")
    }

    private var rows: some View {
        let limits = limitsLine
        let vitals = snapshot.vitals
        let power = snapshot.power
        let mac = DashboardRules.mac(
            online: vitals.available ? vitals.online : nil,
            cpu: vitals.available ? vitals.cpuPct : nil,
            ram: vitals.available ? vitals.ramPct : nil,
            battery: power.available && power.present ? power.percent : nil,
            source: power.available && power.present ? power.source : "")
        return LookCard {
            VStack(alignment: .leading, spacing: 0) {
                LookRow(symbol: "gauge.with.needle",
                        title: UsageWords.paceTitle(client.usage),
                        detail: limits.isEmpty ? "No limit has been read yet." : limits,
                        opens: { PhoneRouter.shared.openUsage(on: .dashboard) })
                if let spend = DashboardRules.spendRow(snapshot.spend) {
                    LookRow(symbol: "dollarsign", title: spend.title, detail: spend.detail,
                            opens: snapshot.board.costsSupported
                                ? { showingCosts = true } : nil)
                }
                if let mac {
                    LookRow(symbol: "desktopcomputer", title: mac.title, detail: mac.detail,
                            opens: { showingMac = true },
                            tone: mac.title == "Mac is fine" ? .good : .warning)
                } else if !snapshot.localModel.state.isEmpty {
                    LookRow(symbol: "desktopcomputer", title: "Your Mac",
                            detail: snapshot.localModel.headline,
                            opens: { showingMac = true })
                }
            }
        }
    }
}

/// One stage of the road: why work waits there and its cards. It opens cards
/// and the Board; the verbs are theirs.
struct RoadStageSheet: View {
    let stage: WorkRoad.Stage
    @ObservedObject var client: PhoneClient
    let project: String
    let onCard: (BoardCard) -> Void
    let onBoard: () -> Void
    /// A pressed card is being read from the Mac.
    @State private var reading = false

    static func road(_ snapshot: Snapshot, project: String) -> WorkRoad.Road? {
        WorkRoad.joined(snapshot.workRoad, selected: project.isEmpty ? [] : [project])
    }

    /// Who stands at a card: its builder, or once it is finished its reviewer.
    static func face(_ row: WorkRoad.Row, in snapshot: Snapshot) -> WorkRoadView.Face? {
        guard let card = snapshot.board.cards.first(where: { $0.id == row.id }),
              let (agent, bucket) = snapshot.agents.row(
                session: card.column == "done" ? card.reviewSessionId : card.sessionId),
              bucket != "finished" else { return nil }
        return (Cast.character(for: agent),
                bucket == "waiting" ? .needsYou : bucket == "running" ? .working : .quiet)
    }

    var body: some View {
        ScrollView {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                if let road = Self.road(client.snapshot, project: project) {
                    WorkRoadDetail(
                        stage: stage, road: road, now: context.date.timeIntervalSince1970,
                        verbs: stage == .tests ? [] : [
                            LookVerb(id: "road-board", title: "Open the Board",
                                     role: .plain, action: onBoard)],
                        face: { Self.face($0, in: client.snapshot) },
                        rowVerb: { _ in nil },
                        open: { row in
                            // Read again at the press. An older finished card
                            // is not in the phone's picture: the Mac has it.
                            if let card = client.snapshot.board.cards.first(where: { $0.id == row.id }) {
                                onCard(card)
                            } else if !reading {
                                reading = true
                                Task {
                                    let card = await client.fetchCard(row.id)?.card
                                    reading = false
                                    if let card, card.id == row.id { onCard(card) } else { onBoard() }
                                }
                            }
                        })
                }
            }
            .padding(Look.Size.edge)
            .padding(.top, Look.Size.gap)
        }
        .onAppear { PhoneAnalytics.shared.pushOverlay("road_stage") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("road_stage") }
        .lookSheet()
    }
}
