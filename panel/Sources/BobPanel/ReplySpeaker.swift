import AVFoundation
import Foundation

/// Why a reading ended. The raw value is the `ended` word of `reply_spoken`.
enum SpokenEnd: String {
    case finished, stopped, barged, dismissed, replaced, expired, cancelled
}

/// What the talk bubble and the Chief Agent's chat need from a voice. The
/// real one is `ReplySpeaker`; tests inject a recorder.
@MainActor
protocol ReplySpeaking: AnyObject {
    var enabled: Bool { get set }
    var speaking: Bool { get }
    /// `bubble` or `chat`: who asked for the current reading.
    var surface: String { get }
    func speak(_ script: CommChat.SpeechScript, surface: String,
               onEnd: @escaping (SpokenEnd) -> Void)
    func stop(_ why: SpokenEnd)
    /// An armed line ended with nothing said (`expired`, `cancelled`).
    func noteUnspoken(_ why: SpokenEnd, surface: String)
}

/// The Mac's one voice: the system's on-device synthesiser in its default
/// voice for the device language. No network, no cloud voice. One utterance
/// at a time; a newer reply replaces an older one. Each utterance carries a
/// identity checked, so a late callback from a replaced one is ignored.
@MainActor
final class ReplySpeaker: NSObject, ObservableObject, ReplySpeaking, AVSpeechSynthesizerDelegate {
    static let shared = ReplySpeaker()

    @Published private(set) var speaking = false
    private(set) var surface = ""

    /// The Settings switch, set from every context push.
    var enabled = false {
        didSet { if !enabled, speaking { stop(.stopped) } }
    }

    private let synthesizer = AVSpeechSynthesizer()
    private let track: (String, [String: Any]) -> Void
    /// The utterance now speaking: a late callback from a replaced one is ignored.
    private var current: ObjectIdentifier?
    private var onEnd: ((SpokenEnd) -> Void)?
    private var script: CommChat.SpeechScript?
    private var startedAt = Date()

    init(track: ((String, [String: Any]) -> Void)? = nil) {
        self.track = track ?? { PanelAnalytics.track($0, $1) }
        super.init()
        synthesizer.delegate = self
    }

    func speak(_ script: CommChat.SpeechScript, surface: String,
               onEnd: @escaping (SpokenEnd) -> Void) {
        guard enabled else { onEnd(.stopped); return }
        if speaking { stop(.replaced) }
        self.script = script
        self.surface = surface
        self.onEnd = onEnd
        startedAt = Date()
        let utterance = AVSpeechUtterance(string: script.text)
        utterance.voice = AVSpeechSynthesisVoice(language: AVSpeechSynthesisVoice.currentLanguageCode())
        current = ObjectIdentifier(utterance)
        speaking = true
        synthesizer.speak(utterance)
    }

    func stop(_ why: SpokenEnd) {
        guard speaking else { return }
        synthesizer.stopSpeaking(at: .immediate)
        // `didCancel` arrives later and off this actor; the end is recorded
        // now so the voice is quiet and the state clear before the caller
        // goes on to open the microphone.
        finish(why)
    }

    func noteUnspoken(_ why: SpokenEnd, surface: String) {
        track("reply_spoken", ["surface": surface, "ended": why.rawValue, "cut": false,
                               "code": false, "question": false, "duration_seconds": 0])
    }

    private func finish(_ why: SpokenEnd) {
        guard speaking else { return }
        current = nil
        speaking = false
        let seconds = min(600, max(0, Int(Date().timeIntervalSince(startedAt))))
        let said = script
        let callback = onEnd
        onEnd = nil
        script = nil
        track("reply_spoken", ["surface": surface, "ended": why.rawValue,
                               "cut": said?.cut ?? false, "code": said?.code ?? false,
                               "question": said?.question ?? false, "duration_seconds": seconds])
        callback?(why)
    }

    // MARK: AVSpeechSynthesizerDelegate

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer,
                                       didFinish utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor in
            // Only the utterance still current ends the reading; a stopped
            // or replaced one has already ended through `finish`. There is
            // no `didCancel` handler: `stop` records its own end.
            if self.current == id { self.finish(.finished) }
        }
    }
}
