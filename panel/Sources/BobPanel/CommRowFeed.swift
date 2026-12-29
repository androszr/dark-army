import Foundation

// The chat's narrow feed (6 Dec 2026,
// `plans/2026-12-06-comm-chat-typing-scroll-lag.md`): `MissionChatPane`
// observes one `CommRowBox` for its session, never the client, so a frame
// about another agent — or any of the client's other published values —
// re-runs no chat. The `BoardFeed` pattern: fed from the *applied* snapshot
// in `DaemonClient`'s `didSet`s, copying the snapshot's own answers and
// re-deriving nothing, and assigning only what differs.

/// What the chat draws from the client for one session.
struct CommRowFacts: Equatable {
    /// The session's row, trimmed to the fields the pane reads (`slim`), so
    /// a frame that moves only the row's clocks publishes nothing.
    var agent: Agent?
    /// The bucket `Agents.row(session:)` found it in; `""` with no row.
    var bucket = ""
    /// The session's open permission asks, in the snapshot's order.
    var permissions: [PermissionPrompt] = []
    /// `DaemonClient.visible`: the working rows' clocks pause on it.
    var visible = true
    /// What Dark Army holds for the session, a lead's own tab first.
    var queue: MessageQueue?
    /// The person's question queue: a chat card's buttons are its options.
    var asks: [ChiefAsk] = []
    /// What the Chief Agent still has: a chat card says so.
    var held: [ChiefHeld.Waiting] = []
    /// What the card that started this run asked. Only the finished words,
    /// never the card: a card's clocks would redraw the whole chat.
    var request: CommChat.CardRequest?

    /// A row carrying only what the chat draws: the working folder, the
    /// helpers, the dialog, when it started and whether a line may be typed. A field the pane
    /// starts reading must be copied here too, or it reads the stub default.
    static func slim(_ agent: Agent) -> Agent {
        var row = Agent.stub(sessionId: agent.sessionId)
        row.cwd = agent.cwd
        row.compactingSince = agent.compactingSince
        row.subagentRows = agent.subagentRows
        row.question = agent.question
        row.questions = agent.questions
        row.canTerminalInput = agent.canTerminalInput
        row.nickname = agent.nickname
        row.startedAt = agent.startedAt
        return row
    }

    init() {}

    init(session: String, snapshot: Snapshot, visible: Bool) {
        if let hit = snapshot.agents.row(session: session) {
            agent = Self.slim(hit.0)
            bucket = hit.1
        }
        permissions = snapshot.permissions.filter { $0.sessionId == session }
        self.visible = visible
        let mission = snapshot.mission
        let own = mission.sessionId == session ? mission.mainMessageQueue
            : mission.tabs.first(where: { $0.sessionId == session })?.messageQueue
        queue = own ?? snapshot.agents.row(session: session)?.0.messageQueue
        asks = snapshot.mission.chiefAsks
        held = snapshot.mission.chiefHeld.waiting
        if let row = snapshot.agents.row(session: session)?.0 {
            request = Self.cardRequest(row, session: session, board: snapshot.board)
        }
    }

    /// The request of the card this run is for: the one a card start stamped,
    /// else the one bound to the session. A row with no stamp names a card
    /// only where the provider stamps none (Codex, Grok): a Claude session
    /// without one may be the person's own.
    private static func cardRequest(_ row: Agent, session: String,
                                    board: Board) -> CommChat.CardRequest? {
        let card: BoardCard?
        if row.originBy.hasPrefix("card-") {
            card = board.cards.first { $0.id == row.originCard }
                ?? board.card(forSession: session)
        } else if row.originBy.isEmpty, row.provider != "claude" {
            card = board.card(forSession: session)
        } else {
            card = nil
        }
        guard let card else { return nil }
        return CommChat.cardRequest(title: card.title, summary: card.summary,
                                    cardKind: card.kind, originBy: row.originBy,
                                    refining: card.isRefining)
    }
}

/// One session's facts, observed by its chat.
@MainActor
final class CommRowBox: ObservableObject {
    @Published fileprivate(set) var facts: CommRowFacts

    init(_ facts: CommRowFacts) { self.facts = facts }
}

/// Every chat's box, fed by `DaemonClient` on each applied snapshot and on
/// every `visible` or `context` change. A box lives while a chat holds it.
@MainActor
final class CommRowFeed {
    static let shared = CommRowFeed()

    private final class Held {
        weak var box: CommRowBox?
        init(_ box: CommRowBox) { self.box = box }
    }

    private var boxes: [String: Held] = [:]
    /// The last inputs, so a box made between frames starts current.
    private var snapshot = Snapshot()
    private var visible = true

    /// The box for `session`: the live one a chat already holds, else a new
    /// one filled from the last snapshot taken.
    func box(_ session: String) -> CommRowBox {
        if let live = boxes[session]?.box { return live }
        let box = CommRowBox(CommRowFacts(session: session, snapshot: snapshot,
                                          visible: visible))
        boxes[session] = Held(box)
        return box
    }

    func take(_ snap: Snapshot, visible: Bool) {
        snapshot = snap
        self.visible = visible
        boxes = boxes.filter { $0.value.box != nil }
        for (session, held) in boxes {
            guard let box = held.box else { continue }
            let facts = CommRowFacts(session: session, snapshot: snap,
                                     visible: visible)
            if facts != box.facts { box.facts = facts }
        }
    }
}
