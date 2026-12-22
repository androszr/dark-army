import Foundation

// The Comm tab's rules — the quick questions, how a typed line is shaped
// before it reaches `terminal_input`, and the one status word the tab
// draws. Foundation only, and **byte-pinned to the panel** from the marker
// line down (`panel/Sources/BobPanel/CommRules.swift`, `host/tests/test_comm_rules.py`):
// edit both copies together, never one.
enum CommRules {
    /// Escape, the key that stops a turn in the terminal.
    static let stopKey = "\u{1b}"

    /// The four shortcuts under the field. `label` is the chip; `question`
    /// is the line typed into the terminal, verbatim, when the chip is
    /// pressed — or, for Stop, the key (`isKey`), sent as a keystroke with
    /// no Enter and no bubble.
    static let chips: [(label: String, question: String)] = [
        (label: "Clear", question: "/clear"),
        (label: "Stop", question: stopKey),
        (label: "Needs me", question: "What needs me right now?"),
        (label: "Continue", question: "Continue where you left off."),
    ]

    /// Whether a chip is a keystroke rather than a line: it goes out as raw
    /// bytes, and it may be pressed while the terminal is working.
    static func isKey(_ question: String) -> Bool {
        question == stopKey
    }

    /// A chat that holds any message folds its chips into the "…" menu
    /// (`menuLines`); an empty chat draws the chips.
    static func showsChips(messageCount: Int) -> Bool { messageCount == 0 }

    /// The "…" menu's lines above its divider: the chips that are a line
    /// to ask, never Clear (its own confirmed row) or Stop (the send
    /// button). "Needs me" asks Lead Agents about the fleet, so an
    /// agent's own chat leaves it out.
    static func menuLines(mission: Bool) -> [(label: String, question: String)] {
        chips.filter { chip in
            !isKey(chip.question) && chip.question != clearLine
                && (mission || chip.label != "Needs me")
        }
    }

    /// The Chief Agent's one-press check-in: first in the list "/" opens in
    /// his chat, Mac and phone, never in the "…" menu. The line is the host's
    /// `chief.STATUS_LINE`, word for word (`test_comm_rules.py`).
    static let chiefStatus: (label: String, question: String) = (
        label: "Status & next",
        question: "Status and next: answer in at most twelve short lines. Open with the Tally line of the Bearings digest as it stands now, then each thing that needs me, most urgent first, one line each naming the card or the agent, then one line on what landed and one on what is underway. End with Next: a numbered list of up to three concrete steps you propose, your recommendation first and marked recommended, and Stand by for now last. Do not use AskUserQuestion for this; I will answer with a number or press Go.")

    /// The Chief Agent's phrases, in their list's order: Status & next
    /// first. `key` is the analytics value (`chief_chip_pressed`), the
    /// host's `chief.CHIEF_CHIPS` word for word (`test_comm_rules.py`).
    static let chiefChips: [(key: String, label: String, question: String)] = [
        (key: "status", label: chiefStatus.label, question: chiefStatus.question),
        (key: "go", label: "Go", question: "Proceed with your recommendation."),
        (key: "fix", label: "Fix it", question: "Find the root cause of what I just showed you, fix it directly from here, then commit on main, rebuild and restart."),
        (key: "leads", label: "Leads?", question: "Are any Lead Agents stuck or idle? Say which, why, and give idle ones queued work."),
        (key: "lineup", label: "Lineup", question: "List the queue and what each Lead Agent is working on, in priority order."),
    ]

    /// A sent line that is exactly one of the Chief Agent's buttons is
    /// drawn in the chat as the button's label; nil for anything else,
    /// so words the person typed are never relabelled.
    static func chipLabel(for text: String) -> String? {
        let said = line(from: text)
        guard !said.isEmpty else { return nil }
        return chiefChips.first { $0.question == said }?.label
    }

    /// What was typed after "/" when the whole draft is that one word; nil
    /// for anything else, so picking a phrase never throws other words away.
    static func phraseQuery(in draft: String) -> String? {
        guard draft.hasPrefix("/") else { return nil }
        let rest = String(draft.dropFirst())
        guard !rest.contains(where: { $0.isWhitespace || $0.isNewline }) else { return nil }
        return rest
    }

    /// The phrases "/" lists: all of them in order for `""`, otherwise
    /// those with a word of the label that starts with `query`.
    static func chiefPhrases(matching query: String)
        -> [(key: String, label: String, question: String)] {
        guard !query.isEmpty else { return chiefChips }
        let wanted = query.lowercased()
        return chiefChips.filter { chip in
            chip.label.lowercased().split(separator: " ").contains { $0.hasPrefix(wanted) }
        }
    }

    /// The line the menu's *Clear chat…* types once confirmed.
    static let clearLine = "/clear"
    static let clearQuestion = "Clear this chat?"
    static let clearVerb = "Clear"

    /// The daemon's `TERMINAL_MAX_INPUT_CHARS`, restated: a longer line is
    /// refused there in words. The composer refuses it first
    /// (`overCapLine`) and never sends one; `line` and `message` clamp only
    /// as the last backstop for a caller that skipped that check.
    static let maxChars = 2000

    /// One line for the terminal: whitespace collapsed to single spaces,
    /// clamped to `maxChars`, `""` when nothing was typed. The clamp counts
    /// **Unicode scalars**, because the daemon counts code points (`len()`
    /// on a Python `str`): a `Character` can be several scalars, so a
    /// Character clamp could still hand the daemon a line it refuses.
    static func line(from text: String) -> String {
        let words = text.split(whereSeparator: { $0.isWhitespace || $0.isNewline })
        let joined = words.joined(separator: " ")
        if joined.isEmpty { return "" }
        return String(joined.unicodeScalars.prefix(maxChars))
    }

    /// A message for the chat, its line breaks kept: `\r\n` and `\r` read
    /// as `\n`, each line's trailing spaces dropped, blank lines at either
    /// end dropped and runs of blank lines inside folded to one, then the
    /// same scalar clamp as `line`. `""` when nothing was typed. A message
    /// on one line is exactly `line`'s.
    static func message(from text: String) -> String {
        String(unclamped(from: text).unicodeScalars.prefix(maxChars))
    }

    /// `message`'s tidying without the clamp: what the person typed, as it
    /// would be sent. The counter and the over-the-cap refusal read it, so a
    /// line is never silently cut.
    static func unclamped(from text: String) -> String {
        let unified = text.replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
        let rows = unified.components(separatedBy: "\n").map { row -> String in
            var r = Substring(row)
            while let last = r.last, last.isWhitespace { r = r.dropLast() }
            return String(r)
        }
        var kept: [String] = []
        for row in rows {
            if row.isEmpty, kept.last?.isEmpty ?? true { continue }
            kept.append(row)
        }
        while kept.last?.isEmpty == true { kept.removeLast() }
        if kept.count <= 1 {
            let words = (kept.first ?? "").split(whereSeparator: { $0.isWhitespace || $0.isNewline })
            return words.joined(separator: " ")
        }
        return kept.joined(separator: "\n")
    }

    /// The message's length in Unicode scalars, the daemon's count.
    static func length(of text: String) -> Int {
        unclamped(from: text).unicodeScalars.count
    }

    /// Whether the message is over the cap and must be refused, not clamped.
    static func isOverCap(_ text: String) -> Bool { length(of: text) > maxChars }

    /// The counter under the field: empty until 80% of the cap, then
    /// "n / 2,000" (grouped by the comma, locale-free).
    static func counter(length: Int) -> String {
        guard length * 5 >= maxChars * 4 else { return "" }
        return "\(grouped(length)) / \(grouped(maxChars))"
    }

    /// The refusal in words, shown while the message is over the cap.
    static func overCapLine(length: Int) -> String {
        "Too long to send: \(grouped(length - maxChars)) over the \(grouped(maxChars)) limit. Shorten it."
    }

    private static func grouped(_ n: Int) -> String {
        let digits = Array(String(n))
        var out = ""
        for (i, d) in digits.enumerated() {
            if i > 0, (digits.count - i) % 3 == 0 { out.append(",") }
            out.append(d)
        }
        return out
    }

    /// The analytics bucket for a sent message's length.
    static func charsBucket(_ n: Int) -> String {
        switch n {
        case ..<50: return "lt_50"
        case ..<200: return "lt_200"
        case ..<800: return "lt_800"
        default: return "gte_800"
        }
    }

    /// The one status word, from the snapshot's `mission` section and the
    /// bucket the mission row sits in (`Agents.row(session:)`'s second
    /// element; `""` where the row is not on the snapshot).
    static func status(available: Bool, alive: Bool, exited: Bool,
                       sessionId: String, rowState: String) -> String {
        if !available { return "older Mac" }
        if !alive { return exited ? "ended" : "off" }
        if sessionId.isEmpty { return "starting" }
        if rowState == "running" { return "thinking" }
        return "ready"
    }

    /// Whether a question may be sent: Lead Agents is up and has a
    /// session to type into. A thinking session still takes a line — the
    /// CLI queues it.
    static func canAsk(status: String) -> Bool {
        status == "ready" || status == "thinking"
    }

    /// Whether End is drawn: anything alive, the still-starting one included.
    static func showsEnd(status: String) -> Bool {
        status == "ready" || status == "thinking" || status == "starting"
    }

    /// End's words, both platforms (UI audit B2): ending Lead Agents
    /// cannot be undone, so End arms and the confirm is an inline
    /// `[Cancel] [End]` pair under this question on its own line, away from
    /// the spot that armed it — never a second press on the same button.
    static let endVerb = "End"
    static let endQuestion = "End Lead Agents?"

    /// Whether the Open button is drawn: a Mac that could start one has none.
    static func showsOpen(status: String) -> Bool {
        status == "off" || status == "ended"
    }

    /// Whether a fleet row is Lead Agents' own session — the one the
    /// Comm tab draws — and so stays **out of the project lists**: it lives
    /// in Dark Army's checkout, but it is not work on that project. Matched
    /// by the snapshot's `mission.session_id` (a quiet, evicted Lead
    /// Agents keeps its id on the wire) or by the `mission` origin stamp
    /// the row carries while its state is live; the two together cover the
    /// `/clear` successor before the record learns its id. The Comm tab's
    /// extra tabs (its **+**) are Lead Agents too: their ids ride
    /// `mission.tabs`, because a quiet extra tab re-bound after eviction
    /// carries no stamp and would otherwise land in the project's list.
    static func isMissionRow(sessionId: String, originBy: String,
                             missionSessionId: String,
                             tabSessionIds: [String] = []) -> Bool {
        if originBy == "mission" { return true }
        guard !sessionId.isEmpty else { return false }
        return sessionId == missionSessionId || tabSessionIds.contains(sessionId)
    }

    /// Whether a fleet row stays **off the Fleet lists**: Lead Agents'
    /// own row (`isMissionRow`) is, except while it has live helpers and is
    /// not waiting on a person — then the helpers it spawned show up on
    /// Fleet beside it, as its brief promises. A waiting Lead Agents
    /// stays off, so a standing chat never reads as somebody waiting on you.
    static func staysOffFleet(sessionId: String, originBy: String,
                              missionSessionId: String,
                              tabSessionIds: [String] = [],
                              helpers: Int, waiting: Bool) -> Bool {
        guard isMissionRow(sessionId: sessionId, originBy: originBy,
                           missionSessionId: missionSessionId,
                           tabSessionIds: tabSessionIds) else { return false }
        return helpers <= 0 || waiting
    }
}
