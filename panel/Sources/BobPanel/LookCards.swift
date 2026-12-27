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
struct LookNeedsWash: View {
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
    /// False on a card that takes no keyboard: no number cap.
    var keyed = true
    /// The question it answers, where its words can be selected.
    var subject = ""
    let action: () -> Void

    @Environment(\.lookWordsSelect) private var selects
    @Environment(\.isEnabled) private var enabled
    @State private var pressing = false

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

    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
    }

    var body: some View {
        if selects { overButton } else { inButton }
    }

    private var inButton: some View {
        DecryptButton(action: action) {
            row
                .background { ground(shape) }
                .lookContrastEdge(shape)
                .lookFocusRing(shape, on: marked)
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityAddTraits(checked || marked ? .isSelected : [])
    }

    /// Words inside a button cannot be selected, so here the button is the
    /// ground behind them. A plain click on the words answers too, once the
    /// time for a second click has passed (`ColumnPress`).
    private var overButton: some View {
        row
            .background {
                DecryptButton(action: {
                    ColumnPress.settle([subject])
                    action()
                }) { ground(shape) }
                    .buttonStyle(LookBareStyle(shape: shape))
                    .accessibilityLabel([look == .filled ? LookWords.recommended : "",
                                         option.label, option.detail]
                        .filter { !$0.isEmpty }.joined(separator: ". "))
                    .accessibilityAddTraits(checked || marked ? .isSelected : [])
            }
            .lookContrastEdge(shape)
            .lookFocusRing(shape, on: marked)
            .opacity(pressing ? 0.7 : 1)
            .clickable(enabled)
    }

    private var row: some View {
        HStack(alignment: .top, spacing: 9) {
            if keyed {
                LookKeys("\(number)", onFill: look == .filled)
                    .allowsHitTesting(!selects)
            }
            VStack(alignment: .leading, spacing: 1) {
                if look == .filled {
                    Text(LookWords.recommended)
                        .lookFont(.fine, .bold)
                        .allowsHitTesting(!selects)
                }
                words(option.label, .body, .semibold, ink)
                if !option.detail.isEmpty {
                    words(option.detail, .detail, .regular,
                          look == .filled ? Look.accentInk : Look.muted)
                }
            }
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            if checked {
                Image(systemName: "checkmark")
                    .accessibilityHidden(true)
                    .lookFont(.strong)
                    .allowsHitTesting(!selects)
            }
        }
        .foregroundStyle(ink)
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .frame(minHeight: Look.Size.row)
        // As tall as its words, whatever a full column offers it.
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func words(_ text: String, _ role: LookType, _ weight: Font.Weight,
                       _ color: LookColor) -> some View {
        if selects {
            LookPressWords(text: text, size: role.size,
                           weight: weight == .semibold ? .semibold : .regular,
                           color: color, onFill: look == .filled, subject: subject,
                           onPressing: { pressing = $0 },
                           onPress: { if enabled { action() } })
        } else {
            Text(text)
                .lookFont(role, weight)
                .foregroundStyle(color)
                .fixedSize(horizontal: false, vertical: true)
        }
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

/// An answer's words where they can be selected (`ColumnText`).
private struct LookPressWords: View {
    let text: String
    let size: CGFloat
    let weight: NSFont.Weight
    let color: LookColor
    let onFill: Bool
    let subject: String
    let onPressing: (Bool) -> Void
    let onPress: () -> Void
    @Environment(\.self) private var environment

    var body: some View {
        let ink = color.color(in: environment)
        ColumnText(text: text, size: size, weight: weight, color: ink, face: .prose,
                   linkColor: onFill ? ink : nil,
                   onPress: onPress, onPressing: onPressing, pressSubject: subject)
    }
}

private struct LookKeysLeftKey: EnvironmentKey {
    static let defaultValue: (() -> Void)? = nil
}

private struct LookKeysSinceKey: EnvironmentKey {
    static let defaultValue = Date.distantPast
}

extension EnvironmentValues {
    /// Told when Escape lets go of a card's keyboard: a terminal under the
    /// card takes the caret back.
    var lookKeysLeft: (() -> Void)? {
        get { self[LookKeysLeftKey.self] }
        set { self[LookKeysLeftKey.self] = newValue }
    }
    /// A card that stayed mounted while the window was away starts its guard
    /// again from here.
    var lookKeysSince: Date {
        get { self[LookKeysSinceKey.self] }
        set { self[LookKeysSinceKey.self] = newValue }
    }
}

/// How a card that answers takes the keyboard: fresh presses only, and none
/// in the first `guardSeconds` on screen, so a key already going down when the
/// card appeared decides nothing.
struct LookCardKeys: ViewModifier {
    /// False: no keyboard stop and no ring at all.
    var keyboard: Bool
    /// The keyboard is given to the card while this is true.
    var wantsKeys: Bool
    var guardSeconds: Double
    /// False inside another card: the ring stands clear of the words, with
    /// corners that cut into none of them.
    var framed = true
    var onHold: ((Bool) -> Void)?
    var press: (KeyPress) -> KeyPress.Result

    @FocusState private var holdsKeys: Bool
    @State private var shownAt = Date()
    @Environment(\.lookKeysSince) private var keysSince
    @Environment(\.lookKeysLeft) private var keysLeft

    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: framed ? Look.Radius.card : Look.Radius.option,
                                     style: .continuous).inset(by: framed ? 0 : -3)
        // One shape with and without the keyboard: a field inside keeps its
        // caret when the keyboard comes or goes.
        content
            // The card's own keyboard stop sits behind it, not round it:
            // round it, every button inside would read as focused.
            .background {
                if keyboard {
                    Color.clear
                        .focusable()
                        .focused($holdsKeys)
                        .focusEffectDisabled()
                        .onKeyPress(phases: .down) { key($0) }
                        .accessibilityHidden(true)
                        .onAppear {
                            shownAt = Date()
                            if wantsKeys { holdsKeys = true }
                        }
                }
            }
            .lookFocusRing(shape, on: keyboard && holdsKeys)
            .simultaneousGesture(TapGesture().onEnded { holdsKeys = true },
                                 including: keyboard ? .all : .subviews)
            .onChange(of: wantsKeys) { _, now in if now, keyboard { holdsKeys = true } }
            .onChange(of: holdsKeys) { _, now in onHold?(now) }
            .onDisappear { if holdsKeys { onHold?(false) } }
    }

    private func key(_ pressed: KeyPress) -> KeyPress.Result {
        guard pressed.modifiers.intersection([.command, .control, .option]).isEmpty
        else { return .ignored }
        let early = Date().timeIntervalSince(max(shownAt, keysSince)) < guardSeconds
        let result = early ? .ignored : press(pressed)
        // Escape lets go of the keyboard where the card has no use of its own
        // for it.
        if result == .ignored && pressed.key == .escape {
            holdsKeys = false
            keysLeft?()
            return .handled
        }
        return result
    }
}

/// "pocket-weather · <card title> · waiting 4 min", the age a leaf of its own.
struct LookPlaceLine: View {
    let place: String
    /// 0 unknown: no age.
    var since: Double = 0
    /// Off while the window cannot be seen: no clock runs behind it.
    @Environment(\.agentChatterRunning) private var running

    var body: some View {
        if since > 0, !running {
            line(AskRules.waited(since: since, now: Date().timeIntervalSince1970))
        } else if since > 0 {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                line(AskRules.waited(since: since,
                                     now: context.date.timeIntervalSince1970))
            }
        } else {
            line("")
        }
    }

    private func line(_ age: String) -> some View {
        Text([place, age.isEmpty ? "" : "waiting \(age)"]
            .filter { !$0.isEmpty }.joined(separator: " · "))
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// The face, who asks and where, with what stands in the corner.
struct LookAskHead: View {
    let face: String
    let who: String
    let place: String
    var since: Double = 0
    var corner: AnyView?
    var state = LookFace.State.needsYou

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            LookFace(slug: face, state: state)
            VStack(alignment: .leading, spacing: 1) {
                Text(who)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                LookPlaceLine(place: place, since: since)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 0)
            if let corner { corner }
        }
    }
}

/// The one question card. While it holds the keyboard, 1 to 9 mark, Return
/// sends the mark or else the recommendation, O opens *Something else…* and
/// Escape lets go; a click answers at once.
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
    private let framed: Bool
    private let keyboard: Bool
    private let wantsKeys: Bool
    private let guardSeconds: Double
    private let onHold: ((Bool) -> Void)?
    private let pickByKey: ((LookOption) -> Void)?
    private let since: Double
    private let about: String
    private let corner: AnyView?
    private let below: AnyView?
    /// What a press on its answers' words is about (`ColumnPress`).
    private let subject: String
    @State private var marked: Int?

    init(face: String, who: String, place: String, question: String,
         options: [LookOption], risk: String? = nil,
         other: String = LookWords.somethingElse, chosen: String? = nil,
         focusOnAppear: Bool = false,
         pick: @escaping (LookOption) -> Void,
         writeOwn: (() -> Void)? = nil, snooze: (() -> Void)? = nil,
         framed: Bool = true, keyboard: Bool = true, wantsKeys: Bool = false,
         guardSeconds: Double = 0, onHold: ((Bool) -> Void)? = nil,
         pickByKey: ((LookOption) -> Void)? = nil, since: Double = 0,
         about: String = "", corner: AnyView? = nil, below: AnyView? = nil,
         subject: String = "") {
        self.subject = subject
        self.framed = framed
        self.keyboard = keyboard
        self.wantsKeys = wantsKeys
        self.guardSeconds = guardSeconds
        self.onHold = onHold
        self.pickByKey = pickByKey
        self.since = since
        self.about = about
        self.corner = corner
        self.below = below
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
        Group {
            if framed {
                LookCard(needsYou: true) { content }
            } else {
                content.frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .modifier(LookCardKeys(keyboard: keyboard,
                               wantsKeys: wantsKeys || focusOnAppear,
                               guardSeconds: guardSeconds, framed: framed, onHold: onHold,
                               press: key))
        .onChange(of: chosen) { _, now in if now == nil { marked = nil } }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 9) {
            LookAskHead(face: face, who: who, place: place, since: since, corner: corner)
            if !about.isEmpty {
                LookReadWords(about)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            LookReadWords(question)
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
                                     checked: chosen == option.id,
                                     keyed: keyboard, subject: subject) { pick(option) }
                }
            }
            if let below { below }
            foot
        }
    }

    /// A newer press about this question: a click on an answer's words that
    /// still waits is not sent.
    private func settled(_ act: () -> Void) {
        ColumnPress.settle([subject])
        act()
    }

    private var foot: some View {
        HStack(spacing: 6) {
            if let writeOwn {
                LookVerbButton(verb: LookVerb(id: "other", title: other, role: .quiet,
                                              action: { settled(writeOwn) }))
            }
            if let snooze {
                LookVerbButton(verb: LookVerb(id: "snooze", title: LookWords.snooze,
                                              symbol: "moon.fill", role: .quiet,
                                              action: { settled(snooze) }))
            }
            Spacer(minLength: 0)
            if keyboard {
                Text(LookWords.keysHint(options.count))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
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
            settled { (pickByKey ?? pick)(options[index]) }
            return .handled
        }
        if press.characters.lowercased() == "o", let writeOwn {
            settled(writeOwn)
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

/// Words somebody may want to copy: where `lookWordsSelect` is on they can be
/// selected and their web addresses open.
struct LookReadWords: View {
    private let words: String
    @Environment(\.lookWordsSelect) private var selects

    init(_ words: String) { self.words = words }

    var body: some View {
        if selects {
            Text(Self.linked(words)).textSelection(.enabled)
        } else {
            Text(words)
        }
    }

    static func linked(_ words: String) -> AttributedString {
        var out = AttributedString(words)
        for link in WebAddresses.find(in: words) {
            guard let range = Range(link.range, in: words),
                  let from = AttributedString.Index(range.lowerBound, within: out),
                  let to = AttributedString.Index(range.upperBound, within: out)
            else { continue }
            out[from..<to].link = link.url
        }
        return out
    }
}

private struct LookWordsSelectKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    var lookWordsSelect: Bool {
        get { self[LookWordsSelectKey.self] }
        set { self[LookWordsSelectKey.self] = newValue }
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
struct LookCaret: View {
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
    /// Puts the words away; nil draws no cross.
    private let dismiss: (() -> Void)?

    init(words: String, retry: (() -> Void)? = nil, dismiss: (() -> Void)? = nil) {
        self.words = words
        self.retry = retry
        self.dismiss = dismiss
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
            if let dismiss {
                DecryptButton(action: dismiss) {
                    Image(systemName: "xmark")
                        .accessibilityHidden(true)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .frame(width: Look.Size.small, height: Look.Size.small)
                }
                .buttonStyle(LookBareStyle(shape: Circle()))
                .accessibilityLabel("Put away")
            }
        }
        .lookFont(.body)
    }
}
