import SwiftUI

// The new look's content: solid, never glass. A hovered or selected row uses
// `text` and `muted` only, and coral words sit on `needsSoft`.

struct LookCard<Content: View>: View {
    private let needsYou: Bool
    private let content: Content

    init(needsYou: Bool = false, @ViewBuilder content: () -> Content) {
        self.needsYou = needsYou
        self.content = content()
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, Look.Size.gap)
            .background {
                ZStack(alignment: .leading) {
                    shape.fill(Look.card)
                    if needsYou {
                        LookNeedsWash().clipShape(shape)
                        Capsule().fill(Look.needsFill)
                            .frame(width: 3)
                            .padding(.vertical, 10)
                    }
                }
            }
            .lookContrastEdge(shape)
    }
}

/// The soft coral that marks a card waiting for the person.
private struct LookNeedsWash: View {
    @Environment(\.self) private var environment

    var body: some View {
        LinearGradient(colors: [Look.needsSoft.color(in: environment), .clear],
                       startPoint: .top, endPoint: .center)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

/// One answer to a question.
struct LookOption: Identifiable, Equatable {
    let id: String
    var label: String
    var detail: String
    var recommended: Bool

    init(id: String, label: String, detail: String, recommended: Bool) {
        self.id = id
        self.label = label
        self.detail = detail
        self.recommended = recommended
    }
}

/// One option with its number key. Never cut: name strong, explanation under.
struct LookOptionButton: View {
    enum Drawn { case filled, plain, chosen, steppedBack }

    let option: LookOption
    let look: Drawn
    let number: Int
    var marked = false
    var checked = false
    let action: () -> Void

    /// The first recommended option is filled; a second is drawn plain. Once
    /// one is chosen it wears a check mark and the others step back.
    static func look(of option: LookOption, in options: [LookOption],
                     chosen: String?) -> Drawn {
        let filled = options.first { $0.recommended }?.id == option.id
        guard let chosen else { return filled ? .filled : .plain }
        if chosen != option.id { return .steppedBack }
        return filled ? .filled : .chosen
    }

    private var ink: LookColor {
        switch look {
        case .filled: return Look.accentInk
        case .plain, .chosen: return Look.text
        case .steppedBack: return Look.muted
        }
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        DecryptButton(action: action) {
            HStack(alignment: .top, spacing: 9) {
                LookKeys("\(number)", onFill: look == .filled)
                VStack(alignment: .leading, spacing: 1) {
                    if look == .filled {
                        Text(LookWords.recommended)
                            .lookFont(.fine, .bold)
                    }
                    Text(option.label)
                        .lookFont(.body, .semibold)
                        .fixedSize(horizontal: false, vertical: true)
                    if !option.detail.isEmpty {
                        Text(option.detail)
                            .lookFont(.detail)
                            .foregroundStyle(look == .filled ? Look.accentInk : Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, alignment: .leading)
                if checked {
                    Image(systemName: "checkmark")
                        .accessibilityHidden(true)
                        .lookFont(.strong)
                }
            }
            .foregroundStyle(ink)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(minHeight: Look.Size.row)
            .background { ground(shape) }
            .lookContrastEdge(shape)
            .lookFocusRing(shape, on: marked)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityAddTraits(checked || marked ? .isSelected : [])
    }

    @ViewBuilder
    private func ground(_ shape: RoundedRectangle) -> some View {
        switch look {
        case .filled: shape.fill(Look.accent)
        case .plain: shape.fill(Look.raised)
        case .chosen: shape.fill(Look.accentSoft)
        case .steppedBack: shape.strokeBorder(Look.line, lineWidth: 1)
        }
    }
}

/// The one question card. While it holds the keyboard, 1 to 9 mark, Return
/// sends the mark or else the recommendation, and O opens *Something else…*;
/// a click answers at once.
struct LookQuestionCard: View {
    private let face: String
    private let who: String
    private let place: String
    private let question: String
    private let options: [LookOption]
    private let risk: String?
    private let other: String
    private let chosen: String?
    private let focusOnAppear: Bool
    private let pick: (LookOption) -> Void
    private let writeOwn: (() -> Void)?
    private let snooze: (() -> Void)?
    @State private var marked: Int?
    @FocusState private var holdsKeys: Bool

    init(face: String, who: String, place: String, question: String,
         options: [LookOption], risk: String? = nil,
         other: String = LookWords.somethingElse, chosen: String? = nil,
         focusOnAppear: Bool = false,
         pick: @escaping (LookOption) -> Void,
         writeOwn: (() -> Void)? = nil, snooze: (() -> Void)? = nil) {
        self.face = face
        self.who = who
        self.place = place
        self.question = question
        self.options = options
        self.risk = risk
        self.other = other
        self.chosen = chosen
        self.focusOnAppear = focusOnAppear
        self.pick = pick
        self.writeOwn = writeOwn
        self.snooze = snooze
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        LookCard(needsYou: true) {
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 8) {
                    LookFace(slug: face, state: .needsYou)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(who)
                            .lookFont(.body, .semibold)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(place)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                }
                Text(question)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if let risk {
                    LookTag(words: risk, symbol: "exclamationmark.triangle.fill", tone: .warning)
                }
                VStack(spacing: 6) {
                    ForEach(Array(options.enumerated()), id: \.element.id) { index, option in
                        LookOptionButton(option: option,
                                         look: LookOptionButton.look(of: option, in: options,
                                                                     chosen: chosen),
                                         number: index + 1,
                                         marked: chosen == nil && marked == index,
                                         checked: chosen == option.id) { pick(option) }
                    }
                }
                foot
            }
        }
        // The card's own keyboard stop sits behind it, not round it: round
        // it, every button inside would read as focused and draw a ring.
        .background {
            Color.clear
                .focusable()
                .focused($holdsKeys)
                .focusEffectDisabled()
                .onKeyPress(phases: .down) { key($0) }
                .accessibilityHidden(true)
        }
        .lookFocusRing(shape, on: holdsKeys)
        .simultaneousGesture(TapGesture().onEnded { holdsKeys = true })
        .onAppear { if focusOnAppear { holdsKeys = true } }
        .onChange(of: chosen) { _, now in if now == nil { marked = nil } }
    }

    private var foot: some View {
        HStack(spacing: 6) {
            if let writeOwn {
                LookVerbButton(verb: LookVerb(id: "other", title: other, role: .quiet,
                                              action: writeOwn))
            }
            if let snooze {
                LookVerbButton(verb: LookVerb(id: "snooze", title: LookWords.snooze,
                                              symbol: "moon.fill", role: .quiet,
                                              action: snooze))
            }
            Spacer(minLength: 0)
            Text(LookWords.keysHint(options.count))
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
        }
    }

    private func key(_ press: KeyPress) -> KeyPress.Result {
        guard press.modifiers.intersection([.command, .control, .option]).isEmpty
        else { return .ignored }
        if press.key == .return {
            guard chosen == nil,
                  let index = LookDesk.toSend(marked: marked,
                                              recommended: options.firstIndex { $0.recommended }),
                  options.indices.contains(index) else { return .ignored }
            pick(options[index])
            return .handled
        }
        if press.characters.lowercased() == "o", let writeOwn {
            writeOwn()
            return .handled
        }
        guard chosen == nil, let character = press.characters.first,
              let index = LookDesk.mark(character, count: options.count) else { return .ignored }
        marked = index
        return .handled
    }
}

/// A page with nothing on it: what is missing and what to do.
struct LookEmptyPage: View {
    private let symbol: String
    private let title: String
    private let detail: String
    private let verb: LookVerb?

    init(symbol: String, title: String, detail: String, verb: LookVerb? = nil) {
        self.symbol = symbol
        self.title = title
        self.detail = detail
        self.verb = verb
    }

    var body: some View {
        VStack(spacing: 8) {
            LookStateMark(symbol: symbol, ink: Look.accent, ground: Look.raised)
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(detail)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if let verb {
                LookVerbButton(verb: verb, size: .large)
                    .padding(.top, Look.Size.gap)
            }
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, Look.Size.edge)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

/// The picture at the head of an empty or failed page.
private struct LookStateMark: View {
    let symbol: String
    let ink: LookColor
    let ground: LookColor

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.icon, style: .continuous)
        Image(systemName: symbol)
            .accessibilityHidden(true)
            .lookFont(.headline, .regular)
            .foregroundStyle(ink)
            .frame(width: 52, height: 52)
            .background(shape.fill(ground))
            .lookContrastEdge(shape)
    }
}

private struct LookOnScreenKey: EnvironmentKey {
    static let defaultValue = true
}

extension EnvironmentValues {
    /// False while the window holding these parts cannot be seen.
    var lookOnScreen: Bool {
        get { self[LookOnScreenKey.self] }
        set { self[LookOnScreenKey.self] = newValue }
    }
}

/// A sentence saying what is coming, and a caret. Never a spinner.
struct LookLoading: View {
    private let words: String

    init(_ words: String) {
        self.words = words
    }

    var body: some View {
        HStack(spacing: 4) {
            Text(words)
                .lookFont(.body)
                .foregroundStyle(Look.text)
            LookCaret()
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }
}

/// Blinks only while its window is visible; still under Reduce Motion.
private struct LookCaret: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.lookOnScreen) private var onScreen
    /// Blinks from when it appeared, so it starts lit.
    @State private var since = Date()

    var body: some View {
        Group {
            if reduceMotion || !onScreen {
                bar
            } else {
                TimelineView(.periodic(from: since, by: 0.6)) { context in
                    bar.opacity(Int((context.date.timeIntervalSince(since) / 0.6).rounded()) % 2 == 0
                                ? 1 : 0)
                }
            }
        }
        .accessibilityHidden(true)
    }

    private var bar: some View {
        Rectangle().fill(Look.accent).frame(width: 7, height: 15)
    }
}

/// "… did not load", why, and Try again.
struct LookFailed: View {
    private let title: String
    private let detail: String
    private let retry: (() -> Void)?
    private let openLog: (() -> Void)?

    init(title: String, detail: String, retry: (() -> Void)? = nil,
         openLog: (() -> Void)? = nil) {
        self.title = title
        self.detail = detail
        self.retry = retry
        self.openLog = openLog
    }

    var body: some View {
        VStack(spacing: 8) {
            LookStateMark(symbol: "exclamationmark.triangle.fill", ink: Look.warning,
                          ground: Look.warningSoft)
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(detail)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: Look.Size.gap) {
                if let retry {
                    LookVerbButton(verb: LookVerb(id: "retry", title: LookWords.tryAgain,
                                                  symbol: "arrow.clockwise", role: .main,
                                                  action: retry), size: .large)
                }
                if let openLog {
                    LookVerbButton(verb: LookVerb(id: "log", title: LookWords.openLog,
                                                  role: .quiet, action: openLog), size: .large)
                }
            }
            .padding(.top, 4)
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, Look.Size.edge)
        .frame(maxWidth: .infinity)
    }
}

/// The daemon's own words beside the pressed button, with Try again only
/// where `RefusalRecovery.move` offers it (the caller passes nil otherwise).
struct LookRefused: View {
    private let words: String
    private let retry: (() -> Void)?

    init(words: String, retry: (() -> Void)? = nil) {
        self.words = words
        self.retry = retry
    }

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "hand.raised.fill")
                .accessibilityHidden(true)
                .foregroundStyle(Look.warning)
            Text(words)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            if let retry {
                LookVerbButton(verb: LookVerb(id: "retry", title: LookWords.tryAgain,
                                              role: .plain, action: retry))
            }
        }
        .lookFont(.body)
    }
}
