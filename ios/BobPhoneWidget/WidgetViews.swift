import SwiftUI
import UIKit
import WidgetKit

/// The widget's semantic roles use the same generated Signal tokens as the
/// phone. WidgetKit keeps its own compact typography and native accessory ink.
enum WidgetTheme {
    static let bg = SignalTokens.surface
    static let text = SignalTokens.text
    static let muted = SignalTokens.muted
    static let accent = SignalTokens.accent
    /// Ink on a filled `accent` button (Allow).
    static let accentInk = SignalTokens.accentInk
    static let attention = SignalTokens.attention
    static let danger = SignalTokens.danger
    /// The one alarm colour (UI audit F1): a person is waiting. Warnings
    /// and a stale tile stay `attention`.
    static let needsYou = SignalTokens.needsYou
    static let onNeedsYou = SignalTokens.onNeedsYou
    static let line = SignalTokens.line

    /// The usage steps, `menu_format.USAGE_WARN_PERCENT` /
    /// `USAGE_CRIT_PERCENT` — the panel formats its own rows in Swift and
    /// so does the widget; the constants are the contract, pinned by
    /// `test_phone_widget.py`. Colour is an exception signal: neutral ink
    /// to 75, amber to 90, red above.
    static let warnPercent = 75.0
    static let critPercent = 90.0

    /// The medium tile's two blocks (UI audit B3), decided by numbers rather
    /// than by a `GeometryReader` — a widget's content width is known and a
    /// reader inside a fixed container is a second source of truth.
    ///
    /// `329 − 120 − 12 = 197 ≥ 180`: the hero keeps room for a three-digit
    /// `999 need you` at 28pt (~175pt) and for two 44pt buttons 12pt apart.
    /// Do not widen the usage block without redoing the arithmetic.
    static let mediumContentWidth: CGFloat = 329
    static let usageColumnWidth: CGFloat = 120
    static let columnSpacing: CGFloat = 12
    static let minHeroColumnWidth: CGFloat = 180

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
                Group {
                    if family == .accessoryCircular {
                        CircularFleetView(summary: summary, stale: stale)
                    } else if family == .systemLarge {
                        LargeFleetView(summary: summary, stale: stale)
                            .opacity(stale ? 0.55 : 1.0)
                    } else if family == .systemMedium {
                        MediumFleetView(summary: summary, stale: stale,
                                        face: entry.face)
                            .opacity(stale ? 0.55 : 1.0)
                    } else {
                        SmallFleetView(summary: summary, stale: stale)
                            .opacity(stale ? 0.55 : 1.0)
                    }
                }
            } else if family == .accessoryCircular {
                CircularEmptyView()
            } else {
                // Never heard from the Mac: no counts to fake, one instruction.
                VStack(spacing: 6) {
                    WidgetBrandMark(size: 20)
                    // The tile's only content, so it speaks — the medium
                    // header's prompt does not.
                    WidgetPromptLine(path: "~", command: "open Dark Army",
                                     commandColor: WidgetTheme.muted, size: 11)
                }
                .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
            }
        }
    }

    @ViewBuilder
    private func familyBackground<Content: View>(
        @ViewBuilder content: () -> Content
    ) -> some View {
        if family == .accessoryCircular {
            content()
                .containerBackground(for: .widget) { AccessoryWidgetBackground() }
        } else {
            content()
                .containerBackground(WidgetTheme.bg, for: .widget)
        }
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

/// `root@darkarmy:<path>$ [command]`, mirroring the phone's and the panel's
/// `PromptLine`. No block cursor — a blink is a clock.
///
/// One parameter the originals lack: `sensitive`, which redacts the command
/// on the lock screen. The waiting count is a number the tile already hides
/// there, and the words that restate it must hide with it.
struct WidgetPromptLine: View {
    var path: String
    var command: String = ""
    var commandColor: Color? = nil
    var sensitive: Bool = false
    var size: CGFloat = 10

    var body: some View {
        HStack(spacing: 0) {
            Text("root@darkarmy:")
                .foregroundStyle(WidgetTheme.accent)
            Text(path)
                .foregroundStyle(WidgetTheme.text)
            Text("$")
                .foregroundStyle(WidgetTheme.accent)
            if !command.isEmpty {
                let words = Text(" \(command)")
                    .foregroundStyle(commandColor ?? WidgetTheme.text)
                if sensitive {
                    words.privacySensitive()
                } else {
                    words
                }
            }
        }
        .font(.system(size: size, design: .monospaced))
        .lineLimit(1)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken)
    }

    private var spoken: String {
        command.isEmpty ? "root@darkarmy:\(path)$" : "root@darkarmy:\(path)$ \(command)"
    }
}

/// systemSmall: the needs-you count, big, with the working count under it.
/// The whole tile deep-links to the Needs-you tab (behind the face check).
struct SmallFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                // The mark alone: 158pt would truncate a prompt mid-path.
                WidgetBrandMark(size: 12)
                // With nobody waiting the big number is the workers.
                Text(summary.heroIsNeedsYou ? "NEEDS YOU" : "WORKING")
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(WidgetTheme.muted)
            }
            Text("\(summary.heroIsNeedsYou ? summary.needsYou : summary.working)")
                .font(.system(size: 40, weight: .bold, design: .monospaced))
                .foregroundStyle(summary.heroIsNeedsYou
                                 ? WidgetTheme.needsYou : WidgetTheme.text)
                .privacySensitive()
                // VoiceOver reads the header and the bare digit as two
                // unrelated utterances; one sentence says what the number is.
                .accessibilityLabel(summary.heroLine)
            if summary.heroIsNeedsYou {
                Text("\(summary.working) working")
                    .font(.system(size: 11))
                    .foregroundStyle(WidgetTheme.text)
                    .privacySensitive()
                    .accessibilityLabel("\(summary.working) working")
            }
            if let review = summary.reviewLine {
                Text(review)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(WidgetTheme.attention)
                    .privacySensitive()
            }
            Spacer(minLength: 0)
            AgeLine(summary: summary, stale: stale)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }
}

/// systemMedium (UI audit B3): **one hero and one secondary block**. The
/// hero is `N need you` at 28pt, then who is at the top — the waiter's
/// portrait, name and what it wants ("wants to run a command", the Live
/// Activity's own `askLine` over `summary.top`) — and, while the note is
/// fresh, the full-width Allow / Deny or Dismiss row. With nobody waiting the
/// hero names the rotating face instead (`face`: working, else standing by).
/// The secondary block is the usage meters, linked to the Usage tab. No
/// prompt line and no slogan. Everything else keeps the tile's own needs-you
/// link.
struct MediumFleetView: View {
    let summary: FleetSummary
    let stale: Bool
    /// **Absent, not empty**: an older app's note carries no roster, the
    /// provider hands down `nil`, and the hero simply names nobody with no
    /// waiter. The tile must never fall through to the "open Dark Army"
    /// placeholder for a missing roster; that sentence means "never heard
    /// from the Mac".
    let face: FleetSummary.Face?

    /// The hero figure's size: the tile's one big number (≥ 28pt).
    static let heroSize: CGFloat = 28

    var body: some View {
        HStack(alignment: .top, spacing: WidgetTheme.columnSpacing) {
            VStack(alignment: .leading, spacing: 4) {
                // "0 need you" says nothing: with nobody waiting the hero
                // counts the workers (`FleetSummary.heroLine`).
                Text(summary.heroLine)
                    .font(.system(size: Self.heroSize, weight: .bold))
                    .foregroundStyle(summary.heroIsNeedsYou && !stale
                                     ? WidgetTheme.needsYou : WidgetTheme.text)
                    .privacySensitive()
                    .accessibilityLabel(summary.heroLine)
                // Who is at the top, then — with no button to offer — the
                // live fleet, so the tile names who is doing what instead of
                // one rotating face over an empty half.
                if summary.top != nil || summary.fleet.isEmpty {
                    who
                }
                // Allow / Deny for the top ask, Dismiss for a waiting agent
                // (`Button(intent:)`, run in the app after the unlock); only
                // while the note is fresh.
                if let row = summary.buttonRow(stale: stale) {
                    Spacer(minLength: 0)
                    row
                } else {
                    let rows = summary.fleetRows(cap: summary.top == nil ? 3 : 1)
                    if !rows.isEmpty { WidgetFleetList(rows: rows) }
                    Spacer(minLength: 0)
                }
                AgeLine(summary: summary, stale: stale)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !summary.bars.isEmpty || !summary.stages.isEmpty {
                VStack(alignment: .leading, spacing: 8) {
                    if !summary.bars.isEmpty {
                        Link(destination: FleetLinks.tagged(URL(string: "bobphone://usage")!, from: .widget)) {
                            VStack(alignment: .leading, spacing: 6) {
                                ForEach(summary.bars, id: \.provider) { bar in
                                    ProviderMeter(bar: bar)
                                }
                            }
                        }
                    }
                    if summary.stages.isEmpty {
                        Text(summary.countsLine)
                            .font(.system(size: 11))
                            .foregroundStyle(WidgetTheme.muted)
                            .privacySensitive()
                            .fixedSize(horizontal: false, vertical: true)
                    } else {
                        WidgetPipeline(stages: summary.tileStages, columns: 2)
                    }
                    Spacer(minLength: 0)
                }
                .frame(width: WidgetTheme.usageColumnWidth)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }

    /// The top waiter, else the rotating face; nothing from an older note.
    @ViewBuilder private var who: some View {
        if let top = summary.top, !top.name.isEmpty {
            let wants = NeedsYouAttributes.ContentState(kind: top.kind, toolClass: top.toolClass)
                .askLine
            WidgetWho(slug: top.slug, name: top.name, words: wants,
                      rule: "alert", link: FleetLinks.agent(top.sessionId))
        } else if let face {
            WidgetWho(slug: face.slug, name: face.name, words: face.doing,
                      rule: face.rule, link: FleetLinks.agent(face.sessionId))
        }
    }
}

/// systemLarge: the phone's dashboard on the home screen. The hero and the
/// top waiter with its buttons, then the live fleet — who is on which
/// project and card — then the board's pipeline (Done awaiting review in
/// amber) and the usage meters. Every block opens its own tab; a fleet row
/// opens that agent.
struct LargeFleetView: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(summary.heroLine)
                    .font(.system(size: MediumFleetView.heroSize, weight: .bold))
                    .foregroundStyle(summary.heroIsNeedsYou && !stale
                                     ? WidgetTheme.needsYou : WidgetTheme.text)
                    .privacySensitive()
                    .accessibilityLabel(summary.heroLine)
                Spacer(minLength: 4)
                AgeLine(summary: summary, stale: stale)
            }
            if summary.heroIsNeedsYou {
                Text(summary.countsLine)
                    .font(.system(size: 11))
                    .foregroundStyle(WidgetTheme.muted)
                    .privacySensitive()
            }
            if let top = summary.top, !top.name.isEmpty {
                let wants = NeedsYouAttributes.ContentState(kind: top.kind,
                                                            toolClass: top.toolClass).askLine
                WidgetWho(slug: top.slug, name: top.name, words: wants,
                          rule: "alert", link: FleetLinks.agent(top.sessionId))
                if let row = summary.buttonRow(stale: stale) { row }
            }
            let rows = summary.fleetRows(cap: summary.top == nil ? FleetSummary.maxFleet : 4)
            if !rows.isEmpty {
                WidgetSectionTitle(text: "LIVE FLEET")
                WidgetFleetList(rows: rows)
            }
            Spacer(minLength: 0)
            if !summary.stages.isEmpty {
                WidgetSectionTitle(text: "PIPELINE")
                WidgetPipeline(stages: summary.stages, columns: summary.stages.count)
            }
            if !summary.bars.isEmpty {
                Link(destination: FleetLinks.tagged(URL(string: "bobphone://usage")!, from: .widget)) {
                    HStack(alignment: .top, spacing: 12) {
                        ForEach(summary.bars, id: \.provider) { bar in
                            ProviderMeter(bar: bar)
                        }
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .widgetURL(FleetLinks.tagged(URL(string: "bobphone://needs"), from: .widget))
    }
}

/// A block's small caps heading on the large tile.
struct WidgetSectionTitle: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.system(size: 9, weight: .semibold))
            .foregroundStyle(WidgetTheme.muted)
    }
}

/// The live fleet, one row per agent (`FleetSummary.fleet`).
struct WidgetFleetList: View {
    let rows: [FleetSummary.Face]

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                WidgetFleetRow(face: row)
            }
        }
    }
}

/// One agent in a line: a small portrait over its state rule, the name and
/// what it is on. The tile's one capped line — a fixed-height list row in a
/// fixed-size tile, where a wrap would push the rows below off the tile.
/// The words hide on the lock screen with the counts, and the row speaks as
/// one sentence.
struct WidgetFleetRow: View {
    let face: FleetSummary.Face

    var body: some View {
        let content = HStack(alignment: .center, spacing: 6) {
            VStack(spacing: 2) {
                WidgetFacePortrait(slug: face.slug, size: 18)
                WidgetStateRule(rule: face.rule, width: 18)
            }
            Text(face.name)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(face.rule == "alert" ? WidgetTheme.needsYou : WidgetTheme.text)
            + Text("  " + face.doing)
                .font(.system(size: 11))
                .foregroundStyle(WidgetTheme.muted)
        }
        .lineLimit(1)
        .privacySensitive()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(face.name), \(face.doing)")
        if let link = FleetLinks.agent(face.sessionId) {
            Link(destination: link) { content }
        } else {
            content
        }
    }
}

/// The board's stages as a grid of counts, the amber one being the stage
/// waiting on a person. The whole strip opens the board.
struct WidgetPipeline: View {
    let stages: [FleetSummary.Stage]
    let columns: Int

    var body: some View {
        Link(destination: FleetLinks.boardURL) {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6,
                                                         alignment: .leading),
                                     count: max(1, columns)),
                      alignment: .leading, spacing: 6) {
                ForEach(stages, id: \.column) { stage in
                    VStack(alignment: .leading, spacing: 1) {
                        Text(stage.name.uppercased())
                            .font(.system(size: 8, weight: .semibold))
                            .foregroundStyle(WidgetTheme.muted)
                        Text("\(stage.count)")
                            .font(.system(size: 14, weight: .bold, design: .monospaced))
                            .foregroundStyle(stage.warn ? WidgetTheme.attention : WidgetTheme.text)
                    }
                }
            }
        }
        .privacySensitive()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Board: " + stages.map { "\($0.name) \($0.count)" }
            .joined(separator: ", "))
    }
}

/// One agent on the medium tile's hero: a portrait over its 2pt state rule,
/// the name and what it is doing or wants, in one VoiceOver sentence. The
/// words that name a waiting agent are the words the count hides on the lock
/// screen, so they hide with it. A face with a session behind it opens that
/// agent.
struct WidgetWho: View {
    let slug: String
    let name: String
    let words: String
    let rule: String
    let link: URL?

    var body: some View {
        if let link {
            Link(destination: link) { content }
        } else {
            content
        }
    }

    private var content: some View {
        HStack(alignment: .center, spacing: 8) {
            VStack(spacing: 3) {
                WidgetFacePortrait(slug: slug, size: 28)
                WidgetStateRule(rule: rule, width: 28)
            }
            VStack(alignment: .leading, spacing: 1) {
                Text(name)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(WidgetTheme.text)
                Text(words)
                    .font(.system(size: 12))
                    .foregroundStyle(rule == "alert" ? WidgetTheme.needsYou : WidgetTheme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .privacySensitive()
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(name), \(words)")
    }
}

struct ProviderMeter: View {
    let bar: FleetSummary.Bar

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 4) {
                Text(bar.provider.uppercased())
                    .font(.system(size: 9, weight: .semibold))
                    .foregroundStyle(WidgetTheme.muted)
                Text(bar.stale ? "–" : "\(Int(bar.percent))%")
                    .font(.system(size: 11, weight: .semibold,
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

/// "4m ago", counting itself up — `style: .relative` is redrawn by the
/// system, so the age stays current without a single timeline reload. The
/// date is the summary's `generatedAt` — when the app last heard from the
/// Mac — not when the widget last reloaded; the two drift apart the moment
/// the app closes, and the age line reports the honest one. The line turns
/// amber once the tile is admitting staleness.
struct AgeLine: View {
    let summary: FleetSummary
    let stale: Bool

    var body: some View {
        Text(Date(timeIntervalSince1970: summary.generatedAt),
             style: .relative)
            .font(.system(size: 9, design: .monospaced))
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
/// the panel's rule: never a hashed stranger.
struct WidgetFacePortrait: View {
    let slug: String
    var size: CGFloat = 44

    var body: some View {
        Group {
            if let image = Self.portrait(slug) {
                Image(uiImage: image)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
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

/// The 2pt line `Cast.StateRule` draws, restated the way `WidgetTheme`
/// restates the inks — the widget target compiles neither `Cast.swift` nor
/// `Theme.swift`. **Form before colour**: solid for work, solid for alert,
/// dashed for sleep and for anything this build does not recognise. The
/// words above already say the state, so colour is never alone.
struct WidgetStateRule: View {
    let rule: String
    var width: CGFloat = 44

    var body: some View {
        Path { path in
            path.move(to: CGPoint(x: 0, y: 1))
            path.addLine(to: CGPoint(x: width, y: 1))
        }
        .stroke(ink, style: StrokeStyle(lineWidth: 2, dash: dash))
        .frame(width: width, height: 2)
    }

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
}
