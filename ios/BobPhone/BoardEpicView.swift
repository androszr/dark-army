import SwiftUI

/// One epic: how much of it is done, its cards in the order they start, and
/// one button for the planned ones.
struct BoardEpicView: View {
    @ObservedObject var client: PhoneClient
    let epic: String
    let onCard: (BoardCard) -> Void

    @State private var selecting = false
    @State private var ticks: [String] = []

    private var board: Board { client.snapshot.board }

    /// Choosing several of its planned cards, where the Mac takes the verb.
    private var menu: [LookVerb] {
        guard board.startBatchSupported,
              PhoneRowSelection.offersSelect(
                "backlog", cards: members, dispatchEnabled: board.dispatchEnabled)
        else { return [] }
        return [LookVerb(id: "epic-select", title: "Select cards",
                         symbol: "checkmark.circle", role: .plain) { selecting = true }]
    }

    /// Done first, ideas last (`BoardStageRule.epicOrder`).
    private var members: [BoardCard] {
        let cards = board.cards.filter { $0.epicId == epic }
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return BoardStageRule.epicOrder(cards.map {
            (id: $0.id, column: $0.column, rank: BoardEpics.rank($0.epicRank))
        }).compactMap { byId[$0] }
    }

    private var title: String {
        let name = board.epics.first { $0.id == epic }?.title ?? ""
        return name.isEmpty ? "Epic" : name
    }

    private var planned: Int {
        members.filter { $0.column == "backlog" && !$0.planPath.isEmpty
            && $0.batchRank.isEmpty && !$0.isQueued }.count
    }

    var body: some View {
        let cards = members
        let done = cards.filter { $0.column == "done" }.count
        let project = board.epics.first { $0.id == epic }?.project ?? ""
        BoardPageFrame(title: title,
                       detail: [project, "\(done) of \(cards.count) done"]
                        .filter { !$0.isEmpty }.joined(separator: " \u{00B7} "),
                       menu: menu, screen: "epic") {
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    let tally = "\(done) of \(cards.count) done"
                    Text(tally)
                        .lookFont(.headline)
                        .foregroundStyle(Look.text)
                    LookProgressBar(value: cards.isEmpty ? 0
                                        : Double(done) / Double(cards.count),
                                    spoken: tally)
                    let summary = stages(cards)
                    if !summary.isEmpty {
                        Text(summary).lookFont(.detail).foregroundStyle(Look.muted)
                    }
                }
            }
            ForEach(cards) { card in
                let reading = client.boardReading(card)
                let face = client.boardFace(card, lead: false)
                LookRow(symbol: card.column == "done" ? "checkmark.circle.fill" : "circle",
                        title: card.title.isEmpty ? "untitled" : card.title,
                        detail: reading.timeLeft.isEmpty ? reading.short
                            : "\(reading.short) \u{00B7} \(reading.timeLeft)",
                        opens: { onCard(card) }, face: face,
                        tone: reading.tone.tag)
            }
            let note = client.pipelineNotices["epic:\(epic)"] ?? ""
            if !note.isEmpty {
                Text(note).lookFont(.fine).foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        } bottom: {
            if planned > 0 && board.startEpicSupported && board.dispatchEnabled {
                LookActionBar(state: .verbs(main: LookVerb(
                    id: "epic-start", title: "Start the \(planned) planned",
                    symbol: "play.fill", role: .main) {
                        Task { @MainActor in
                            await BoardPress.startEpic(epic, title: title, client: client)
                        }
                    }))
            }
        }
        .navigationDestination(isPresented: $selecting) {
            BoardSelectView(client: client, stage: .backlog, project: "",
                            selection: $ticks,
                            only: Set(members.map(\.id)))
        }
    }

    /// "1 running, 2 planned".
    private func stages(_ cards: [BoardCard]) -> String {
        let counts = [("in_progress", "running"), ("backlog", "planned"), ("prep", "ideas")]
            .map { column, word in (cards.filter { $0.column == column }.count, word) }
        return counts.filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }.joined(separator: ", ")
    }
}
