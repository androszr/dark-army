import AppKit
import SwiftUI

/// What a spoken line does in a chat on the Mac: the same
/// three-way decision the phone makes (`ChiefTalkRules.afterRelease`). Pure,
/// so `ChiefTalkTests` can pin it without a microphone.
enum ChiefTalkDecision: Equatable {
    case send
    case pick(Int)
    case other
    case keep
    case empty

    /// Never types a message while a question is open
    /// (`TERMINAL_QUESTION_REFUSAL`): a matching option is picked, any other
    /// line answers a pickable question in the person's own words, and an ask
    /// voice cannot answer keeps the words.
    static func after(words: String, canAsk: Bool, questions: [AgentQuestion]) -> ChiefTalkDecision {
        let line = CommRules.line(from: words)
        if line.isEmpty { return .empty }
        if let open = ChiefTalkPick.openQuestion(questions) {
            if let index = CommChat.spokenPick(words: line, options: open.options) { return .pick(index) }
            return open.options.isEmpty ? .keep : .other
        }
        return canAsk ? .send : .keep
    }

    /// The analytics outcome of a release (`comm_mic_used`).
    var outcome: String {
        switch self {
        case .send: return "sent"
        case .pick: return "picked"
        case .other: return "other"
        case .keep: return "kept"
        case .empty: return "empty"
        }
    }

    static func keepLine(_ who: String) -> String {
        "\(sentence(who)) is asking you \u{2014} pick an answer above; your words are in the field."
    }
    static func notReadyLine(_ who: String) -> String {
        "\(sentence(who)) is not ready \u{2014} your words are in the field."
    }
    private static func sentence(_ who: String) -> String { who.prefix(1).uppercased() + who.dropFirst() }
}

/// The one microphone: the Mac's global hold (`TalkController`) and the chat's
/// mic never listen together. Cleared on every terminal path of the chat mic.
@MainActor
enum TalkMic {
    static var chatBusy = false
    /// Ends the hold a chat has now and sends nothing; nil with none.
    static var cancelHold: (() -> Void)?
}

/// Owns one listener for the chat's hold-to-talk mic: live words go to the
/// composer's draft, a release hands back the finished words.
@MainActor
final class ChiefTalkModel: ObservableObject {
    @Published private(set) var listening = false

    private let listener: TalkListening
    private let globalListening: @MainActor () -> Bool
    /// Why the last hold could not listen; nil when it ran out of time.
    private(set) var refusal: TalkRefusal?
    private var generation = 0
    private var onWords: ((String) -> Void)?

    init(listener: TalkListening? = nil,
         globalListening: @escaping @MainActor () -> Bool = { TalkController.shared.state.phase == .listening }) {
        self.listener = listener ?? TalkEngine()
        self.globalListening = globalListening
    }

    /// Start listening. Answers a refusal in words, nil when it began.
    @discardableResult
    func begin(onWords: @escaping (String) -> Void) -> String? {
        guard !listening else { return nil }
        if globalListening() || TalkMic.chatBusy {
            return "The microphone is in use \u{2014} let go of the talk key first."
        }
        TalkMic.chatBusy = true
        listening = true
        refusal = nil
        generation += 1
        let mine = generation
        self.onWords = onWords
        listener.start(
            onText: { [weak self] words in
                guard let self, self.generation == mine else { return }
                self.onWords?(words)
            },
            onFailure: { [weak self] why in
                guard let self, self.generation == mine else { return }
                self.end()
                self.refusal = why
                self.failed?(why.message)
            },
            onCap: { [weak self] in
                guard let self, self.generation == mine else { return }
                self.end()
                self.failed?(TalkRules.heldTooLongLine)
            })
        return nil
    }

    /// Called with a refusal's words after the hold ended on its own.
    var failed: ((String) -> Void)?

    /// The hold ended: the finished words, or "" when none were heard.
    func finish() async -> String {
        guard listening else { return "" }
        let mine = generation
        let heard = await listener.finish()
        guard generation == mine else { return "" }
        end()
        return heard
    }

    /// Stop with nothing sent (the view going away, a cap, a refusal).
    func cancel() {
        guard listening else { return }
        listener.cancel()
        end()
    }

    private func end() {
        listening = false
        onWords = nil
        TalkMic.chatBusy = false
    }
}

/// What one hold of a chat's microphone reads and writes: that chat's field
/// and its presses, taken once as the hold begins.
struct MicField {
    /// Whom it talks to, in a sentence: "the Chief Agent", "Vex".
    var who = ""
    /// The analytics `target`.
    var target = "agent"
    var canAsk = true
    var draft: () -> String = { "" }
    var write: (String) -> Void = { _ in }
    /// A line under the field; `settings` offers the microphone's settings.
    var say: (_ words: String, _ settings: Bool) -> Void = { _, _ in }
    var decide: (String) -> ChiefTalkDecision = { _ in .keep }
    var pick: (Int) async -> ActionResult = { _ in ActionResult(ok: false, detail: "") }
    var submit: () -> Void = {}
    /// Keeps the heard words as this chat's draft where the field may be gone:
    /// what was heard, the draft before the hold, what the hold had written.
    var keep: (_ words: String, _ before: String, _ written: String) -> Void = { _, _, _ in }
}

/// One hold of the one microphone, in any chat: the words appear in the field
/// as they are heard, letting go sends them, and dragging away, Escape or
/// leaving puts back what was typed before and sends nothing.
@MainActor
final class MessageMicModel: ObservableObject {
    @Published private(set) var listening = false
    /// Let go, and the last words are not in yet: the field and Send wait.
    @Published private(set) var finishing = false
    /// The field's words are the hold's.
    var holding: Bool { listening || finishing }
    /// Dragged past `cancelDistance`: letting go now sends nothing.
    @Published private(set) var away = false

    static let cancelDistance: CGFloat = 80
    static let offLine = "The microphone is off for Dark Army. Turn it on in Settings to talk instead of typing."
    #if DEBUG
    /// Tests: what a chat's microphone listens with.
    static var listenerForTests: (() -> TalkListening)?
    #endif

    private let talk: ChiefTalkModel
    private let report: @MainActor (String, String) -> Void
    private var field = MicField()
    /// The draft as the hold began: spoken words are put after it, and it
    /// comes back whenever the hold sends nothing.
    private var saved = ""
    /// The draft as the hold last wrote it.
    private var written = ""
    /// One release, waiting for its last words.
    private final class Release {
        /// Nobody waits for it any more: nothing is sent.
        var left = false
        /// Its end was said already.
        var told = false
    }
    private var release: Release?

    init(talk: ChiefTalkModel? = nil,
         track: @escaping @MainActor (String, String) -> Void = { outcome, target in
             PanelAnalytics.track("comm_mic_used", ["outcome": outcome, "target": target])
         }) {
        #if DEBUG
        self.talk = talk ?? ChiefTalkModel(listener: Self.listenerForTests?())
        #else
        self.talk = talk ?? ChiefTalkModel()
        #endif
        self.report = track
    }

    /// What was typed with the spoken words after it.
    nonisolated static func joined(_ saved: String, _ spoken: String) -> String {
        let words = spoken.trimmingCharacters(in: .whitespacesAndNewlines)
        if saved.isEmpty { return words }
        if words.isEmpty { return saved }
        return saved + (saved.hasSuffix(" ") || saved.hasSuffix("\n") ? "" : " ") + words
    }

    var line: String {
        finishing ? "Taking your last words…"
            : away ? "Let go to cancel" : "Release to send · drag away to cancel"
    }

    func down(_ field: MicField) {
        guard !holding, !talk.listening else { return }
        self.field = field
        saved = field.draft()
        written = saved
        away = false
        talk.failed = { [weak self] message in self?.failed(message) }
        let base = saved
        if let refusal = talk.begin(onWords: { [weak self] words in
            // The first words may come before `begin` answers; once let go,
            // the field waits for the whole line.
            guard let self, self.talk.listening, !self.finishing else { return }
            self.written = Self.joined(base, words)
            self.field.write(self.written)
        }) {
            ended()
            field.say(refusal, false)
            report("refused", field.target)
            return
        }
        // A listener may refuse as it starts.
        guard talk.listening else { return }
        listening = true
        TalkMic.cancelHold = { [weak self] in self?.cancel() }
    }

    func drag(_ distance: CGFloat) {
        guard listening else { return }
        let now = distance > Self.cancelDistance
        if away != now { away = now }
    }

    /// Let go. What was heard is sent, picked, or kept with the reason.
    @discardableResult
    func up() -> Task<Void, Never>? {
        guard listening else { return nil }
        guard !away else { cancel(); return nil }
        listening = false
        finishing = true
        let release = Release()
        self.release = release
        let field = self.field, before = saved, written = self.written
        return Task { @MainActor in
            let heard = await talk.finish()
            let words = CommRules.line(from: heard)
            guard !release.left else {
                field.keep(words, before, written)
                if !release.told { report(words.isEmpty ? "empty" : "kept", field.target) }
                return
            }
            let decision = field.decide(heard)
            switch decision {
            case .empty:
                ended()
                field.write(before)
                field.say(TalkRules.emptyLine, false)
            case .pick(let index):
                field.write(before)
                let result = await field.pick(index)
                if !release.left { ended() }
                guard result.ok else {
                    // The spoken words are the person's: back in the field.
                    if release.left {
                        field.keep(words, before, before)
                    } else {
                        field.write(Self.joined(field.draft(), words))
                        field.say(result.detail.isEmpty ? ChatUnsent.noReason : result.detail, false)
                    }
                    report("refused", field.target)
                    return
                }
            case .keep:
                ended()
                field.write(Self.joined(before, words))
                field.say(field.canAsk ? ChiefTalkDecision.keepLine(field.who)
                                       : ChiefTalkDecision.notReadyLine(field.who), false)
            case .send, .other:
                // `.other` answers the open question: the pane's send routes
                // the line to the own-words write while that question is open.
                ended()
                field.write(Self.joined(before, words))
                field.submit()
            }
            report(decision.outcome, field.target)
        }
    }

    /// Escape, a drag away, another chat, a hidden window or a sheet. Once let
    /// go, the words that were said stay as this chat's draft.
    func cancel() {
        guard listening else { return leave() }
        let field = self.field, before = saved
        ended()
        talk.cancel()
        field.write(before)
        report("cancelled", field.target)
    }

    /// Ends the hold because the draft is written by another hand, or its
    /// field goes: nothing is sent and nothing in the field is taken back.
    func leave() {
        if listening {
            let target = field.target
            ended()
            talk.cancel()
            report("cancelled", target)
        } else if finishing {
            release?.left = true
            ended()
        }
    }

    /// The keyboard's and VoiceOver's one action: it begins, then it sends.
    func press(_ field: MicField) {
        if holding { up() } else { down(field) }
    }

    private func ended() {
        listening = false
        finishing = false
        away = false
        release = nil
        // It holds the field's view, and so this model: let it go.
        field = MicField()
        TalkMic.cancelHold = nil
    }

    private func failed(_ message: String) {
        let field = self.field, late = finishing
        release?.left = true
        release?.told = true
        ended()
        // The time limit sends nothing and keeps nothing of a lost hold. Any
        // other failure keeps what was already heard.
        if talk.refusal == nil, !late { field.write(saved) }
        let off = talk.refusal == .consent
        field.say(off ? Self.offLine : message, off)
        report("refused", field.target)
    }
}

/// The microphone button of the message field. An AppKit mouseDown / mouseUp
/// probe, since a SwiftUI zero-distance drag is cancelled by the scroll view
/// around it (`DictateButton` does the same).
struct MessageMic: View {
    @ObservedObject var model: MessageMicModel
    let who: String
    let field: () -> MicField
    @FocusState private var focused: Bool

    var body: some View {
        let on = model.listening
        Image(systemName: on ? "waveform" : "mic.fill")
            .foregroundStyle(on ? (model.away ? Look.warning : Look.accentInk) : Look.text)
            .frame(width: Look.Size.control, height: Look.Size.control)
            .background {
                if on { Circle().fill(model.away ? Look.warningSoft : Look.accent) }
            }
            .contentShape(Circle())
            .clickable()
            .overlay(HoldProbe(onDown: { model.down(field()) }, onUp: { model.up() },
                               onDrag: { model.drag($0) }))
            .focusable()
            .focused($focused)
            .modifier(ClaimsKeyboardFocus(focused: focused, keys: [.return, .space],
                                          onPress: { model.press(field()) }))
            .onDisappear { model.cancel() }
            .onReceive(NotificationCenter.default.publisher(
                for: NSWindow.willBeginSheetNotification)) { _ in model.cancel() }
            .accessibilityElement()
            .accessibilityLabel(on ? "Listening to you" : "Hold to talk to \(who)")
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { model.press(field()) }
            .accessibilityAction(named: on ? "Send what was heard" : "Talk") {
                model.press(field())
            }
    }
}
