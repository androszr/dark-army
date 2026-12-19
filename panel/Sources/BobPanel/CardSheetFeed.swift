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
    /// The readiness table's `rules` lines for the Start when planned tick
    /// and the card window (`HardRulesModels.swift`): the daemon's words,
    /// drawn verbatim.
    @Published private(set) var readiness = ReadinessTable()
    private var bag: Set<AnyCancellable> = []

    init(client: DaemonClient, state: BoardState) {
        dictation = Self.dictation(of: client.context.settings)
        hasCollaboration = client.snapshot.collaboration != nil
        rows = Self.rows(client.snapshot, editing: state.editing)
        readiness = client.snapshot.enrollment.readiness ?? ReadinessTable()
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
        Publishers.CombineLatest(client.$snapshot, state.$editing)
            .map { Self.rows($0, editing: $1) }
            .removeDuplicates()
            .dropFirst()
            .sink { [weak self] in self?.rows = $0 }
            .store(in: &bag)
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

    /// The rows `BoardCardSheet.agent(for:)` is asked about: the card's bound
    /// session, its author and its live refinement's session.
    static func rows(_ snap: Snapshot, editing: String?) -> [String: FleetRow] {
        guard let editing, editing != BoardState.newCard,
              let card = snap.board.cards.first(where: { $0.id == editing })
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
