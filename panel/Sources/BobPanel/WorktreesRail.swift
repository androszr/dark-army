import SwiftUI

/// The column on the Worktrees page: the shared opening
/// (`PageColumnHeader`: `# worktrees`, how fresh the read is, Refresh,
/// ‹ Board), the tally whose words are the status filters, the column's own
/// project choice, and the desk — Tick all mergeable, MERGE N with its
/// two-press confirm, the line that says when the 8-at-once cap stopped a
/// tick, and DELETE ALL for the leftover folders in view. The list is in the
/// wide pane (`WorktreesPane`); both share one `WorktreesState`.
struct WorktreesRail: View {
    @ObservedObject var state: WorktreesState
    @ObservedObject var board: BoardState
    @ObservedObject private var feed: BoardFeed
    let showing: Bool
    let client: DaemonClient
    var onBoard: () -> Void = {}

    init(state: WorktreesState, board: BoardState, showing: Bool,
         client: DaemonClient, onBoard: @escaping () -> Void = {}) {
        self.state = state
        self.board = board
        self.showing = showing
        self.client = client
        self.onBoard = onBoard
        _feed = ObservedObject(wrappedValue: client.boardFeed)
    }

    // MARK: pure rules

    /// Each distinct status word of the rows with its count, first-seen
    /// order.
    static func tallyItems(rows: [WorktreeRow]) -> [(word: String, count: Int)] {
        var order: [String] = []
        var counts: [String: Int] = [:]
        for row in rows {
            if counts[row.word] == nil { order.append(row.word) }
            counts[row.word, default: 0] += 1
        }
        return order.map { (word: $0, count: counts[$0] ?? 0) }
    }

    /// The tally as one line, " · " joined. Empty for no rows.
    static func tally(rows: [WorktreeRow]) -> String {
        tallyItems(rows: rows).map { "\($0.count) \($0.word)" }.joined(separator: " · ")
    }

    /// A tap on a tally word: it narrows the list to that word, and the same
    /// word again shows every status.
    static func toggledFilter(current: String, tapped: String) -> String {
        current == tapped ? "" : tapped
    }

    /// The project choice's words: `nil` follows the board.
    static func projectWords(choice: String?, board: String?) -> String {
        guard let choice else {
            return board.map { "\($0) · the board's picker" } ?? "every project · the board's picker"
        }
        return choice.isEmpty ? "every project" : choice
    }

    // MARK: derived

    private var cards: [BoardCard] { feed.board.cards }

    /// The project scope before the status word: the tally counts these.
    private var scoped: [WorktreeRow] {
        state.inScope(rows: state.page.rows, board: board)
    }

    private var shown: [WorktreeRow] {
        state.visible(rows: state.page.rows, board: board)
    }

    private func isTickable(_ row: WorktreeRow) -> Bool {
        WorktreesPane.tickable(row: row, cards: cards)
    }

    private var mergeable: [WorktreeRow] { shown.filter(isTickable) }

    private var orderedTicked: [String] {
        WorktreeRows.orderedIds(ticked: state.ticked, listed: shown.map(\.id))
    }

    private var entries: [WorktreeRows.Entry] {
        shown.map { WorktreeRows.Entry(id: $0.id, branchTip: $0.branchTip,
                                       mergeable: $0.mergeable) }
    }

    /// The leftover folders in view that DELETE would take.
    private var leftovers: [WorktreeRow] {
        shown.filter {
            WorktreeRows.removable(rowRemovable: $0.removable, status: $0.status,
                                   writable: true)
        }
    }

    private func refresh() {
        state.request(client: client, board: board, showing: showing)
    }

    // MARK: body

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    PageColumnHeader(page: "worktrees", readAt: state.readAt,
                                     loading: state.loading, onRefresh: refresh,
                                     onBoard: onBoard)
                    tallyView
                    projectChoice
                    desk
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            }
        }
    }

    // MARK: the tally, as filters

    @ViewBuilder
    private var tallyView: some View {
        let items = Self.tallyItems(rows: scoped)
        if items.isEmpty {
            Text(state.loaded ? "no worktrees" : "reading…")
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
        } else {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(items, id: \.word) { item in
                    let on = state.statusFilter == item.word
                    WorktreesButton(
                        label: "\(on ? "▸ " : "")\(item.count) \(item.word)",
                        says: on ? "Showing \(item.word) only. Press to show every status"
                                 : "Show only \(item.word) worktrees",
                        colour: on ? Theme.phosphorBright : Theme.dim,
                        size: 11, weight: on ? .semibold : .regular) {
                        state.statusFilter = Self.toggledFilter(
                            current: state.statusFilter, tapped: item.word)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    // MARK: the project choice (this column's own; the board's picker stays)

    private var projectChoice: some View {
        let names = WorktreeRows.projectNames(state.page.rows.map(\.project))
        return Menu {
            Button("Follow the board's picker") { state.projectChoice = nil }
            Button("Every project") { state.projectChoice = "" }
            ForEach(names, id: \.self) { name in
                Button(name) { state.projectChoice = name }
            }
        } label: {
            Text("project: " + Self.projectWords(choice: state.projectChoice,
                                                 board: board.singleProject))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
        .menuStyle(.borderlessButton)
        .fixedSize()
        .clickable()
        .accessibilityLabel("Project: " + Self.projectWords(choice: state.projectChoice,
                                                            board: board.singleProject))
    }

    // MARK: the desk

    @ViewBuilder
    private var desk: some View {
        VStack(alignment: .leading, spacing: 8) {
            if !mergeable.isEmpty || !state.ticked.isEmpty {
                WorktreesButton(label: "Tick all mergeable",
                                says: "Tick every mergeable worktree, up to \(WorktreeRows.maximum)",
                                colour: Theme.phosphor, size: 11, weight: .medium,
                                fill: true, enabled: !state.sending && !mergeable.isEmpty) {
                    tickAll()
                }
                .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
                mergeBar
            }
            if !state.capNote.isEmpty {
                Text(state.capNote)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.amber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            reply
            if leftovers.count > 1 { deleteAllBar }
        }
    }

    private func tickAll() {
        guard !state.sending else { return }
        state.disarm()
        state.refusal = ""
        let all = WorktreeRows.tickAll(mergeable: mergeable.map(\.id))
        state.ticked = Set(all.ids)
        state.capNote = WorktreeRows.capLine(mergeable: mergeable.count) ?? ""
    }

    // MARK: MERGE

    private var mergeBar: some View {
        let count = orderedTicked.count
        let armed = state.armedKey != nil
            && state.armedKey == orderedTicked.joined(separator: ",")
        let tooMany = count > WorktreeRows.maximum
        let words = state.sending ? "MERGING…"
            : (tooMany ? WorktreeRows.tooManyLine
               : (armed ? WorktreeRows.armedVerb(count: count)
                        : count == 0 ? "MERGE · tick a card first"
                        : WorktreeRows.verb(count: count)))
        return WorktreesButton(label: words, says: words,
                               colour: armed ? Theme.alarm : Theme.phosphorBright,
                               size: 12, weight: .semibold, fill: true,
                               enabled: RailBusy.mergeEnabled(count: count, tooMany: tooMany, sending: state.sending,
                                              deletingAll: state.deletingAll)) {
            pressMerge()
        }
        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
    }

    /// The daemon's report or refusal, drawn whenever there is one: after a
    /// batch every finished card may have left the tickable set, and the
    /// button with it, but the words stay.
    @ViewBuilder
    private var reply: some View {
        if !state.refusal.isEmpty {
            Text(state.refusal)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.amber)
                .fixedSize(horizontal: false, vertical: true)
        } else if !state.report.isEmpty {
            Text(state.report)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func pressMerge() {
        let ids = orderedTicked
        guard !ids.isEmpty, ids.count <= WorktreeRows.maximum,
              !state.sending, !state.deletingAll else { return }
        let key = ids.joined(separator: ",")
        if state.armedKey == key {
            let tips = WorktreeRows.tips(for: ids, entries: entries)
            state.armedKey = nil
            state.sending = true
            state.capNote = ""
            Task { @MainActor in
                let result = await client.boardMergeBatch(ids, tips: tips)
                state.sending = false
                if result.ok {
                    state.report = result.detail
                    state.reportIsBatch = true
                    state.batchIds = Set(ids)
                    state.ticked = []
                    state.reread(client: client, board: board)
                    await client.refresh()
                } else {
                    state.refusal = result.detail
                }
            }
        } else {
            board.disarm()
            state.disarm()
            state.report = ""
            state.refusal = ""
            state.armedKey = key
        }
    }

    // MARK: DELETE ALL (the leftover folders in view)

    private var deleteAllKey: String { leftovers.map(\.id).joined(separator: ",") }

    private var deleteAllBar: some View {
        let count = leftovers.count
        let armed = state.deleteAllArmed != nil && state.deleteAllArmed == deleteAllKey
        let words = state.deletingAll ? "DELETING…"
                                      : WorktreeRows.deleteAllVerb(count: count, armed: armed)
        return WorktreesButton(label: words, says: words,
                               colour: armed ? Theme.alarm : Theme.faint,
                               size: 11, weight: .semibold, fill: true,
                               enabled: RailBusy.deleteAllEnabled(deletingAll: state.deletingAll, sending: state.sending,
                                                  removing: state.removing)) {
            pressDeleteAll()
        }
        .overlay(Rectangle().strokeBorder(Theme.hair, lineWidth: 1))
    }

    /// One two-press confirm, then the existing one-folder remove over each
    /// leftover row in order; no batch verb. A tick change or another press
    /// between the two re-arms (`disarm`).
    private func pressDeleteAll() {
        guard RailBusy.deleteAllEnabled(deletingAll: state.deletingAll, sending: state.sending,
                                        removing: state.removing) else { return }
        let key = deleteAllKey
        if state.deleteAllArmed == key {
            let batch = leftovers
            state.deleteAllArmed = nil
            state.deletingAll = true
            state.report = ""
            state.refusal = ""
            Task { @MainActor in
                var deleted = 0
                var stoppedWith: String?
                for row in batch {
                    state.removing.insert(row.id)
                    let result = await client.boardWorktreeRemove(
                        cardId: row.cardId, folder: row.folder, project: row.project)
                    state.removing.remove(row.id)
                    if result.ok {
                        deleted += 1
                    } else {
                        state.rowNotes[row.id] = result.detail
                        stoppedWith = result.detail
                        break
                    }
                }
                state.deletingAll = false
                let words = WorktreeRows.deleteAllReport(
                    deleted: deleted, total: batch.count, refusal: stoppedWith)
                if stoppedWith == nil { state.report = words } else { state.refusal = words }
                state.reread(client: client, board: board)
                await client.refresh()
            }
        } else {
            board.disarm()
            state.disarm()
            state.report = ""
            state.refusal = ""
            state.deleteAllArmed = key
        }
    }
}


/// Which rail buttons may be pressed while a delete is out: MERGE waits for
/// DELETE ALL, and DELETE ALL waits for a single DELETE in flight (it would
/// ask for the same folder again and report "stopped").
enum RailBusy {
    static func mergeEnabled(count: Int, tooMany: Bool, sending: Bool, deletingAll: Bool) -> Bool {
        !(count == 0 || tooMany || sending || deletingAll)
    }

    static func deleteAllEnabled(deletingAll: Bool, sending: Bool, removing: Set<String>) -> Bool {
        !(deletingAll || sending || !removing.isEmpty)
    }
}
