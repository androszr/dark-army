import Foundation

// The phone's three tabs and the home of every card section. The Mac keeps
// `CardSections.Tab` and its five tabs; the phone draws this instead, the
// recorded exception in `docs/phone-contract.md`, *A card shows its state
// first*. Foundation only.

enum PhoneCardLayout {
    enum Tab: String, CaseIterable {
        case summary = "Summary"
        case work = "Work"
        case plan = "Plan"
    }

    enum Page: Equatable { case card, details, edit, report }

    enum Home: Equatable { case state, bar, menu, tab(Tab), page(Page) }

    /// Where a section is drawn on the phone; nil for MORE, as on the Mac.
    /// No `default`, so a new section does not compile without a home.
    static func home(of section: CardSections.Section,
                     stage: CardSections.Stage) -> Home? {
        switch section {
        case .status: return .state
        case .verbs: return .bar
        case .otherVerbs, .danger: return .menu
        case .decision, .closeSignature, .report, .objective: return .tab(.summary)
        case .manualCheck: return .tab(.summary)
        case .queue: return .state
        case .dependencies: return .state
        case .workRecord, .changes, .timeline, .thread: return .tab(.work)
        case .run, .session: return .tab(.work)
        case .plan, .decisions, .instructions, .documents, .attachments:
            return .tab(.plan)
        case .crew, .collaboration: return .page(.details)
        case .editor: return .page(.edit)
        case .more: return nil
        }
    }

    /// Whether the card's own page draws *Ask for a change*: a finished card on
    /// a Mac that keeps the words, with the box closed. Not while merging, when
    /// the Mac would refuse the move; a merged card shows it, as its menu does.
    static func asksForChange(column: String, supported: Bool,
                              kind: CardStateKind, open: Bool) -> Bool {
        column == "done" && supported && !open && kind != .merging
    }

    /// A card that asks something of the person: rows open Work and Plan in
    /// place of the tabs.
    static func asksPerson(_ kind: CardStateKind) -> Bool {
        switch kind {
        case .needsAnswer, .check, .stopped, .reportReady, .mergeStopped:
            return true
        default:
            return false
        }
    }

    static func showsTabs(_ kind: CardStateKind, tab: Tab) -> Bool {
        !asksPerson(kind) || tab != .summary
    }
}
