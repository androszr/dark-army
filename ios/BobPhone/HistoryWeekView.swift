import SwiftUI

/// The Menu's History screen: one page under one choice of time. Week draws
/// the Mac's last seven days (one sentence, seven bars, the busiest day's
/// cards by name); Month and 3 months draw the Mac's insights (headline, sub
/// and daily trend). Every time shows the Mac's three figures, the slowest
/// part, who did the work and What to do next (`HistoryInsightsSection`). A
/// press on a bar opens the day as a half sheet.
///
/// The arithmetic is `LedgerWeek`, the Mac History's own fold, byte-pinned
/// (`test_ledger_week.py`), and the insights are the Mac's words
/// (`Insights`, byte-pinned): no figure is worked out here. The week is asked
/// for when the screen appears, when it is pulled and on a re-read while it
/// is shown — never on the poll, the background refresh or the widget —
/// through the sealed `history_week` read; its payload is not widened, so a
/// card's title is looked up on the board the phone already holds, by its
/// exact id. Read-only: nothing here writes. Held for the life of the screen
/// only; nothing goes to disk.

/// What the screen draws from a report, folded once when the report
/// arrives - never once per read in a body.
struct HistoryWeekFold {
    let picture: LedgerWeek.Picture?
    let lines: [HistoryWeekCardLine]

    init(_ report: HistoryWeekReport?) {
        if let report, report.available {
            let input = report.asLedgerInput()
            picture = LedgerWeek.picture(cards: input.cards, others: input.others)
        } else {
            picture = nil
        }
        lines = HistoryWeekCards.lines(report?.cards ?? [])
    }
}

/// The two report pages History pushes.
enum HistoryReportPage: String, Identifiable, Hashable {
    case agents, lifecycle
    var id: String { rawValue }
}

/// One card as the day's list and the sheet draw it.
struct HistoryCardRow: Equatable, Identifiable {
    let id: String
    var name: HistoryRules.Name?
    var cost: Double?
    var reported: Double?
    var phases: [HistoryWeekCardLine.Phase] = []
    /// Empty and 0 where the Mac did not say.
    var provider = ""
    var runs = 0
    /// The whole finished column was read, so a card with no name has left.
    var finishedKnown = false

    var title: String {
        name?.title ?? HistoryRules.missingTitle(finishedKnown: finishedKnown)
    }
    var costWords: String { cost.map { LedgerWeek.usd($0) } ?? LedgerWeek.notPriced }

    /// The one phase of a card on the board costs what the line already says,
    /// so it is named without its price.
    private var phasesPriced: Bool { name == nil || phases.count > 1 }

    var detailHasMoney: Bool {
        reported != nil || (phasesPriced && !phases.isEmpty)
    }

    /// The project, who ran it, how often, and each phase with its cost.
    var detail: String {
        var parts: [String] = []
        if let name, !name.project.isEmpty { parts.append(name.project) }
        if !provider.isEmpty { parts.append(HistoryWeekWords.name(provider)) }
        if runs > 0 { parts.append(runs == 1 ? "1 run" : "\(runs) runs") }
        for phase in phases {
            let cost = phase.cost.map { LedgerWeek.usd($0) } ?? LedgerWeek.notPriced
            if phasesPriced {
                parts.append("\(phase.name) \(cost)")
            } else if phase.name != "run" {
                parts.append(phase.name)
            }
        }
        if let reported { parts.append("\(LedgerWeek.reportedWords(reported)), not added in") }
        return parts.joined(separator: " · ")
    }

    var spoken: String {
        [title, costWords, detail].filter { !$0.isEmpty }.joined(separator: ", ")
    }
}

/// The pressed day, handed to the sheet and kept there, so a check-in cannot
/// empty it.
struct HistoryDay: Identifiable, Equatable {
    let id: String
    var title = ""
    var total = ""
    var reported: String?
    var rows: [HistoryCardRow] = []

    var summary: String {
        var words = "\(HistoryRules.count(rows.count))"
        if !total.isEmpty { words += ", \(total)" }
        if let reported { words += " · \(reported), not added in" }
        return words
    }
}

/// The screen drawn from data that was handed to it, for a picture: it asks
/// the Mac for nothing.
struct HistoryPreview {
    var range = HistoryRules.week
    var week = Fetched<HistoryWeekReport>()
    var figures = Fetched<Insights.Report>()
    var counted = false
    var day: String?
    var finishedKnown = true
}

struct HistoryWeekView: View {
    /// Only fetched from: nothing this screen reads moves with the client's
    /// own publisher, so it is not observed (a poll redraws nothing here).
    let client: PhoneClient
    private let preview: HistoryPreview?
    @State private var range: String
    @State private var week: Fetched<HistoryWeekReport>
    @State private var fold: HistoryWeekFold
    /// The insights answers, by the time they were asked for, so an answer is
    /// never drawn under another word.
    @State private var figures: [String: Fetched<Insights.Report>]
    @State private var names: [String: HistoryRules.Name] = [:]
    /// The finished column as History read it for itself, whether it is whole,
    /// and the board's marks it was read under.
    @State private var finished: [BoardCard] = []
    @State private var finishedKnown: Bool
    @State private var finishedStamp = ""
    /// The cards the last whole read was asked about; nil before one.
    @State private var checked: Set<String>?
    @State private var lookingUp = false
    @State private var counted: Bool
    @State private var openDay: HistoryDay?
    /// A card pressed inside the day sheet: it opens once the sheet is gone.
    @State private var pendingCard: String?
    @State private var reportPage: HistoryReportPage?

    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    private static let plotHeight: CGFloat = 130
    private static let pressureHeight: CGFloat = 56

    init(client: PhoneClient, preview: HistoryPreview? = nil) {
        self.client = client
        self.preview = preview
        let report = preview?.week.value
        _range = State(initialValue: preview?.range ?? HistoryRules.opening(insights: true))
        _week = State(initialValue: preview?.week ?? Fetched())
        _fold = State(initialValue: HistoryWeekFold(report))
        _figures = State(initialValue: preview.map { [$0.range: $0.figures] } ?? [:])
        _counted = State(initialValue: preview?.counted ?? false)
        _finishedKnown = State(initialValue: preview?.finishedKnown ?? false)
    }

    private var insightsSupported: Bool {
        client.snapshot.board.historyInsightsSupported
    }

    /// Week alone where the Mac has no insights.
    private var shownRange: String {
        insightsSupported ? range : HistoryRules.week
    }

    private var shownFigures: Fetched<Insights.Report> {
        figures[shownRange] ?? Fetched()
    }

    private var emptyPage: LookEmptyPage {
        LookEmptyPage(symbol: "chart.bar", title: "Nothing to show yet",
                      detail: "Cards show here once they have run.")
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if insightsSupported {
                    LookSegments(items: Insights.ranges.map { ($0, HistoryRules.rangeLabel($0)) },
                                 choice: rangeChoice)
                }
                if shownRange == HistoryRules.week {
                    weekPage
                } else {
                    monthPage
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.bottom, Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "History") },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .tint(Look.accent)
        .navigationTitle("history")
        .navigationDestination(item: $reportPage) { page in
            switch page {
            case .agents: PhoneAgentReport(client: client)
            case .lifecycle: PhoneLifecycleReport(client: client)
            }
        }
        .sheet(item: $openDay, onDismiss: openPendingCard) { day in
            HistoryDaySheet(day: day) { card in
                pendingCard = card
                openDay = nil
            }
            .lookSheet()
        }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load(asked: true)
        }
        .task {
            resolveNames()
            if let key = preview?.day { open(key) }
            await load()
        }
        .rereadWhileShowing { await load() }
        // The finished cards arrive after the week on a cold start; a name
        // still missing is looked up again, and only a change redraws.
        .onReceive(client.objectWillChange.receive(on: RunLoop.main)) { _ in
            if fold.lines.contains(where: { names[$0.id] == nil }) { resolveNames() }
        }
        .onChange(of: range) { _, _ in
            Task { await loadFigures() }
        }
    }

    private var rangeChoice: Binding<String> {
        Binding(get: { range }, set: { next in
            guard next != range else { return }
            range = next
            PhoneAnalytics.shared.historyRangeChanged(range: next)
        })
    }

    // MARK: - Loading

    private func retry() {
        week.retrying()
        figures[shownRange]?.retrying()
        Task { await load(asked: true) }
    }

    /// `asked`: the person pulled or pressed Try again, so nothing is skipped.
    private func load(asked: Bool = false) async {
        guard preview == nil else { return }
        // The last week read draws at once; the ask below revalidates it.
        if let held = client.heldHistoryWeek() {
            week.hold(held, isEmpty: { !$0.available })
            adopt()
        }
        // The insights ask runs beside the week and never holds it: a slow
        // 90-day compute or the away relay must not keep the week on
        // loading once its own answer is in.
        Task { await loadFigures() }
        let fetched = await client.historyWeek()
        if let fetched, fetched.available {
            week.take(fetched, isEmpty: { _ in false })
        } else {
            week.take(nil, reason: fetched?.reason ?? "", isEmpty: { _ in false })
        }
        adopt()
        await lookUpNames(asked: asked)
    }

    /// A card with no name on the board is looked for in the whole finished
    /// column. Asked only from `load()`, never by the poll. One read, whole or
    /// short, stands until the column or the week's cards change; then it is
    /// read again even with every name found, so a deleted card loses its own.
    private func lookUpNames(asked: Bool) async {
        guard !lookingUp, !finished.isEmpty
                || fold.lines.contains(where: { names[$0.id] == nil }) else { return }
        let stamp = client.snapshot.board.doneClearToken + "/"
            + client.snapshot.board.doneViewToken
            + "/" + fold.lines.map(\.id).joined(separator: ",")
        guard asked || stamp != finishedStamp else { return }
        let ids = Set(fold.lines.map(\.id))
        lookingUp = true
        defer { lookingUp = false }
        guard let found = await client.finishedCards() else {
            finishedKnown = false
            return
        }
        // Left half way (the page closed, the app went behind): not a read.
        guard !Task.isCancelled, client.departedAt == nil else { return }
        finished = found.complete ? found.cards
            : PhoneClient.spliceDone(found.cards, archive: finished)
        finishedKnown = found.complete
        if found.complete { checked = ids }
        finishedStamp = stamp
        resolveNames()
    }

    /// The insights ask: held answer first, then the Mac's, for the time
    /// chosen. Only where the Mac says it serves the read.
    private func loadFigures() async {
        guard preview == nil, insightsSupported else { return }
        let asked = range
        var held = figures[asked] ?? Fetched()
        held.hold(client.heldHistoryInsights(range: asked), isEmpty: { _ in false })
        figures[asked] = held
        let fetched = await client.historyInsights(range: asked)
        guard HistoryRules.keeps(asked: asked, chosen: range) else { return }
        var next = figures[asked] ?? Fetched()
        next.take(fetched, isEmpty: { _ in false })
        figures[asked] = next
    }

    /// The one place a week lands: folded and named together.
    private func adopt() {
        fold = HistoryWeekFold(week.value)
        resolveNames()
    }

    private func resolveNames() {
        let found = HistoryRules.names(
            ids: fold.lines.map(\.id),
            cards: (client.snapshot.board.cards + finished).map {
                (id: $0.id, title: $0.title, project: $0.project)
            })
        if found != names { names = found }
    }

    // MARK: - The pages

    private var weekPage: some View {
        let failsWhole = HistoryRules.failsWhole(
            weekFailed: isFailed(week),
            figuresFailed: insightsSupported ? isFailed(shownFigures) : nil)
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            if failsWhole {
                FetchedPage(thing: "History", state: week, empty: emptyPage,
                            retry: retry) { _ in EmptyView() }
                section(nil)
            } else {
                FetchedPage(thing: "The week", state: week, empty: emptyPage,
                            retry: retry) { report in
                    weekHalf(report)
                }
                if insightsSupported {
                    FetchedPage(thing: "The figures", state: shownFigures,
                                empty: emptyPage, retry: retry) { report in
                        section(report)
                    }
                }
                // The two report pages need no figures.
                if shownFigures.value == nil { section(nil) }
                // Without the week, the parts of the time still have a home.
                if fold.picture == nil { howCounted(nil) }
                if let limits = week.value?.limits.pressure() {
                    pressure(limits)
                }
            }
        }
    }

    private var monthPage: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            FetchedPage(thing: "History", state: shownFigures, empty: emptyPage,
                        retry: retry) { report in
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    HistoryInsightsHeadline(report: report)
                    section(report)
                    howCounted(nil)
                }
            }
            if shownFigures.value == nil { section(nil) }
        }
    }

    private func isFailed<V>(_ fetched: Fetched<V>) -> Bool {
        if case .failed = fetched.state { return true }
        return false
    }

    private func section(_ report: Insights.Report?) -> some View {
        HistoryInsightsSection(
            report: report,
            lifecycle: client.snapshot.board.lifecycleSupported,
            agents: client.snapshot.board.agentReportSupported,
            open: { reportPage = $0 })
    }

    @ViewBuilder
    private func weekHalf(_ report: HistoryWeekReport) -> some View {
        if let picture = fold.picture {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                summary(picture, report: report)
                dayList(picture)
                costliest
                howCounted(picture)
            }
        }
    }

    // MARK: - The week's sentence and bars

    private func busiestKeys(_ picture: LedgerWeek.Picture) -> [String] {
        HistoryRules.busiest(picture.days.map {
            (day: $0.day, cost: $0.tokenCost, priced: $0.anyTokenCost)
        })
    }

    private func summary(_ picture: LedgerWeek.Picture,
                         report: HistoryWeekReport) -> some View {
        let busiest = busiestKeys(picture)
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                Text(HistoryRules.weekSentence(cards: fold.lines.count,
                                               total: picture.total,
                                               priced: picture.anyTokenCost))
                    .lookFont(.lead, .bold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
                    .accessibilityAddTraits(.isHeader)
                if !busiest.isEmpty {
                    Text(HistoryRules.busiestLine(busiest.map { HistoryRules.weekday($0) }))
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(HistoryRules.cautions(truncated: report.truncated,
                                              partial: report.partial,
                                              codexPartial: report.codexHistoryPartial),
                        id: \.self) { line in
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
                bars(picture, busiest: busiest)
            }
        }
    }

    @ViewBuilder
    private func bars(_ picture: LedgerWeek.Picture, busiest: [String]) -> some View {
        let top = picture.days.map(\.tokenCost).max() ?? 0
        if dynamicTypeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(picture.days, id: \.day) { column in
                    dayButton(column) {
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text("\(column.weekday) \(column.dayNumber)")
                                .lookFont(.strong, busiest.contains(column.day) ? .bold : .regular)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 8)
                            Text(figure(column))
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                                .privacySensitive()
                        }
                        .frame(minHeight: Look.Size.target)
                    }
                }
            }
        } else {
            HStack(alignment: .bottom, spacing: 8) {
                ForEach(picture.days, id: \.day) { column in
                    let filled = busiest.contains(column.day)
                    dayButton(column) {
                        VStack(spacing: 8) {
                            ZStack(alignment: .bottom) {
                                Color.clear
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .fill(filled ? Look.accent : Look.raised)
                                    .frame(height: barHeight(column.tokenCost, top: top))
                            }
                            .frame(height: Self.plotHeight)
                            Text(column.weekday)
                                .lookFont(.fine, filled ? .bold : .regular)
                                .foregroundStyle(filled ? Look.text : Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .frame(maxWidth: .infinity)
                    }
                }
            }
            .padding(.top, 4)
        }
    }

    private func barHeight(_ cost: Double, top: Double) -> CGFloat {
        guard top > 0, cost > 0 else { return 4 }
        return max(8, CGFloat(cost / top) * Self.plotHeight)
    }

    private func dayButton<Label: View>(_ column: LedgerWeek.Column,
                                        @ViewBuilder label: () -> Label) -> some View {
        let words = label()
        return DecryptButton { open(column.day) } label: {
            words.contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(HistoryWeekWords.spoken(column))
        .accessibilityHint("Opens that day's cards")
    }

    /// The figure of a day: the token cost, the dash where nothing could be
    /// priced, a dash too beside a figure part of which was not priced, and a
    /// quiet dot on a day nothing happened — never $0.00 for no money.
    private func figure(_ column: LedgerWeek.Column) -> String {
        if column.figure.isEmpty { return "·" }
        if column.unknown, column.figure != LedgerWeek.dash {
            return "\(column.figure) \(LedgerWeek.dash)"
        }
        return column.figure
    }

    // MARK: - The day's cards

    private func row(_ line: HistoryWeekCardLine) -> HistoryCardRow {
        HistoryCardRow(id: line.id, name: names[line.id], cost: line.token,
                       reported: line.reported, phases: line.phases,
                       provider: line.provider, runs: line.runs,
                       finishedKnown: HistoryRules.lookedFor(
                        line.id, known: finishedKnown, checked: checked))
    }

    private func open(_ key: String) {
        guard let column = fold.picture?.days.first(where: { $0.day == key }) else { return }
        openDay = HistoryDay(
            id: key, title: HistoryRules.dayTitle(key),
            total: column.figure.isEmpty ? "nothing spent" : figure(column),
            reported: column.reportedMark,
            rows: HistoryWeekCards.onDay(fold.lines, key).map(row))
    }

    private func openCard(_ id: String) {
        if let card = client.boardCard(id: id) ?? finished.first(where: { $0.id == id }) {
            sheets.show(.card(card))
        }
    }

    private func openPendingCard() {
        guard let id = pendingCard else { return }
        pendingCard = nil
        openCard(id)
    }

    @ViewBuilder
    private func dayList(_ picture: LedgerWeek.Picture) -> some View {
        let shown = HistoryRules.shownDay(busiest: busiestKeys(picture),
                                          cardDays: fold.lines.map(\.day))
        if let shown {
            let rows = HistoryWeekCards.onDay(fold.lines, shown).map(row)
            if !rows.isEmpty {
                Text(HistoryRules.weekday(shown))
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                LookCard { HistoryCardList(rows: rows, open: openCard) }
            }
        }
    }

    // MARK: - The costliest cards

    @ViewBuilder
    private var costliest: some View {
        let top = HistoryWeekCards.costliest(fold.lines)
        if !top.isEmpty {
            Text("Costliest cards")
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            LookCard { HistoryCardList(rows: top.map(row), open: openCard) }
        }
    }

    // MARK: - How this is counted

    /// The week's figures where there is a week, and every part of an average
    /// card's time for the time chosen. Nothing to say, nothing drawn.
    @ViewBuilder
    private func howCounted(_ picture: LedgerWeek.Picture?) -> some View {
        let lines = (picture.map(countedLines) ?? []) + timeParts
        if !lines.isEmpty { countedCard(lines) }
    }

    private var timeParts: [String] {
        guard let breakdown = shownFigures.value?.breakdown else { return [] }
        return HistoryRules.timeParts(lead: breakdown.lead,
                                      parts: breakdown.segments.map { (label: $0.label, text: $0.text) })
    }

    private func countedCard(_ lines: [String]) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 8) {
                DecryptButton { counted.toggle() } label: {
                    HStack {
                        Text("How this is counted")
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 8)
                        Image(systemName: counted ? "chevron.up" : "chevron.down")
                            .accessibilityHidden(true)
                            .foregroundStyle(Look.muted)
                    }
                    .frame(minHeight: Look.Size.target)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(counted ? .isSelected : [])
                if counted {
                    ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .privacySensitive()
                    }
                }
            }
        }
    }

    private func countedLines(_ picture: LedgerWeek.Picture) -> [String] {
        var lines = ["Token cost of Claude, Grok and Codex, \(picture.span)."]
        if let reported = picture.reported {
            lines.append("\(reported), not added in.")
        }
        if picture.unpriced > 0 {
            lines.append("\(picture.unpriced) \(LedgerWeek.notPriced).")
        }
        if let average = HistoryWeekCards.average(picture.days) {
            lines.append("Average \(HistoryWeekCards.axis(average)) on a day with a price.")
        }
        if let usual = picture.usual, usual > 0 {
            lines.append("Usual day \(LedgerWeek.usd(usual)), the median of the seven.")
        }
        lines.append(contentsOf: picture.days.map { HistoryWeekWords.spoken($0) })
        lines.append("A dollar a provider reported sits beside the total and is not added in.")
        return lines
    }

    // MARK: - Claude's limit pressure

    /// The same chart the Mac's History draws, folded by `LimitPressure`:
    /// one column per slice of the week on a 0–100% track, a five-hour bar,
    /// a seven-day tick and a hairline at each reset. An unmeasured slice is
    /// an empty track. The columns carry no text and are hidden from
    /// VoiceOver; the group speaks the peaks.
    private func pressure(_ picture: LimitPressure.Picture) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                Text(picture.headline)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(alignment: .bottom, spacing: 1) {
                    ForEach(Array(picture.columns.enumerated()), id: \.offset) { _, column in
                        pressureColumn(column)
                    }
                }
                .frame(height: Self.pressureHeight)
                Text("5h budget · 7d tick · | reset")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(picture.spoken)
    }

    private func pressureColumn(_ column: LimitPressure.Column) -> some View {
        ZStack(alignment: .bottom) {
            Color.clear
            if let h = LimitPressure.height(column.fiveHour) {
                Rectangle().fill(Look.accent)
                    .frame(height: max(1, CGFloat(h) * Self.pressureHeight))
            }
            if let h = LimitPressure.height(column.sevenDay) {
                Rectangle().fill(Look.text)
                    .frame(height: 2)
                    .padding(.bottom, max(0, CGFloat(h) * Self.pressureHeight - 2))
            }
            if column.reset {
                Rectangle().fill(Look.line)
                    .frame(width: 1)
                    .frame(maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity)
    }
}

/// Cards by name. One on the board is a press that opens it; one that left
/// says so and has no arrow.
struct HistoryCardList: View {
    let rows: [HistoryCardRow]
    let open: (String) -> Void
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(rows) { row in
                if row.name != nil {
                    DecryptButton { open(row.id) } label: {
                        content(row, arrow: true)
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint("Opens the card")
                } else {
                    content(row, arrow: false)
                }
                if row.id != rows.last?.id {
                    Rectangle().fill(Look.line).frame(height: 1)
                }
            }
        }
    }

    private func content(_ row: HistoryCardRow, arrow: Bool) -> some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            Image(systemName: arrow ? "checkmark.circle.fill" : "questionmark.circle")
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(arrow ? Look.accent : Look.muted)
                .frame(minWidth: LookRow.iconSide, minHeight: LookRow.iconSide)
                .background(RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
                    .fill(arrow ? Look.accentSoft : Look.raised))
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !row.detail.isEmpty {
                    Text(row.detail)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .privacySensitive(row.detailHasMoney)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            Text(row.costWords)
                .lookFont(.strong)
                .foregroundStyle(row.cost == nil ? Look.muted : Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive()
            if arrow, !dynamicTypeSize.isAccessibilitySize {
                Image(systemName: "chevron.right")
                    .accessibilityHidden(true)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.subtle)
            }
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityLabel(row.spoken)
    }
}

/// One day's half sheet: its total, then its cards with name, project and
/// cost.
struct HistoryDaySheet: View {
    @State private var day: HistoryDay
    private let open: (String) -> Void

    init(day: HistoryDay, open: @escaping (String) -> Void) {
        _day = State(initialValue: day)
        self.open = open
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(day.title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                Text(day.summary)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
                if day.rows.isEmpty {
                    Text("No card started its first run this day. Any money on it went "
                         + "to sessions that are on no card.")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    LookCard { HistoryCardList(rows: day.rows, open: open) }
                }
            }
            .padding(Look.Size.edge)
            .padding(.top, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}
