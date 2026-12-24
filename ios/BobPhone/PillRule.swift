import Foundation

/// The top bar's one label: which state it says, in one fixed order
/// (`docs/phone-contract.md`, *The top bar*). Foundation only. The caller
/// decides "silent" with `LinkStanding`, so the thresholds are today's.
enum PillRule {
    /// How long a press may be in play before it counts as not sent, so an
    /// ordinary press does not flash the label.
    static let unsentGrace: Double = 15

    /// One press or card still on the phone.
    struct Unsent: Equatable {
        /// The Mac refused it, or the phone gave up.
        var refused = false
        /// A card written out of reach, waiting for the Mac.
        var waitingCard = false
        /// When it was pressed.
        var since: Double = 0
    }

    enum State: Equatable {
        case unpaired
        case connecting
        case notAnswering(asOf: Double)
        case needsYou(Int)
        case notSent(Int)
        case away
        case clear
    }

    static func unsentCount(_ rows: [Unsent], now: Double) -> Int {
        rows.filter { $0.refused || $0.waitingCard || now - $0.since > unsentGrace }.count
    }

    /// A lost pairing says so first. Then not answering, needs you, not sent, away, all clear. Before the first
    /// picture it is connecting, never silent: nothing old is on screen.
    /// The Chief Agent tab's label: not answering keeps its place first,
    /// then his awake questions, then the order every tab keeps. The flag
    /// says the count is his questions.
    static func chief(_ base: State, questions: Int) -> (state: State, questions: Bool) {
        switch base {
        case .unpaired, .connecting, .notAnswering: return (base, false)
        default:
            return questions > 0 ? (.needsYou(questions), true) : (base, false)
        }
    }

    static func state(silent: Bool, pictured: Bool, asOf: Double, needsYou: Int,
                      unsent: Int, away: Bool, unpaired: Bool = false) -> State {
        if unpaired { return .unpaired }
        if !pictured { return .connecting }
        if silent { return .notAnswering(asOf: asOf) }
        if needsYou > 0 { return .needsYou(needsYou) }
        if unsent > 0 { return .notSent(unsent) }
        return away ? .away : .clear
    }

    /// The not-sent sheet's header. `waiting` goes out by itself; `stopped`
    /// (refused or given up on) is never sent again by itself.
    static func unsentTitle(waiting: Int, stopped: Int) -> String {
        let total = waiting + stopped
        // The last one went, or was discarded, while the sheet was open.
        if total == 0 { return "Nothing left to send" }
        let presses = total == 1 ? "1 press" : "\(total) presses"
        if stopped == 0 { return presses + " not sent yet" }
        if waiting == 0 { return presses + (total == 1 ? " needs" : " need") + " a look" }
        return presses + " not done yet"
    }

    static func waitingLine(_ waiting: Int) -> String {
        waiting == 1 ? "1 press waits to be sent."
            : "\(waiting) presses wait to be sent."
    }

    static func stoppedLine(_ stopped: Int) -> String {
        stopped == 1 ? "1 press will not be sent again by itself."
            : "\(stopped) presses will not be sent again by themselves."
    }

    /// The sheet's sentences under the header, one per state present, and
    /// none once the list is empty.
    static func unsentSentence(waiting: Int, stopped: Int) -> String {
        if waiting + stopped == 0 { return "" }
        if stopped == 0 { return "They go out by themselves when your Mac answers." }
        if waiting == 0 { return stoppedLine(stopped) }
        let goes = waiting == 1 ? "1 press goes out by itself"
            : "\(waiting) presses go out by themselves"
        return goes + " when your Mac answers. " + stoppedLine(stopped)
    }

    /// How old the picture on screen is, in the label's words.
    static func ageWords(asOf: Double, now: Double) -> String {
        guard asOf > 0 else { return "Not answering" }
        let seconds = Int(max(0, now - asOf))
        if seconds < 60 { return "As of \(seconds) sec ago" }
        if seconds < 3600 { return "As of \(seconds / 60) min ago" }
        if seconds < 86400 { return "As of \(seconds / 3600) h ago" }
        return "As of \(seconds / 86400) d ago"
    }
}
