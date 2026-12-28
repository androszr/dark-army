import SwiftUI
import UIKit

// The new look's colours, type and glass (`docs/phone-contract.md`, *The new
// look's shared parts*). The values are `design-system/phone-look.json`,
// generated into `PhoneLook.generated.swift`; the colour types are
// `Shared/LookColor.swift`, shared with the widget. `Glass.swift` stays as it is
// for the screens that have not changed: its smoke is always dark, so it
// cannot draw light. This is its sibling, reading the same two environment
// keys (`signalGlassAllowed`, `signalOnGlass`).

extension LookColor {
    /// The same colour as a `UIColor` that follows the light or dark, and the
    /// contrast, it is drawn in, for a part that takes no `ShapeStyle`.
    var uiColor: UIColor {
        UIColor { traits in
            UIColor(color(traits.userInterfaceStyle == .light ? .light : .dark,
                          moreContrast: traits.accessibilityContrast == .high))
        }
    }

    var adaptive: Color { Color(uiColor: uiColor) }
}

/// The look's colours as plain `Color`s, by the names the chat's parts were
/// drawn with: the Chief Agent's and the leads' screens follow the phone's
/// light or dark. `Theme` keeps the old names, with a light partner each.
enum ChatInk {
    static let bg = Look.canvas.adaptive
    static let text = Look.text.adaptive
    static let dim = Look.muted.adaptive
    static let faint = Look.subtle.adaptive
    static let subtle = Look.subtle.adaptive
    static let accent = Look.accent.adaptive
    static let accentInk = Look.accentInk.adaptive
    static let phosphor = accent
    static let phosphorBright = text
    static let hair = Look.line.adaptive
    static let line = hair
    static let control = Look.subtle.adaptive
    static let raised = Look.raised.adaptive
    static let surface = Look.card.adaptive
    static let well = Look.raised.adaptive
    static let attention = Look.warning.adaptive
    static let needsYou = Look.needsYou.adaptive
}

/// The six type roles. No ceiling; identifiers and code keep `Theme.mono`.
enum LookType: CaseIterable {
    case headline, lead, strong, body, detail, fine

    var size: CGFloat {
        switch self {
        case .headline: return Look.TypeSize.headline
        case .lead: return Look.TypeSize.lead
        case .strong: return Look.TypeSize.strong
        case .body: return Look.TypeSize.body
        case .detail: return Look.TypeSize.detail
        case .fine: return Look.TypeSize.fine
        }
    }

    private var style: UIFont.TextStyle {
        switch self {
        case .headline: return .largeTitle
        case .lead: return .title3
        case .strong, .body: return .body
        case .detail: return .subheadline
        case .fine: return .footnote
        }
    }

    private var weight: Font.Weight {
        switch self {
        case .headline: return .bold
        case .lead, .strong: return .semibold
        case .body, .detail, .fine: return .regular
        }
    }

    func font(_ weight: Font.Weight? = nil) -> Font {
        Theme.prose(size, weight: weight ?? self.weight, as: style)
    }

    /// The same font at the view's own text size, which a test or a preview
    /// may set; in the app it is the device's, and the ratio is one.
    func font(_ weight: Font.Weight?, at textSize: DynamicTypeSize) -> Font {
        let metrics = UIFontMetrics(forTextStyle: style)
        let traits = UITraitCollection(
            preferredContentSizeCategory: UIContentSizeCategory(textSize))
        let ratio = metrics.scaledValue(for: size, compatibleWith: traits)
            / metrics.scaledValue(for: size)
        return Theme.prose(size * ratio, weight: weight ?? self.weight, as: style)
    }
}

/// Reads the text size so the font is built again when the person changes it.
private struct LookFontModifier: ViewModifier {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    let role: LookType
    let weight: Font.Weight?

    func body(content: Content) -> some View {
        content.font(role.font(weight, at: dynamicTypeSize))
    }
}

extension View {
    func lookFont(_ role: LookType, _ weight: Font.Weight? = nil) -> some View {
        modifier(LookFontModifier(role: role, weight: weight))
    }
}

/// What a glass part may be tinted with. Coral is for Needs you alone.
enum LookGlassTint {
    case clear, needsYou
}

/// The one answer to "solid or glass" for every part here.
struct LookSurfaceReader<Content: View>: View {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.signalGlassAllowed) private var allowed
    @Environment(\.lookOptions) private var options
    @ViewBuilder let content: (_ solid: Bool, _ moreContrast: Bool) -> Content

    var body: some View {
        let more = contrast == .increased || options.moreContrast
        content(LookRules.solid(systemHasGlass: Glass.systemHasGlass,
                                reduceTransparency: reduceTransparency,
                                moreContrast: more, classic: !allowed,
                                forced: options.solidBars), more)
    }
}

/// The edge stronger contrast draws round cards, options and buttons.
struct LookContrastEdge<S: InsettableShape>: ViewModifier {
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var options
    let shape: S

    func body(content: Content) -> some View {
        content.overlay {
            if contrast == .increased || options.moreContrast {
                shape.strokeBorder(Look.line, lineWidth: 1.5).allowsHitTesting(false)
            }
        }
    }
}

extension View {
    func lookContrastEdge<S: InsettableShape>(_ shape: S) -> some View {
        modifier(LookContrastEdge(shape: shape))
    }
}

private struct LookGlassModifier<S: InsettableShape>: ViewModifier {
    @Environment(\.signalOnGlass) private var onGlass
    @Environment(\.colorScheme) private var scheme
    let shape: S
    let tint: LookGlassTint
    let interactive: Bool

    func body(content: Content) -> some View {
        LookSurfaceReader { solid, more in
            if solid {
                content
                    .background(shape.fill(tint == .needsYou ? Look.needsFill : Look.bar))
                    .overlay(shape.strokeBorder(Look.line, lineWidth: more ? 1.5 : 1)
                        .allowsHitTesting(false))
            } else if onGlass {
                // Never a second glass.
                content.background(shape.fill(tint == .needsYou ? Look.needsFill : Look.glassFill))
            } else {
                glassed(content.environment(\.signalOnGlass, true), more: more)
            }
        }
    }

    @ViewBuilder
    private func glassed<C: View>(_ content: C, more: Bool) -> some View {
        if #available(iOS 26, *) {
            content
                .background(shape.fill(backing(more: more)))
                .glassEffect(glass(more: more), in: shape)
        } else {
            content.background(shape.fill(Look.bar))
        }
    }

    /// What lies under the glass, so its words stay readable: the smoke, and
    /// under coral the fill itself. Light's smoke is white, which washed the
    /// coral pale under white words.
    private func backing(more: Bool) -> Color {
        guard tint == .needsYou else {
            return Look.glassSmoke.color(scheme, moreContrast: more)
        }
        return Look.needsFill.color(scheme, moreContrast: more)
            .opacity(scheme == .light ? 0.9 : 0.6)
    }

    @available(iOS 26, *)
    private func glass(more: Bool) -> SwiftUI.Glass {
        var glass = SwiftUI.Glass.regular
        if tint == .needsYou {
            glass = glass.tint(Look.needsFill.color(scheme, moreContrast: more).opacity(0.9))
        }
        if interactive { glass = glass.interactive() }
        return glass
    }
}

/// Neighbouring glass parts blend rather than lie over each other; a plain
/// stack where the look is solid.
struct LookGlassGroup<Content: View>: View {
    private let spacing: CGFloat
    private let content: Content

    init(spacing: CGFloat = Look.Size.gap, @ViewBuilder content: () -> Content) {
        self.spacing = spacing
        self.content = content()
    }

    var body: some View {
        LookSurfaceReader { solid, _ in
            if !solid, #available(iOS 26, *) {
                GlassEffectContainer(spacing: spacing) { content }
            } else {
                content
            }
        }
    }
}

/// Glass at half height, solid canvas at full height, a visible grabber.
/// With `fitted`, one height instead: as tall as the content, and full height
/// where the content is taller than the screen allows.
private struct LookSheetModifier: ViewModifier {
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @State private var detent: PresentationDetent?
    let fitted: CGFloat?

    private var current: PresentationDetent {
        if let fitted { return Self.tooTall(fitted) ? .large : .height(fitted) }
        return detent ?? (dynamicTypeSize.isAccessibilitySize ? .large : .medium)
    }

    private var detents: Set<PresentationDetent> {
        fitted == nil ? [.medium, .large] : [current]
    }

    /// A sheet can stand no taller than the screen less its top margin.
    private static func tooTall(_ height: CGFloat) -> Bool {
        let scene = UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }.first
        let screen = scene?.screen.bounds.height ?? 0
        return screen > 0 && height > screen * 0.85
    }

    func body(content: Content) -> some View {
        let full = current == .large
        LookSurfaceReader { solid, _ in
            content
                .environment(\.signalOnGlass, !full && !solid)
                .presentationDetents(detents,
                                     selection: Binding(get: { current },
                                                        set: { detent = $0 }))
                .presentationDragIndicator(.visible)
                .presentationCornerRadius(Look.Radius.sheet)
                .presentationBackground {
                    if full {
                        Rectangle().fill(Look.canvas)
                    } else if solid {
                        Rectangle().fill(Look.bar)
                    } else {
                        Color.clear.lookGlass(
                            in: RoundedRectangle(cornerRadius: Look.Radius.sheet,
                                                 style: .continuous))
                    }
                }
        }
    }
}

extension View {
    /// Draws a bar, menu or sheet on glass in `shape`, or solid where the
    /// rule says so (`LookRules.solid`). Never for content.
    func lookGlass<S: InsettableShape>(in shape: S, tint: LookGlassTint = .clear,
                                       interactive: Bool = false) -> some View {
        modifier(LookGlassModifier(shape: shape, tint: tint, interactive: interactive))
    }

    func lookSheet(fitted: CGFloat? = nil) -> some View {
        modifier(LookSheetModifier(fitted: fitted))
    }
}

extension LookOptions {
    /// A bar over a page that stays dark: solid while the app is light, since
    /// light glass over black turns grey under its words.
    func overDark(app: ColorScheme) -> LookOptions {
        var options = self
        if app == .light { options.solidBars = true }
        return options
    }
}

extension View {
    /// A full-screen page that is dark on a light phone too (the terminal, a
    /// full-size picture), the clock above it included.
    func lookDarkPage() -> some View {
        preferredColorScheme(.dark)
    }

    /// The bars and notices of such a page: the look of the page that opened
    /// it. `app` is read there; inside the cover it is always dark.
    func lookBarsOverDark(app: ColorScheme) -> some View {
        transformEnvironment(\.lookOptions) { $0 = $0.overDark(app: app) }
            .environment(\.colorScheme, app)
    }

    /// A row that waits, was answered or cannot be chosen. In dark it fades
    /// to `dark`; in light it turns grey instead, since any fade takes
    /// `subtle` words under 4.5:1.
    func lookQuiet(_ on: Bool, dark: Double) -> some View {
        modifier(LookQuiet(on: on, dark: dark))
    }

    /// A pressable card or row whose words stay readable while it is off
    /// (an idea's page during its Undo). The system's plain button fades
    /// them; light greys them instead, dark keeps the system's.
    func lookPress() -> some View { modifier(LookPress()) }

    /// The same for a menu's own label.
    func lookMenuPress() -> some View { modifier(LookMenuPress()) }
}

private struct LookPress: ViewModifier {
    @Environment(\.colorScheme) private var scheme

    @ViewBuilder
    func body(content: Content) -> some View {
        if scheme == .light {
            content.buttonStyle(LookSteadyStyle())
        } else {
            content.buttonStyle(.plain)
        }
    }
}

private struct LookMenuPress: ViewModifier {
    @Environment(\.colorScheme) private var scheme

    @ViewBuilder
    func body(content: Content) -> some View {
        if scheme == .light {
            content.menuStyle(.button).buttonStyle(LookSteadyStyle())
        } else {
            content
        }
    }
}

private struct LookSteadyStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration)
    }

    private struct Face: View {
        @Environment(\.isEnabled) private var isEnabled
        let configuration: Configuration

        var body: some View {
            configuration.label
                .saturation(isEnabled ? 1 : 0)
                .opacity(configuration.isPressed ? 0.7 : 1)
        }
    }
}

private struct LookQuiet: ViewModifier {
    @Environment(\.colorScheme) private var scheme
    let on: Bool
    let dark: Double

    func body(content: Content) -> some View {
        content
            .saturation(on && scheme == .light ? 0 : 1)
            .opacity(on && scheme == .dark ? dark : 1)
    }
}
