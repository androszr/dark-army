import SwiftUI

// The new look's two bars. Each keeps a short list of states instead of a new
// design on every screen. Only the bars' parts are glass; a title is plain
// words over a fade of the canvas.

/// What stands at the top bar's leading edge.
enum LookTopLead {
    case menu(() -> Void)
    /// The mask while the Menu is open: ringed, and a press closes it.
    case menuOpen(() -> Void)
    case back(() -> Void)
    case close(() -> Void)
}

/// The face at the bar's leading end: who this screen talks to. A button
/// only where it opens something (`action`).
struct LookTopFace {
    var slug: String
    var state: LookFace.State
    var action: (() -> Void)?
    /// What VoiceOver says instead of the name and state.
    var spoken: String?
    /// VoiceOver's up (`true`) and down: the next one along.
    var adjust: ((Bool) -> Void)?

    init(slug: String, state: LookFace.State, spoken: String? = nil,
         adjust: ((Bool) -> Void)? = nil, action: (() -> Void)? = nil) {
        self.slug = slug
        self.state = state
        self.spoken = spoken
        self.adjust = adjust
        self.action = action
    }
}

private struct LookFaceSpoken: ViewModifier {
    let spoken: String?
    let adjust: ((Bool) -> Void)?

    @ViewBuilder
    func body(content: Content) -> some View {
        if let spoken, let adjust {
            content
                .accessibilityLabel(spoken)
                .accessibilityAdjustableAction { adjust($0 == .increment) }
        } else {
            content
        }
    }
}

/// The one thing the top bar says about the fleet.
struct LookPill {
    enum Kind: Equatable {
        case needsYou(Int), clear, notSent(Int), away, notAnswering(String)
    }

    var kind: Kind
    /// What VoiceOver says instead of the words, where it says more.
    var spoken: String?
    let action: () -> Void

    init(kind: Kind, spoken: String? = nil, action: @escaping () -> Void) {
        self.kind = kind
        self.spoken = spoken
        self.action = action
    }

    var words: String {
        switch kind {
        case .needsYou(let count):
            if count <= 0 { return "All clear" }
            return count == 1 ? "1 needs you" : "\(count) need you"
        case .clear: return "All clear"
        case .notSent(let count): return "\(count) not sent"
        case .away: return "Away, connected"
        case .notAnswering(let since): return since
        }
    }

    var symbol: String {
        switch kind {
        case .needsYou(let count): return count > 0 ? "hand.raised.fill" : "checkmark.circle.fill"
        case .clear: return "checkmark.circle.fill"
        case .notSent: return "paperplane.fill"
        case .away: return "antenna.radiowaves.left.and.right"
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
        case .clear, .away: return Look.accent
        case .notSent, .notAnswering: return Look.warning
        }
    }
}

struct LookPillView: View {
    let pill: LookPill

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.round / 2, style: .continuous)
        DecryptButton(action: pill.action) {
            HStack(spacing: 8) {
                Image(systemName: pill.symbol)
                    .foregroundStyle(pill.symbolInk)
                    .accessibilityHidden(true)
                Text(pill.words)
                    .fixedSize(horizontal: false, vertical: true)
                    .foregroundStyle(pill.tint == .needsYou ? Look.needsFillInk : Look.text)
            }
            .lookFont(.detail, .semibold)
            .padding(.horizontal, 17)
            .padding(.vertical, 4)
            .frame(minWidth: Look.Size.target, minHeight: Look.Size.round)
            .contentShape(shape)
            .lookGlass(in: shape, tint: pill.tint, interactive: true)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(pill.spoken ?? pill.words)
    }
}

/// A round glass button's description.
struct LookBarButton: Identifiable {
    let id: String
    var symbol: String
    var label: String
    /// Words on a capsule in place of the glyph.
    var words: String?
    var disabled = false
    let action: () -> Void
    /// With entries the button opens a menu of them instead of acting.
    var menu: [LookVerb]

    init(id: String, symbol: String, label: String, words: String? = nil,
         disabled: Bool = false, menu: [LookVerb] = [],
         action: @escaping () -> Void = {}) {
        self.words = words
        self.disabled = disabled
        self.id = id
        self.symbol = symbol
        self.label = label
        self.action = action
        self.menu = menu
    }
}

/// The face of a round bar button: a glyph, or Dark Army's mark.
struct LookRoundFace: View {
    /// Nil draws the mark.
    let symbol: String?
    /// An accent ring, drawn under the glass effect's own content so the
    /// glass never covers it.
    var ringed = false

    var body: some View {
        Group {
            if let symbol {
                Image(systemName: symbol)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .accessibilityHidden(true)
            } else {
                BrandMark(size: 30)
            }
        }
        .padding(6)
        .frame(minWidth: Look.Size.round, minHeight: Look.Size.round)
        .contentShape(Circle())
        .overlay {
            if ringed {
                Circle().strokeBorder(Look.accent, lineWidth: 2)
                    .allowsHitTesting(false)
            }
        }
        .lookGlass(in: Circle(), interactive: true)
    }
}

struct LookRoundButton: View {
    let symbol: String?
    let label: String
    var ringed = false
    let action: () -> Void

    var body: some View {
        DecryptButton(action: action) {
            LookRoundFace(symbol: symbol, ringed: ringed)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The canvas behind a bar, so words scrolling under it do not fight the
/// bar's own. Under the top bar it is opaque to the bar's bottom edge and
/// fades outside it; under the bottom bar it is a soft fade, for the glass to
/// lie over.
struct LookFade: View {
    let fromTop: Bool
    @Environment(\.self) private var environment

    var body: some View {
        let canvas = Look.canvas.color(in: environment)
        Group {
            if fromTop {
                Rectangle()
                    .fill(canvas)
                    .ignoresSafeArea()
                    .overlay(alignment: .bottom) {
                        LinearGradient(colors: [canvas, canvas.opacity(0)],
                                       startPoint: .top, endPoint: .bottom)
                            .frame(height: LookTopBar.fadeTail)
                            .offset(y: LookTopBar.fadeTail)
                    }
            } else {
                LinearGradient(stops: [.init(color: canvas, location: 0),
                                       .init(color: canvas.opacity(0.95), location: 0.8),
                                       .init(color: canvas.opacity(0), location: 1)],
                               startPoint: .bottom, endPoint: .top)
                    .ignoresSafeArea()
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

struct LookTopBar: View {
    static let verticalPadding: CGFloat = 4
    /// How far the fade hangs under the bar. The page starts that far down
    /// (`lookBars`), so the fade never lies on its first line.
    static let fadeTail: CGFloat = Look.Size.gap

    private let lead: LookTopLead?
    private let title: String?
    private let detail: String?
    private let pill: LookPill?
    private let buttons: [LookBarButton]
    private let face: LookTopFace?
    private let menu: [LookVerb]
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    init(lead: LookTopLead?, title: String? = nil, detail: String? = nil,
         pill: LookPill? = nil, buttons: [LookBarButton] = [], face: LookTopFace? = nil,
         menu: [LookVerb] = []) {
        self.face = face
        self.lead = lead
        self.title = title
        self.detail = detail
        self.pill = pill
        self.buttons = buttons
        self.menu = menu
    }

    private var stacked: Bool { dynamicTypeSize.isAccessibilitySize }

    var body: some View {
        LookGlassGroup(spacing: 8) {
            if face == nil || stacked {
                rows(pillUnder: stacked)
            } else {
                // A face's name never breaks inside a word: where name, state
                // and label do not fit one row, the label goes under.
                ViewThatFits(in: .horizontal) {
                    rows(pillUnder: false, oneLine: true)
                    rows(pillUnder: true)
                }
            }
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, Self.verticalPadding)
    }

    /// A face's row puts its own gaps in; the plain bar's stack does.
    private var gap: CGFloat { face == nil ? 0 : 6 }

    private func rows(pillUnder: Bool, oneLine: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            // A face's row spaces itself: the empty spacer would add the
            // row's gap a second time, and padding the spacer instead would
            // cost it its place behind the name.
            HStack(spacing: face == nil ? 10 : 0) {
                leadButton
                    .padding(.trailing, gap)
                if let face {
                    faceHeading(face)
                        .fixedSize(horizontal: oneLine, vertical: false)
                } else {
                    heading
                }
                Spacer(minLength: 0)
                if !pillUnder, let pill {
                    // Whole on the one row: a squeezed label wraps into a
                    // tall column instead.
                    LookPillView(pill: pill)
                        .fixedSize(horizontal: oneLine, vertical: false)
                        .padding(.leading, gap)
                }
                ForEach(buttons) { button in
                    Group {
                        if let words = button.words {
                            wordsButton(words, button)
                        } else if button.menu.isEmpty {
                            LookRoundButton(symbol: button.symbol, label: button.label,
                                            action: button.action)
                        } else {
                            menuButton(button)
                        }
                    }
                    .padding(.leading, gap)
                }
                if !menu.isEmpty { LookMoreMenu(more: menu, round: true).padding(.leading, gap) }
            }
            if pillUnder, let pill { LookPillView(pill: pill) }
        }
    }

    /// The same round face, opening a menu.
    private func menuButton(_ button: LookBarButton) -> some View {
        Menu {
            ForEach(button.menu) { verb in
                DecryptButton(role: verb.role == .destructive ? .destructive : nil,
                              action: verb.action) {
                    Label(verb.title, systemImage: verb.symbol ?? "circle")
                }
                .accessibilityLabel(verb.spoken ?? verb.title)
            }
        } label: {
            LookRoundFace(symbol: button.symbol)
        }
        .buttonStyle(.plain)
        .accessibilityLabel(button.label)
    }

    private func wordsButton(_ words: String, _ button: LookBarButton) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.round / 2, style: .continuous)
        return DecryptButton(action: button.action) {
            Text(words)
                .lookFont(.detail, .semibold)
                .foregroundStyle(button.disabled ? Look.muted : Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 17)
                .frame(minHeight: Look.Size.round)
                .contentShape(shape)
                .lookGlass(in: shape, interactive: !button.disabled)
        }
        .buttonStyle(.plain)
        .disabled(button.disabled)
        .accessibilityLabel(button.label)
    }

    /// Face, name and state on one glass capsule.
    @ViewBuilder
    private func faceHeading(_ face: LookTopFace) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Size.round / 2, style: .continuous)
        let drawn = HStack(spacing: 8) {
            LookFace(slug: face.slug, state: face.state, size: 32)
            heading
        }
        .padding(.leading, 5)
        .padding(.trailing, 14)
        .padding(.vertical, 2)
        .frame(minHeight: Look.Size.round)
        .contentShape(shape)
        .lookGlass(in: shape, interactive: face.action != nil)
        if let action = face.action {
            DecryptButton(action: action) { drawn }
                .buttonStyle(.plain)
                .accessibilityHint("Choose a lead")
                .modifier(LookFaceSpoken(spoken: face.spoken, adjust: face.adjust))
        } else {
            drawn.accessibilityElement(children: .combine)
        }
    }

    @ViewBuilder
    private var leadButton: some View {
        switch lead {
        case nil:
            EmptyView()
        case .menu(let action):
            LookRoundButton(symbol: nil, label: "Menu", action: action)
        case .menuOpen(let action):
            LookRoundButton(symbol: nil, label: "Close the Menu", ringed: true,
                            action: action)
        case .back(let action):
            LookRoundButton(symbol: "chevron.left", label: "Back", action: action)
        case .close(let action):
            LookRoundButton(symbol: "xmark", label: "Close", action: action)
        }
    }

    @ViewBuilder
    private var heading: some View {
        if title != nil || detail != nil {
            VStack(alignment: .leading, spacing: 0) {
                if let title {
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                }
                if let detail {
                    Text(detail)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// What the action bar holds.
enum LookBarState {
    case verbs(main: LookVerb?, second: LookVerb? = nil, more: [LookVerb] = [])
    case holding(words: String, since: Date, undo: () -> Void)
    case waiting(words: String, symbol: String? = nil, detail: String = "",
                 verb: LookVerb? = nil, more: [LookVerb] = [])
    case refused(words: String, retry: LookVerb? = nil, detail: String = "",
                 verb: LookVerb? = nil, more: [LookVerb] = [])
    case answers([LookOption], chosen: String?, pick: (LookOption) -> Void,
                 writeOwn: (() -> Void)? = nil)
    case write(LookWriteBar)

    /// Which state this is, for the fade between two of them.
    var kind: String {
        switch self {
        case .verbs: return "verbs"
        case .holding: return "holding"
        case .waiting: return "waiting"
        case .refused: return "refused"
        case .answers: return "answers"
        case .write: return "write"
        }
    }
}

/// The floating glass shell the action bar, and later the message field,
/// stand in. It keeps its place whatever it holds.
struct LookBarShell<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        content
            .frame(maxWidth: .infinity)
            .padding(9)
            .lookGlass(in: RoundedRectangle(cornerRadius: Look.Radius.bar, style: .continuous))
            .lookProbe("bar")
            .padding(.horizontal, 14)
            .padding(.bottom, 4)
    }
}

/// A bar's content at its own height, scrolling once it is taller than the
/// bar may be.
private struct LookBarScroll<Content: View>: View {
    private static var tallest: CGFloat { 420 }
    /// What stays free above a bar on a short screen: the top bar, the card's
    /// state and a three-line question, so the answers never open over it.
    private static var above: CGFloat { 384 }
    /// Two answers' worth, however short the screen.
    private static var shortest: CGFloat { 160 }
    @ViewBuilder let content: Content
    @State private var height: CGFloat = 0
    /// Where the bar ends in the window. The bar hangs from its bottom edge,
    /// so its own height never moves this.
    @State private var bottom: CGFloat?

    private var most: CGFloat {
        guard let bottom else { return Self.tallest }
        return min(Self.tallest, max(Self.shortest, bottom - Self.above))
    }

    var body: some View {
        ScrollView {
            content
                .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { height = $0 }
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(height: height > 0 ? min(height, most) : nil)
        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).maxY } action: { bottom = $0 }
    }
}

struct LookActionBar: View {
    private let state: LookBarState
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(state: LookBarState) {
        self.state = state
    }

    var body: some View {
        LookBarShell {
            content
                .transition(.opacity)
                .animation(Motion.animation(.easeInOut(duration: 0.2), reduced: reduceMotion),
                           value: state.kind)
        }
    }

    @ViewBuilder
    private var content: some View {
        switch state {
        case .verbs(let main, let second, let more):
            verbs(main: main, second: second, more: more)
        case .holding(let words, let since, let undo):
            LookUndoBar(words: words, since: since, undo: undo)
        case .waiting(let words, let symbol, let detail, let verb, let more):
            VStack(spacing: 8) {
                HStack(spacing: 8) {
                    VStack(spacing: 2) {
                        line(words: words, symbol: symbol, ink: Look.text)
                        note(detail)
                    }
                    if !more.isEmpty { LookMoreMenu(more: more) }
                }
                .frame(minHeight: Look.Size.main)
                if let verb { LookVerbButton(verb: verb, wide: true) }
            }
        case .refused(let words, let retry, let detail, let verb, let more):
            VStack(spacing: 8) {
                HStack(spacing: 8) {
                    VStack(spacing: 2) {
                        line(words: words, symbol: "exclamationmark.triangle.fill",
                             ink: Look.warning)
                        note(detail)
                    }
                    if !more.isEmpty { LookMoreMenu(more: more) }
                }
                .frame(minHeight: Look.Size.main)
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                    if let retry { LookVerbButton(verb: retry, wide: true) }
                    if let verb { LookVerbButton(verb: verb, wide: retry == nil) }
                }
            }
        case .write(let field):
            field
        case .answers(let options, let chosen, let pick, let writeOwn):
            LookBarScroll {
            VStack(spacing: 8) {
                ForEach(options) { option in
                    LookOptionButton(option: option,
                                     look: LookOptionButton.look(of: option, in: options,
                                                                 chosen: chosen),
                                     checked: chosen == option.id) { pick(option) }
                }
                if let writeOwn {
                    LookOptionButton(option: LookOption(id: "other",
                                                        label: "Something else\u{2026}",
                                                        detail: "", recommended: false),
                                     look: .plain, action: writeOwn)
                }
            }
            }
        }
    }

    @ViewBuilder
    private func note(_ detail: String) -> some View {
        if !detail.isEmpty {
            Text(detail)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
                .textSelection(.enabled)
        }
    }

    private func line(words: String, symbol: String?, ink: LookColor) -> some View {
        HStack(spacing: 8) {
            // At the largest sizes the glyph would take the words' width.
            if let symbol, !dynamicTypeSize.isAccessibilitySize {
                Image(systemName: symbol)
                    .accessibilityHidden(true)
            }
            Text(words)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .lookFont(.strong)
        .foregroundStyle(ink)
        .padding(.horizontal, 8)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }

    /// The main verb fills the width; a second one sits beside it, and under
    /// it at the largest text sizes; the rest wait behind one round button.
    private func verbs(main: LookVerb?, second: LookVerb?, more: [LookVerb]) -> some View {
        HStack(alignment: .bottom, spacing: 8) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                if let main { LookVerbButton(verb: main, wide: true) }
                if let second { LookVerbButton(verb: second, wide: main == nil) }
            }
            .frame(maxWidth: .infinity)
            if !more.isEmpty { LookMoreMenu(more: more) }
        }
    }
}

/// The round "More" button and its menu, in a bar or in the top bar. One list
/// for both.
struct LookMoreMenu: View {
    let more: [LookVerb]
    var round = false

    var body: some View {
        Menu {
            ForEach(more) { verb in
                DecryptButton(role: verb.role == .destructive ? .destructive : nil,
                              action: verb.action) {
                    Label(verb.title, systemImage: verb.symbol ?? "circle")
                }
                .accessibilityLabel(verb.spoken ?? verb.title)
            }
        } label: {
            if round {
                LookRoundFace(symbol: "ellipsis")
            } else {
                Image(systemName: "ellipsis")
                    .accessibilityHidden(true)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .frame(minWidth: Look.Size.main, minHeight: Look.Size.main)
                    .background(Circle().fill(Look.glassFill))
                    .lookContrastEdge(Circle())
                    .contentShape(Circle())
            }
        }
        .lookProbe("button")
        .accessibilityLabel("More")
    }
}

extension View {
    /// The page's two bars, as safe-area insets over its scrolling content.
    func lookBars<Top: View, Bottom: View>(@ViewBuilder top: () -> Top,
                                           @ViewBuilder bottom: () -> Bottom) -> some View {
        let topBar = top()
        let bottomBar = bottom()
        let topped = safeAreaInset(edge: .top, spacing: LookTopBar.fadeTail) {
            topBar.background(LookFade(fromTop: true))
        }
        // No bottom bar, no bottom fade: an empty inset lays the fade over
        // the whole page.
        return Group {
            if Bottom.self == EmptyView.self {
                topped
            } else {
                topped.safeAreaInset(edge: .bottom, spacing: 0) {
                    bottomBar.background(LookFade(fromTop: false))
                }
            }
        }
    }
}
