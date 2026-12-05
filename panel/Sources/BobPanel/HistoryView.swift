import SwiftUI

/// The History page: the whole width, no rail. The person moved into the
/// filter bar as one switch beside range, project and assistants (5 Dec
/// 2026 — a column for "All" and a handful of names was most of the window
/// for nothing); the acceptance sentence sits under the page's footnote; the
/// board is one press away on the top bar. This view owns the one fetch —
/// `LedgerPane` asks the daemon for nothing. Nothing refetches for a lens,
/// a person or a day.
struct HistoryView: View {
    @ObservedObject var client: DaemonClient
    @Binding var lens: LedgerLens
    @Binding var person: String
    @Binding var day: String
    @Binding var run: String
    var onEditing: (Bool) -> Void = { _ in }

    var body: some View {
        LedgerPane(client: client, lens: $lens, person: $person, day: $day,
                   run: $run, onEditing: onEditing)
            .task(id: "\(client.historyRange)\u{1}\(client.historyRoot)") {
                // Fetch on first appearance and on every range or project
                // change, but never re-fetch an answer already in hand — this
                // query costs seconds. The project is part of the identity
                // because acceptance comes back scoped to it and cannot be
                // sliced here.
                if case .loaded(let report) = client.historyLoad,
                   report.range == client.historyRange,
                   report.effectiveness.root == client.historyRoot { return }
                await client.loadHistory(range: client.historyRange,
                                         root: client.historyRoot)
            }
    }
}

/// The page's folds, kept between frames. `LedgerPane` observes the client,
/// so every SSE frame re-ran its body, and the body ran two `LedgerFold`
/// pictures and the desk fold each time — and before the pinned column moved
/// out, every scroll frame did too. The folds now run only when something
/// they read changed. A plain reference held in `@State`: writing it never
/// redraws anything.
@MainActor
final class DeskFoldCache {
    struct Key: Equatable {
        var stamp: Int
        var range: String
        var lens: LedgerLens
        var person: String
        var day: String
        var run: String
        var claude: Bool
        var grok: Bool
        var query: String
        var projects: [BoardProject]
        var cards: [BoardCard]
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

/// Where the grid sits in the scroll and how tall its parts are, for the
/// pinned day panel. Written on every scroll frame, observed only by
/// `DeskPinnedColumn`: the page itself never redraws for a scroll.
@MainActor
final class DeskPin: ObservableObject {
    @Published var gridTop: CGFloat = 0
    @Published var columnHeight: CGFloat = 0
    @Published var panelHeight: CGFloat = 0

    func set(_ path: ReferenceWritableKeyPath<DeskPin, CGFloat>, _ value: CGFloat) {
        if self[keyPath: path] != value { self[keyPath: path] = value }
    }
}

/// The day panel in the right column. It follows the scroll, never past the
/// foot of the left column, and scrolls inside itself when it is taller than
/// the window. The one view a scroll redraws.
private struct DeskPinnedColumn<Content: View>: View {
    @ObservedObject var pin: DeskPin
    var viewportHeight: CGFloat
    @ViewBuilder var content: () -> Content

    var body: some View {
        let cap = HistoryDeskLayout.panelCap(viewport: viewportHeight)
        let shown = pin.panelHeight > 0 ? min(pin.panelHeight, cap) : cap
        let offset = HistoryDeskLayout.pinOffset(scrolled: -pin.gridTop,
                                                 columnHeight: pin.columnHeight,
                                                 panelHeight: shown)
        ScrollView {
            content()
                .background(GeometryReader { geo in
                    Color.clear.preference(key: DeskPanelHeight.self, value: geo.size.height)
                })
        }
        .scrollIndicators(.hidden)
        .frame(width: HistoryDeskLayout.dayPanelWidth, height: shown)
        .onPreferenceChange(DeskPanelHeight.self) { pin.set(\.panelHeight, $0) }
        .offset(y: offset)
    }
}

/// Where the grid sits in the scroll, and how tall its parts are: what the
/// pinned day panel follows (`HistoryDeskLayout.pinOffset`).
private struct DeskGridTop: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = nextValue() }
}

private struct DeskColumnHeight: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = nextValue() }
}

private struct DeskPanelHeight: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = nextValue() }
}

private struct DeskViewport: PreferenceKey {
    static var defaultValue: CGSize = .zero
    static func reduce(value: inout CGSize, nextValue: () -> CGSize) { value = nextValue() }
}

/// The wide picture. Fetched with the rail; a lens, a person and a day do
/// not ask again. The filter bar is pinned on top of it; under it the figure
/// tiles, one daily chart, the findings and the costliest cards on the left,
/// the chosen day pinned on the right, then the breakdowns.
struct LedgerPane: View {
    @ObservedObject var client: DaemonClient
    @Binding var lens: LedgerLens
    @Binding var person: String
    @Binding var day: String
    @Binding var run: String
    /// The costliest-cards search holds the caret: the panel's key monitor
    /// must stand aside while letters are being typed (`setStripEditing`).
    var onEditing: (Bool) -> Void = { _ in }

    @State private var query = ""
    @State private var viewport: CGSize = .zero
    /// Scroll geometry for the pinned day panel, observed by that panel
    /// alone; and the folds, kept between frames. Neither redraws the page.
    @State private var pin = DeskPin()
    @State private var cache = DeskFoldCache()

    private static let space = "historyDesk"

    /// `ApiServer.HISTORY_RANGES` in full. The report is fetched, not pushed,
    /// so a wider choice costs nothing until somebody asks for it.
    private static let ranges = ["today", "7d", "30d", "90d", "all"]

    var body: some View {
        switch client.historyLoad {
        case .idle, .loading:
            loading
        case .failed(let why):
            Text(why)
                .font(.callout)
                .foregroundStyle(Theme.dim)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .padding(24)
        case .loaded(let report):
            loaded(report)
        }
    }

    private var loading: some View {
        VStack(spacing: 8) {
            AgentChatterView(.line, wait: .readingHistory, seed: client.historyRange,
                             spoken: "Reading history")
                .id(client.historyRange)
                .padding(.horizontal, 24)
            Text("A wide range takes a few seconds.")
                .font(.system(size: 10)).foregroundStyle(Theme.faint)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func loaded(_ report: HistoryReport) -> some View {
        let board = client.snapshot.board
        let key = DeskFoldCache.Key(
            stamp: client.historyStamp, range: client.historyRange, lens: lens,
            person: person, day: day, run: run,
            claude: client.historyClaude, grok: client.historyGrok, query: query,
            projects: board.projects, cards: board.cards)
        let folded = cache.folds(key) {
            let spent = ledgerPicture(report: report, client: client, lens: .spent,
                                      person: person, day: day, run: run)
            let tokens = ledgerPicture(report: report, client: client, lens: .tokens,
                                       person: person, day: day, run: run)
            let desk = HistoryDesk.fold(
                report: report, spent: spent, tokens: tokens,
                projects: board.projects, boardCards: board.cards, lens: lens,
                claude: client.historyClaude, grok: client.historyGrok,
                selectedDay: day, query: query)
            return .init(spent: spent, desk: desk)
        }
        let spent = folded.spent
        let wide = viewport.width >= HistoryDeskLayout.wideThreshold
        return VStack(spacing: 0) {
            filterBar(subtitle: scope(spent.masthead), people: spent.people)
            ScrollView {
                page(folded.desk, report: report, aside: spent.aside,
                     acceptance: spent.acceptance, wide: wide)
            }
            .coordinateSpace(name: Self.space)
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

    /// The masthead's first three parts: the span, the place and the
    /// assistants. The acceptance sentence sits under the page.
    private func scope(_ masthead: String) -> String {
        masthead.components(separatedBy: " · ").prefix(3).joined(separator: " · ")
    }

    // MARK: - The filter bar

    private func filterBar(subtitle: String, people: [LedgerPersonRow]) -> some View {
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
            personPicker(people)
            HStack(spacing: 6) {
                providerToggle(provider: "claude", on: $client.historyClaude,
                               otherOn: client.historyGrok)
                providerToggle(provider: "grok", on: $client.historyGrok,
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
        return Button { client.historyRange = range } label: {
            Text(range)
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
        .accessibilityLabel("Range \(range)")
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

    /// Whose work the picture is about — the switch that was a whole column.
    /// Folded, not refetched: the person is sliced out of the report in hand.
    private func personPicker(_ people: [LedgerPersonRow]) -> some View {
        Menu {
            Button("Everyone") { choosePerson("") }
            ForEach(people, id: \.who) { row in
                Button(row.amount.isEmpty ? row.who : "\(row.who) · \(row.amount)") {
                    choosePerson(row.who)
                }
            }
        } label: {
            HStack(spacing: 4) {
                Text(person.isEmpty ? "everyone" : person)
                    .font(Theme.mono(11))
                    .foregroundStyle(person.isEmpty ? Theme.dim : Theme.phosphor)
                    .lineLimit(1)
                Text("▾").font(Theme.mono(9)).foregroundStyle(Theme.faint)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .overlay(Capsule().strokeBorder(
                person.isEmpty ? Theme.line : Theme.phosphor, lineWidth: 1))
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Person")
        .accessibilityValue(person.isEmpty ? "Everyone" : person)
    }

    private func choosePerson(_ who: String) {
        person = who
        run = ""
    }

    private func chooseProject(_ root: String) {
        client.historyRoot = root
        run = ""
    }

    private var boardProjects: [LedgerProjectRow] {
        client.snapshot.board.projects.filter { !$0.root.isEmpty }.map { project in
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
            run = ""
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

    // MARK: - The page

    @ViewBuilder
    private func page(_ desk: DeskPicture, report: HistoryReport, aside: String,
                      acceptance sentence: String, wide: Bool) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            tiles(desk)
            grid(desk, wide: wide)
            breakdowns(desk, wide: wide)
            VStack(alignment: .leading, spacing: 3) {
                acceptance(sentence)
                Text(desk.footnote)
                Text(aside)
            }
            .font(Theme.mono(10))
            .foregroundStyle(Theme.faint)
            .fixedSize(horizontal: false, vertical: true)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private func tiles(_ desk: DeskPicture) -> some View {
        HStack(alignment: .top, spacing: 12) {
            ForEach(desk.tiles) { tile in
                DeskTileView(tile: tile, selected: lens == tile.lens) { lens = tile.lens }
            }
        }
    }

    private func grid(_ desk: DeskPicture, wide: Bool) -> some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 12) {
                chart(desk)
                if !wide { dayPanel(desk) }
                DeskInsightsPanel(insights: desk.insights, go: go)
                DeskLeaderboard(desk: desk, query: $query, onEditing: onEditing) { card in
                    day = card.day
                    run = card.id
                }
            }
            .background(GeometryReader { geo in
                Color.clear
                    .preference(key: DeskGridTop.self,
                                value: geo.frame(in: .named(Self.space)).minY)
                    .preference(key: DeskColumnHeight.self, value: geo.size.height)
            })
            .onPreferenceChange(DeskGridTop.self) { pin.set(\.gridTop, $0) }
            .onPreferenceChange(DeskColumnHeight.self) { pin.set(\.columnHeight, $0) }
            if wide { pinned(desk) }
        }
    }

    private func chart(_ desk: DeskPicture) -> some View {
        DeskPanel(title: chartTitle, aside: "click a day · ← → to step") {
            DeskChartView(desk: desk, lens: lens, onPick: pick) { step(desk, by: $0) }
            DeskLegend(lens: lens, showReported: client.historyRoot.isEmpty)
        }
    }

    private var chartTitle: String {
        switch lens {
        case .spent: return "Token cost per day"
        case .tokens: return "Tokens out per day"
        case .time: return "Cards worked per day"
        case .waiting: return "Time waiting on you per day"
        }
    }

    private func dayPanel(_ desk: DeskPicture) -> some View {
        DeskDayPanel(desk: desk, showProject: client.historyRoot.isEmpty,
                     wholeMac: client.historyRoot.isEmpty,
                     run: $run) { step(desk, by: $0) }
    }

    /// The day panel in the right column, pinned to the scroll by
    /// `DeskPinnedColumn` — which, not this page, is what a scroll redraws.
    private func pinned(_ desk: DeskPicture) -> some View {
        DeskPinnedColumn(pin: pin, viewportHeight: viewport.height) {
            dayPanel(desk)
        }
    }

    /// The acceptance sentence in two weights: the three counts bold, the
    /// rest faint. A reason sentence is drawn faint in one run.
    private func acceptance(_ sentence: String) -> Text {
        let split = LedgerWeekLayout.acceptanceSplit(sentence)
        return Text(split.lead).fontWeight(.semibold).foregroundStyle(Theme.dim)
            + Text(split.rest).foregroundStyle(Theme.faint)
    }

    private func breakdowns(_ desk: DeskPicture, wide: Bool) -> some View {
        let range = client.historyRange
        let layout = wide ? AnyLayout(HStackLayout(alignment: .top, spacing: 12))
                          : AnyLayout(VStackLayout(alignment: .leading, spacing: 12))
        return VStack(alignment: .leading, spacing: 12) {
            layout {
                DeskPanel(title: "By project", aside: "\(range) · press to filter") {
                    DeskBars(rows: desk.projects, selected: client.historyRoot) { row in
                        chooseProject(client.historyRoot == row.root ? "" : row.root)
                    }
                }
                DeskPanel(title: "By model", aside: "\(range) · whole Mac") {
                    DeskModelMix(rows: desk.models)
                }
                DeskPanel(title: "Helpers", aside: "\(range) · \(desk.helperScope)") {
                    DeskBars(rows: desk.helpers)
                }
            }
            layout {
                DeskPanel(title: "Rhythm", aside: "turns by hour of day · \(range)") {
                    DeskHeat(hours: desk.hours, peak: desk.peakHour)
                }
                DeskPanel(title: "Limits", aside: "Claude plan · \(range)") {
                    DeskLimitsBody(limits: desk.limits)
                }
            }
        }
    }

    // MARK: - Choosing a day

    private func pick(_ picked: String) {
        day = picked
        run = ""
    }

    private func step(_ desk: DeskPicture, by amount: Int) {
        guard let next = HistoryDesk.step(desk.days.map(\.day), from: desk.selected,
                                          by: amount) else { return }
        pick(next)
    }

    private func go(_ target: DeskInsight.Go) {
        switch target {
        case .none: break
        case .day(let picked): pick(picked)
        case .card(let picked, let id):
            day = picked
            run = id
        }
    }
}

@MainActor
private func ledgerPicture(report: HistoryReport, client: DaemonClient,
                           lens: LedgerLens, person: String, day: String,
                           run: String) -> LedgerPicture {
    LedgerFold.picture(
        report: report, projects: client.snapshot.board.projects,
        range: client.historyRange, lens: lens,
        claude: client.historyClaude, grok: client.historyGrok,
        person: person, selectedDay: day, openCard: run)
}
