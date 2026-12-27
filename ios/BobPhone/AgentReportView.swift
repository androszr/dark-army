import SwiftUI

/// The agent efficiency report on the phone — the first long-range report the
/// phone has ever had.
///
/// Deliberately **not** a byte-pinned pair with the desk's `HistoryView`: the
/// Mac draws a wide table and a phone draws a stacked list, so a byte-identical
/// pair would be a lie. What is pinned instead is the wire agreement — the JSON
/// keys both sides name — by `host/tests/test_agent_report_surface.py`.
///
/// Tolerant decoding throughout: Swift's synthesized `Decodable` throws on a
/// missing key even where the property has a default, and one absent section
/// from an older Mac must never blank the Usage screen.

// MARK: - The wire

struct AgentReport: Decodable, Equatable {
    var supported = false
    var available = false
    var reason = ""
    var outcomesAvailable = false
    var outcomesReason = ""
    var sessionsTruncated = false
    var rangeDays: Int?
    /// Set by the Mac when the report was too large for one sealed reply and
    /// was cut short. Present means **there is more**: a trimmed list that
    /// said nothing would read as a complete one, which is the whole failure
    /// this field exists to prevent.
    var nextOffset: Int?
    /// Whether the **helper list** was one of the collections the trim
    /// reached. `nextOffset` alone cannot answer that: the offset is shared
    /// between the helper list and the card list, `cards` is routinely the
    /// long one, and this screen never draws it — so a note keyed on
    /// `nextOffset` told the reader their helper list had been cut whenever a
    /// list they cannot see was. Absent means whole.
    var agentsTruncated = false
    /// `"project"` or `"machine"` — what the helper rows beside it count.
    /// Stated by the Mac, never inferred here.
    var agentScope = ""
    var agents: [AgentReportRow] = []
    var cards: [AgentReportCard] = []
    var summary = AgentReportSummary()

    enum CodingKeys: String, CodingKey {
        case supported, available, reason, agents, cards, summary
        case outcomesAvailable = "outcomes_available"
        case outcomesReason = "outcomes_reason"
        case sessionsTruncated = "sessions_truncated"
        case rangeDays = "range_days"
        case nextOffset = "next_offset"
        case agentsTruncated = "agents_truncated"
        case agentScope = "agent_scope"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        supported = c.value(.supported, false)
        available = c.value(.available, false)
        reason = c.value(.reason, "")
        outcomesAvailable = c.value(.outcomesAvailable, false)
        outcomesReason = c.value(.outcomesReason, "")
        sessionsTruncated = c.value(.sessionsTruncated, false)
        rangeDays = c.maybe(.rangeDays)
        nextOffset = c.maybe(.nextOffset)
        agentsTruncated = c.value(.agentsTruncated, false)
        agentScope = c.value(.agentScope, "")
        agents = c.value(.agents, [])
        cards = c.value(.cards, [])
        summary = c.value(.summary, AgentReportSummary())
    }

    init() {}
}

/// One kind of helper. `costUsd` and `cacheHitRatio` are optional because the
/// Mac sends `null` for a figure it cannot vouch for, and a `0` in either cell
/// would read as a measurement.
struct AgentReportRow: Decodable, Identifiable, Equatable {
    var id: String { name }
    var name = ""
    var role = ""
    var dispatches = 0
    var sessions = 0
    var turns = 0
    var durationMs = 0
    var toolCalls = 0
    var costUsd: Double?
    var cacheHitRatio: Double?
    var unpricedTurns = 0
    var models: [String] = []

    enum CodingKeys: String, CodingKey {
        case name, role, dispatches, sessions, turns, models
        case durationMs = "duration_ms"
        case toolCalls = "tool_calls"
        case costUsd = "cost_usd"
        case cacheHitRatio = "cache_hit_ratio"
        case unpricedTurns = "unpriced_turns"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, "")
        role = c.value(.role, "")
        dispatches = c.value(.dispatches, 0)
        sessions = c.value(.sessions, 0)
        turns = c.value(.turns, 0)
        durationMs = c.value(.durationMs, 0)
        toolCalls = c.value(.toolCalls, 0)
        costUsd = c.maybe(.costUsd)
        cacheHitRatio = c.maybe(.cacheHitRatio)
        unpricedTurns = c.value(.unpricedTurns, 0)
        models = c.value(.models, [])
    }
}

struct AgentReportCard: Decodable, Identifiable, Equatable {
    var id: String { cardId }
    var cardId = ""
    var title = ""
    /// `nil` where acceptance was never asked for — a report over every
    /// project carries none, because the board's acceptance arithmetic is per
    /// project. A `false` here would read as "somebody rejected it".
    var accepted: Bool?
    var reworkCount: Int?
    var manualCheckOutstanding = false
    var turns = 0
    var durationMs = 0
    var costUsd: Double?
    var partial = false

    enum CodingKeys: String, CodingKey {
        case title, accepted, turns, partial
        case cardId = "card_id"
        case reworkCount = "rework_count"
        case manualCheckOutstanding = "manual_check_outstanding"
        case durationMs = "duration_ms"
        case costUsd = "cost_usd"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        cardId = c.value(.cardId, "")
        title = c.value(.title, "")
        accepted = c.maybe(.accepted)
        reworkCount = c.maybe(.reworkCount)
        manualCheckOutstanding = c.value(.manualCheckOutstanding, false)
        turns = c.value(.turns, 0)
        durationMs = c.value(.durationMs, 0)
        costUsd = c.maybe(.costUsd)
        partial = c.value(.partial, false)
    }
}

struct AgentReportSummary: Decodable, Equatable {
    var acceptedOutcomes = 0
    var submittedCards = 0
    var reworkedCards = 0
    /// `nil` for an empty denominator, never `0` — nothing submitted is not
    /// the same fact as nothing came back.
    var reworkRate: Double?
    var observedCardHours: Double = 0
    var manualChecksOutstanding = 0
    var joinedCards = 0
    var joinedSessions = 0
    var sessionsWithHistory = 0
    var partial = false

    enum CodingKeys: String, CodingKey {
        case partial
        case acceptedOutcomes = "accepted_outcomes"
        case submittedCards = "submitted_cards"
        case reworkedCards = "reworked_cards"
        case reworkRate = "rework_rate"
        case observedCardHours = "observed_card_hours"
        case manualChecksOutstanding = "manual_checks_outstanding"
        case joinedCards = "joined_cards"
        case joinedSessions = "joined_sessions"
        case sessionsWithHistory = "sessions_with_history"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        acceptedOutcomes = c.value(.acceptedOutcomes, 0)
        submittedCards = c.value(.submittedCards, 0)
        reworkedCards = c.value(.reworkedCards, 0)
        reworkRate = c.maybe(.reworkRate)
        observedCardHours = c.value(.observedCardHours, 0)
        manualChecksOutstanding = c.value(.manualChecksOutstanding, 0)
        joinedCards = c.value(.joinedCards, 0)
        joinedSessions = c.value(.joinedSessions, 0)
        sessionsWithHistory = c.value(.sessionsWithHistory, 0)
        partial = c.value(.partial, false)
    }

    init() {}
}

/// Words for the figures Dark Army cannot vouch for. A dash is the one thing
/// that must never be confused with a zero.
enum AgentReportFormat {
    static func cost(_ value: Double?) -> String {
        guard let value else { return "no price" }
        return String(format: "$%.2f", value)
    }

    static func percent(_ ratio: Double?) -> String {
        guard let ratio else { return "–" }
        return "\(Int((ratio * 100).rounded()))%"
    }

    static func duration(ms: Int) -> String {
        guard ms > 0 else { return "–" }
        let seconds = ms / 1000
        if seconds < 60 { return "\(seconds)s" }
        if seconds < 3600 { return "\(seconds / 60)m" }
        return "\(seconds / 3600)h"
    }

    /// What the list is sorted and measured by, most first.
    enum Order: String, CaseIterable {
        case cost, runs, time

        var title: String {
            switch self {
            case .cost: return "Cost"
            case .runs: return "Runs"
            case .time: return "Time"
            }
        }
    }

    /// The figure the order reads; nil where the Mac does not know it.
    static func figure(_ row: AgentReportRow, by order: Order) -> Double? {
        switch order {
        case .cost: return row.costUsd
        case .runs: return Double(row.dispatches)
        case .time: return row.durationMs > 0 ? Double(row.durationMs) : nil
        }
    }

    /// Most first; an unknown figure goes last.
    static func ordered(_ rows: [AgentReportRow], by order: Order) -> [AgentReportRow] {
        rows.sorted { a, b in
            let x = figure(a, by: order) ?? -1, y = figure(b, by: order) ?? -1
            return x != y ? x > y : a.name < b.name
        }
    }

    /// The row's bar against the largest; nil draws none.
    static func share(_ row: AgentReportRow, by order: Order,
                      of rows: [AgentReportRow]) -> Double? {
        guard let value = figure(row, by: order) else { return nil }
        let top = rows.compactMap { figure($0, by: order) }.max() ?? 0
        return top > 0 ? value / top : nil
    }

    static func value(_ row: AgentReportRow, by order: Order) -> String {
        switch order {
        case .cost: return cost(row.costUsd)
        case .runs: return "\(row.dispatches) runs"
        case .time: return duration(ms: row.durationMs)
        }
    }

    /// The top line: the sum, naming what had no figure.
    static func total(_ rows: [AgentReportRow], by order: Order) -> String {
        let known = rows.compactMap { figure($0, by: order) }
        let missing = rows.count - known.count
        guard !known.isEmpty else {
            return order == .cost ? "no price" : order == .time ? "not known" : "0 runs"
        }
        let sum = known.reduce(0, +)
        var words: String
        switch order {
        case .cost: words = cost(sum)
        case .runs: words = "\(Int(sum)) runs"
        case .time: words = duration(ms: Int(sum))
        }
        if missing > 0 {
            words += ", and \(missing) with no \(order == .cost ? "price" : "time")"
        }
        return words
    }

    /// The helper's plain role; a name Dark Army has never heard of stays.
    static func plainName(_ name: String) -> String {
        guard let role = Specialists.role(for: name) else { return name }
        return role.prefix(1).uppercased() + role.dropFirst()
    }

    /// What one helper's row says out loud, as one sentence.
    static func spoken(_ row: AgentReportRow) -> String {
        var parts = ["\(plainName(row.name)), \(row.dispatches) runs"]
        parts.append(row.costUsd == nil ? "no price recorded"
                                        : "\(cost(row.costUsd)) spent")
        if let ratio = row.cacheHitRatio {
            parts.append("\(Int((ratio * 100).rounded())) percent read from cache")
        }
        return parts.joined(separator: ", ")
    }
}

// MARK: - The screen

/// Who did the work: a pushed screen inside Usage, fetch-on-appear. An older
/// Mac draws no link, so this view is never mounted there. The 30s floor
/// re-asks only while this screen is showing; popping stops it.
@MainActor
struct PhoneAgentReport: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    /// A test or a picture hands in the read.
    private let read: ((String) async -> AgentReport?)?
    @State private var root = ""
    @State private var order = AgentReportFormat.Order.cost.rawValue
    @State private var fetched: Fetched<AgentReport> = Fetched()
    @State private var shownRoot = ""
    @State private var lastFetch = Date.distantPast

    init(client: PhoneClient, read: ((String) async -> AgentReport?)? = nil) {
        self.client = client
        self.read = read
    }

    private var by: AgentReportFormat.Order {
        AgentReportFormat.Order(rawValue: order) ?? .cost
    }

    private var projectName: String {
        client.snapshot.board.projects.first { $0.root == root }?.name ?? "All projects"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookSegments(items: AgentReportFormat.Order.allCases.map { ($0.rawValue, $0.title) },
                             choice: $order)
                FetchedPage(thing: "Who did the work", state: fetched,
                            empty: LookEmptyPage(
                                symbol: "person.2", title: "No helper work yet",
                                detail: "What each kind of helper cost shows up here."),
                            retry: retry) { report in
                    content(report)
                }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Who did the work",
                       detail: "Last 30 days · \(projectName)", buttons: [projectButton])
        }, bottom: { EmptyView() })
        .navigationTitle("agents")
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .decryptSurface("PhoneAgentReport")
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load()
        }
        .task(id: root) { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 {
                Task { await load() }
            }
        }
        .onAppear { PhoneAnalytics.shared.pushOverlay("report_agents") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("report_agents") }
    }

    private var projectButton: LookBarButton {
        var menu = [LookVerb(id: "all", title: "All projects",
                             symbol: root.isEmpty ? "checkmark" : nil, role: .plain) { root = "" }]
        menu += client.snapshot.board.projects.map { project in
            LookVerb(id: project.root, title: project.name,
                     symbol: root == project.root ? "checkmark" : nil,
                     role: .plain) { root = project.root }
        }
        return LookBarButton(id: "project", symbol: "line.3.horizontal.decrease",
                             label: "Project", menu: menu)
    }

    private func content(_ report: AgentReport) -> some View {
        let rows = AgentReportFormat.ordered(report.agents, by: by)
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            if rows.isEmpty {
                words(report.agentScope == "project"
                      ? "No helper work recorded for this project in this period."
                      : "No helper work recorded in this period.")
            } else {
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        Text(AgentReportFormat.total(rows, by: by))
                            .lookFont(.headline)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.bottom, 8)
                        ForEach(rows) { row in
                            MacDivider()
                            helper(row, among: rows)
                        }
                    }
                }
            }
            notes(report)
        }
    }

    private func helper(_ row: AgentReportRow, among rows: [AgentReportRow]) -> some View {
        HStack(alignment: .top, spacing: Look.Size.gap) {
            face(row.name)
            VStack(alignment: .leading, spacing: 6) {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 4) {
                    Text(AgentReportFormat.plainName(row.name))
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text(AgentReportFormat.value(row, by: by))
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                }
                if let share = AgentReportFormat.share(row, by: by, of: rows) {
                    LookProgressBar(value: share, spoken: "")
                }
                Text("\(row.dispatches) runs · \(AgentReportFormat.cost(row.costUsd)) · "
                     + "\(AgentReportFormat.duration(ms: row.durationMs)) · "
                     + "cache \(AgentReportFormat.percent(row.cacheHitRatio))")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.vertical, 10)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(AgentReportFormat.spoken(row))
    }

    @ViewBuilder
    private func face(_ name: String) -> some View {
        let slug = Specialists.face(for: name)
        if slug.isEmpty {
            StageMark(name: name)
                .frame(minWidth: LookRow.iconSide)
        } else {
            LookFace(slug: slug, state: .quiet)
        }
    }

    private func words(_ text: String) -> some View {
        Text(text)
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func notes(_ report: AgentReport) -> some View {
        let summary = report.summary
        VStack(alignment: .leading, spacing: 4) {
            if report.agentScope == "project" && !report.agents.isEmpty {
                // The Mac filters on the sessions its cards were worked by, so
                // ad-hoc work in the same folder is absent.
                words("These are the sessions this project's cards were worked by; ad-hoc work in the same folder is not counted.")
            }
            if report.outcomesAvailable {
                words("\(summary.acceptedOutcomes) accepted · \(summary.submittedCards) submitted "
                      + "· rework \(AgentReportFormat.percent(summary.reworkRate))")
                words("\(summary.manualChecksOutstanding) manual checks outstanding")
            } else if !report.outcomesReason.isEmpty {
                words(report.outcomesReason)
            }
            if summary.partial {
                words("Some of this work is older than the history Dark Army keeps, so the spend beside it is a floor.")
            }
            if report.sessionsTruncated {
                words("Too many sessions to join in one report; these figures cover the earliest of them.")
            }
            if report.agentsTruncated {
                words("This report was too long to send in one piece, so the list above stops early. Open it on the Mac to see all of it.")
            }
        }
    }

    private func retry() {
        fetched.retrying()
        Task { await load() }
    }

    private func load() async {
        lastFetch = Date()
        let wanted = root
        // Another project's figures never stand in for this one's.
        if wanted != shownRoot {
            fetched.reset()
            shownRoot = wanted
        }
        let fresh: AgentReport?
        if let read { fresh = await read(wanted) }
        else { fresh = await client.agentReport(root: wanted) }
        guard !Task.isCancelled, root == wanted else { return }
        let usable = fresh.flatMap { $0.available ? $0 : nil }
        fetched.take(usable, reason: fresh?.reason ?? client.lastError,
                     isEmpty: { $0.agents.isEmpty && !$0.outcomesAvailable })
    }
}
