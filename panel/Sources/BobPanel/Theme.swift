import AppKit
import SwiftUI

/// Signal's semantic palette. Generated values come from
/// `design-system/tokens.json`; aliases keep older drawing sites compatible.
enum Theme {
    static let canvas = SignalTokens.canvas.inLight(Look.canvas)
    static let surface = SignalTokens.surface.inLight(Look.card)
    static let raised = SignalTokens.raised.inLight(Look.raised)
    static let field = SignalTokens.well.inLight(Look.raised)
    static let text = SignalTokens.text.inLight(Look.text)
    /// Under Increase Contrast (`colorSchemeContrast == .increased`) the
    /// second tier reads as `text` (B7).
    static let muted = SignalTokens.muted.increasedContrast(SignalTokens.text).inLight(Look.muted)
    /// The third text tier (F2): quieter than `muted`, still 4.5:1 on the
    /// canvas. `faint` maps here; `dim` stays `muted`.
    static let subtle = SignalTokens.subtle.inLight(Look.subtle)
    static let accent = SignalTokens.accent.inLight(Look.accent)
    static let accentInk = SignalTokens.accentInk.inLight(Look.accentInk)
    /// Under Increase Contrast a divider is drawn in `control` (B7).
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
    /// The small helper monitor's ground: it stays a dark screen on a light
    /// page.
    static let screen = Color.black.opacity(0.55).inLight(Look.canvas.dark, moreContrast: Look.canvas.darkContrast)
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

    static var nsBg: NSColor {
        // Derived, never typed: the window edge follows `tokens.json`.
        NSColor(canvas)
    }

    /// The name under a helper monitor, on the page: the role's tint in dark,
    /// the page's own words in light.
    static func page(_ tint: Color) -> Color {
        tint.inLight(Look.text)
    }

    static func prose(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .default)
    }

    static func mono(_ size: CGFloat, weight: Font.Weight = .regular) -> Font {
        .system(size: size, weight: weight, design: .monospaced)
    }

    /// One type role: a size from `tokens.json`, drawn in either face.
    /// Sentences use `prose`; `mono` is for identifiers, counts, the prompt
    /// and the terminal. Both call the `prose(_:)` / `mono(_:)` seam above,
    /// so an unmigrated literal size still compiles beside a role.
    struct Role {
        let size: CGFloat

        func prose(_ weight: Font.Weight = .regular) -> Font {
            Theme.prose(size, weight: weight)
        }

        func mono(_ weight: Font.Weight = .regular) -> Font {
            Theme.mono(size, weight: weight)
        }
    }

    /// The six type roles (F4). The Mac's scale — `micro 10, meta 11,
    /// body 13, title 15, heading 20, display 28` — is the phone's one step
    /// down; nothing below `micro` except inside a badge or a keycap.
    enum Text {
        static let micro = Role(size: SignalTokens.Typography.desktopMicro)
        static let meta = Role(size: SignalTokens.Typography.desktopMeta)
        static let body = Role(size: SignalTokens.Typography.desktopBody)
        static let title = Role(size: SignalTokens.Typography.desktopTitle)
        static let heading = Role(size: SignalTokens.Typography.desktopHeading)
        static let display = Role(size: SignalTokens.Typography.desktopDisplay)
    }
}

extension Color {
    /// This colour, or `increased` while the person has Increase Contrast on
    /// (B7) — what SwiftUI reports as `colorSchemeContrast == .increased`.
    /// Resolved by the appearance AppKit draws under, so the swap follows
    /// the System Settings switch live and no view has to read the
    /// environment itself: with the panel's dark scheme forced, Increase
    /// Contrast makes the effective appearance the high-contrast dark one.
    func increasedContrast(_ increased: Color) -> Color {
        let base = NSColor(self)
        let high = NSColor(increased)
        return Color(nsColor: NSColor(name: nil) { appearance in
            Color.contrastPick(appearance.bestMatch(from: [.darkAqua, .aqua,
                                                           .accessibilityHighContrastDarkAqua,
                                                           .accessibilityHighContrastAqua]),
                               base: base, high: high)
        })
    }

    /// The contrast rule on the look's name: a made-up look cannot carry more
    /// contrast, so the rule is tested by name.
    static func contrastPick(_ match: NSAppearance.Name?, base: NSColor,
                             high: NSColor) -> NSColor {
        switch match {
        case .accessibilityHighContrastDarkAqua?, .accessibilityHighContrastAqua?:
            return high
        default:
            return base
        }
    }
}

/// Which set the Mac draws from. Only light and its contrast twin are light.
enum ThemeShade {
    case dark, light, lightContrast

    static func of(_ match: NSAppearance.Name?) -> ThemeShade {
        switch match {
        case .aqua?: return .light
        case .accessibilityHighContrastAqua?: return .lightContrast
        default: return .dark
        }
    }
}

extension Color {
    /// This colour in dark, more contrast included; the look's own in light.
    func inLight(_ look: LookColor) -> Color {
        inLight(look.light, moreContrast: look.lightContrast)
    }

    /// The same for a value that is not a whole `LookColor`.
    func inLight(_ light: LookRGBA, moreContrast: LookRGBA) -> Color {
        let dark = NSColor(self)
        let pale = NSColor(light.color)
        let strong = NSColor(moreContrast.color)
        return Color(nsColor: NSColor(name: nil) { appearance in
            switch ThemeShade.of(appearance.bestMatch(from: [
                .darkAqua, .aqua,
                .accessibilityHighContrastDarkAqua,
                .accessibilityHighContrastAqua])) {
            case .dark: return dark
            case .light: return pale
            case .lightContrast: return strong
            }
        })
    }
}

/// The quiet hover fill (F5), shared by every Mac control that draws no
/// box of its own at rest — `AlarmOutline`'s `.quiet` variant, the board
/// tile's small verbs, the nav links (`‹ Board`, `card ⌗`, `jump ↗`) and
/// tab segments: a `raised` fill while the pointer is over it or it is held.
struct QuietHover: ViewModifier {
    var pressed: Bool = false
    @State private var hovered = false

    func body(content: Content) -> some View {
        content
            .background(
                RoundedRectangle(cornerRadius: Theme.controlRadius)
                    .fill(hovered || pressed ? Theme.raised : Color.clear))
            .onHover { hovered = $0 }
    }
}

extension View {
    /// `QuietHover`: a `raised` fill under the pointer.
    func quietHover(pressed: Bool = false) -> some View {
        modifier(QuietHover(pressed: pressed))
    }
}

/// A face on a dark square. BrandBar's mark, lifted, so the board
/// header and a live card cannot invent a second one.
///
/// Draws the still portrait out of `Cast.portrait`, smoothly scaled and
/// clipped to the tile, with the state rule laid along the bottom edge —
/// solid while working, dashed while asleep, red while it needs someone —
/// because one still says nothing about state on its own. A character with
/// no portrait yet shows its initial in `Theme.faint`: never a hashed
/// stranger, which reads as a bug where an initial reads as "not chosen".
///
/// Not `AvatarView`: that view is the bigger, circular treatment for the
/// sheet and the empty state; this one is the row-sized square.
struct PixelMark: View {
    var character: String
    var state: Cast.State
    var size: CGFloat = 20

    var body: some View {
        ZStack(alignment: .bottom) {
            RoundedRectangle(cornerRadius: Theme.corner)
                .fill(Theme.bg)
            if let image = Cast.portrait(character) {
                Image(nsImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .frame(width: size - 2, height: size - 2)
                    .clipShape(RoundedRectangle(cornerRadius: Theme.corner))
                    .opacity(AvatarView.portraitDim)
                    .padding(.bottom, 1)
            } else {
                // Not chosen yet: the character's own initial.
                Text(AvatarView.initial(of: character))
                    .font(Theme.mono(size * 0.5, weight: .medium))
                    .foregroundStyle(Theme.faint)
                    .frame(width: size, height: size)
            }
            RoundedRectangle(cornerRadius: Theme.corner)
                .strokeBorder(Theme.hair, lineWidth: 1)
            StateRule(state: state, width: size * 0.6)
                .padding(.bottom, 2)
        }
        .frame(width: size, height: size)
        // Every face keeps its dark square on a light page.
        .environment(\.colorScheme, .dark)
        // The face is information — who this is and whether they are working,
        // asleep or need someone — so it is named, not hidden. Rows that
        // already speak both facts (`ProcessRow`) put their own label on the
        // whole row, which supersedes this one.
        .accessibilityLabel("\(character), \(state.rawValue)")
    }
}

/// Dark Army's mark: the mask, with a clear ground.
///
/// Not a cast face and never a pose. The prompt subtitle and the 2pt rule
/// under the bar already carry who is waiting. One PNG, byte-identical on
/// the panel and the phone. The Dock tile is this mask painted in Dark
/// Army green by `tools/app_icon_bake.py`, not this file itself.
///
/// Full colour, so it is never tinted. The ground is clear: only the mask
/// shows on the bar. Continuous tone, so it scales smoothly.
struct BrandMark: View {
    var size: CGFloat = 20

    var body: some View {
        if let image = Self.image {
            Image(nsImage: image)
                .interpolation(.high)
                .resizable()
                .scaledToFit()
                .frame(width: size, height: size)
                .accessibilityHidden(true)
        }
    }

    /// Loaded once. `NSImage(contentsOf:)` hits the disk, and this mark is
    /// drawn on every push the bar redraws for.
    private static let image: NSImage? = {
        guard let url = PanelResources.url(folder: "brand", file: "fsociety-mark.png")
        else { return nil }
        return NSImage(contentsOf: url)
    }()
}

/// `root@darkarmy:<path>$ [command]`. No block cursor — a blink is a clock.
struct PromptLine: View {
    var path: String
    var command: String = ""
    var commandColor: Color? = nil
    var size: CGFloat = 12
    /// False leaves the `$` off, for a caller that draws more path after it
    /// (the board's project scope, `ProjectScopeButton`).
    var closes: Bool = true
    /// False leaves `root@darkarmy:` off: the top bar draws the path alone,
    /// `~/board/<scope>` (Q7), where the host was a costume with no room.
    var host: Bool = true

    var body: some View {
        HStack(spacing: 0) {
            if host {
                Text("root@darkarmy:")
                    .foregroundStyle(Theme.phosphor)
            }
            Text(path)
                .foregroundStyle(Theme.phosphorBright)
            if closes {
                Text("$")
                    .foregroundStyle(Theme.phosphor)
            }
            if !command.isEmpty {
                Text(" \(command)")
                    .foregroundStyle(commandColor ?? Theme.phosphor)
            }
        }
        .font(Theme.mono(size))
        .lineLimit(1)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken)
    }

    private var spoken: String {
        let head = (host ? "root@darkarmy:" : "") + path + (closes ? "$" : "")
        return command.isEmpty ? head : "\(head) \(command)"
    }
}

/// Dust on a tube. Static 1pt black lines every 3pt, never a clock.
/// Hit-testing is off: a scanline that eats a drop is a board that
/// cannot start a card.
///
/// **A tile, not a drawing.** This was a `Canvas` stroking one line per
/// 3pt of pane height — some 470 strokes on a tall board, re-rasterised on
/// every redraw of the pane under it. The pattern repeats every 3pt, so it
/// is now one 1pt × 3pt tile (`ScanlineTile`) drawn once per display scale
/// with the identical stroke, and repeated by the compositor. Rasterised at
/// the scale it is shown at, so a 1× screen gets the same half-and-half
/// antialiased rows the `Canvas` gave it rather than a 2× tile scaled down.
/// Anchored at the pane's top, as the `Canvas`'s first line was.
struct ScanlineOverlay: View {
    var body: some View {
        EmptyView()
    }
}

/// The scanline pattern's one period, rasterised once per display scale.
@MainActor
enum ScanlineTile {
    /// One tile per scale the panel has been shown at — two at most in
    /// practice (a Retina screen and an external one).
    private static var cache: [CGFloat: CGImage] = [:]

    /// A 1pt × 3pt tile at `scale` pixels per point: 1pt of black at 18%
    /// stroked across it, centred on y = 2 from the top — `ScanlineOverlay`'s
    /// old `Canvas` line, drawn by the same CoreGraphics stroke.
    static func image(scale: CGFloat) -> CGImage {
        let scale = max(1, scale)
        if let hit = cache[scale] { return hit }
        let image = draw(scale: scale)
        cache[scale] = image
        return image
    }

    private static func draw(scale: CGFloat) -> CGImage {
        let width = Int((1 * scale).rounded())
        let height = Int((3 * scale).rounded())
        let context = CGContext(
            data: nil, width: width, height: height,
            bitsPerComponent: 8, bytesPerRow: 0,
            space: CGColorSpace(name: CGColorSpace.sRGB)!,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        // Points, top-left origin, as the `Canvas` drew in.
        context.translateBy(x: 0, y: CGFloat(height))
        context.scaleBy(x: scale, y: -scale)
        context.setStrokeColor(CGColor(gray: 0, alpha: 0.18))
        context.setLineWidth(1)
        context.move(to: CGPoint(x: 0, y: 2))
        context.addLine(to: CGPoint(x: 1, y: 2))
        context.strokePath()
        return context.makeImage()!
    }
}

/// Soft CRT falloff. Static, board window only.
///
/// **Normal blending, deliberately.** This used the multiply blend mode, which
/// forces an offscreen pass over the whole pane on every redraw — and buys
/// nothing here: multiply with a source colour of pure black is
/// `(1 − αs)·Cd`, which is exactly normal compositing of black at `αs`. That
/// holds **only while the gradient is black**: tint it and the blend mode
/// matters again, so put it back if you do.
struct VignetteOverlay: View {
    var body: some View {
        EmptyView()
    }
}

/// The one button chrome, in four variants (F5). Not `.borderedProminent`.
///
/// - `.primary` — filled accent, `accentInk` words: the one verb a surface
///   wants pressed.
/// - `.secondary` — the accent outline, the default.
/// - `.quiet` — words only; a `raised` fill on hover and while held
///   (`QuietHover`).
/// - `.danger` — the outline in `danger`, for a verb that destroys.
///
/// The older `color:` / `filled:` spelling still works and maps to
/// `.primary` (filled) or an outline in the colour asked for.
struct AlarmOutline: ButtonStyle {
    enum Variant {
        case primary, secondary, quiet, danger
    }

    var color: Color = Theme.accent
    var size: CGFloat = 12
    var filled: Bool = false
    var quiet: Bool = false

    init(color: Color = Theme.accent, size: CGFloat = 12, filled: Bool = false) {
        self.color = color
        self.size = size
        self.filled = filled
    }

    init(variant: Variant, size: CGFloat = 12) {
        self.size = size
        switch variant {
        case .primary: self.filled = true
        case .secondary: break
        case .quiet: self.quiet = true
        case .danger: self.color = Theme.danger
        }
    }

    /// Ink of a held button's words.
    static let heldInk: Double = 0.65
    /// Ink of a held button's edge — faded harder than the words, because a
    /// 1px rule at the ink's own opacity still reads as a live frame around
    /// dead words.
    static let heldEdge: Double = 0.45
    /// Horizontal padding that, with `vPad` and `stroke`, draws the box the
    /// hit shape is built from.
    static let hPad: CGFloat = 10
    static let vPad: CGFloat = 8
    static let stroke: CGFloat = 1

    /// Whether the outlined box is itself the button's target.
    ///
    /// `TapToToggle`'s rule: a disabled `AlarmOutline` sits directly over
    /// `BoardCardView`'s card-level tap target + double-click-to-open, and
    /// a shape left on it would eat that.
    static func boxTakesClick(isEnabled: Bool) -> Bool { isEnabled }

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, color: color, size: size,
               filled: filled, quiet: quiet)
    }

    /// A `ButtonStyle` is not a `View`, so SwiftUI never updates a property
    /// wrapper declared on the style itself — an environment read written
    /// there compiles and returns a constant `true` forever. The read has to
    /// happen inside a real `View`, which is what this is.
    private struct Chrome: View {
        let configuration: Configuration
        let color: Color
        let size: CGFloat
        let filled: Bool
        let quiet: Bool
        @Environment(\.isEnabled) private var isEnabled

        private var ink: Color { filled ? Theme.accentInk : color }

        var body: some View {
            let chrome = Group {
                if quiet {
                    configuration.label
                        .font(Theme.prose(size, weight: .semibold))
                        .foregroundStyle(isEnabled ? ink : ink.opacity(AlarmOutline.heldInk))
                        .padding(.horizontal, AlarmOutline.hPad)
                        .padding(.vertical, AlarmOutline.vPad)
                        .quietHover(pressed: configuration.isPressed && isEnabled)
                } else {
                    configuration.label
                        .font(Theme.prose(size, weight: .semibold))
                        // A held button reads as held: its words fade, and a filled
                        // one's fill fades with its edge (review, 25 Sep 2026).
                        .foregroundStyle(isEnabled ? ink : ink.opacity(AlarmOutline.heldInk))
                        .padding(.horizontal, AlarmOutline.hPad)
                        .padding(.vertical, AlarmOutline.vPad)
                        .background(filled
                            ? (isEnabled ? color : color.opacity(AlarmOutline.heldEdge))
                            : color.opacity(0.12))
                        .clipShape(RoundedRectangle(cornerRadius: Theme.controlRadius))
                        .overlay(RoundedRectangle(cornerRadius: Theme.controlRadius).strokeBorder(isEnabled ? color : color.opacity(AlarmOutline.heldEdge), lineWidth: AlarmOutline.stroke))
                        .opacity(configuration.isPressed ? 0.65 : 1)
                }
            }
            if AlarmOutline.boxTakesClick(isEnabled: isEnabled) {
                chrome.contentShape(Rectangle())
            } else {
                chrome
            }
        }
    }
}
