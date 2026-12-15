import Foundation

/// How a board row sets its autopilot cards apart (`docs/context-panel.md`,
/// *The board*). A goal card and every card its pilot filed (`goal_id`) are
/// drawn first in their row, in one foldable band per goal headed
/// `Autopilot · <goal title>`; the person's own cards follow, drawn as they
/// always were (epics and all). Every row has the band — autopilot cards
/// churn through In progress and Done fastest — and a row with no autopilot
/// card draws exactly as before.
///
/// Plain strings, Foundation only, so the whole decision is tabled in
/// `BoardAutopilotTests` without a view. The column a card sits in is never
/// changed by this: the band is inside the row, so the row's verbs, drops and
/// stage meaning hold for autopilot cards as for any other.
enum BoardAutopilot {
    struct Member: Equatable {
        var id: String
        /// `kind`, `"goal"` for a goal card.
        var kind: String
        /// `goal_id`, the goal a pilot filed this card under, or `""`.
        var goalId: String
    }

    struct Split: Equatable {
        /// One band per goal, in the order its first card appears in the row,
        /// the goal card itself first inside its band.
        var bands: [(goal: String, ids: [String])]
        /// Every other card, in the order given.
        var rest: [String]

        static func == (a: Split, b: Split) -> Bool {
            a.rest == b.rest && a.bands.map(\.goal) == b.bands.map(\.goal)
                && a.bands.map(\.ids) == b.bands.map(\.ids)
        }
    }

    /// The goal a card is drawn under: its own id for a goal card, its
    /// `goal_id` for a card a pilot filed, `""` for a person's own card.
    static func goal(of card: Member) -> String {
        if card.kind == "goal" { return card.id }
        return card.goalId.trimmingCharacters(in: .whitespaces)
    }

    static func split(_ cards: [Member]) -> Split {
        var order: [String] = []
        var members: [String: [String]] = [:]
        var rest: [String] = []
        for card in cards {
            let goal = goal(of: card)
            if goal.isEmpty {
                rest.append(card.id)
                continue
            }
            if members[goal] == nil { order.append(goal) }
            if card.id == goal {
                members[goal, default: []].insert(card.id, at: 0)
            } else {
                members[goal, default: []].append(card.id)
            }
        }
        return Split(bands: order.map { ($0, members[$0] ?? []) }, rest: rest)
    }

    /// A band's fold key: per goal and per row, so folding a goal's finished
    /// cards in Done leaves its running ones open. Never an epic id, and it
    /// shares the epic fold store (`board_epic_folds`).
    static func foldKey(goal: String, row: String) -> String {
        "auto:" + goal + ":" + row
    }

    /// The band's heading title: `Autopilot · <goal title>`.
    static func title(goalTitle: String) -> String {
        let name = goalTitle.trimmingCharacters(in: .whitespacesAndNewlines)
        return name.isEmpty ? "Autopilot" : "Autopilot · " + name
    }

    /// The heading over the person's own cards in a row that has a band and
    /// no epics (with epics, those cards keep the epic layout).
    static let ownTitle = "Your cards"
}
