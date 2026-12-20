import SwiftUI

/// The words and figures the phone's dashboard draws, decided off the
/// snapshot alone — the panel's `DashboardRules`, cut to what the phone's
/// picture carries (no machine history, no open-project counts, no Live
/// group). Foundation-only so the tests drive it without a screen.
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
    static func stages(counts: [String: Int], working: Int, deploy: Int = 0) -> [Stage] {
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
                  note: "planned, ready to START"),
            Stage(column: "in_progress", name: "In progress", count: running,
                  warn: inProgress.warn, note: inProgress.note),
            Stage(column: "done", name: "Done", count: done, warn: done > 0,
                  note: done > 0 ? "awaiting your review" : "nothing to review"),
            Stage(column: "deploy", name: "Deploy", count: max(0, deploy), warn: false,
                  note: deploy > 0 ? "merged, not on the remote" : "nothing to push"),
        ]
    }

    /// Whether a thing of `project` is shown under the shared project
    /// choice: `""` (ALL) shows everything.
    static func inScope(_ project: String, chosen: String) -> Bool {
        chosen.isEmpty || project == chosen
    }

    /// The resources rows under the shared project choice, order kept: every
    /// row under ALL; under one project only its own sessions. Dark Army
    /// itself and Mission Control are nobody's project, so a choice drops
    /// them — the working tile's rule. `projects` maps a session to its
    /// agent's project; a session it lacks has ended and belongs to none.
    static func scopedOwners(_ owners: [VitalsOwner], chosen: String,
                             projects: [String: String],
                             missions: Set<String>) -> [VitalsOwner] {
        guard !chosen.isEmpty else { return owners }
        return owners.filter { owner in
            !owner.isDarkArmy && !missions.contains(owner.sessionId)
                && projects[owner.sessionId] == chosen
        }
    }

    /// The line under a narrowed Decide now: how many wait outside the
    /// choice. Nil when none do — nothing waiting is ever hidden silently.
    static func elsewhere(total: Int, shown: Int) -> String? {
        let hidden = total - shown
        guard hidden > 0 else { return nil }
        return hidden == 1 ? "1 more waiting in another project"
                           : "\(hidden) more waiting in other projects"
    }

    /// How many rows to draw and how many are left over.
    static func shown(count: Int, cap: Int) -> (rows: Int, more: Int) {
        let total = max(0, count)
        return total <= cap ? (total, 0) : (max(0, cap), total - max(0, cap))
    }

    /// The headline's words.
    static func pulseWords(connected: Bool, working: Int, narrowed: Bool) -> String {
        guard connected else { return "offline — the Mac is not answering" }
        let across = narrowed ? " · all projects" : ""
        return (working > 0 ? "live · \(working) working" : "live · quiet") + across
    }

    /// The working tile's line: "1 helper · 2 idle". `helpers` nil drops
    /// that half: the helper count has no project on the wire.
    static func workingLine(helpers: Int?, idle: Int) -> String {
        guard let helpers else { return "\(idle) idle" }
        guard helpers > 0 else { return "\(idle) idle" }
        return (helpers == 1 ? "incl. 1 helper" : "incl. \(helpers) helpers") + " · \(idle) idle"
    }

    /// The working tile's line with Mission Control in it: "incl. 1 MC ·
    /// 3 helpers · 1 idle". `missions` is Mission Control's working sessions,
    /// `helpers` every counted row's live subagents (the fleet's and
    /// Mission Control's); a zero half is left out.
    static func workingLine(missions: Int, helpers: Int, idle: Int) -> String {
        var parts: [String] = []
        if missions > 0 { parts.append("\(missions) MC") }
        if helpers > 0 { parts.append(helpers == 1 ? "1 helper" : "\(helpers) helpers") }
        let lead = parts.isEmpty ? "" : "incl. " + parts.joined(separator: " · ") + " · "
        return lead + "\(max(0, idle)) idle"
    }

    /// The spend tile: the live fleet's cost, its burn rate when said.
    static func spend(_ figures: FleetFigures) -> (value: String, line: String) {
        let value = figures.costUsd.map { String(format: "$%.2f", $0) } ?? "—"
        var line = figures.costUsd == nil ? "not measured yet" : "live sessions"
        if let rate = figures.costUsdHour { line = String(format: "$%.0f/h now", rate) }
        return (value, line)
    }

    /// The Mission Control box's heading count.
    static func missionCount(_ n: Int) -> String {
        n == 0 ? "none open" : "\(n) active"
    }

    /// What a Mission Control session is on: its title with the `[MC]:`
    /// prefix taken off, else what its bucket says.
    static func missionLine(title: String, running: Bool) -> String {
        var text = title.trimmingCharacters(in: .whitespaces)
        for prefix in ["[MC]:", "[MC]"] where text.hasPrefix(prefix) {
            text = String(text.dropFirst(prefix.count)).trimmingCharacters(in: .whitespaces)
            break
        }
        if text.isEmpty || text == "Mission Control" || text == "Mission Control - Ready" {
            return running ? "working on a request" : "waiting for a message"
        }
        return text
    }

    /// The tab a Mission Control session sits in: the main terminal (its
    /// given name, else "main"), or an extra tab (its name, else "tab N").
    static func missionTab(sessionId: String, mainSessionId: String,
                           mainName: String, tabs: [MissionTab]) -> String {
        if sessionId == mainSessionId { return mainName.isEmpty ? "main" : mainName }
        if let i = tabs.firstIndex(where: { $0.sessionId == sessionId }) {
            return tabs[i].name.isEmpty ? "tab \(i + 2)" : tabs[i].name
        }
        return "tab"
    }

    /// When the picture last changed, "last change 14:03 · 12s ago".
    /// Worded *last change*, never *updated*: a quiet Mac sends no frame.
    static func lastChange(generatedAt: Double, now: Double,
                           timeZone: TimeZone = .current) -> String? {
        guard generatedAt > 0 else { return nil }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.timeZone = timeZone
        format.dateFormat = "HH:mm:ss"
        let stamp = format.string(from: Date(timeIntervalSince1970: generatedAt))
        return "last change \(stamp) · " + FleetAge.text(startedAt: generatedAt, now: now) + " ago"
    }
}

/// The phone's dashboard: the first tab, the centre of the app and its
/// gateway — the panel's dashboard on a phone's width. What needs a decision,
/// the live fleet, Mission Control, the limits, the pipeline and a jump to
/// every other place, each box a door to where it is handled.
///
/// It decides nothing (`DashboardRules`) and opens nothing its own way: a
/// decision opens through `PhoneInboxRoute`, an agent through the sheet
/// router, a tab through `PhoneRouter`, a Menu section through its own deep
/// link. The full Needs you list is pushed on this tab's own stack.
struct DashboardView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    /// The tab root's identity bar, drawn as this page's first row so it
    /// scrolls away with the page instead of pinning over it.
    @Environment(\.phoneScrollingBrandBar) private var brandBar

    /// The full Needs you list, pushed on this tab.
    @State private var showingInbox = false
    /// "show all" pressed on the resources box.
    @State private var resourcesExpanded = false

    private var snapshot: Snapshot { client.snapshot }
    private var connected: Bool { client.status == .live }
    /// The shared project choice, `""` for ALL.
    private var chosen: String { choice.active(board: snapshot.board) }
    private var narrowed: Bool { !chosen.isEmpty }

    private var columns: [GridItem] {
        Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top), count: 2)
    }

    var body: some View {
        // Each list once per body.
        let inbox = snapshot.decisionItems
        let shownInbox = inbox.filter { DashboardRules.inScope($0.project, chosen: chosen) }
        let live = liveRows
        let shownLive = live.filter { DashboardRules.inScope($0.agent.project, chosen: chosen) }
        ScrollView {
          VStack(spacing: 0) {
            if let brandBar { brandBar }
            VStack(alignment: .leading, spacing: 14) {
                if client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                }
                PromptLine(path: narrowed ? "~/dashboard/\(chosen)" : "~/dashboard")
                // The Board's and Fleet's strip: the one shared choice, so a
                // project picked here is the project on every tab. `ALL`
                // stays pressable while a choice is up, even one with no
                // names listed (Fleet's rule).
                if !projects.isEmpty || narrowed {
                    projectStrip(live: live)
                }
                headline(working: workingCount(withMission(live)))
                machine
                resources
                tiles(inbox: inbox, shownInbox: shownInbox, shownLive: shownLive)
                decisions(inbox: inbox, shown: shownInbox)
                fleet(all: live, shown: shownLive)
                missionControl
                limits
                localModelBox
                pipeline(shownLive: shownLive)
                jumps
            }
            .padding(14)
            // The column is the screen's width, never its widest row's: a
            // vertical ScrollView sizes a VStack to its widest child and
            // centres it, so one row too wide for the phone pushed the whole
            // page off the left edge and left a gap on the right.
            .containerRelativeFrame(.horizontal, alignment: .leading)
          }
        }
        // A wider frame once must not leave a sideways offset behind.
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        // The pull every other tab has: one fresh poll of the Mac.
        .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
        .tint(Theme.phosphor)
        .background(Theme.bg)
        .navigationDestination(isPresented: $showingInbox) {
            NeedsYouView(client: client)
                .background(Theme.bg)
                .navigationTitle("needs you")
                .toolbar(.visible, for: .navigationBar)
                .toolbarBackground(Theme.bar, for: .navigationBar)
                .toolbarBackground(.visible, for: .navigationBar)
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Dashboard")
    }

    // MARK: - the project strip

    /// The board's open projects, the names every tab's strip shows.
    private var projects: [String] { choice.names(board: snapshot.board) }

    /// The shared strip (`PhoneProjectStrip`), fed the live fleet's facts as
    /// Fleet feeds it: live agents per project. A second press on the chosen
    /// chip pushes that project's screen on this tab's own stack.
    private func projectStrip(live: [FleetView.Row]) -> some View {
        var counts: [String: Int] = [:]
        for row in live { counts[row.agent.project, default: 0] += 1 }
        return PhoneProjectStrip(names: projects, active: chosen,
                                 total: live.count, counts: counts,
                                 live: snapshot.projectChipFacts,
                                 noun: (one: "agent", many: "agents"),
                                 addable: PhoneProjectShow.addable(board: snapshot.board,
                                                                   choice: choice),
                                 onShow: PhoneProjectShow.onShow(
                                    board: snapshot.board, client: client, choice: choice,
                                    surface: PhoneTab.dashboard.rawValue),
                                 onHide: PhoneProjectShow.onHide(
                                    board: snapshot.board, client: client, choice: choice,
                                    surface: PhoneTab.dashboard.rawValue),
                                 surface: PhoneTab.dashboard.rawValue,
                                 press: { choice.handle($0, on: .dashboard) })
    }

    // MARK: - the rows

    /// The live fleet, Mission Control left out (`FleetView.rows`' rule).
    private var liveRows: [FleetView.Row] {
        FleetView.rows(snapshot: snapshot).filter {
            $0.category == .waiting || $0.category == .running || $0.category == .sleeping
        }
        .sorted { ($0.agent.startedAt ?? 0) > ($1.agent.startedAt ?? 0) }
    }

    /// Mission Control's own live sessions, its main terminal first.
    private var missionRows: [FleetView.Row] {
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

    /// Working agents plus their helpers — the one working number
    /// (`Counts.workingWithHelpers`), for a scoped list of rows.
    private func workingCount(_ rows: [FleetView.Row]) -> Int {
        rows.filter { $0.category == .running }.count
            + rows.reduce(0) { $0 + max(0, $1.agent.subagents) }
    }

    /// The fleet rows plus Mission Control's own, each session once: a
    /// Mission Control with live helpers is on both lists. The working
    /// count reads this, so Mission Control and its helpers are working too.
    private func withMission(_ rows: [FleetView.Row]) -> [FleetView.Row] {
        let seen = Set(rows.map(\.agent.sessionId))
        return rows + missionRows.filter { !seen.contains($0.agent.sessionId) }
    }

    // MARK: - headline

    private func headline(working: Int) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 10) {
                Circle()
                    .fill(connected ? Theme.phosphor : Theme.alarm)
                    .frame(width: 9, height: 9)
                    .accessibilityHidden(true)
                Text(DashboardRules.pulseWords(connected: connected, working: working,
                                               narrowed: narrowed))
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(connected ? Theme.phosphor : Theme.alarm)
            }
            if connected {
                // A leaf clock: only this line rides the second hand.
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    if let words = DashboardRules.lastChange(
                        generatedAt: snapshot.generatedAt,
                        now: context.date.timeIntervalSince1970) {
                        Text(words)
                            .font(Theme.mono(11).monospacedDigit())
                            .foregroundStyle(Theme.dim)
                    }
                }
            }
        }
        .accessibilityElement(children: .combine)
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
            VStack(alignment: .leading, spacing: 2) {
                if let vitals { CommentLine(text: vitals).accessibilityLabel(vitals) }
                if let power { CommentLine(text: power).accessibilityLabel(power) }
            }
        }
    }

    // MARK: - resources: who is using the Mac

    /// Each session's share of the Mac's processor and its memory, heaviest
    /// first, named by its agent and card (`vitals.top`,
    /// `fleet_load.owner_rows`) — the Mac dashboard's resources box.
    @ViewBuilder
    private var resources: some View {
        let owners = scopedOwners
        if snapshot.vitals.available, !owners.isEmpty {
            let shown = Array(owners.prefix(resourcesExpanded ? owners.count : 5))
            let peak = max(1.0, owners.compactMap(\.rowPct).max() ?? 1.0)
            let cpu = owners.allSatisfy { $0.cpuPct == nil } ? nil
                : owners.compactMap(\.cpuPct).reduce(0, +)
            let ram = owners.map(\.ramMb).reduce(0, +)
            DashBox(title: "resources", symbol: "cpu", warn: false,
                    tag: (narrowed ? "\(chosen) · " : "")
                        + "\(VitalsOwner.cpuText(cpu)) of all cpu · \(VitalsOwner.ramText(ram))") {
                ForEach(shown) { owner in
                    resourceRow(owner, peak: peak)
                }
                if owners.count > 5 {
                    DashFoot(text: resourcesExpanded ? "show fewer" : "show all \(owners.count)",
                             action: { resourcesExpanded.toggle() })
                }
            }
        }
    }

    /// The resources rows under the shared choice (`DashboardRules.scopedOwners`).
    private var scopedOwners: [VitalsOwner] {
        let owners = snapshot.vitals.top
        guard narrowed else { return owners }
        var projects: [String: String] = [:]
        for owner in owners where !owner.isDarkArmy {
            if let agent = snapshot.agents.row(session: owner.sessionId)?.0 {
                projects[owner.sessionId] = agent.project
            }
        }
        return DashboardRules.scopedOwners(owners, chosen: chosen, projects: projects,
                                           missions: Set(missionRows.map(\.agent.sessionId)))
    }

    /// A Mission Control row on the resources list says which tab it is
    /// and what that tab is on — the Mission Control box's own words.
    private func missionWhat(_ session: String) -> String {
        let mission = snapshot.mission
        let tab = DashboardRules.missionTab(
            sessionId: session, mainSessionId: mission.sessionId,
            mainName: mission.mainName, tabs: mission.tabs)
        let row = missionRows.first { $0.agent.sessionId == session }
        let line = row.map { DashboardRules.missionLine(title: $0.agent.name,
                                                        running: $0.category == .running) }
        return ["Mission Control", tab, line].compactMap { $0 }.joined(separator: " · ")
    }

    private func resourceRow(_ owner: VitalsOwner, peak: Double) -> some View {
        let found = owner.isDarkArmy ? nil : snapshot.agents.row(session: owner.sessionId)
        let agent = found?.0
        let isMission = missionRows.contains { $0.agent.sessionId == owner.sessionId }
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
        let category = (liveRows + missionRows)
            .first { $0.agent.sessionId == owner.sessionId }?.category
        return DecryptButton(action: {
            if let agent, let category { sheets.show(.agent(agent, category)) }
        }) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 8) {
                    Text(who)
                        .font(Theme.mono(12, weight: .bold))
                        .foregroundStyle(Theme.phosphorBright)
                    Spacer(minLength: 4)
                    Text(VitalsOwner.cpuText(owner.rowPct))
                        .font(Theme.mono(12).monospacedDigit())
                        .foregroundStyle(heavy ? Theme.amber : Theme.phosphorBright)
                    Text(VitalsOwner.ramText(owner.ramMb))
                        .font(Theme.mono(11).monospacedDigit())
                        .foregroundStyle(Theme.dim)
                        .frame(minWidth: 58, alignment: .trailing)
                }
                Text(what)
                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                // Against the heaviest row: the biggest user is the full bar.
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Theme.rule)
                        Capsule().fill(heavy ? Theme.amber : Theme.phosphor)
                            .frame(width: geo.size.width
                                   * CGFloat(min(1, (owner.rowPct ?? 0) / peak)))
                    }
                }
                .frame(height: 4)
            }
            .padding(.horizontal, 12).padding(.vertical, 7)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(who), \(what): \(VitalsOwner.cpuText(owner.rowPct)) of one core, "
                            + "\(VitalsOwner.ramText(owner.ramMb)) of memory")
    }

    // MARK: - tiles

    private func tiles(inbox: [PhoneInboxItem], shownInbox: [PhoneInboxItem],
                       shownLive: [FleetView.Row]) -> some View {
        let waiting = shownInbox.count
        // Mission Control is nobody's project: it counts under All only.
        let counted = narrowed ? shownLive : withMission(shownLive)
        let working = workingCount(counted)
        let idle = shownLive.filter { $0.category == .sleeping }.count
        let missionIds = Set(missionRows.map(\.agent.sessionId))
        let missionsWorking = counted.filter {
            $0.category == .running && missionIds.contains($0.agent.sessionId)
        }.count
        let helpers = counted.reduce(0) { $0 + max(0, $1.agent.subagents) }
        let done = stages(shownLive: shownLive).first { $0.column == "done" }?.count ?? 0
        let spend = DashboardRules.spend(snapshot.fleetFigures)
        return LazyVGrid(columns: columns, spacing: 10) {
            DashTile(label: "needs you", value: "\(waiting)",
                     line: DashboardRules.elsewhere(total: inbox.count, shown: waiting)
                        ?? (waiting == 0 ? "nothing waiting" : "oldest first"),
                     symbol: "bell", warn: !inbox.isEmpty,
                     action: { showingInbox = true })
            DashTile(label: "working", value: "\(working)",
                     line: DashboardRules.workingLine(
                        missions: missionsWorking, helpers: helpers, idle: idle),
                     symbol: "sparkles", warn: false,
                     action: { PhoneRouter.shared.go(.fleet) })
            DashTile(label: "to review", value: "\(done)", line: "finished cards in Done",
                     symbol: "checklist", warn: done > 0,
                     action: { PhoneRouter.shared.go(.board) })
            DashTile(label: "spend", value: spend.value,
                     line: narrowed ? spend.line + " · all" : spend.line,
                     symbol: "dollarsign", warn: false,
                     action: { PhoneRouter.shared.openUsage(on: .dashboard) })
        }
    }

    // MARK: - decide now

    private func decisions(inbox: [PhoneInboxItem], shown: [PhoneInboxItem]) -> some View {
        let cut = DashboardRules.shown(count: shown.count, cap: 6)
        return DashBox(title: "decide now", symbol: "signpost.right",
                       warn: !inbox.isEmpty, trailing: "needs you",
                       onTrailing: { showingInbox = true }) {
            if shown.isEmpty {
                DashEmpty(text: inbox.isEmpty ? "Nothing is waiting on you."
                                              : "Nothing is waiting on you here.")
            } else {
                ForEach(shown[..<cut.rows]) { item in
                    DecryptButton(action: { open(item) }) {
                        HStack(alignment: .firstTextBaseline, spacing: 10) {
                            Text(item.kind.word.lowercased())
                                .font(Theme.mono(11, weight: .bold))
                                .foregroundStyle(Theme.amber)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(item.title)
                                    .font(Theme.prose(14, weight: .semibold))
                                    .foregroundStyle(Theme.phosphorBright)
                                // The first line only: the whole of it is
                                // one press away, on the screen it opens.
                                Text(item.project.isEmpty ? headline(item.detail)
                                     : item.project + " · " + headline(item.detail))
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                            }
                            Spacer(minLength: 4)
                            if item.since > 0 { ageClock(since: item.since) }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 9)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("Open \(item.title)")
                    Divider().overlay(Theme.hair)
                }
                if cut.more > 0 {
                    DashFoot(text: "\(cut.more) more — open Needs you",
                             action: { showingInbox = true })
                }
            }
            if let elsewhere = DashboardRules.elsewhere(total: inbox.count, shown: shown.count) {
                DashFoot(text: elsewhere, action: { showingInbox = true }, warn: true)
            }
        }
    }

    private func headline(_ detail: String) -> String {
        detail.split(separator: "\n", omittingEmptySubsequences: true).first
            .map(String.init) ?? detail
    }

    private func open(_ item: PhoneInboxItem) {
        if PhoneInboxRoute.opens(item, snapshot: snapshot) {
            PhoneInboxRoute.open(item, snapshot: snapshot, sheets: sheets,
                                     choice: choice)
        } else {
            // An orphan permission is answered where it is listed.
            showingInbox = true
        }
    }

    /// A row's age, ticking on the second.
    private func ageClock(since: Double) -> some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            Text(FleetAge.text(startedAt: since, now: context.date.timeIntervalSince1970))
                .font(Theme.mono(11).monospacedDigit())
                .foregroundStyle(Theme.dim)
        }
        .accessibilityHidden(true)
    }

    // MARK: - live fleet

    private func fleet(all: [FleetView.Row], shown: [FleetView.Row]) -> some View {
        let cut = DashboardRules.shown(count: shown.count, cap: 8)
        return DashBox(title: "live fleet", symbol: "terminal", warn: false,
                       trailing: "fleet", onTrailing: { PhoneRouter.shared.go(.fleet) }) {
            if shown.isEmpty {
                DashEmpty(text: all.isEmpty ? "No session is running."
                                            : "No session is running here.")
            } else {
                ForEach(shown[..<cut.rows]) { row in
                    DecryptButton(action: { sheets.show(.agent(row.agent, row.category)) }) {
                        HStack(spacing: 8) {
                            StateDot(category: row.category)
                            VStack(alignment: .leading, spacing: 1) {
                                Text(name(row.agent))
                                    .font(Theme.mono(12, weight: .bold))
                                    .foregroundStyle(Theme.phosphorBright)
                                Text(row.agent.project.isEmpty ? doing(row.agent)
                                     : row.agent.project + " · " + doing(row.agent))
                                    .font(Theme.mono(11))
                                    .foregroundStyle(Theme.dim)
                            }
                            if LocalMark.shown(row.agent) {
                                Text(LocalMark.word(row.agent))
                                    .font(Theme.mono(10, weight: .bold))
                                    .foregroundStyle(Theme.phosphor)
                                    .padding(.horizontal, 3)
                                    .overlay(Rectangle().strokeBorder(Theme.phosphor.opacity(0.6),
                                                                      lineWidth: 1))
                                    .accessibilityHidden(true)
                            }
                            Spacer(minLength: 4)
                            // The Fleet row's estimated-progress ring
                            // (`PhoneProcessRow.estimateLine`), compact.
                            if let est = snapshot.board.card(forSession: row.agent.sessionId)?.runEstimate {
                                HStack(spacing: 4) {
                                    EstimateRing(fraction: RunEstimate.fraction(est),
                                                 over: est.over, size: 13)
                                    Text(est.over ? "over" : RunEstimate.percent(est))
                                        .font(Theme.mono(11).monospacedDigit())
                                        .foregroundStyle(est.over ? Theme.amber : Theme.dim)
                                }
                                .accessibilityLabel(RunEstimate.spoken(est))
                            }
                            if let start = row.agent.startedAt, start > 0 {
                                ageClock(since: start)
                            }
                            if let ctx = row.agent.metrics.ctxUsedPct {
                                Text("\(Int(ctx.rounded()))%")
                                    .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                            }
                        }
                        .padding(.horizontal, 12).padding(.vertical, 7)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("\(name(row.agent)), \(doing(row.agent))")
                }
                if cut.more > 0 {
                    DashFoot(text: "\(cut.more) more — open Fleet",
                             action: { PhoneRouter.shared.go(.fleet) })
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
        return agent.currentTool.isEmpty ? "—" : agent.currentTool
    }

    // MARK: - Mission Control

    private var missionControl: some View {
        let rows = missionRows
        let mission = snapshot.mission
        return DashBox(title: "mission control · " + DashboardRules.missionCount(rows.count),
                       symbol: "dot.radiowaves.left.and.right", warn: false,
                       tag: narrowed ? "all projects" : nil,
                       trailing: "comm", onTrailing: { PhoneRouter.shared.go(.comm) }) {
            if rows.isEmpty {
                DashEmpty(text: "No Mission Control is open.")
            } else {
                ForEach(rows) { row in
                    let tab = DashboardRules.missionTab(
                        sessionId: row.agent.sessionId, mainSessionId: mission.sessionId,
                        mainName: mission.mainName, tabs: mission.tabs)
                    let line = DashboardRules.missionLine(title: row.agent.name,
                                                          running: row.category == .running)
                    DecryptButton(action: { PhoneRouter.shared.go(.comm) }) {
                        HStack(spacing: 8) {
                            StateDot(category: row.category)
                            Text(tab)
                                .font(Theme.mono(12, weight: .bold))
                                .foregroundStyle(Theme.phosphorBright)
                            Text(line)
                                .font(Theme.mono(11)).foregroundStyle(Theme.phosphorBright)
                            Spacer(minLength: 4)
                        }
                        .padding(.horizontal, 12).padding(.vertical, 7)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("Mission Control \(tab), \(line)")
                }
            }
        }
    }

    // MARK: - limits

    /// Ollama on the Mac: its state, the model loaded and today's and the
    /// month's figures — every sentence the Mac's (`LocalModelSection`).
    /// Absent where the Mac sends none. Plain words in the dim ink, never an
    /// error colour; no Test speed button here (the Mac measures it).
    @ViewBuilder
    private var localModelBox: some View {
        let local = snapshot.localModel
        if !local.state.isEmpty {
            DashBox(title: "local model", symbol: "cpu", warn: false) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(local.headline)
                        .font(Theme.mono(12, weight: .semibold))
                        .foregroundStyle(local.state == "up" ? Theme.phosphorBright : Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    if !local.contextWarning.isEmpty {
                        Text(local.contextWarning)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.amber)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.today.words.isEmpty {
                        Text(local.today.words)
                            .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.month.words.isEmpty {
                        Text(local.month.words)
                            .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !local.speedWords.isEmpty {
                        Text(local.speedWords)
                            .font(Theme.mono(11)).foregroundStyle(Theme.faint)
                    }
                    if !local.savingsNote.isEmpty {
                        Text("Money saved is " + local.savingsNote + ".")
                            .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                    }
                }
                .padding(12)
                .accessibilityElement(children: .combine)
            }
        }
    }

    private var limits: some View {
        DashBox(title: "limits", symbol: "gauge.with.needle", warn: false,
                tag: narrowed ? "all projects" : nil,
                trailing: "usage", onTrailing: { PhoneRouter.shared.openUsage(on: .dashboard) }) {
            if client.usage.isEmpty {
                DashEmpty(text: "No limit has been read yet.")
            } else {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(client.usage) { bar in
                        let label = UsageChipText.label(kind: bar.kind, shortLabel: bar.shortLabel,
                                                        title: bar.title)
                        HStack(spacing: 10) {
                            UsageRing(percent: bar.percent).frame(width: 18, height: 18)
                            // Another Claude account's bar ends with its
                            // name ("claude 5h · Work"); Main's with two.
                            Text("\(bar.provider) \(label)"
                                 + UsageChipText.accountCaption(bar.accountLabel))
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.phosphorBright)
                            Spacer(minLength: 4)
                            Text(bar.percent.map { "\(Int($0.rounded()))%" } ?? "—")
                                .font(Theme.mono(12, weight: .bold).monospacedDigit())
                                .foregroundStyle((bar.percent ?? 0) >= 75 ? Theme.amber
                                                                          : Theme.phosphorBright)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .padding(12)
            }
        }
    }

    // MARK: - pipeline

    private func stages(shownLive: [FleetView.Row]) -> [DashboardRules.Stage] {
        let board = snapshot.board
        let deployed = board.deploy.projects
            .filter { DashboardRules.inScope($0.project, chosen: chosen) }
            .reduce(0) { $0 + $1.cards.count }
        let counts: [String: Int]
        if narrowed {
            counts = DashboardRules.columnCounts(board.cards
                .filter { DashboardRules.inScope($0.project, chosen: chosen) }.map(\.column))
        } else {
            counts = board.counts.isEmpty
                ? DashboardRules.columnCounts(board.cards.map(\.column)) : board.counts
        }
        return DashboardRules.stages(counts: counts, working: workingCount(shownLive),
                                     deploy: deployed)
    }

    private func pipeline(shownLive: [FleetView.Row]) -> some View {
        DashBox(title: "pipeline", symbol: "arrow.triangle.branch", warn: false,
                trailing: "board", onTrailing: { PhoneRouter.shared.go(.board) }) {
            LazyVGrid(columns: columns, spacing: 8) {
                ForEach(stages(shownLive: shownLive), id: \.column) { stage in
                    DecryptButton(action: { PhoneRouter.shared.go(.board) }) {
                        VStack(alignment: .leading, spacing: 3) {
                            HStack(alignment: .firstTextBaseline) {
                                Text(stage.name)
                                    .font(Theme.prose(13, weight: .semibold))
                                    .foregroundStyle(Theme.phosphorBright)
                                Spacer(minLength: 2)
                                Text("\(stage.count)")
                                    .font(Theme.mono(18, weight: .bold).monospacedDigit())
                                    .foregroundStyle(stage.warn ? Theme.amber : Theme.phosphorBright)
                            }
                            Text(stage.note)
                                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: Theme.corner)
                            .stroke(stage.warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityLabel("\(stage.name), \(stage.count), \(stage.note)")
                }
            }
            .padding(12)
        }
    }

    // MARK: - jumps: the gateway

    /// Every other place in the app, one press away: the three tabs, the
    /// Needs you list, and each Menu section this Mac lights.
    private var jumps: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("jump")
                .font(Theme.mono(11)).foregroundStyle(Theme.dim)
                .accessibilityAddTraits(.isHeader)
            LazyVGrid(columns: columns, spacing: 8) {
                DashJump(title: "Needs you", symbol: "exclamationmark.bubble") { showingInbox = true }
                DashJump(title: "Fleet", symbol: "list.bullet") { PhoneRouter.shared.go(.fleet) }
                DashJump(title: "Board", symbol: "rectangle.split.3x1") { PhoneRouter.shared.go(.board) }
                DashJump(title: "Comm", symbol: "text.bubble") { PhoneRouter.shared.go(.comm) }
                DashJump(title: "New card", symbol: "plus") { PhoneRouter.shared.openComposer() }
                DashJump(title: "Catch up", symbol: "clock.arrow.circlepath") { sheets.show(.catchUp()) }
                ForEach(MenuSection.onGrid.filter(lit)) { section in
                    DashJump(title: section.title, symbol: section.symbol) {
                        if let url = URL(string: "\(FleetLinks.scheme)://\(section.rawValue)") {
                            PhoneRouter.shared.open(url)
                        }
                    }
                }
            }
        }
    }

    /// The Menu grid's own rule (`MenuView.lit`): a section this Mac does not
    /// light is absent here too.
    private func lit(_ section: MenuSection) -> Bool {
        section.lit(
            scoutReports: snapshot.board.scoutReportsSupported,
            manualChecks: snapshot.board.manualChecksSupported,
            plans: snapshot.board.plansSupported,
            historyWeek: snapshot.board.historyWeekSupported,
            rebuild: RebuildRules.offered(
                section: snapshot.rebuild,
                away: client.via == .relay,
                awayAllowed: snapshot.board.rebuildAwaySupported),
            files: snapshot.board.projectGitSupported,
            flags: FlagsScreen.published(snapshot.flags),
            autopilot: snapshot.board.autopilotSupported,
            magpie: snapshot.magpie.supported)
    }
}

// MARK: - pieces

/// A box on the dashboard: a heading with its glyph, an optional "all
/// projects" tag, an optional door on the right, and its rows.
private struct DashBox<Content: View>: View {
    let title: String
    let symbol: String
    let warn: Bool
    var tag: String? = nil
    var trailing: String? = nil
    var onTrailing: (() -> Void)? = nil
    @ViewBuilder let content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(Theme.mono(12))
                    .foregroundStyle(warn ? Theme.amber : Theme.phosphor)
                    .accessibilityHidden(true)
                Text(title.uppercased())
                    .font(Theme.mono(11, weight: .bold))
                    .foregroundStyle(warn ? Theme.amber : Theme.phosphor)
                    .accessibilityAddTraits(.isHeader)
                if let tag {
                    Text(tag).font(Theme.mono(11)).foregroundStyle(Theme.faint)
                }
                Spacer(minLength: 4)
                if let trailing, let onTrailing {
                    DecryptButton(action: onTrailing) {
                        Text(trailing + " ›")
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.phosphor)
                            .frame(minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open \(trailing)")
                }
            }
            .padding(.horizontal, 12).padding(.vertical, 6)
            Divider().overlay(Theme.hair)
            content()
        }
        .background(Theme.card)
        .overlay(RoundedRectangle(cornerRadius: Theme.corner)
            .stroke(warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: Theme.corner))
    }
}

/// A headline figure: a label, a big number, a line, and a press.
private struct DashTile: View {
    let label: String
    let value: String
    let line: String
    let symbol: String
    let warn: Bool
    let action: () -> Void

    var body: some View {
        DecryptButton(action: action) {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Image(systemName: symbol)
                        .font(Theme.mono(11))
                        .accessibilityHidden(true)
                    Text(label.uppercased()).font(Theme.mono(11, weight: .bold))
                }
                .foregroundStyle(warn ? Theme.amber : Theme.dim)
                Text(value)
                    .font(Theme.mono(24, weight: .bold).monospacedDigit())
                    .foregroundStyle(warn ? Theme.amber : Theme.phosphorBright)
                Text(line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Theme.card)
            .overlay(RoundedRectangle(cornerRadius: Theme.corner)
                .stroke(warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(label), \(value), \(line)")
    }
}

/// One jump: a glyph and a place's name.
private struct DashJump: View {
    let title: String
    let symbol: String
    let action: () -> Void

    var body: some View {
        DecryptButton(action: action) {
            HStack(spacing: 8) {
                Image(systemName: symbol)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.phosphor)
                    .accessibilityHidden(true)
                Text(title)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 12)
            .frame(minHeight: 44)
            .background(Theme.card)
            .overlay(RoundedRectangle(cornerRadius: Theme.corner).stroke(Theme.rule, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Open \(title)")
    }
}

/// The foot of a cut list, or the line naming what waits elsewhere.
private struct DashFoot: View {
    let text: String
    let action: () -> Void
    var warn = false

    var body: some View {
        DecryptButton(action: action) {
            Text(text + " →")
                .font(Theme.mono(11))
                .foregroundStyle(warn ? Theme.amber : Theme.phosphor)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .padding(.horizontal, 12)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(text)
    }
}

private struct DashEmpty: View {
    let text: String

    var body: some View {
        Text(text)
            .font(Theme.mono(11))
            .foregroundStyle(Theme.dim)
            .padding(12)
    }
}

/// A row's state as a dot: amber waiting, green working, dim asleep.
private struct StateDot: View {
    let category: Category

    var body: some View {
        Circle()
            .fill(category == .waiting ? Theme.amber
                  : category == .running ? Theme.phosphor : Theme.dim)
            .frame(width: 8, height: 8)
            .accessibilityHidden(true)
    }
}
