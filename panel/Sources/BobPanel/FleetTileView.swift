import SwiftUI
import AppKit

/// A tile's words: the column's selectable text (`ColumnText`) in the tile's
/// own letters. A plain press on them presses the tile; selecting them or
/// opening a link does not.
struct FleetWords: View {
    /// One subject for every press in the fleet, so a newer one drops a tile
    /// press still waiting (`ColumnPress.settle`).
    static let pressSubject = "fleet-tile"

    let text: String
    let size: CGFloat
    var weight: NSFont.Weight = .regular
    var face: ColumnText.Face = .prose
    let color: Color
    var lines = 1
    let onPress: () -> Void

    var body: some View {
        ColumnText(text: text, size: size, weight: weight, color: color, face: face,
                   lineLimit: lines, onPress: onPress, pressSubject: Self.pressSubject)
    }
}

/// The tile's age, waking only when its words can change.
private struct FleetTileAge: View {
    let since: Double
    let ticking: Bool

    var body: some View {
        if ticking {
            TimelineView(DashboardAgeClock(since: since)) { context in
                age(now: context.date.timeIntervalSince1970)
            }
        } else {
            age(now: Date().timeIntervalSince1970)
        }
    }

    private func age(now: Double) -> some View {
        Text(FleetAge.text(startedAt: since, now: now))
            .font(Theme.mono(10).monospacedDigit())
            .foregroundStyle(Theme.dim)
            .lineLimit(1)
            .accessibilityLabel(FleetAge.spoken(startedAt: since, now: now))
    }
}

/// One agent's tile. Its one button is the ground **behind** the words, since
/// text inside a button cannot be selected: the words press it themselves and
/// everything else drawn lets the click through. `⌗`, `↗` and Restart are laid
/// over slots the tile reserves, so each is its own stop for the keyboard and
/// VoiceOver.
struct FleetTileView: View, Equatable {
    let tile: FleetTile
    var armed = false
    var ticking = true
    var onPress: () -> Void = {}
    var onShowCard: () -> Void = {}
    var onJump: () -> Void = {}
    var onRestart: () -> Void = {}

    /// The closures are left out, as `ProcessRow` leaves them.
    static func == (a: FleetTileView, b: FleetTileView) -> Bool {
        a.tile == b.tile && a.armed == b.armed && a.ticking == b.ticking
    }

    private static let margin: CGFloat = 8
    private static let padding: CGFloat = 10
    private static let faceSize: CGFloat = 28
    private static let chipSpacing: CGFloat = 6
    private static let restartHeight: CGFloat = 20

    var body: some View {
        face
            // The button says the tile once: its words are not read again.
            .accessibilityHidden(true)
            .background {
                Button {
                    press(onPress)
                } label: { ground }
                    .buttonStyle(.plain)
                    .clickable()
                    .reportsKeyboardFocus()
                    .help(tile.help)
                    .accessibilityLabel(spoken)
                    .accessibilityValue(FleetTiles.spokenValue(tile))
            }
            .overlay(alignment: .topTrailing) { chips.padding(Self.padding) }
            .overlay(alignment: .bottomTrailing) {
                if tile.gone { restart.padding(Self.padding) }
            }
            .padding(.horizontal, Self.margin)
            .padding(.vertical, 2)
    }

    /// A press that is not on the words: newer than one still waiting on them.
    private func press(_ action: () -> Void) {
        ColumnPress.settle([FleetWords.pressSubject])
        action()
    }

    private var spoken: String {
        var parts = [tile.name, tile.word]
        if tile.needsYou { parts.append("needs you") }
        if !tile.refusal.isEmpty { parts.append(tile.refusal) }
        if !tile.help.isEmpty { parts.append(tile.help) }
        return parts.joined(separator: ", ")
    }

    private var quiet: Bool { tile.band == .idle || tile.band == .finished }

    private var face: some View {
        HStack(alignment: .top, spacing: 8) {
            portrait
            VStack(alignment: .leading, spacing: 3) {
                firstLine
                second
                if !tile.detail.isEmpty {
                    FleetWords(text: tile.detail, size: 10, face: .mono,
                               color: tile.handoff ? Theme.attention : Theme.dim,
                               lines: 2, onPress: onPress)
                }
                if !tile.refusal.isEmpty {
                    FleetWords(text: tile.refusal, size: 10, color: Theme.attention,
                               lines: 3, onPress: onPress)
                }
                if tile.gone {
                    Color.clear.frame(height: Self.restartHeight).allowsHitTesting(false)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(Self.padding)
    }

    private var ground: some View {
        RoundedRectangle(cornerRadius: Theme.cardRadius)
            .fill(quiet ? Theme.surface : Theme.card)
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius)
                .strokeBorder(edge, lineWidth: 1))
            .contentShape(Rectangle())
    }

    private var edge: Color {
        if tile.gone { return Theme.attention.opacity(0.6) }
        if tile.needsYou { return StateMarkView.colour(.waiting).opacity(0.85) }
        if tile.mark == .working { return Theme.phosphor.opacity(0.5) }
        return Theme.hair
    }

    @ViewBuilder
    private var portrait: some View {
        if !tile.face.isEmpty, let image = Cast.portrait(tile.face) {
            Image(nsImage: image)
                .interpolation(.high)
                .resizable()
                .scaledToFill()
                .frame(width: Self.faceSize, height: Self.faceSize)
                .clipShape(Circle())
                .opacity(AvatarView.portraitDim)
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        } else {
            Text(AvatarView.initial(of: tile.name.lowercased()))
                .font(Theme.mono(Self.faceSize * 0.4, weight: .medium))
                .foregroundStyle(Theme.faint)
                .frame(width: Self.faceSize, height: Self.faceSize)
                .background(Circle().fill(Theme.bg))
                .allowsHitTesting(false)
                .accessibilityHidden(true)
        }
    }

    private var stateColor: Color {
        if tile.gone { return Theme.attention }
        guard let mark = tile.mark else { return Theme.faint }
        return StateMarkView.colour(mark)
    }

    /// The name gives way first; word, age, context and chips keep theirs.
    private var firstLine: some View {
        HStack(spacing: 6) {
            FleetWords(text: tile.name, size: 12, weight: .semibold,
                       color: Theme.text, onPress: onPress)
            if let mark = tile.mark {
                StateMarkView(mark: mark, size: 10).allowsHitTesting(false)
            }
            Text(tile.word)
                .font(Theme.mono(10, weight: .medium))
                .foregroundStyle(stateColor)
                .padding(.horizontal, tile.mark == nil ? 0 : 3)
                .padding(.vertical, tile.mark == nil ? 0 : 1)
                .overlay(Rectangle().strokeBorder(
                    tile.mark == nil ? Color.clear : stateColor, lineWidth: 1))
                .fixedSize()
                .allowsHitTesting(false)
            Spacer(minLength: 0)
            if let since = tile.ageSince {
                FleetTileAge(since: since, ticking: ticking).fixedSize()
                    .allowsHitTesting(false)
            }
            if let ctx = tile.ctx {
                Text("\(ctx)%")
                    .font(Theme.mono(10))
                    .foregroundStyle(ctxColor(ctx))
                    .fixedSize()
                    .allowsHitTesting(false)
                    .accessibilityLabel("context \(ctx) percent")
            }
            // The chips' slots.
            if tile.hasCard { chipSlot }
            if tile.canJump { chipSlot }
        }
        .frame(height: ProcessRow.chipSize)
    }

    private var chipSlot: some View {
        Color.clear.frame(width: ProcessRow.chipSize, height: ProcessRow.chipSize)
            .allowsHitTesting(false)
    }

    private func ctxColor(_ pct: Int) -> Color {
        var metrics = Metrics()
        metrics.ctxUsedPct = Double(pct)
        metrics.exceeds200k = tile.ctxOver
        return ProcessRow.ctxColor(metrics)
    }

    @ViewBuilder
    private var second: some View {
        if let since = tile.restingSince {
            if ticking {
                TimelineView(.periodic(from: .now, by: 5)) { context in
                    title(FleetTiles.rowlessWords(
                        openedAt: since, asOf: context.date.timeIntervalSince1970))
                }
            } else {
                title(FleetTiles.rowlessWords(
                    openedAt: since, asOf: Date().timeIntervalSince1970))
            }
        } else if !tile.title.isEmpty {
            title(tile.title)
        }
    }

    private func title(_ words: String) -> some View {
        FleetWords(text: words, size: 12, color: quiet ? Theme.muted : Theme.text,
                   lines: quiet ? 1 : 2, onPress: onPress)
    }

    private var chips: some View {
        HStack(spacing: Self.chipSpacing) {
            if tile.hasCard {
                RowChip(glyph: "⌗", label: ProcessRow.cardLabel,
                        action: { press(onShowCard) })
            }
            if tile.canJump {
                RowChip(glyph: "↗", label: ProcessRow.jumpLabel,
                        action: { press(onJump) })
            }
        }
    }

    private var restart: some View {
        Button(armed ? ChiefTeamRules.restartQuestion : "Restart") { press(onRestart) }
            .clickable()
            .reportsKeyboardFocus()
            .controlSize(.small)
            .buttonStyle(.bordered)
            .frame(height: Self.restartHeight)
    }
}
