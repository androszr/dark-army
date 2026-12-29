import AppKit
import SwiftUI

// Taking a press back, and asking before one that cannot be taken back.

/// Writes a quit must not overtake: a held press is sent as the panel goes,
/// and `terminate` in the same turn would end the process before it left.
@MainActor
enum LastSends {
    private(set) static var count = 0
    /// Under `PanelExit.backstopSeconds`, so a quit still wins its own exit.
    nonisolated static let limit: TimeInterval = 0.7

    static func run(_ send: @escaping @MainActor () async -> Void) {
        count += 1
        Task { @MainActor in
            await send()
            count -= 1
        }
    }

    /// `then`, at once when nothing is on the wire, else when the last one
    /// has answered or `limit` has passed.
    static func settle(within limit: TimeInterval = limit,
                       then: @escaping @MainActor () -> Void) {
        guard count > 0 else {
            then()
            return
        }
        Task { @MainActor in
            let deadline = Date().addingTimeInterval(limit)
            while count > 0, Date() < deadline {
                try? await Task.sleep(nanoseconds: 20_000_000)
            }
            then()
        }
    }
}

/// The one held press: it waits five seconds with Undo, then is sent. The
/// window's one instance is `shared`; hiding the panel and quitting flush it.
@MainActor
final class LookPresses: ObservableObject {
    struct Press: Identifiable, Equatable {
        let id: String
        let words: String
        let since: Date
    }

    static let shared = LookPresses()

    /// The window that draws the toast: "" the main one, else Settings, Checks
    /// or Flags while it has the keyboard.
    @Published var toastHost = ""
    static let settingsHost = "settings"

    @Published private(set) var current: Press?
    let seconds: Double
    private let count: (UndoAction) -> Void
    private var held: (action: UndoAction?, send: @MainActor () -> Void,
                       onDrop: (@MainActor () -> Void)?)?
    private var wait: Task<Void, Never>?

    init(seconds: Double = BoardUndoOffer.seconds,
         count: @escaping @MainActor (UndoAction) -> Void = { PanelUsage.shared.undoPressed($0) }) {
        self.seconds = seconds
        self.count = count
    }

    /// Holds `send` for the wait. A press about to expire goes at once, with
    /// no Undo; a different press sends the first at once, because only one
    /// Undo can be seen. The same id pressed again is a change of mind: the
    /// held one is dropped unsent and the new one takes its place. So an id
    /// names both the subject and the action. `counts` is what a taken-back
    /// press is counted as; nil (a sample) counts nothing. `onDrop` runs
    /// when the held press is dropped unsent, never for one that went.
    func press(id: String, words: String, counts: UndoAction?,
               expiresIn: TimeInterval? = nil, onDrop: (@MainActor () -> Void)? = nil,
               send: @escaping @MainActor () -> Void) {
        if current?.id == id {
            dropUnsent()
        } else {
            flush()
        }
        let delay = LookRules.undoWait(expiresIn: expiresIn, seconds: seconds)
        guard delay > 0 else {
            send()
            return
        }
        current = Press(id: id, words: words, since: Date())
        held = (counts, send, onDrop)
        wait = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.flush()
        }
    }

    /// Dropped unsent with nothing counted: another route made the choice.
    func discard() {
        guard current != nil else { return }
        dropUnsent()
    }

    /// The held press is dropped unsent.
    func undo() {
        let action = held?.action
        guard current != nil else { return }
        dropUnsent()
        if let action { count(action) }
    }

    /// Sends what is held now.
    func flush() {
        let send = held?.send
        drop()
        send?()
    }

    private func dropUnsent() {
        let dropped = held?.onDrop
        drop()
        dropped?()
    }

    private func drop() {
        wait?.cancel()
        wait = nil
        held = nil
        current = nil
    }
}

/// One ⌘-key for as long as this view is in a window. An AppKit view rather
/// than a SwiftUI shortcut, so it can hand the key back (a text field's own
/// ⌘Z) by answering false.
struct LookChord: NSViewRepresentable {
    let character: String
    /// False where a field with nothing in it does not count as typing.
    var emptyFieldIsTyping = true
    /// True when the key was taken. `typing` is whether a field holds it.
    let press: (_ typing: Bool) -> Bool

    final class KeyView: NSView {
        var character = ""
        var press: (Bool) -> Bool = { _ in false }

        var emptyFieldIsTyping = true

        /// Whether a field holds the key.
        private var typing: Bool {
            guard let field = window?.firstResponder as? NSText else { return false }
            return emptyFieldIsTyping || !field.string.isEmpty
        }

        override func performKeyEquivalent(with event: NSEvent) -> Bool {
            let chord = event.modifierFlags.intersection([.command, .shift, .option, .control])
            if chord == .command,
               event.charactersIgnoringModifiers?.lowercased() == character,
               press(typing) {
                return true
            }
            return super.performKeyEquivalent(with: event)
        }
    }

    func makeNSView(context: Context) -> KeyView { KeyView() }

    func updateNSView(_ view: KeyView, context: Context) {
        view.character = character
        view.press = press
        view.emptyFieldIsTyping = emptyFieldIsTyping
    }
}

/// What is about to happen, how long is left, and Undo.
struct LookUndoToast: View {
    private let press: LookPresses.Press
    private let seconds: Double
    private let undo: () -> Void
    private let emptyFieldUndoes: Bool

    /// False where the window binds ⌘Z itself, over every held press.
    private let bindsKey: Bool

    /// `emptyFieldUndoes`: ⌘Z presses Undo from a field with nothing typed,
    /// for a window whose caret rests in its search box.
    init(press: LookPresses.Press, seconds: Double = BoardUndoOffer.seconds,
         emptyFieldUndoes: Bool = false, bindsKey: Bool = true,
         undo: @escaping () -> Void) {
        self.emptyFieldUndoes = emptyFieldUndoes
        self.press = press
        self.seconds = seconds
        self.bindsKey = bindsKey
        self.undo = undo
    }

    var body: some View {
        let shape = Capsule(style: .continuous)
        HStack(spacing: Look.Size.gap) {
            Image(systemName: "checkmark.circle.fill")
                .accessibilityHidden(true)
                .foregroundStyle(Look.accent)
            TimelineView(.periodic(from: press.since, by: 1)) { context in
                countdown(left: LookRules.undoLeft(since: press.since, now: context.date,
                                                   seconds: seconds))
            }
        }
        .lookFont(.body, .semibold)
        .padding(.leading, 14)
        .padding(.trailing, 6)
        .frame(minHeight: Look.Size.toast)
        .lookGlass(in: shape)
        .fixedSize()
        .background {
            if bindsKey {
                LookChord(character: "z", emptyFieldIsTyping: !emptyFieldUndoes) { typing in
                    guard LookDesk.undoTakesCommandZ(typing: typing) else { return false }
                    undo()
                    return true
                }
            }
        }
    }

    private func countdown(left: Int) -> some View {
        let shape = Capsule(style: .continuous)
        return HStack(spacing: Look.Size.gap) {
            VStack(alignment: .leading, spacing: 0) {
                Text(press.words)
                    .foregroundStyle(Look.text)
                Text(LookWords.undoLeft(left))
                    .lookFont(.fine)
                    .monospacedDigit()
                    .foregroundStyle(Look.muted)
            }
            .accessibilityElement(children: .combine)
            DecryptButton(action: undo) {
                HStack(spacing: 6) {
                    Text(LookWords.undo)
                        .foregroundStyle(Look.accent)
                    LookKeys("⌘Z")
                    Circle()
                        .trim(from: 0, to: seconds > 0 ? min(Double(left) / seconds, 1) : 0)
                        .stroke(Look.accent, style: StrokeStyle(lineWidth: 2, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                        .frame(width: 12, height: 12)
                        .accessibilityHidden(true)
                }
                .padding(.horizontal, 10)
                .frame(minHeight: Look.Size.control)
                .background(shape.fill(Look.accentSoft))
            }
            .buttonStyle(LookBareStyle(shape: shape))
            .accessibilityLabel(LookWords.undo)
            .accessibilityHint("Takes the press back before it is sent")
        }
    }
}

/// One question before something that cannot be taken back.
struct LookAsk: Identifiable {
    let id: String
    var title: String
    var detail: String
    var act: String
    var keep: String
    var perform: () -> Void
}

/// The question itself: the pop-up's content, and what the New look page
/// draws still.
struct LookAskCard: View {
    let ask: LookAsk
    /// False once the question was answered. The pop-up still takes keys
    /// while it fades, and a second Return must not act again.
    var open: () -> Bool = { true }
    let close: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .accessibilityHidden(true)
                    .foregroundStyle(Look.danger)
                Text(ask.title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
            }
            Text(ask.detail)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                LookVerbButton(verb: LookVerb(id: "keep", title: ask.keep, role: .main,
                                              key: "esc", action: close))
                LookVerbButton(verb: LookVerb(id: "act", title: ask.act, role: .destructive,
                                              key: "↩") { act() })
                    .accessibilityHint("Cannot be taken back")
            }
            // Neither verb wraps; the card grows instead.
            .fixedSize()
            .frame(maxWidth: .infinity, alignment: .trailing)
            .padding(.top, 6)
        }
        .padding(14)
        .frame(width: 340)
    }

    func act() {
        guard open() else { return }
        close()
        ask.perform()
    }
}

/// The pop-up holds the keyboard. Return answers only a fresh press, so a key
/// still held from opening it cannot act; Esc keeps.
private struct LookAskPopup: View {
    let ask: LookAsk
    let close: () -> Void
    @FocusState private var holdsKeys: Bool
    /// A reference, because the key closures of a fading pop-up still read
    /// the question's binding as it was.
    @State private var answer = Answer()

    private final class Answer {
        var given = false
    }

    private func finish() {
        answer.given = true
        close()
    }

    var body: some View {
        let card = LookAskCard(ask: ask, open: { !answer.given }, close: finish)
        card
            // Behind the card, not round it: round it, both buttons would
            // read as focused and draw a ring.
            .background {
                Color.clear
                    .focusable()
                    .focused($holdsKeys)
                    .focusEffectDisabled()
                    .onKeyPress(phases: .down) { press in
                        if press.key == .return { card.act(); return .handled }
                        if press.key == .escape { finish(); return .handled }
                        return .ignored
                    }
                    .accessibilityHidden(true)
            }
            .onExitCommand(perform: finish)
            .onAppear {
                answer.given = false
                holdsKeys = true
            }
    }
}

private struct LookAskModifier: ViewModifier {
    @Binding var ask: LookAsk?
    @Environment(\.lookOptions) private var options
    @Environment(\.colorScheme) private var scheme

    func body(content: Content) -> some View {
        // A click outside clears the question, which means keep.
        content.popover(item: $ask, arrowEdge: .bottom) { question in
            LookSurfaceReader { solid, _ in
                let popup = LookAskPopup(ask: question) { ask = nil }
                if solid {
                    popup.presentationBackground(Look.bar)
                } else {
                    popup.environment(\.signalOnGlass, true)
                }
            }
            .environment(\.lookOptions, options)
            .environment(\.colorScheme, scheme)
        }
    }
}

extension View {
    func lookAsk(_ ask: Binding<LookAsk?>) -> some View {
        modifier(LookAskModifier(ask: ask))
    }
}
