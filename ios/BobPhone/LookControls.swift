import SwiftUI
import UIKit

// The new look's controls. Everything pressable is at least 44 points tall
// and wide, and every press goes through `DecryptButton`.

/// `.main` is the one filled green button: a screen has at most one, and a
/// recommended option counts as it.
struct LookButtonStyle: ButtonStyle {
    enum Role { case main, plain, destructive }
    /// 50 and 44 points tall.
    enum Size { case bar, small }

    var role: Role
    var size: Size = .bar
    var wide = false

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, style: self)
    }

    private struct Chrome: View {
        let configuration: Configuration
        let style: LookButtonStyle
        @Environment(\.isEnabled) private var isEnabled
        @Environment(\.signalOnGlass) private var onGlass

        private var height: CGFloat {
            style.size == .bar ? Look.Size.main : Look.Size.target
        }

        private var ink: LookColor {
            switch style.role {
            case .main: return Look.accentInk
            case .plain: return Look.text
            case .destructive: return Look.danger
            }
        }

        /// A destructive verb stays on opaque `raised`, on glass too.
        private var fill: LookColor {
            switch style.role {
            case .main: return Look.accent
            case .plain: return onGlass ? Look.glassFill : Look.raised
            case .destructive: return Look.raised
            }
        }

        var body: some View {
            // A capsule at one line; it stays a sane shape when words wrap.
            let shape = RoundedRectangle(cornerRadius: height / 2, style: .continuous)
            let face = configuration.label
                .lookFont(style.size == .bar ? .strong : .detail, .semibold)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .foregroundStyle(ink)
                .padding(.horizontal, style.size == .bar ? 18 : 15)
                .padding(.vertical, 8)
                .frame(minWidth: Look.Size.target, maxWidth: style.wide ? .infinity : nil,
                       minHeight: height)
                .background(shape.fill(fill))
                .contentShape(shape)
                .opacity(configuration.isPressed ? 0.7 : (isEnabled ? 1 : 0.55))
            if style.role == .main {
                face
            } else {
                face.lookContrastEdge(shape)
            }
        }
    }
}

extension ButtonStyle where Self == LookButtonStyle {
    static func look(_ role: LookButtonStyle.Role, _ size: LookButtonStyle.Size = .bar,
                     wide: Bool = false) -> LookButtonStyle {
        LookButtonStyle(role: role, size: size, wide: wide)
    }
}

/// One verb a bar or a page can offer.
struct LookVerb: Identifiable {
    let id: String
    var title: String
    var symbol: String?
    var role: LookButtonStyle.Role
    var spoken: String?
    let action: () -> Void

    init(id: String, title: String, symbol: String? = nil,
         role: LookButtonStyle.Role, spoken: String? = nil,
         action: @escaping () -> Void) {
        self.id = id
        self.title = title
        self.symbol = symbol
        self.role = role
        self.spoken = spoken
        self.action = action
    }
}

/// Where a bar, a button or a page was laid out, told to a test that asks
/// (`CardPicturesTests`). Nil in the app, which then draws nothing extra.
private struct LookProbeKey: EnvironmentKey {
    static let defaultValue: (@MainActor (String, CGRect) -> Void)? = nil
}

extension EnvironmentValues {
    var lookProbe: (@MainActor (String, CGRect) -> Void)? {
        get { self[LookProbeKey.self] }
        set { self[LookProbeKey.self] = newValue }
    }
}

private struct LookProbe: ViewModifier {
    let part: String
    @Environment(\.lookProbe) private var probe

    func body(content: Content) -> some View {
        if let probe {
            content.onGeometryChange(for: CGRect.self) { $0.frame(in: .global) }
                action: { probe(part, $0) }
        } else {
            content
        }
    }
}

extension View {
    func lookProbe(_ part: String) -> some View { modifier(LookProbe(part: part)) }
}

/// A `LookVerb` as its button.
struct LookVerbButton: View {
    let verb: LookVerb
    var size: LookButtonStyle.Size = .bar
    var wide = false

    var body: some View {
        DecryptButton(action: verb.action) {
            HStack(spacing: 8) {
                if let symbol = verb.symbol {
                    Image(systemName: symbol)
                        .accessibilityHidden(true)
                }
                Text(verb.title)
            }
        }
        .buttonStyle(.look(verb.role, size, wide: wide))
        .accessibilityLabel(verb.spoken ?? verb.title)
    }
}

/// A few choices side by side; a stack at the largest text sizes.
struct LookSegments: View {
    let items: [(id: String, title: String)]
    @Binding var choice: String
    /// A number under each name, by id; empty draws the names alone.
    var counts: [String: String]
    /// A count beside a name on the same line, by id (the Chief Agent's
    /// Queue): coral while it calls and its segment is not the chosen one.
    var badges: [String: ChiefPaneRules.Badge]
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.lookOptions) private var options

    init(items: [(id: String, title: String)], choice: Binding<String>,
         counts: [String: String] = [:],
         badges: [String: ChiefPaneRules.Badge] = [:]) {
        self.items = items
        self._choice = choice
        self.counts = counts
        self.badges = badges
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: (Look.Size.target + 8) / 2,
                                     style: .continuous)
        Group {
            if counts.isEmpty {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 4) {
                    segments
                }
            } else {
                // Counted segments are as wide as their words, and stack
                // where the names do not fit on one line. Never squeezed
                // shorter than they are.
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 4) { segments }
                    VStack(spacing: 4) { segments }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(4)
        .background(shape.fill(Look.raised))
        .lookContrastEdge(shape)
    }

    private var segments: some View {
        ForEach(items, id: \.id) { item in
            segment(item.id, item.title)
        }
    }

    private func segment(_ id: String, _ title: String) -> some View {
        let on = choice == id
        let shape = RoundedRectangle(cornerRadius: Look.Size.target / 2, style: .continuous)
        let count = counts[id]
        let badge = badges[id]
        let button = DecryptButton {
            choice = id
        } label: {
            VStack(spacing: 0) {
                words(title, badge: badge, on: on)
                    .lookFont(.detail, .semibold)
                    .fixedSize(horizontal: count != nil, vertical: true)
                if let count {
                    Text(count).lookFont(.fine, .semibold)
                }
            }
            .multilineTextAlignment(.center)
            .foregroundStyle(on ? Look.text : Look.muted)
            .padding(.horizontal, 4)
            .frame(maxWidth: .infinity, minHeight: Look.Size.target)
            .background {
                // Light: a white chip. Dark: a lighter wash.
                if on { shape.fill(scheme == .light ? Look.card : Look.glassFill) }
            }
            .contentShape(shape)
        }
        return Group {
            // Counted segments stand in a list row, where a plain button's
            // tap would reach every one of them.
            if counts.isEmpty {
                button.buttonStyle(.plain)
            } else {
                button.buttonStyle(.borderless)
            }
        }
        .accessibilityLabel(badge?.spoken ?? count.flatMap { Int($0) }
            .map { "\(title), \(BoardStage.spokenCount($0))" } ?? title)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The name, and its badge on the same wrapping line. On the chosen
    /// segment the number takes the segment's own ink: coral on the dark
    /// chip does not reach 4.5 to 1.
    private func words(_ title: String, badge: ChiefPaneRules.Badge?, on: Bool) -> Text {
        guard let badge, !badge.count.isEmpty else { return Text(title) }
        let number = badge.calls && !on
            ? Text(badge.count).foregroundColor(Look.needsYou.color(
                scheme, moreContrast: contrast == .increased || options.moreContrast))
            : Text(badge.count)
        return Text("\(title) \u{00B7} \(number)\(badge.rest)")
    }
}

/// A short word on a soft ground. It says its state in words, never in
/// colour alone.
struct LookTag: View {
    enum Tone { case plain, good, needsYou, warning }

    let words: String
    var symbol: String?
    var tone: Tone

    init(words: String, symbol: String? = nil, tone: Tone = .plain) {
        self.words = words
        self.symbol = symbol
        self.tone = tone
    }

    private var ink: LookColor {
        switch tone {
        case .plain: return Look.muted
        case .good: return Look.accent
        case .needsYou: return Look.needsYou
        case .warning: return Look.warning
        }
    }

    private var ground: LookColor {
        switch tone {
        case .plain: return Look.raised
        case .good: return Look.accentSoft
        case .needsYou: return Look.needsSoft
        case .warning: return Look.warningSoft
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.tag / 2, style: .continuous)
        HStack(spacing: 5) {
            if let symbol {
                Image(systemName: symbol)
                    .accessibilityHidden(true)
            }
            Text(words)
                .fixedSize(horizontal: false, vertical: true)
        }
        .lookFont(.fine, .semibold)
        .foregroundStyle(ink)
        .padding(.horizontal, 10)
        .padding(.vertical, 3)
        .frame(minHeight: Look.Size.tag)
        .background(shape.fill(ground))
        .lookContrastEdge(shape)
        .accessibilityElement(children: .combine)
    }
}

/// An agent's still portrait on a dark disc, in both looks, ringed by its
/// state. The face speaks its name and state, so the ring is never the only
/// word for it.
struct LookFace: View {
    enum State { case working, needsYou, quiet }

    let slug: String
    var state: State
    var size: CGFloat

    init(slug: String, state: State, size: CGFloat = 44) {
        self.slug = slug
        self.state = state
        self.size = size
    }

    private var spoken: String {
        let name = slug.prefix(1).uppercased() + slug.dropFirst()
        switch state {
        case .working: return "\(name), working"
        case .needsYou: return "\(name), needs you"
        case .quiet: return "\(name), resting"
        }
    }

    var body: some View {
        ZStack {
            // The dark set's canvas in both looks: the portraits are lit for it.
            Circle().fill(Look.canvas.color(.dark, moreContrast: false))
            if let image = Cast.portrait(slug) {
                Image(uiImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .accessibilityHidden(true)
            } else {
                Text(Cast.initial(of: slug))
                    .lookFont(.strong)
                    .foregroundStyle(Look.muted.color(.dark, moreContrast: false))
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .saturation(state == .quiet ? 0.2 : 1)
        .opacity(state == .quiet ? 0.7 : 1)
        .overlay {
            if state != .quiet {
                Circle()
                    .stroke(state == .needsYou ? Look.needsYou : Look.accent, lineWidth: 2.5)
                    .padding(-3.25)
            }
        }
        .padding(state == .quiet ? 0 : 4.5)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken)
    }
}
