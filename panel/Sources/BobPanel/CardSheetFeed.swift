import Combine
import Foundation

/// The few client fields the card window reads besides the board
/// (`plans/2026-12-05-panel-redraw-speed.md`, item 2): whether dictation is
/// usable, whether a collaboration section exists, and the fleet rows for the
/// sessions the open card names. `CardWindowRoot` and `BoardCardSheet` observe
/// this and `BoardFeed`, never the client, so a 2–4 s frame that changes none
/// of these redraws neither — the sheet is ~4,200 lines.
///
/// Every field is assigned only when it differs. The rows are the full
/// `Agent` (the sheet draws `channel`, `canMessage` and the like), not
/// `BoardFeed`'s face-only rows, but only for the open card's own sessions, so
/// they stay quiet unless one of those three agents changes.
@MainActor
final class CardSheetFeed: ObservableObject {
    /// What `DictateButton.available` and the focus log read off the settings.
    struct Dictation: Equatable {
        var macwhisperInstalled = false
        var accessibilityTrusted = false
        var shortcutLabel = ""

        var available: Bool {
            macwhisperInstalled && accessibilityTrusted && !shortcutLabel.isEmpty
        }
    }

    @Published private(set) var dictation = Dictation()
    @Published private(set) var hasCollaboration = false
    /// The open card's own sessions (bound, author, live refinement) by id.
    @Published private(set) var rows: [String: FleetRow] = [:]
    /// The question the card's session is stopped on (`AskModel`).
    @Published private(set) var ask: Ask?
    /// The readiness table's `rules` lines for the Start when planned tick
    /// and the card window (`HardRulesModels.swift`): the daemon's words,
    /// drawn verbatim.
    @Published private(set) var readiness = ReadinessTable()
    /// Whether the card is on the board, before and after the first picture.
    enum Presence { case loading, here, gone }
    @Published private(set) var presence: Presence = .loading
    /// The card as the board has it; nil before the first picture.
    @Published private(set) var card: BoardCard?
    /// Everything else of the board this card's window draws. Steps when one
    /// of them changed, so another card's change redraws no window but its own.
    @Published private(set) var facts = BoardFacts()
    /// False while the window is covered or in the Dock: nothing is taken in,
    /// and all of it at once when the window is seen again.
    var isSeen = true {
        didSet { if isSeen, !oldValue { follow() } }
    }
    private let cardId: String?
    private let boardFeed: BoardFeed
    private var bag: Set<AnyCancellable> = []

    struct BoardFacts: Equatable {
        struct Other: Equatable { var id = "", title = "", column = "" }
        var chrome = BoardChrome(Board())
        var projects: [BoardProject] = []
        var models: [String: [String]] = [:]
        var efforts: [String: [String: [String]]] = [:]
        var notes: [String] = []
        var partner = false
        var isLive = false
        var rows: [String: FleetRow] = [:]
        /// The project's cards, which it may wait on.
        var others: [Other] = []
    }

    /// `cardId` is the open card's; nil for the new-card form.
    init(client: DaemonClient, cardId: String?) {
        self.cardId = cardId
        boardFeed = client.boardFeed
        dictation = Self.dictation(of: client.context.settings)
        hasCollaboration = client.snapshot.collaboration != nil
        rows = Self.rows(client.snapshot, cardId: cardId)
        ask = Self.ask(client.snapshot, cardId: cardId)
        readiness = client.snapshot.enrollment.readiness ?? ReadinessTable()
        follow()
        if cardId != nil {
            client.boardFeed.$board
                .combineLatest(client.boardFeed.$rows, client.boardFeed.$chrome)
                .dropFirst()
                .sink { [weak self] board, rows, _ in self?.take(board, rows) }
                .store(in: &bag)
        }
        // Each sink reads the publisher's output: `@Published` fires on
        // willSet, so the property still holds the old value in here.
        client.$context
            .map { Self.dictation(of: $0.settings) }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.dictation = $0 }
            .store(in: &bag)
        client.$snapshot
            .map { $0.collaboration != nil }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.hasCollaboration = $0 }
            .store(in: &bag)
        client.$snapshot
            .map { $0.enrollment.readiness ?? ReadinessTable() }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.readiness = $0 }
            .store(in: &bag)
        client.$snapshot
            .map { Self.rows($0, cardId: cardId) }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.rows = $0 }
            .store(in: &bag)
        client.$snapshot
            .map { Self.ask($0, cardId: cardId) }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.ask = $0 }
            .store(in: &bag)
    }

    private func follow() { take(boardFeed.board, boardFeed.rows) }

    private func take(_ board: Board, _ rows: [String: FleetRow]) {
        guard let cardId, isSeen else { return }
        guard let card = board.cards.first(where: { $0.id == cardId }) else {
            // A board that cannot be read says nothing about the card.
            if board.available, presence != .gone { presence = .gone }
            return
        }
        if card != self.card { self.card = card }
        if presence != .here { presence = .here }
        var facts = BoardFacts()
        facts.chrome = BoardChrome(board)
        facts.projects = board.projects
        facts.models = board.models
        facts.efforts = board.efforts
        facts.notes = [board.localNote, board.routerNote]
        facts.partner = board.partnerSupported
        facts.isLive = CardStateRule.isLive(card, in: board.live)
        for id in [card.sessionId, card.refineSessionId, card.reviewSessionId,
                   card.mergeFixSessionId] where !id.isEmpty {
            facts.rows[id] = rows[id]
        }
        facts.others = board.cards.filter { $0.root == card.root }
            .map { BoardFacts.Other(id: $0.id, title: $0.title, column: $0.column) }
        if facts != self.facts { self.facts = facts }
    }

    /// One root's hard-rules counts, or `nil` where it has no summary.
    func rules(for root: String) -> HardRulesSummary? {
        guard let rules = readiness.summary(for: root)?.rules, rules.hasLine
        else { return nil }
        return rules
    }

    func row(session: String) -> (Agent, String)? {
        guard let hit = rows[session] else { return nil }
        return (hit.agent, hit.bucket)
    }

    static func dictation(of settings: DaemonClient.Settings) -> Dictation {
        Dictation(macwhisperInstalled: settings.macwhisperInstalled,
                  accessibilityTrusted: settings.accessibilityTrusted,
                  shortcutLabel: settings.dictationShortcutLabel)
    }

    /// A permission is answered on the agent, so it is no question here.
    static func ask(_ snap: Snapshot, cardId: String?) -> Ask? {
        guard let cardId,
              let card = snap.board.cards.first(where: { $0.id == cardId }),
              !card.sessionId.isEmpty,
              !snap.permissions.contains(where: { $0.sessionId == card.sessionId })
        else { return nil }
        return AskModel.ask(session: card.sessionId, in: snap)
    }

    /// The rows `BoardCardSheet.agent(for:)` is asked about: the card's bound
    /// session, its author and its live refinement's session.
    static func rows(_ snap: Snapshot, cardId: String?) -> [String: FleetRow] {
        guard let cardId,
              let card = snap.board.cards.first(where: { $0.id == cardId })
        else { return [:] }
        var out: [String: FleetRow] = [:]
        var named = [card.sessionId, card.author, card.refineSessionId]
        named.removeAll { $0.isEmpty }
        for id in named where out[id] == nil {
            if let (agent, bucket) = snap.agents.row(session: id) {
                out[id] = FleetRow(agent: agent, bucket: bucket)
            }
        }
        return out
    }
}
