import Foundation

/// The Menu tab's Accounts page, as pure rules (`AccountsView.swift` draws
/// them): when the tile is lit, the badge's tone, the bar, and the choice
/// rows. Nothing here reads a folder — the section never carries one.
enum AccountsScreen {
    /// A colour-free tone, so the rule is testable without SwiftUI.
    enum Tone: Equatable { case accent, attention, muted }

    /// Lit when the Mac publishes the section, the switch is on and more
    /// than Main is registered: a one-account Mac has nothing to choose.
    static func published(_ section: AccountsSection) -> Bool {
        section.available && section.enabled && section.accounts.count > 1
    }

    /// `ready` is the accent, `near` and `handing_off` attention, everything
    /// else (including a word this build does not know) quiet.
    static func tone(for badge: String) -> Tone {
        switch badge {
        case "ready": return .accent
        case "near", "handing_off": return .attention
        default: return .muted
        }
    }

    /// The limits offered, from the Mac's own lists — never hard-coded here,
    /// so a Mac that offers another set draws it.
    static func fiveHourChips(_ section: AccountsSection) -> [Int] {
        section.fiveHourChoices
    }

    static func sevenDayChips(_ section: AccountsSection) -> [Int] {
        section.sevenDayChoices
    }

    /// The Mac's refusal of one of this page's own presses. The notes are
    /// shared with the Board and the Queue, whose words are not about accounts.
    static func note(in notices: [String: String]) -> String? {
        notices.filter { $0.key.hasPrefix("accounts:") && !$0.value.isEmpty }
            .min { $0.key < $1.key }?.value
    }

    /// Ten cells, filled in proportion; no reading is an em dash.
    static func bar(_ pct: Double?) -> String {
        guard let pct else { return "—" }
        let clamped = min(100.0, max(0.0, pct))
        let filled = Int((clamped / 10.0).rounded())
        return String(repeating: "▰", count: filled)
            + String(repeating: "▱", count: 10 - filled)
    }

    /// One row of "Sessions start on".
    struct ChoiceRow: Equatable, Identifiable {
        let id: String
        let title: String
    }

    static let automaticTitle = "Automatic: Main, then an account with room"

    static func choiceRows(_ section: AccountsSection) -> [ChoiceRow] {
        var rows = [ChoiceRow(id: "auto", title: automaticTitle),
                    ChoiceRow(id: "main", title: "Main")]
        for tile in section.accounts where !tile.main && !tile.id.isEmpty {
            rows.append(ChoiceRow(id: tile.id, title: tile.label))
        }
        return rows
    }
}
