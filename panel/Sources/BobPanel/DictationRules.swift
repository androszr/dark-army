import Foundation

// MARK: - Merge

/// One writer per field, appending at the end.
///
/// A partial result is the *whole* hypothesis so far, never the new words
/// alone, so the engine always writes `merged(base, hypothesis)` with `base`
/// frozen at the moment listening started. `text += partial` doubles words.
enum DictationMerge {
    static func merged(base: String, hypothesis: String) -> String {
        if hypothesis.isEmpty { return base }
        if base.isEmpty { return hypothesis }
        if let last = base.last, last.isWhitespace || last.isNewline {
            return base + hypothesis
        }
        return base + " " + hypothesis
    }
}

/// One dictation session's running text, across the recogniser's own restarts.
///
/// `merged(base:hypothesis:)` alone is only right while the hypothesis grows.
/// It does not: **the recogniser drops everything it has heard at a pause and
/// starts the transcription over** — Apple's own behaviour, reported widely
/// against iOS 18. A long note dictated into the composer on 8 Sep 2026 lost
/// every word before the last pause, because the fresh hypothesis was written
/// straight over `base`; `test_phone_dictation.py` replays that sequence
/// through this type. Anybody speaking more than a sentence or two pauses, so
/// it is not an edge case; it is what dictating a note *is*.
///
/// So a session keeps three pieces: `base`, frozen at the first tap; `banked`,
/// the utterances the recogniser has already finished; and `live`, the
/// hypothesis it is still revising. Only `live` is ever replaced.
///
/// A restart is recognised two ways, and the second is a net under the first.
/// `advance(hypothesis:utteranceEnded:)` takes the recogniser's own signal —
/// `speechRecognitionMetadata` arrives exactly when an utterance has ended —
/// and banks `live` on it. Where a phone sends no metadata the shrink rule
/// catches it: a hypothesis at most **half** the length of the one before it
/// is a fresh start, never a revision, because a recogniser polishing its
/// guess adds and rewrites words rather than throwing four fifths of them
/// away. The margin is deliberately wide: banking too eagerly repeats words on
/// screen, which a person can see and delete, while banking too late deletes
/// words they have already said, which they cannot get back.
struct DictationSession {
    /// What the field held when listening started. Never rewritten.
    let base: String
    /// Utterances the recogniser has finished with, in the order spoken.
    private(set) var banked = ""
    /// The hypothesis being revised right now.
    private(set) var live = ""

    init(base: String) {
        self.base = base
    }

    /// Fold in one result and return the whole text the field should hold.
    mutating func advance(hypothesis: String, utteranceEnded: Bool) -> String {
        if restarted(hypothesis) {
            banked = DictationMerge.merged(base: banked, hypothesis: live)
            live = hypothesis
        } else {
            live = hypothesis
        }
        let text = DictationMerge.merged(
            base: DictationMerge.merged(base: base, hypothesis: banked),
            hypothesis: live)
        if utteranceEnded {
            banked = DictationMerge.merged(base: banked, hypothesis: live)
            live = ""
        }
        return text
    }

    /// The shrink rule. Nothing to lose while `live` is empty, and a growing
    /// or lightly rewritten hypothesis is the ordinary case.
    private func restarted(_ hypothesis: String) -> Bool {
        if live.isEmpty { return false }
        if hypothesis.isEmpty { return false }
        if hypothesis.hasPrefix(live) || live.hasPrefix(hypothesis) { return false }
        return hypothesis.count * 2 <= live.count
    }
}

// MARK: - Locale

/// Which recogniser the phone's own language asks for.
///
/// No language is named in this file: the preferred identifier is whatever
/// `Locale.current` says and the candidates are whatever
/// `SFSpeechRecognizer.supportedLocales()` offers. Exact match first, then any
/// recogniser for the same language (smallest identifier, so the choice is
/// deterministic), then English as a last resort, then nothing — which the
/// engine reports as `.noRecognizer` rather than as silence.
enum DictationLocale {
    static func resolve(preferred: String, available: Set<String>) -> String? {
        let wanted = normalise(preferred)
        if wanted.isEmpty || available.isEmpty { return nil }

        let sorted = available.sorted()
        if let exact = sorted.first(where: { normalise($0) == wanted }) {
            return exact
        }
        let language = wanted.split(separator: "-").first.map(String.init) ?? wanted
        if let sameLanguage = sorted.first(where: {
            let candidate = normalise($0)
            return candidate == language || candidate.hasPrefix(language + "-")
        }) {
            return sameLanguage
        }
        if let english = sorted.first(where: { normalise($0) == "en-us" }) {
            return english
        }
        return nil
    }

    /// An underscore and a hyphen separator are one identifier, and so is
    /// either case. Anything after the region (a `@calendar=` keyword, say)
    /// is not part of the match.
    static func normalise(_ identifier: String) -> String {
        let head = identifier.split(separator: "@").first.map(String.init) ?? identifier
        return head.replacingOccurrences(of: "_", with: "-")
            .trimmingCharacters(in: .whitespaces)
            .lowercased()
    }
}
