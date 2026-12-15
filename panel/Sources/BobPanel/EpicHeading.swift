import SwiftUI

/// An epic's heading in Prep and Backlog (`docs/epics.md`): the top of the
/// epic's tray. A fold chevron, the name (an inline field while renaming) with
/// its fact line under it (`BoardEpics.tallyLine`), in Backlog an
/// armed-then-confirmed START that says how many it starts
/// (`BoardEpics.startWord`), a ⋯ menu to rename or delete, and the epic's
/// stage bar (`EpicStageBar`) — full width when open, short beside the name
/// when folded. It is a drop target: a card dropped on it joins the epic.
///
/// The "No epic" heading (`showsMenu` false) is drawn as a quiet left-aligned
/// divider instead — `BoardEpics.looseTitle`, the count and a hairline — so
/// loose cards never look like a broken epic.
///
/// No tooltip modifier — the panel's tooltip allowlist counts them
/// (`test_panel_tooltips.py`) — so every control carries an accessibility
/// label instead.
struct EpicHeading: View {
    let epicId: String
    let title: String
    let count: Int
    let folded: Bool
    /// START is drawn only in Backlog, with dispatch on and a planned member
    /// to start.
    let showsStart: Bool
    let startArmed: Bool
    /// Cards of this epic still in Prep, named in the fact line.
    let inPrep: Int
    let renaming: Bool
    /// False on the "No epic" heading: it can be folded and takes a drop (out
    /// of every epic) but is never renamed or deleted.
    var showsMenu = true
    /// The epic's cards per stage across the board (`BoardEpics.stageCounts`).
    var stages: [Int] = []
    /// The planned members START would send.
    var planned = 0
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
        Group {
            if showsMenu {
                epicHeading
            } else {
                looseDivider
            }
        }
        .background(targeted ? Theme.phosphor.opacity(0.14) : Color.clear)
        .dropDestination(for: String.self) { ids, _ in
            onDropCards(ids)
            return true
        } isTargeted: { targeted = $0 }
    }

    private var factLine: String {
        let tally = BoardEpics.tallyLine(stages: stages, here: count)
        return inPrep > 0 ? "\(tally) · +\(inPrep) in Prep" : tally
    }

    private var epicHeading: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Button(action: onToggle) {
                    HStack(spacing: 8) {
                        Image(systemName: folded ? "chevron.right" : "chevron.down")
                            .font(.system(size: 9, weight: .bold))
                            .foregroundStyle(Theme.dim)
                            .frame(width: 10)
                        if !renaming {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(title.isEmpty ? "Epic" : title)
                                    .font(Theme.prose(13, weight: .semibold))
                                    .foregroundStyle(Theme.text)
                                    .lineLimit(1)
                                Text(factLine)
                                    .font(Theme.mono(10))
                                    .foregroundStyle(Theme.dim)
                                    .lineLimit(1)
                            }
                            if folded && !stages.isEmpty {
                                EpicStageBar(stages: stages, height: 4)
                                    .frame(width: 120)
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
                        .font(Theme.prose(13, weight: .semibold))
                        .foregroundStyle(Theme.text)
                        .onSubmit { onRename(draft) }
                        .onAppear { draft = title }
                        .accessibilityLabel("Epic name")
                }
                Spacer(minLength: 8)
                if showsStart {
                    Button(action: onStart) {
                        Text(BoardEpics.startWord(planned: planned, armed: startArmed))
                            .font(Theme.mono(10, weight: .semibold))
                            .tracking(0.6)
                            .foregroundStyle(startArmed ? Theme.amber : Theme.phosphor)
                            .padding(.horizontal, 10)
                            .frame(height: 24)
                            .overlay(RoundedRectangle(cornerRadius: 6)
                                .stroke(startArmed ? Theme.amber : Theme.phosphor, lineWidth: 1))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .clickable()
                    .accessibilityLabel(startArmed
                        ? "Confirm: start \(planned) planned cards in epic \(title)"
                        : "Start \(planned) planned cards in epic \(title)")
                }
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
            if !folded && !stages.isEmpty {
                EpicStageBar(stages: stages, height: 5)
            }
            if !report.isEmpty {
                Text(report)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var looseDivider: some View {
        Button(action: onToggle) {
            HStack(spacing: 8) {
                Image(systemName: folded ? "chevron.right" : "chevron.down")
                    .font(.system(size: 9, weight: .bold))
                    .foregroundStyle(Theme.dim)
                    .frame(width: 10)
                Text(BoardEpics.looseTitle)
                    .font(Theme.prose(12, weight: .semibold))
                    .foregroundStyle(Theme.dim)
                Text(String(max(0, count)))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.subtle)
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            .padding(.vertical, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel(folded ? "Open cards not in an epic" : "Fold cards not in an epic")
    }
}

/// An epic's progress across the board: four segments — Prep, Backlog, In
/// progress, Done — sized by how many of its cards sit in each, stepping in
/// lightness as well as hue so the bar reads without colour. A stage with no
/// cards draws nothing.
struct EpicStageBar: View {
    let stages: [Int]
    let height: CGFloat

    private static let fills: [Color] = [Theme.line, Theme.control, Theme.accent, Theme.text]

    var body: some View {
        Canvas { context, size in
            let total = CGFloat(max(1, stages.reduce(0) { $0 + max(0, $1) }))
            let shown = stages.indices.filter { stages[$0] > 0 && $0 < Self.fills.count }
            let room = max(0, size.width - CGFloat(max(0, shown.count - 1)) * 2)
            var x: CGFloat = 0
            for i in shown {
                let w = room * CGFloat(stages[i]) / total
                context.fill(Path(CGRect(x: x, y: 0, width: w, height: size.height)),
                             with: .color(Self.fills[i]))
                x += w + 2
            }
        }
        .accessibilityHidden(true)
        .frame(height: height)
        .clipShape(RoundedRectangle(cornerRadius: height / 2))
        .accessibilityElement()
        .accessibilityLabel(Self.spoken(stages))
    }

    static func spoken(_ stages: [Int]) -> String {
        let names = ["in Prep", "in Backlog", "in progress", "done"]
        let parts = zip(stages, names).filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return parts.isEmpty ? "No cards" : parts.joined(separator: ", ")
    }
}
