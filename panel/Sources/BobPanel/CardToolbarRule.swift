import Foundation

// What the top row of a card's window shows, and where every section of the
// card lives (`docs/panel-window-contract.md`, *The card window*). Pure: the
// verb comes from `CardMainVerb`, the words from `CardStateRule` and
// `CardVerbWords`, and nothing here is worked out a second time.

enum CardToolbarRule {
    /// What the window shows under its top row.
    enum Page: Equatable {
        case tab(CardSections.Tab), edit
    }

    /// The one place each section of a card is drawn.
    enum Home: Equatable {
        case toolbar, menu, summary, work, plan, messages, edit, none
    }

    static func home(of section: CardSections.Section) -> Home {
        switch section {
        case .verbs: return .toolbar
        case .otherVerbs, .danger: return .menu
        case .status, .decision, .manualCheck, .closeSignature, .report, .objective,
             .queue, .dependencies, .collaboration: return .summary
        case .workRecord, .changes, .run, .session, .timeline: return .work
        case .plan, .decisions, .instructions, .crew, .documents, .attachments: return .plan
        case .thread: return .messages
        case .editor: return .edit
        case .more: return .none
        }
    }

    /// What stands at the end of the row.
    enum Slot: Equatable {
        /// Cancel and Save.
        case edit
        /// A press of this card waiting with Undo: the same verb, dim.
        case held(CardVerb)
        case verb(CardVerb)
        /// Its place in a line, and Take out of line.
        case line(String)
        /// A ring where there is an estimate, and words. `short` is what is
        /// left of them in a narrow window.
        case progress(words: String, short: String, fraction: Double?, late: Bool)
        case finished(String)
        case words(String)

        /// What a person reads in the slot; never empty.
        var text: String {
            switch self {
            case .edit: return "Save"
            case .held(let verb), .verb(let verb): return CardVerbWords.title(verb)
            case .line(let words), .finished(let words), .words(let words): return words
            case .progress(let words, _, _, _): return words
            }
        }

        var verb: CardVerb? {
            if case .verb(let verb) = self { return verb }
            return nil
        }
    }

    struct Facts {
        var page = Page.tab(.summary)
        /// The verb of a press this card is holding.
        var held: CardVerb? = nil
        /// The plan is on show and waits for an approval.
        var approvalOpen = false
        /// The tile's verb (`CardMainVerb.of`), nil where it has none.
        var verb: CardVerb? = nil
        /// Pressed and sent, and the board does not show it yet.
        var sent: CardVerb? = nil
        var queued = false
        var reviewPlace = 0
        var reviewProgress: Double? = nil
        var reviewLate = false
    }

    /// First match wins.
    static func slot(_ facts: Facts, reading: CardStateReading) -> Slot {
        if facts.page == .edit { return .edit }
        if let held = facts.held { return .held(held) }
        if facts.page == .tab(.plan), facts.approvalOpen { return .verb(.approve) }
        if let sent = facts.sent {
            let words = CardVerbWords.held(sent)
            return .progress(words: words, short: words, fraction: nil, late: false)
        }
        if let verb = facts.verb { return .verb(verb) }
        if facts.queued || facts.reviewPlace > 0 { return .line(reading.headline) }
        switch reading.kind {
        case .starting, .planning, .building, .checking, .reviewing, .merging, .fixing:
            let late = reading.kind == .reviewing ? facts.reviewLate
                : reading.timeLeft == CardStateRule.timeLeft(over: true, seconds: 0)
            let left = reading.timeLeft.isEmpty ? "" : " \u{00B7} "
                + reading.timeLeft.prefix(1).lowercased() + reading.timeLeft.dropFirst()
            return .progress(words: reading.short + left, short: reading.short,
                             fraction: reading.progress
                                ?? (reading.kind == .reviewing ? facts.reviewProgress : nil),
                             late: late)
        case .merged, .live:
            return .finished(reading.short)
        default:
            return .words(reading.short)
        }
    }

    /// Whether the row's verb is the filled one. Never two filled buttons:
    /// while the page asks something it holds the filled one.
    static func filled(_ slot: Slot, pageAsks: Bool) -> Bool {
        guard case .verb = slot else { return slot == .edit }
        return !pageAsks
    }

    // MARK: - The window's own keys

    enum Key: Equatable { case main, edit, save, jump, remove, sendNotes, escape }

    /// The key a press is, or nil where it belongs to the field or to nobody.
    /// `typing` is whether a text field holds the caret: Command-Delete and
    /// Option-Return are the field's there.
    static func key(code: UInt16, characters: String?, command: Bool, option: Bool,
                    control: Bool, shift: Bool, typing: Bool) -> Key? {
        guard !control else { return nil }
        let isReturn = code == 36 || code == 76
        if shift { return isReturn && command && !option ? .sendNotes : nil }
        if command, !option {
            if isReturn { return .main }
            if code == 51 { return typing ? nil : .remove }
            for (command, key) in [(WindowCommand.editCard, Key.edit), (.save, .save)] {
                if WindowCommands.row(command)?.key.matches(
                    keyCode: code, characters: characters, command: true, option: false,
                    control: false, shift: false) == true { return key }
            }
            return nil
        }
        if option, !command { return isReturn && !typing ? .jump : nil }
        if !option, !command, code == 53 { return .escape }
        return nil
    }
}
