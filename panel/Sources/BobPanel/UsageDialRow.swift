import SwiftUI

/// The dashboard's limits panel as **one dial per account**
/// (`UsageDialRules`): the 5-hour window as the outer ring, the 7-day window
/// as the inner one, the fuller of the two in the centre, and a white tick on
/// each ring at how far through its window the clock is — colour past the
/// tick means the window is being spent faster than time passes. The
/// per-model week (Fable) is a row in the details, never on the tile.
///
/// Hovering a dial opens its details, which stay while the pointer is on the
/// dial or on them; a click pins them open until the next click or a click
/// elsewhere (`UsageDialButton`). The top bar's rings
/// (`LookRings`) open this same row in a popover. Colour keeps the strip's tiers: green, amber
/// from 75%, red from 90%. A window that has already reset draws a dashed
/// track and no arc, never a zero.
///
/// Both places read the same list (`UsageRow.collect`).
struct UsageDialRow: View {
    @ObservedObject var client: DaemonClient
    /// Where the row is drawn, for the analytics event.
    let place: UsageDialRules.Place

    private var dials: [UsageDialRules.Dial] {
        UsageDialRules.dials(UsageRow.collect(client))
    }

    var body: some View {
        let list = dials
        if list.isEmpty {
            Text("No usage reading yet")
                .font(Theme.Text.micro.prose())
                .foregroundStyle(Theme.subtle)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            // Wraps to a second line rather than squeezing.
            LazyVGrid(columns: [GridItem(.adaptive(minimum: UsageDialView.width,
                                                   maximum: UsageDialView.width + 12),
                                         spacing: 4, alignment: .top)],
                      alignment: .leading, spacing: 6) {
                ForEach(list) { dial in
                    UsageDialView(dial: dial, email: email(for: dial), place: place)
                }
            }
        }
    }

    private func email(for dial: UsageDialRules.Dial) -> String {
        guard dial.provider == "claude", let bar = dial.outer else { return "" }
        return client.context.accountEmails[UsageAccountRules.accountKey(bar)] ?? ""
    }
}

/// The hover-and-pin behaviour of a dial in both places: the label, a short wait
/// before the details open on hover, a click that pins them, and the one
/// `usage_dial_opened` event. The label closure is told whether the details
/// are open (or the pointer is over it) and whether they are pinned.
struct UsageDialButton<Label: View>: View {
    let dial: UsageDialRules.Dial
    var email = ""
    let place: UsageDialRules.Place
    let label: (_ lit: Bool, _ pinned: Bool) -> Label

    init(dial: UsageDialRules.Dial, email: String = "", place: UsageDialRules.Place,
         @ViewBuilder label: @escaping (_ lit: Bool, _ pinned: Bool) -> Label) {
        self.dial = dial
        self.email = email
        self.place = place
        self.label = label
    }

    @State private var hovering = false
    @State private var shown = false
    @State private var pinned = false
    @State private var hoverTask: Task<Void, Never>?
    @State private var watchTask: Task<Void, Never>?
    @State private var spots = UsageDialSpots()

    var body: some View {
        Button {
            pinned.toggle()
            if pinned {
                if !shown { opened(pinned: true) }
                shown = true
            } else {
                shown = hovering
                if shown { watch() }
            }
        } label: {
            label(shown || hovering, pinned)
                .background(UsageDialSpot { spots.dial = $0 })
        }
        .buttonStyle(.plain)
        .clickable()
        .onHover { inside in
            hovering = inside
            hoverTask?.cancel()
            if inside {
                // A short wait, so sweeping the pointer across the band does
                // not flash a popover under every dial it crosses.
                hoverTask = Task { @MainActor in
                    try? await Task.sleep(nanoseconds: 350_000_000)
                    // A dial lying under another dial's details stays shut.
                    guard !Task.isCancelled, hovering, !shown,
                          !UsageDialSpots.covered(NSEvent.mouseLocation) else { return }
                    opened(pinned: false)
                    shown = true
                    watch()
                }
            }
        }
        .onDisappear {
            hoverTask?.cancel()
            watchTask?.cancel()
        }
        .popover(isPresented: Binding(
            get: { shown },
            set: { open in
                shown = open
                if !open { pinned = false }
            }), arrowEdge: .bottom) {
            UsageDialDetails(dial: dial, email: email, pinned: pinned)
                .background(UsageDialSpot { spots.details = $0 })
        }
        .accessibilityLabel(spoken)
        .accessibilityHint("Shows this account's usage windows")
    }

    /// Closes details that are not pinned once the pointer has left both the
    /// dial and them. It asks where the pointer is rather than trusting the
    /// dial's own hover, which ends the moment the hand moves down to read.
    private func watch() {
        watchTask?.cancel()
        watchTask = Task { @MainActor in
            var away = 0
            while away < UsageDialRules.awayLooks {
                try? await Task.sleep(nanoseconds: 120_000_000)
                guard !Task.isCancelled, shown, !pinned else { return }
                away = UsageDialRules.keepsOpen(pointer: NSEvent.mouseLocation,
                                                dial: spots.dialFrame,
                                                details: spots.detailsFrame) ? 0 : away + 1
            }
            shown = false
        }
    }

    private func opened(pinned: Bool) {
        PanelAnalytics.track("usage_dial_opened", [
            "provider": ["claude", "codex", "grok"].contains(dial.provider) ? dial.provider : "other",
            "pinned": pinned,
            "worst": UsageDialRules.worst(dial).rawValue,
            "where": place.rawValue,
        ])
    }

    private var spoken: String {
        let parts = (dial.rings + dial.minor).map { bar in
            "\(UsageDialRules.longName(bar)) \(UsageChipText.figure(percent: bar.percent, stale: bar.stale))"
        }
        return "\(dial.name) usage: " + parts.joined(separator: ", ")
    }
}

/// Where a dial and its open details are on the screen, read when asked.
@MainActor
final class UsageDialSpots {
    weak var dial: NSView?
    /// Set by the details themselves, so hovered and pinned ones both count.
    weak var details: NSView? {
        didSet { if details != nil { Self.opened.add(self) } }
    }
    /// Every dial whose details have been drawn.
    private static let opened = NSHashTable<UsageDialSpots>.weakObjects()

    var dialFrame: CGRect? {
        guard let dial, let window = dial.window else { return nil }
        return window.convertToScreen(dial.convert(dial.bounds, to: nil))
    }

    /// The whole pop-up, its arrow included, so there is no gap to cross.
    var detailsFrame: CGRect? {
        guard let window = details?.window, window.isVisible else { return nil }
        return window.frame
    }

    /// Whether any open details, pinned ones included, lie under the pointer.
    static func covered(_ pointer: CGPoint) -> Bool {
        opened.allObjects.contains { $0.detailsFrame?.contains(pointer) ?? false }
    }
}

/// An empty view behind another, handed over so its place can be read. It
/// never takes a click: the press belongs to the dial in front of it.
private struct UsageDialSpot: NSViewRepresentable {
    private final class Place: NSView {
        override func hitTest(_ point: NSPoint) -> NSView? { nil }
    }

    let found: (NSView) -> Void

    func makeNSView(context: Context) -> NSView {
        let view = Place()
        found(view)
        return view
    }

    func updateNSView(_ view: NSView, context: Context) { found(view) }
}

/// One account's dial, with its details on hover and pinned on click.
struct UsageDialView: View {
    let dial: UsageDialRules.Dial
    var email = ""
    let place: UsageDialRules.Place

    static let width: CGFloat = 72
    static let ring: CGFloat = 42
    /// The line under the name. Proportional: "resets 22 Dec" is 81pt in the
    /// monospaced face and would be cut off on the 64pt of text the tile has.
    static let subline = Theme.Text.micro.prose()
    /// How far the line may shrink before it is cut.
    static let sublineScale: CGFloat = 0.85

    var body: some View {
        UsageDialButton(dial: dial, email: email, place: place) { lit, pinned in
            VStack(spacing: 3) {
                UsageDialRings(dial: dial)
                    .frame(width: Self.ring, height: Self.ring)
                HStack(spacing: 4) {
                    ProviderMark(provider: dial.provider, size: 9)
                    Text(dial.name)
                        .font(Theme.Text.meta.prose(.medium))
                        .foregroundStyle(Theme.phosphorBright)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                Text(UsageDialRules.subline(dial))
                    .font(Self.subline)
                    .foregroundStyle(Theme.dim)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .minimumScaleFactor(Self.sublineScale)
            }
            .padding(.vertical, 6)
            .padding(.horizontal, 4)
            .frame(width: Self.width)
            .background(
                RoundedRectangle(cornerRadius: 8)
                    .fill(lit ? Theme.raised : Color.clear))
            .overlay(
                RoundedRectangle(cornerRadius: 8)
                    .stroke(pinned ? Theme.hair : Color.clear, lineWidth: 1))
            .contentShape(Rectangle())
        }
    }
}

/// The two rings, the time ticks and the centre figure.
struct UsageDialRings: View {
    let dial: UsageDialRules.Dial

    static let outerWidth: CGFloat = 4
    static let innerWidth: CGFloat = 3
    /// The gap between the two rings.
    static let gap: CGFloat = 2

    /// The clear width inside both rings.
    static func interior(_ side: CGFloat) -> CGFloat {
        side - 2 * (outerWidth + gap + innerWidth)
    }

    static func tint(_ percent: Double?) -> Color {
        switch UsageDialRules.tier(percent) {
        case .critical: return Theme.danger
        case .tight: return Theme.attention
        case .calm: return Theme.phosphor
        case .unknown: return Theme.faint
        }
    }

    var body: some View {
        GeometryReader { geo in
            let side = min(geo.size.width, geo.size.height)
            let outerInset = Self.outerWidth / 2
            let innerInset = Self.outerWidth + Self.gap + Self.innerWidth / 2
            ZStack {
                if let outer = dial.outer {
                    ring(outer, width: Self.outerWidth, inset: outerInset,
                         thick: dial.inner == nil, side: side)
                }
                if let inner = dial.inner {
                    ring(inner, width: Self.innerWidth, inset: innerInset,
                         thick: false, side: side)
                }
                centre(side: side)
            }
            .frame(width: side, height: side)
        }
    }

    @ViewBuilder
    private func ring(_ bar: UsageBar, width: CGFloat, inset: CGFloat,
                      thick: Bool, side: CGFloat) -> some View {
        let w = thick ? width + 1 : width
        let live = UsageDialRules.live(bar)
        ZStack {
            Circle()
                .inset(by: inset)
                .stroke(Theme.hair.opacity(0.45),
                        style: StrokeStyle(lineWidth: w,
                                           dash: live == nil ? [2, 3] : []))
            if let live, live > 0 {
                Circle()
                    .inset(by: inset)
                    .trim(from: 0, to: max(0.015, live / 100))
                    .stroke(Self.tint(live),
                            style: StrokeStyle(lineWidth: w, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            if let elapsed = UsageDialRules.elapsed(bar) {
                // The clock's position in the window: a short white tick
                // across the ring, from 12 o'clock clockwise.
                Rectangle()
                    .fill(Theme.phosphorBright)
                    .frame(width: 1.5, height: w + 3)
                    .offset(y: -(side / 2 - inset))
                    .rotationEffect(.degrees(elapsed * 360))
            }
        }
    }

    private func centre(side: CGFloat) -> some View {
        let bar = UsageDialRules.centre(dial)
        let live = bar.flatMap(UsageDialRules.live)
        return Text(live.map { "\(Int($0))%" } ?? "–")
            .font(Theme.mono(11, weight: .semibold).monospacedDigit())
            .foregroundStyle(Self.tint(live))
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(width: Self.interior(side))
    }
}

/// The popover: one row per window — its bar with the time tick, when it
/// resets, the pace, and how old the figure is — then where it came from.
struct UsageDialDetails: View {
    let dial: UsageDialRules.Dial
    var email = ""
    var pinned = false

    private var title: String {
        switch dial.provider {
        case "claude": return "Claude · \(dial.name)"
        case "grok": return "Grok Build"
        default: return dial.name
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                ProviderMark(provider: dial.provider, size: 10)
                Text(title)
                    .font(Theme.Text.body.prose(.semibold))
                    .foregroundStyle(Theme.phosphorBright)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 12)
                Text(pinned ? "pinned" : "click to pin")
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize()
            }
            if !email.isEmpty {
                Text(email)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ForEach(dial.rings) { bar in
                row(bar, minor: false)
            }
            if !dial.minor.isEmpty {
                Divider()
                ForEach(dial.minor) { bar in
                    row(bar, minor: true)
                }
            }
            if dial.provider == "grok", dial.inner == nil {
                Text("Grok has no 5-hour window.")
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
        .padding(14)
        .frame(width: 300)
        .background(Theme.raised)
    }

    @ViewBuilder
    private func row(_ bar: UsageBar, minor: Bool) -> some View {
        let live = UsageDialRules.live(bar)
        let tint = UsageDialRings.tint(live)
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(UsageDialRules.longName(bar))
                    .font((minor ? Theme.Text.micro : Theme.Text.meta).prose(.regular))
                    .foregroundStyle(Theme.dim)
                Spacer()
                Text(UsageChipText.figure(percent: bar.percent, stale: bar.stale))
                    .font((minor ? Theme.Text.micro : Theme.Text.meta).mono(.semibold))
                    .foregroundStyle(tint)
            }
            if !minor {
                GeometryReader { geo in
                    ZStack(alignment: .leading) {
                        Capsule().fill(Theme.hair.opacity(0.45))
                        if let live {
                            Capsule().fill(tint)
                                .frame(width: max(3, geo.size.width * live / 100))
                        }
                        if let elapsed = UsageDialRules.elapsed(bar) {
                            Rectangle().fill(Theme.phosphorBright)
                                .frame(width: 1.5, height: 11)
                                .offset(x: geo.size.width * elapsed - 0.75)
                        }
                    }
                }
                .frame(height: 5)
            }
            let pace = UsageDialRules.pace(bar)
            let reset = Text(resetWords(bar)).foregroundStyle(Theme.subtle)
            let spent = Text(UsageDialRules.paceWords(pace)).foregroundStyle(paceTint(pace))
            // Side by side where both fit whole, else a line each.
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 0) {
                    reset
                    Spacer(minLength: 8)
                    spent
                }
                .lineLimit(1)
                VStack(alignment: .leading, spacing: 2) {
                    reset
                    spent
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            .font(Theme.Text.micro.prose())
            if let note = UsageChipText.ageNote(asOf: bar.asOf, source: bar.source) {
                Text(note + sourceSuffix(bar))
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
                    .fixedSize(horizontal: false, vertical: true)
            } else if !minor, !UsageDialRules.sourceWords(bar.source).isEmpty {
                Text("from " + UsageDialRules.sourceWords(bar.source))
                    .font(Theme.Text.micro.prose())
                    .foregroundStyle(Theme.subtle)
            }
        }
    }

    private func sourceSuffix(_ bar: UsageBar) -> String {
        let words = UsageDialRules.sourceWords(bar.source)
        return words.isEmpty ? "" : " · from \(words)"
    }

    private func resetWords(_ bar: UsageBar) -> String {
        if bar.stale { return "already reset — the figure held is wrong" }
        guard let at = bar.resetsAt else { return "no reset time" }
        let when = UsageResetText.label(at: Date(timeIntervalSince1970: at))
        return "\(when) · \(UsageDialRules.countdown(to: at))"
    }

    private func paceTint(_ pace: UsageDialRules.Pace?) -> Color {
        switch pace {
        case .ahead?: return Theme.attention
        case .behind?: return Theme.phosphor
        default: return Theme.subtle
        }
    }
}
