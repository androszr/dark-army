import SwiftUI

/// The rail on the Worktrees tab: a short tally of what the list holds, which
/// project it is narrowed to (the board's own picker — nothing here chooses
/// one), Refresh, and the way back to the board. The list is in the wide pane
/// (`WorktreesPane`).
struct WorktreesRail: View {
    @ObservedObject var state: WorktreesState
    @ObservedObject var board: BoardState
    let showing: Bool
    let client: DaemonClient
    var onBoard: () -> Void = {}

    /// Each distinct status word of the rows with its count, first-seen
    /// order, joined with " · ". Empty for no rows.
    static func tally(rows: [WorktreeRow]) -> String {
        var order: [String] = []
        var counts: [String: Int] = [:]
        for row in rows {
            if counts[row.word] == nil { order.append(row.word) }
            counts[row.word, default: 0] += 1
        }
        return order.map { "\(counts[$0] ?? 0) \($0)" }.joined(separator: " · ")
    }

    private var shown: [WorktreeRow] {
        WorktreesPane.shown(rows: state.page.rows, showsProject: board.showsProject)
    }

    private var filterLine: String {
        if let project = board.singleProject {
            return "narrowed to \(project) — the board's picker"
        }
        return "every project"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    Text("# darkarmy · worktrees")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                    Text(Self.tally(rows: shown).isEmpty
                         ? (state.loaded ? "no worktrees" : "reading…")
                         : Self.tally(rows: shown))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(filterLine)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                    WorktreesButton(label: "Refresh", says: "Read the worktrees again",
                                    colour: Theme.faint, size: 11, weight: .regular,
                                    fill: true) {
                        state.request(client: client, board: board, showing: showing)
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 8)
            }
            WorktreesButton(label: "‹ Board", says: "Back to the board",
                            colour: Theme.phosphor, size: 11, weight: .semibold,
                            fill: true, action: onBoard)
                .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                .padding(.horizontal, 14)
                .padding(.bottom, 10)
        }
    }
}
