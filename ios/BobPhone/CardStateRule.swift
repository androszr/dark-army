import Foundation

// What is happening with a card, in words (`docs/phone-contract.md`, *A card
// shows its state first*). The one rule the card screen and the Board read, so
// they cannot disagree. Foundation only: it reads the board card and what the
// card does not carry (`CardStateFacts`), and counts nothing a second way.

enum CardStateTone: String { case plain, good, needsYou, warning }

enum CardStateKind: String, CaseIterable {
    case idea, planning, planned, nothingToDo, waitsForCard, inLine, starting,
         building, checking, unattended, needsAnswer, check, stopped,
         ready, reviewing, merging, mergeStopped, fixing, merged, live,
         reportReady, notStarted, done
}

struct CardStateReading: Equatable {
    var kind: CardStateKind
    var headline: String
    var short: String
    var detail: String
    var tone: CardStateTone
    var progress: Double?
    var timeLeft: String
    var waitsOnPerson: Bool
}

struct CardStateFacts {
    var bucket = ""
    var agent = ""
    var waitingSince = 0.0
    var checking = false
    var place: Int? = nil
    var isLive = false
}

enum CardStateRule {
    /// The card's own place in the line, never a count of positions.
    static func place(of id: String, in line: [BoardCard]) -> Int? {
        line.first(where: { $0.id == id })?.queuePlace
    }

    static func isLive(_ card: BoardCard, in live: LiveGroup) -> Bool {
        live.cards.contains { $0.id == card.id } || live.offDone.contains(card.id)
    }

    /// First match wins; the order is the table in the phone contract.
    static func read(_ card: BoardCard, facts: CardStateFacts, now: Double) -> CardStateReading {
        let who = facts.agent.isEmpty ? "The agent" : facts.agent
        let done = card.column == "done"
        func say(_ kind: CardStateKind, _ headline: String, _ short: String,
                 _ detail: String = "", tone: CardStateTone = .plain,
                 waits: Bool = false, progress: Double? = nil,
                 timeLeft: String = "") -> CardStateReading {
            CardStateReading(kind: kind, headline: headline, short: short,
                             detail: detail, tone: tone, progress: progress,
                             timeLeft: timeLeft, waitsOnPerson: waits)
        }

        if !done && (card.decisionDue || facts.bucket == "waiting") {
            var detail = "The work is paused."
            if facts.waitingSince > 0, now > facts.waitingSince {
                detail = "Waiting \(minutes(now - facts.waitingSince)). " + detail
            }
            return say(.needsAnswer, "\(who) needs your answer", "Waiting for your answer",
                       detail, tone: .needsYou, waits: true)
        }
        if card.noWorkDue {
            let note = card.noWorkNote.trimmingCharacters(in: .whitespacesAndNewlines)
            return say(.nothingToDo, "There is nothing to do here", "Nothing to do",
                       note, tone: .warning, waits: true)
        }
        if card.manualCheckDue {
            let count = CardCheckRule.steps(card.manualSteps).count
            let headline = count > 1 ? "\(count) things for you to check"
                                     : "One thing for you to check"
            return say(.check, headline, "Your check", tone: .warning, waits: true)
        }
        let running = card.linkState == "live" || card.linkState == "dispatching"
            || card.isRefining
        if !card.dispatchError.isEmpty && !running {
            return say(.notStarted, "Not started", "Not started", card.dispatchError,
                       tone: .needsYou, waits: true)
        }
        if card.queueState == "queued" {
            let place = facts.place.map { "\(ordinal($0)) in line" } ?? "In line"
            return say(.inLine, place, "In line", card.queueReason)
        }
        let preparing = card.worktreePrepare?.line ?? ""
        if card.linkState == "dispatching" || card.refineState == "dispatching" {
            return say(.starting, "Starting", "Starting", preparing)
        }
        if card.refineState == "live" {
            return say(.planning, "Being planned", "Planning", preparing)
        }
        if card.column == "in_progress" {
            if card.beingWorked ?? card.runActive {
                let estimate = card.runEstimate
                var progress: Double?
                var left = ""
                if let estimate {
                    progress = estimate.progress.isFinite
                        ? min(max(estimate.progress, 0), 1) : nil
                    left = timeLeft(over: estimate.over, seconds: estimate.remainingSeconds)
                }
                let headline = facts.checking ? "Checking the work" : "Building"
                return say(facts.checking ? .checking : .building, headline, headline,
                           progress: progress, timeLeft: left)
            }
            if card.sessionId.isEmpty && card.linkState.isEmpty {
                return say(.unattended, "Nobody is working on it", "Nobody on it",
                           "No session has picked it up.", waits: true)
            }
            return say(.stopped, "The agent stopped before closing the card", "Stopped",
                       "The work is not marked done yet.", tone: .warning, waits: true)
        }
        if done { return doneState(card, facts: facts, say: say) }
        if card.dependencies.contains(where: { !$0.met }) {
            return say(.waitsForCard, "Waits for another card", "Waits", card.dependencyLine)
        }
        if !card.planPath.isEmpty {
            return say(.planned, "Planned and ready to start", "Ready to start",
                       "Nothing blocks it.", tone: .good)
        }
        if card.isScout {
            return say(.planned, "Ready to look into", "Ready to start", tone: .good)
        }
        if card.refineState == "ended" {
            return say(.idea, "Planning ended without a plan", "Not planned",
                       "Press Refine to try again.", tone: .warning)
        }
        return say(.idea, "An idea, not planned yet", "Idea")
    }

    private static func doneState(
        _ card: BoardCard, facts: CardStateFacts,
        say: (CardStateKind, String, String, String, CardStateTone, Bool, Double?, String)
            -> CardStateReading
    ) -> CardStateReading {
        func words(_ kind: CardStateKind, _ headline: String, _ short: String,
                   _ detail: String = "", _ tone: CardStateTone = .plain,
                   _ waits: Bool = false) -> CardStateReading {
            say(kind, headline, short, detail, tone, waits, nil, "")
        }
        let figures = RunFigures.line(card.runFigures) ?? ""
        if card.mergeFixRunning {
            return words(.fixing, "The merge is being fixed", "Fixing")
        }
        let merging = card.mergeState == "merging" || card.mergeState == "queued"
            || card.reviewMergePhase == "approved"
        if !merging && (card.reviewRunning || card.reviewMergePlace > 0
                        || card.reviewMergeRunning) {
            // Pressed and waiting its turn is not being reviewed: the place
            // is the state, in every list (27 Dec 2026).
            if card.reviewMergePlace > 0 {
                let place = "\(ordinal(card.reviewMergePlace)) in line for review"
                return words(.reviewing, place, place)
            }
            if card.reviewMergePhase == "waiting" && !card.reviewRunning {
                return words(.reviewing, "Waiting to be reviewed", "Waiting for review")
            }
            var left = ""
            if let estimate = card.reviewMergeEstimate {
                left = timeLeft(over: estimate.over, seconds: estimate.remainingSeconds)
            }
            return say(.reviewing, "Being reviewed", "In review", "", .plain, false, nil, left)
        }
        if merging {
            let headline = card.mergeState == "merging" ? "Merging" : "Waiting to be merged"
            return words(.merging, headline, "Merging")
        }
        if let why = stopReason(card.mergeState) {
            return words(.mergeStopped, "The merge stopped", "Merge stopped", why,
                         .needsYou, true)
        }
        if card.reviewVerdict == "stop" && card.mergeState != "merged" {
            if let limits = limitsReading(card.limitsStop) { return limits }
            return words(.mergeStopped, "The review said stop", "Review said stop",
                         "The review found something that has to change.", .needsYou, true)
        }
        if facts.isLive { return words(.live, "Merged and live", "Live", figures, .good) }
        if card.mergeState == "merged" {
            return words(.merged, "Merged, not out yet", "Merged", figures, .good)
        }
        if card.isScout && !card.reportPath.isEmpty {
            return words(.reportReady, "The report is ready", "Report ready", "", .good, true)
        }
        if card.reviewMergeOffered || card.mergeOffered {
            return words(.ready, "Finished. Ready to merge", "Ready to merge", figures,
                         .good, true)
        }
        return words(.done, "Done", "Done", figures, .good)
    }

    /// A STOP on the test limits alone, by the Mac's one word for what it
    /// waits for; `nil` (an unknown word too) reads as an ordinary stop.
    static func limitsReading(_ word: String) -> CardStateReading? {
        func say(_ headline: String, _ short: String, _ detail: String,
                 _ kind: CardStateKind = .mergeStopped,
                 _ tone: CardStateTone = .needsYou) -> CardStateReading {
            CardStateReading(kind: kind, headline: headline, short: short,
                             detail: detail, tone: tone, progress: nil,
                             timeLeft: "", waitsOnPerson: true)
        }
        switch word {
        case "approved":
            return say("Test limits approved. Waiting to merge", "Approved, ready to merge",
                       "Review & merge checks it once more.", .ready, .good)
        case "waiting":
            return say("A test limit waits for your yes", "Your yes to a test limit",
                       "The question is in your list.")
        case "unasked":
            return say("A test limit needs your yes", "Test limit", "Nobody has asked you yet.")
        case "refused":
            return say("You kept the test limit", "Test limit kept",
                       "Other tests have to be taken out first.")
        case "changed":
            return say("The branch changed after its review", "Changed since review",
                       "A yes to its test limits no longer covers it.")
        default: return nil
        }
    }

    /// The rule's own sentence for a stopped merge; never a branch name.
    static func stopReason(_ mergeState: String) -> String? {
        switch mergeState {
        case "blocked": return "The main copy was busy or not ready."
        case "unsaved": return "Unsaved edits on your Mac clash with it."
        case "folder_dirty": return "The card's own folder has changes that were not saved."
        case "conflict": return "It clashes with newer work."
        case "checks_failed": return "Its checks failed."
        default: return nil
        }
    }

    static func timeLeft(over: Bool, seconds: Int) -> String {
        if over { return "Longer than usual" }
        if seconds < 60 { return "Almost done" }
        let count = (seconds + 30) / 60
        if count >= 90 { return "About \((count + 30) / 60) hours left" }
        return count == 1 ? "About 1 minute left" : "About \(count) minutes left"
    }

    static func minutes(_ seconds: Double) -> String {
        let count = max(1, Int(seconds / 60))
        if count >= 120 { return "\(count / 60) hours" }
        return count == 1 ? "1 minute" : "\(count) minutes"
    }

    static func ordinal(_ n: Int) -> String {
        let words = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth",
                     "Seventh", "Eighth", "Ninth", "Tenth"]
        if n >= 1 && n <= words.count { return words[n - 1] }
        let tail = n % 100
        let suffix = (11...13).contains(tail) ? "th"
            : (n % 10 == 1 ? "st" : n % 10 == 2 ? "nd" : n % 10 == 3 ? "rd" : "th")
        return "\(n)\(suffix)"
    }
}
