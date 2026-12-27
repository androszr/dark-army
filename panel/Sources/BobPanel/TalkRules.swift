import Foundation

/// The pure rules of "hold a key in any app, speak, and Lead Agents
/// answers in a bubble" (`docs/comm-composer.md`, *Hold to talk from any
/// app*). Foundation only: the phases, their transitions, the words, the
/// placement arithmetic and the reading time all decide without a
/// microphone, a window or the daemon, so `TalkRulesTests` can pin them and
/// `TalkController` can drive them through a fake transport.
enum TalkRules {
    // MARK: Constants

    /// The longest one hold listens, after which the engine stops by itself.
    static let maxListenSeconds: TimeInterval = 60
    /// How long a hold waits for a Lead Agents it had to start.
    static let startWaitSeconds: TimeInterval = 60
    /// How long a sent line waits for an answer before the bubble says it is
    /// still working.
    static let replyWaitSeconds: TimeInterval = 300
    /// `/api/state` is the whole snapshot: at most one read per this, only
    /// during a talk.
    static let statePoll: TimeInterval = 2
    /// The journal page is small; one read per second while waiting.
    static let conversationPoll: TimeInterval = 1
    /// How long the pill holds a refusal or "Didn't catch that".
    static let emptyHoldSeconds: TimeInterval = 2
    /// How long the pointer over the bubble may pause its reading timer, in
    /// all: past it the clock runs again, so Escape is never borrowed for
    /// longer than the reading time plus this.
    static let maxHoverPauseSeconds: TimeInterval = 30
    /// The pill and the bubble are this wide.
    static let windowWidth: CGFloat = 360
    /// Gap between the menu bar and the pill or bubble.
    static let gapBelowBar: CGFloat = 6

    // MARK: Phases

    enum Phase: Equatable {
        case idle
        case listening
        case starting
        case sending
        case waiting
        case reply
        case asking
        case refused
        case empty
    }

    /// What the daemon's reading of Lead Agents says to do with a line.
    enum Decision: Equatable {
        case send
        case open
        case wait
        case unavailable
    }

    enum Event: Equatable {
        case pressed
        case released(heard: Bool)
        case decided(Decision)
        case openRefused
        case startTimedOut
        case sendRefused
        case sent
        case answer(bucket: String, hasReply: Bool, userSeen: Bool)
        case answerTimedOut
        case failed
        case dismissed
    }

    /// The one transition table. A press while listening is a no-op, so a
    /// held key's autorepeat never restarts the engine mid-sentence.
    static func next(_ phase: Phase, _ event: Event) -> Phase {
        switch event {
        case .pressed:
            return .listening
        case .released(let heard):
            guard phase == .listening else { return phase }
            return heard ? .sending : .empty
        case .decided(let decision):
            guard phase == .sending || phase == .starting else { return phase }
            switch decision {
            case .send: return .sending
            case .open, .wait: return .starting
            case .unavailable: return .refused
            }
        case .openRefused, .startTimedOut, .sendRefused, .failed:
            return .refused
        case .sent:
            guard phase == .sending || phase == .starting else { return phase }
            return .waiting
        case .answer(let bucket, let hasReply, let userSeen):
            guard phase == .waiting else { return phase }
            if bucket != "running" && hasReply { return .reply }
            if bucket == "waiting" && !hasReply && userSeen { return .asking }
            return .waiting
        case .answerTimedOut:
            return phase == .waiting ? .reply : phase
        case .dismissed:
            return .idle
        }
    }

    /// Whether the phase ends a hold: polling stops at every one of them.
    static func isTerminal(_ phase: Phase) -> Bool {
        switch phase {
        case .reply, .asking, .refused, .empty, .idle: return true
        case .listening, .starting, .sending, .waiting: return false
        }
    }

    // MARK: Lead Agents' reading

    /// Whether a line may be typed: `CommRules.canAsk` **and** the mission
    /// row is on the snapshot, because a freshly spawned Lead Agents has
    /// its pinned session id at once, before its CLI's input line exists.
    static func readyToSend(status: String, rowSeen: Bool) -> Bool {
        CommRules.canAsk(status: status) && rowSeen
    }

    /// What to do with a line, given the status word and whether the row is
    /// on the snapshot. `alreadyOpened` is whether this hold has pressed
    /// open once: never a second.
    static func decision(status: String, rowSeen: Bool, alreadyOpened: Bool) -> Decision {
        if readyToSend(status: status, rowSeen: rowSeen) { return .send }
        switch status {
        case "ready", "thinking", "starting":
            return .wait
        case "off", "ended":
            return alreadyOpened ? .wait : .open
        default:
            return .unavailable
        }
    }

    // MARK: Recognition

    /// The recogniser may run only on the Mac itself. There is no fallback.
    static func mayRecognise(onDevice: Bool) -> Bool { onDevice }

    // MARK: The reply

    /// The agent's words after our own line: the `agent` turns following the
    /// first `user` turn at or above the baseline, joined by a blank line.
    /// `tool` and `note` turns never count.
    static func replyText(turns: [CommChat.Turn], baseline: Int) -> String {
        let fresh = turns.filter { $0.seq >= baseline }
        guard let user = fresh.firstIndex(where: { $0.kind == "user" }) else { return "" }
        return fresh[(user + 1)...]
            .filter { $0.kind == "agent" }
            .map { $0.text.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
            .joined(separator: "\n\n")
    }

    /// Whether the user's own turn has reached the journal.
    static func userTurnSeen(turns: [CommChat.Turn], baseline: Int) -> Bool {
        turns.contains { $0.seq >= baseline && $0.kind == "user" }
    }

    struct Bubble: Equatable {
        var text: String
        var truncated: Bool
    }

    /// The first few lines of a reply: at most `maxLines` lines and
    /// `maxChars` characters, cut at a word, with `…` when something was cut.
    static func bubble(reply: String, maxLines: Int, maxChars: Int) -> Bubble {
        let lines = reply
            .components(separatedBy: "\n")
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        var truncated = lines.count > maxLines
        var text = lines.prefix(maxLines).joined(separator: "\n")
        if text.count > maxChars {
            truncated = true
            var cut = String(text.prefix(maxChars))
            // Back up to the last break so a word is never split, unless
            // there is no break at all.
            if let space = cut.lastIndex(where: { $0 == " " || $0 == "\n" }),
               cut.distance(from: cut.startIndex, to: space) > 0 {
                cut = String(cut[..<space])
            }
            text = cut.trimmingCharacters(in: .whitespacesAndNewlines)
        }
        if truncated { text += "…" }
        return Bubble(text: text, truncated: truncated)
    }

    /// How long a bubble reads before it fades: 6 s plus 1 s per 40
    /// characters, at most 30 s.
    static func readingSeconds(chars: Int) -> TimeInterval {
        min(30, 6 + TimeInterval(max(0, chars) / 40))
    }

    /// How long the pill holds a refusal: the empty hold for "Didn't catch
    /// that", a little longer for a sentence from the daemon.
    static func refusalHoldSeconds(chars: Int) -> TimeInterval {
        max(emptyHoldSeconds, min(10, 3 + TimeInterval(max(0, chars) / 30)))
    }

    /// Whether the reading clock holds still: the pointer is over the bubble
    /// and the pause budget is not spent.
    static func shouldPause(hovering: Bool, pausedFor: TimeInterval) -> Bool {
        hovering && pausedFor < maxHoverPauseSeconds
    }

    /// The reading clock of the pill or the bubble: what is left, and how
    /// long the pointer has held it still.
    struct Clock: Equatable {
        var remaining: TimeInterval
        var pausedFor: TimeInterval = 0

        /// One step of `step` seconds. True when the time has run out.
        mutating func tick(_ step: TimeInterval, hovering: Bool, pausable: Bool) -> Bool {
            if pausable && shouldPause(hovering: hovering, pausedFor: pausedFor) {
                pausedFor += step
                return false
            }
            remaining -= step
            return remaining <= 0
        }
    }

    // MARK: Loudness

    /// The microphone tap's root mean square as 0...1, for the bars: silence
    /// (and a room's noise) is 0, ordinary speech is the middle, clamped, and
    /// never not-a-number. Decibels, since loudness is heard that way.
    static func level(rms: Double) -> Double {
        guard rms.isFinite, rms > 0 else { return 0 }
        let decibels = 20 * log10(rms)
        return min(1, max(0, (decibels + 50) / 40))
    }

    // MARK: Trying again

    /// Whether the refused pill offers to try the same words again: only an
    /// opening that was refused or ran out of time, with words to send.
    static func offersStart(after event: Event, words: String) -> Bool {
        (event == .openRefused || event == .startTimedOut) && !words.isEmpty
    }

    static func startLabel(_ t: Target) -> String {
        t == .chief ? "Start him" : "Open Lead Agents"
    }

    // MARK: Placement

    /// Where the pill or bubble's bottom-left corner goes (screen
    /// coordinates, origin bottom-left): centred under the status item,
    /// `gapBelowBar` below it, clamped inside `screen`. With no anchor, the
    /// top-right of the screen.
    static func pillOrigin(anchor: CGRect?, screen: CGRect, size: CGSize) -> CGPoint {
        let margin: CGFloat = 8
        var x: CGFloat
        var y: CGFloat
        if let anchor {
            x = anchor.midX - size.width / 2
            y = min(anchor.minY, screen.maxY) - gapBelowBar - size.height
        } else {
            x = screen.maxX - size.width - 12
            y = screen.maxY - gapBelowBar - size.height
        }
        x = max(screen.minX + margin, min(x, screen.maxX - size.width - margin))
        y = max(screen.minY, min(y, screen.maxY - size.height))
        return CGPoint(x: x, y: y)
    }

    /// The pushed `status_anchor`, `[x, y, w, h]`: four finite numbers or
    /// nothing.
    static func anchor(from raw: Any?) -> CGRect? {
        guard let list = raw as? [Any], list.count == 4 else { return nil }
        var v: [Double] = []
        for item in list {
            guard let n = item as? NSNumber, n.doubleValue.isFinite else { return nil }
            v.append(n.doubleValue)
        }
        guard v[2] >= 0, v[3] >= 0 else { return nil }
        return CGRect(x: v[0], y: v[1], width: v[2], height: v[3])
    }

    // MARK: Words

    static let listeningLine = "listening…"
    static let startingLine = "starting Lead Agents…"
    static let sendingLine = "sending…"
    static let waitingLine = "waiting for Lead Agents…"
    static let emptyLine = "Didn't catch that. Hold and speak again."
    static let heldTooLongLine = "Held too long — nothing was sent."
    static let askingLine = "Lead Agents is asking before it acts."
    static let stillWorkingLine = "Still working — Open the chat to follow it."
    static let startTimeoutLine = "Lead Agents did not start in time. Open the chat to see why."
    static let unavailableLine = "This Mac's Dark Army cannot start Lead Agents."
    static let openComm = "Open the chat"
    static let heading = "Lead Agents"

    /// The line the pill draws for a phase while a hold is in flight.
    static func pillLine(phase: Phase, words: String, message: String,
                         target: Target = .lead) -> String {
        switch phase {
        case .listening: return words.isEmpty ? listeningLine : words
        case .starting: return startingLine(target)
        case .sending: return sendingLine
        case .waiting: return waitingLine(target)
        case .empty: return emptyLine
        case .refused: return message
        case .reply, .asking, .idle: return message
        }
    }

    /// The tail of the live words that fits the pill's two lines.
    static func tail(of words: String, maxChars: Int = 120) -> String {
        guard words.count > maxChars else { return words }
        let cut = String(words.suffix(maxChars))
        if let space = cut.firstIndex(of: " ") {
            return "…" + cut[cut.index(after: space)...]
        }
        return "…" + cut
    }

    // MARK: Target

    /// Whom a held line goes to: Lead Agents as before, or the Chief Agent
    /// (the default since 21 Dec 2026, `talk_to_chief`).
    enum Target: Equatable {
        case lead
        case chief
    }

    static func heading(_ t: Target) -> String {
        t == .chief ? "Chief Agent" : heading
    }
    static func startingLine(_ t: Target) -> String {
        t == .chief ? "starting the Chief Agent…" : startingLine
    }
    static func waitingLine(_ t: Target) -> String {
        t == .chief ? "waiting for the Chief Agent…" : waitingLine
    }
    static func askingLine(_ t: Target) -> String {
        t == .chief ? "The Chief Agent is asking you \u{2014} pick an answer in his chat." : askingLine
    }
    static func openLabel(_ t: Target) -> String { openComm }
    /// The bubble's one button when the one spoken to is asking.
    static func answerLabel(_ t: Target) -> String {
        t == .chief ? "Answer the Chief Agent" : "Answer Lead Agents"
    }
    static func startTimeoutLine(_ t: Target) -> String {
        t == .chief ? "The Chief Agent did not start in time. Open the chat to see why." : startTimeoutLine
    }
    static let chiefUnavailableLine = "This Mac's Dark Army cannot start the Chief Agent."

    // MARK: Outcome

    /// The analytics outcome of a hold that ended in this phase.
    static func outcome(for phase: Phase) -> String? {
        switch phase {
        case .waiting, .reply, .asking: return "sent"
        case .empty: return "empty"
        case .refused: return "refused"
        default: return nil
        }
    }
}

/// Why a hold could not listen, in words a person can act on. Never a
/// network fallback: an unsupported on-device recogniser is a refusal.
enum TalkRefusal: Equatable {
    case consent
    case noRecognizer
    case notOnDevice
    case audio

    var message: String {
        switch self {
        case .consent:
            return "Dark Army needs the microphone and speech recognition. Allow them in Privacy Settings."
        case .noRecognizer:
            return "No speech recogniser on this Mac understands your language."
        case .notOnDevice:
            return "This Mac cannot recognise your language without the internet, so nothing was sent."
        case .audio:
            return "Dark Army could not start the microphone."
        }
    }
}
