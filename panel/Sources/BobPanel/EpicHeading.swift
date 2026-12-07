import SwiftUI

/// An epic's heading line in Prep and Backlog (`docs/epics.md`): a fold
/// chevron, the name (an inline field while renaming), the count, in Backlog
/// an armed-then-confirmed START EPIC, and a ⋯ menu to rename or delete.
/// It is a drop target: a card dropped on it joins the epic.
///
/// No tooltip modifier — the panel's tooltip allowlist counts them
/// (`test_panel_tooltips.py`) — so every control carries an accessibility
/// label instead.
struct EpicHeading: View {
    let epicId: String
    let title: String
    let count: Int
    let folded: Bool
    /// START EPIC is drawn only in Backlog, with dispatch on and a planned
    /// member to start.
    let showsStart: Bool
    let startArmed: Bool
    /// Cards of this epic still in Prep, named in the line beside the count.
    let inPrep: Int
    let renaming: Bool
    /// False on the "No epic" heading: it can be folded and takes a drop (out
    /// of every epic) but is never renamed or deleted.
    var showsMenu = true
    /// The daemon's report or refusal from the last START, drawn under the line.
    let report: String
    let onToggle: () -> Void
    let onStart: () -> Void
    let onRename: (String) -> Void
    let onBeginRename: () -> Void
    let onDelete: () -> Void
    let onDropCards: ([String]) -> Void

    @State private var draft = ""
    @State private var targeted = false

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 8) {
                Button(action: onToggle) {
                    HStack(spacing: 6) {
                        Image(systemName: folded ? "chevron.right" : "chevron.down")
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(Theme.dim)
                            .frame(width: 10)
                        if renaming {
                            EmptyView()
                        } else {
                            Text(BoardEpics.countLine(title: title, count: count))
                                .font(Theme.mono(11, weight: .semibold))
                                .foregroundStyle(Theme.phosphor)
                                .lineLimit(1)
                            if inPrep > 0 && !folded {
                                Text("+\(inPrep) in Prep")
                                    .font(Theme.mono(9))
                                    .foregroundStyle(Theme.dim)
                            }
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(folded ? "Open epic \(title)" : "Fold epic \(title)")
                if renaming {
                    TextField("Epic name", text: $draft)
                        .textFieldStyle(.plain)
                        .font(Theme.mono(11, weight: .semibold))
                        .foregroundStyle(Theme.phosphor)
                        .onSubmit { onRename(draft) }
                        .onAppear { draft = title }
                        .accessibilityLabel("Epic name")
                }
                Spacer(minLength: 8)
                if showsStart {
                    Button(action: onStart) {
                        Text(startArmed ? "START EPIC — CONFIRM" : "START EPIC")
                            .font(Theme.mono(10, weight: .semibold))
                            .tracking(0.8)
                            .foregroundStyle(startArmed ? Theme.amber : Theme.dim)
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel(startArmed
                        ? "Confirm: start every planned card in epic \(title)"
                        : "Start epic \(title)")
                }
                if showsMenu {
                    Menu {
                        Button("Rename") { onBeginRename() }
                        Button("Delete epic") { onDelete() }
                    } label: {
                        Image(systemName: "ellipsis")
                            .font(.system(size: 12, weight: .semibold))
                            .frame(width: 24, height: 24)
                    }
                    .menuStyle(.borderlessButton)
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .clickable()
                    .accessibilityLabel("Epic menu for \(title)")
                }
            }
            .padding(.vertical, 4)
            if !report.isEmpty {
                Text(report)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.horizontal, 4)
        .background(targeted ? Theme.phosphor.opacity(0.14) : Color.clear)
        .overlay(alignment: .bottom) { Rectangle().fill(Theme.hair).frame(height: 1) }
        .dropDestination(for: String.self) { ids, _ in
            onDropCards(ids)
            return true
        } isTargeted: { targeted = $0 }
    }
}
