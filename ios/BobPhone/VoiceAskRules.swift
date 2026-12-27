import Foundation

// What Siri says and when it says it — the decisions behind the two App
// Shortcuts in `VoiceIntents.swift`, kept Foundation-only so the host suite
// runs them under `swiftc` with stubs (`host/tests/test_phone_voice_ask.py`).
// Documented in `docs/phone-contract.md`, *Siri asks Dark Army*.
//
// Nothing here can start Lead Agents or the Chief: the flow has no closure that posts
// anything but the one line it is asked to send.

enum VoiceAskRules {
    /// The whole Ask finishes inside this many seconds, under the ~30 s iOS
    /// gives background work (`BackgroundRefresh.budgetSeconds` is 24).
    static let askBudgetSeconds = 25.0
    /// How long after the write landed the flow waits for a settled reply.
    static let replyWaitSeconds = 20.0
    /// The check-in's own budget, for both phrases.
    static let checkInSeconds = 6.0
    /// A note younger than this is used as it stands.
    static let freshSeconds = 60.0
    /// The journal is read this often while waiting for the reply.
    static let readEverySeconds = 1.0
    /// One journal read's own cap, and the least budget worth starting one on.
    static let readCapSeconds = 6.0
    static let minLegSeconds = 1.0
    static let spokenMaxChars = 300
    static let spokenMaxSentences = 3
    static let restLine = "The rest is in the chat."
    static let codeLine = "There is code in the chat."

    /// How a phrase ended. The raw values are
    /// `phone_analytics.VOICE_OUTCOMES`, word for word.
    enum Outcome: String, CaseIterable {
        case answered, stale
        case noPicture = "no_picture"
        case replied, sent, off, starting, unreachable
        case notSent = "not_sent"
        case unconfirmed
        case empty, locked, unpaired
    }

    // MARK: What needs me

    /// The age past which the answer says how old it is. A note the check-in
    /// was tried on and could not freshen is labelled from `freshSeconds`,
    /// not from the tile's own, looser `dimAfter`.
    static func labelAfter(dimAfter: Double, checkedIn: Bool) -> Double {
        checkedIn ? min(dimAfter, freshSeconds) : dimAfter
    }

    /// The spoken answer from the Lock Screen card's few facts: the count,
    /// the working count, the top waiter's name and what it wants
    /// (`askLine`, the card's own words). Never the ask's words.
    /// `age` is how old the note is, in seconds; past `dimAfter` the line
    /// starts by saying so.
    static func needsLine(needsYou: Int, working: Int, name: String,
                          askLine: String, age: Double, dimAfter: Double,
                          hasNote: Bool) -> String {
        guard hasNote else { return "Open Dark Army once on this phone first." }
        let who = name.trimmingCharacters(in: .whitespacesAndNewlines)
        var parts: [String] = []
        if needsYou > 0 {
            parts.append(needsYou == 1 ? "1 agent needs you."
                                       : "\(needsYou) agents need you.")
            if !who.isEmpty { parts.append("\(who) \(askLine).") }
        } else if !who.isEmpty {
            parts.append("\(who) \(askLine).")
        } else {
            parts.append("Nobody needs you.")
            if working > 0 { parts.append("\(working) working.") }
        }
        var line = parts.joined(separator: " ")
        if age > dimAfter {
            if line.hasPrefix("Nobody") { line = "n" + String(line.dropFirst()) }
            line = "As of \(agePhrase(age)), " + line
        }
        return line
    }

    /// "12 minutes ago", "1 minute ago", "2 hours ago".
    static func agePhrase(_ age: Double) -> String {
        let minutes = max(1, Int((age / 60).rounded()))
        if minutes < 120 { return minutes == 1 ? "1 minute ago" : "\(minutes) minutes ago" }
        let hours = minutes / 60
        return hours == 1 ? "1 hour ago" : "\(hours) hours ago"
    }

    // MARK: Ask Dark Army

    /// The sentence each ending is spoken as, naming who was asked: the
    /// Chief where his tab was open, else Lead Agents.
    static func askLine(for outcome: Outcome, reply: String? = nil, chief: Bool = false) -> String {
        let who = chief ? "the Chief" : "Lead Agents"
        let first = chief ? "The Chief" : "Lead Agents"
        switch outcome {
        case .replied:
            let words = spoken(reply ?? "", chief: chief)
            return words.isEmpty ? askLine(for: .sent, chief: chief) : "\(first) says: " + words
        case .sent:
            return "Sent to \(who). The reply will be "
                + (chief ? "on the Chief tab." : "in their chat, on the Agents tab.")
        case .off: return "\(first) is off. Nothing was sent."
        case .starting: return "\(first) is still starting. Nothing was sent."
        case .unreachable: return "I could not reach your Mac. Nothing was sent."
        case .notSent: return "\(first) did not take that. Nothing was sent."
        case .unconfirmed:
            return "I could not confirm \(who) got it. "
                + (chief ? "Check the Chief tab." : "Check their chat on the Agents tab.")
        case .empty: return "I did not get a question. Nothing was sent."
        case .locked: return "Unlock your phone, then ask again. Nothing was sent."
        case .unpaired: return "Open Dark Army and pair with your Mac first."
        case .answered, .stale, .noPicture: return ""
        }
    }

    /// A reply made speakable: code fences become one sentence, markdown
    /// marks and link targets go, whitespace collapses, and at most
    /// `spokenMaxSentences` sentences / `spokenMaxChars` characters are kept,
    /// cut at a word, with `restLine` after a cut.
    static func spoken(_ reply: String, chief: Bool = false) -> String {
        var text = reply
        let code = chief ? "There is code on the Chief tab." : codeLine
        text = replacing(text, "```[\\s\\S]*?(```|$)", with: " \(code) ")
        text = replacing(text, "!?\\[([^\\]]*)\\]\\([^)]*\\)", with: "$1")
        text = replacing(text, "(?m)^\\s{0,3}#{1,6}\\s+", with: "")
        text = replacing(text, "(?m)^\\s*(>|[-*+]\\s|\\d+[.)]\\s)", with: "")
        text = replacing(text, "[*`~]|__", with: "")
        text = text.split(whereSeparator: { $0.isWhitespace || $0.isNewline })
            .joined(separator: " ")
        if text.isEmpty { return "" }
        let all = sentences(text)
        var head = all.prefix(spokenMaxSentences).joined(separator: " ")
        var cut = all.count > spokenMaxSentences
        if head.count > spokenMaxChars {
            cut = true
            var kept = String(head.prefix(spokenMaxChars - 1))
            if let next = head.dropFirst(spokenMaxChars - 1).first, !next.isWhitespace,
               let space = kept.lastIndex(where: { $0.isWhitespace }) {
                kept = String(kept[..<space])
            }
            kept = kept.trimmingCharacters(in: CharacterSet(charactersIn: " ,;:-"))
            head = kept + "."
        }
        return cut ? head + " " + (chief ? "The rest is on the Chief tab." : restLine) : head
    }

    private static func replacing(_ text: String, _ pattern: String, with template: String) -> String {
        guard let re = try? NSRegularExpression(pattern: pattern) else { return text }
        let range = NSRange(text.startIndex..., in: text)
        return re.stringByReplacingMatches(in: text, range: range, withTemplate: template)
    }

    /// Sentences, each keeping its closing mark. A stop inside a word
    /// ("v1.2", "e.g.x") is not an end; one before a space or the end is.
    static func sentences(_ text: String) -> [String] {
        var out: [String] = []
        var current = ""
        let chars = Array(text)
        for (i, ch) in chars.enumerated() {
            current.append(ch)
            guard ".!?".contains(ch) else { continue }
            let next = i + 1 < chars.count ? chars[i + 1] : nil
            if next == nil || next!.isWhitespace {
                let trimmed = current.trimmingCharacters(in: .whitespaces)
                if !trimmed.isEmpty { out.append(trimmed) }
                current = ""
            }
        }
        let tail = current.trimmingCharacters(in: .whitespaces)
        if !tail.isEmpty { out.append(tail) }
        return out
    }

    /// The answer in a journal read: the **last** agent turn after the
    /// person's landed turn, and only once it is settled — the newest turn is
    /// an agent's and at least one later read brought nothing new (a "Let me
    /// check" before the tool steps is not the answer). `asked` is the line
    /// as sent; `sentAt` the press's epoch seconds. Landing is
    /// `CommChat.landed`'s rule, `clockSlack` included.
    static func reply(turns: [CommChat.Turn], asked: String, sentAt: Double,
                      quietReads: Int) -> String? {
        guard quietReads >= 1 else { return nil }
        let ordered = turns.sorted { $0.seq < $1.seq }
        let echo = CommChat.Echo(id: "voice", text: asked, sentAt: sentAt)
        var landedAt: Int?
        for k in ordered.indices where ordered[k].kind == "user" {
            if CommChat.landed(echo, turns: Array(ordered.prefix(k + 1))) {
                landedAt = k
                break
            }
        }
        guard let landedAt else { return nil }
        let after = ordered.suffix(from: landedAt + 1).filter {
            !($0.kind == "note" || $0.kind == "result")
        }
        guard let newest = after.last, newest.kind == "agent",
              !newest.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        else { return nil }
        return newest.text
    }
}

/// Who a spoken question goes to: the Chief where his tab is open and has a
/// session, else Lead Agents. Nothing closed is ever opened.
enum VoiceAskTarget {
    struct Tab: Equatable {
        var sessionId = ""
        var alive = false
        var chief = false
    }

    struct Choice: Equatable {
        var sessionId = ""
        var chief = false
    }

    static func choose(tabs: [Tab], leadSessionId: String) -> Choice {
        if let his = tabs.first(where: { $0.chief && $0.alive && !$0.sessionId.isEmpty }) {
            return Choice(sessionId: his.sessionId, chief: true)
        }
        return Choice(sessionId: leadSessionId, chief: false)
    }
}

/// The whole Ask decision behind injected closures: no network, no clock of
/// its own, no way to post anything but the line it was given.
enum VoiceAskFlow {
    /// What the check-in learned about Lead Agents.
    struct Mission: Equatable {
        var available = false
        var alive = false
        var exited = false
        var sessionId = ""
        var rowState = ""
        /// The Mac serves `conversation`; false reads as "sent" right after
        /// the write.
        var conversationSupported = true
    }

    /// How the write ended: the Mac took it, turned it down, or the budget
    /// ran out with no answer, so it may have landed.
    enum Write { case landed, refused, unknown }

    /// One page of the journal.
    struct Page: Equatable {
        var available = true
        var turns: [CommChat.Turn] = []
        var nextSeq = 0
        var total = 0
        var key = ""
        var reset = false
    }

    static func run(question: String,
                    mayWrite: Bool,
                    paired: Bool,
                    checkIn: (_ budget: TimeInterval) async -> Mission?,
                    send: (_ sessionId: String, _ text: String, _ budget: TimeInterval) async -> Write,
                    read: (_ since: Int, _ key: String, _ timeout: TimeInterval) async -> Page?,
                    now: () -> Date,
                    sleep: (TimeInterval) async -> Void) async -> (VoiceAskRules.Outcome, String?) {
        guard mayWrite else { return (.locked, nil) }
        guard paired else { return (.unpaired, nil) }
        let message = CommRules.message(from: question)
        if message.isEmpty || CommRules.isOverCap(question) { return (.empty, nil) }
        let started = now()
        let end = started.addingTimeInterval(VoiceAskRules.askBudgetSeconds)
        // Every leg gets the lesser of its own cap and what the whole Ask
        // has left; a leg is not begun on less than `minLegSeconds`.
        func left() -> TimeInterval { end.timeIntervalSince(now()) }
        guard let mission = await checkIn(min(VoiceAskRules.checkInSeconds, left())) else {
            return (.unreachable, nil)
        }
        let status = CommRules.status(
            available: mission.available, alive: mission.alive,
            exited: mission.exited, sessionId: mission.sessionId,
            rowState: mission.rowState)
        guard CommRules.canAsk(status: status) else {
            return (status == "starting" ? .starting : .off, nil)
        }
        // Where the journal stands before the line goes in.
        var cursor = 0
        var key = ""
        var reading = false
        if mission.conversationSupported, left() > VoiceAskRules.minLegSeconds + 8,
           let page = await read(0, "", min(VoiceAskRules.readCapSeconds, left())),
           page.available {
            cursor = page.total
            key = page.key
            reading = true
        }
        // The write is never begun with the budget spent, and never reported
        // as sent unless the Mac answered it.
        guard left() > VoiceAskRules.minLegSeconds else { return (.unreachable, nil) }
        let sentAt = now()
        switch await send(mission.sessionId, message, left()) {
        case .landed: break
        case .refused: return (.notSent, nil)
        case .unknown: return (.unconfirmed, nil)
        }
        guard reading else { return (.sent, nil) }
        let limit = min(sentAt.addingTimeInterval(VoiceAskRules.replyWaitSeconds), end)
        var turns: [CommChat.Turn] = []
        var quiet = 0
        while true {
            let waiting = limit.timeIntervalSince(now())
            if waiting <= 0 { break }
            await sleep(min(VoiceAskRules.readEverySeconds, waiting))
            let room = limit.timeIntervalSince(now())
            if room < VoiceAskRules.minLegSeconds { break }
            guard let page = await read(cursor, key, min(VoiceAskRules.readCapSeconds, room)),
                  page.available else { continue }
            if page.reset { turns = []; }
            let known = Set(turns.map(\.seq))
            let fresh = page.turns.filter { !known.contains($0.seq) }
            turns.append(contentsOf: fresh)
            cursor = page.nextSeq
            if !page.key.isEmpty { key = page.key }
            quiet = fresh.isEmpty ? quiet + 1 : 0
            if let words = VoiceAskRules.reply(turns: turns, asked: message,
                                               sentAt: sentAt.timeIntervalSince1970,
                                               quietReads: quiet) {
                return (.replied, words)
            }
        }
        return (.sent, nil)
    }
}

// MARK: - Talk to the Chief Agent

/// The decisions behind holding the microphone in the Chief Agent's chat, and
/// arriving there from a Control Center button or a widget
/// (`docs/phone-contract.md`, *Talk to the Chief Agent*). Foundation only.
///
/// A line is never typed as a message while his question is open (the daemon
/// refuses it, `TERMINAL_QUESTION_REFUSAL`): a matching option is picked, any
/// other line answers a single pick-one question in the person's own words
/// (`.other`), and an ask voice cannot answer stays in the field with a line
/// saying why.
enum ChiefTalkRules {
    /// A press held this long listens until release; a shorter one is a tap.
    static let holdSeconds = 0.35

    enum Outcome: Equatable {
        case send
        case pick(Int)
        case other
        case keep
        case empty
    }

    /// What a finished hold does. `questionOpen` is any ask waiting on him;
    /// `singleChoiceOptions` is its options only when it is one pick-one
    /// question (else empty, and a spoken pick never matches).
    static func afterRelease(words: String, status: String, questionOpen: Bool,
                             singleChoiceOptions: [String]) -> Outcome {
        let line = CommRules.line(from: words)
        if line.isEmpty { return .empty }
        if questionOpen {
            if let index = CommChat.spokenPick(words: line, options: singleChoiceOptions) {
                return .pick(index)
            }
            return singleChoiceOptions.isEmpty ? .keep : .other
        }
        return CommRules.canAsk(status: status) ? .send : .keep
    }

    /// Whether arriving by a talk link starts the microphone: only when the
    /// link asked for it and nothing is listening yet.
    static func armsOnArrival(talk: Bool, listening: Bool) -> Bool {
        talk && !listening
    }

    static let keepLine = "The Chief Agent is asking you \u{2014} pick an answer above; your words are in the field."
    static let endedLine = "Listening ended on its own \u{2014} your words are in the field; send them when ready."
    static let notReadyLine = "The Chief Agent is not ready \u{2014} your words are in the field."
}
