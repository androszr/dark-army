import SwiftUI

/// The controls the board's headings carry when the project picker has named
/// **one** project: Start project under Backlog and separate folders under In
/// progress; and the figures behind *Agents at once* in the Queue
/// (`BoardQueueRow`).
///
/// **Absent, never inert.** With zero or several projects ticked there is no
/// folder to aim a press at, so neither control is drawn.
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
}

/// `ISOLATE ON` / `ISOLATE OFF` on the In progress heading: whether a Start
/// in this project works on its own branch in its own `.worktrees/` folder
/// (`docs/card-worktrees.md`). `ProjectSwitchChip`'s shape; a press sends
/// `set_board_isolation_root` on the panel's stdin/stdout channel —
/// `preferences.json` is the menu-bar app's to write. Drawn only for a git
/// project, so it is absent rather than inert everywhere else.
struct IsolationSwitch: View {
    let on: Bool
    let onToggle: (Bool) -> Void

    var body: some View {
        ProjectSwitchChip(title: on ? "ISOLATE ON" : "ISOLATE OFF", on: on) {
            onToggle(!on)
        }
        .fixedSize()
        .accessibilityHint(on
            ? "Each started card works on its own branch in its own folder; press to work in the main checkout instead"
            : "Started cards work in the main checkout; press to give each its own branch and folder")
    }
}

/// One press for the whole project, with the daemon's report of the last
/// press drawn verbatim beneath it.
struct StartProjectButton: View {
    let report: String
    let fire: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Button(action: fire) {
                Text("Start project")
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.phosphor)
                    .padding(.horizontal, 6)
                    .padding(.vertical, 1)
                    .overlay(Rectangle().stroke(Theme.control, lineWidth: 1))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .help("Start every planned card in this project, one after another")
            if !report.isEmpty {
                Text(report)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

