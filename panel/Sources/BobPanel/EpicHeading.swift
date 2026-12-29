import SwiftUI

/// An epic's heading in Prep and Backlog (`docs/epics.md`), the top of its
/// bordered group: a fold chevron, the name (a field while renaming), how many
/// of its cards are done, a ⋯ with Rename and Delete epic, then its project
/// and its stage bar, and in Backlog a Start that says how many it starts.
/// Start and Delete ask first. It is a drop target: a card dropped on it joins
/// the epic.
///
/// A heading with no menu (`showsMenu` false: the loose cards, a goal's band)
/// is a quiet divider with its name and number instead.
///
/// No tooltip modifier: the panel's tooltip allowlist counts them
/// (`test_panel_tooltips.py`), so every control carries an accessibility
/// label instead.
struct EpicHeading: View {
    let epicId: String
    let title: String
    let count: Int
    let folded: Bool
    /// Start is drawn only in Backlog, with dispatch on and a planned member
    /// to start.
    let showsStart: Bool
    /// Cards of this epic still in Prep.
    let inPrep: Int
    let renaming: Bool
    var showsMenu = true
    /// The epic's project, where the board shows several.
    var project = ""
    /// The epic's cards per stage across the board (`BoardEpics.stageCounts`).
    var stages: [Int] = []
    /// The planned members Start would send.
    var planned = 0
    /// The daemon's report or refusal from the last Start, drawn under the bar.
    let report: String
    let onToggle: () -> Void
    let onStart: () -> Void
    let onRename: (String) -> Void
    let onBeginRename: () -> Void
    let onDelete: () -> Void
    let onDropCards: ([String]) -> Void

    @State private var draft = ""
    @State private var targeted = false
    @State private var asking: LookAsk?
    @FocusState private var naming: Bool

    private var name: String { title.isEmpty ? "Epic" : title }

    var body: some View {
        Group {
            if showsMenu {
                epicHeading
            } else {
                divider
            }
        }
        .background {
            if targeted {
                RoundedRectangle(cornerRadius: Look.Radius.field, style: .continuous)
                    .fill(Look.accentSoft)
            }
        }
        .dropDestination(for: String.self) { ids, _ in
            onDropCards(ids)
            return true
        } isTargeted: { targeted = $0 }
        .lookAsk($asking)
    }

    /// "1 of 4 done".
    static func doneWords(_ stages: [Int]) -> String {
        let total = stages.reduce(0) { $0 + max(0, $1) }
        let done = stages.count == BoardEpics.stageRows.count ? max(0, stages[3]) : 0
        return "\(done) of \(total) done"
    }

    /// What the group does not show by itself: how many a fold hides, and
    /// the members that still need a plan.
    private var elsewhere: String {
        var parts: [String] = []
        if folded { parts.append("\(max(0, count)) here") }
        if inPrep > 0 { parts.append("\(inPrep) in Prep") }
        return parts.joined(separator: " \u{00B7} ")
    }

    private var chevron: some View {
        Image(systemName: folded ? "chevron.right" : "chevron.down")
            .lookFont(.fine, .bold)
            .foregroundStyle(Look.muted)
            .frame(width: 12)
            .accessibilityHidden(true)
    }

    private var epicHeading: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Button(action: onToggle) {
                    HStack(spacing: 6) {
                        chevron
                        if !renaming {
                            Text(name)
                                .lookFont(.body, .semibold)
                                .foregroundStyle(Look.text)
                                .lineLimit(2)
                                .multilineTextAlignment(.leading)
                            Spacer(minLength: 6)
                            Text(Self.doneWords(stages))
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize()
                        }
                    }
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(folded ? "Open epic \(name)" : "Fold epic \(name)")
                .accessibilityValue(Self.doneWords(stages))
                if renaming {
                    nameField
                } else {
                    menu
                }
            }
            HStack(spacing: 8) {
                if !project.isEmpty {
                    Text(ProjectRailRules.monogram(project))
                        .lookFont(.fine, .bold)
                        .foregroundStyle(Look.text)
                        .frame(width: 22, height: 18)
                        .background(RoundedRectangle(cornerRadius: 5, style: .continuous)
                            .fill(Look.raised))
                        .accessibilityLabel(project)
                }
                if !stages.isEmpty { EpicStageBar(stages: stages, height: 5) }
                if !elsewhere.isEmpty {
                    Text(elsewhere)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize()
                }
            }
            if showsStart {
                Button("Start \(planned) planned") { askStart() }
                    .buttonStyle(.look(.outlined, .small))
                    .clickable()
                    .accessibilityLabel("Start \(planned) planned cards in epic \(name)")
            }
            if !report.isEmpty {
                Text(report)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var nameField: some View {
        HStack(spacing: 6) {
            TextField("Epic name", text: $draft)
                .textFieldStyle(.plain)
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
                .padding(.horizontal, 8)
                .frame(minHeight: Look.Size.control)
                .background(RoundedRectangle(cornerRadius: Look.Radius.field,
                                             style: .continuous).fill(Look.well))
                .lookFocusRing(RoundedRectangle(cornerRadius: Look.Radius.field,
                                                style: .continuous), on: naming)
                .focused($naming)
                .onSubmit { onRename(draft) }
                .onAppear {
                    draft = title
                    naming = true
                }
                .accessibilityLabel("Epic name")
            Button("Done") { onRename(draft) }
                .buttonStyle(.look(.quiet, .small))
                .clickable()
        }
    }

    private var menu: some View {
        Menu {
            Button("Rename") { onBeginRename() }
            Button("Delete epic\u{2026}", role: .destructive) { askDelete() }
        } label: {
            Image(systemName: "ellipsis")
                .lookFont(.detail, .semibold)
                .frame(width: 24, height: 24)
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Epic menu for \(name)")
    }

    private func askStart() {
        let cards = planned == 1 ? "1 planned card" : "\(planned) planned cards"
        asking = LookAsk(
            id: "epic:\(epicId):start", title: "Start \(cards) of \(name)?",
            detail: "One session builds them, in the order of the epic.",
            act: "Start \(planned)", keep: "Cancel", perform: onStart)
    }

    private func askDelete() {
        asking = LookAsk(
            id: "epic:\(epicId):delete", title: "Delete the epic \(name)?",
            detail: "Its cards stay on the board, in no epic.",
            act: "Delete epic", keep: "Cancel", perform: onDelete)
    }

    private var divider: some View {
        VStack(alignment: .leading, spacing: 6) {
            Button(action: onToggle) {
                HStack(spacing: 6) {
                    chevron
                    Text(title)
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                    Text("\(max(0, count))")
                        .lookFont(.fine)
                        .monospacedDigit()
                        .foregroundStyle(Look.subtle)
                    Rectangle().fill(Look.line).frame(height: 1)
                }
                .padding(.vertical, 6)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel(folded ? "Open \(title)" : "Fold \(title)")
            if !stages.isEmpty { EpicStageBar(stages: stages, height: 5) }
        }
    }
}

/// An epic's progress across the board: green is done, pale green under way,
/// grey still waiting. One piece for each card while they are few, one for
/// each stage after that.
struct EpicStageBar: View {
    let stages: [Int]
    let height: CGFloat
    @Environment(\.self) private var environment

    /// More cards than this are drawn as stages.
    static let pieces = 12

    /// The bar's pieces, left to right: a weight and how far along it is
    /// (2 done, 1 under way, 0 waiting).
    static func parts(_ stages: [Int]) -> [(weight: Int, step: Int)] {
        guard stages.count == BoardEpics.stageRows.count else { return [] }
        let counts = stages.map { max(0, $0) }
        let runs = [(counts[3], 2), (counts[2], 1), (counts[0] + counts[1], 0)]
        if counts.reduce(0, +) <= pieces {
            return runs.flatMap { run in (0..<run.0).map { _ in (1, run.1) } }
        }
        return runs.filter { $0.0 > 0 }.map { ($0.0, $0.1) }
    }

    var body: some View {
        let parts = Self.parts(stages)
        let green = Look.accent.color(in: environment)
        let grey = Look.track.color(in: environment)
        Canvas { context, size in
            let total = CGFloat(max(1, parts.reduce(0) { $0 + $1.weight }))
            let room = max(0, size.width - CGFloat(max(0, parts.count - 1)) * 2)
            var x: CGFloat = 0
            for part in parts {
                let w = room * CGFloat(part.weight) / total
                let fill = part.step == 2 ? green : (part.step == 1 ? green.opacity(0.5) : grey)
                context.fill(Path(roundedRect: CGRect(x: x, y: 0, width: w, height: size.height),
                                  cornerRadius: 2), with: .color(fill))
                x += w + 2
            }
        }
        .accessibilityHidden(true)
        .frame(height: height)
        .accessibilityElement()
        .accessibilityLabel(Self.spoken(stages))
    }

    static func spoken(_ stages: [Int]) -> String {
        let names = ["in Prep", "in Backlog", "in progress", "done"]
        let parts = zip(stages, names).filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return parts.isEmpty ? "No cards" : parts.joined(separator: ", ")
    }
}
