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
        ]
        Publishers.MergeMany(signals)
            .sink { [weak self] in self?.objectWillChange.send() }
            .store(in: &bag)
    }
}

/// The History page: the whole width, no rail. It opens on one sentence that
/// says where cards lose time, three figures, a trend, a short list of things
/// to do and where a card's time goes (the daemon composes all of it,
/// `Insights.Report`), then the By project and By model panels and the rest of
/// what was already here. This view owns the fetches — `LedgerPane` asks the
/// daemon for nothing — and a range or project change asks again; nothing
/// else does.
struct HistoryView: View {
    let client: DaemonClient
    @ObservedObject var feed: HistoryFeed
    @ObservedObject var page: HistoryPageState
    var onFinding: (Insights.Finding) -> Void = { _ in }
    var onOpenCard: (String) -> Void = { _ in }

    var body: some View {
        LedgerPane(client: client, feed: feed, page: page,
                   onFinding: onFinding, onOpenCard: onOpenCard)
            .task(id: "\(client.historyRange)\u{1}\(client.historyRoot)") {
                // Fetch on first appearance and on every range or project
                // change, but never re-fetch a report already in hand — it
                // costs seconds. The project is part of the identity because
                // acceptance comes back scoped to it and cannot be sliced
                // here. A held answer shows at once while this refreshes it.
                // A range the page no longer offers (`today`, `all`) reads as
                // 30 days; changing it re-fires this task.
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

private struct DeskViewport: PreferenceKey {
    static var defaultValue: CGSize = .zero
    static func reduce(value: inout CGSize, nextValue: () -> CGSize) { value = nextValue() }
}

/// The wide picture. The filter bar is pinned on top of it; under it the
/// insights, then the lower panels, then the acceptance and footnote lines.
struct LedgerPane: View {
    /// Not observed: the page redraws for `feed` and `page`, never for an
    /// SSE frame that changed nothing it draws.
    let client: DaemonClient
    @ObservedObject var feed: HistoryFeed
    @ObservedObject var page: HistoryPageState
    var onFinding: (Insights.Finding) -> Void = { _ in }
    var onOpenCard: (String) -> Void = { _ in }

    @State private var viewport: CGSize = .zero
    @State private var cache = HistoryFoldCache()

    private static let ranges = Insights.ranges

    var body: some View {
        let wide = viewport.width >= HistoryDeskLayout.wideThreshold
        return VStack(spacing: 0) {
            filterBar(subtitle: subtitle)
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    insightsBlock(wide: wide)
                    lowerPanels(wide: wide)
                }
                .padding(16)
                .frame(maxWidth: .infinity, alignment: .topLeading)
            }
            .background(GeometryReader { geo in
                Color.clear.preference(key: DeskViewport.self, value: geo.size)
            })
            .onPreferenceChange(DeskViewport.self) { size in
                if viewport != size { viewport = size }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
    }

    /// The filter bar's second line: the span, the place and the assistants of
    /// the report in hand.
    private var subtitle: String {
        guard case .loaded(let report) = client.historyLoad else { return "" }
        let spent = folded(report).spent
        return scope(spent.masthead)
            + HistoryHold.subtitleSuffix(refreshing: client.historyRefreshing,
                                         failed: client.historyRefreshFailed)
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

    @ViewBuilder
    private func insightsBlock(wide: Bool) -> some View {
        switch client.insightsLoad {
        case .idle, .loading:
            VStack(spacing: 8) {
                AgentChatterView(.line, wait: .readingHistory, seed: client.historyRange,
                                 spoken: "Reading history")
                    .id(client.historyRange)
                Text("A wide range takes a few seconds.")
                    .font(.system(size: 10)).foregroundStyle(Theme.faint)
            }
            .frame(maxWidth: .infinity, minHeight: 220)
        case .failed(let why):
            Text(why)
                .font(.callout)
                .foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, minHeight: 160)
                .padding(24)
        case .loaded(let report):
            InsightsBlock(report: report, wide: wide, findingOpen: page.findingOpen,
                          onFinding: onFinding, onOpenCard: onOpenCard)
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

    @ViewBuilder
    private func lowerPanels(wide: Bool) -> some View {
        switch client.historyLoad {
        case .idle, .loading:
            EmptyView()
        case .failed(let why):
            Text(why)
                .font(.callout)
                .foregroundStyle(Theme.dim)
        case .loaded(let report):
            let folded = folded(report)
            VStack(alignment: .leading, spacing: 12) {
                breakdowns(folded.desk, wide: wide)
                VStack(alignment: .leading, spacing: 3) {
                    acceptance(folded.spent.acceptance)
                    Text(folded.desk.footnote)
                    Text(folded.spent.aside)
                }
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The masthead's first three parts: the span, the place and the
    /// assistants. The acceptance sentence sits under the page.
    private func scope(_ masthead: String) -> String {
        masthead.components(separatedBy: " · ").prefix(3).joined(separator: " · ")
    }

    // MARK: - The filter bar

    private func filterBar(subtitle: String) -> some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 1) {
                Text("History")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                Text(subtitle)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
            }
            HStack(spacing: 4) {
                ForEach(Self.ranges, id: \.self) { range in
                    rangeChip(range)
                }
            }
            projectPicker
            HStack(spacing: 6) {
                providerToggle(provider: "claude",
                               on: Binding(get: { client.historyClaude },
                                           set: { client.historyClaude = $0 }),
                               otherOn: client.historyGrok)
                providerToggle(provider: "grok",
                               on: Binding(get: { client.historyGrok },
                                           set: { client.historyGrok = $0 }),
                               otherOn: client.historyClaude)
                codexMark
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(Theme.bg)
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("History filters")
    }

    private func rangeChip(_ range: String) -> some View {
        let active = client.historyRange == range
        return Button {
            guard client.historyRange != range else { return }
            client.historyRange = range
            PanelAnalytics.track("history_range_changed", ["range": range])
        } label: {
            Text(Insights.rangeLabel(range))
                .font(Theme.mono(11, weight: active ? .semibold : .regular))
                .foregroundStyle(active ? Theme.phosphor : Theme.dim)
                .padding(.horizontal, 9)
                .padding(.vertical, 4)
                .background(Capsule().fill(active ? Theme.phosphor.opacity(0.12) : Color.clear))
                .overlay(Capsule().strokeBorder(active ? Theme.phosphor : Theme.line,
                                                lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("Range \(Insights.rangeLabel(range))")
        .accessibilityAddTraits(active ? .isSelected : [])
    }
    /// Which project the picture is about. Picking refetches: acceptance is
    /// per project and cannot be sliced out of a machine-wide answer.
    /// Amounts are this payload only — a project the refetch no longer
    /// includes shows its name and no figure.
    private var projectPicker: some View {
        let rows = boardProjects
        let chosen = rows.first { $0.root == client.historyRoot }
        return Menu {
            Button("All projects") { chooseProject("") }
            ForEach(rows, id: \.root) { row in
                Button(row.name.isEmpty ? row.root : row.name) { chooseProject(row.root) }
            }
        } label: {
            HStack(spacing: 4) {
                Text(client.historyRoot.isEmpty ? "all projects"
                     : (chosen.map { $0.name.isEmpty ? $0.root : $0.name } ?? "this project"))
                    .font(Theme.mono(11))
                    .foregroundStyle(client.historyRoot.isEmpty ? Theme.dim : Theme.phosphor)
                    .lineLimit(1)
                Text("▾").font(Theme.mono(9)).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .overlay(Capsule().strokeBorder(
                client.historyRoot.isEmpty ? Theme.line : Theme.phosphor, lineWidth: 1))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Project")
    }

    private func chooseProject(_ root: String) {
        client.historyRoot = root
    }

    private var boardProjects: [LedgerProjectRow] {
        feed.projects.filter { !$0.root.isEmpty }.map { project in
            var row = LedgerProjectRow()
            row.name = project.name
            row.root = project.root
            return row
        }
    }

    private func providerToggle(provider: String, on: Binding<Bool>,
                                otherOn: Bool) -> some View {
        Button {
            if on.wrappedValue && !otherOn { return }
            on.wrappedValue.toggle()
        } label: {
            HStack(spacing: 4) {
                ProviderMark(provider: provider, size: 10)
                Text(provider == "grok" ? "Grok" : "Claude")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
            }
            .opacity(on.wrappedValue ? 1 : 0.28)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .overlay(Capsule().strokeBorder(on.wrappedValue ? Theme.phosphor : Theme.line,
                                            lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(provider == "grok" ? "Grok" : "Claude")
        .accessibilityAddTraits(on.wrappedValue ? .isSelected : [])
    }

    /// Codex has no switch: its token cost is always in the total.
    private var codexMark: some View {
        Text("Codex")
            .font(Theme.mono(11))
            .foregroundStyle(Theme.faint)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .overlay(Capsule().strokeBorder(Theme.hair, style: StrokeStyle(lineWidth: 1, dash: [3, 2])))
            .accessibilityLabel("Codex, always included")
    }

    /// The acceptance sentence in two weights: the three counts bold, the
    /// rest faint. A reason sentence is drawn faint in one run.
    private func acceptance(_ sentence: String) -> Text {
        let split = LedgerWeekLayout.acceptanceSplit(sentence)
        return Text(split.lead).fontWeight(.semibold).foregroundStyle(Theme.dim)
            + Text(split.rest).foregroundStyle(Theme.faint)
    }

    private func breakdowns(_ desk: DeskPicture, wide: Bool) -> some View {
        DeskBreakdowns(projects: desk.projects, models: desk.models,
                       helpers: desk.helpers, skills: desk.skills,
                       helperScope: desk.helperScope,
                       hours: desk.hours, peakHour: desk.peakHour,
                       limits: desk.limits, range: client.historyRange,
                       root: client.historyRoot, wide: wide) { row in
            chooseProject(client.historyRoot == row.root ? "" : row.root)
        }
        .equatable()
    }
}

/// By project, by model, helpers, rhythm and limits: none of them reads the
/// day, the lens or the search, so they redraw only when the report or the
/// filters move (`plans/2026-12-05-history-speed.md`, B).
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
    let wide: Bool
    let pressProject: (DeskBar) -> Void

    static func == (a: DeskBreakdowns, b: DeskBreakdowns) -> Bool {
        a.projects == b.projects && a.models == b.models && a.helpers == b.helpers
            && a.skills == b.skills
            && a.helperScope == b.helperScope && a.hours == b.hours
            && a.peakHour == b.peakHour && a.limits == b.limits && a.range == b.range
            && a.root == b.root && a.wide == b.wide
    }

    var body: some View {
        let layout = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 12))
                          : AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
        VStack(alignment: .leading, spacing: 12) {
            layout {
                DeskPanel(title: "By project", aside: "\(range) · press to filter") {
                    DeskBars(rows: projects, selected: root, pressed: pressProject)
                }
                DeskPanel(title: "By model", aside: "\(range) · whole Mac") {
                    DeskModelMix(rows: models)
                }
                DeskPanel(title: "Helpers", aside: "\(range) · \(helperScope)") {
                    DeskBars(rows: helpers)
                }
                DeskPanel(title: "Skills", aside: "\(range) · estimated from tokens · whole Mac") {
                    DeskBars(rows: skills)
                }
            }
            layout {
                DeskPanel(title: "Rhythm", aside: "turns by hour of day · \(range)") {
                    DeskHeat(hours: hours, peak: peakHour)
                }
                DeskPanel(title: "Limits", aside: "Claude plan · \(range)") {
                    DeskLimitsBody(limits: limits)
                }
            }
        }
    }
}
