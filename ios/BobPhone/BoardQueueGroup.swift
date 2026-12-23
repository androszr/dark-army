import SwiftUI

/// Reports a queued line's frame to whoever asks; nothing does outside a
/// test.
private struct QueueFrameReportKey: EnvironmentKey {
    static let defaultValue: ((String, CGRect) -> Void)? = nil
}

extension EnvironmentValues {
    var queueFrameReport: ((String, CGRect) -> Void)? {
        get { self[QueueFrameReportKey.self] }
        set { self[QueueFrameReportKey.self] = newValue }
    }
}

private struct QueueFrameReport: ViewModifier {
    let key: String
    @Environment(\.queueFrameReport) private var report

    func body(content: Content) -> some View {
        if let report {
            content.onGeometryChange(for: CGRect.self) { geo in
                geo.frame(in: .global)
            } action: { frame in
                report(key, frame)
            }
        } else {
            content
        }
    }
}

/// One project's line in the queue, for the Board tab's Queue row and the
/// Pipeline page, so the two never list two orders: the next card at the
/// bottom, down sooner, up later, with the Mac's numbers, words and figures
/// (`BoardQueueLine`, byte-equal with the Mac's).
///
/// A press is queued, not awaited: the line wears the outbox's mark and the
/// Mac's refusal under it. Without `queue_writable` there is no button. From
/// a Mac that publishes no places the line keeps the coalesced order
/// (`Board.queued(in:)`) and says each card's own reason, as before.
struct PhoneQueueGroup: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    let project: String
    /// The project's queued cards that are on screen, in any order.
    let cards: [BoardCard]
    /// ALL is chosen, so the project is named.
    var showName = false
    /// A search, which holds nothing back.
    var showAll = false
    /// Opened past the nearest six, for this visit.
    @State private var opened = false

    private var board: Board { client.snapshot.board }

    /// The project's whole line as the rule reads it, never the filtered one.
    static func line(_ project: String, in board: Board) -> [BoardQueueLine.Member] {
        board.queued(in: project).enumerated().map { index, card in
            BoardQueueLine.Member(id: card.id, place: card.queuePlace ?? index + 1,
                                  ready: card.queueReady != false,
                                  scout: card.kind == "scout")
        }
    }

    var body: some View {
        let whole = Self.line(project, in: board)
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let drawn = BoardQueueLine.drawn(whole.filter { byId[$0.id] != nil },
                                         shown: showAll || opened)
        let places = Dictionary(whole.map { ($0.id, $0.place) },
                                uniquingKeysWith: { a, _ in a })
        // No space between lines: each is already 44pt tall, and the next card
        // has to be in view under a full queue.
        VStack(alignment: .leading, spacing: 0) {
            heading
            if drawn.held > 0 {
                DecryptButton(action: { opened = true }) {
                    Text(BoardQueueLine.moreLine(drawn.held))
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Theme.phosphor)
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            ForEach(drawn.ids, id: \.self) { id in
                if let card = byId[id] {
                    row(card, place: places[id] ?? 0, in: whole)
                }
            }
        }
    }

    @ViewBuilder
    private var heading: some View {
        let figures = board.queueLines.first { $0.project == project }
        VStack(alignment: .leading, spacing: 2) {
            if showName {
                Text(project.isEmpty ? "no project" : project)
                    .font(Theme.Text.meta.prose(.semibold))
                    .foregroundStyle(Theme.text)
            }
            if let figures {
                Text(BoardQueueLine.headline(
                    queued: figures.queued, limit: figures.queueLimit,
                    taken: figures.taken, places: figures.places))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }

    private struct Move: Identifiable {
        let id: String
        let beforeId: String
    }

    private func moves(_ id: String, in whole: [BoardQueueLine.Member]) -> [Move] {
        [("Start sooner", BoardQueueLine.sooner(id, in: whole)),
         ("Start later", BoardQueueLine.later(id, in: whole)),
         ("Start next", BoardQueueLine.next(id, in: whole))]
            .compactMap { name, before in before.map { Move(id: name, beforeId: $0) } }
    }

    private func row(_ card: BoardCard, place: Int,
                     in whole: [BoardQueueLine.Member]) -> some View {
        let ready = card.queueReady != false
        let isNext = board.queueColumnSupported && ready && place == 1
        let under = !ready ? card.queueWait
            : (isNext || !board.queueColumnSupported ? card.queueReason : "")
        let title = card.title.isEmpty ? "untitled" : card.title
        let marks = marks(card)
        var spoken = BoardQueueLine.spoken(place: place, ready: ready,
                                           title: title, wait: card.queueWait)
        for mark in marks { spoken += ", " + mark.lowercased() }
        if !under.isEmpty && ready { spoken += ", " + under }
        return VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .top, spacing: 8) {
                DecryptButton(action: { sheets.show(sheet(card)) }) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text("\(place)")
                            .font(Theme.Text.meta.mono(.semibold))
                            .foregroundStyle(ready ? Theme.phosphor : Theme.muted)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(title)
                                .font(Theme.Text.body.prose(ready ? .semibold : .regular))
                                .foregroundStyle(ready ? Theme.text : Theme.muted)
                                .multilineTextAlignment(.leading)
                                .fixedSize(horizontal: false, vertical: true)
                            if isNext {
                                Text("Next")
                                    .font(Theme.Text.micro.mono(.semibold))
                                    .foregroundStyle(Theme.phosphor)
                            }
                            ForEach(marks, id: \.self) { mark in
                                Text(mark)
                                    .font(Theme.Text.micro.mono())
                                    .foregroundStyle(Theme.amber)
                            }
                            if !under.isEmpty {
                                Text(under)
                                    .font(Theme.Text.meta.prose())
                                    .foregroundStyle(Theme.muted)
                                    .multilineTextAlignment(.leading)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(spoken)
                .accessibilityActions {
                    if board.queueWritable {
                        ForEach(moves(card.id, in: whole)) { move in
                            DecryptButton(move.id) { send(card, beforeId: move.beforeId) }
                        }
                        DecryptButton("Take out of the queue") { takeOut(card) }
                    }
                }
                if board.queueWritable {
                    menu(card, title: title, in: whole)
                }
            }
            if let mark = client.queueMark(for: card.id) {
                Text(mark)
                    .font(Theme.Text.micro.mono(.semibold))
                    .foregroundStyle(Theme.faint)
            }
            notice(for: card.id)
            if let notice = client.boardNotices[card.id], !notice.isEmpty {
                Text(notice)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.attention)
            }
        }
        .modifier(QueueFrameReport(key: card.id))
    }

    private func menu(_ card: BoardCard, title: String,
                      in whole: [BoardQueueLine.Member]) -> some View {
        Menu {
            ForEach(moves(card.id, in: whole)) { move in
                DecryptButton(move.id) { send(card, beforeId: move.beforeId) }
            }
            DecryptButton("Take out of the queue") { takeOut(card) }
        } label: {
            Image(systemName: "ellipsis")
                .font(Theme.Text.title.mono(.semibold))
                .foregroundStyle(Theme.phosphor)
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
        }
        .accessibilityLabel("Move \(title) in the queue")
    }

    private func marks(_ card: BoardCard) -> [String] {
        var out: [String] = []
        if card.decisionDue { out.append("DECISION") }
        if card.manualCheckDue { out.append("MANUAL CHECK") }
        if !card.dispatchError.isEmpty { out.append("REFUSED") }
        if card.needsYou { out.append("NEEDS YOU") }
        return out
    }

    /// A Dark Army-hosted session's live screen is the agent, not the card.
    private func sheet(_ card: BoardCard) -> PhoneSheet {
        if let (agent, category) = client.snapshot.agents.hostedAgent(for: card) {
            return .agent(agent, category)
        }
        return .card(card)
    }

    private func send(_ card: BoardCard, beforeId: String) {
        press(card, action: PhoneActions.boardQueueMove,
              fields: ["card_id": card.id, "before_id": beforeId])
    }

    private func takeOut(_ card: BoardCard) {
        press(card, action: PhoneActions.boardUnqueue, fields: ["card_id": card.id])
    }

    /// The queue's immediate answer — a duplicate press, a declined Face ID
    /// sheet — is drawn under the line; a press written down clears the last.
    private func press(_ card: BoardCard, action: String, fields: [String: String]) {
        Task { @MainActor in
            let result = await client.enqueue(action: action, fields: fields,
                                              scope: card.id)
            client.notePipeline(card.id, result.detail)
        }
    }

    /// The Mac's words about the last press on this card, else the phone's
    /// own immediate refusal.
    @ViewBuilder
    private func notice(for key: String) -> some View {
        if let text = client.queueNote(for: key)?.text ?? client.pipelineNotices[key],
           !text.isEmpty {
            Text(text)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.attention)
                .onAppear { client.readQueueNote(for: key) }
                .onChange(of: text) { _, _ in client.readQueueNote(for: key) }
        }
    }
}
