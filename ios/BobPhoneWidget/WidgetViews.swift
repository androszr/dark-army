import SwiftUI
import UIKit
import WidgetKit

/// The widget's semantic roles are the new look's dark values
/// (`PhoneLook.generated.swift`): a tile is dark in both appearances, as the
/// drawings are. The one place a tile takes colour from. WidgetKit keeps its
/// own compact type and native accessory ink.
enum WidgetTheme {
    static let bg = Look.card.dark.color
    static let raised = Look.raised.dark.color
    static let text = Look.text.dark.color
    static let muted = Look.muted.dark.color
    static let accent = Look.accent.dark.color
    /// Ink on a filled `accent` button (Allow).
    static let accentInk = Look.accentInk.dark.color
    static let attention = Look.warning.dark.color
    static let danger = Look.danger.dark.color
    /// The one alarm colour (UI audit F1): a person is waiting. Warnings
    /// and a stale tile stay `attention`.
    static let needsYou = Look.needsYou.dark.color
    static let onNeedsYou = Look.needsFillInk.dark.color
    static let line = Look.line.dark.color

    /// The usage steps, `menu_format.USAGE_WARN_PERCENT` /
    /// `USAGE_CRIT_PERCENT` — the panel formats its own rows in Swift and
    /// so does the widget; the constants are the contract, pinned by
    /// `test_phone_widget.py`. Colour is an exception signal: neutral ink
    /// to 75, amber to 90, red above.
    static let warnPercent = 75.0
    static let critPercent = 90.0

    static func meterColor(_ percent: Double) -> Color {
        if percent >= critPercent { return danger }
        if percent >= warnPercent { return attention }
        return text
    }
}

/// A summary older than its own `dimAfter` draws dimmed even on the
/// timeline's first entry — the app wrote it, went away, and something
/// else reloaded us.

struct FleetWidgetView: View {
    @Environment(\.widgetFamily) private var family
    let entry: FleetEntry

    private var stale: Bool {
        guard let summary = entry.summary else { return false }
        if entry.dimmed { return true }
        return Date().timeIntervalSince1970 - summary.generatedAt > summary.dimAfter
    }

    var body: some View {
        familyBackground {
            if let summary = entry.summary {
                // Old numbers are drawn at full strength and say so in words.
                if family == .accessoryCircular {
                    CircularFleetView(summary: summary, stale: stale)
                } else if family == .accessoryRectangular {
                    WideFleetView(summary: summary, stale: stale)
                } else if family == .systemLarge {
                    LargeFleetView(summary: summary, stale: stale)
                } else if family == .systemMedium {
                    MediumFleetView(summary: summary, stale: stale, face: entry.face)
                } else {
                    SmallFleetView(summary: summary, stale: stale)
                }
            } else if family == .accessoryCircular {
                CircularEmptyView()
            } else {
                NotConnectedView(wide: family == .accessoryRectangular)
            }
        }
    }

    @ViewBuilder
    private func familyBackground<Content: View>(
        @ViewBuilder content: () -> Content
    ) -> some View {
        if family == .accessoryCircular || family == .accessoryRectangular {
            content()
                .containerBackground(for: .widget) { AccessoryWidgetBackground() }
        } else {
            content()
                .containerBackground(WidgetTheme.bg, for: .widget)
        }
    }
}

/// Never heard from the Mac: no counts to fake, one instruction. The wider
/// tiles add a larger mask and a button-shaped way in.
struct NotConnectedView: View {
    var wide = false

    static let title = "Connect your Mac"
    static let detail = "Open Dark Army once to start"
    static let button = "Open Dark Army"

    var body: some View {
        content
            .accessibilityElement(children: .combine)
            .widgetURL(WidgetPress.address(.medium, nil, stale: false))
    }

    @ViewBuilder private var content: some View {
        if wide {
            words(mark: nil)
        } else {
            ViewThatFits(in: .horizontal) {
                VStack(alignment: .leading, spacing: 8) {
                    words(mark: 44)
                    Spacer(minLength: 0)
                    Text(Self.button)
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(WidgetTheme.text)
                        .frame(maxWidth: .infinity, minHeight: NeedsYouButtonRow.minHeight)
                        .background(Capsule().fill(WidgetTheme.raised))
                }
                .frame(minWidth: 250, maxWidth: .infinity, maxHeight: .infinity,
                       alignment: .topLeading)
                words(mark: 30)
            }
        }
    }

    private func words(mark: CGFloat?) -> some View {
        HStack(alignment: .center, spacing: 10) {
            if let mark { WidgetBrandMark(size: mark) }
            VStack(alignment: .leading, spacing: 2) {
                Text(Self.title)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                Text(Self.detail)
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
            }
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
    }
}

/// What a tile says about old numbers: how long ago the app heard from the
/// Mac, in amber, and what to do. Never a button.
struct LastHeardLines: View {
    let summary: FleetSummary
    var refresh = true

    /// "Last heard 2 hours ago", counted by the system, in one field on
    /// iOS 18 (iOS 17's relative style also counts the smaller one).
    static func line(_ heard: Date) -> Text {
        if #available(iOS 18.0, *) {
            return Text("Last heard \(Text(.currentDate, format: .reference(to: heard, allowedFields: [.day, .hour, .minute], maxFieldCount: 1)))")
        }
        return Text("Last heard \(Text(heard, style: .relative)) ago")
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Self.line(Date(timeIntervalSince1970: summary.generatedAt))
                .font(.system(size: 12))
                .foregroundStyle(WidgetTheme.attention)
            if refresh {
                Text("Open to refresh")
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }
}

/// "2 min", ticking by the system's own date text.
struct WaitedText: View {
    let since: Double

    var body: some View {
        let start = Date(timeIntervalSince1970: since)
        if #available(iOS 18.0, *) {
            Text(.currentDate, format: .offset(to: start, allowedFields: [.hour, .minute],
                                               maxFieldCount: 1, sign: .never))
        } else {
            Text(start, style: .relative)
        }
    }
}

/// A face in its state's ring: whole for working or waiting, dashed for
/// anything resting, so the ring's shape says it where colour is gone.
struct WidgetRingFace: View {
    let slug: String
    let rule: String
    var size: CGFloat = 40

    private var ink: Color {
        switch rule {
        case "work": return WidgetTheme.accent
        case "alert": return WidgetTheme.needsYou
        default: return WidgetTheme.muted
        }
    }

    private var dash: [CGFloat] {
        switch rule {
        case "work", "alert": return []
        default: return [3, 2]
        }
    }

    var body: some View {
        WidgetFacePortrait(slug: slug, size: size)
            .clipShape(Circle())
            .padding(3)
            .overlay(Circle().strokeBorder(ink, style: StrokeStyle(lineWidth: 2, dash: dash)))
    }
}

extension FleetSummary {
    /// The number a tile leads with.
    var leadingNumber: Int { heroIsNeedsYou ? needsYou : working }

    /// The face beside that number. A waiter with no cast face of its own (a
    /// review run no session is bound to) keeps its empty slug and wears the
    /// mark, never another agent's face.
    var leadingFace: Face? {
        if heroIsNeedsYou, let top { return Face(slug: top.slug, name: top.name, rule: "alert") }
        return faces.first
    }

    /// The large tile's heading: nobody is counted as nobody, never "0".
    var largeHead: String { WidgetWords.head(self) }

    /// Nobody waits and nobody works.
    var nobodyWorks: Bool { !heroIsNeedsYou && working <= 0 }

    /// The same numbers once they are old: said in the past.
    var oldLine: String {
        if needsYou > 0 { return "\(needsYou) needed you" }
        if working > 0 { return working == 1 ? "1 was working" : "\(working) were working" }
        return "Nobody was working"
    }

    /// What the top ask is, in the kind's own words.
    var topAsk: String {
        guard let top else { return "" }
        return NeedsYouAttributes.ContentState.askLine(kind: top.kind, toolClass: top.toolClass)
    }

    /// "2 more wait", or "" when the top one waits alone.
    var moreWaiting: String {
        let more = needsYou - 1
        guard more > 0 else { return "" }
        return more == 1 ? "1 more waits" : "\(more) more wait"
    }
}

/// A provider's limit in words, with a bar only where the figure is fresh.
struct LimitLine: View {
    let bar: FleetSummary.Bar?
    var thin = false

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(WidgetWords.limit(bar))
                .font(.system(size: 12, weight: thin ? .regular : .semibold))
                .foregroundStyle(WidgetWords.hasBar(bar)
                                 ? WidgetTheme.meterColor(bar?.percent ?? 0) : WidgetTheme.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let bar, WidgetWords.hasBar(bar) {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Rectangle().fill(WidgetTheme.line)
                        Rectangle()
                            .fill(WidgetTheme.meterColor(bar.percent))
                            .frame(width: geo.size.width
                                   * min(1.0, max(0.0, bar.percent / 100.0)))
                    }
                }
                .frame(height: thin ? 2 : 3)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .privacySensitive()
        .accessibilityElement(children: .combine)
    }
}

/// The limit line as a press on your limits.
struct LimitLink: View {
    let bar: FleetSummary.Bar?

    var body: some View {
        Link(destination: FleetLinks.usageURL) { LimitLine(bar: bar) }
    }
}

/// Four stages of the board, each a press on that stage.
struct StageCells: View {
    let summary: FleetSummary

    var body: some View {
        ViewThatFits(in: .horizontal) {
            row(padding: 6, short: false)
            row(padding: 0, short: false)
            row(padding: 0, short: true)
        }
    }

    private func row(padding: CGFloat, short: Bool) -> some View {
        HStack(spacing: 4) {
            ForEach(WidgetWords.cells(summary, short: short), id: \.column) { stage in
                Link(destination: FleetLinks.stage(stage.column)) {
                    VStack(spacing: 0) {
                        Text("\(stage.count)")
                            .font(.system(size: 15, weight: .bold))
                            .foregroundStyle(stage.warn ? WidgetTheme.attention : WidgetTheme.text)
                        Text(stage.name)
                            .font(.system(size: 12))
                            .foregroundStyle(WidgetTheme.muted)
                    }
                    .fixedSize()
                    .padding(.horizontal, padding)
                    .padding(.vertical, 2)
                    .frame(maxWidth: .infinity)
                    .background(RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(WidgetTheme.raised))
                    .privacySensitive()
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

/// systemSmall: the first waiter's face and the number, "Ledger asks" and the
/// kind of ask; else who is on what. The whole tile has one press
/// (`WidgetPress`).
struct SmallFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .widgetURL(WidgetPress.address(.small, summary, stale: stale))
    }

    /// What gives way first is what each later candidate leaves out.
    @ViewBuilder private var content: some View {
        if stale {
            ViewThatFits(in: .vertical) {
                old(refresh: true)
                old(refresh: false)
            }
        } else if summary.heroIsNeedsYou {
            ViewThatFits(in: .vertical) {
                asking(more: true, ask: true)
                asking(more: false, ask: true)
                asking(more: false, ask: false)
            }
        } else if summary.nobodyWorks {
            ViewThatFits(in: .vertical) {
                nobody(limit: true)
                nobody(limit: false)
            }
        } else {
            ViewThatFits(in: .vertical) {
                quiet(cardLines: 2, limit: true)
                quiet(cardLines: 1, limit: true)
                quiet(cardLines: 1, limit: false)
            }
        }
    }

    private func page<Words: View>(face: FleetSummary.Face?, number: Bool,
                                   @ViewBuilder words: () -> Words) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .center, spacing: 6) {
                if let face {
                    WidgetRingFace(slug: face.slug, rule: stale ? "sleep" : face.rule, size: 34)
                } else {
                    WidgetBrandMark(size: 30)
                }
                Spacer(minLength: 4)
                if number {
                    Text("\(summary.leadingNumber)")
                        .font(.system(size: 28, weight: .bold))
                        .foregroundStyle(WidgetTheme.text)
                        .privacySensitive()
                        .accessibilityLabel(summary.heroLine)
                } else if !stale, summary.nobodyWorks, let review = summary.toReview, review > 0 {
                    Text("\(review)")
                        .font(.system(size: 28, weight: .bold))
                        .foregroundStyle(WidgetTheme.text)
                        .privacySensitive()
                        .accessibilityLabel("\(review) to review")
                }
            }
            Spacer(minLength: 0)
            words()
        }
    }

    private func old(refresh: Bool) -> some View {
        page(face: summary.leadingFace, number: false) {
            title(summary.oldLine)
            LastHeardLines(summary: summary, refresh: refresh)
        }
    }

    private func asking(more: Bool, ask: Bool) -> some View {
        page(face: summary.leadingFace, number: true) {
            title(summary.top.map { $0.name.isEmpty ? "An agent asks" : "\($0.name) asks" }
                  ?? WidgetWords.head(summary))
            if ask && !summary.topAsk.isEmpty { line(summary.topAsk) }
            if more && !summary.moreWaiting.isEmpty { line(summary.moreWaiting) }
        }
    }

    private func quiet(cardLines: Int, limit: Bool) -> some View {
        let first = summary.fleet.first
        return page(face: first ?? summary.leadingFace, number: true) {
            title("\(summary.working) working")
            if let first, !first.cardLine.isEmpty {
                Text(first.name.isEmpty ? first.cardLine : "\(first.name): \(first.cardLine)")
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
                    .lineLimit(cardLines)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
            }
            if limit { LimitLine(bar: summary.bars.first, thin: true) }
        }
    }

    private func nobody(limit: Bool) -> some View {
        page(face: nil, number: false) {
            title("Nobody is working")
            if let review = WidgetWords.toReview(summary) { line(review) }
            if limit { LimitLine(bar: summary.bars.first, thin: true) }
        }
    }

    private func title(_ words: String) -> some View {
        Text(words)
            .font(.system(size: 14, weight: .semibold))
            .foregroundStyle(WidgetTheme.text)
            .fixedSize(horizontal: false, vertical: true)
            .privacySensitive()
    }

    private func line(_ words: String) -> some View {
        Text(words)
            .font(.system(size: 12))
            .foregroundStyle(WidgetTheme.muted)
            .fixedSize(horizontal: false, vertical: true)
            .privacySensitive()
    }
}

/// systemMedium: the top waiter with its buttons while the note is fresh;
/// else who is on what, the board's counts and the limit in use.
struct MediumFleetView: View {
    let summary: FleetSummary
    let stale: Bool
    /// This hour's face, which an older app's quiet row starts from; `nil`
    /// from an older app's note.
    let face: FleetSummary.Face?

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            .widgetURL(WidgetPress.address(.medium, summary, stale: stale))
    }

    @ViewBuilder private var content: some View {
        if stale {
            old
        } else if summary.heroIsNeedsYou {
            ViewThatFits(in: .vertical) {
                asking(card: true)
                asking(card: false)
            }
        } else {
            ViewThatFits(in: .vertical) {
                quiet(spacing: 8, header: true)
                quiet(spacing: 3, header: true)
                quiet(spacing: 3, header: false)
            }
        }
    }

    @ViewBuilder private var old: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .center, spacing: 10) {
                if let slug = summary.top?.slug, !slug.isEmpty, summary.needsYou > 0 {
                    WidgetFacePortrait(slug: slug, size: 36)
                        .clipShape(Circle())
                } else {
                    WidgetBrandMark(size: 30)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(summary.oldLine)
                        .font(.system(size: 15, weight: .semibold))
                        .foregroundStyle(WidgetTheme.text)
                        .privacySensitive()
                    LastHeardLines(summary: summary, refresh: false)
                }
                Spacer(minLength: 0)
            }
            Spacer(minLength: 0)
            Text("Open to refresh")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(WidgetTheme.text)
                .frame(maxWidth: .infinity, minHeight: NeedsYouButtonRow.minHeight)
                .background(Capsule().fill(WidgetTheme.raised))
        }
    }

    private func asking(card: Bool) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if let top = summary.top, !top.name.isEmpty {
                let wants = NeedsYouAttributes.ContentState(kind: top.kind, toolClass: top.toolClass)
                    .askLine
                WidgetWho(slug: top.slug, title: "\(top.name) \(wants)", since: top.since,
                          more: summary.moreWaiting, link: FleetLinks.agent(top.sessionId))
                // Which card it is, from the fleet row, never from the ask.
                if card, let on = summary.fleet.first(where: { $0.sessionId == top.sessionId }),
                   !on.doing.isEmpty {
                    Text(on.doing)
                        .font(.system(size: 12))
                        .foregroundStyle(WidgetTheme.muted)
                        .lineLimit(1)
                        .privacySensitive()
                }
            } else {
                Text(WidgetWords.head(summary))
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(WidgetTheme.text)
                    .privacySensitive()
            }
            Spacer(minLength: 0)
            // Allow / Deny for the top ask; Dismiss with Answer or Open for a
            // waiting agent (`Button(intent:)`, run in the app after the unlock).
            if let row = summary.buttonRow(stale: stale) { row }
        }
    }

    /// The faces from this hour's one onwards, at most four.
    private var faces: [FleetSummary.Face] {
        let all = summary.faces
        let start = face.flatMap { all.firstIndex(of: $0) } ?? 0
        return Array((all[start...] + all[..<start]).prefix(4))
    }

    private func quiet(spacing: CGFloat, header: Bool) -> some View {
        let rows = Array(summary.fleet.prefix(summary.working > 0 ? 2 : 0))
        return VStack(alignment: .leading, spacing: spacing) {
            if summary.nobodyWorks {
                HStack(spacing: 10) {
                    WidgetBrandMark(size: 30)
                    headline
                }
                Spacer(minLength: 0)
                StageCells(summary: summary)
            } else {
                if header {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        headline
                        Spacer(minLength: 4)
                        // With fewer than two rows the stage cells say it.
                        let counts = WidgetWords.counts(summary)
                        if rows.count > 1 && !counts.isEmpty {
                            Link(destination: FleetLinks.boardURL) {
                                Text(counts)
                                    .font(.system(size: 12))
                                    .foregroundStyle(WidgetTheme.muted)
                                    .fixedSize(horizontal: false, vertical: true)
                                    .privacySensitive()
                            }
                        }
                    }
                }
                ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                    WidgetFleetRow(face: row, title: row.cardLine, compact: true)
                }
                if rows.isEmpty {
                    // An older app's note carries no fleet.
                    HStack(spacing: 8) {
                        ForEach(Array(faces.enumerated()), id: \.offset) { _, one in
                            WidgetRingFace(slug: one.slug, rule: one.rule, size: 32)
                        }
                    }
                }
                Spacer(minLength: 0)
                if rows.count < 2 { StageCells(summary: summary) }
            }
            LimitLink(bar: summary.bars.first)
        }
    }

    private var headline: some View {
        Text(WidgetWords.head(summary))
            .font(.system(size: 15, weight: .bold))
            .foregroundStyle(WidgetTheme.text)
            .fixedSize(horizontal: false, vertical: true)
            .privacySensitive()
    }
}

/// systemLarge: the number, the time of the note, up to four agents (the
/// first ask with its buttons), the board's stages, what comes next while
/// there is room, and the limit in use.
struct LargeFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    static let rows = 4
    static let rowHeight: CGFloat = 48

    var body: some View {
        // Drop order: other limits, next cards, agent rows; never the
        // buttons or the main limit.
        ViewThatFits(in: .vertical) {
            page(drop: 0)
            page(drop: 1)
            page(drop: 2)
            page(drop: 3)
            page(drop: 4)
            page(drop: 5)
            page(drop: 6)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(WidgetPress.address(.large, summary, stale: stale))
    }

    /// The ask this tile draws: none once old, and none while the Mac counts
    /// nobody waiting, so no row or button argues with the heading.
    private var ask: FleetSummary.Top? {
        !stale && summary.heroIsNeedsYou ? summary.top : nil
    }

    /// The top ask's row first, so its buttons sit under it. An asker the
    /// fleet does not list (a parked decision, or past the cap) gets a row of
    /// its own: buttons never stand under another agent's name.
    var ordered: [FleetSummary.Face] {
        guard let top = ask else { return summary.fleet }
        var rows = summary.fleet
        if let at = rows.firstIndex(where: { $0.sessionId == top.sessionId }) {
            rows.insert(rows.remove(at: at), at: 0)
        } else {
            rows.insert(FleetSummary.Face(slug: top.slug, name: top.name,
                                          doing: "needs you", rule: "alert",
                                          sessionId: top.sessionId), at: 0)
        }
        return rows
    }

    private func page(drop: Int) -> some View {
        let buttons = ask == nil ? nil : summary.buttonRow(stale: stale)
        // One row fewer where the buttons take its place.
        let cap = min(ordered.count, buttons == nil ? Self.rows : Self.rows - 1)
        let next = ordered.count < 3 && !stale ? max(0, 3 - max(0, drop - 1)) : 0
        let fewer = ordered.count < 3 ? max(0, drop - 4) : max(0, drop - 1)
        let shown = max(min(cap, 1), cap - fewer)
        let others = drop == 0 && ordered.count < 3 && !stale
            ? summary.bars.dropFirst().filter { !$0.stale } : []
        let cards = Array(summary.nextUp.prefix(next))
        return VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(stale ? summary.oldLine : summary.largeHead)
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(WidgetTheme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
                Spacer(minLength: 4)
                AgeLine(summary: summary, stale: stale)
            }
            if stale { LastHeardLines(summary: summary) }
            ForEach(Array(ordered.prefix(shown).enumerated()), id: \.offset) { index, row in
                let asks = ask?.sessionId == row.sessionId && !summary.topAsk.isEmpty
                WidgetFleetRow(face: row,
                               title: asks ? "\(row.name.isEmpty ? "An agent" : row.name) \(summary.topAsk)" : row.cardLine,
                               old: stale,
                               since: asks ? ask?.since ?? 0 : 0,
                               linked: !stale)
                if index == 0, asks, let buttons { buttons }
            }
            if !cards.isEmpty { nextUp(cards) }
            Spacer(minLength: 0)
            if !stale {
                StageCells(summary: summary)
                ForEach(others, id: \.provider) { bar in
                    LimitLink(bar: bar)
                }
                LimitLink(bar: summary.bars.first)
            }
        }
    }

    private func nextUp(_ cards: [FleetSummary.Next]) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Next up")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(WidgetTheme.muted)
            ForEach(cards, id: \.id) { card in
                Link(destination: FleetLinks.card(card.id)) {
                    HStack(spacing: 8) {
                        Text(card.title.isEmpty ? "Untitled card" : card.title)
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(WidgetTheme.text)
                            .lineLimit(1)
                            .privacySensitive()
                        Spacer(minLength: 4)
                        Text(card.queued ? "Queued" : "To review")
                            .font(.system(size: 12))
                            .foregroundStyle(WidgetTheme.muted)
                    }
                    .frame(minHeight: 24)
                    .contentShape(Rectangle())
                    .accessibilityElement(children: .combine)
                }
            }
        }
    }
}

/// One agent: the face in its ring, what it is on, its name and project.
struct WidgetFleetRow: View {
    let face: FleetSummary.Face
    let title: String
    var old = false
    /// When this row's wait began; 0 draws no time.
    var since: Double = 0
    /// The medium tile's shorter row.
    var compact = false
    var linked = true

    private var heading: String {
        if !title.isEmpty { return title }
        if !face.name.isEmpty { return face.name }
        return face.project.isEmpty ? "An agent" : face.project
    }

    private var who: String {
        var parts = [face.name, face.project].filter { !$0.isEmpty && $0 != heading }
        if face.rule == "alert" && !old { parts.append("needs you") }
        return parts.joined(separator: " \u{00B7} ")
    }

    var body: some View {
        let content = HStack(alignment: .center, spacing: 10) {
            WidgetRingFace(slug: face.slug, rule: old ? "sleep" : face.rule,
                           size: compact ? 24 : 36)
            VStack(alignment: .leading, spacing: compact ? 0 : 1) {
                Text(heading)
                    .font(.system(size: compact ? 13 : 14, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                if !who.isEmpty || since > 0 {
                    HStack(spacing: 4) {
                        if !who.isEmpty { Text(who) }
                        if since > 0 {
                            Text("\u{00B7}")
                            WaitedText(since: since)
                        }
                    }
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
                }
            }
            // A fixed-height row in a fixed tile: one line each.
            .lineLimit(1)
            Spacer(minLength: 0)
        }
        .frame(minHeight: compact ? 30 : LargeFleetView.rowHeight)
        .contentShape(Rectangle())
        .privacySensitive()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(heading.hasPrefix(face.name) ? heading : "\(face.name), \(heading)")
        if linked, let link = FleetLinks.agent(face.sessionId) {
            Link(destination: link) { content }
        } else {
            content
        }
    }
}

/// The top waiter on the medium tile: the face, what they want, how long and
/// how many more. The words name an agent, so they hide on a locked phone.
struct WidgetWho: View {
    let slug: String
    let title: String
    let since: Double
    let more: String
    let link: URL?

    var body: some View {
        if let link {
            Link(destination: link) { content }
        } else {
            content
        }
    }

    private var content: some View {
        HStack(alignment: .center, spacing: 10) {
            WidgetRingFace(slug: slug, rule: "alert", size: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text(title)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                    .fixedSize(horizontal: false, vertical: true)
                HStack(spacing: 4) {
                    if since > 0 { WaitedText(since: since) }
                    if since > 0 && !more.isEmpty { Text("\u{00B7}") }
                    if !more.isEmpty { Text(more) }
                }
                .font(.system(size: 12))
                .foregroundStyle(WidgetTheme.muted)
            }
            .privacySensitive()
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }
}

/// The wide Lock Screen tile: who waits, for how long and what kind of ask.
/// It holds names, so it hides on a locked phone where the person says so.
struct WideFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            if stale {
                Text(summary.oldLine)
                    .font(.system(size: 14, weight: .semibold))
                LastHeardLines.line(Date(timeIntervalSince1970: summary.generatedAt))
                    .font(.system(size: 12))
            } else if let top = summary.top, !top.name.isEmpty, summary.heroIsNeedsYou {
                HStack(spacing: 4) {
                    Text(top.name)
                    if top.since > 0 {
                        Text("\u{00B7}")
                        WaitedText(since: top.since)
                    }
                }
                .font(.system(size: 12))
                Text(summary.topAsk)
                    .font(.system(size: 14, weight: .semibold))
                    .fixedSize(horizontal: false, vertical: true)
            } else if summary.heroIsNeedsYou {
                Text(WidgetWords.head(summary))
                    .font(.system(size: 14, weight: .semibold))
                Text("Open Dark Army")
                    .font(.system(size: 12))
            } else {
                Text(WidgetWords.head(summary))
                    .font(.system(size: 14, weight: .semibold))
                if let second {
                    Text(second)
                        .font(.system(size: 12))
                        .lineLimit(1)
                }
                Text(WidgetWords.limit(summary.bars.first))
                    .font(.system(size: 12))
                    .lineLimit(1)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .privacySensitive()
        .accessibilityElement(children: .combine)
        .widgetURL(WidgetPress.address(.wide, summary, stale: stale))
    }

    /// The first agent and its card, or what waits for review.
    private var second: String? {
        if summary.nobodyWorks { return WidgetWords.toReview(summary) }
        guard let first = summary.fleet.first, !first.cardLine.isEmpty else { return nil }
        return first.name.isEmpty ? first.cardLine : "\(first.name): \(first.cardLine)"
    }
}

/// Dark Army's mark on the tile — the same PNG the phone's `BrandMark` draws,
/// loaded through `Bundle.main`, which in an app extension *is* the appex.
/// The brand folder is in the widget's own Resources phase for exactly that
/// reason; without it the loader returns nil and the tile simply draws no
/// mark. No framed square: the tile's container background is already
/// `WidgetTheme.bg`, so the phone's box-and-hairline would be invisible
/// chrome.
struct WidgetBrandMark: View {
    var size: CGFloat = 14

    var body: some View {
        Group {
            if let image = Self.image {
                Image(uiImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFit()
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// One read per extension process, at first draw — never per-render.
    /// A widget has ~30 MB and no budget for disk in a body. It reads the
    /// 96px copy, never the 768px master: a Live Activity draws an image
    /// that large as a grey box on the Lock Screen.
    private static let image: UIImage? = {
        guard let url = Bundle.main.url(forResource: "brand", withExtension: nil)?
                .appendingPathComponent("fsociety-mark-widget.png")
        else { return nil }
        return UIImage(contentsOfFile: url.path)
    }()
}

/// The time of the note: the summary's `generatedAt`, when the app last
/// heard from the Mac, not when the widget last reloaded. It turns amber once
/// the tile is admitting staleness.
struct AgeLine: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        Text(Date(timeIntervalSince1970: summary.generatedAt), style: .time)
            .font(.system(size: 12))
            .foregroundStyle(stale ? WidgetTheme.attention : WidgetTheme.muted)
    }
}


/// One portrait, loaded through `Bundle.main` — **which in an appex is the
/// appex**, which is why the `portraits` and `brand` folders are in the
/// widget's own Resources phase (`FaceFile` says which holds a slug). The panel's SwiftPM resource accessor compiles here and
/// finds nothing at runtime: every face silently blank, and no gate in this
/// repo would notice.
///
/// The full-size PNG is 512×512 and decodes to about a megabyte; the
/// extension has about thirty, and a dozen rendered entries holding a dozen
/// of those is how a widget is jetsammed. So the loader reduces to a 3×
/// thumbnail immediately and caches **only that**, letting the full decode
/// go out of scope. Misses are cached too, as `Cast.portrait(_:)` does.
///
/// A slug with no art draws its initial on a plain tile — the phone's and
/// the panel's rule: never a hashed stranger. No slug at all draws the mark.
struct WidgetFacePortrait: View {
    let slug: String
    var size: CGFloat = 44

    var body: some View {
        Group {
            if let image = Self.portrait(slug) {
                accented(Image(uiImage: image).resizable().interpolation(.high))
                    .scaledToFill()
            } else if slug.isEmpty {
                WidgetBrandMark(size: size * 0.7)
            } else {
                ZStack {
                    Rectangle().fill(WidgetTheme.line)
                    Text(String(slug.prefix(1)).uppercased())
                        .font(.system(size: size * 0.45, weight: .bold,
                                      design: .monospaced))
                        .foregroundStyle(WidgetTheme.text)
                }
            }
        }
        .frame(width: size, height: size)
        .clipped()
    }

    /// Tinted and clear tiles flatten a picture to one ink; from iOS 18 a
    /// portrait keeps its own light and shade.
    @ViewBuilder
    private func accented(_ image: Image) -> some View {
        if #available(iOS 18.0, *) {
            image.widgetAccentedRenderingMode(.desaturated)
        } else {
            image
        }
    }

    private static var cache: [String: UIImage?] = [:]

    private static func portrait(_ slug: String) -> UIImage? {
        let key = slug.lowercased()
        if let hit = cache[key] { return hit }
        let url = FaceFile.place(for: key).flatMap { place in
            Bundle.main.url(forResource: place.folder, withExtension: nil)?
                .appendingPathComponent(place.file)
        }
        let thumbnail = url
            .flatMap { UIImage(contentsOfFile: $0.path) }?
            .preparingThumbnail(of: CGSize(width: 132, height: 132))
        cache[key] = thumbnail
        return thumbnail
    }
}
