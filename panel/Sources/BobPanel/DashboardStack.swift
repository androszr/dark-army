import SwiftUI

/// One row of a strip cell's ▾ list: the same press as the cell's own.
struct DashListRow: Identifiable {
    let id: String
    let title: String
    let action: () -> Void
}

/// One cell of the dashboard's strip: the whole cell is one button doing the
/// cell's main press, and ▾ lists the rest where there is more than one.
struct DashStripCell: View {
    let cell: DashboardDense.Cell
    var rows: [DashListRow] = []
    /// The ▾ was pressed open.
    var onList: () -> Void = {}
    /// The list's "more on the board" row.
    var onMore: () -> Void = {}
    let action: () -> Void
    @State private var listed = false

    private var warn: Bool { cell.tone == .warn }

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Button(action: action) {
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 4) {
                        Text(cell.label).font(Theme.mono(9, weight: .semibold))
                            .foregroundStyle(warn ? Theme.amber : Theme.dim)
                        if let tag = cell.tag {
                            Text(tag).font(Theme.mono(9)).foregroundStyle(Theme.faint)
                        }
                    }
                    HStack(spacing: 6) {
                        Text(cell.value).font(Theme.mono(18, weight: .bold))
                            .foregroundStyle(warn ? Theme.amber : Theme.phosphorBright)
                            .monospacedDigit()
                        if cell.bars.count > 1 { DashSparkline(values: cell.bars) }
                    }
                    Text(cell.subtitle).font(Theme.mono(10)).foregroundStyle(Theme.dim)
                }
                .lineLimit(1)
                .padding(.horizontal, 8)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.card))
                .overlay(RoundedRectangle(cornerRadius: Theme.corner)
                    .stroke(warn ? Theme.amber.opacity(0.6) : Theme.rule, lineWidth: 1))
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("\(cell.label.lowercased()) \(cell.value), \(cell.subtitle)")
            if !rows.isEmpty {
                Button {
                    listed.toggle()
                    if listed { onList() }
                } label: {
                    Text("▾").font(Theme.mono(11)).foregroundStyle(Theme.phosphor)
                        .padding(.horizontal, 8).padding(.vertical, 3)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("List \(cell.label.lowercased())")
                .popover(isPresented: $listed, arrowEdge: .bottom) { list }
            }
        }
        .frame(height: DashboardDense.stripHeight)
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(rows.prefix(DashboardDense.listCap)) { row in
                Button {
                    listed = false
                    row.action()
                } label: {
                    Text(row.title).font(Theme.mono(11)).foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 12).padding(.vertical, 5)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
            }
            if rows.count > DashboardDense.listCap {
                Button {
                    listed = false
                    onMore()
                } label: {
                    Text("\(rows.count - DashboardDense.listCap) more on the board")
                        .font(Theme.mono(11)).foregroundStyle(Theme.phosphor)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 12).padding(.vertical, 5)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
            }
        }
        .frame(width: 300)
        .padding(.vertical, 6)
    }
}

/// How far along a card's run probably is: a track and its fill, still.
struct DashProgressBar: View {
    let fraction: Double?
    let gone: Bool

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                // An ended run has no estimate, so no fill: the track
                // itself turns amber.
                Capsule().fill(gone ? Theme.attention.opacity(0.45) : Theme.rule)
                Capsule().fill(gone ? Theme.attention : Theme.phosphor)
                    .frame(width: geo.size.width * CGFloat(min(1, max(0, fraction ?? 0))))
            }
        }
        .frame(height: 4)
        .accessibilityHidden(true)
    }
}

/// A face, or the faint slot where the fleet has no such session.
private struct DashFace: View {
    let face: (String, Cast.State)?

    var body: some View {
        if let face {
            PixelMark(character: face.0, state: face.1, size: 22)
        } else {
            RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.rule.opacity(0.4))
                .frame(width: 22, height: 22)
                .accessibilityHidden(true)
        }
    }
}

private struct DashVerbButton: View {
    let word: String
    let action: () -> Void

    var body: some View {
        Button(word, action: action)
            .buttonStyle(AlarmOutline(variant: .primary, size: 9))
            .fixedSize()
            .clickable()
    }
}

private extension CardActionWeight.Verb {
    var dashWord: String {
        switch self {
        case .reviewMerge: return "Review & merge"
        case .start, .startHere: return "Start"
        case .done: return "Done"
        case .answer: return "Answer"
        case .refine: return "Refine"
        case .fix: return "Fix"
        case .delete: return "Delete"
        }
    }
}

struct DashNeedsRow: View {
    let item: InboxItem
    let face: (String, Cast.State)?
    let onOpen: (InboxItem) -> Void

    var body: some View {
        HStack(spacing: 8) {
            DashFace(face: face)
            Text(item.title).font(Theme.mono(11)).foregroundStyle(Theme.phosphorBright)
                .lineLimit(1)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            DashVerbButton(word: DashboardDense.needsWord(for: item.wire)) { onOpen(item) }
                .accessibilityLabel("\(DashboardDense.needsWord(for: item.wire)): \(item.title)")
        }
    }
}

struct DashUnderWayRow: View {
    let card: BoardCard
    let face: (String, Cast.State)?
    let onVerb: (BoardCard, CardActionWeight.Verb) -> Void

    var body: some View {
        let progress = DashboardDense.progress(card)
        HStack(spacing: 8) {
            DashFace(face: face)
            VStack(alignment: .leading, spacing: 3) {
                Text(card.title).font(Theme.mono(11)).foregroundStyle(Theme.phosphorBright)
                    .lineLimit(1)
                DashProgressBar(fraction: progress.fraction, gone: progress.gone)
                HStack(spacing: 8) {
                    if let figures = RunFigures.line(card.runFigures) {
                        Text(figures).font(Theme.mono(9)).foregroundStyle(Theme.dim)
                    }
                    if let health = card.runHealth {
                        Text(RunHealthLine.chip(health))
                            .font(Theme.mono(9))
                            .foregroundStyle(health.attention ? Theme.attention : Theme.dim)
                            .accessibilityLabel(RunHealthLine.spoken(health))
                    }
                    if progress.gone {
                        Text("assistant gone").font(Theme.mono(9))
                            .foregroundStyle(Theme.attention)
                    }
                }
                .lineLimit(1)
                .frame(height: 12, alignment: .leading)
            }
            .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
            .accessibilityValue([progress.words, card.runEstimate.map(RunEstimate.spoken)]
                .compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", "))
            if let verb = DashboardDense.verb(for: card) {
                DashVerbButton(word: verb.dashWord) { onVerb(card, verb) }
                    .accessibilityLabel("\(verb.dashWord): \(card.title)")
            }
        }
    }
}

struct DashLandedRow: View {
    let card: BoardCard
    var dispatchEnabled = true
    let onVerb: (BoardCard, CardActionWeight.Verb) -> Void

    var body: some View {
        HStack(spacing: 8) {
            Text(card.title).font(Theme.mono(11)).foregroundStyle(Theme.phosphorBright)
                .lineLimit(1)
                .frame(minWidth: 0, maxWidth: .infinity, alignment: .leading)
            Text(card.column == "done" ? "finished" : "planned")
                .font(Theme.mono(9)).foregroundStyle(Theme.dim)
            if let verb = DashboardDense.verb(for: card, dispatchEnabled: dispatchEnabled) {
                DashVerbButton(word: verb.dashWord) { onVerb(card, verb) }
                    .accessibilityLabel("\(verb.dashWord): \(card.title)")
            }
        }
    }
}

/// The column beside the Map: what needs the person, what is being worked
/// on and what just landed. Its natural height, no scroll of its own.
struct DashboardStack: View {
    let needs: [InboxItem]
    let underWay: [BoardCard]
    /// Already ordered (`DashboardDense.landed`); four rows are drawn.
    let landed: [BoardCard]
    /// The session's face, nil where the fleet has no such row.
    var face: (String) -> (String, Cast.State)? = { _ in nil }
    let onOpenItem: (InboxItem) -> Void
    let onCardVerb: (BoardCard, CardActionWeight.Verb) -> Void
    /// Whether Dark Army may start sessions; off, no row offers Start.
    var dispatchEnabled = true

    static let needsCap = 4
    static let underWayCap = 3
    static let landedCap = 4

    @State private var needsExpanded = false
    @State private var underWayExpanded = false

    var body: some View {
        let waiting = DashboardRules.shown(count: needs.count, cap: Self.needsCap,
                                           expanded: needsExpanded)
        let working = DashboardRules.shown(count: underWay.count, cap: Self.underWayCap,
                                           expanded: underWayExpanded)
        VStack(spacing: 8) {
            section("needs you", count: needs.count, empty: "nothing waiting") {
                ForEach(needs.prefix(waiting.rows)) { item in
                    DashNeedsRow(item: item, face: face(item.sessionId), onOpen: onOpenItem)
                }
                showAll(total: needs.count, more: waiting.more, cap: Self.needsCap,
                        expanded: $needsExpanded)
            }
            section("under way", count: underWay.count, empty: "nothing in progress") {
                ForEach(underWay.prefix(working.rows)) { card in
                    DashUnderWayRow(card: card, face: face(card.sessionId), onVerb: onCardVerb)
                }
                showAll(total: underWay.count, more: working.more, cap: Self.underWayCap,
                        expanded: $underWayExpanded)
            }
            section("recently landed", count: min(landed.count, Self.landedCap),
                    empty: "nothing new") {
                ForEach(landed.prefix(Self.landedCap)) { card in
                    DashLandedRow(card: card, dispatchEnabled: dispatchEnabled, onVerb: onCardVerb)
                }
            }
        }
    }

    private func section<Rows: View>(_ title: String, count: Int, empty: String,
                                     @ViewBuilder rows: () -> Rows) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                Text("> " + title).font(Theme.mono(11, weight: .bold))
                    .foregroundStyle(Theme.phosphor)
                Text("\(count)").font(Theme.mono(10)).foregroundStyle(Theme.dim)
            }
            if count == 0 {
                Text(empty).font(Theme.mono(10)).foregroundStyle(Theme.dim)
            } else {
                rows()
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: Theme.corner).fill(Theme.card))
        .overlay(RoundedRectangle(cornerRadius: Theme.corner).stroke(Theme.rule, lineWidth: 1))
    }

    @ViewBuilder
    private func showAll(total: Int, more: Int, cap: Int, expanded: Binding<Bool>) -> some View {
        if more > 0 || (expanded.wrappedValue && total > cap) {
            Button(more > 0 ? "show all \(total)" : "show fewer") {
                expanded.wrappedValue.toggle()
            }
            .buttonStyle(.plain)
            .font(Theme.mono(9))
            .foregroundStyle(Theme.phosphor)
            .clickable()
        }
    }
}
