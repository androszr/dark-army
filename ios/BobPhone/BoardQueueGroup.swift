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

/// One project's line in the queue, as rows of the Board's list: the next
/// card at the bottom, the Mac's numbers and words (`BoardQueueLine`,
/// byte-equal with the Mac's), a drag to move a card, and how many agents the
/// project runs at once.
///
/// A press is queued, not awaited: the line wears the outbox's mark and the
/// Mac's refusal under it. Without `queue_writable` nothing moves.
struct PhoneQueueGroup: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    let project: String
    /// The project's queued cards that are on screen, in any order.
    let cards: [BoardCard]
    /// The left side of a card's swipe, decided by the Board.
    var onSwipe: (BoardCard) -> (rest: [BoardSwipeButton], open: PhoneCardSwipe.Side?,
                                 onOpen: (PhoneCardSwipe.Side?) -> Void)

    /// The order a drag left, until the Mac reports it.
    @State private var held: BoardQueueRules.Held?
    /// The "agents at once" presses not sent yet.
    @State private var burst: BoardQueueRules.Burst?
    /// The line's last sort.
    @StateObject private var sortMemos = PhoneSortMemos()

    private var board: Board { client.snapshot.board }

    /// The project's whole line as the rule reads it, never the filtered one.
    static func line(_ project: String, in board: Board) -> [BoardQueueLine.Member] {
        board.queued(in: project).enumerated().map { index, card in
            BoardQueueLine.Member(id: card.id, place: card.queuePlace ?? index + 1,
                                  ready: card.queueReady != false,
                                  scout: card.kind == "scout")
        }
    }

    private var byId: [String: BoardCard] {
        Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
    }

    /// The whole line, the next card at the bottom, or under another order
    /// the Mac's sort of it. Each card keeps its place number either way.
    private var reported: [String] {
        let present = byId
        let whole = Self.line(project, in: board).filter { present[$0.id] != nil }
        let ids = BoardQueueLine.drawn(whole, shown: true).ids
        if board.ranksByHand { return ids }
        return board.sorted(ids.compactMap { present[$0] },
                            memo: sortMemos.memo(project)).map(\.id)
    }

    private var drawn: [String] {
        // An order a drag left says nothing about another sort.
        BoardQueueRules.drawn(reported, held: board.ranksByHand ? held : nil)
    }

    var body: some View {
        let whole = Self.line(project, in: board)
        let places = Dictionary(whole.map { ($0.id, $0.place) },
                                uniquingKeysWith: { a, _ in a })
        let drawn = drawn
        let present = byId
        heading
            .modifier(BoardListRow())
            .onChange(of: client.snapshot.generatedAt) { _, _ in release() }
            .onDisappear { send() }
        ForEach(drawn, id: \.self) { id in
            if let card = present[id] {
                row(card, place: places[id] ?? 0, in: whole)
                    .modifier(BoardListRow())
                    .moveDisabled(!board.queueWritable || !board.ranksByHand
                                  || card.queueReady == false)
            }
        }
        .onMove { from, to in drop(from, to, ids: drawn, in: whole) }
    }

    // MARK: - The project's heading

    @ViewBuilder
    private var heading: some View {
        let figures = board.queueLines.first { $0.project == project }
        let name = VStack(alignment: .leading, spacing: 2) {
            Text(project.isEmpty ? "no project" : project)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            if let figures {
                Text(BoardQueueLine.headline(
                    queued: figures.queued, limit: figures.queueLimit,
                    taken: figures.taken, places: figures.places,
                    waiting: figures.waiting))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        ViewThatFits(in: .horizontal) {
            HStack(spacing: 10) { name; counter }
            VStack(alignment: .leading, spacing: 6) { name; counter }
        }
        .padding(.top, 8)
    }

    private var root: String {
        Board.pipelineRoot(cards: board.queued(in: project) + board.running(in: project)
                           + board.backlog(in: project))
    }

    @ViewBuilder
    private var counter: some View {
        let root = root
        if board.preferencesWritable && !root.isEmpty {
            let key = PhoneClient.parallelSettlingKey(root)
            let limit = Board.resolvedLimit(cards: board.queued(in: project)
                                            + board.running(in: project),
                                            fallback: board.parallelLimit)
            let shown = BoardQueueRules.shown(burst, settling: client.settlingPreferences[key],
                                              limit: max(1, limit),
                                              shared: max(1, board.parallelLimit))
            VStack(alignment: .trailing, spacing: 2) {
                HStack(spacing: 8) {
                    Text("Agents at once")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    step("minus", "Fewer agents at once", from: shown, by: -1)
                    Text("\(shown)")
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .frame(minWidth: 24)
                    step("plus", "More agents at once", from: shown, by: 1)
                }
                .accessibilityElement(children: .contain)
                if let text = client.queueNote(for: key)?.text ?? client.pipelineNotices[key],
                   !text.isEmpty {
                    note(text, key: key)
                }
            }
        }
    }

    private func step(_ symbol: String, _ label: String, from: Int, by: Int) -> some View {
        let next = BoardQueueRules.step(from, by: by, choices: board.parallelChoices)
        return DecryptButton {
            guard let next else { return }
            let press = BoardQueueRules.Burst(value: next, at: Date())
            burst = press
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(BoardQueueRules.settleSeconds))
                if burst == press { send() }
            }
        } label: {
            Image(systemName: symbol)
                .lookFont(.strong)
                .foregroundStyle(next == nil ? Look.subtle : Look.text)
                .frame(width: Look.Size.target, height: Look.Size.target)
                .background(Circle().fill(Look.card))
                .lookContrastEdge(Circle())
                .contentShape(Circle())
        }
        .buttonStyle(.borderless)
        .disabled(next == nil)
        .accessibilityLabel("\(label), \(project)")
        .accessibilityValue("\(from)")
    }

    private func send() {
        guard let press = burst else { return }
        burst = nil
        Self.setLimit(press.value, root: root, client: client)
    }

    /// 0 gives the project the shared number back.
    static func setLimit(_ limit: Int, root: String, client: PhoneClient) {
        guard !root.isEmpty else { return }
        let key = PhoneClient.parallelSettlingKey(root)
        let want = String(limit)
        Task { @MainActor in
            let result = await client.enqueue(action: PhoneActions.setBoardParallelRoot,
                                              fields: ["root": root, "limit": want],
                                              scope: key)
            if result.ok {
                client.beginSettlingPreference(key, want: want)
            } else if !result.detail.isEmpty {
                client.notePipeline(key, result.detail)
            }
        }
    }

    // MARK: - A card in the line

    private func row(_ card: BoardCard, place: Int,
                     in whole: [BoardQueueLine.Member]) -> some View {
        let ready = card.queueReady != false
        let isNext = ready && place == 1
        let under = !ready ? card.queueWait : (isNext ? card.queueReason : "")
        let title = card.title.isEmpty ? "untitled" : card.title
        var spoken = BoardQueueLine.spoken(place: place, ready: ready,
                                           title: title, wait: card.queueWait)
        let calls = client.boardReading(card)
        if !card.scoreSpoken.isEmpty { spoken += ", " + card.scoreSpoken }
        if !card.tool.isEmpty { spoken += ", " + PhoneProviderMark.label(for: card.tool) }
        if calls.waitsOnPerson { spoken += ", " + calls.short }
        if !under.isEmpty && ready { spoken += ", " + under }
        let swipe = onSwipe(card)
        let shape = RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
        return BoardSwipeRow(next: [], rest: swipe.rest, open: swipe.open,
                             onOpen: swipe.onOpen) {
            VStack(alignment: .leading, spacing: 4) {
                DecryptButton(action: { sheets.show(sheet(card)) }) {
                    Group {
                        // At the largest text the title takes the whole width,
                        // so no word of it is broken.
                        if dynamicTypeSize.isAccessibilitySize {
                            VStack(alignment: .leading, spacing: 8) {
                                HStack(alignment: .firstTextBaseline, spacing: 12) {
                                    rowPlace(place, ready: ready, isNext: isNext)
                                    PhoneProviderMark(provider: card.tool, size: 11)
                                    Spacer(minLength: 0)
                                    dragHandle(ready: ready)
                                }
                                rowWords(card, title: title, ready: ready,
                                         calls: calls, under: under)
                            }
                        } else {
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                rowPlace(place, ready: ready, isNext: isNext)
                                PhoneProviderMark(provider: card.tool, size: 11)
                                rowWords(card, title: title, ready: ready,
                                         calls: calls, under: under)
                                Spacer(minLength: 0)
                                dragHandle(ready: ready)
                            }
                        }
                    }
                    .padding(Look.Size.edge)
                    .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                           alignment: .leading)
                    .background(shape.fill(Look.card))
                    .contentShape(shape)
                }
                .buttonStyle(.borderless)
                .accessibilityLabel(spoken)
                .accessibilityActions {
                    if board.queueWritable {
                        ForEach(moves(card.id, in: whole)) { move in
                            DecryptButton(move.id) { moveTo(card, beforeId: move.beforeId) }
                        }
                    }
                }
                if let mark = client.queueMark(for: card.id) {
                    Text(mark)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
                if let text = client.queueNote(for: card.id)?.text
                    ?? client.pipelineNotices[card.id], !text.isEmpty {
                    note(text, key: card.id)
                }
                if let text = client.boardNotices[card.id], !text.isEmpty {
                    Text(text).lookFont(.fine).foregroundStyle(Look.warning)
                }
            }
        }
        .modifier(QueueFrameReport(key: card.id))
    }

    private func rowPlace(_ place: Int, ready: Bool, isNext: Bool) -> some View {
        Text(BoardQueueLine.placeWord(place, ready: ready))
            .lookFont(.detail, .semibold)
            .foregroundStyle(isNext ? Look.accent : Look.muted)
            .frame(minWidth: 40, alignment: .leading)
    }

    private func rowWords(_ card: BoardCard, title: String, ready: Bool,
                          calls: CardStateReading, under: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .lookFont(.body, .semibold)
                .foregroundStyle(ready ? Look.text : Look.muted)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            if calls.waitsOnPerson {
                CardStateChip(calls)
            }
            if !under.isEmpty || !card.scoreWords.isEmpty {
                card.scored(under, ink: ready ? Look.muted : Look.warning)
                    .lookFont(.fine)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    @ViewBuilder
    private func dragHandle(ready: Bool) -> some View {
        if board.queueWritable && board.ranksByHand && ready {
            Image(systemName: "line.3.horizontal")
                .foregroundStyle(Look.muted)
                .accessibilityHidden(true)
        }
    }

    private func note(_ text: String, key: String) -> some View {
        Text(text)
            .lookFont(.fine)
            .foregroundStyle(Look.warning)
            .fixedSize(horizontal: false, vertical: true)
            .onAppear { client.readQueueNote(for: key) }
            .onChange(of: text) { _, _ in client.readQueueNote(for: key) }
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

    private func sheet(_ card: BoardCard) -> PhoneSheet {
        if let (agent, category) = client.snapshot.agents.hostedAgent(for: card) {
            return .agent(agent, category)
        }
        return .card(card)
    }

    // MARK: - Moving

    /// A drag trades with the card it was dropped on, among the ready cards
    /// of its own kind.
    private func drop(_ from: IndexSet, _ to: Int, ids: [String],
                      in whole: [BoardQueueLine.Member]) {
        guard board.queueWritable, board.ranksByHand, let index = from.first, ids.indices.contains(index),
              let moving = whole.first(where: { $0.id == ids[index] }) else { return }
        let movable = Set(whole.filter { $0.ready && $0.scout == moving.scout }.map(\.id))
        guard let target = BoardQueueRules.target(from: index, to: to, ids: ids,
                                                  movable: movable),
              let before = BoardQueueLine.onto(moving.id, target: target, in: whole),
              let card = byId[moving.id] else { return }
        held = BoardQueueRules.Held(order: BoardQueueRules.moved(ids, from: index, to: to),
                                    since: Date(), moved: moving.id)
        client.notePipeline(card.id, "")
        moveTo(card, beforeId: before)
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(BoardQueueRules.holdSeconds))
            release()
        }
    }

    private func release() {
        guard let holding = held else { return }
        // Only this move: an old refusal on any card says nothing about it.
        let refused = client.refused(action: PhoneActions.boardQueueMove,
                                     scope: holding.moved, since: holding.since)
            || !(client.pipelineNotices[holding.moved] ?? "").isEmpty
        if BoardQueueRules.released(holding, reported: reported, refused: refused,
                                    now: Date()) {
            held = nil
        }
    }

    private func moveTo(_ card: BoardCard, beforeId: String) {
        press(card, action: PhoneActions.boardQueueMove,
              fields: ["card_id": card.id, "before_id": beforeId])
    }

    private func press(_ card: BoardCard, action: String, fields: [String: String]) {
        Task { @MainActor in
            let result = await client.enqueue(action: action, fields: fields,
                                              scope: card.id)
            client.notePipeline(card.id, result.detail)
        }
    }
}

/// Each list's last sort, held by the view that draws it, so a redraw
/// compares and does not sort.
final class PhoneSortMemos: ObservableObject {
    private var memos: [String: BoardSort.Memo] = [:]

    func memo(_ key: String) -> BoardSort.Memo {
        if let memo = memos[key] { return memo }
        let memo = BoardSort.Memo()
        memos[key] = memo
        return memo
    }
}

extension Board {
    var sort: BoardSort { BoardSort.named(sortBy) }
    var ranksByHand: Bool { BoardSort.ranksByHand(sort, turned: sortTurned) }

    /// `cards`, given in the board's order, as the Mac's sort choice stands.
    func sorted(_ cards: [BoardCard], memo: BoardSort.Memo) -> [BoardCard] {
        if ranksByHand { return cards }
        let titles = Dictionary(epics.map { ($0.id, $0.title) },
                                uniquingKeysWith: { a, _ in a })
        let keys = cards.map { card -> BoardSort.Card in
            let title = titles[card.epicId]
            return BoardSort.Card(id: card.id, title: card.title,
                                  epic: title == nil ? "" : card.epicId,
                                  epicTitle: title ?? "", project: card.project,
                                  score: Int(card.priority) ?? 0, addedAt: card.createdAt)
        }
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return memo.order(keys, by: sort, turned: sortTurned).compactMap { byId[$0] }
    }
}
