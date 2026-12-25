import Foundation

/// The Menu tab's Accounts page, as pure rules (`AccountsView.swift` draws
/// them): when the tile is lit, the badge's tone, the bar, and the choice
/// rows. Nothing here reads a folder — the section never carries one.
enum AccountsScreen {
    /// Whether the Mac lists accounts at all: the heading stands on Your Mac
    /// even where only Main is switched on.
    static func listed(_ section: AccountsSection) -> Bool {
        section.available && section.enabled && !section.accounts.isEmpty
    }

    /// The share of the five-hour limit a tile's bar fills; `nil`, no bar.
    static func share(_ tile: AccountTile) -> Double? {
        tile.fiveHourPct.map { min(1.0, max(0.0, $0 / 100.0)) }
    }

    /// The words under a pressed row: the Mac's, off the press's own record
    /// first, else what the screen noted.
    static func notice(queue: String?, local: String?) -> String? {
        let words = queue ?? local
        return words?.isEmpty == false ? words : nil
    }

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
