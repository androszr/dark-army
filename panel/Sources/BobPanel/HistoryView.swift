import Combine
import SwiftUI

/// The History page's own view state: which to-do line's card list is
/// unfolded, and whether this visit has been counted. Held by `PanelView` in a
/// plain `@State` — which does not observe it — and observed by the History
/// page alone, so an unfolded list redraws History and not the whole panel.
@MainActor
final class HistoryPageState: ObservableObject {
    @Published var findingOpen = ""
    /// `history_viewed` is sent once per visit, when the insights first land.
    var viewedSent = false

    /// A click on a finding: its cards open, or fold again.
    func toggle(_ finding: Insights.Finding) {
        findingOpen = findingOpen == finding.id ? "" : finding.id
    }
}

/// What the History page reads off the client, and nothing else: the two
/// loads, the range, the project, the two assistants and whether a held
/// report is being refreshed, plus the board's project names — only when those
/// change. An agents-only SSE frame never redraws the page
/// (`plans/2026-12-05-history-speed.md`, D). Owned by `DaemonClient`, like
/// `BoardFeed`.
@MainActor
final class HistoryFeed: ObservableObject {
    @Published private(set) var projects: [BoardProject] = []
    private var bag: Set<AnyCancellable> = []

    init(client: DaemonClient) {
        projects = client.snapshot.board.projects
        client.$snapshot
            .map(\.board.projects)
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.projects = $0 }
            .store(in: &bag)
        let signals: [AnyPublisher<Void, Never>] = [
            client.$historyLoad.map { _ in () }.eraseToAnyPublisher(),
            client.$insightsLoad.map { _ in () }.eraseToAnyPublisher(),
            client.$historyRange.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$historyRoot.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$historyClaude.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$historyGrok.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$historyRefreshing.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$historyRefreshFailed.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
            client.$insightsRefreshFailed.removeDuplicates().map { _ in () }.eraseToAnyPublisher(),
        ]
        Publishers.MergeMany(signals)
            .sink { [weak self] in self?.objectWillChange.send() }
            .store(in: &bag)
    }
}

/// The report with its stamp: the report cannot be compared, its stamp can.
struct HistoryCopy: Equatable {
    let report: HistoryReport
    let stamp: Int

    static func == (a: HistoryCopy, b: HistoryCopy) -> Bool { a.stamp == b.stamp }
}

/// The page's two reads as the shared loading rule draws them. Each fails
/// alone, over nothing and over a held answer.
extension DaemonClient {
    var historyFetched: Fetched<HistoryCopy> {
        switch historyLoad {
        case .idle, .loading: return Fetched()
        case .empty: return Fetched(state: .empty)
        case .failed(let why): return Fetched(state: .failed(reason: FetchedRule.reason(why)))
        case .loaded(let report):
            return Fetched(state: .shown(HistoryCopy(report: report, stamp: historyStamp),
                                         old: historyRefreshFailed
                                            ? historyLoadedAt ?? .distantPast : nil),
                           reason: historyRefreshReason)
        }
    }

    var insightsFetched: Fetched<Insights.Report> {
        switch insightsLoad {
        case .idle, .loading: return Fetched()
        case .failed(let why): return Fetched(state: .failed(reason: FetchedRule.reason(why)))
        case .loaded(let report):
            return Fetched(state: .shown(report, old: insightsRefreshFailed
                                            ? insightsLoadedAt ?? .distantPast : nil),
                           reason: insightsRefreshReason)
        }
    }

    /// The toolbar's line: the older of the two copies on screen.
    var historyFreshness: (readAt: Date?, loading: Bool, failed: Bool) {
        func waits<V: Equatable>(_ fetched: Fetched<V>) -> Bool { fetched.state == .loading }
        func broke<V: Equatable>(_ fetched: Fetched<V>) -> Bool {
            switch fetched.state {
            case .failed: return true
            case .shown(_, let old): return old != nil
            default: return false
            }
        }
        let report = historyFetched
        let insights = insightsFetched
        let read = [report.value == nil ? nil : historyLoadedAt,
                    insights.value == nil ? nil : insightsLoadedAt].compactMap { $0 }.min()
        return (read, historyRefreshing || insightsRefreshing || waits(report) || waits(insights),
                broke(report) || broke(insights))
    }
}

/// The History page: what to do next under one headline, then the figures,
/// the charts and the panels. The daemon composes the words (`Insights.Report`).
/// This view owns the reads — `LedgerPane` asks the daemon for nothing — on
/// opening, on Refresh and when the days or the project change.
struct HistoryView: View {
    let client: DaemonClient
    @ObservedObject var feed: HistoryFeed
    @ObservedObject var page: HistoryPageState
    let link: WindowLink
    /// False draws what the client holds and reads nothing (a picture).
    var reads = true
    var onFinding: (Insights.Finding) -> Void = { _ in }
    var onOpenCard: (String) -> Void = { _ in }
    var onShowCard: (String) -> Void = { _ in }
    /// A project's bar: chosen in the sidebar, or all of them again.
    var onProject: (String) -> Void = { _ in }
    var onProjectBoard: (String) -> Void = { _ in }

    var body: some View {
        LedgerPane(client: client, feed: feed, page: page, link: link,
                   onRetry: { Task { @MainActor in await client.refreshHistory() } },
                   onFinding: onFinding, onOpenCard: onOpenCard, onShowCard: onShowCard,
                   onProject: onProject, onProjectBoard: onProjectBoard)
            .onChange(of: link) { old, new in
                if reads, old.isSilent, !new.isSilent {
                    Task { @MainActor in await client.refreshHistory() }
                }
            }
            .task(id: "\(client.historyRange)\u{1}\(client.historyRoot)") {
                // Never re-read a report already in hand: it costs seconds. A
                // range the page no longer offers (`today`, `all`) reads as
                // 30 days; changing it re-fires this task.
                guard reads else { return }
                let range = Insights.normalizedRange(client.historyRange)
                if range != client.historyRange {
                    client.historyRange = range
                    return
                }
                let root = client.historyRoot
                var wantsReport = true
                if case .loaded(let report) = client.historyLoad,
                   !HistoryHold.needsFetch(
                       loadedMatches: report.range == range
                           && report.effectiveness.root == root,
                       stale: client.historyStale, range: range,
                       loadedAt: client.historyLoadedAt) { wantsReport = false }
                async let insights: Void = client.loadInsights(range: range, root: root)
                if wantsReport { await client.loadHistory(range: range, root: root) }
                await insights
            }
    }
}

/// The page's fold, kept between frames: the ledger picture (its acceptance
/// sentence and footnote) and the lower panels' desk, keyed on the report and
/// the filters they read. A plain reference held in `@State`: writing it never
/// redraws anything.
@MainActor
final class HistoryFoldCache {
    struct Key: Equatable {
        var stamp: Int
        var range: String
        var claude: Bool
        var grok: Bool
        var projects: [BoardProject]
    }

    struct Folded {
        var spent: LedgerPicture
        var desk: DeskPicture
    }

    private var key: Key?
    private var folded: Folded?

    func folds(_ key: Key, compute: () -> Folded) -> Folded {
        if let folded, self.key == key { return folded }
        let fresh = compute()
        self.key = key
        folded = fresh
        return fresh
    }
}

/// What History draws, in order: what to do next first, the charts after it.
struct LedgerPane: View {
    /// Not observed: the page redraws for `feed` and `page`, never for an
    /// SSE frame that changed nothing it draws.
    let client: DaemonClient
    @ObservedObject var feed: HistoryFeed
    @ObservedObject var page: HistoryPageState
    let link: WindowLink
    var onRetry: () -> Void = {}
    var onFinding: (Insights.Finding) -> Void = { _ in }
    var onOpenCard: (String) -> Void = { _ in }
    var onShowCard: (String) -> Void = { _ in }
    var onProject: (String) -> Void = { _ in }
    var onProjectBoard: (String) -> Void = { _ in }

    @State private var columns = 1
    @State private var cache = HistoryFoldCache()

    static func reading(_ range: String) -> String {
        "Reading \(Insights.rangeLabel(range)) of work. A long range takes a few seconds."
    }

    private static let empty = LookEmptyPage(symbol: "clock.arrow.circlepath",
                                             title: "No history yet",
                                             detail: "It fills as agents work.")

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                // With no history there is nothing to find either.
                if client.historyFetched.state != .empty { insights }
                lowerPanels
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.bottom, Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Look.canvas)
        .onGeometryChange(for: Int.self) { proxy in
            HistoryDeskLayout.columns(proxy.size.width)
        } action: { next in
            if next != columns { columns = next }
        }
    }

    private func folded(_ report: HistoryReport) -> HistoryFoldCache.Folded {
        let key = HistoryFoldCache.Key(
            stamp: client.historyStamp, range: client.historyRange,
            claude: client.historyClaude, grok: client.historyGrok,
            projects: feed.projects)
        return cache.folds(key) {
            let spent = LedgerFold.picture(
                report: report, projects: feed.projects, range: client.historyRange,
                lens: .spent, claude: client.historyClaude, grok: client.historyGrok,
                person: "", selectedDay: "", openCard: "")
            let desk = HistoryDesk.prepare(
                report: report, projects: feed.projects,
                claude: client.historyClaude, grok: client.historyGrok)
            return .init(spent: spent, desk: desk)
        }
    }

    // MARK: - The insights

    private var insights: some View {
        FetchedPage(thing: "The findings", reading: Self.reading(client.historyRange),
                    state: client.insightsFetched, link: link, empty: Self.empty,
                    retry: onRetry) { report in
            InsightsBlock(report: report, wide: columns > 1, findingOpen: page.findingOpen,
                          onFinding: onFinding, onOpenCard: onOpenCard, onShowCard: onShowCard,
                          onToggle: { page.toggle($0) })
                .onAppear { sendViewed(report) }
                .onChange(of: report.generatedAt) { _, _ in sendViewed(report) }
        }
    }

    /// Once per visit, when the insights first land.
    private func sendViewed(_ report: Insights.Report) {
        guard !page.viewedSent else { return }
        page.viewedSent = true
        PanelAnalytics.track("history_viewed", [
            "range": report.range,
            "findings": report.findings.count,
            "headline": report.headlineKind,
        ])
    }

    // MARK: - The lower panels

    /// While both halves are being read the page says so once.
    @ViewBuilder
    private var lowerPanels: some View {
        let fetched = client.historyFetched
        if fetched.state != .loading || client.insightsFetched.state != .loading {
            FetchedPage(thing: "The history", reading: "Reading the projects and models",
                        state: fetched, link: link, empty: Self.empty,
                        retry: onRetry) { copy in
                panels(folded(copy.report))
            }
        }
    }

    private func panels(_ folded: HistoryFoldCache.Folded) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            breakdowns(folded.desk)
            VStack(alignment: .leading, spacing: 3) {
                // The days, the project and the assistants all this is about.
                Text(folded.spent.masthead.components(separatedBy: " · ").prefix(3)
                    .joined(separator: " · "))
                acceptance(folded.spent.acceptance)
                Text(folded.desk.footnote)
                Text(folded.spent.aside)
            }
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The acceptance sentence in two weights: the three counts bold.
    private func acceptance(_ sentence: String) -> Text {
        let split = LedgerWeekLayout.acceptanceSplit(sentence)
        return Text(split.lead).fontWeight(.semibold).foregroundStyle(Look.text)
            + Text(split.rest)
    }

    private func breakdowns(_ desk: DeskPicture) -> some View {
        DeskBreakdowns(projects: desk.projects, models: desk.models,
                       helpers: desk.helpers, skills: desk.skills,
                       helperScope: desk.helperScope,
                       hours: desk.hours, peakHour: desk.peakHour,
                       limits: desk.limits, range: client.historyRange,
                       root: client.historyRoot, columns: columns,
                       pressProject: { onProject($0.root) },
                       showProject: { onProjectBoard($0.root) })
        .equatable()
    }
}

/// By project, by model, helpers, skills, rhythm and limits: they redraw only
/// when the report or the filters move.
private struct DeskBreakdowns: View, Equatable {
    let projects: [DeskBar]
    let models: [DeskBar]
    let helpers: [DeskBar]
    let skills: [DeskBar]
    let helperScope: String
    let hours: [Int]
    let peakHour: Int?
    let limits: DeskLimits
    let range: String
    let root: String
    let columns: Int
    let pressProject: (DeskBar) -> Void
    let showProject: (DeskBar) -> Void

    static func == (a: DeskBreakdowns, b: DeskBreakdowns) -> Bool {
        a.projects == b.projects && a.models == b.models && a.helpers == b.helpers
            && a.skills == b.skills
            && a.helperScope == b.helperScope && a.hours == b.hours
            && a.peakHour == b.peakHour && a.limits == b.limits && a.range == b.range
            && a.root == b.root && a.columns == b.columns
    }

    var body: some View {
        let days = Insights.rangeLabel(range)
        DeskColumns(columns: columns) {
            DeskPanel(title: "By project", aside: "\(days), click one to see only it") {
                DeskBars(rows: projects, selected: root, pressed: pressProject,
                         onBoard: showProject)
            }
            DeskPanel(title: "By model", aside: "\(days), whole Mac") {
                DeskModelMix(rows: models)
            }
            DeskPanel(title: "Helpers", aside: "\(days), \(helperScope)") {
                DeskBars(rows: helpers)
            }
            DeskPanel(title: "Skills", aside: "\(days), estimated from tokens, whole Mac") {
                DeskBars(rows: skills)
            }
            DeskPanel(title: "Rhythm", aside: "\(days), turns by hour of day") {
                DeskHeat(hours: hours, peak: peakHour)
            }
            DeskPanel(title: "Limits", aside: "\(days), Claude plan") {
                DeskLimitsBody(limits: limits)
            }
        }
    }
}
