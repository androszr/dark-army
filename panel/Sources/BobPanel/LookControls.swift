import SwiftUI

// The new look's controls. Every one of them is at least 24 points tall,
// lights under the pointer (with the pointing hand) and shows a ring under
// the keyboard.

/// Draws a control's hover or focus state still, for the New look page.
enum LookPreview: Equatable {
    case hover, focus
}

private struct LookPreviewKey: EnvironmentKey {
    static let defaultValue: LookPreview? = nil
}

extension EnvironmentValues {
    var lookPreview: LookPreview? {
        get { self[LookPreviewKey.self] }
        set { self[LookPreviewKey.self] = newValue }
    }
}

/// Hover wash, keyboard ring, pressed dim and pointing hand in `shape`: the
/// one place the new look's presses get them.
struct LookPressChrome<S: InsettableShape>: ViewModifier {
    let shape: S
    var pressed = false
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.isFocused) private var isFocused
    @Environment(\.lookPreview) private var preview
    @State private var hovering = false

    func body(content: Content) -> some View {
        content
            .overlay {
                if (hovering && isEnabled) || preview == .hover {
                    shape.fill(Look.hover).allowsHitTesting(false)
                }
            }
            .lookFocusRing(shape, on: isFocused || preview == .focus)
            .opacity(pressed ? 0.7 : (isEnabled ? 1 : 0.55))
            .contentShape(shape)
            .onHover { hovering = $0 }
            .clickable(isEnabled)
    }
}

/// A press that draws nothing of its own: an icon, a segment, an option.
struct LookBareStyle<S: InsettableShape>: ButtonStyle {
    let shape: S

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .modifier(LookPressChrome(shape: shape, pressed: configuration.isPressed))
    }
}

/// `.main` is the one filled green button per view; `.outlined` is the verb
/// `CardActionWeight` picks; `.destructive` is red words, never a red fill.
struct LookButtonStyle: ButtonStyle {
    enum Role { case main, outlined, plain, quiet, destructive }
    /// 24, 28 and 34 points tall.
    enum Size { case small, regular, large }

    var role: Role
    var size: Size = .regular
    var wide = false

    static func height(_ size: Size) -> CGFloat {
        switch size {
        case .small: return Look.Size.small
        case .regular: return Look.Size.control
        case .large: return Look.Size.large
        }
    }

    func makeBody(configuration: Configuration) -> some View {
        Chrome(configuration: configuration, style: self)
    }

    private struct Chrome: View {
        let configuration: Configuration
        let style: LookButtonStyle
        @Environment(\.signalOnGlass) private var onGlass

        private var ink: LookColor {
            switch style.role {
            case .main: return Look.accentInk
            case .outlined: return Look.accent
            case .plain: return Look.text
            case .quiet: return Look.muted
            case .destructive: return Look.danger
            }
        }

        /// A destructive verb stays on opaque `raised`, on glass too.
        @ViewBuilder
        private func ground(_ shape: RoundedRectangle) -> some View {
            switch style.role {
            case .main: shape.fill(Look.accent)
            case .outlined: shape.strokeBorder(Look.accent, lineWidth: 1.5)
            case .plain: shape.fill(onGlass ? Look.glassFill : Look.raised)
            case .quiet: EmptyView()
            case .destructive: shape.fill(Look.raised)
            }
        }

        var body: some View {
            let height = LookButtonStyle.height(style.size)
            let shape = RoundedRectangle(cornerRadius: height / 2, style: .continuous)
            configuration.label
                .lookFont(style.size == .small ? .detail : .body, .semibold)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .foregroundStyle(ink)
                .padding(.horizontal, style.size == .small ? 9 : (style.size == .large ? 16 : 12))
                .padding(.vertical, 2)
                .frame(minWidth: height, maxWidth: style.wide ? .infinity : nil,
                       minHeight: height)
                .background { ground(shape) }
                .lookContrastEdge(shape)
                .modifier(LookPressChrome(shape: shape, pressed: configuration.isPressed))
        }
    }
}

extension ButtonStyle where Self == LookButtonStyle {
    static func look(_ role: LookButtonStyle.Role, _ size: LookButtonStyle.Size = .regular,
                     wide: Bool = false) -> LookButtonStyle {
        LookButtonStyle(role: role, size: size, wide: wide)
    }
}

/// One verb a bar, a card or a page can offer.
struct LookVerb: Identifiable {
    let id: String
    var title: String
    var symbol: String?
    var role: LookButtonStyle.Role
    var spoken: String?
    /// The key cap drawn inside the button ("⌘↩"); the caller binds the key.
    var key: String?
    let action: () -> Void

    init(id: String, title: String, symbol: String? = nil,
         role: LookButtonStyle.Role, spoken: String? = nil, key: String? = nil,
         action: @escaping () -> Void) {
        self.id = id
        self.title = title
        self.symbol = symbol
        self.role = role
        self.spoken = spoken
        self.key = key
        self.action = action
    }
}

/// A `LookVerb` as its button.
struct LookVerbButton: View {
    let verb: LookVerb
    var size: LookButtonStyle.Size = .regular
    var wide = false

    var body: some View {
        DecryptButton(action: verb.action) {
            HStack(spacing: 6) {
                if let symbol = verb.symbol {
                    Image(systemName: symbol)
                        .accessibilityHidden(true)
                }
                Text(verb.title)
                if let key = verb.key {
                    LookKeys(key, onFill: verb.role == .main)
                }
            }
        }
        .buttonStyle(.look(verb.role, size, wide: wide))
        .accessibilityLabel(verb.spoken ?? verb.title)
    }
}

/// The key caps that name a shortcut.
struct LookKeys: View {
    private let keys: [String]
    /// Inside the filled green button the cap takes its ink.
    private let onFill: Bool

    init(_ keys: String..., onFill: Bool = false) {
        self.keys = keys
        self.onFill = onFill
    }

    var body: some View {
        HStack(spacing: 4) {
            ForEach(Array(keys.enumerated()), id: \.offset) { _, key in
                let shape = RoundedRectangle(cornerRadius: 5, style: .continuous)
                Text(key)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(onFill ? Look.accentInk : Look.muted)
                    .padding(.horizontal, 4)
                    .frame(minWidth: Look.Size.key, minHeight: Look.Size.key)
                    .overlay(shape.strokeBorder(onFill ? Look.accentInk : Look.line, lineWidth: 1)
                        .opacity(onFill ? 0.4 : 1))
            }
        }
        .fixedSize()
    }
}

/// A few choices side by side.
struct LookSegments: View {
    let items: [(id: String, title: String)]
    @Binding var choice: String
    /// How many under a choice wait for the person, drawn coral; 0 is none.
    var waiting: [String: Int] = [:]
    /// A choice that says a count after its name, as on the iPhone.
    var badges: [String: ChiefPaneRules.Badge] = [:]
    /// Which of those counts are coral.
    var coral: Set<String> = []
    /// What each choice is wrapped in, where it does more than be pressed.
    var wrap: ((String, AnyView) -> AnyView)?
    /// What the pointer reads over an item, by its id: a tab's name and key.
    let hints: [String: String]
    @Environment(\.colorScheme) private var scheme

    init(items: [(id: String, title: String)], choice: Binding<String>,
         waiting: [String: Int] = [:], badges: [String: ChiefPaneRules.Badge] = [:],
         coral: Set<String> = [], hints: [String: String] = [:],
         wrap: ((String, AnyView) -> AnyView)? = nil) {
        self.hints = hints
        self.items = items
        self._choice = choice
        self.waiting = waiting
        self.badges = badges
        self.coral = coral
        self.wrap = wrap
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.control / 2, style: .continuous)
        HStack(spacing: 2) {
            ForEach(items, id: \.id) { item in
                if let wrap {
                    wrap(item.id, AnyView(segment(item.id, item.title)))
                } else {
                    segment(item.id, item.title)
                }
            }
        }
        .padding(2)
        .background(shape.fill(Look.track))
        .lookContrastEdge(shape)
        .fixedSize()
    }

    private func segment(_ id: String, _ title: String) -> some View {
        let on = choice == id
        let shape = RoundedRectangle(cornerRadius: Look.Size.small / 2, style: .continuous)
        return DecryptButton {
            choice = id
        } label: {
            HStack(spacing: 6) {
                if let badge = badges[id], !badge.count.isEmpty {
                    let ink = on ? Look.text : Look.muted
                    HStack(spacing: 0) {
                        Text("\(title) \u{00B7} ").foregroundStyle(ink)
                        Text(badge.count).foregroundStyle(coral.contains(id) ? Look.needsYou : ink)
                        Text(badge.rest).foregroundStyle(ink)
                    }
                    .lookFont(.detail, .semibold)
                    .lineLimit(1)
                } else {
                    Text(title)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(on ? Look.text : Look.muted)
                }
                if let count = waiting[id], count > 0 {
                    LookWaitingCount(count: count, hand: false)
                }
            }
            .padding(.horizontal, 12)
            .frame(minHeight: Look.Size.small)
            .background {
                // Light: a white chip. Dark: a lighter wash.
                if on { shape.fill(scheme == .light ? Look.card : Look.selected) }
            }
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .help(hints[id] ?? "")
        .modifier(SpokenBadge(spoken: badges[id]?.spoken))
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// A counted segment is read in the badge's words; the others as drawn.
private struct SpokenBadge: ViewModifier {
    let spoken: String?

    func body(content: Content) -> some View {
        if let spoken {
            content.accessibilityLabel(spoken)
        } else {
            content
        }
    }
}

/// How many things here wait for the person: a number on coral.
struct LookWaitingCount: View {
    let count: Int
    var hand = true

    var body: some View {
        HStack(spacing: 3) {
            if hand {
                Image(systemName: "hand.raised.fill")
            }
            Text("\(count)")
                .monospacedDigit()
        }
        .lookFont(.fine, .bold)
        .foregroundStyle(Look.needsFillInk)
        .padding(.horizontal, 6)
        .frame(minWidth: 18, minHeight: 18)
        .background(Capsule().fill(Look.needsFill))
        .fixedSize()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(count) waiting for you")
    }
}

/// A short word on a soft ground. It says its state in words, never in
/// colour alone.
struct LookTag: View {
    enum Tone: CaseIterable { case plain, good, needsYou, warning, failed }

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
        case .failed: return Look.danger
        }
    }

    private var ground: LookColor {
        switch tone {
        case .plain: return Look.raised
        case .good: return Look.accentSoft
        case .needsYou: return Look.needsSoft
        case .warning: return Look.warningSoft
        case .failed: return Look.dangerSoft
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.tag / 2, style: .continuous)
        HStack(spacing: 4) {
            if let symbol {
                Image(systemName: symbol)
                    .accessibilityHidden(true)
            }
            Text(words)
        }
        .lookFont(.fine, .semibold)
        .foregroundStyle(ink)
        .padding(.horizontal, 8)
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
    enum State { case working, needsYou, failed, quiet }

    let slug: String
    var state: State
    var size: CGFloat

    init(slug: String, state: State, size: CGFloat = 32) {
        self.slug = slug
        self.state = state
        self.size = size
    }

    private var spoken: String {
        let name = slug.prefix(1).uppercased() + slug.dropFirst()
        switch state {
        case .working: return "\(name), working"
        case .needsYou: return "\(name), needs you"
        case .failed: return "\(name), failed"
        case .quiet: return "\(name), resting"
        }
    }

    var body: some View {
        ZStack {
            // The dark set's canvas in both looks: the portraits are lit for it.
            Circle().fill(Look.canvas.color(.dark, moreContrast: false))
            if let image = Cast.portrait(slug) {
                Image(nsImage: image)
                    .interpolation(.high)
                    .resizable()
                    .scaledToFill()
                    .accessibilityHidden(true)
            } else {
                Text(String(slug.prefix(1)).uppercased())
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
                    .stroke(state == .working ? Look.accent : Look.needsYou, lineWidth: 2)
                    .padding(-2.5)
            }
        }
        .padding(state == .quiet ? 0 : 3.5)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }
}
