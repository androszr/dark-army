import SwiftUI

/// What a `Blankslate` wears above its heading.
enum BlankslateMark {
    /// A cast member's still, asleep — the quiet screens.
    case portrait(String)
    /// An SF Symbol, for a pane no one in the cast stands for.
    case symbol(String)
}

/// A `Blankslate`'s one action, drawn `.primary`.
struct BlankslateAction {
    let title: String
    let run: () -> Void
}

/// The one empty state (Q9): a mark — a cast portrait or an SF Symbol — a
/// heading, one line, and at most one action, drawn `.primary`. Inbox,
/// Agents, Terminals and the board's empty and unavailable states all draw
/// this, so an empty pane reads the same wherever it is met.
///
/// The words each surface says live in `BlankslateCopy`, beside this view,
/// so a test reads them without drawing anything.
struct Blankslate<Caption: View>: View {
    typealias Mark = BlankslateMark
    typealias Action = BlankslateAction

    let mark: Mark
    let heading: String
    let line: String
    var action: Action? = nil
    /// Drawn between the mark and the heading — the portrait's name and its
    /// one-line quote on the Agents pane, nothing elsewhere.
    let caption: Caption

    /// The widest the words run, so a wide pane does not draw one long line.
    static var lineWidth: CGFloat { 380 }

    init(mark: Mark, heading: String, line: String, action: Action? = nil,
         @ViewBuilder caption: () -> Caption) {
        self.mark = mark
        self.heading = heading
        self.line = line
        self.action = action
        self.caption = caption()
    }

    var body: some View {
        VStack(spacing: 8) {
            markView
                .padding(.bottom, 2)
            caption
            Text(heading)
                .font(Theme.Text.title.prose(.semibold))
                .foregroundStyle(Theme.text)
                .multilineTextAlignment(.center)
                .accessibilityAddTraits(.isHeader)
            if !line.isEmpty {
                Text(line)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.muted)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: Self.lineWidth)
            }
            if let action {
                Button(action.title, action: action.run)
                    .buttonStyle(AlarmOutline(variant: .primary))
                    .clickable()
                    .reportsKeyboardFocus()
                    .padding(.top, 4)
            }
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    @ViewBuilder
    private var markView: some View {
        switch mark {
        case .portrait(let character):
            AvatarView(character: character, state: .sleep, size: 56)
        case .symbol(let name):
            Image(systemName: name)
                .font(.system(size: 28, weight: .regular))
                .foregroundStyle(Theme.subtle)
                .accessibilityHidden(true)
        }
    }
}

extension Blankslate where Caption == EmptyView {
    init(mark: Mark, heading: String, line: String, action: Action? = nil) {
        self.init(mark: mark, heading: heading, line: line, action: action) { EmptyView() }
    }
}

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

/// Every empty state's words, one table (Q9).
enum BlankslateCopy {
    static let inboxHeading = "All clear — nobody is waiting"
    static let inboxLine = "Questions, permission asks and finished work land here."
    static let inboxAction = "Open board"

    static let agentsHeading = "Nothing running"
    static let agentsLine = "Start a card, or a session in an enrolled folder, and it appears here."

    static let terminalsLine = "Start a card, or open a terminal from a project, and it appears here."

    static let boardEmptyHeading = "Nothing queued yet"
    static let boardEmptyLine = "Write a card here, or ask a session running Dark Army's channel to "
        + "add one. Nothing starts until you drag a card into In progress yourself."
    static let boardEmptyAction = "+ New card"

    static let boardUnavailableHeading = "The board is not open"
    static let boardUnavailableLine = "Dark Army could not open board.db. The rest of Dark Army "
        + "is unaffected; the log says why."
    static let boardUnavailableAction = "Open log"
}
