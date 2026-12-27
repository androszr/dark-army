import SwiftUI
import UIKit

extension UIColor {
    /// This colour in dark, and `look`'s own in light: the old dark palette's
    /// light partner (`docs/design-system.md`, *The phone's new look*). Only
    /// `.light` is light, so an unspecified look stays dark. Dark is resolved
    /// against the traits, because a colour may be dynamic itself.
    func inLight(_ look: LookColor) -> UIColor {
        let dark = self
        let light = look.uiColor
        return UIColor { traits in
            (traits.userInterfaceStyle == .light ? light : dark).resolvedColor(with: traits)
        }
    }
}

extension Color {
    /// This colour in dark, more contrast included; the look's own in light.
    func inLight(_ look: LookColor) -> Color {
        Color(uiColor: UIColor(self).inLight(look))
    }
}

/// Signal's semantic palette, generated from the same source as the Mac.
/// Every colour has a light partner from the new look (`inLight`).
enum Theme {
    static let canvas = SignalTokens.canvas.inLight(Look.canvas)
    static let surface = SignalTokens.surface.inLight(Look.card)
    static let raised = SignalTokens.raised.inLight(Look.raised)
    static let field = SignalTokens.well.inLight(Look.raised)
    static let text = SignalTokens.text.inLight(Look.text)
    /// Second text tier; under Increase Contrast it becomes `text` (B7).
    static let muted = SignalTokens.muted.increasedContrast(SignalTokens.text).inLight(Look.muted)
    /// The third text tier (F2): quieter than `muted`, still 4.5:1 on the
    /// canvas. `faint` maps here; `dim` stays `muted`.
    static let subtle = SignalTokens.subtle.inLight(Look.subtle)
    static let accent = SignalTokens.accent.inLight(Look.accent)
    static let accentInk = SignalTokens.accentInk.inLight(Look.accentInk)
    /// Dividers; under Increase Contrast they take the stronger `control`
    /// edge (B7), so every `hair` and `rule` follows too.
    static let line = SignalTokens.line.increasedContrast(SignalTokens.control).inLight(Look.line)
    static let control = SignalTokens.control.inLight(Look.subtle)
    static let attention = SignalTokens.attention.inLight(Look.warning)
    static let danger = SignalTokens.danger.inLight(Look.danger)
    /// The one alarm colour (F1): a person is waiting. Never a destructive
    /// verb (`danger`) and never a warning (`attention`); raw `Color.red`
    /// is refused by `test_no_raw_system_colours.py`.
    static let needsYou = SignalTokens.needsYou.inLight(Look.needsYou)
    /// Ink drawn on a `needsYou` fill — a badge count, a pill.
    static let onNeedsYou = SignalTokens.onNeedsYou.inLight(Look.needsFillInk)
    static let controlRadius = SignalTokens.Radii.control
    static let cardRadius = SignalTokens.Radii.card

    static let bg = canvas
    static let bar = surface
    static let well = field
    static let phosphor = accent
    static let phosphorBright = text
    static let dim = muted
    static let faint = subtle
    static let hair = line
    static let rule = line
    static let alarm = danger
    static let amber = attention
    static let card = SignalTokens.raised.inLight(Look.card)
    static let corner: CGFloat = 6

    /// A helper monitor's ground: black at 55% in dark; on a light page the
    /// look's dark canvas, so it stays a small dark monitor its neon reads on.
    static let screen = Color.black.opacity(0.55).inLight(
        LookColor(dark: Look.canvas.dark, light: Look.canvas.dark,
                  darkContrast: Look.canvas.darkContrast,
                  lightContrast: Look.canvas.darkContrast))

    /// Words on the page that wear a monitor's `tint`: the tint itself in
    /// dark, the look's ink on a light page.
    static func page(_ tint: Color) -> Color { tint.inLight(Look.text) }

    /// One colour that swaps when the person turns on Settings ›
    /// Accessibility › Display & Text Size › Increase Contrast (UI audit
    /// B7; the Mac reads `colorSchemeContrast == .increased`). A dynamic
    /// `UIColor` resolved against the trait collection, so every view that
    /// draws the token follows the switch live without reading the
    /// environment itself — and the token values stay exactly what
    /// `test_phone_theme_drift.py` compares.
    static func increasedContrast(_ standard: Color, _ increased: Color) -> Color {
        let normal = UIColor(standard)
        let high = UIColor(increased)
        return Color(UIColor { traits in
            traits.accessibilityContrast == .high ? high : normal
        })
    }

    static var uiBg: UIColor {
        // Derived, never typed: the scanner ground follows `tokens.json`.
        UIColor(SignalTokens.canvas)
    }

    /// Nothing is drawn below this base size: the 10pt captions read at 11.
    /// A floor on the base, before Dynamic Type scales it — never a ceiling.
    static let typeFloor: CGFloat = 11

    /// The one font seam, and the one place the phone honours Dynamic Type.
    ///
    /// The point size a call site asks for is what it gets at the system's
    /// default text size; every other setting scales it through the metrics of
    /// the text style whose own default is nearest. **No ceiling** — an
    /// accessibility size is asked for in full, and the layouts below reflow
    /// rather than clip. A `maximumPointSize:` here, or a clamp on any subtree
    /// with SwiftUI's own dynamic-type-size modifier, would be that ceiling by
    /// another name — `test_phone_accessibility.py` greps for both.
    ///
    /// The panel's copy of this file deliberately keeps a fixed size: the Mac
    /// has no Dynamic Type, and `test_phone_theme_drift.py` compares the colour
    /// tokens and `corner`, never this body.
    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        let size = max(size, typeFloor)
        let scaled = UIFontMetrics(forTextStyle: textStyle(for: size))
            .scaledValue(for: size)
        return .system(size: scaled, weight: weight, design: .monospaced)
    }

    /// Prose scales without a Dynamic Type ceiling, like machine text.
    /// `as:` names the style whose growth the size follows, where the nearest
    /// one is wrong: a 33pt headline grows like a large title, not like body
    /// text (`LookType`). Nil is the nearest style, as before.
    static func prose(_ size: CGFloat, weight: Font.Weight = .regular,
                      as style: UIFont.TextStyle? = nil) -> Font {
        let size = max(size, typeFloor)
        let scaled = UIFontMetrics(forTextStyle: style ?? textStyle(for: size))
            .scaledValue(for: size)
        return .system(size: scaled, weight: weight, design: .default)
    }

    /// One type role: a size from `tokens.json`, drawn in either face, and
    /// scaled with Dynamic Type because it calls the `prose(_:)` / `mono(_:)`
    /// seam above. Sentences use `prose`; `mono` is for identifiers, counts,
    /// the prompt and the terminal.
    struct Role {
        let size: CGFloat

        func prose(_ weight: Font.Weight = .regular) -> Font {
            Theme.prose(size, weight: weight)
        }

        func mono(_ weight: Font.Weight = .regular) -> Font {
            Theme.mono(size, weight: weight)
        }
    }

    /// The six type roles (F4). The phone's scale — `micro 11, meta 13,
    /// body 15, title 17, heading 22, display 28` — is the Mac's one step
    /// up; `micro` is `typeFloor`.
    enum Text {
        static let micro = Role(size: SignalTokens.Typography.phoneMicro)
        static let meta = Role(size: SignalTokens.Typography.phoneMeta)
        static let body = Role(size: SignalTokens.Typography.phoneBody)
        static let title = Role(size: SignalTokens.Typography.phoneTitle)
        static let heading = Role(size: SignalTokens.Typography.phoneHeading)
        static let display = Role(size: SignalTokens.Typography.phoneDisplay)
    }

    /// Nearest by the style's own default point size at `.large`:
    /// caption2 11, caption1 12, footnote 13, subheadline 15, body 17.
    private static func textStyle(for size: CGFloat) -> UIFont.TextStyle {
        switch size {
        case ..<11.5: return .caption2
        case ..<12.5: return .caption1
        case ..<14.0: return .footnote
        case ..<16.0: return .subheadline
        default: return .body
        }
    }
}

/// A row of cells while they fit, a stack of them once they do not.
///
/// The fork is passed in rather than read here, so the decision stays with the
/// view that owns the layout and there is one rule — `isAccessibilitySize` —
/// rather than a second threshold invented per screen. Never a
/// `GeometryReader` and never a screen measurement: the text size the person
/// chose is the input, not the width it happens to produce.
struct AdaptiveStack<Content: View>: View {
    let stacked: Bool
    var spacing: CGFloat = 8
    var alignment: HorizontalAlignment = .leading
    /// The row's cross-axis alignment while not stacked; `.top` keeps
    /// columns of unequal height flush with each other's first line.
    var rowAlignment: VerticalAlignment = .center
    @ViewBuilder var content: Content

    var body: some View {
        if stacked {
            VStack(alignment: alignment, spacing: spacing) { content }
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            HStack(alignment: rowAlignment, spacing: spacing) { content }
        }
    }
}

/// A face on a dark square. The panel's `PixelMark`, over `UIImage`.
///
/// **Static**, and there was never a clock here: one still portrait out of
/// `Cast.portrait`, smoothly scaled and clipped to the tile, with the state
/// rule along the bottom edge — solid while working, dashed while asleep, red
/// while it needs someone. A character with no portrait yet shows its
/// initial in `Theme.faint`, never a hashed stranger.
struct PixelMark: View {
    var character: String
    var state: Cast.State
    var size: CGFloat = 20

    /// How far below full brightness a portrait sits: the signal text has to
    /// stay the brightest thing on the row. The panel's `AvatarView` figure.
    static let portraitDim: Double = 0.88

    /// Sheet lead only. Rows, crew and area tiles keep the default `size`.
    static let sheetSize: CGFloat = 160

    var body: some View {
        ZStack(alignment: .bottom) {
            Rectangle()
                .fill(Theme.bg)
            if let image = Cast.portrait(character) {
                Image(uiImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .frame(width: size - 2, height: size - 2)
                    .clipShape(Rectangle())
                    .opacity(Self.portraitDim)
                    .padding(.bottom, 1)
            } else {
                // Not chosen yet: the character's own initial.
                Text(Cast.initial(of: character))
                    .font(Theme.mono(size * 0.5, weight: .medium))
                    .foregroundStyle(Theme.faint)
                    .frame(width: size, height: size)
            }
            Rectangle()
                .strokeBorder(Theme.hair, lineWidth: 1)
            StateRule(state: state, width: size * 0.6)
                .padding(.bottom, 2)
        }
        .frame(width: size, height: size)
        // The portrait is lit for a dark ground and stays on one: the state
        // rule over it keeps its bright inks on a light phone.
        .environment(\.colorScheme, .dark)
        .accessibilityHidden(true)
    }
}

/// Dark Army's mark: the mask, with a clear ground.
///
/// Not a cast face and never a pose. The prompt subtitle and the 2pt rule
/// under the bar already carry who is waiting. One PNG, byte-identical on
/// the phone and the panel. The home-screen tile is this mask painted in
/// Dark Army green by `tools/app_icon_bake.py`, not this file itself.
///
/// Full colour, so it is never tinted. The ground is clear: only the mask
/// shows on the bar. Continuous tone, so it scales smoothly.
struct BrandMark: View {
    var size: CGFloat = 20

    var body: some View {
        if let image = Self.image {
            Image(uiImage: image)
                .interpolation(.high)
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .accessibilityHidden(true)
        }
    }

    /// Loaded once, through `Bundle.main` — `Bundle.module` compiles in an
    /// Xcode app target and then finds nothing at runtime, the same trap
    /// `Cast.castDirectory` exists to avoid.
    private static let image: UIImage? = {
        guard let url = Bundle.main.url(forResource: "brand", withExtension: nil)?
                .appendingPathComponent("fsociety-mark.png")
        else { return nil }
        return UIImage(contentsOfFile: url.path)
    }()
}

/// `root@darkarmy:<path>$ [command]`. No block cursor — a blink is a clock.
struct PromptLine: View {
    var path: String
    var command: String = ""
    var commandColor: Color? = nil
    var size: CGFloat = 12

    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        Group {
            if dynamicTypeSize.isAccessibilitySize {
                // One wrapping run rather than four cells fighting over a
                // phone's width: at these sizes the path alone can be wider
                // than the screen, and a one-line cap would end it in dots.
                joined
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack(spacing: 0) {
                    Text("root@darkarmy:")
                        .foregroundStyle(Theme.phosphor)
                    Text(path)
                        .foregroundStyle(Theme.phosphorBright)
                    Text("$")
                        .foregroundStyle(Theme.phosphor)
                    if !command.isEmpty {
                        Text(" \(command)")
                            .foregroundStyle(commandColor ?? Theme.phosphor)
                    }
                }
                // One-line chrome over a shipped vocabulary — every call
                // site passes a literal — and `spoken` carries it whole.
                .lineLimit(1)
            }
        }
        .font(Theme.mono(size))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken)
    }

    /// The same four runs, concatenated so they wrap as one paragraph. Each
    /// keeps its own ink; `Text + Text` is the only join that does.
    private var joined: Text {
        var line = Text("root@darkarmy:").foregroundStyle(Theme.phosphor)
            + Text(path).foregroundStyle(Theme.phosphorBright)
            + Text("$").foregroundStyle(Theme.phosphor)
        if !command.isEmpty {
            line = line
                + Text(" \(command)").foregroundStyle(commandColor ?? Theme.phosphor)
        }
        return line
    }

    private var spoken: String {
        command.isEmpty ? "root@darkarmy:\(path)$" : "root@darkarmy:\(path)$ \(command)"
    }
}

/// Dust on a tube. Static 1pt black lines every 3pt, never a clock.
/// Hit-testing is off: a scanline that eats a tap is a row that cannot open.
struct ScanlineOverlay: View {
    var body: some View {
        EmptyView()
    }
}

/// The one button chrome at touch measure, in four variants (F5). The
/// panel's `AlarmOutline` with bigger padding: `hPad`/`vPad` are chrome
/// sizing and may differ from the Mac's — only the colour tokens above are
/// pinned by the drift test.
///
/// - `.primary` — filled accent, `accentInk` words.
/// - `.secondary` — the accent outline, the default.
/// - `.quiet` — words only; a `raised` fill while held.
/// - `.danger` — the outline in `danger`.
///
/// Every variant is at least `SignalTokens.Size.phoneControl` (48) tall
/// **inside** the chrome, so the drawn box and the touch target grow
/// together. The older `color:` / `filled:` spelling still works.
struct AlarmOutline: ButtonStyle {
    enum Variant {
        case primary, secondary, quiet, danger
    }

    var color: Color = Theme.accent
    var size: CGFloat = 14
    var filled: Bool = false
    var quiet: Bool = false
    /// Set only by the card screen's `weighted()` for `CardActionWeight`'s
    /// primary verb; the one thing glass tints besides the filled Allow.
    var glassPrimary: Bool = false

    init(color: Color = Theme.accent, size: CGFloat = 14, filled: Bool = false) {
        self.color = color
        self.size = size
        self.filled = filled
    }

    init(variant: Variant, size: CGFloat = 14) {
        self.size = size
        switch variant {
        case .primary: self.filled = true
        case .secondary: break
        case .quiet: self.quiet = true
        case .danger: self.color = Theme.danger
        }
    }

    /// This outline, marked as the card's one primary verb.
    func asPrimaryVerb() -> AlarmOutline {
        var copy = self
        copy.glassPrimary = true
        return copy
    }

    static let heldInk: Double = 0.65
    static let heldEdge: Double = 0.45
    static let hPad: CGFloat = 14
    static let vPad: CGFloat = 10
    static let stroke: CGFloat = 1
    /// The chrome's own floor: the box a thumb sees is the box it hits.
    static let minHeight: CGFloat = SignalTokens.Size.phoneControl

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, color: color, size: size,
               filled: filled, quiet: quiet, glassPrimary: glassPrimary)
    }

    /// A `ButtonStyle` is not a `View`, so an `@Environment` read declared on
    /// the style itself never updates — it has to happen inside a real `View`.
    private struct Chrome: View {
        let configuration: Configuration
        let color: Color
        let size: CGFloat
        let filled: Bool
        let quiet: Bool
        let glassPrimary: Bool
        @Environment(\.isEnabled) private var isEnabled
        @Environment(\.dynamicTypeSize) private var dynamicTypeSize
        @Environment(\.signalVerbOnGlassBar) private var onGlassBar
        @Environment(\.signalVerbOnPlate) private var onPlate

        /// The one verb the card outlines (or the filled Allow) is tinted;
        /// every other verb on the glass bar is plain glass.
        private var prominent: Bool { filled || glassPrimary }
        private var destructive: Bool { color == Theme.danger }

        private var ink: Color { filled ? Theme.accentInk : color }

        private var fill: Color {
            if quiet { return configuration.isPressed ? Theme.raised : Color.clear }
            return filled
                ? (isEnabled ? color : color.opacity(AlarmOutline.heldEdge))
                : color.opacity(0.12)
        }

        private var edge: Color {
            if quiet { return Color.clear }
            return isEnabled ? color : color.opacity(AlarmOutline.heldEdge)
        }

        var body: some View {
            if onGlassBar || onPlate {
                GlassReader { glass in
                    if glass { (onPlate ? AnyView(plateFace) : AnyView(glassFace)) } else { face }
                }
            } else {
                face
            }
        }

        /// Liquid Glass: text on the dark glass is `accent` or `text`, never
        /// dark ink on a pale tint.
        private var glassFace: some View {
            configuration.label
                .font(Theme.prose(size, weight: .semibold))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .minimumScaleFactor(0.8)
                .foregroundStyle(prominent ? Theme.accent : (destructive ? Theme.danger : Theme.text))
                .padding(.horizontal, AlarmOutline.hPad)
                .padding(.vertical, AlarmOutline.vPad)
                .frame(maxWidth: .infinity, minHeight: AlarmOutline.minHeight)
                .contentShape(Capsule())
                .glassCapsule(tint: prominent ? .accent : .none,
                              fallback: Theme.raised, fallbackStroke: nil)
                // Deny reads as a real verb: a faint danger hairline.
                .overlay(Capsule().strokeBorder(Theme.danger.opacity(destructive ? 0.45 : 0), lineWidth: 1))
                .opacity(configuration.isPressed ? 0.75 : (isEnabled ? 1 : 0.55))
        }

        /// On a glass plate: the verb is not glass itself (no glass on glass),
        /// an accent hairline for the primary, a plain one for the rest.
        private var plateFace: some View {
            configuration.label
                .font(Theme.prose(size, weight: .semibold))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .foregroundStyle(prominent ? Theme.accent : (destructive ? Theme.danger : Theme.text))
                .padding(.horizontal, AlarmOutline.hPad)
                .padding(.vertical, AlarmOutline.vPad)
                .frame(maxWidth: .infinity, minHeight: AlarmOutline.minHeight)
                .background(Capsule().fill(prominent ? Theme.accent.opacity(0.14) : Color.clear))
                .overlay(Capsule().strokeBorder(prominent ? Theme.accent : (destructive ? Theme.danger.opacity(0.45) : Theme.line), lineWidth: 1))
                .contentShape(Capsule())
                .opacity(configuration.isPressed ? 0.75 : (isEnabled ? 1 : 0.55))
        }

        private var face: some View {
            configuration.label
                .font(Theme.prose(size, weight: .semibold))
                // Letter-spacing at an accessibility size is width spent on
                // air: the label is already as wide as the screen allows.
                .tracking(0)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                // A held button reads as held: its words fade, and a filled
                // one's fill fades with its edge (review, 25 Sep 2026).
                .foregroundStyle(isEnabled ? ink : ink.opacity(AlarmOutline.heldInk))
                .padding(.horizontal, AlarmOutline.hPad)
                .padding(.vertical, AlarmOutline.vPad)
                .frame(minHeight: AlarmOutline.minHeight)
                .background(fill)
                .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius))
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.controlRadius).strokeBorder(
                        edge, lineWidth: AlarmOutline.stroke)
                )
                .opacity(configuration.isPressed && !quiet ? 0.65 : 1)
                .contentShape(Rectangle())
        }
    }
}

/// The one well every typed field on the phone sits in.
///
/// Three surfaces ask a person to type — the composer, the reply box under a
/// waiting agent, and pairing — and before this they were three different
/// looks: two bare `TextField`s with no chrome at all beside pickers that
/// carry a `Theme.hair` frame, and one private hairline modifier in
/// `Pairing.swift`. One modifier, used by all three, is what stops them
/// drifting again.
///
/// **No colour of its own.** The fill is `Theme.well`, the resting edge
/// `Theme.control` (an interactive edge at rest, UI audit F3), the focused
/// edge `Theme.phosphor` — all existing tokens, so
/// the palette stays exactly what `test_phone_theme_drift.py` compares. The
/// affordance is the *stroke*; the fill is depth, and a lighter fill would be
/// a palette change owed to both surfaces or neither.
///
/// `hPad` / `vPad` / `vPadTall` are chrome sizing like `AlarmOutline`'s and
/// may differ from the Mac's.
struct FieldWell: ViewModifier {
    var focused: Bool
    var multiline: Bool = false
    /// Glass only where asked: a search field on a list. Inside a glass bar
    /// or a system glass sheet the well stays the opaque Signal well.
    var glass: Bool = false
    /// The new look's filled card, which also reads in light
    /// (`PhoneLook.generated.swift`): the pages before the app.
    var look: Bool = false
    /// Called for a tap that lands on the padding ring rather than on the
    /// text itself. The gesture sits on the *padded* view, so the field keeps
    /// its own cursor placement — never wrap this in a `Button`, which would
    /// swallow text selection outright.
    var onTap: (() -> Void)? = nil

    static let hPad: CGFloat = 10
    static let vPad: CGFloat = 8
    static let vPadTall: CGFloat = 10
    static let stroke: CGFloat = 1

    func body(content: Content) -> some View {
        GlassReader { glassOn in
            let glass = glassOn && self.glass
            let padded = content
                .frame(maxWidth: .infinity, alignment: .leading)
                .hidesKeyboard(when: focused)
                .padding(.horizontal, FieldWell.hPad)
                .padding(.vertical, multiline ? FieldWell.vPadTall : FieldWell.vPad)
            if look {
                let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                padded
                    .padding(.horizontal, FieldWell.hPad)
                    .background(shape.fill(Look.card))
                    .lookContrastEdge(shape)
                    .overlay(focusEdge(shape))
                    .contentShape(Rectangle())
                    .onTapGesture { onTap?() }
            } else if glass {
                // Liquid Glass: a one-line field is a capsule, a multi-line
                // one a rounded bar; the focused edge keeps its phosphor.
                if multiline {
                    padded
                        .glassBar(fallback: Theme.well, fallbackStroke: nil)
                        .overlay(focusEdge(RoundedRectangle(cornerRadius: Glass.barRadius, style: .continuous)))
                        .contentShape(Rectangle())
                        .onTapGesture { onTap?() }
                } else {
                    padded
                        .glassCapsule(interactive: false, fallback: Theme.well, fallbackStroke: nil)
                        .overlay(focusEdge(Capsule(style: .continuous)))
                        .contentShape(Rectangle())
                        .onTapGesture { onTap?() }
                }
            } else {
                padded
                    .background(Theme.well)
                    .overlay(
                        RoundedRectangle(cornerRadius: Theme.controlRadius).strokeBorder(
                            focused ? Theme.phosphor : Theme.control,
                            lineWidth: FieldWell.stroke)
                    )
                    .contentShape(Rectangle())
                    .onTapGesture { onTap?() }
            }
        }
    }

    @ViewBuilder
    private func focusEdge<S: InsettableShape>(_ shape: S) -> some View {
        if focused { shape.strokeBorder(Theme.phosphor, lineWidth: FieldWell.stroke) }
    }
}

extension View {
    func fieldWell(focused: Bool, multiline: Bool = false, glass: Bool = false,
                   look: Bool = false, onTap: (() -> Void)? = nil) -> some View {
        modifier(FieldWell(focused: focused, multiline: multiline, glass: glass, look: look,
                           onTap: onTap))
    }
}

/// The way down for every keyboard on the phone. A field that has the
/// keyboard shows this at its top trailing corner, inside its own frame, so
/// the button under a field — the one thing a raised keyboard can hide — is
/// never the only exit. The number pad has no return key and a prose field's
/// return key types a new line, so neither can put itself away.
///
/// Not a `.toolbar(placement: .keyboard)` item: that bar is unreliable in
/// detent sheets and repeats once per field that declares it. It resigns
/// whatever holds the keyboard rather than clearing one focus binding, so
/// the fields with no binding of their own work the same way.
struct KeyboardHideButton: View {
    static let glyph: CGFloat = 13
    /// Drawn small beside the text, touched at the platform's 44 points.
    static let reach: CGFloat = 12

    var body: some View {
        DecryptButton(action: KeyboardHideButton.hide) {
            Image(systemName: "keyboard.chevron.compact.down")
                .font(Theme.mono(KeyboardHideButton.glyph))
                .foregroundStyle(Theme.phosphor)
                .frame(width: 28, height: 20)
                .contentShape(Rectangle().inset(by: -KeyboardHideButton.reach))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Hide keyboard")
    }

    /// `endEditing(true)` on every window, not only a nil-targeted
    /// `sendAction(resignFirstResponder)`: the nil target finds its
    /// receiver through `canPerformAction`, and SwiftTerm's `TerminalView`
    /// answers false to every selector but its edit menu's, so the message
    /// walked past the terminal and the terminal's keyboard never went down.
    /// `endEditing` asks the first responder itself to resign.
    static func hide() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder),
                                        to: nil, from: nil, for: nil)
        for scene in UIApplication.shared.connectedScenes {
            guard let windows = (scene as? UIWindowScene)?.windows else { continue }
            for window in windows { window.endEditing(true) }
        }
    }
}

/// A field with its own focus binding: the button shows while it is focused.
struct HidesKeyboard: ViewModifier {
    var focused: Bool

    func body(content: Content) -> some View {
        HStack(alignment: .top, spacing: 6) {
            content
            if focused { KeyboardHideButton() }
        }
    }
}

/// A field with no focus binding of its own (the card screen's boxes): the
/// modifier keeps one, private to it, only to know when to show the button.
struct HidesKeyboardOwnFocus: ViewModifier {
    @FocusState private var focused: Bool

    func body(content: Content) -> some View {
        HStack(alignment: .top, spacing: 6) {
            content.focused($focused)
            if focused { KeyboardHideButton() }
        }
    }
}

extension View {
    func hidesKeyboard(when focused: Bool) -> some View {
        modifier(HidesKeyboard(focused: focused))
    }

    func hidesKeyboard() -> some View {
        modifier(HidesKeyboardOwnFocus())
    }
}

extension Color {
    /// The Mac's spelling of the B7 swap (`Theme.increasedContrast`), so the
    /// token lines read `SignalTokens.x.increasedContrast(…)` on both clients.
    func increasedContrast(_ increased: Color) -> Color {
        Theme.increasedContrast(self, increased)
    }
}


/// True under the card screen's floating action bar and Needs you's verdict
/// pair while they are on glass: `AlarmOutline` then draws a verb as glass —
/// the one primary verb accent-tinted, the rest plain. Anywhere else a verb is
/// content and stays the opaque outline.
private struct SignalVerbOnGlassBarKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var signalVerbOnGlassBar: Bool {
        get { self[SignalVerbOnGlassBarKey.self] }
        set { self[SignalVerbOnGlassBarKey.self] = newValue }
    }
}


/// True on the card screen's glass plate: verbs on it draw as hairline
/// capsules, never glass, because the plate is the one glass.
private struct SignalVerbOnPlateKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var signalVerbOnPlate: Bool {
        get { self[SignalVerbOnPlateKey.self] }
        set { self[SignalVerbOnPlateKey.self] = newValue }
    }
}
