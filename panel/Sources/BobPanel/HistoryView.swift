import SwiftUI

/// The History tab's rail: the person, the acceptance sentence and the way
/// back to the board. Range, assistants and project moved to the bar on top
/// of the picture (`LedgerPane`) and are drawn there once. The picture itself
/// is `LedgerPane`, in the board's place. Nothing here refetches for a lens,
/// a person or a day.
struct HistoryView: View {
    @ObservedObject var client: DaemonClient
    @Binding var lens: LedgerLens
    @Binding var person: String
    @Binding var day: String
    @Binding var run: String
    var onBoard: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    personList
                    if let picture = currentPicture() {
                        acceptance(picture.acceptance)
                            .font(.system(size: 11))
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
            }
            Button(action: onBoard) {
                Text("Board")
                    .font(Theme.mono(11, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 8)
                    .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
            }
            .buttonStyle(.plain)
            .clickable()
            .padding(.horizontal, 14)
            .padding(.bottom, 10)
            .accessibilityLabel("Back to the board")
        }
        .task(id: "\(client.historyRange)\u{1}\(client.historyRoot)") {
            // Fetch on first appearance and on every range or project change,
            // but never re-fetch an answer already in hand — this query costs
            // seconds. The project is part of the identity because acceptance
            // comes back scoped to it and cannot be sliced here.
            if case .loaded(let report) = client.historyLoad,
               report.range == client.historyRange,
               report.effectiveness.root == client.historyRoot { return }
            await client.loadHistory(range: client.historyRange,
                                     root: client.historyRoot)
        }
    }

    private func currentPicture() -> LedgerPicture? {
        guard case .loaded(let report) = client.historyLoad else { return nil }
        return ledgerPicture(report: report, client: client, lens: lens,
                             person: person, day: day, run: run)
    }

    /// The acceptance sentence in two weights: the three counts bold, the
    /// rest faint. A reason sentence is drawn faint in one run.
    private func acceptance(_ sentence: String) -> Text {
        let split = LedgerWeekLayout.acceptanceSplit(sentence)
        return Text(split.lead).fontWeight(.semibold).foregroundStyle(Theme.dim)
            + Text(split.rest).foregroundStyle(Theme.faint)
    }

    private var personList: some View {
        VStack(alignment: .leading, spacing: 4) {
            kicker("Person")
            if let picture = currentPicture() {
                Button {
                    person = ""
                    run = ""
                } label: {
                    rowLabel("All", amount: nil, on: person.isEmpty)
                }
                .buttonStyle(.plain)
                .clickable()
                ForEach(picture.people, id: \.who) { row in
                    Button {
                        person = person == row.who ? "" : row.who
                        run = ""
                    } label: {
                        rowLabel(row.who, amount: row.amount, on: person == row.who)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                }
            }
        }
    }

    private func rowLabel(_ name: String, amount: String?, on: Bool) -> some View {
        HStack(spacing: 8) {
            Text(name)
                .font(Theme.mono(11, weight: on ? .semibold : .regular))
                .foregroundStyle(on ? Theme.phosphor : Theme.faint)
                .lineLimit(1)
            Spacer(minLength: 4)
            if let amount {
                Text(amount)
                    .font(.system(size: 10).monospacedDigit())
                    .foregroundStyle(Theme.faint)
            }
        }
        .padding(.vertical, 2)
    }

    private func kicker(_ text: String) -> some View {
        Text(text.uppercased())
            .font(Theme.mono(10, weight: .semibold))
            .tracking(0.8)
            .foregroundStyle(Theme.faint)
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
    @State private var gridTop: CGFloat = 0
    @State private var columnHeight: CGFloat = 0
    @State private var panelHeight: CGFloat = 0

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
        let spent = ledgerPicture(report: report, client: client, lens: .spent,
                                  person: person, day: day, run: run)
        let tokens = ledgerPicture(report: report, client: client, lens: .tokens,
                                   person: person, day: day, run: run)
        let desk = HistoryDesk.fold(
            report: report, spent: spent, tokens: tokens,
            projects: client.snapshot.board.projects,
            boardCards: client.snapshot.board.cards, lens: lens,
            claude: client.historyClaude, grok: client.historyGrok,
            selectedDay: day, query: query)
        let wide = viewport.width >= HistoryDeskLayout.wideThreshold
        return VStack(spacing: 0) {
            filterBar(subtitle: scope(spent.masthead))
            ScrollView {
                page(desk, report: report, aside: spent.aside, wide: wide)
            }
            .coordinateSpace(name: Self.space)
            .background(GeometryReader { geo in
                Color.clear.preference(key: DeskViewport.self, value: geo.size)
            })
            .onPreferenceChange(DeskViewport.self) { viewport = $0 }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.bg)
    }

    /// The masthead's first three parts: the span, the place and the
    /// assistants. The acceptance sentence is the rail's.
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
                      wide: Bool) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            tiles(desk)
            grid(desk, wide: wide)
            breakdowns(desk, wide: wide)
            VStack(alignment: .leading, spacing: 3) {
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
            .onPreferenceChange(DeskGridTop.self) { gridTop = $0 }
            .onPreferenceChange(DeskColumnHeight.self) { columnHeight = $0 }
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

    /// The day panel in the right column. It follows the scroll, never past
    /// the foot of the left column, and scrolls inside itself when it is
    /// taller than the window.
    private func pinned(_ desk: DeskPicture) -> some View {
        let cap = HistoryDeskLayout.panelCap(viewport: viewport.height)
        let shown = panelHeight > 0 ? min(panelHeight, cap) : cap
        let offset = HistoryDeskLayout.pinOffset(scrolled: -gridTop, columnHeight: columnHeight,
                                                 panelHeight: shown)
        return ScrollView {
            dayPanel(desk)
                .background(GeometryReader { geo in
                    Color.clear.preference(key: DeskPanelHeight.self, value: geo.size.height)
                })
        }
        .scrollIndicators(.hidden)
        .frame(width: HistoryDeskLayout.dayPanelWidth, height: shown)
        .onPreferenceChange(DeskPanelHeight.self) { panelHeight = $0 }
        .offset(y: offset)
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
