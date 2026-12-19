import SwiftUI

/// The Autopilot page's top: the page header, then every goal Autopilot
/// ran or runs, newest first, as a row of choices across the page — a
/// button each with its state, its count and a small progress bar. The
/// chosen goal's page is `AutopilotPane`, drawn below, both across the pane's
/// full width (13 Dec 2026: a left column took too much of the window).
struct AutopilotRail: View {
    @ObservedObject var page: AutopilotPageState
    var onRefresh: () -> Void = {}
    var onBoard: () -> Void = {}
    var boardTitle = "Board"

    /// One goal choice's width in the strip.
    static let choiceWidth: CGFloat = 250

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            PageColumnHeader(page: "autopilot", readAt: page.readAt,
                             loading: page.loading, onRefresh: onRefresh,
                             onBoard: onBoard, boardTitle: boardTitle)
            if page.visibleGoals.isEmpty {
                Text(!page.listed ? "reading the goals…"
                     : page.goals.isEmpty ? "No goals yet. File a goal card and press START."
                     : "No goals for the chosen project. Choose All on the left to see every goal.")
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                ScrollView(.horizontal, showsIndicators: page.visibleGoals.count > 3) {
                    HStack(spacing: 6) {
                        ForEach(page.visibleGoals) { goal in goalButton(goal) }
                    }
                    .padding(.bottom, 2)
                }
            }
        }
        .padding(.horizontal, 22)
        .padding(.top, 12)
        .padding(.bottom, 10)
        // The whole pane's width, never a capped centred column: a cap
        // left wide empty margins on a large window (13 Dec 2026).
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func goalButton(_ goal: AutopilotGoalRow) -> some View {
        let active = goal.id == page.selected
        return Button { page.selected = goal.id } label: {
            VStack(alignment: .leading, spacing: 5) {
                Text(goal.displayTitle)
                    .font(Theme.mono(11, weight: active ? .semibold : .regular))
                    .foregroundStyle(active ? Theme.phosphor : Theme.text)
                    .lineLimit(1)
                    .truncationMode(.tail)
                HStack(spacing: 6) {
                    AutopilotChip(words: goal.stateWords, tone: AutopilotTone.state(goal.state))
                    if !goal.project.isEmpty {
                        Text(goal.project)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .lineLimit(1)
                    }
                    Spacer(minLength: 4)
                    Text(AutopilotProgress.words(done: goal.done, total: goal.total))
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.faint)
                        .lineLimit(1)
                        .fixedSize()
                }
                AutopilotBar(fraction: AutopilotProgress.fraction(done: goal.done, total: goal.total),
                             tone: AutopilotTone.state(goal.state), height: 3)
            }
            .padding(8)
            .frame(width: Self.choiceWidth, alignment: .leading)
            .background(active ? Theme.well : Color.clear)
            .overlay(Rectangle().strokeBorder(active ? Theme.phosphor : Theme.control,
                                              lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(goal.displayTitle), \(goal.stateWords), "
                            + AutopilotProgress.words(done: goal.done, total: goal.total))
        .accessibilityAddTraits(active ? .isSelected : [])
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
