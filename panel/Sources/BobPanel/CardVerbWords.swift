import Foundation

// The words a card's verbs wear, and how each press is confirmed. Byte copies
// of the two blocks in `ios/BobPhone/CardBarRule.swift`, pinned by
// `host/tests/test_mac_board_cards.py`.

enum CardVerb: String, CaseIterable {
    case start, startHere, refine, approve, approveStart, done, reviewMerge,
         merge, fix, passed, failed, markChecked, markRead, promote, answer,
         reviewRun, takeOut, moveUp, moveDown, startUnplanned, startChanged, remove,
         pause, mergeNext
}

enum CardVerbWords {
    /// How a press is confirmed: taken back for five seconds, asked about
    /// first, or sent at once.
    enum Confirm: Equatable { case undo, ask, now }

    static func title(_ verb: CardVerb) -> String {
        switch verb {
        case .start: return "Start"
        case .startHere: return "Start in a new tab"
        case .refine: return "Plan it"
        case .approve: return "Approve the plan"
        case .approveStart: return "Approve and start"
        case .done: return "Mark as done"
        case .reviewMerge: return "Review & merge"
        case .merge: return "Merge"
        case .fix: return "Let Mira fix it"
        case .passed: return "Passed"
        case .failed: return "Failed\u{2026}"
        case .markChecked: return "Mark as checked"
        case .markRead: return "Mark as read"
        case .promote: return "Turn into a card"
        case .answer: return "Answer"
        case .reviewRun: return "Run review"
        case .takeOut: return "Take out"
        case .moveUp: return "Move up"
        case .moveDown: return "Move down"
        case .startUnplanned: return "Start without a plan"
        case .startChanged: return "Start the changed plan"
        case .remove: return "Remove\u{2026}"
        case .pause: return "Pause"
        case .mergeNext: return "Do next"
        }
    }

    static func symbol(_ verb: CardVerb) -> String? {
        switch verb {
        case .start, .approveStart, .startUnplanned, .startChanged: return "play.fill"
        case .startHere: return "terminal.fill"
        case .refine: return "sparkles"
        case .approve, .done, .passed, .markChecked, .markRead: return "checkmark"
        case .reviewMerge, .merge: return "arrow.triangle.merge"
        case .fix: return "wrench.and.screwdriver"
        case .failed: return "xmark"
        case .promote: return "hammer.fill"
        case .remove: return "trash.fill"
        case .reviewRun: return "doc.text.magnifyingglass"
        case .takeOut: return "minus.circle"
        case .moveUp: return "arrow.up"
        case .moveDown: return "arrow.down"
        case .answer: return nil
        case .pause: return "pause.fill"
        case .mergeNext: return "arrow.up.to.line"
        }
    }

    /// The words the bar says while Undo is still possible; "" for a verb
    /// that is never held.
    static func held(_ verb: CardVerb) -> String {
        switch verb {
        case .start, .startHere: return "Starting"
        case .refine: return "Planning"
        case .approve: return "Approving"
        case .approveStart: return "Approving, then starting"
        case .done: return "Finishing"
        case .reviewMerge: return "Review and merge"
        case .merge: return "Merging"
        case .fix: return "Sending it back"
        case .passed, .failed: return "Saving the check"
        case .markChecked, .markRead: return "Saving"
        case .promote: return "Making a card"
        case .answer: return "Answering"
        case .pause: return "Pausing"
        case .mergeNext: return "The move"
        case .reviewRun, .takeOut, .moveUp, .moveDown, .startUnplanned,
             .startChanged, .remove: return ""
        }
    }

    /// `working` is the Mac's `being_worked`: nil (an older Mac) is not
    /// "stopped".
    static func confirm(_ verb: CardVerb, working: Bool? = false,
                        sessionLive: Bool = false) -> Confirm {
        switch verb {
        case .startUnplanned, .startChanged, .remove: return .ask
        case .reviewRun, .takeOut, .moveUp, .moveDown: return .now
        case .done: return sessionLive && working != false ? .ask : .undo
        default: return .undo
        }
    }
}
