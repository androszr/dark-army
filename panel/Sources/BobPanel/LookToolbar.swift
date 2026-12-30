import SwiftUI

// The new look's toolbar parts, each its own piece. Only these are glass; a
// title is plain words.

/// A quiet icon button's description. `waiting` draws the coral dot and is
/// only for a person waiting behind what the button hides.
struct LookBarButton: Identifiable {
    let id: String
    var symbol: String
    var label: String
    var isOn: Bool
    var waiting: Bool
    /// Something new behind it; green, because coral is a person waiting.
    var fresh: Bool
    var enabled: Bool
    /// How many it holds, drawn at its corner; 0 is none.
    var count: Int
    /// What the arrow beside it lists; nil draws no arrow.
    var menu: (() -> AnyView)?
    /// What the arrow is called aloud.
    var menuWords: String
    /// What a row of that list asks before it acts, at the arrow.
    var menuAsk: Binding<LookAsk?>
    let action: () -> Void

    init(id: String, symbol: String, label: String, isOn: Bool = false,
         waiting: Bool = false, fresh: Bool = false, enabled: Bool = true, count: Int = 0,
         menu: (() -> AnyView)? = nil, menuWords: String = "",
         menuAsk: Binding<LookAsk?> = .constant(nil), action: @escaping () -> Void) {
        self.id = id
        self.symbol = symbol
        self.label = label
        self.isOn = isOn
        self.waiting = waiting
        self.fresh = fresh
        self.enabled = enabled
        self.count = count
        self.menu = menu
        self.menuWords = menuWords
        self.menuAsk = menuAsk
        self.action = action
    }
}

/// Quiet icons in one glass capsule.
struct LookBarGroup: View {
    private let buttons: [LookBarButton]

    init(_ buttons: [LookBarButton]) {
        self.buttons = buttons
    }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(buttons) { button in
                face(button)
                if let menu = button.menu { arrow(button, menu) }
            }
        }
        .padding(.horizontal, 3)
        .frame(height: Look.Size.group)
        .lookGlass(in: Capsule(style: .continuous))
    }

    private func face(_ button: LookBarButton) -> some View {
        DecryptButton(action: button.action) {
            Image(systemName: button.symbol)
                .accessibilityHidden(true)
                .lookFont(.strong, .regular)
                .foregroundStyle(button.isOn ? Look.accent : Look.text)
                .frame(width: 32, height: Look.Size.control)
                .overlay(alignment: .topTrailing) {
                    if button.count > 0 {
                        Text("\(button.count)")
                            .lookFont(.fine, .bold)
                            .monospacedDigit()
                            .foregroundStyle(Look.text)
                            .padding(.horizontal, 4)
                            .frame(minWidth: 16, minHeight: 15)
                            .background(Capsule().fill(Look.raised))
                            .overlay(Capsule().strokeBorder(Look.line, lineWidth: 1))
                            .fixedSize()
                            .offset(x: 2, y: -3)
                            .accessibilityHidden(true)
                    } else if button.waiting || button.fresh {
                        Circle().fill(button.waiting ? Look.needsFill : Look.accent)
                            .frame(width: 8, height: 8)
                            .padding(.top, 3)
                            .padding(.trailing, 5)
                    }
                }
        }
        .buttonStyle(LookBareStyle(shape: Capsule(style: .continuous)))
        .disabled(!button.enabled)
        .opacity(button.enabled ? 1 : 0.4)
        .help(button.label)
        .accessibilityLabel(button.label)
        .accessibilityValue(button.waiting ? "waiting for you" : button.fresh ? "something new" : (button.isOn ? "on" : ""))
    }

    private func arrow(_ button: LookBarButton, _ menu: () -> AnyView) -> some View {
        Menu { menu() } label: {
            Image(systemName: "chevron.down")
                .lookFont(.fine, .bold)
                .foregroundStyle(Look.muted)
                .frame(width: 18, height: Look.Size.control)
                .contentShape(Rectangle())
        }
        .menuStyle(.button)
        .buttonStyle(.plain)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel(button.menuWords.isEmpty ? "More for \(button.label)"
            : button.menuWords)
        .lookAsk(button.menuAsk)
    }
}

/// The one thing the toolbar says about the fleet.
struct LookPill {
    enum Kind: Equatable {
        case needsYou(Int), clear, connecting, notAnswering(String)
    }

    var kind: Kind
    /// Draws the chevron of a label that opens a list.
    var chevron: Bool
    let action: () -> Void

    init(kind: Kind, chevron: Bool = false, action: @escaping () -> Void) {
        self.kind = kind
        self.chevron = chevron
        self.action = action
    }

    var words: String {
        switch kind {
        case .needsYou(let count): return LookWords.needYou(count)
        case .clear: return LookWords.allClear
        case .connecting: return "Connecting…"
        case .notAnswering(let since): return since
        }
    }

    var symbol: String {
        switch kind {
        case .needsYou(let count): return count > 0 ? "hand.raised.fill" : "checkmark.circle.fill"
        case .clear: return "checkmark.circle.fill"
        case .connecting: return "ellipsis.circle"
        case .notAnswering: return "wifi.slash"
        }
    }

    /// Coral only while somebody is waiting.
    var tint: LookGlassTint {
        if case .needsYou(let count) = kind, count > 0 { return .needsYou }
        return .clear
    }

    var symbolInk: LookColor {
        switch kind {
        case .needsYou(let count): return count > 0 ? Look.needsFillInk : Look.accent
        case .clear: return Look.accent
        case .connecting: return Look.muted
        case .notAnswering: return Look.warning
        }
    }
}

struct LookPillView: View {
    let pill: LookPill
    /// The count alone, where the words have no room; spoken in full.
    var short = false

    private var words: String {
        if short, case .needsYou(let count) = pill.kind { return "\(count)" }
        return pill.words
    }

    var body: some View {
        let shape = Capsule(style: .continuous)
        DecryptButton(action: pill.action) {
            HStack(spacing: 6) {
                Image(systemName: pill.symbol)
                    .foregroundStyle(pill.symbolInk)
                    .accessibilityHidden(true)
                Text(words)
                    .foregroundStyle(pill.tint == .needsYou ? Look.needsFillInk : Look.text)
                if pill.chevron {
                    Image(systemName: "chevron.down")
                        .font(.system(size: 9, weight: .bold))
                        .foregroundStyle(pill.tint == .needsYou ? Look.needsFillInk : Look.muted)
                        .accessibilityHidden(true)
                }
            }
            .lookFont(.body, .semibold)
            .padding(.horizontal, 11)
            .frame(height: Look.Size.pill)
            .lookGlass(in: shape, tint: pill.tint, interactive: true)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .fixedSize()
        .accessibilityLabel(pill.words)
    }
}

/// The usage rings: account letter, ring, figure and window, the dot where
/// the clock stands, "+2" for the windows not shown and the small "+".
struct LookRings: View {
    private let rings: [UsageDialRules.WindowRing]
    private let more: Int
    private let openLimits: () -> Void
    private let newTerminal: (() -> Void)?
    /// Closed up, where the bar is short of room.
    private let tight: Bool

    init(rings: [UsageDialRules.WindowRing], more: Int,
         openLimits: @escaping () -> Void, newTerminal: (() -> Void)? = nil,
         tight: Bool = false) {
        self.tight = tight
        self.rings = rings
        self.more = more
        self.openLimits = openLimits
        self.newTerminal = newTerminal
    }

    /// A window with no figure to trust shows a dash, never a number.
    static func figure(_ live: Double?) -> String { live.map { "\(Int($0))" } ?? "–" }

    static func ink(_ tier: UsageDialRules.Tier) -> LookColor {
        switch tier {
        case .critical: return Look.danger
        case .tight: return Look.warning
        case .calm: return Look.accent
        case .unknown: return Look.subtle
        }
    }

    var body: some View {
        HStack(spacing: tight ? 4 : 10) {
            ForEach(rings) { ring in
                window(ring)
            }
            if more > 0 {
                round("+\(more)", label: LookWords.moreLimits(more), action: openLimits)
            }
            if let newTerminal {
                round("+", label: LookWords.newTerminal, action: newTerminal)
                    .help("+ Terminal")
            }
        }
        .padding(.leading, tight ? 6 : 12)
        .padding(.trailing, tight ? 3 : 6)
        .frame(height: Look.Size.group)
        .lookGlass(in: Capsule(style: .continuous))
        .fixedSize()
    }

    private func window(_ ring: UsageDialRules.WindowRing) -> some View {
        let live = UsageDialRules.live(ring.bar)
        let tag = UsageDialRules.tag(ring.bar)
        let shape = Capsule(style: .continuous)
        return DecryptButton(action: openLimits) {
            HStack(spacing: 5) {
                Text(LookDesk.ringLetter(provider: ring.dial.provider,
                                         name: ring.dial.name))
                    .lookFont(.fine, .bold)
                    .foregroundStyle(Look.muted)
                dial(live: live, elapsed: UsageDialRules.elapsed(ring.bar))
                Text(Self.figure(live))
                    .lookFont(.fine, .semibold)
                    .monospacedDigit()
                    .foregroundStyle(Look.text)
                Text(tag)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
            .frame(minHeight: Look.Size.small)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityLabel("\(ring.dial.name), \(UsageDialRules.longName(ring.bar))"
            + (live.map { ", \(Int($0)) percent used" } ?? ", no figure"))
    }

    private func dial(live: Double?, elapsed: Double?) -> some View {
        ZStack {
            Circle().stroke(Look.track, lineWidth: 2.5)
            if let live {
                Circle()
                    .trim(from: 0, to: live / 100)
                    .stroke(Self.ink(UsageDialRules.tier(live)),
                            style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            if let elapsed {
                Circle().fill(Look.text)
                    .frame(width: 3.5, height: 3.5)
                    .offset(y: -7)
                    .rotationEffect(.degrees(360 * elapsed))
            }
        }
        .frame(width: 14, height: 14)
    }

    private func round(_ words: String, label: String,
                       action: @escaping () -> Void) -> some View {
        let shape = Capsule(style: .continuous)
        return DecryptButton(action: action) {
            Text(words)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.text)
                .padding(.horizontal, 6)
                .frame(minWidth: Look.Size.small, minHeight: Look.Size.small)
                .background(shape.fill(Look.selected))
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityLabel(label)
    }
}

/// One filter held in the search field.
struct LookSearchToken: Identifiable, Equatable {
    let id: String
    var words: String
    var needsYou: Bool
    /// Drawn with a × of its own.
    var removable: Bool

    init(id: String, words: String, needsYou: Bool = false, removable: Bool = false) {
        self.id = id
        self.words = words
        self.needsYou = needsYou
        self.removable = removable
    }
}

/// A search field that holds its filters. Delete removes the last one from an
/// empty field; ⌘F puts the caret here where the field shows that cap.
struct LookSearchField: View {
    static let findKey = "⌘F"

    private let prompt: String
    @Binding private var text: String
    @Binding private var tokens: [LookSearchToken]
    private let key: String?
    /// Steps to ask for the caret (⌘F, taken by the window's key table).
    private let focusRequest: Int
    private let onFocus: (Bool) -> Void
    /// The list of filters, behind the button at the field's end.
    private let filter: AnyView?
    /// What the list narrows by, for VoiceOver.
    private let filterHint: String
    /// Whether the caret is here as soon as the field is.
    private let startsTyping: Bool
    @FocusState private var typing: Bool

    init(prompt: String, text: Binding<String>, tokens: Binding<[LookSearchToken]>,
         key: String? = LookSearchField.findKey, focusRequest: Int = 0,
         filter: AnyView? = nil, filterHint: String = "", startsTyping: Bool = false,
         onFocus: @escaping (Bool) -> Void = { _ in }) {
        self.filter = filter
        self.filterHint = filterHint
        self.startsTyping = startsTyping
        self.focusRequest = focusRequest
        self.onFocus = onFocus
        self.prompt = prompt
        self._text = text
        self._tokens = tokens
        self.key = key
    }

    var body: some View {
        let shape = Capsule(style: .continuous)
        HStack(spacing: 6) {
            Image(systemName: "magnifyingglass")
                .accessibilityHidden(true)
                .foregroundStyle(Look.muted)
            if !tokens.isEmpty { chips }
            TextField("", text: $text,
                      prompt: Text(prompt).foregroundStyle(Look.muted))
                .textFieldStyle(.plain)
                .foregroundStyle(Look.text)
                .focused($typing)
                .frame(minWidth: 80)
                .accessibilityLabel(prompt)
                .onKeyPress(phases: .down) { press in
                    // Backspace arrives as `.delete` or as its own character.
                    guard press.key == .delete || press.characters == "\u{7F}",
                          let left = LookDesk.tokensAfterDelete(text: text, tokens: tokens)
                    else { return .ignored }
                    tokens = left
                    return .handled
                }
            if let key { LookKeys(key) }
            if let filter {
                Menu { filter } label: {
                    Image(systemName: "line.3.horizontal.decrease")
                        .lookFont(.body, .semibold)
                        .foregroundStyle(tokens.isEmpty ? Look.muted : Look.accent)
                        .frame(width: 24, height: 24)
                }
                .modifier(LookFieldMenu(words: tokens.isEmpty ? "Filter"
                                        : "Filter, \(tokens.count) on", hint: filterHint))
            }
        }
        .lookFont(.body)
        .padding(.leading, 11)
        .padding(.trailing, 6)
        .frame(height: Look.Size.group)
        .lookGlass(in: shape)
        .lookFocusRing(shape, on: typing)
        .onChange(of: focusRequest) { _, _ in typing = true }
        .onChange(of: typing) { _, focused in onFocus(focused) }
        .onAppear { if startsTyping { typing = true } }
        .onDisappear { if typing { onFocus(false) } }
        .background {
            if key == Self.findKey {
                LookChord(character: "f") { _ in
                    typing = true
                    return true
                }
            }
        }
    }

    /// As many labels as fit beside the words, and how many more there are.
    private var chips: some View {
        ViewThatFits(in: .horizontal) {
            ForEach((0...tokens.count).reversed(), id: \.self) { shown in
                HStack(spacing: 6) {
                    ForEach(tokens.prefix(shown)) { chip($0) }
                    if shown < tokens.count { more(tokens.count - shown) }
                }
            }
        }
    }

    @ViewBuilder
    private func more(_ count: Int) -> some View {
        let words = Text("+\(count)")
            .lookFont(.detail, .semibold)
            .foregroundStyle(Look.text)
            .fixedSize()
        if let filter {
            Menu { filter } label: { words }
                .modifier(LookFieldMenu(words: "\(count) more filters", hint: filterHint))
        } else {
            words
        }
    }

    /// A long title keeps its start and its end.
    static func shortened(_ words: String) -> String {
        words.count <= 26 ? words : "\(words.prefix(15))\u{2026}\(words.suffix(9))"
    }

    private func chip(_ token: LookSearchToken) -> some View {
        let shape = RoundedRectangle(cornerRadius: 7, style: .continuous)
        return HStack(spacing: 2) {
            Text(Self.shortened(token.words))
                .lookFont(.detail, .semibold)
                .foregroundStyle(token.needsYou ? Look.needsYou : Look.text)
            if token.removable {
                Button {
                    tokens.removeAll { $0.id == token.id }
                } label: {
                    Image(systemName: "xmark")
                        .lookFont(.fine, .bold)
                        .foregroundStyle(token.needsYou ? Look.needsYou : Look.muted)
                        .frame(width: 18, height: 22)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel("Remove \(token.words)")
            }
        }
        .padding(.leading, 7)
        .padding(.trailing, token.removable ? 0 : 7)
        .frame(minHeight: 22)
        .background(shape.fill(token.needsYou ? Look.needsSoft : Look.selected))
        .fixedSize()
    }
}

/// A list opened from inside the search field.
private struct LookFieldMenu: ViewModifier {
    let words: String
    let hint: String

    func body(content: Content) -> some View {
        content
            .menuStyle(.button)
            .buttonStyle(.plain)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel(words)
            .accessibilityHint(hint)
    }
}

/// The window's top row: what this is, then its parts.
struct LookToolbar<Trailing: View>: View {
    private let title: String
    private let detail: String?
    /// What follows the detail on its line.
    private let after: AnyView?
    /// What stands between the title and the parts; it is never cut, so the
    /// title gives way first.
    private let centre: AnyView?
    /// The least the title keeps beside a `centre`; all the row asks for it,
    /// so a long title never makes the rest give way.
    private let titleLeast: CGFloat
    private let trailing: Trailing
    /// Between the bar's parts.
    private let spacing: CGFloat

    init(title: String, detail: String? = nil, after: AnyView? = nil,
         centre: AnyView? = nil, titleLeast: CGFloat = 72, spacing: CGFloat = 8,
         @ViewBuilder trailing: () -> Trailing) {
        self.spacing = spacing
        self.title = title
        self.titleLeast = titleLeast
        self.detail = detail
        self.after = after
        self.centre = centre
        self.trailing = trailing()
    }

    var body: some View {
        LookGlassGroup(spacing: 8) {
            HStack(spacing: spacing) {
                VStack(alignment: .leading, spacing: 0) {
                    Text(title)
                        .lookFont(.strong, .bold)
                        .foregroundStyle(Look.text)
                        .accessibilityAddTraits(.isHeader)
                    if let detail {
                        HStack(spacing: 4) {
                            Text(detail)
                                .lookFont(.fine)
                                .foregroundStyle(Look.muted)
                            after
                        }
                    }
                }
                // Offered its room first, and cut only where everything
                // after it is already as small as it goes.
                .lineLimit(1)
                .frame(minWidth: centre == nil ? nil : titleLeast,
                       idealWidth: centre == nil ? nil : titleLeast, alignment: .leading)
                .layoutPriority(centre == nil ? 1 : 0.5)
                Spacer(minLength: 0)
                if let centre {
                    centre.fixedSize().layoutPriority(2)
                    Spacer(minLength: 0)
                    HStack(spacing: 8) { trailing }.layoutPriority(1)
                } else {
                    trailing
                }
            }
        }
        .padding(.leading, 12)
        .padding(.trailing, Look.Size.gap)
        .frame(height: Look.Size.toolbar)
    }
}
