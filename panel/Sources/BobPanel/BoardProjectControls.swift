import Foundation

/// The figures behind the line above the columns when the project picker has
/// named **one** project (`BoardProjectLine`).
///
/// **Absent, never inert.** With zero or several projects ticked there is no
/// folder to aim a press at, so the line is not drawn.
enum BoardProjectControls {
    /// How many agents may work at once in the project these cards belong
    /// to. **The daemon's own answer, picked up rather than computed**: every
    /// card carries the resolved figure, the first one that has it wins, and
    /// the scalar is used only where every card reads 0. Nothing here knows
    /// the override map, the root canonicaliser or the clamp.
    static func resolvedLimit(cards: [BoardCard], fallback: Int) -> Int {
        for card in cards where card.parallelLimit > 0 {
            return card.parallelLimit
        }
        return max(1, fallback)
    }

    /// The folder a press would aim at: the first of these cards that names
    /// one. Empty means nothing to aim at, which is what makes the control
    /// absent rather than inert.
    static func projectRoot(cards: [BoardCard]) -> String {
        for card in cards where !card.root.isEmpty { return card.root }
        return ""
    }

    /// Card isolation for the project these cards belong to: the first
    /// non-empty `isolation` a card carries — `"on"`, `"off"`, or `""` where
    /// the project is not a git checkout (or the daemon predates the field),
    /// which is what makes the switch absent rather than inert. The daemon's
    /// answer, picked up and never computed.
    static func isolationState(cards: [BoardCard]) -> String {
        for card in cards where !card.isolation.isEmpty { return card.isolation }
        return ""
    }

    /// What separate folders means for the project's next Start
    /// (`docs/card-worktrees.md`).
    static func foldersHint(on: Bool) -> String {
        on ? "Each started card works on its own branch in its own folder; press to work in the main checkout instead"
           : "Started cards work in the main checkout; press to give each its own branch and folder"
    }
}
