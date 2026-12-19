import SwiftUI

// Liquid Glass for a stand-alone app's chrome (macOS 26 / iOS 26), with the
// opaque Signal look as the fallback on older systems, under Reduce
// Transparency and when the app sets `signalGlassAllowed` to false (a
// "Classic look" switch).
//
// The rule: content stays Signal (opaque, dark) — lists, cards, tiles, text,
// charts. Chrome becomes glass — bars, rails, tab switches, composers, sheets.
// Tint means "press this": accent-tinted glass is the one primary verb on a
// screen; needsYou-tinted glass is only for something that waits on a person.
// Glass never sits on glass: put neighbouring shapes in one `GlassGroup`.
//
// Two lessons from a rollout that failed on screen: glass is never milky
// (a dark smoke layer sits under every surface's content and the default tint
// is deep Signal green) and a capsule label never wraps (lineLimit 1, fixedSize).
//
// Seeded once by Dark Army's agent pack (see design/README.md). Use it unless
// this project defines its own look; a resync never rewrites it.

private struct SignalGlassAllowedKey: EnvironmentKey {
    static let defaultValue = true
}

extension EnvironmentValues {
    /// False turns glass off under this view. Set it from a Classic look switch.
    var signalGlassAllowed: Bool {
        get { self[SignalGlassAllowedKey.self] }
        set { self[SignalGlassAllowedKey.self] = newValue }
    }
}

/// The tints glass may carry. `.none` is plain glass.
enum GlassTint: Equatable {
    case none
    /// The one verb to press.
    case accent
    /// Something waits on a person, and nothing else.
    case needsYou
    /// A darker well under content laid on the glass.
    case well

    /// The default tint: deep Signal green at 55%.
    static let signalGreen = Color(red: 10 / 255, green: 46 / 255, blue: 28 / 255).opacity(0.55)
    /// The dark smoke laid under the content of every glass surface.
    static let smoke = Theme.canvas.opacity(0.55)

    var color: Color? {
        switch self {
        // Never untinted: plain glass over a bright wallpaper reads milky
        // grey-green, not Signal. The default is a deep Signal green.
        case .none: return GlassTint.signalGreen
        case .accent: return Theme.accent.opacity(Double(SignalTokens.Glass.tintAccent) / 100)
        case .needsYou: return Theme.needsYou.opacity(Double(SignalTokens.Glass.tintNeedsYou) / 100)
        case .well: return Color.black.opacity(Double(SignalTokens.Glass.tintWell) / 100)
        }
    }
}

enum Glass {
    static let cardRadius = SignalTokens.Glass.cardRadius
    static let panelRadius = SignalTokens.Glass.panelRadius
    static let barRadius = SignalTokens.Glass.barRadius

    /// True when this build runs on a system that draws Liquid Glass.
    static var systemHasGlass: Bool {
        if #available(macOS 26, iOS 26, *) { return true }
        return false
    }

    /// Glass is drawn when the system has it, the app allows it and Reduce
    /// Transparency is off.
    static func isOn(allowed: Bool, reduceTransparency: Bool) -> Bool {
        systemHasGlass && allowed && !reduceTransparency
    }
}

/// Reads the environment and answers whether glass is on here.
struct GlassReader<Content: View>: View {
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @ViewBuilder let content: (Bool) -> Content

    var body: some View {
        content(Glass.isOn(allowed: allowed, reduceTransparency: reduceTransparency))
    }
}

private struct SignalGlassModifier<S: InsettableShape>: ViewModifier {
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let shape: S
    let tint: GlassTint
    let interactive: Bool
    let fallback: Color
    let fallbackStroke: Color?

    func body(content: Content) -> some View {
        if Glass.isOn(allowed: allowed, reduceTransparency: reduceTransparency) {
            glassed(content)
        } else {
            content
                .background(shape.fill(fallback))
                .overlay(fallbackStroke.map { shape.strokeBorder($0, lineWidth: 1) })
        }
    }

    @ViewBuilder
    private func glassed(_ content: Content) -> some View {
        if #available(macOS 26, iOS 26, *) {
            content
                .background(shape.fill(GlassTint.smoke))
                .glassEffect(glass, in: shape)
        } else {
            content.background(shape.fill(fallback))
        }
    }

    @available(macOS 26, iOS 26, *)
    private var glass: SwiftUI.Glass {
        var g = SwiftUI.Glass.regular
        if let color = tint.color { g = g.tint(color) }
        if interactive { g = g.interactive() }
        return g
    }
}

extension View {
    /// Draws this chrome on Liquid Glass in `shape`, or on `fallback` (with an
    /// optional hairline) where glass is off. Never call it on content, and
    /// never inside another glass.
    func signalGlass<S: InsettableShape>(
        in shape: S,
        tint: GlassTint = .none,
        interactive: Bool = false,
        fallback: Color = Theme.surface,
        fallbackStroke: Color? = nil
    ) -> some View {
        modifier(SignalGlassModifier(shape: shape, tint: tint, interactive: interactive,
                                     fallback: fallback, fallbackStroke: fallbackStroke))
    }

    /// A glass pane: a rail, a sidebar or an inspector.
    func glassPane(fallback: Color = Theme.surface) -> some View {
        signalGlass(in: RoundedRectangle(cornerRadius: Glass.panelRadius, style: .continuous),
                    fallback: fallback)
    }

    /// A floating glass bar: a composer, an action bar, a toolbar group.
    func glassBar(tint: GlassTint = .none, fallback: Color = Theme.surface,
                  fallbackStroke: Color? = Theme.line) -> some View {
        signalGlass(in: RoundedRectangle(cornerRadius: Glass.barRadius, style: .continuous),
                    tint: tint, fallback: fallback, fallbackStroke: fallbackStroke)
    }

    /// A glass capsule: a chip, a filter, a tally, a view switch.
    func glassCapsule(tint: GlassTint = .none, interactive: Bool = true,
                      fallback: Color = Theme.raised,
                      fallbackStroke: Color? = Theme.line) -> some View {
        signalGlass(in: Capsule(style: .continuous), tint: tint, interactive: interactive,
                    fallback: fallback, fallbackStroke: fallbackStroke)
    }
}

/// Groups neighbouring glass shapes so they blend together and glass is never
/// drawn over glass. A plain stack where glass is off.
struct GlassGroup<Content: View>: View {
    var spacing: CGFloat = 8
    @ViewBuilder let content: () -> Content

    var body: some View {
        GlassReader { on in
            if on, #available(macOS 26, iOS 26, *) {
                GlassEffectContainer(spacing: spacing) { content() }
            } else {
                content()
            }
        }
    }
}

/// A button drawn as a glass capsule. `prominent` tints it with the accent:
/// only the one primary verb on a screen may be prominent. Where glass is off
/// it draws the outline Signal button.
struct GlassCapsuleButtonStyle: ButtonStyle {
    var prominent = false
    var tint: GlassTint? = nil
    var font: Font = Theme.Text.body.prose(.medium)

    func makeBody(configuration: Configuration) -> some View {
        let resolved = tint ?? (prominent ? .accent : .none)
        return configuration.label
            .font(font)
            .foregroundStyle(resolved == .accent ? Theme.accent : Theme.text)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .contentShape(Capsule())
            .glassCapsule(tint: resolved,
                          fallback: resolved == .accent ? Theme.accent.opacity(0.12) : Theme.raised,
                          fallbackStroke: resolved == .accent ? Theme.accent : Theme.line)
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}
