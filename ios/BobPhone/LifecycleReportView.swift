import SwiftUI

/// Where time went: a pushed screen inside Usage, fetch-on-appear. Timeline
/// stays inline; a live card may jump through the existing one-sheet router.
/// An older Mac draws no link, so this view is never mounted there.
@MainActor
struct PhoneLifecycleReport: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    /// A test or a picture hands in the read.
    private let read: ((Request) async -> LifecycleReport?)?
    @State private var chosen = ""
    @State private var days = "30"
    @State private var sort = "queue"
    @State private var selectedCard: String?
    @State private var heldSort = "queue"
    @State private var serial = 0
    @State private var generation = ""
    @State private var from: Double = 0
    @State private var to: Double = 0
    @State private var fetched: Fetched<LifecycleReport> = Fetched()
    @State private var shown: Request?
    @State private var lastFetch = Date.distantPast

    /// The request a drawn report answers. An old report is kept only for
    /// the same one; a changed project, period, card or sort is a different
    /// screen, not a refresh of the one on it. `root` empty is every project.
    struct Request: Equatable {
        var root: String
        var days: String
        var card: String
        var sort: String
    }

    init(client: PhoneClient, chosen: String = "",
         read: ((Request) async -> LifecycleReport?)? = nil) {
        self.client = client
        self.read = read
        _chosen = State(initialValue: chosen)
    }

    private var projects: [BoardProject] { client.snapshot.board.projects }
    private var all: Bool { client.snapshot.board.lifecycleAllSupported }

    private var root: String {
        LifecycleFormat.shownRoot(
            all: all, chosen: chosen,
            shared: projects.first {
                $0.name == UserDefaults.standard.string(forKey: PhoneProjectChoice.storeKey)
            }?.root ?? "",
            roots: projects.map(\.root))
    }

    private var projectName: String {
        projects.first { $0.root == root }?.name ?? "All projects"
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookSegments(items: [("7", "7 days"), ("30", "30 days"), ("90", "90 days")],
                             choice: $days)
                if !all && !root.isEmpty {
                    fine("This Mac answers for one project at a time. Showing \(projectName).")
                }
                FetchedPage(thing: "Where time went", state: fetched,
                            empty: LookEmptyPage(
                                symbol: "clock", title: LifecycleFormat.empty,
                                detail: !all && root.isEmpty
                                    ? LifecycleFormat.noProject
                                    : "Time shows up here once cards are worked."),
                            retry: retry) { report in
                    content(report)
                }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Where time went",
                       detail: projectName, buttons: [projectButton])
        }, bottom: { EmptyView() })
        .navigationTitle("timing")
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .decryptSurface("PhoneLifecycleReport")
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load(refresh: true)
        }
        .task(id: "\(root)-\(days)") {
            selectedCard = nil
            await load(refresh: true)
        }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 {
                Task { await load(refresh: false) }
            }
        }
        .onAppear { PhoneAnalytics.shared.pushOverlay("report_timing") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("report_timing") }
    }

    private var projectButton: LookBarButton {
        var menu: [LookVerb] = []
        if all {
            menu.append(LookVerb(id: "all", title: "All projects",
                                 symbol: root.isEmpty ? "checkmark" : nil,
                                 role: .plain) { chosen = "" })
        }
        menu += projects.map { project in
            LookVerb(id: project.root, title: project.name,
                     symbol: root == project.root ? "checkmark" : nil,
                     role: .plain) { chosen = project.root }
        }
        return LookBarButton(id: "project", symbol: "line.3.horizontal.decrease",
                             label: "Project", menu: menu)
    }

    @ViewBuilder
    private func content(_ report: LifecycleReport) -> some View {
        if let cardId = selectedCard {
            timeline(report, cardId: cardId)
        } else {
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    Text(LifecycleFormat.headline(report.summaries))
                        .lookFont(.lead)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(LifecycleFormat.stages, id: \.self) { key in
                        stage(key, report)
                    }
                }
            }
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    stage("rework", report)
                    fine(LifecycleFormat.reworkNote)
                }
            }
            slowest(report)
            notes(report)
        }
    }

    private func stage(_ key: String, _ report: LifecycleReport) -> some View {
        let summary = report.summaries[key] ?? LifecycleSummary()
        let top = LifecycleFormat.stages
            .map { report.summaries[$0]?.observedSeconds ?? 0 }.max() ?? 0
        let name = LifecycleFormat.stageNames[key] ?? key
        let total = LifecycleFormat.plain(summary.observedSeconds)
        return DecryptButton(action: {
            sort = key
            Task { await load(refresh: false) }
        }) {
            VStack(alignment: .leading, spacing: 4) {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 4) {
                    Text(name)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Text(total)
                        .lookFont(.strong)
                        .foregroundStyle(sort == key ? Look.accent : Look.text)
                }
                if key != "rework" && top > 0 {
                    LookProgressBar(value: summary.observedSeconds / top, spoken: total,
                                    fill: key == "review" ? Look.needsYou : Look.accent)
                }
                fine(LifecycleFormat.usually(summary))
                fine(LifecycleFormat.coverage(summary))
            }
            .frame(maxWidth: .infinity, minHeight: Look.Size.target, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .ignore)
            .accessibilityLabel([name, total, LifecycleFormat.usually(summary),
                                 LifecycleFormat.coverage(summary)].joined(separator: ", "))
        }
        .buttonStyle(.plain)
        .accessibilityHint("Lists the cards slowest at this first")
    }

    @ViewBuilder
    private func slowest(_ report: LifecycleReport) -> some View {
        if !report.cards.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Slowest at \((LifecycleFormat.stageNames[sort] ?? sort).lowercased())")
                        .lookFont(.strong)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(report.cards) { card in
                        MacDivider()
                        LookRow(symbol: "rectangle.stack",
                                title: card.title.isEmpty ? "A card with no title" : card.title,
                                detail: LifecycleFormat.plain(card.periodObserved)
                                    + (card.live ? "" : " · " + LifecycleFormat.removed),
                                opens: {
                                    heldSort = sort
                                    selectedCard = card.cardId
                                    Task { await load(refresh: false) }
                                })
                    }
                }
            }
        }
    }

    private func notes(_ report: LifecycleReport) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            fine(LifecycleFormat.period(from: report.from, to: report.to))
            fine(coverageLine(report))
            let retained = LifecycleFormat.retentionLine(report.retention)
            if !retained.isEmpty { fine(retained) }
        }
    }

    private func timeline(_ report: LifecycleReport, cardId: String) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            LookVerbButton(verb: LookVerb(id: "back-to-report", title: "Back to all cards",
                                          symbol: "chevron.left", role: .plain, action: {
                selectedCard = nil
                sort = heldSort
                Task { await load(refresh: false) }
            }), size: .small)
            Text(report.title.isEmpty ? "A card with no title" : report.title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            if !report.live {
                fine(report.removedNote.isEmpty ? LifecycleFormat.removed : report.removedNote)
            } else if let card = client.boardCard(id: cardId) {
                LookVerbButton(verb: LookVerb(id: "open-card", title: "Open live card",
                                              role: .plain,
                                              action: { sheets.show(.card(card)) }),
                               size: .small)
            }
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    ForEach(report.episodes) { episode in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(LifecycleFormat.stageNames[episode.kind] ?? "A check by you") · "
                                 + "\(LifecycleFormat.ending(episode.disposition)) · "
                                 + LifecycleFormat.plain(episode.observedSeconds))
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            if episode.gapCount > 0 {
                                Text("Part of this was not seen (\(episode.gapCount) gaps)")
                                    .lookFont(.fine)
                                    .foregroundStyle(Look.warning)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                }
            }
        }
    }

    private func fine(_ text: String) -> some View {
        Text(text)
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func coverageLine(_ report: LifecycleReport) -> String {
        if !report.measurementsAvailable {
            return "Collection is incomplete; figures below may undercount."
        }
        return LifecycleFormat.countingNote
    }

    private func retry() {
        fetched.retrying()
        Task { await load(refresh: true) }
    }

    private func freezePeriod() {
        to = Date().timeIntervalSince1970
        from = to - (Double(days) ?? 30) * 86400
    }

    private func load(refresh: Bool) async {
        let root = root
        // Nothing to name: an older Mac with no project.
        if !all && root.isEmpty {
            serial += 1
            shown = nil
            // The next picture asks again: a project may have arrived.
            lastFetch = .distantPast
            fetched.reset()
            fetched.take(LifecycleReport(), isEmpty: { _ in true })
            return
        }
        if refresh || from == 0 {
            generation = ""
            freezePeriod()
        }
        lastFetch = Date()
        serial += 1
        let mine = serial
        let wanted = Request(root: root, days: days, card: selectedCard ?? "", sort: sort)
        if shown != wanted {
            fetched.reset()
            shown = wanted
        }
        let report: LifecycleReport?
        if let read {
            report = await read(wanted)
        } else {
            report = await client.lifecycleReport(
                root: wanted.card.isEmpty && !wanted.root.isEmpty ? wanted.root : nil,
                cardId: wanted.card.isEmpty ? nil : wanted.card,
                from: from, to: to, sort: wanted.sort, generation: generation,
                allProjects: wanted.card.isEmpty && wanted.root.isEmpty)
        }
        guard mine == serial else { return }
        if let report, LifecycleFormat.shouldRetry(report) {
            await load(refresh: true)
            return
        }
        let usable = report.flatMap { $0.available ? $0 : nil }
        if let usable { generation = usable.generation }
        fetched.take(usable, reason: report?.reason ?? client.lastError, isEmpty: { report in
            report.cardId.isEmpty && report.cards.isEmpty
                && LifecycleFormat.categories.allSatisfy { (report.summaries[$0]?.N ?? 0) == 0 }
        })
    }
}
