import Foundation

// The answer bars' narrow feed (7 Dec 2026,
// `plans/2026-12-07-answer-bars-own-agent-only.md`): the bars under an open
// agent hold the client for presses only and observe one `AnswerBarBox`
// for the two things they read from it, so a frame about another agent, or
// any other published value on the client, re-runs no bar. The `CommRowFeed`
// pattern: fed from `DaemonClient.context`'s `didSet`, copying what the menu
// bar pushed and assigning only what differs.

/// What the answer bars draw from the client's pushed context.
struct AnswerBarFacts: Equatable {
    var canRebuild = false
    var rebuildLabel = "Rebuild & Reload"
    var rebuilding = false
    var rebuildOutcome = ""
    /// `DictateButton.available` on the pushed settings, the one rule the
    /// chat's `CommRowFacts` also uses.
    var dictation = false

    init() {}

    init(_ context: DaemonClient.PanelContext) {
        canRebuild = context.canRebuild
        rebuildLabel = context.rebuildLabel
        rebuilding = context.settings.rebuilding
        rebuildOutcome = context.rebuildOutcome
        dictation = DictateButton.available(context.settings)
    }
}

/// One client's bar facts, observed by `ReplyBar` and `RebuildBar`. Per
/// client, never shared: hosted tests make several clients in one process.
@MainActor
final class AnswerBarBox: ObservableObject {
    @Published private(set) var facts = AnswerBarFacts()

    func take(_ context: DaemonClient.PanelContext) {
        let next = AnswerBarFacts(context)
        if next != facts { facts = next }
    }
}
