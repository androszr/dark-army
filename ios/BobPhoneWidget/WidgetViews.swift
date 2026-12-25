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

/// Never heard from the Mac: no counts to fake, one instruction.
struct NotConnectedView: View {
    var wide = false

    static let title = "Connect your Mac"
    static let detail = "Open Dark Army once to start"

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            if !wide { WidgetBrandMark(size: 30) }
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
        .accessibilityElement(children: .combine)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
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
    var largeHead: String {
        !heroIsNeedsYou && working <= 0 ? "Nobody is working" : heroLine
    }

    /// The same numbers once they are old: said in the past.
    var oldLine: String {
        if needsYou > 0 { return "\(needsYou) needed you" }
        if working > 0 { return "\(working) were working" }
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

/// systemSmall: the first waiter's face and the number, "Ledger asks" and the
/// kind of ask; else who is working. The whole tile opens Needs you.
struct SmallFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .center, spacing: 6) {
                if let face = summary.leadingFace {
                    WidgetRingFace(slug: face.slug, rule: stale ? "sleep" : face.rule, size: 38)
                } else {
                    WidgetBrandMark(size: 30)
                }
                Spacer(minLength: 4)
                if !stale {
                    Text("\(summary.leadingNumber)")
                        .font(.system(size: 30, weight: .bold))
                        .foregroundStyle(WidgetTheme.text)
                        .privacySensitive()
                        .accessibilityLabel(summary.heroLine)
                }
            }
            Spacer(minLength: 0)
            words
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }

    @ViewBuilder private var words: some View {
        if stale {
            Text(summary.oldLine)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(WidgetTheme.text)
                .privacySensitive()
            LastHeardLines(summary: summary)
        } else if summary.heroIsNeedsYou {
            Text(summary.top.map { $0.name.isEmpty ? "An agent asks" : "\($0.name) asks" }
                 ?? "\(summary.needsYou) need you")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(WidgetTheme.text)
                .privacySensitive()
            if !summary.topAsk.isEmpty {
                Text(summary.topAsk)
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .privacySensitive()
            }
        } else {
            Text(summary.working > 0 ? "All working" : "Nobody is working")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(WidgetTheme.text)
                .fixedSize(horizontal: false, vertical: true)
            if summary.working > 0 {
                Text("\(summary.working) working")
                    .font(.system(size: 12))
                    .foregroundStyle(WidgetTheme.muted)
                    .privacySensitive()
            }
        }
    }
}

/// systemMedium: the top waiter with Deny and a filled Allow while the note
/// is fresh; else up to four faces, how many work and one usage bar.
struct MediumFleetView: View {
    let summary: FleetSummary
    let stale: Bool
    /// This hour's face, which the quiet row starts from; `nil` from an older
    /// app's note.
    let face: FleetSummary.Face?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if stale {
                old
            } else if summary.heroIsNeedsYou {
                asking
            } else {
                quiet
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }

    @ViewBuilder private var old: some View {
        HStack(alignment: .center, spacing: 10) {
            if let slug = summary.top?.slug, !slug.isEmpty, summary.needsYou > 0 {
                WidgetFacePortrait(slug: slug, size: 40)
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

    @ViewBuilder private var asking: some View {
        if let top = summary.top, !top.name.isEmpty {
            let wants = NeedsYouAttributes.ContentState(kind: top.kind, toolClass: top.toolClass)
                .askLine
            WidgetWho(slug: top.slug, title: "\(top.name) \(wants)", since: top.since,
                      more: summary.moreWaiting, link: FleetLinks.agent(top.sessionId))
        } else {
            Text(summary.heroLine)
                .font(.system(size: 20, weight: .bold))
                .foregroundStyle(WidgetTheme.text)
                .privacySensitive()
        }
        Spacer(minLength: 0)
        // Allow / Deny for the top ask, Dismiss for a waiting agent
        // (`Button(intent:)`, run in the app after the unlock).
        if let row = summary.buttonRow(stale: stale) { row }
    }

    /// The faces from this hour's one onwards, at most four.
    private var faces: [FleetSummary.Face] {
        let all = summary.faces
        let start = face.flatMap { all.firstIndex(of: $0) } ?? 0
        return Array((all[start...] + all[..<start]).prefix(4))
    }

    @ViewBuilder private var quiet: some View {
        HStack(alignment: .center, spacing: 8) {
            ForEach(Array(faces.enumerated()), id: \.offset) { _, one in
                WidgetRingFace(slug: one.slug, rule: one.rule, size: 32)
            }
            Spacer(minLength: 4)
            Text(summary.working > 0 ? "\(summary.working) working" : "Nobody is working")
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(WidgetTheme.text)
                .fixedSize(horizontal: false, vertical: true)
                .privacySensitive()
        }
        Spacer(minLength: 0)
        if let bar = summary.bars.first {
            Link(destination: FleetLinks.tagged(URL(string: "bobphone://usage")!, from: .widget)) {
                ProviderMeter(bar: bar)
            }
        }
    }
}

/// systemLarge: the number, the time of the note and four full rows, each a
/// link to its agent.
struct LargeFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    static let rows = 4
    static let rowHeight: CGFloat = 48

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(stale ? summary.oldLine : summary.largeHead)
                    .font(.system(size: 20, weight: .bold))
                    .foregroundStyle(WidgetTheme.text)
                    .privacySensitive()
                Spacer(minLength: 4)
                AgeLine(summary: summary, stale: stale)
            }
            if stale { LastHeardLines(summary: summary) }
            ForEach(Array(summary.fleet.prefix(Self.rows).enumerated()), id: \.offset) { _, row in
                let asks = summary.top?.sessionId == row.sessionId && !stale
                    && !summary.topAsk.isEmpty
                WidgetFleetRow(face: row,
                               title: asks ? "\(row.name) \(summary.topAsk)" : row.doing,
                               old: stale,
                               since: asks ? summary.top?.since ?? 0 : 0)
            }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }
}

/// One agent on the large tile: the face in its ring, what it is on, its name.
struct WidgetFleetRow: View {
    let face: FleetSummary.Face
    let title: String
    var old = false
    /// When this row's wait began; 0 draws no time.
    var since: Double = 0

    var body: some View {
        let content = HStack(alignment: .center, spacing: 10) {
            WidgetRingFace(slug: face.slug, rule: old ? "sleep" : face.rule, size: 36)
            VStack(alignment: .leading, spacing: 1) {
                Text(title.isEmpty ? face.name : title)
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                HStack(spacing: 4) {
                    Text(face.rule == "alert" && !old ? "\(face.name) \u{00B7} needs you" : face.name)
                    if since > 0 {
                        Text("\u{00B7}")
                        WaitedText(since: since)
                    }
                }
                .font(.system(size: 12))
                .foregroundStyle(WidgetTheme.muted)
            }
            // The tile's one capped line: a fixed-height row in a fixed tile.
            .lineLimit(1)
            Spacer(minLength: 0)
        }
        .frame(minHeight: LargeFleetView.rowHeight)
        .contentShape(Rectangle())
        .privacySensitive()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(title.hasPrefix(face.name) ? title : "\(face.name), \(title)")
        if let link = FleetLinks.agent(face.sessionId) {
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
            } else {
                Text(summary.heroLine)
                    .font(.system(size: 14, weight: .semibold))
                Text(summary.heroIsNeedsYou ? "Open Dark Army" : "Nobody needs you")
                    .font(.system(size: 12))
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .privacySensitive()
        .accessibilityElement(children: .combine)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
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

struct ProviderMeter: View {
    let bar: FleetSummary.Bar

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                Text(bar.provider.uppercased())
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(WidgetTheme.muted)
                Text(bar.stale ? "–" : "\(Int(bar.percent))%")
                    .font(.system(size: 12, weight: .semibold,
                                  design: .monospaced))
                    .foregroundStyle(bar.stale ? WidgetTheme.muted
                                     : WidgetTheme.meterColor(bar.percent))
                    .privacySensitive()
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Rectangle()
                        .fill(WidgetTheme.line)
                    if !bar.stale {
                        Rectangle()
                            .fill(WidgetTheme.meterColor(bar.percent))
                            .frame(width: geo.size.width
                                   * min(1.0, max(0.0, bar.percent / 100.0)))
                    }
                }
            }
            .frame(height: 3)
        }
    }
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
