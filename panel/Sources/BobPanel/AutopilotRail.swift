import SwiftUI

/// The Autopilot page's column: the page header, then every goal Autopilot
/// ran or runs, newest first, each a button with its state and a small
/// progress bar. The chosen goal's page is `AutopilotPane`.
struct AutopilotRail: View {
    @ObservedObject var page: AutopilotPageState
    var onRefresh: () -> Void = {}
    var onBoard: () -> Void = {}
    var boardTitle = "Board"

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                PageColumnHeader(page: "autopilot", readAt: page.readAt,
                                 loading: page.loading, onRefresh: onRefresh,
                                 onBoard: onBoard, boardTitle: boardTitle)
                Text(page.goals.isEmpty ? "" : "\(page.goals.count) goal"
                     + (page.goals.count == 1 ? "" : "s"))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                if page.goals.isEmpty {
                    Text(page.listed ? "No goals yet. File a goal card and press START."
                                     : "reading the goals…")
                        .font(Theme.mono(11))
                        .foregroundStyle(Theme.faint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(page.goals) { goal in goalButton(goal) }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
        }
    }

    private func goalButton(_ goal: AutopilotGoalRow) -> some View {
        let active = goal.id == page.selected
        return Button { page.selected = goal.id } label: {
            VStack(alignment: .leading, spacing: 5) {
                Text(goal.displayTitle)
                    .font(Theme.mono(11, weight: active ? .semibold : .regular))
                    .foregroundStyle(active ? Theme.phosphor : Theme.text)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                HStack(spacing: 6) {
                    AutopilotChip(words: goal.stateWords, tone: AutopilotTone.state(goal.state))
                    if !goal.project.isEmpty {
                        Text(goal.project)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .lineLimit(1)
                    }
                }
                AutopilotBar(fraction: AutopilotProgress.fraction(done: goal.done, total: goal.total),
                             tone: AutopilotTone.state(goal.state))
                Text(AutopilotProgress.words(done: goal.done, total: goal.total))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(active ? Theme.well : Color.clear)
            .overlay(Rectangle().strokeBorder(active ? Theme.phosphor : Theme.control,
                                              lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(goal.displayTitle), \(goal.stateWords), "
                            + AutopilotProgress.words(done: goal.done, total: goal.total))
    }
}

/// A state or chip word in a small outlined box, coloured by its tone.
struct AutopilotChip: View {
    let words: String
    let tone: AutopilotTone

    static func color(_ tone: AutopilotTone) -> Color {
        switch tone {
        case .good: return Theme.phosphor
        case .active: return Theme.phosphorBright
        case .waiting: return Theme.amber
        case .bad: return Theme.alarm
        case .neutral: return Theme.faint
        }
    }

    var body: some View {
        if !words.isEmpty {
            Text(words.uppercased())
                .font(Theme.mono(9, weight: .semibold))
                .foregroundStyle(Self.color(tone))
                .padding(.horizontal, 5)
                .padding(.vertical, 1)
                .overlay(Rectangle().strokeBorder(Self.color(tone), lineWidth: 1))
                .fixedSize()
        }
    }
}

/// The progress bar: a track and a filled run, drawn in the tone's colour.
struct AutopilotBar: View {
    let fraction: Double
    var tone: AutopilotTone = .good
    var height: CGFloat = 5

    var body: some View {
        GeometryReader { geometry in
            ZStack(alignment: .leading) {
                Rectangle().fill(Theme.control)
                Rectangle()
                    .fill(AutopilotChip.color(tone == .neutral ? .good : tone))
                    .frame(width: geometry.size.width * CGFloat(min(1, max(0, fraction))))
            }
        }
        .frame(height: height)
        .accessibilityHidden(true)
    }
}
