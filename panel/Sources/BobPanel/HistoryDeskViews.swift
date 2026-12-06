import SwiftUI

// The History tab's drawing: the tiles, the daily chart, the day panel and the
// panels under them. Every figure and word is `HistoryDesk`'s (and through it
// `LedgerFold`'s); this only decides where it sits. Colours are the panel's
// own tokens — Claude's green, Grok's dim, Codex's bright text; amber is
// "your turn" and is the waiting strip's alone, never money.

/// A provider's ink on the chart and in the swatches.
enum DeskInk {
    static func color(provider: String) -> Color {
        switch provider {
        case "grok": return Theme.dim
        case "codex": return Theme.phosphorBright
        default: return Theme.phosphor
        }
    }

    /// A phase dot. Never amber (your turn); the name sits beside the dot so
    /// the ink is not the only signal.
    static func color(phase: String) -> Color {
        switch phase {
        case "refinement": return Theme.dim
        case "implementation": return Theme.phosphor
        case "review": return Theme.phosphorBright
        case "verification": return Theme.control
        default: return Theme.faint
        }
    }
}

/// Where the pinned day panel sits. Pure arithmetic so it can be tested: the
/// panel follows the scroll by `scrolled` points, never past the foot of the
/// column it is pinned beside.
enum HistoryDeskLayout {
    /// The width below which the day panel drops under the chart.
    static let wideThreshold: CGFloat = 880
    static let dayPanelWidth: CGFloat = 340

    static func pinOffset(scrolled: CGFloat, columnHeight: CGFloat,
                          panelHeight: CGFloat) -> CGFloat {
        let room = max(columnHeight - panelHeight, 0)
        return min(max(scrolled, 0), room)
    }

    /// The tallest the pinned panel may be before it scrolls inside itself.
    static func panelCap(viewport: CGFloat) -> CGFloat {
        max(viewport - 24, 240)
    }
}

struct DeskPanel<Content: View>: View {
    let title: String
    var aside: String = ""
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(title)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .accessibilityAddTraits(.isHeader)
                if !aside.isEmpty {
                    Text(aside)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                }
            }
            content
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.bar))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.hair, lineWidth: 1))
    }
}

// MARK: - Tiles

struct DeskTileView: View {
    let tile: DeskTile
    let selected: Bool
    let action: () -> Void

    var body: some View {
        let edge = tile.amber ? Theme.amber : Theme.phosphor
        Button(action: action) {
            VStack(alignment: .leading, spacing: 3) {
                Text(tile.label.uppercased())
                    .font(Theme.mono(10, weight: .semibold))
                    .tracking(0.8)
                    .foregroundStyle(Theme.faint)
                Text(tile.value)
                    .font(.system(size: 22, weight: .semibold).monospacedDigit())
                    .foregroundStyle(tile.amber ? Theme.amber : Theme.phosphorBright)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                Text(tile.sub)
                    .font(.system(size: 11).monospacedDigit())
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
                DeskSpark(values: tile.series, ink: tile.amber ? Theme.amber : Theme.phosphor)
                    .frame(height: 26)
                    .padding(.top, 2)
                    .accessibilityHidden(true)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.bar))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .strokeBorder(selected ? edge : Theme.hair, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(tile.label), \(tile.value), \(tile.sub)")
        .accessibilityHint("Shows it on the chart")
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// The tile's trend over the range's days: a line and a soft fill, drawn on
/// the tile's own ink.
struct DeskSpark: View {
    let values: [Double]
    let ink: Color

    var body: some View {
        GeometryReader { geo in
            let points = Self.points(values, size: geo.size)
            ZStack {
                if points.count > 1 {
                    Path { path in
                        path.move(to: CGPoint(x: 0, y: geo.size.height))
                        for point in points { path.addLine(to: point) }
                        path.addLine(to: CGPoint(x: geo.size.width, y: geo.size.height))
                        path.closeSubpath()
                    }
                    .fill(ink.opacity(0.12))
                    Path { path in
                        path.move(to: points[0])
                        for point in points.dropFirst() { path.addLine(to: point) }
                    }
                    .stroke(ink, lineWidth: 1.5)
                }
            }
        }
    }

    static func points(_ values: [Double], size: CGSize) -> [CGPoint] {
        guard values.count > 1 else { return [] }
        let top = max(values.max() ?? 0, 0.0001)
        let step = size.width / CGFloat(values.count - 1)
        return values.enumerated().map { index, value in
            CGPoint(x: CGFloat(index) * step,
                    y: size.height - 2 - CGFloat(value / top) * (size.height - 6))
        }
    }
}

// MARK: - The chart

struct DeskChartView: View {
    let desk: DeskPicture
    let lens: LedgerLens
    let onPick: (String) -> Void
    let onStep: (Int) -> Void

    @State private var hover: String?
    @FocusState private var focused: Bool

    static let plotHeight: CGFloat = 190
    static let waitHeight: CGFloat = 30
    static let labelHeight: CGFloat = 14
    static let axisWidth: CGFloat = 46

    var body: some View {
        HStack(alignment: .top, spacing: 6) {
            axis
            plot
        }
        .overlay(alignment: readoutSide) { readout }
        .padding(4)
        .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
            .strokeBorder(focused ? Theme.phosphor : Color.clear, lineWidth: 1))
        .focusable()
        .focused($focused)
        .focusEffectDisabled()
        .onKeyPress(.leftArrow) { onStep(-1); return .handled }
        .onKeyPress(.rightArrow) { onStep(1); return .handled }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Daily chart")
        .accessibilityHint("Left and right arrows change the day")
    }

    private var axis: some View {
        ZStack(alignment: .topTrailing) {
            Color.clear
            ForEach(Array(desk.ticks.enumerated()), id: \.offset) { _, tick in
                Text(HistoryDesk.axisLabel(tick, lens: lens))
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.faint)
                    .offset(y: y(tick) - 6)
            }
            if lens != .waiting {
                Text("wait")
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.amber)
                    .offset(y: Self.plotHeight + Self.waitHeight - 16)
            }
        }
        .frame(width: Self.axisWidth,
               height: Self.plotHeight + Self.waitHeight + Self.labelHeight)
        .accessibilityHidden(true)
    }

    private func y(_ value: Double) -> CGFloat {
        Self.plotHeight - CGFloat(value / max(desk.axisMax, 0.0001)) * Self.plotHeight
    }

    private var plot: some View {
        GeometryReader { geo in
            let count = max(desk.days.count, 1)
            let width = CGFloat(LedgerColumnLayout.columnWidth(
                count: count, available: Double(geo.size.width)))
            let scrolls = LedgerColumnLayout.scrolls(count: count,
                                                     available: Double(geo.size.width))
            ScrollView(.horizontal) {
                ZStack(alignment: .topLeading) {
                    grid
                    HStack(alignment: .top, spacing: CGFloat(LedgerColumnLayout.spacing)) {
                        let waitPeak = max(desk.days.map(\.waitSeconds).max() ?? 0, 1)
                        ForEach(Array(desk.days.enumerated()), id: \.element.day) { index, day in
                            column(day, index: index, width: width, waitPeak: waitPeak)
                        }
                    }
                    average
                }
                .frame(minWidth: scrolls ? nil : geo.size.width, alignment: .leading)
            }
            .scrollDisabled(!scrolls)
        }
        .frame(height: Self.plotHeight + Self.waitHeight + Self.labelHeight)
    }

    private var grid: some View {
        ZStack(alignment: .topLeading) {
            ForEach(Array(desk.ticks.enumerated()), id: \.offset) { _, tick in
                Rectangle().fill(Theme.hair).frame(height: 1)
                    .frame(maxWidth: .infinity)
                    .offset(y: y(tick))
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    @ViewBuilder
    private var average: some View {
        if let value = desk.average {
            ZStack(alignment: .topTrailing) {
                DeskDash()
                    .frame(height: 1)
                    .frame(maxWidth: .infinity)
                    .offset(y: y(value))
                Text("avg \(HistoryDesk.axisLabel(value, lens: lens))/active day")
                    .font(Theme.mono(9))
                    .foregroundStyle(Theme.dim)
                    .offset(y: y(value) - 13)
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    /// One column, as its own view compared on what it draws
    /// (`DeskChartColumn`): a day click or a hover redraws the two columns
    /// that changed, not all ninety (`plans/2026-12-05-history-speed.md`, B).
    private func column(_ day: DeskDay, index: Int, width: CGFloat,
                        waitPeak: Double) -> some View {
        let open = day.day == desk.selected
        return DeskChartColumn(
            day: day, label: tickLabel(day, index: index, open: open),
            open: open, lit: hover == day.day, lens: lens, axisMax: desk.axisMax,
            waitPeak: waitPeak, width: width,
            pick: { onPick(day.day); focused = true },
            hovering: { inside in
                if inside { hover = day.day } else if hover == day.day { hover = nil }
            })
            .equatable()
    }

    private func tickLabel(_ day: DeskDay, index: Int, open: Bool) -> String {
        let count = desk.days.count
        let every = count > 60 ? 10 : count > 20 ? 5 : count > 10 ? 2 : 1
        return open || index % every == 0 || index == count - 1 ? day.dayNumber : " "
    }

    // MARK: Hover readout

    private var hoverIndex: Int? {
        hover.flatMap { key in desk.days.firstIndex { $0.day == key } }
    }

    /// The readout keeps to the side the pointer is not on.
    private var readoutSide: Alignment {
        guard let index = hoverIndex else { return .topTrailing }
        return index > desk.days.count / 2 ? .topLeading : .topTrailing
    }

    @ViewBuilder
    private var readout: some View {
        if let index = hoverIndex {
            let day = desk.days[index]
            VStack(alignment: .leading, spacing: 2) {
                Text(LedgerWeek.label(day.day, calendar: .current))
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.phosphorBright)
                readoutRow("token cost", day.anyToken ? Format.usd(day.token) : HistoryDesk.dash,
                           Theme.phosphorBright)
                if let reported = day.reported {
                    readoutRow("reported", Format.usd(reported), Theme.dim)
                }
                readoutRow("tokens out", Format.count(day.tokensOut), Theme.phosphorBright)
                readoutRow("cards", String(day.cardCount), Theme.phosphorBright)
                readoutRow("waiting on you", Format.duration(day.waitSeconds), Theme.amber)
            }
            .padding(8)
            .frame(width: 180)
            .background(RoundedRectangle(cornerRadius: Theme.controlRadius).fill(Theme.card))
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                .strokeBorder(Theme.line, lineWidth: 1))
            .padding(.leading, Self.axisWidth + 12)
            .padding(.trailing, 8)
            .padding(.top, 4)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
        }
    }

    private func readoutRow(_ label: String, _ value: String, _ ink: Color) -> some View {
        HStack {
            Text(label).foregroundStyle(Theme.faint)
            Spacer(minLength: 8)
            Text(value).foregroundStyle(ink)
        }
        .font(.system(size: 10).monospacedDigit())
    }
}

/// One day of the chart. Equatable on what it draws, closures aside, so
/// SwiftUI skips every column a click or a hover did not change.
private struct DeskChartColumn: View, Equatable {
    let day: DeskDay
    let label: String
    let open: Bool
    let lit: Bool
    let lens: LedgerLens
    let axisMax: Double
    /// The range's largest wait, read once for all columns.
    let waitPeak: Double
    let width: CGFloat
    let pick: () -> Void
    let hovering: (Bool) -> Void

    static func == (a: DeskChartColumn, b: DeskChartColumn) -> Bool {
        a.day == b.day && a.label == b.label && a.open == b.open && a.lit == b.lit
            && a.lens == b.lens && a.axisMax == b.axisMax && a.waitPeak == b.waitPeak
            && a.width == b.width
    }

    private var plotHeight: CGFloat { DeskChartView.plotHeight }
    private var waitHeight: CGFloat { DeskChartView.waitHeight }

    var body: some View {
        Button(action: pick) {
            VStack(spacing: 0) {
                ZStack(alignment: .bottom) {
                    Color.clear
                    bars
                }
                .frame(height: plotHeight)
                strip
                    .frame(height: waitHeight)
                Text(label)
                    .font(.system(size: 9).monospacedDigit())
                    .foregroundStyle(open ? Theme.phosphor : Theme.faint)
                    .frame(height: DeskChartView.labelHeight)
                    .fixedSize()
            }
            .frame(width: width)
            .background(open ? Theme.phosphor.opacity(0.11)
                        : lit ? Theme.phosphor.opacity(0.06) : Color.clear)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover(perform: hovering)
        .accessibilityLabel(spoken(day))
        .accessibilityAddTraits(open ? .isSelected : [])
    }

    @ViewBuilder
    private var bars: some View {
        let value = day.value(lens)
        if value <= 0 {
            Rectangle().fill(Theme.hair).frame(height: 1)
        } else if lens == .spent {
            ZStack(alignment: .bottom) {
                VStack(spacing: 0) {
                    ForEach(LedgerWeek.segments(claude: day.claude, grok: day.grok,
                                                codex: day.codex), id: \.provider) { part in
                        Rectangle()
                            .fill(DeskInk.color(provider: part.provider))
                            .frame(height: max(2, CGFloat(part.value / axisMax)
                                               * plotHeight))
                    }
                }
                if let reported = day.reported, reported > 0 {
                    // The reported dollar is a thin tick beside the stack,
                    // never part of it.
                    Rectangle().fill(Theme.phosphorBright)
                        .frame(height: 1.5)
                        .padding(.horizontal, -1)
                        .frame(maxHeight: .infinity, alignment: .bottom)
                        .padding(.bottom, min(CGFloat(reported / axisMax), 1)
                                 * plotHeight)
                }
            }
        } else {
            Rectangle()
                .fill(lens == .waiting ? Theme.amber : Theme.phosphor)
                .frame(height: max(2, CGFloat(value / axisMax) * plotHeight))
        }
    }

    /// The thin amber strip: the same days' waiting on you, under the bars.
    @ViewBuilder
    private var strip: some View {
        if lens != .waiting {
            VStack(spacing: 0) {
                Spacer(minLength: 0)
                if day.waitSeconds > 0 {
                    Rectangle().fill(Theme.amber.opacity(0.85))
                        .frame(height: max(1.5, CGFloat(day.waitSeconds / waitPeak)
                                           * (waitHeight - 8)))
                }
            }
            .padding(.top, 8)
        } else {
            Color.clear
        }
    }

    private func spoken(_ day: DeskDay) -> String {
        let label = LedgerWeek.label(day.day, calendar: .current)
        var parts = [label, "token cost \(day.anyToken ? Format.usd(day.token) : "not priced")"]
        parts.append("\(day.cardCount) card\(day.cardCount == 1 ? "" : "s")")
        if day.waitSeconds > 0 { parts.append("waiting \(Format.duration(day.waitSeconds))") }
        return parts.joined(separator: ", ")
    }

}

/// The dashed average line.
struct DeskDash: View {
    var body: some View {
        GeometryReader { geo in
            Path { path in
                path.move(to: CGPoint(x: 0, y: 0.5))
                path.addLine(to: CGPoint(x: geo.size.width, y: 0.5))
            }
            .stroke(Theme.dim, style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
        }
    }
}

struct DeskLegend: View {
    let lens: LedgerLens
    let showReported: Bool

    var body: some View {
        HStack(spacing: 12) {
            if lens == .spent {
                swatch(Theme.phosphor, "Claude")
                swatch(DeskInk.color(provider: "grok"), "Grok")
                swatch(DeskInk.color(provider: "codex"), "Codex")
                if showReported { swatch(Theme.phosphorBright, "reported (beside, not added)", thin: true) }
            } else {
                swatch(lens == .waiting ? Theme.amber : Theme.phosphor, lensWords)
            }
            swatch(Theme.dim, "average", thin: true)
            if lens != .waiting { swatch(Theme.amber, "waiting on you") }
            Spacer(minLength: 0)
        }
        .font(Theme.mono(10))
        .foregroundStyle(Theme.dim)
    }

    private var lensWords: String {
        switch lens {
        case .tokens: return "tokens out"
        case .time: return "cards whose first run began that day"
        case .waiting: return "time a session sat waiting on you"
        case .spent: return "token cost"
        }
    }

    private func swatch(_ color: Color, _ name: String, thin: Bool = false) -> some View {
        HStack(spacing: 4) {
            Rectangle().fill(color).frame(width: 10, height: thin ? 2 : 8)
            Text(name)
        }
    }
}

// MARK: - The day panel

struct DeskDayPanel: View {
    let desk: DeskPicture
    let showProject: Bool
    let wholeMac: Bool
    @Binding var run: String
    let onStep: (Int) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if let day = desk.selectedDay {
                figures(day)
                if wholeMac, day.token > 0 { split(day) }
                cards(day)
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius).fill(Theme.bar))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
            .strokeBorder(Theme.hair, lineWidth: 1))
    }

    private var header: some View {
        HStack {
            Text(desk.selectedDay.map { LedgerWeek.label($0.day, calendar: .current) } ?? "No day")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityAddTraits(.isHeader)
            Spacer()
            stepper("‹", "Previous day", -1, enabled: (desk.selectedIndex ?? 0) > 0)
            stepper("›", "Next day", 1,
                    enabled: (desk.selectedIndex ?? desk.days.count) < desk.days.count - 1)
        }
    }

    private func stepper(_ glyph: String, _ label: String, _ by: Int,
                         enabled: Bool) -> some View {
        Button { onStep(by) } label: {
            Text(glyph)
                .font(Theme.mono(13, weight: .semibold))
                .foregroundStyle(enabled ? Theme.phosphor : Theme.faint)
                .frame(width: 26, height: 24)
                .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                    .strokeBorder(Theme.control, lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable(enabled)
        .disabled(!enabled)
        .accessibilityLabel(label)
    }

    private func figures(_ day: DeskDay) -> some View {
        HStack(spacing: 8) {
            figure(day.anyToken ? Format.usd(day.token) : (day.unknown ? HistoryDesk.dash : "nothing ran"),
                   "token cost", Theme.phosphorBright)
            figure(Format.count(day.tokensOut), "tokens out", Theme.phosphorBright)
            figure(Format.duration(day.waitSeconds),
                   "waiting · \(day.waitSpans) ask\(day.waitSpans == 1 ? "" : "s")", Theme.amber)
        }
    }

    private func figure(_ value: String, _ label: String, _ ink: Color) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value)
                .font(.system(size: 15, weight: .semibold).monospacedDigit())
                .foregroundStyle(ink)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
            Text(label)
                .font(Theme.mono(9))
                .foregroundStyle(Theme.faint)
                .lineLimit(1)
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.controlRadius).fill(Theme.well))
        .accessibilityElement(children: .combine)
    }

    /// On the board against off it: the day's token cost on the cards listed
    /// below, and the rest — chats, Mission Control, scouts.
    private func split(_ day: DeskDay) -> some View {
        let total = max(day.token, 0.0001)
        return VStack(alignment: .leading, spacing: 4) {
            GeometryReader { geo in
                HStack(spacing: 0) {
                    Rectangle().fill(Theme.phosphor)
                        .frame(width: geo.size.width * CGFloat(min(desk.dayOnBoard / total, 1)))
                    Rectangle().fill(Theme.line)
                }
            }
            .frame(height: 8)
            .clipShape(RoundedRectangle(cornerRadius: 4))
            HStack {
                Text("\(Format.usd(desk.dayOnBoard)) on \(desk.dayCards.count) card\(desk.dayCards.count == 1 ? "" : "s")")
                Spacer()
                Text("\(Format.usd(desk.dayOff)) off the board")
            }
            .font(Theme.mono(10))
            .foregroundStyle(Theme.dim)
        }
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private func cards(_ day: DeskDay) -> some View {
        if desk.dayCards.isEmpty {
            Text(emptyWords(day))
                .font(.system(size: 12))
                .foregroundStyle(Theme.dim)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: Theme.controlRadius).fill(Theme.well))
        } else {
            VStack(spacing: 6) {
                ForEach(desk.dayCards) { card in
                    DeskCardRow(card: card, open: run == card.id,
                                showProject: showProject) {
                        run = run == card.id ? "" : card.id
                    }
                }
            }
        }
    }

    /// An empty day says where the money went instead of drawing nothing.
    private func emptyWords(_ day: DeskDay) -> String {
        if day.anyToken, day.token > 0 {
            return "No card started its first run this day. The \(Format.usd(day.token)) "
                + "went to sessions outside the board: chats, Mission Control and scouts."
        }
        return "Nothing ran this day."
    }
}

/// One card of the chosen day. Pressing it opens its phase costs, the
/// reported dollar, tokens and runs, models and card id in place.
struct DeskCardRow: View {
    let card: DeskCard
    let open: Bool
    let showProject: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            rowButton
            if open, let command = card.resume {
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(command, forType: .string)
                } label: {
                    Text("resume")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.phosphor)
                }
                .buttonStyle(.plain)
                .clickable()
                .padding(.leading, 9)
                .accessibilityLabel("Copy `\(command)`")
            }
        }
    }

    private var rowButton: some View {
        Button(action: toggle) {
            VStack(alignment: .leading, spacing: 5) {
                Text(card.title)
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(open ? Theme.phosphor : Theme.phosphorBright)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                meta
                Rectangle().fill(Theme.hair).frame(height: 4)
                    .overlay(alignment: .leading) {
                        GeometryReader { geo in
                            Rectangle().fill(Theme.phosphor)
                                .frame(width: geo.size.width * CGFloat(card.share))
                        }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 2))
                if open { details }
            }
            .padding(9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: Theme.controlRadius).fill(Theme.well))
            .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                .strokeBorder(open ? Theme.phosphor : Theme.hair, lineWidth: 1))
            .overlay(alignment: .leading) {
                if card.manual { Rectangle().fill(Theme.amber).frame(width: 3) }
            }
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(card.title), \(card.figure)"
                            + (card.column.isEmpty ? "" : ", \(card.column)"))
        .accessibilityHint(open ? "Closes the details" : "Opens the details")
        .accessibilityAddTraits(open ? .isSelected : [])
    }

    private var meta: some View {
        HStack(spacing: 6) {
            if !card.column.isEmpty { pill(card.column) }
            if showProject, !card.project.isEmpty { pill(card.project, dashed: true) }
            ForEach(card.phases, id: \.name) { phase in
                HStack(spacing: 2) {
                    Circle().fill(DeskInk.color(phase: phase.name)).frame(width: 6, height: 6)
                    Text(String(phase.name.prefix(4)))
                }
                .font(Theme.mono(9))
                .foregroundStyle(Theme.dim)
            }
            Spacer(minLength: 4)
            Text(card.token.map { Format.usd($0) } ?? HistoryDesk.dash)
                .font(.system(size: 11, weight: .semibold).monospacedDigit())
                .foregroundStyle(Theme.phosphorBright)
        }
    }

    private func pill(_ text: String, dashed: Bool = false) -> some View {
        Text(text)
            .font(Theme.mono(9))
            .foregroundStyle(text == "done" ? Theme.phosphor : Theme.dim)
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .overlay(RoundedRectangle(cornerRadius: 4)
                .strokeBorder(Theme.line, style: StrokeStyle(lineWidth: 1,
                                                             dash: dashed ? [2, 2] : [])))
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 3) {
            ForEach(card.phases, id: \.name) { phase in
                kv(phase.name, phase.text)
            }
            if let reported = card.reported {
                kv("reported, not added", Format.usd(reported))
            }
            kv("tokens out · runs",
               "\(card.tokensOut.map { Format.count($0) } ?? HistoryDesk.dash) · \(card.runs)")
            if !card.models.isEmpty {
                kv("models", card.models.map { Format.model($0) }.joined(separator: ", "))
            }
            kv("card", card.id)
        }
        .padding(.top, 4)
        .overlay(alignment: .top) { Rectangle().fill(Theme.hair).frame(height: 1) }
    }

    private func kv(_ key: String, _ value: String) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(key).foregroundStyle(Theme.faint)
            Spacer(minLength: 8)
            Text(value).foregroundStyle(Theme.phosphorBright)
                .multilineTextAlignment(.trailing)
        }
        .font(.system(size: 11).monospacedDigit())
    }
}

// MARK: - Findings and the leaderboard

struct DeskInsightsPanel: View, Equatable {
    let insights: [DeskInsight]
    let go: (DeskInsight.Go) -> Void

    /// On the findings alone, so a day click skips this panel
    /// (`plans/2026-12-05-history-speed.md`, B).
    static func == (a: DeskInsightsPanel, b: DeskInsightsPanel) -> Bool {
        a.insights == b.insights
    }

    var body: some View {
        DeskPanel(title: "Worth a look", aside: "picked from this range") {
            if insights.isEmpty {
                Text("Nothing stands out in this range.")
                    .font(.system(size: 12)).foregroundStyle(Theme.faint)
            } else {
                LazyVGrid(columns: [GridItem(.flexible(), alignment: .topLeading),
                                    GridItem(.flexible(), alignment: .topLeading)],
                          alignment: .leading, spacing: 12) {
                    ForEach(insights) { item in entry(item) }
                }
            }
        }
    }

    private func entry(_ item: DeskInsight) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(item.kicker.uppercased())
                .font(Theme.mono(9, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.faint)
            (Text(item.lead).fontWeight(.semibold).foregroundStyle(Theme.phosphorBright)
                + Text(item.rest).foregroundStyle(Theme.dim))
                .font(.system(size: 12))
                .fixedSize(horizontal: false, vertical: true)
            if item.go != .none {
                Button { go(item.go) } label: {
                    Text("\(item.goLabel) →")
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.phosphor)
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("\(item.goLabel): \(item.kicker)")
            }
        }
        .padding(.leading, 10)
        .overlay(alignment: .leading) {
            Rectangle().fill(item.warn ? Theme.amber : Theme.line).frame(width: 2)
        }
    }
}

struct DeskLeaderboard: View, Equatable {
    let desk: DeskPicture
    @Binding var query: String
    var onEditing: (Bool) -> Void = { _ in }
    let open: (DeskCard) -> Void

    /// On what it draws — the list, its count and the search — so a day
    /// click skips it (`plans/2026-12-05-history-speed.md`, B).
    static func == (a: DeskLeaderboard, b: DeskLeaderboard) -> Bool {
        a.desk.leaderboard == b.desk.leaderboard && a.desk.leaderCount == b.desk.leaderCount
            && a.query == b.query
    }

    @FocusState private var searching: Bool

    var body: some View {
        DeskPanel(title: "Costliest cards", aside: "\(desk.leaderCount) in range") {
            TextField("Find a card…", text: $query)
                .textFieldStyle(.plain)
                .font(.system(size: 12))
                .foregroundStyle(Theme.phosphorBright)
                .focused($searching)
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: Theme.controlRadius).fill(Theme.well))
                .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius)
                    .strokeBorder(searching ? Theme.phosphor : Theme.line, lineWidth: 1))
                .onChange(of: searching) { _, now in onEditing(now) }
                .onDisappear { onEditing(false) }
                .accessibilityLabel("Find a card")
            if desk.leaderboard.isEmpty {
                Text(query.isEmpty ? "No card ran in this range."
                     : "No card matches \"\(query)\" in this range.")
                    .font(.system(size: 12)).foregroundStyle(Theme.dim)
            } else {
                VStack(spacing: 2) {
                    ForEach(Array(desk.leaderboard.enumerated()), id: \.element.id) { index, card in
                        row(card, rank: index + 1)
                    }
                }
            }
        }
    }

    private func row(_ card: DeskCard, rank: Int) -> some View {
        Button { open(card) } label: {
            HStack(spacing: 10) {
                Text(String(rank))
                    .font(Theme.mono(10)).foregroundStyle(Theme.faint)
                    .frame(width: 22, alignment: .leading)
                VStack(alignment: .leading, spacing: 1) {
                    Text(card.title)
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                    Text(sub(card))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                }
                Spacer(minLength: 6)
                Rectangle().fill(Theme.well).frame(width: 90, height: 5)
                    .overlay(alignment: .leading) {
                        Rectangle().fill(Theme.phosphor)
                            .frame(width: 90 * CGFloat(card.share))
                    }
                Text(card.tokensOut.map { Format.count($0) } ?? HistoryDesk.dash)
                    .font(Theme.mono(10)).foregroundStyle(Theme.dim)
                    .frame(width: 48, alignment: .trailing)
                Text(card.token.map { Format.usd($0) } ?? HistoryDesk.dash)
                    .font(.system(size: 12, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Theme.phosphorBright)
                    .frame(width: 64, alignment: .trailing)
            }
            .padding(.vertical, 5)
            .padding(.horizontal, 4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(rank). \(card.title), \(card.figure)")
        .accessibilityHint("Opens its day")
    }

    private func sub(_ card: DeskCard) -> String {
        [card.project, LedgerWeek.label(card.day, calendar: .current), card.column]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }
}

// MARK: - The panels below the grid

/// A bar list: By project (pressing one sets the project filter), By model.
struct DeskBars: View {
    let rows: [DeskBar]
    var selected: String = ""
    var pressed: ((DeskBar) -> Void)?

    var body: some View {
        VStack(spacing: 6) {
            ForEach(rows) { row in
                if let pressed {
                    Button { pressed(row) } label: { content(row) }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel("\(row.name), \(row.value)")
                        .accessibilityHint("Filters History to this project")
                        .accessibilityAddTraits(selected == row.root ? .isSelected : [])
                } else {
                    content(row)
                        .accessibilityElement(children: .combine)
                }
            }
        }
    }

    private func content(_ row: DeskBar) -> some View {
        let on = !selected.isEmpty && selected == row.root
        return VStack(alignment: .leading, spacing: 3) {
            HStack {
                Text(row.name)
                    .font(.system(size: 12, weight: on ? .semibold : .regular))
                    .foregroundStyle(on ? Theme.phosphor : Theme.phosphorBright)
                    .lineLimit(1)
                Spacer(minLength: 6)
                if !row.detail.isEmpty {
                    Text(row.detail).font(Theme.mono(10)).foregroundStyle(Theme.faint)
                }
                Text(row.value).font(Theme.mono(11)).foregroundStyle(Theme.dim)
            }
            Rectangle().fill(Theme.well).frame(height: 5)
                .overlay(alignment: .leading) {
                    GeometryReader { geo in
                        Rectangle().fill(Theme.phosphor)
                            .frame(width: geo.size.width * CGFloat(row.share))
                    }
                }
        }
        .padding(.vertical, 2)
        .padding(.horizontal, 4)
        .background(on ? Theme.phosphor.opacity(0.10) : Color.clear)
    }
}

struct DeskModelMix: View {
    let rows: [DeskBar]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 2) {
                ForEach(rows.filter { $0.share > 0 }) { row in
                    Rectangle().fill(tone(row))
                        .frame(maxWidth: .infinity)
                        .layoutPriority(row.share)
                        .frame(height: 12)
                }
            }
            .accessibilityHidden(true)
            ForEach(rows) { row in
                HStack(spacing: 8) {
                    Rectangle().fill(tone(row)).frame(width: 8, height: 8)
                    Text(row.name).font(.system(size: 12))
                        .foregroundStyle(Theme.phosphorBright).lineLimit(1)
                    Spacer(minLength: 6)
                    Text(row.value).font(Theme.mono(11)).foregroundStyle(Theme.dim)
                    Text(row.detail).font(Theme.mono(10)).foregroundStyle(Theme.faint)
                        .frame(width: 34, alignment: .trailing)
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    /// The mix is told apart by the name beside each swatch, so ink only has
    /// to separate the providers.
    private func tone(_ row: DeskBar) -> Color {
        let lower = row.id.lowercased()
        if lower.hasPrefix("grok") { return DeskInk.color(provider: "grok") }
        if lower.hasPrefix("gpt") || lower.contains("codex") { return DeskInk.color(provider: "codex") }
        return Theme.phosphor
    }
}

struct DeskHeat: View {
    let hours: [Int]
    let peak: Int?

    var body: some View {
        let top = max(hours.max() ?? 0, 1)
        VStack(alignment: .leading, spacing: 6) {
            Text(peak.map { "Most work lands at \(String(format: "%02d", $0)):00. Brighter means more turns." }
                 ?? "No turns in this range.")
                .font(.system(size: 12)).foregroundStyle(Theme.dim)
            HStack(spacing: 3) {
                ForEach(0..<24, id: \.self) { hour in
                    RoundedRectangle(cornerRadius: 3)
                        .fill(Theme.phosphor)
                        .opacity(hours[hour] > 0 ? 0.12 + 0.88 * Double(hours[hour]) / Double(top) : 0.05)
                        .aspectRatio(1 / 1.6, contentMode: .fit)
                        .frame(maxWidth: .infinity)
                }
            }
            .accessibilityHidden(true)
            HStack {
                ForEach(["00", "06", "12", "18"], id: \.self) { label in
                    Text(label).font(Theme.mono(9)).foregroundStyle(Theme.faint)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .accessibilityHidden(true)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(peak.map { "Turns by hour of day, busiest at \(String(format: "%02d", $0)) hundred" }
                            ?? "Turns by hour of day, none")
    }
}

struct DeskLimitsBody: View {
    let limits: DeskLimits

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 18) {
                now(limits.fiveHour, "5-hour now")
                now(limits.sevenDay, "7-day now")
                now(limits.burn, "burn rate")
                now(String(limits.full), "times at 100%")
            }
            if let pressure = limits.pressure {
                LimitPressureView(picture: pressure)
            } else {
                Text("No limit readings in this range.")
                    .font(.system(size: 12)).foregroundStyle(Theme.faint)
            }
        }
    }

    private func now(_ value: String, _ label: String) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(value).font(.system(size: 16, weight: .semibold).monospacedDigit())
                .foregroundStyle(Theme.phosphorBright)
            Text(label).font(Theme.mono(9)).foregroundStyle(Theme.faint)
        }
        .accessibilityElement(children: .combine)
    }
}
