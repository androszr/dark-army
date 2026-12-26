import SwiftUI

// Liquid Glass for the panel's chrome — the one helper every glass surface
// goes through, so "glass or the opaque Signal look" is one decision, not
// hundreds.
//
// The rule (plans/2026-12-19-liquid-glass.md): content stays Signal — board
// tiles, the process table, the terminal, chat bubbles, charts and card
// sections stay dark and opaque; chrome becomes glass — bars, rails, tab
// switches, composers, action bars, sheets and popovers. Tint means "press
// this": accent-tinted glass is the one verb `CardActionWeight` outlines, and
// needsYou-tinted glass is only for Needs you. Glass never sits on glass.
//
// Glass is drawn only when all three hold: the system has it (macOS 26),
// Reduce Transparency is off, and the person has not switched on Classic
// look (`classic_look`, Settings → General). Otherwise every call draws the
// fallback fill it was given — today's opaque look, unchanged.
// The phone's twin is ios/BobPhone/Glass.swift; keep them in step.

/// Whether glass is allowed under this view: false under Classic look.
/// The root view sets it from `settings.classicLook`.
private struct SignalGlassAllowedKey: EnvironmentKey {
    static let defaultValue = true
}

/// True under a glass surface: glass never sits on glass, so a glass call
/// made inside one draws a flat smoked capsule with a hairline instead.
private struct SignalOnGlassKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var signalGlassAllowed: Bool {
        get { self[SignalGlassAllowedKey.self] }
        set { self[SignalGlassAllowedKey.self] = newValue }
    }

    var signalOnGlass: Bool {
        get { self[SignalOnGlassKey.self] }
        set { self[SignalOnGlassKey.self] = newValue }
    }
}

/// The tints glass may carry. `.none` is plain glass.
enum GlassTint: Equatable {
    case none
    /// The one verb to press (`CardActionWeight`'s primary).
    case accent
    /// Needs you, and nothing else.
    case needsYou
    /// A darker well under content laid on the glass.
    case well

    var color: Color? {
        switch self {
        case .none: return Glass.deepGreen
        case .accent: return Glass.accentTint
        case .needsYou: return Glass.needsYouTint
        case .well: return Glass.wellTint
        }
    }
}

enum Glass {
    /// The smoke every glass surface lies on: Signal's canvas at 55%, so glass
    /// over a light menu bar or wallpaper reads as dark smoked glass, never
    /// milky (the Magpie rollout's lesson).
    static let smoke = SignalTokens.canvas.opacity(0.55).inLight(Look.glassSmoke)
    /// Plain glass is not untinted: a deep Signal green at 55%.
    static let deepGreen = Color(red: 10 / 255, green: 46 / 255, blue: 28 / 255).opacity(0.55)
        .inLight(Look.glassFill)
    /// The tints. In light each is the look's soft fill: at its dark strength
    /// the words on it would read under 4.5:1.
    static let accentTint = Theme.accent.opacity(Double(SignalTokens.Glass.tintAccent) / 100)
        .inLight(Look.accentSoft)
    static let needsYouTint = Theme.needsYou.opacity(Double(SignalTokens.Glass.tintNeedsYou) / 100)
        .inLight(Look.needsSoft)
    static let wellTint = Color.black.opacity(Double(SignalTokens.Glass.tintWell) / 100)
        .inLight(Look.glassFill)

    /// Corner radius of a tile or card when glass is on (10 → 14).
    static let cardRadius = SignalTokens.Glass.cardRadius
    /// Corner radius of a glass pane: a rail, a sidebar, a sheet.
    static let panelRadius = SignalTokens.Glass.panelRadius
    /// Corner radius of a floating glass bar: a composer, an action bar.
    static let barRadius = SignalTokens.Glass.barRadius

    /// True when this build runs on a system that draws Liquid Glass.
    static var systemHasGlass: Bool {
        if #available(macOS 26, *) { return true }
        return false
    }

    /// The one decision: glass is drawn when the system has it, Reduce
    /// Transparency is off and Classic look is off.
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
    @Environment(\.signalOnGlass) private var onGlass
    let shape: S
    let tint: GlassTint
    let interactive: Bool
    let fallback: Color
    let fallbackStroke: Color?

    func body(content: Content) -> some View {
        if Glass.isOn(allowed: allowed, reduceTransparency: reduceTransparency) {
            if onGlass {
                // Inside another glass surface: the same shape, flat on smoke.
                content
                    .background(shape.fill(Glass.smoke))
                    .background(tint.color.map { shape.fill($0) })
                    .overlay(shape.strokeBorder(flatStroke, lineWidth: 1))
            } else {
                glassed(content.environment(\.signalOnGlass, true))
            }
        } else {
            content
                .background(shape.fill(fallback))
                .overlay(fallbackStroke.map { shape.strokeBorder($0, lineWidth: 1) })
        }
    }

    private var flatStroke: Color {
        switch tint {
        case .accent: return Theme.accent
        case .needsYou: return Theme.needsYou
        default: return Theme.line
        }
    }

    @ViewBuilder
    private func glassed<C: View>(_ content: C) -> some View {
        if #available(macOS 26, *) {
            content
                .background(shape.fill(Glass.smoke))
                .glassEffect(glass, in: shape)
        } else {
            content.background(shape.fill(fallback))
        }
    }

    @available(macOS 26, *)
    private var glass: SwiftUI.Glass {
        var g = SwiftUI.Glass.regular
        if let color = tint.color { g = g.tint(color) }
        if interactive { g = g.interactive() }
        return g
    }
}

extension View {
    /// Draws this chrome on Liquid Glass in `shape`, or on `fallback` (with
    /// an optional hairline) where glass is off. Never call it on content —
    /// tiles, rows, bubbles, the terminal — and never inside another glass.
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

extension View {
    /// Glass where glass is on, and nothing at all where it is off: for a
    /// cluster whose opaque look is no fill of its own (the bar's icons, the
    /// tally), so Classic look and older macOS draw exactly what they drew.
    func glassOnly<S: InsettableShape>(in shape: S, tint: GlassTint = .none,
                                       interactive: Bool = false) -> some View {
        signalGlass(in: shape, tint: tint, interactive: interactive,
                    fallback: .clear, fallbackStroke: nil)
    }
}

extension View {
    /// An opaque ground that gives way to glass: `color` behind the content
    /// where glass is off, nothing where glass is on (the glass shows).
    func backgroundUnlessGlass(_ color: Color) -> some View {
        modifier(BackgroundUnlessGlassModifier(color: color))
    }
}

private struct BackgroundUnlessGlassModifier: ViewModifier {
    let color: Color

    func body(content: Content) -> some View {
        GlassReader { on in
            if on { content } else { content.background(color) }
        }
    }
}

/// A cluster of controls on one glass capsule where glass is on; the bare
/// content (no padding, no fill) where it is off.
struct GlassCluster<Content: View>: View {
    var tint: GlassTint = .none
    var horizontal: CGFloat = 6
    var vertical: CGFloat = 2
    @ViewBuilder let content: () -> Content

    var body: some View {
        GlassReader { on in
            if on {
                content()
                    .padding(.horizontal, horizontal)
                    .padding(.vertical, vertical)
                    .glassOnly(in: Capsule(style: .continuous), tint: tint)
            } else {
                content()
            }
        }
    }
}

extension View {
    /// An inset glass pane for a rail or a sidebar: where glass is on, the
    /// content is clipped to the pane's radius, laid on glass and inset from
    /// the window's edge; where it is off the content keeps `fallback`
    /// behind it, exactly as before, and no inset.
    func glassInsetPane(fallback: Color? = nil, inset: CGFloat = 6,
                        width: CGFloat? = nil) -> some View {
        modifier(GlassInsetPaneModifier(fallback: fallback, inset: inset, width: width))
    }
}

private struct GlassInsetPaneModifier: ViewModifier {
    let fallback: Color?
    let inset: CGFloat
    /// The pane's total width: the inset sits inside it, so a rail keeps the
    /// width the layout was built for (glass on or off).
    let width: CGFloat?

    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content
                    .frame(width: width.map { $0 - 2 * inset })
                    .clipShape(RoundedRectangle(cornerRadius: Glass.panelRadius, style: .continuous))
                    .glassOnly(in: RoundedRectangle(cornerRadius: Glass.panelRadius, style: .continuous))
                    .padding(inset)
            } else if let fallback {
                content.frame(width: width).background(fallback)
            } else {
                content.frame(width: width)
            }
        }
    }
}

/// Groups neighbouring glass shapes so they blend and morph together, and
/// so glass is never drawn over glass. A plain stack where glass is off.
struct GlassGroup<Content: View>: View {
    var spacing: CGFloat = 8
    @ViewBuilder let content: () -> Content

    var body: some View {
        GlassReader { on in
            if on, #available(macOS 26, *) {
                GlassEffectContainer(spacing: spacing) { content() }
            } else {
                content()
            }
        }
    }
}

/// A button drawn as a glass capsule. `prominent` tints it with the accent:
/// only the one verb `CardActionWeight` outlines may be prominent. On older
/// systems or under Classic look it draws the outline Signal button.
struct GlassCapsuleButtonStyle: ButtonStyle {
    var prominent = false
    var tint: GlassTint? = nil
    var font: Font = Theme.Text.body.prose(.medium)

    func makeBody(configuration: Configuration) -> some View {
        let resolved = tint ?? (prominent ? .accent : .none)
        return configuration.label
            .font(font)
            // A label never wraps inside a capsule; on dark glass the accent
            // verb reads as accent text, never dark text on a pale tint.
            .lineLimit(1)
            .fixedSize()
            .foregroundStyle(resolved == .accent ? Theme.accent : Theme.text)
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .contentShape(Capsule())
            .glassCapsule(tint: resolved,
                          fallback: resolved == .accent ? Theme.accent.opacity(0.12) : Theme.raised,
                          fallbackStroke: resolved == .accent ? Theme.accent : Theme.line)
            .opacity(configuration.isPressed ? 0.75 : 1)
    }
}

/// Sets `signalGlassAllowed` from the person's Classic look switch. Every
/// window's root takes it, so the main panel and each auxiliary window follow
/// the one preference (`classic_look`, off by default).
private struct SignalLookModifier: ViewModifier {
    let client: DaemonClient
    /// Only the one preference is held, so a window does not re-render on
    /// every publish of the client.
    @State private var classic: Bool

    init(client: DaemonClient) {
        self.client = client
        _classic = State(initialValue: client.context.settings.classicLook)
    }

    func body(content: Content) -> some View {
        content
            .environment(\.signalGlassAllowed, !classic)
            .onReceive(client.$context.map(\.settings.classicLook).removeDuplicates()) {
                classic = $0
            }
    }
}

extension View {
    /// `.environment(\.signalGlassAllowed, !classicLook)` read off the client's
    /// context push; apply it at each window's root.
    func signalLook(_ client: DaemonClient) -> some View {
        modifier(SignalLookModifier(client: client))
    }
}

extension View {
    /// Scanlines are content, not chrome: drawn under Classic look and on
    /// older macOS, gone from the window and board chrome where glass is on.
    func scanlinesUnlessGlass() -> some View {
        overlay { GlassReader { on in if !on { ScanlineOverlay() } } }
    }
}

/// A button that is a glass capsule where glass is on and the house outline
/// (`AlarmOutline`) where it is off. `prominent` tints it with the accent:
/// only the one verb `CardActionWeight` outlines may be prominent.
struct GlassOutlineButtonStyle: ButtonStyle {
    var prominent = false
    var outline = AlarmOutline()
    var size: CGFloat = 12

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, prominent: prominent, outline: outline, size: size)
    }

    private struct Chrome: View {
        let configuration: ButtonStyleConfiguration
        let prominent: Bool
        let outline: AlarmOutline
        let size: CGFloat
        @Environment(\.isEnabled) private var isEnabled

        var body: some View {
            GlassReader { on in
                if on {
                    configuration.label
                        .font(Theme.prose(size, weight: .semibold))
                        .lineLimit(1)
                        .fixedSize()
                        .foregroundStyle(prominent ? Theme.accent : Theme.text)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 7)
                        .modifier(CapsuleHit(enabled: isEnabled))
                        .glassCapsule(tint: prominent ? .accent : .none,
                                      fallback: Theme.raised, fallbackStroke: Theme.line)
                        .opacity(isEnabled ? (configuration.isPressed ? 0.75 : 1) : 0.5)
                } else {
                    outline.makeBody(configuration: configuration)
                }
            }
        }
    }
}

extension View {
    /// A surface that is glass in `radius` where glass is on, and where it is
    /// off exactly what it was: `classicFill` and an optional hairline in
    /// `classicRadius`. For chrome whose opaque look has its own radius.
    func glassSurface(radius: CGFloat = Glass.panelRadius, classicRadius: CGFloat = 0,
                      tint: GlassTint = .none, classicFill: Color = .clear,
                      classicStroke: Color? = nil) -> some View {
        modifier(GlassSurfaceModifier(radius: radius, classicRadius: classicRadius, tint: tint,
                                      classicFill: classicFill, classicStroke: classicStroke))
    }
}

private struct GlassSurfaceModifier: ViewModifier {
    let radius: CGFloat
    let classicRadius: CGFloat
    let tint: GlassTint
    let classicFill: Color
    let classicStroke: Color?

    func body(content: Content) -> some View {
        GlassReader { on in
            if on {
                content.glassOnly(in: RoundedRectangle(cornerRadius: radius, style: .continuous),
                                  tint: tint)
            } else {
                content
                    .background(RoundedRectangle(cornerRadius: classicRadius).fill(classicFill))
                    .overlay(classicStroke.map {
                        RoundedRectangle(cornerRadius: classicRadius).stroke($0, lineWidth: 1)
                    })
            }
        }
    }
}

extension View {
    /// Content laid on its own glass plate where glass is on (padded, in
    /// `radius`), untouched where it is off.
    func glassPlate(radius: CGFloat = Glass.cardRadius, padding: CGFloat = 10,
                    tint: GlassTint = .none) -> some View {
        GlassReader { on in
            if on {
                self.padding(padding)
                    .glassOnly(in: RoundedRectangle(cornerRadius: radius, style: .continuous),
                               tint: tint)
            } else {
                self
            }
        }
    }

    /// A floating glass bar at the foot of a window: inset from the edges
    /// where glass is on, untouched where it is off.
    func floatingGlassBar(tint: GlassTint = .none) -> some View {
        GlassReader { on in
            if on {
                self.glassOnly(in: RoundedRectangle(cornerRadius: Glass.barRadius, style: .continuous),
                               tint: tint)
                    .padding(.horizontal, 12)
                    .padding(.bottom, 10)
            } else {
                self
            }
        }
    }
}

extension View {
    /// The ground of a sheet or popover: the opaque `color` where glass is
    /// off, the smoke over the system's glass sheet where it is on.
    func sheetBackground(_ color: Color) -> some View {
        GlassReader { on in
            if on { self.background(Glass.smoke) } else { self.background(color) }
        }
    }
}

/// The capsule is the press target only while enabled, like
/// `AlarmOutline.boxTakesClick`: a held button must not eat the tile's click.
private struct CapsuleHit: ViewModifier {
    let enabled: Bool

    @ViewBuilder
    func body(content: Content) -> some View {
        if enabled { content.contentShape(Capsule()) } else { content }
    }
}

extension View {
    /// A label that never wraps inside glass chrome: one line, its natural
    /// width. Only where glass is on; the opaque look keeps the layout it had.
    func fixedSizeWhenGlass() -> some View {
        GlassReader { on in
            if on { self.lineLimit(1).fixedSize() } else { self }
        }
    }
}
