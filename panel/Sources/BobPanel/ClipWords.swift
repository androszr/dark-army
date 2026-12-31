import AVFoundation
import Speech

// A paired device's voice clip, turned into words on this Mac. The daemon
// hands it over the panel's stdin and the answer goes back on stdout
// (`docs/transport-contract.md`, "A voice clip becomes words"). Nothing here
// asks for a permission, opens a microphone, writes a file or reaches a
// network, and the sound and the words are let go once answered.

/// What became of one clip: its words and the language used, or a reason.
enum ClipOutcome: Equatable {
    case words(String, lang: String)
    case refused(String)
}

enum ClipRules {
    static let rate: Double = 16_000

    /// The asked language or, with none, the Mac's own: the exact locale when
    /// it works on the device, else another region of the same language that
    /// does, else the exact one (refused honestly). Among regions: the Mac's
    /// `preferred` ones, then the language's usual one, then sorted order.
    /// Never a different language in its place.
    static func locale(asked: String?, own: String, available: Set<String>,
                       preferred: [String] = [],
                       onDevice: (String) -> Bool) -> String? {
        let wanted = DictationLocale.normalise(asked ?? own)
        guard let language = wanted.split(separator: "-").first.map(String.init)
        else { return nil }
        func parts(_ identifier: String) -> Locale.Language {
            Locale.Language(identifier: DictationLocale.normalise(identifier))
        }
        func speaks(_ identifier: String) -> Bool {
            DictationLocale.normalise(identifier).split(separator: "-").first
                .map(String.init) == language
        }
        let sorted = available.sorted()
        let exact = sorted.first { DictationLocale.normalise($0) == wanted }
        if let exact, onDevice(exact) { return exact }
        let same = sorted.filter(speaks)
        let usual = Locale.Language(
            identifier: Locale.Language(identifier: language).maximalIdentifier)
        let regions = preferred.filter(speaks).compactMap { parts($0).region }
            + [usual.region].compactMap { $0 }
        let ranked = regions.flatMap { region in
            same.filter { parts($0).region == region }
        } + same
        return ranked.first(where: onDevice) ?? exact ?? ranked.first
    }

    /// Why a clip is not listened to, or nil when it may be. `onDevice` is
    /// false with no recogniser for the language too.
    static func refusal(speech: SFSpeechRecognizerAuthorizationStatus,
                        onDevice: Bool, listening: Bool) -> String? {
        if listening { return "busy" }
        if speech != .authorized { return "mic_consent" }
        if !onDevice { return "not_on_device" }
        return nil
    }

    /// The reason for a recognition that failed. 1110 is Apple's "No speech
    /// detected".
    static func failure(domain: String, code: Int) -> String {
        domain == "kAFAssistantErrorDomain" && code == 1110
            ? "nothing_heard" : "not_ready"
    }

    /// What a finished recognition comes to. Words stand after silence at the
    /// end of a clip; after any other failure they may be only its first half,
    /// and half a sentence is refused, never passed on as the whole.
    static func outcome(text: String, lang: String,
                        failed: String?) -> ClipOutcome {
        if text.isEmpty { return .refused(failed ?? "nothing_heard") }
        if let failed, failed != "nothing_heard" { return .refused(failed) }
        return .words(text, lang: lang)
    }

    /// The samples (16 kHz, mono, 16-bit) as one buffer; nil for no sound or
    /// half a sample.
    static func buffer(_ pcm: Data) -> AVAudioPCMBuffer? {
        guard !pcm.isEmpty, pcm.count % 2 == 0,
              let format = AVAudioFormat(commonFormat: .pcmFormatInt16,
                                         sampleRate: rate, channels: 1,
                                         interleaved: false),
              let buffer = AVAudioPCMBuffer(
                pcmFormat: format,
                frameCapacity: AVAudioFrameCount(pcm.count / 2)),
              let channel = buffer.int16ChannelData?[0]
        else { return nil }
        buffer.frameLength = AVAudioFrameCount(pcm.count / 2)
        pcm.withUnsafeBytes { raw in
            UnsafeMutableRawBufferPointer(start: channel, count: pcm.count)
                .copyMemory(from: raw)
        }
        return buffer
    }
}

/// The recogniser as the desk sees it: one finished clip in, one outcome out.
@MainActor
protocol ClipRecognising: AnyObject {
    func start(_ buffer: AVAudioPCMBuffer, lang: String?,
               done: @escaping (ClipOutcome) -> Void)
    /// Stop and forget the clip; `done` is not called afterwards.
    func cancel()
}

/// `SFSpeechRecognizer` on a finished clip, on the device only.
@MainActor
final class OnDeviceClipRecogniser: ClipRecognising {
    private var speech: SFSpeechRecognizer?
    private var task: SFSpeechRecognitionTask?
    private var session = DictationSession(base: "")
    private var text = ""
    private var language = ""
    private var done: ((ClipOutcome) -> Void)?
    /// Steps on every start and cancel, so a late result finds nobody.
    private var generation = 0

    func start(_ buffer: AVAudioPCMBuffer, lang: String?,
               done: @escaping (ClipOutcome) -> Void) {
        cancel()
        let available = Set(SFSpeechRecognizer.supportedLocales().map(\.identifier))
        let chosen = ClipRules.locale(
            asked: lang,
            own: Locale.preferredLanguages.first ?? Locale.current.identifier,
            available: available,
            preferred: Locale.preferredLanguages,
            onDevice: {
                SFSpeechRecognizer(locale: Locale(identifier: $0))?
                    .supportsOnDeviceRecognition == true
            })
        let speech = chosen.flatMap {
            SFSpeechRecognizer(locale: Locale(identifier: $0))
        }
        // The person's own talk at the Mac: one listener at a time.
        let listening = TalkController.shared.state.phase == .listening
            || TalkMic.chatBusy
        if let reason = ClipRules.refusal(
            speech: SFSpeechRecognizer.authorizationStatus(),
            onDevice: speech?.supportsOnDeviceRecognition == true,
            listening: listening) {
            return done(.refused(reason))
        }
        guard let speech, let chosen, speech.isAvailable else {
            return done(.refused("not_ready"))
        }

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        // Partial results carry the end of each utterance, which is what
        // keeps the words from before a pause.
        request.shouldReportPartialResults = true

        self.speech = speech
        self.done = done
        language = chosen.replacingOccurrences(of: "_", with: "-")
        task = speech.recognitionTask(with: request,
                                      resultHandler: resultHandler(generation))
        request.append(buffer)
        request.endAudio()
    }

    /// The result handler runs on the recogniser's queue and hops to the
    /// main actor with plain values, in order.
    private func resultHandler(_ mine: Int)
        -> @Sendable (SFSpeechRecognitionResult?, Error?) -> Void {
        return { [weak self] result, error in
            let heard = result?.bestTranscription.formattedString
            let ended = result?.speechRecognitionMetadata != nil
            let final = result?.isFinal ?? false
            let failed = error.map {
                ClipRules.failure(domain: ($0 as NSError).domain,
                                  code: ($0 as NSError).code)
            }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self?.receive(mine, heard: heard, utteranceEnded: ended,
                                  final: final, failed: failed)
                }
            }
        }
    }

    private func receive(_ mine: Int, heard: String?, utteranceEnded: Bool,
                         final: Bool, failed: String?) {
        guard mine == generation, let done else { return }
        if let heard {
            text = session.advance(hypothesis: heard,
                                   utteranceEnded: utteranceEnded)
        }
        guard final || failed != nil else { return }
        // A final result is the whole clip, whatever else came with it.
        let outcome = ClipRules.outcome(text: text, lang: language,
                                        failed: final ? nil : failed)
        cancel()
        done(outcome)
    }

    func cancel() {
        generation += 1
        task?.cancel()
        task = nil
        speech = nil
        done = nil
        session = DictationSession(base: "")
        text = ""
    }
}

/// One clip at a time, and at most one answer for each.
@MainActor
final class ClipDesk {
    static let shared = ClipDesk()

    /// Longer than the daemon waits, so this only clears a stuck recogniser.
    static let limit: TimeInterval = 45

    private let recogniser: ClipRecognising
    private var current: String?
    private var timer: Task<Void, Never>?

    init(recogniser: ClipRecognising? = nil) {
        self.recogniser = recogniser ?? OnDeviceClipRecogniser()
    }

    /// A `clip_words` or `clip_drop` line, still on the reader's queue: the
    /// sound is decoded here, off the main actor.
    nonisolated static func receive(action: String, _ obj: [String: Any]) {
        guard let ident = obj["id"] as? String, !ident.isEmpty else { return }
        if action == "clip_drop" {
            DispatchQueue.main.async {
                MainActor.assumeIsolated { shared.drop(ident) }
            }
            return
        }
        let pcm = autoreleasepool {
            (obj["pcm"] as? String).flatMap { Data(base64Encoded: $0) }
        }
        let asked = obj["lang"] as? String ?? ""
        let lang = asked.isEmpty ? nil : asked
        DispatchQueue.main.async {
            MainActor.assumeIsolated { shared.take(ident, pcm: pcm, lang: lang) }
        }
    }

    func take(_ ident: String, pcm: Data?, lang: String?) {
        if current == ident { return }
        if current != nil { return answer(ident, .refused("busy")) }
        guard let buffer = pcm.flatMap(ClipRules.buffer) else {
            return answer(ident, .refused("not_ready"))
        }
        current = ident
        timer = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(Self.limit * 1e9))
            guard !Task.isCancelled else { return }
            self?.finish(ident, .refused("not_ready"))
        }
        recogniser.start(buffer, lang: lang) { [weak self] outcome in
            self?.finish(ident, outcome)
        }
    }

    /// The daemon no longer wants this clip: nothing is answered.
    func drop(_ ident: String) {
        guard current == ident else { return }
        release()
    }

    private func finish(_ ident: String, _ outcome: ClipOutcome) {
        guard current == ident else { return }
        release()
        answer(ident, outcome)
    }

    private func release() {
        current = nil
        timer?.cancel()
        timer = nil
        recogniser.cancel()
    }

    private func answer(_ ident: String, _ outcome: ClipOutcome) {
        var value = ["id": ident]
        switch outcome {
        case .words(let words, let lang):
            if words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                value["reason"] = "nothing_heard"
            } else {
                value["words"] = words
                value["lang"] = lang
            }
        case .refused(let reason):
            value["reason"] = reason
        }
        Panel.send(action: "clip_words_done", value: value)
    }
}
