import Foundation

// The card's one bar (`docs/phone-contract.md`, *A card shows its state
// first*): each verb's words, whether it can be taken back or asks first, and
// which face the bar wears. `face` returns a value for every input, so the bar
// is there in every state of a card. Foundation only.

/// Every verb the card screen sends.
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

/// The four uses of the one text box, each with its own draft.
enum CardWriteKind: String, Equatable { case message, answer, failed, notQuite }

/// The question of the card's own session, as far as the bar needs it.
enum CardBarQuestion: Equatable {
    case none
    /// One question, one answer to choose, this many answers.
    case pickOne(Int)
    /// Several parts, several answers, more than four, or a permission.
    case openAgent
}

struct CardBarInputs {
    var opened: CardWriteKind? = nil
    var held = false
    var refused = false
    /// The queue's own word while a press is queued or on its way.
    var mark = ""
    var removing = false
    /// The Edit page is up: no verb there, which would act without the
    /// words typed above it.
    var onEditPage = false
    var onPlanTab = false
    var onWorkTab = false
    var approvalOpen = false
    var canMessage = false
    var question = CardBarQuestion.none
    var parkedAnswer = false
    /// That parked question came with choices, drawn as buttons.
    var parkedChoices = false
    /// Passed / Failed are offered; else Mark as checked may be.
    var checkOutcome = false
    var markChecked = false
    var doneOffered = false
    var deleteOffered = false
    var canTakeOut = false
    var kind = CardStateKind.idea
    var headline = ""
    var short = ""
    var nextAction = CardSections.NextAction.none
    var column = ""
    var cardKind = ""
    var reviewMergeOffered = false
    var fixOffered = false
    var answerOffered = false
    var working = false
}

/// What the bar draws. Every case has words.
enum CardBarFace: Equatable {
    case write(CardWriteKind)
    case holding
    case refused
    case waiting(words: String, takeOut: Bool)
    case approve
    case message
    case answers
    case openAgent
    case parked
    case check(outcome: Bool)
    case verb(CardVerb, filled: Bool)

    var words: String {
        switch self {
        case .write(let kind):
            switch kind {
            case .message: return "Message"
            case .answer: return "Your answer"
            case .failed: return "What went wrong?"
            case .notQuite: return "What is different?"
            }
        case .holding: return "Undo"
        case .refused: return "Not done"
        case .waiting(let words, _): return words
        case .approve: return CardVerbWords.title(.approve)
        case .message: return "Message"
        case .answers: return "Answers"
        case .openAgent: return CardVerbWords.title(.answer)
        case .parked: return "Your answer"
        case .check(let outcome):
            return CardVerbWords.title(outcome ? .passed : .markChecked)
        case .verb(let verb, _): return CardVerbWords.title(verb)
        }
    }

    /// How many filled green buttons this face draws.
    var filled: Int {
        switch self {
        case .approve, .openAgent, .check: return 1
        case .verb(_, let filled): return filled ? 1 : 0
        default: return 0
        }
    }
}

enum CardBarRule {
    /// First match wins; the order is the table in the phone contract.
    static func face(_ i: CardBarInputs) -> CardBarFace {
        if let kind = i.opened { return .write(kind) }
        if i.held { return .holding }
        if i.refused { return .refused }
        if !i.mark.isEmpty { return .waiting(words: i.mark, takeOut: false) }
        if i.removing { return .waiting(words: "Removing", takeOut: false) }
        if i.onEditPage { return .waiting(words: "Editing", takeOut: false) }
        if i.onPlanTab && i.approvalOpen { return .approve }
        if i.onWorkTab && i.canMessage { return .message }
        switch i.question {
        case .pickOne: return .answers
        case .openAgent: return .openAgent
        case .none: break
        }
        if i.parkedAnswer { return i.parkedChoices ? .answers : .parked }
        if i.checkOutcome { return .check(outcome: true) }
        if i.markChecked { return .check(outcome: false) }
        if i.doneOffered { return verb(.done, i) }
        let atWork = [CardStateKind.building, .checking].contains(i.kind)
        if atWork && i.canMessage { return .message }
        if atWork || [.starting, .planning, .reviewing, .merging].contains(i.kind) {
            return .waiting(words: nonEmpty(i.headline, i), takeOut: false)
        }
        if i.kind == .inLine {
            return .waiting(words: nonEmpty(i.headline, i), takeOut: i.canTakeOut)
        }
        if i.deleteOffered { return verb(.remove, i) }
        switch i.nextAction {
        case .refine: return verb(.refine, i)
        case .start: return verb(.start, i)
        case .markChecked: return .check(outcome: false)
        case .done: return verb(.done, i)
        case .review: return verb(.markRead, i)
        case .reviewMerge: return verb(.reviewMerge, i)
        case .merge: return verb(.merge, i)
        case .fix: return verb(.fix, i)
        case .reply: return .message
        case .answer, .none: break
        }
        return .waiting(words: nonEmpty(i.short, i), takeOut: false)
    }

    private static func nonEmpty(_ words: String, _ i: CardBarInputs) -> String {
        if !words.isEmpty { return words }
        return i.kind == .done ? "Done" : "Nothing to press"
    }

    /// The filled button is the column's own verb (`CardActionWeight`); any
    /// other verb is drawn plain.
    private static func verb(_ verb: CardVerb, _ i: CardBarInputs) -> CardBarFace {
        let weight: CardActionWeight.Verb?
        switch verb {
        case .start: weight = .start
        case .refine: weight = .refine
        case .done: weight = .done
        case .reviewMerge: weight = .reviewMerge
        case .fix: weight = .fix
        case .remove: weight = .delete
        default: weight = nil
        }
        let filled = weight.map {
            CardActionWeight.isPrimary(
                $0, column: i.column, kind: i.cardKind,
                reviewMergeOffered: i.reviewMergeOffered, fixOffered: i.fixOffered,
                answerOffered: i.answerOffered, deleteOffered: i.deleteOffered,
                working: i.working)
        } ?? false
        return .verb(verb, filled: filled)
    }
}

/// Which question typed words are for: the parked decision where it is the one
/// being answered, else the session's open question. "" where there is none.
enum CardAnswerSubject {
    static func key(decision: String?, id: String, text: String) -> String {
        if let decision { return "d:" + decision }
        return id.isEmpty && text.isEmpty ? "" : "q:\(id)|\(text)"
    }
}

/// Whether the plan on screen is the text an approval would name: the reader's
/// body against the card's own read, its title line taken out as the Mac's
/// `plan_index._strip_h1` takes it.
enum PlanShown {
    static func stripTitle(_ text: String) -> String {
        var lines = text.components(separatedBy: "\n")
        guard let at = lines.firstIndex(where: {
            $0.hasPrefix("# ") && !($0.dropFirst(2).first?.isWhitespace ?? true)
        }) else { return text }
        lines.remove(at: at)
        var rest = lines.joined(separator: "\n").unicodeScalars[...]
        while rest.first == "\n" || rest.first == "\r" { rest = rest.dropFirst() }
        return String(rest)
    }

    static func matches(body: String, planText: String) -> Bool {
        func trimmed(_ text: String) -> String {
            var rest = text.unicodeScalars[...]
            while rest.last == "\n" || rest.last == "\r" { rest = rest.dropLast() }
            return String(rest)
        }
        return !planText.isEmpty && trimmed(body) == trimmed(stripTitle(planText))
    }
}

/// The parts of a two-version card that start on the Mac's words: those the
/// person never changed here.
enum CardSaveDefaults {
    static func macPicked(base: [String: String], mine: [String: String]) -> Set<String> {
        Set(mine.filter { base[$0.key] == $0.value }.keys)
    }
}

