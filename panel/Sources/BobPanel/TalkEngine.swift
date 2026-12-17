import AVFoundation
import Speech

/// What the Mac has been asked and answered about the microphone and speech
/// recognition. `unknown` means the system has not asked yet.
enum TalkConsent: Equatable {
    case unknown
    case granted
    case denied
}

/// The engine as the controller sees it: the live words come back through
/// `onText`, a refusal through `onFailure`, the listening cap through
/// `onCap`. `finish()` ends the audio and answers the whole text.
@MainActor
protocol TalkListening: AnyObject {
    func start(onText: @escaping (String) -> Void,
               onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void)
    func finish() async -> String
    func cancel()
}

/// Listening on this Mac: `AVAudioEngine` into `SFSpeechRecognizer`, always
/// on the device. If the recogniser for the person's language cannot run
/// here, the hold is refused in words (`TalkRefusal.notOnDevice`); there is
/// no fallback to a remote recogniser, and this file reaches no network.
///
/// The pure rules it leans on are byte-pinned with the phone
/// (`DictationRules.swift`); the engine is not, because the phone's engine
/// falls back to remote recognition and this one must never.
@MainActor
final class TalkEngine: TalkListening {
    private var engine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var session = DictationSession(base: "")
    private var text = ""
    private var finalSeen = false
    private var capTask: Task<Void, Never>?
    private var onTextHandler: ((String) -> Void)?

    // MARK: Consent

    /// What the system says right now, without asking.
    static func consent() -> TalkConsent {
        let mic = AVCaptureDevice.authorizationStatus(for: .audio)
        let speech = SFSpeechRecognizer.authorizationStatus()
        if mic == .authorized && speech == .authorized { return .granted }
        if mic == .denied || mic == .restricted
            || speech == .denied || speech == .restricted { return .denied }
        return .unknown
    }

    /// Ask the Mac once for both. The person's own press on the switch is
    /// the moment the system prompt appears.
    static func requestConsent() async -> TalkConsent {
        _ = await AVCaptureDevice.requestAccess(for: .audio)
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            SFSpeechRecognizer.requestAuthorization { _ in done.resume() }
        }
        return consent()
    }

    // MARK: Listening

    func start(onText: @escaping (String) -> Void,
               onFailure: @escaping (TalkRefusal) -> Void,
               onCap: @escaping () -> Void) {
        cancel()
        text = ""
        finalSeen = false
        session = DictationSession(base: "")
        onTextHandler = onText

        guard Self.consent() == .granted else { return onFailure(.consent) }

        let identifiers = Set(SFSpeechRecognizer.supportedLocales().map(\.identifier))
        guard let chosen = DictationLocale.resolve(
                preferred: Locale.current.identifier, available: identifiers),
              let speech = SFSpeechRecognizer(locale: Locale(identifier: chosen)),
              speech.isAvailable
        else { return onFailure(.noRecognizer) }

        // The Mac never falls back to a remote recogniser.
        guard TalkRules.mayRecognise(onDevice: speech.supportsOnDeviceRecognition) else {
            return onFailure(.notOnDevice)
        }

        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true

        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            return onFailure(.audio)
        }
        input.installTap(onBus: 0, bufferSize: 1024, format: format,
                         block: Self.tap(into: request))
        engine.prepare()
        do {
            try engine.start()
        } catch {
            input.removeTap(onBus: 0)
            return onFailure(.audio)
        }

        self.engine = engine
        self.request = request
        task = speech.recognitionTask(with: request, resultHandler: resultHandler())

        capTask = Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(TalkRules.maxListenSeconds * 1e9))
            guard !Task.isCancelled else { return }
            onCap()
        }
    }

    /// The audio thread's closure, built outside the main actor so it does
    /// not inherit its isolation: it only appends buffers.
    nonisolated private static func tap(
        into request: SFSpeechAudioBufferRecognitionRequest
    ) -> AVAudioNodeTapBlock {
        return { buffer, _ in request.append(buffer) }
    }

    /// The recogniser's result handler runs on its own queue and hops to the
    /// main actor with plain values.
    private func resultHandler() -> @Sendable (SFSpeechRecognitionResult?, Error?) -> Void {
        return { [weak self] result, error in
            let heard = result?.bestTranscription.formattedString
            let ended = result?.speechRecognitionMetadata != nil
            let final = result?.isFinal ?? false
            let failed = error != nil
            Task { @MainActor [weak self] in
                self?.receive(heard: heard, utteranceEnded: ended, final: final || failed)
            }
        }
    }

    private func receive(heard: String?, utteranceEnded: Bool, final: Bool) {
        if let heard {
            text = session.advance(hypothesis: heard, utteranceEnded: utteranceEnded)
            onTextHandler?(text)
        }
        if final { finalSeen = true }
    }

    /// End the audio, give the recogniser a moment for its last words and
    /// answer the whole text. Idempotent with `cancel()`.
    func finish() async -> String {
        guard request != nil else { return text }
        // The key is up: the listening cap no longer applies. Left running,
        // a release just under the cap would be refused as held too long
        // while the recogniser hands back its last words.
        capTask?.cancel()
        capTask = nil
        stopAudio()
        request?.endAudio()
        for _ in 0..<10 where !finalSeen {
            try? await Task.sleep(nanoseconds: 100_000_000)
        }
        let heard = text
        cancel()
        return heard
    }

    func cancel() {
        capTask?.cancel()
        capTask = nil
        stopAudio()
        task?.cancel()
        task = nil
        request = nil
        onTextHandler = nil
    }

    private func stopAudio() {
        guard let engine else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        self.engine = nil
    }
}
