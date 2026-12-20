import SwiftUI

/// The Menu's History screen: the Mac's last seven days. A large title that
/// scrolls away, four tiles in a two-by-two grid (the week's token cost with
/// the dollar a provider reported beside it and never added in, the cards
/// worked, the busiest day, the usual day), then seven columns, one per local
/// day, each a bar stacked Claude / Grok / Codex on a value axis with a
/// dashed line at the average of the days that had a price. A day nothing
/// could be priced on reads "not priced", never $0.00. Pressing a day opens
/// its cards in a panel from the bottom; the costliest cards of the week
/// follow, then Claude's limit pressure.
///
/// The arithmetic is `LedgerWeek`, the Mac History's own fold, byte-pinned
/// (`test_ledger_week.py`), so the numbers here are the Mac's numbers. The
/// week is asked for when the screen appears and when it is pulled — never
/// on the poll, the background refresh or the widget — through the sealed
/// `history_week` read, relay first when away; that payload is not widened,
/// so a card is named by its id and the screen draws no figure the payload
/// does not carry. Read-only: nothing here writes. Held for the life of the
/// screen only; nothing goes to disk.
/// What the screen draws from a report, folded once when the report
/// arrives - never once per read in a body. The week's picture is
/// `LedgerWeek`'s fold; the lines are the day cards.
/// Where the week's failure line goes. It is above a held week when the
/// last ask over it failed, alone when there is nothing to show, and nowhere
/// while an ask is out or after one landed.
enum HistoryWeekFailure: Equatable {
    case none, aboveHeldWeek, alone

    static func place(hasPicture: Bool, asked: Bool, askFailed: Bool,
                      loading: Bool) -> HistoryWeekFailure {
        if loading { return .none }
        if hasPicture { return askFailed ? .aboveHeldWeek : .none }
        return asked ? .alone : .none
    }
}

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

struct HistoryWeekView: View {
    /// Only fetched from: nothing this screen reads moves with the client's
    /// own publisher, so it is not observed (a poll redraws nothing here).
    let client: PhoneClient
    @State private var report: HistoryWeekReport?
    @State private var fold = HistoryWeekFold(nil)
    @State private var loading = false
    /// A pull is out: the chatter line says so even over a held week.
    @State private var pulling = false
    @State private var asked = false
    /// The last ask got no answer; a held week may still be on screen.
    @State private var askFailed = false
    /// The day whose cards the bottom panel shows; nil is closed.
    @State private var openDay: String?
    /// The card opened inside the panel.
    @State private var openCard: String?
    /// History's insights (`HistoryInsightsSection`): the range the switch
    /// shows, the answer held for it and whether the last ask failed.
    @State private var insightsRange = "30d"
    @State private var insights: Insights.Report?
    @State private var insightsFailed = false

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// The plot's height, the axis column's width and the limit chart's track.
    private static let plotHeight: CGFloat = 120
    private static let axisWidth: CGFloat = 44
    private static let segmentFloor: CGFloat = 2
    private static let pressureHeight: CGFloat = 56
    /// The strip's full width at accessibility sizes, where a day is a row.
    private static let stripWidth: CGFloat = 180
    /// The bottom panel's share of the screen's height.
    private static let panelShare: CGFloat = 0.78

    private var picture: LedgerWeek.Picture? { fold.picture }

    private var lines: [HistoryWeekCardLine] { fold.lines }

    /// The one place a report lands: held and folded together.
    private func adopt(_ next: HistoryWeekReport?) {
        report = next
        fold = HistoryWeekFold(next)
    }

    var body: some View {
        GeometryReader { screen in
            ZStack(alignment: .bottom) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        PromptLine(path: "~/history")
                        if client.snapshot.board.historyInsightsSupported {
                            HistoryInsightsSection(
                                report: insights, range: $insightsRange,
                                loading: loading && insights == nil, failed: insightsFailed)
                        }
                        // A held week is already drawn: the line is for a screen
                        // with nothing to show yet, and for a pull over one
                        // (every pull talks).
                        if (loading && picture == nil) || pulling {
                            AgentChatterView(.line, wait: .refreshing, seed: "history",
                                             spoken: "Checking with the Mac")
                                .id("history")
                        }
                        // A failed ask over a held week says so above the
                        // held picture, which stays.
                        if failurePlace == .aboveHeldWeek {
                            failureBlock
                        }
                        if let picture {
                            title(picture)
                            tiles(picture)
                            week(picture)
                            legend
                            costliest
                            if let limits = report?.limits.pressure() {
                                pressure(limits)
                            }
                        } else if failurePlace == .alone {
                            failureBlock
                        }
                    }
                    .padding(.vertical, 12)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                if let key = openDay, picture != nil {
                    dayPanel(key, height: screen.size.height * Self.panelShare)
                        .transition(reduceMotion ? .opacity : .move(edge: .bottom))
                }
            }
        }
        .animation(Motion.animation(.easeOut(duration: 0.2), reduced: reduceMotion),
                   value: openDay)
        .background(Theme.bg)
        .tint(Theme.phosphor)
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulling = true
            await load()
            pulling = false
        }
        .task { await load() }
        .rereadWhileShowing { await load() }
        .onChange(of: insightsRange) { _, _ in
            insights = client.heldHistoryInsights(range: insightsRange)
            Task { await loadInsights() }
        }
        .navigationTitle("history")
        .navigationBarTitleDisplayMode(.large)
        .decryptSurface("HistoryWeekView")
    }

    /// The failure line and its Retry: the whole screen's answer when there
    /// is no week, and a line above the held week when only the ask failed.
    private var failurePlace: HistoryWeekFailure {
        HistoryWeekFailure.place(hasPicture: picture != nil, asked: asked,
                                 askFailed: askFailed, loading: loading)
    }

    @ViewBuilder private var failureBlock: some View {
        CommentLine(text: failure)
        DecryptButton("Retry") { Task { await load() } }
            .font(Theme.mono(12))
            .foregroundStyle(Theme.phosphor)
            .frame(minHeight: 44)
            .padding(.horizontal, 14)
            .accessibilityLabel("Retry")
            .accessibilityHint("Asks the Mac for the week again")
    }

    /// The Mac's own sentence where it sent one; otherwise the Mac did not
    /// answer at all.
    private var failure: String {
        if let report, !report.available {
            return report.reason.isEmpty ? "the Mac could not read the week" : report.reason
        }
        return "the Mac is out of reach"
    }

    private func load() async {
        // The last week read draws at once; the ask below revalidates it.
        if report == nil, let held = client.heldHistoryWeek() { adopt(held) }
        loading = true
        // The insights ask runs beside the week and never holds it: a slow
        // 90-day compute or the away relay must not keep the week on
        // "loading" once its own answer is in.
        Task { await loadInsights() }
        let fetched = await client.historyWeek()
        loading = false
        asked = true
        // A failed ask keeps the week already on screen, and says so.
        askFailed = fetched == nil
        if let fetched { adopt(fetched) } else if report?.available != true { adopt(nil) }
    }

    /// The insights ask: held answer first, then the Mac's, for the range on
    /// the switch. Only where the Mac says it serves the read.
    private func loadInsights() async {
        guard client.snapshot.board.historyInsightsSupported else { return }
        let asked = insightsRange
        if insights == nil { insights = client.heldHistoryInsights(range: asked) }
        let fetched = await client.historyInsights(range: asked)
        // A late answer for a range the switch has left is dropped.
        guard asked == insightsRange else { return }
        insightsFailed = fetched == nil
        if let fetched { insights = fetched }
    }

    private func show(_ day: String?) {
        openDay = day
        openCard = nil
    }

    // MARK: - The title and the tiles

    private func title(_ picture: LedgerWeek.Picture) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("token cost · Claude, Grok and Codex")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(cautions, id: \.self) { line in
                Text(line)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(picture.span)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 14)
    }

    /// What makes the total a floor rather than the week, said in words.
    private var cautions: [String] {
        var lines: [String] = []
        if report?.truncated == true { lines.append("some cards were left out") }
        if report?.partial == true { lines.append("the Mac's history is a partial read") }
        if report?.codexHistoryPartial == true { lines.append("Codex history is still being read") }
        return lines
    }

    /// Two by two, or one column at accessibility sizes where a tile's words
    /// would otherwise be cut.
    @ViewBuilder
    private func tiles(_ picture: LedgerWeek.Picture) -> some View {
        let busiest = HistoryWeekCards.busiest(picture.days)
        let grid = [GridItem(.flexible(), spacing: 8, alignment: .top),
                    GridItem(.flexible(), spacing: 8, alignment: .top)]
        let columns = dynamicTypeSize.isAccessibilitySize ? [GridItem(.flexible())] : grid
        LazyVGrid(columns: columns, alignment: .leading, spacing: 8) {
            costTile(picture)
            tile("cards worked", "\(lines.count)",
                 picture.unpriced > 0 ? "\(picture.unpriced) \(LedgerWeek.notPriced)" : "this week")
            if let busiest {
                DecryptButton { show(busiest.day) } label: {
                    tileBody("busiest day", "\(busiest.weekday) \(busiest.dayNumber)",
                             busiest.figure, private: true)
                }
                .accessibilityLabel("Busiest day, \(busiest.weekday) \(busiest.dayNumber), \(busiest.figure)")
                .accessibilityHint("Opens that day's cards")
            } else {
                tile("busiest day", LedgerWeek.dash, LedgerWeek.notPriced)
            }
            tile("usual day", picture.usual.map { LedgerWeek.usd($0) } ?? LedgerWeek.dash,
                 "median of the seven", private: picture.usual != nil)
        }
        .padding(.horizontal, 14)
    }

    private func costTile(_ picture: LedgerWeek.Picture) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("token cost")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            Text(picture.total)
                .font(Theme.mono(22, weight: .semibold))
                .foregroundStyle(picture.anyTokenCost ? Theme.phosphorBright : Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive()
                .accessibilityLabel(picture.anyTokenCost
                                    ? "Token cost, last seven days: \(picture.total)"
                                    : "Last seven days: \(LedgerWeek.notPriced)")
            if let reported = picture.reported {
                Text("\(reported) — not added in")
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius).strokeBorder(Theme.hair, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
        .accessibilityElement(children: .combine)
    }

    private func tile(_ label: String, _ value: String, _ sub: String,
                      private hidden: Bool = false) -> some View {
        tileBody(label, value, sub, private: hidden)
            .accessibilityElement(children: .combine)
    }

    private func tileBody(_ label: String, _ value: String, _ sub: String,
                          private hidden: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
            Text(value)
                .font(Theme.mono(22, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive(hidden)
            Text(sub)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive(hidden)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius).strokeBorder(Theme.hair, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius))
    }

    // MARK: - The seven days

    @ViewBuilder
    private func week(_ picture: LedgerWeek.Picture) -> some View {
        let top = HistoryWeekCards.niceMax(picture.days.map(\.tokenCost).max() ?? 0)
        if dynamicTypeSize.isAccessibilitySize {
            VStack(alignment: .leading, spacing: 10) {
                if let average = HistoryWeekCards.average(picture.days) {
                    Text("average \(HistoryWeekCards.axis(average)) on a day with a price")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(picture.days, id: \.day) { column in
                    row(column, scale: top)
                }
            }
            .padding(.horizontal, 14)
        } else {
            chart(picture, top: top)
                .padding(.horizontal, 10)
        }
    }

    /// The value axis (zero, half, the round maximum), a hairline at each,
    /// the dashed average and one pressable tower per day.
    private func chart(_ picture: LedgerWeek.Picture, top: Double) -> some View {
        let average = HistoryWeekCards.average(picture.days)
        return HStack(alignment: .top, spacing: 4) {
            ZStack(alignment: .topTrailing) {
                Color.clear
                ForEach([0.0, 0.5, 1.0], id: \.self) { fraction in
                    Text(HistoryWeekCards.axis(top * fraction))
                        .font(Theme.mono(9))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                        .offset(y: height(of: fraction) - 6)
                }
            }
            .frame(width: Self.axisWidth, height: Self.plotHeight)
            .accessibilityHidden(true)
            ZStack(alignment: .topLeading) {
                ForEach([0.0, 0.5, 1.0], id: \.self) { fraction in
                    Rectangle().fill(Theme.hair).frame(height: 1)
                        .offset(y: height(of: fraction))
                        .accessibilityHidden(true)
                }
                HStack(alignment: .top, spacing: 2) {
                    ForEach(picture.days, id: \.day) { column in
                        tower(column, top: top)
                            .frame(maxWidth: .infinity, alignment: .top)
                    }
                }
                if let average {
                    averageLine(average, top: top)
                }
            }
        }
    }

    private func height(of fraction: Double) -> CGFloat {
        Self.plotHeight - CGFloat(fraction) * Self.plotHeight
    }

    private func averageLine(_ value: Double, top: Double) -> some View {
        let y = Self.plotHeight - CGFloat(min(value / max(top, 0.0001), 1)) * Self.plotHeight
        return ZStack(alignment: .topTrailing) {
            Rectangle().fill(Color.clear).frame(height: 1)
                .overlay(alignment: .leading) {
                    HStack(spacing: 3) {
                        ForEach(0..<40, id: \.self) { _ in
                            Rectangle().fill(Theme.dim).frame(width: 4, height: 1)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .clipped()
                }
                .offset(y: y)
            Text("avg \(HistoryWeekCards.axis(value))")
                .font(Theme.mono(9))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
                .offset(y: y - 13)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    /// One day at ordinary sizes: the stacked bar on the axis, the reported
    /// dollar as a thin tick beside it, and the weekday. The whole column
    /// opens the day's cards.
    private func tower(_ column: LedgerWeek.Column, top: Double) -> some View {
        let open = openDay == column.day
        return DecryptButton { show(open ? nil : column.day) } label: {
            VStack(spacing: 4) {
                ZStack(alignment: .bottom) {
                    Color.clear
                    bar(column, top: top)
                }
                .frame(height: Self.plotHeight)
                Text(figure(column))
                    .font(Theme.mono(9))
                    .foregroundStyle(column.anyTokenCost ? Theme.phosphorBright : Theme.dim)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                Text("\(column.weekday) \(column.dayNumber)")
                    .font(Theme.mono(9))
                    .foregroundStyle(open ? Theme.phosphor : Theme.faint)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.vertical, 2)
            .background(open ? Theme.phosphor.opacity(0.12) : Color.clear)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
            .accessibilityLabel(HistoryWeekWords.spoken(column))
        }
        .accessibilityHint("Opens that day's cards")
        .accessibilityAddTraits(open ? .isSelected : [])
    }

    private func bar(_ column: LedgerWeek.Column, top: Double) -> some View {
        let segments = LedgerWeek.segments(column)
        return ZStack(alignment: .bottom) {
            VStack(spacing: 0) {
                if segments.isEmpty {
                    Rectangle().fill(Theme.line).frame(height: 1)
                } else {
                    ForEach(segments, id: \.provider) { segment in
                        Rectangle()
                            .fill(ink(segment.provider))
                            .frame(height: length(segment.value, scale: top,
                                                  full: Self.plotHeight))
                    }
                }
            }
            .frame(maxWidth: 22)
            if let reported = column.reported, reported > 0 {
                Rectangle().fill(Theme.phosphorBright)
                    .frame(maxWidth: 28, minHeight: 1.5, maxHeight: 1.5)
                    .padding(.bottom, min(CGFloat(reported / max(top, 0.0001)), 1) * Self.plotHeight)
                    .frame(maxHeight: .infinity, alignment: .bottom)
            }
        }
    }

    /// One day at accessibility sizes: the weekday, a horizontal strip, then
    /// the figure and the reported mark, each on its own wrapping line.
    private func row(_ column: LedgerWeek.Column, scale: Double) -> some View {
        DecryptButton { show(column.day) } label: {
            VStack(alignment: .leading, spacing: 4) {
                Text("\(column.weekday) \(column.dayNumber)")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 0) {
                    let segments = LedgerWeek.segments(column)
                    if segments.isEmpty {
                        Rectangle().fill(Theme.line).frame(width: Self.stripWidth, height: 1)
                    } else {
                        ForEach(segments, id: \.provider) { segment in
                            Rectangle()
                                .fill(ink(segment.provider))
                                .frame(width: length(segment.value, scale: scale,
                                                     full: Self.stripWidth),
                                       height: 10)
                        }
                    }
                }
                Text(figure(column))
                    .font(Theme.mono(12))
                    .foregroundStyle(column.anyTokenCost ? Theme.phosphorBright : Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                if let mark = column.reportedMark {
                    Text(mark)
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityLabel(HistoryWeekWords.spoken(column))
        }
        .accessibilityHint("Opens that day's cards")
    }

    /// The figure under a bar: the token cost, the dash where nothing could
    /// be priced, a dash too beside a figure part of which was not priced,
    /// and a quiet dot on a day nothing happened — never $0.00 for no money.
    private func figure(_ column: LedgerWeek.Column) -> String {
        if column.figure.isEmpty { return "·" }
        if column.unknown, column.figure != LedgerWeek.dash {
            return "\(column.figure) \(LedgerWeek.dash)"
        }
        return column.figure
    }

    private func length(_ value: Double, scale: Double, full: CGFloat) -> CGFloat {
        guard scale > 0 else { return Self.segmentFloor }
        return max(Self.segmentFloor, CGFloat(value / scale) * full)
    }

    /// Claude green, Grok the control ink, Codex the bright text ink. Never
    /// amber (your turn) and never red (needs you); the legend names all
    /// three in words, so ink is never the only signal.
    private func ink(_ provider: String) -> Color {
        switch provider {
        case "grok": return Theme.control
        case "codex": return Theme.phosphorBright
        default: return Theme.phosphor
        }
    }

    // MARK: - The legend

    private var legend: some View {
        let providers = ["claude", "grok", "codex"]
        return VStack(alignment: .leading, spacing: 6) {
            if dynamicTypeSize.isAccessibilitySize {
                ForEach(providers, id: \.self) { provider in
                    swatch(HistoryWeekWords.name(provider), ink(provider))
                }
            } else {
                HStack(spacing: 14) {
                    ForEach(providers, id: \.self) { provider in
                        swatch(HistoryWeekWords.name(provider), ink(provider))
                    }
                }
            }
            Text("Claude · Grok · Codex, in that order in each bar; the dashed line is the average of the days with a price")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text("\(LedgerWeek.dash) \(LedgerWeek.notPriced)")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text("A dollar a provider reported sits beside the total, as a thin tick on the bar, and is not added in.")
                .font(Theme.prose(12))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 14)
        .padding(.top, 4)
    }

    private func swatch(_ name: String, _ color: Color) -> some View {
        HStack(spacing: 6) {
            Rectangle()
                .fill(color)
                .frame(width: 10, height: 10)
                .accessibilityHidden(true)
            Text(name)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    // MARK: - The costliest cards

    @ViewBuilder
    private var costliest: some View {
        let top = HistoryWeekCards.costliest(lines)
        if !top.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text("costliest cards")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityAddTraits(.isHeader)
                ForEach(top) { line in
                    DecryptButton { openCardsDay(line) } label: {
                        cardBody(line, open: false)
                            .accessibilityElement(children: .combine)
                            .accessibilityLabel(spoken(line))
                    }
                    .accessibilityHint("Opens its day")
                }
            }
            .padding(.horizontal, 14)
            .padding(.top, 4)
        }
    }

    private func openCardsDay(_ line: HistoryWeekCardLine) {
        show(line.day)
        openCard = line.id
    }

    // MARK: - A day's cards, from the bottom

    /// The day's panel: its figure and every card that ran that day, largest
    /// first. Pressing a card opens its phase costs in place. Closed by the
    /// Close button or a press outside; the screen behind keeps its place.
    private func dayPanel(_ key: String, height: CGFloat) -> some View {
        let day = picture?.days.first { $0.day == key }
        let cards = HistoryWeekCards.onDay(lines, key)
        return ZStack(alignment: .bottom) {
            Theme.canvas.opacity(0.6)
                .ignoresSafeArea()
                .onTapGesture { show(nil) }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline) {
                    Text(day.map { "\($0.weekday) \($0.dayNumber)" } ?? key)
                        .font(Theme.mono(16, weight: .semibold))
                        .foregroundStyle(Theme.phosphorBright)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    Spacer(minLength: 8)
                    DecryptButton("Close") { show(nil) }
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.phosphor)
                        .frame(minWidth: 44, minHeight: 44)
                        .accessibilityLabel("Close the day's cards")
                }
                if let day {
                    Text(HistoryWeekWords.spoken(day))
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                        .privacySensitive()
                }
                ScrollView {
                    VStack(alignment: .leading, spacing: 6) {
                        if cards.isEmpty {
                            Text("No card started its first run this day. Any money on it went to sessions that are on no card.")
                                .font(Theme.prose(12))
                                .foregroundStyle(Theme.dim)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        ForEach(cards) { line in
                            DecryptButton { openCard = openCard == line.id ? nil : line.id } label: {
                                cardBody(line, open: openCard == line.id)
                                    .accessibilityElement(children: .combine)
                                    .accessibilityLabel(spoken(line))
                            }
                            .accessibilityHint(openCard == line.id ? "Closes the details"
                                               : "Opens the details")
                            .accessibilityAddTraits(openCard == line.id ? .isSelected : [])
                        }
                    }
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 14)
            .frame(maxWidth: .infinity, maxHeight: height, alignment: .topLeading)
            .background(Theme.bar)
            .overlay(alignment: .top) { Rectangle().fill(Theme.line).frame(height: 1) }
            .clipShape(UnevenRoundedRectangle(topLeadingRadius: 16, topTrailingRadius: 16))
            .accessibilityAddTraits(.isModal)
        }
    }

    /// One card: its id, the providers' ink, the cost and a share bar, and
    /// under it — when opened — the phase costs, the reported dollar and runs.
    private func cardBody(_ line: HistoryWeekCardLine, open: Bool) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text("card \(HistoryWeekCards.short(line.id))")
                    .font(Theme.mono(12, weight: .medium))
                    .foregroundStyle(open ? Theme.phosphor : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 4)
                Text(line.token.map { LedgerWeek.usd($0) } ?? LedgerWeek.notPriced)
                    .font(Theme.mono(12, weight: .semibold))
                    .foregroundStyle(line.token == nil ? Theme.dim : Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
            }
            Text("\(HistoryWeekWords.name(line.provider)) · \(line.runs) run\(line.runs == 1 ? "" : "s") · "
                 + line.phases.map(\.name).joined(separator: ", "))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Rectangle().fill(Theme.hair).frame(height: 4)
                .overlay(alignment: .leading) {
                    GeometryReader { geo in
                        Rectangle().fill(ink(line.provider))
                            .frame(width: geo.size.width * CGFloat(line.share))
                    }
                }
                .accessibilityHidden(true)
            if open {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(line.phases, id: \.name) { phase in
                        pair(phase.name, phase.cost.map { LedgerWeek.usd($0) } ?? LedgerWeek.notPriced)
                    }
                    if let reported = line.reported {
                        pair("reported, not added in", LedgerWeek.usd(reported))
                    }
                }
                .padding(.top, 4)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.well)
        .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
            .strokeBorder(open ? Theme.phosphor : Theme.hair, lineWidth: 1))
        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius))
    }

    private func pair(_ key: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(key).foregroundStyle(Theme.faint)
            Spacer(minLength: 8)
            Text(value).foregroundStyle(Theme.phosphorBright).privacySensitive()
        }
        .font(Theme.mono(11))
        .fixedSize(horizontal: false, vertical: true)
    }

    private func spoken(_ line: HistoryWeekCardLine) -> String {
        var parts = ["card \(HistoryWeekCards.short(line.id))",
                     line.token.map { LedgerWeek.usd($0) } ?? LedgerWeek.notPriced,
                     HistoryWeekWords.name(line.provider)]
        if let reported = line.reported { parts.append(LedgerWeek.reportedWords(reported)) }
        return parts.joined(separator: ", ")
    }

    // MARK: - Claude's limit pressure

    /// The same chart the Mac's History draws, folded by `LimitPressure`:
    /// one column per slice of the week on a 0–100% track, a five-hour bar,
    /// a seven-day tick and a hairline at each reset. An unmeasured slice is
    /// an empty track. The columns carry no text and are hidden from
    /// VoiceOver; the group speaks the peaks. Neither amber nor red.
    private func pressure(_ picture: LimitPressure.Picture) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(picture.headline)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            HStack(alignment: .bottom, spacing: 1) {
                ForEach(Array(picture.columns.enumerated()), id: \.offset) { _, column in
                    pressureColumn(column)
                }
            }
            .frame(height: Self.pressureHeight)
            Text("5h budget · 7d tick · | reset")
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 14)
        .padding(.top, 8)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(picture.spoken)
    }

    private func pressureColumn(_ column: LimitPressure.Column) -> some View {
        ZStack(alignment: .bottom) {
            Color.clear
            if let h = LimitPressure.height(column.fiveHour) {
                Rectangle().fill(Theme.phosphor)
                    .frame(height: max(1, CGFloat(h) * Self.pressureHeight))
            }
            if let h = LimitPressure.height(column.sevenDay) {
                Rectangle().fill(Theme.phosphorBright)
                    .frame(height: 2)
                    .padding(.bottom, max(0, CGFloat(h) * Self.pressureHeight - 2))
            }
            if column.reset {
                Rectangle().fill(Theme.hair)
                    .frame(width: 1)
                    .frame(maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity)
    }
}
