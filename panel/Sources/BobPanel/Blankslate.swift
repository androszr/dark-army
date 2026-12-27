import SwiftUI

/// A loading sentence with a live mark beside it (Q9): the one way the
/// panel says it is still reading something, so a wait never looks like an
/// empty answer.
///
/// **The mark is the house caret, not a spinner.** The plan asked for the
/// system's small spinner; Dark Army's standing contract is that nothing
/// spins (`docs/agent-chatter.md`, counted at zero by
/// `test_agent_chatter.py`), so the mark is `AgentChatterView`'s `.caret`
/// style — the same blinking cell a row of controls wears while it waits,
/// still under Reduce Motion, asleep while the panel is hidden.
struct LoadingLine: View {
    let text: String
    var font: Font = Theme.Text.meta.mono()
    var color: Color = Theme.subtle

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(text)
                .font(font)
                .foregroundStyle(color)
                .fixedSize(horizontal: false, vertical: true)
            AgentChatterView(.caret, wait: .opening, seed: text, spoken: "still reading")
                .id(text)
                .accessibilityHidden(true)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(text)
    }
}

/// The board's empty and unavailable words, one table (Q9).
enum BlankslateCopy {

    static let boardEmptyHeading = "No cards yet"
    static let boardEmptyLine = "Write down an idea; Dark Army can plan it with you. Nothing starts until you start it."
    static let boardEmptyAction = "New card"

    static let boardProjectHeading = "Nothing here for this project"
    static let boardProjectLine = "Its cards show here as soon as there is one."
    static let boardProjectAction = "Show all projects"

    static let boardUnavailableHeading = "The board cannot be read"
    static let boardUnavailableLine = "Dark Army could not open the board's file. The rest of Dark Army "
        + "is unaffected; the log says why."
}
