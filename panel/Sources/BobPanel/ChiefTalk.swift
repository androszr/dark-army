import AppKit
import SwiftUI

/// What a spoken line does in the Chief Agent's chat on the Mac: the same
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

    static let keepLine = "The Chief Agent is asking you \u{2014} pick an answer above; your words are in the field."
    static let notReadyLine = "The Chief Agent is not ready \u{2014} your words are in the field."
}

/// The one microphone: the Mac's global hold (`TalkController`) and the chat's
/// mic never listen together. Cleared on every terminal path of the chat mic.
@MainActor
enum TalkMic {
    static var chatBusy = false
}

/// Owns one listener for the chat's hold-to-talk mic: live words go to the
/// composer's draft, a release hands back the finished words.
@MainActor
final class ChiefTalkModel: ObservableObject {
    @Published private(set) var listening = false

    private let listener: TalkListening
    private let globalListening: @MainActor () -> Bool
    private var generation = 0
    private var onWords: ((String) -> Void)?
    private let speaker: ReplySpeaking?

    init(listener: TalkListening? = nil,
         globalListening: @escaping @MainActor () -> Bool = { TalkController.shared.state.phase == .listening },
         speaker: ReplySpeaking? = nil) {
        self.listener = listener ?? TalkEngine()
        self.globalListening = globalListening
        self.speaker = speaker ?? ReplySpeaker.shared
    }

    /// Start listening. Answers a refusal in words, nil when it began.
    @discardableResult
    func begin(onWords: @escaping (String) -> Void) -> String? {
        guard !listening else { return nil }
        if globalListening() || TalkMic.chatBusy {
            return "The microphone is in use \u{2014} let go of the talk key first."
        }
        // His voice stops before the microphone starts, so it never hears him.
        speaker?.stop(.barged)
        TalkMic.chatBusy = true
        listening = true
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

/// A hold-to-talk microphone in the Chief Agent's composer. An AppKit
/// mouseDown / mouseUp probe, since a SwiftUI zero-distance drag is cancelled
/// by the scroll view around it (`DictateButton` does the same).
struct ChiefTalkButton: View {
    @Binding var draft: String
    @Binding var note: String
    let canAsk: Bool
    let release: (String) -> ChiefTalkDecision
    let submit: () -> Void
    /// Called after the decision is acted on (after `submit()` for a send):
    /// the pane arms a reading for a spoken send or pick.
    var onSpoken: ((ChiefTalkDecision) -> Void)? = nil

    @StateObject private var model = ChiefTalkModel()
    @State private var held = false
    /// The draft as it stood when the hold began: spoken words are appended
    /// to it and it comes back whenever the hold sends nothing.
    @State private var saved = ""
    /// The hold actually began listening (a refusal or a cap ends it early).
    @State private var began = false

    /// The saved draft with the spoken words after it.
    static func joined(_ saved: String, _ spoken: String) -> String {
        let words = spoken.trimmingCharacters(in: .whitespacesAndNewlines)
        if saved.isEmpty { return words }
        if words.isEmpty { return saved }
        return saved + (saved.hasSuffix(" ") ? "" : " ") + words
    }

    var body: some View {
        Image(systemName: model.listening ? "mic.fill" : "mic")
            .font(.system(size: 13, weight: .semibold))
            .foregroundStyle(model.listening ? Theme.accentInk : Theme.dim)
            .frame(width: 32, height: 32)
            .background(Circle().fill(model.listening ? Theme.accent : Theme.control))
            .contentShape(Circle())
            .clickable()
            .overlay(HoldProbe(onDown: down, onUp: up))
            .onDisappear { model.cancel() }
            .accessibilityLabel(model.listening ? "Listening to you" : "Hold to talk to the Chief Agent")
            .accessibilityAddTraits(.isButton)
    }

    private func down() {
        guard !held else { return }
        held = true
        began = false
        note = ""
        saved = draft
        model.failed = { message in
            note = message
            held = false
            began = false
            // The partial words stay, joined onto what was typed (the draft
            // already holds them from the live callback).
            PanelAnalytics.track("comm_mic_used", ["outcome": "refused"])
        }
        let base = saved
        if let refusal = model.begin(onWords: { words in draft = Self.joined(base, words) }) {
            note = refusal
            held = false
            PanelAnalytics.track("comm_mic_used", ["outcome": "refused"])
            return
        }
        began = true
    }

    private func up() {
        guard held else { return }
        held = false
        // The hold already ended by itself (a cap or a failure said why).
        guard began else { return }
        began = false
        let before = saved
        Task { @MainActor in
            let heard = await model.finish()
            let decision = release(heard)
            PanelAnalytics.track("comm_mic_used", ["outcome": decision.outcome])
            switch decision {
            case .empty, .pick:
                draft = before
            case .keep:
                draft = Self.joined(before, CommRules.line(from: heard))
                note = canAsk ? ChiefTalkDecision.keepLine : ChiefTalkDecision.notReadyLine
            case .send, .other:
                // `.other` answers his open question: the pane's `send` routes
                // the line to the own-words write while the question is open.
                draft = Self.joined(before, CommRules.line(from: heard))
                submit()
            }
            onSpoken?(decision)
        }
    }
}
