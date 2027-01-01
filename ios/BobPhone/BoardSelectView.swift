import SwiftUI

// Every press the Board holds for five seconds, the Undo bar they share, and
// the page where several cards are chosen. A press that opens a terminal is
// sent with `post` when the wait ends, never written into the phone's queue.

/// What came of a held group press, for the choosing page: the held closure
/// carries no view, so the page listens.
@MainActor
final class BoardPressReports: ObservableObject {
    static let shared = BoardPressReports()

    struct Report: Equatable {
        var number: Int
        var id: String
        var refusal: String
    }

    @Published private(set) var last: Report?

    var count: Int { last?.number ?? 0 }

    func say(_ id: String, refusal: String) {
        last = Report(number: count + 1, id: id, refusal: refusal)
    }
}

@MainActor
enum BoardPress {
    static let selectPrefix = "board:"

    /// Face ID at the tap where the phone is away, then one held press.
    @discardableResult
    static func hold(_ id: String, words: String, client: PhoneClient,
                     send: @escaping @MainActor (_ authorised: Bool) -> Void) async -> Bool {
        let away = CardPress.isAway(client)
        if away {
            guard await CardPress.authorise() else { return false }
        }
        // Face ID that passed at the tap travels with the press, so leaving
        // the app does not lose it.
        CardPress.presses.press(id: id, words: words, send: { send(away) })
        return true
    }

    static func planId(_ ids: [String]) -> String {
        "board:plan:\(ids.sorted().joined(separator: ","))"
    }

    static func startId(_ ids: [String]) -> String {
        "board:start:\(ids.sorted().joined(separator: ","))"
    }

    static func mergeId(_ ids: [String], all: Bool) -> String {
        let cards = ids.sorted().joined(separator: ",")
        return all ? "board:mergeall:\(cards)" : "board:merge:\(cards)"
    }

    static func plan(_ ids: [String], client: PhoneClient) async {
        let joined = ids.joined(separator: ",")
        let id = planId(ids)
        await hold(id, words: "Plan \(ids.count) cards", client: client) { _ in
            let result = client.enqueueHeld(action: PhoneActions.boardRefineBatch,
                                            fields: ["card_ids": joined],
                                            scope: PhoneRowSelection.scope)
            let why = result.ok ? "" : result.detail
            client.notePipeline(PhoneRowSelection.scope, why)
            BoardPressReports.shared.say(id, refusal: why)
        }
    }

    /// The Mac's report is kept whether or not the press landed.
    static func start(_ ids: [String], client: PhoneClient) async {
        let joined = ids.joined(separator: ",")
        let id = startId(ids)
        await hold(id, words: "Start \(ids.count) cards", client: client) { authorised in
            Task { @MainActor in
                let result = await client.post(action: PhoneActions.boardStartBatch,
                                               fields: ["card_ids": joined],
                                               scope: PhoneRowSelection.startScope,
                                               authorised: authorised)
                client.notePipeline(PhoneRowSelection.startScope, result.detail)
                BoardPressReports.shared.say(id, refusal: result.ok ? "" : result.detail)
            }
        }
    }

    static func startEpic(_ epic: String, title: String, client: PhoneClient) async {
        await hold("board:epic:\(epic)", words: "Start the planned cards: \(title)",
                   client: client) { authorised in
            Task { @MainActor in
                let result = await client.post(action: PhoneActions.boardStartEpic,
                                               fields: ["epic_id": epic],
                                               scope: PhoneRowSelection.startScope,
                                               authorised: authorised)
                client.notePipeline("epic:\(epic)", result.detail)
            }
        }
    }

    /// Review & merge on each card. The pressed ids are kept in the phone's
    /// settings, so what came of it is still on screen later.
    static func merge(_ ids: [String], all: Bool, client: PhoneClient) async {
        let id = mergeId(ids, all: all)
        let words = ids.count == 1 ? "Merge 1 card" : "Merge \(ids.count) cards"
        await hold(id, words: words, client: client) { _ in
            // One queued press a card, all written before this returns, so a
            // phone that is put away still sends every one.
            var refused = ""
            var accepted: [String] = []
            for card in ids {
                let result = client.enqueueHeld(action: PhoneActions.boardReviewMerge,
                                                fields: ["card_id": card], scope: card)
                let why = result.ok ? "" : result.detail
                client.notePipeline("merge:\(card)", why)
                // A refused card says so on itself; only a sent one is
                // part of the run.
                if result.ok { accepted.append(card) } else { client.notePipeline(card, why) }
                if refused.isEmpty { refused = why }
            }
            if !accepted.isEmpty {
                keepRun(accepted, client: client)
            }
            BoardPressReports.shared.say(id, refusal: refused)
        }
    }

    /// The result on screen stays until closed: a second press joins it,
    /// and only the newly pressed cards lose their old refusals.
    static func keepRun(_ accepted: [String], client: PhoneClient) {
        let store = UserDefaults.standard
        let previous = MergeRunRule.decode(store.string(forKey: MergeRunRule.key) ?? "")
        let byId = Dictionary(client.snapshot.board.cards.map { ($0.id, $0) },
                              uniquingKeysWith: { a, _ in a })
        let unmerged = Set(previous.filter { id in
            guard let card = byId[id] else { return client.doneArchiveState != .ready }
            return card.column == "done" && card.mergeState != "merged"
        })
        let run = MergeRunRule.carried(previous, unmerged: unmerged, new: accepted)
        let notes = MergeRunRule.without(
            MergeRunRule.decodeNotes(store.string(forKey: MergeRunRule.notesKey) ?? ""),
            Set(accepted))
        store.set(MergeRunRule.encode(run), forKey: MergeRunRule.key)
        store.set(MergeRunRule.encodeNotes(notes.filter { run.contains($0.key) }),
                  forKey: MergeRunRule.notesKey)
    }

    /// The word `phone_undo_pressed` carries for a held press of the Board's.
    static func undoWord(_ id: String) -> String {
        if id.hasPrefix("board:mergeall") { return "merge_all" }
        if id.hasPrefix("board:merge:") { return "merge_batch" }
        if id.hasPrefix("board:start:") { return "start_batch" }
        if id.hasPrefix("board:plan:") { return "plan_batch" }
        if id.hasPrefix("board:epic:") { return "start_epic" }
        return "other"
    }
}

/// The Undo bar over the Board and its pages, for a card's press or one of
/// the Board's own; nothing while none is held.
struct BoardUndoBar: View {
    @ObservedObject var presses = CardPress.presses

    var body: some View {
        if let press = presses.current,
           press.id.hasPrefix("card:") || press.id.hasPrefix(BoardPress.selectPrefix) {
            LookBarShell {
                LookUndoBar(words: press.words, since: press.since) {
                    if let verb = CardPress.verb(of: press), press.id.hasPrefix("card:") {
                        PhoneAnalytics.shared.undoPressed(verb)
                    } else {
                        PhoneAnalytics.shared.undoPressed(BoardPress.undoWord(press.id))
                    }
                    presses.undo()
                }
            }
        }
    }
}

/// A pushed page of the Board's: the back button and the new look's bars, with
/// the system's own bars put away.
struct BoardPageFrame<Content: View, Bottom: View>: View {
    var title: String
    var detail = ""
    var menu: [LookVerb] = []
    /// What `phone_screen_viewed` calls the page.
    let screen: String
    /// The choosing page closes with Cancel, not Back.
    var cancels = false
    /// A long page builds its column as it is scrolled.
    var lazy = false
    @ViewBuilder var content: () -> Content
    @ViewBuilder var bottom: () -> Bottom
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            column
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: {
            if cancels {
                HStack(spacing: 10) {
                    LookRoundButton(symbol: "xmark", label: "Cancel") { dismiss() }
                    Text(title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, Look.Size.edge)
                .padding(.vertical, LookTopBar.verticalPadding)
            } else {
                LookTopBar(lead: .back { dismiss() }, title: title,
                           detail: detail.isEmpty ? nil : detail, menu: menu)
            }
        }, bottom: {
            VStack(spacing: 8) {
                BoardUndoBar()
                bottom()
            }
        })
        .toolbar(.hidden, for: .navigationBar)
        .toolbar(.hidden, for: .tabBar)
        .onAppear { PhoneAnalytics.shared.pushOverlay(screen) }
        .onDisappear { PhoneAnalytics.shared.popOverlay(screen) }
    }

    @ViewBuilder
    private var column: some View {
        if lazy {
            LazyVStack(alignment: .leading, spacing: Look.Size.gap) { content() }
        } else {
            VStack(alignment: .leading, spacing: Look.Size.gap) { content() }
        }
    }
}

/// Everything one row of the choosing page draws from. A new fact goes here,
/// never beside it: the row is redrawn only when this changes.
struct BoardSelectRowFacts: Equatable {
    var card: BoardCard
    var reading: CardStateReading
    var stage: BoardStage
    var tick: PhoneRowSelection.Tick
    var why: String
    var leaving: Bool
}

/// What one row is drawn from, the same object for as long as its facts are
/// the same. `toggle` works on the ticks as they are when pressed, so an
/// older one is still right.
final class BoardSelectRowHeld {
    let facts: BoardSelectRowFacts
    let toggle: () -> Void

    init(facts: BoardSelectRowFacts, toggle: @escaping () -> Void) {
        self.facts = facts
        self.toggle = toggle
    }
}

/// The page's rows, by card. Comparing here, not with `.equatable()`: for the
/// first seconds on a busy phone SwiftUI does not ask `==`, and a new closure
/// then redraws every row at each check-in.
final class BoardSelectRows: ObservableObject {
    private var held: [String: BoardSelectRowHeld] = [:]

    func row(_ facts: BoardSelectRowFacts,
             toggle: @escaping () -> Void) -> BoardSelectRowHeld {
        if let kept = held[facts.card.id], kept.facts == facts { return kept }
        let new = BoardSelectRowHeld(facts: facts, toggle: toggle)
        held[facts.card.id] = new
        return new
    }
}

/// One card of the choosing page. It holds one object and nothing else, so a
/// row whose facts stand is the same value and is not drawn again.
struct BoardSelectRow: View {
    let held: BoardSelectRowHeld

    var body: some View {
        BoardSelectView.countRow()
        let facts = held.facts
        let card = facts.card
        let tick = facts.tick
        return DecryptButton(action: held.toggle) {
            BoardTile(facts: BoardTileFacts(
                card: card, reading: facts.reading, stage: facts.stage,
                note: facts.why, leaving: facts.leaving, tick: tick))
                .lookQuiet(tick == .barred, dark: 0.55)
        }
        .buttonStyle(.plain)
        .disabled(tick == .barred || facts.leaving)
        .accessibilityLabel([card.title.isEmpty ? "untitled" : card.title,
                             card.scoreSpoken].filter { !$0.isEmpty }
                                .joined(separator: ", "))
        .accessibilityValue(tick == .ticked ? "chosen"
                            : (tick == .open ? "not chosen" : "cannot be chosen"))
        .accessibilityHint(facts.why)
    }
}

/// Several cards of one stage, chosen: plan them together in Prep, start them
/// together in Backlog, merge them in Done.
struct BoardSelectView: View {
    @ObservedObject var client: PhoneClient
    let stage: BoardStage
    let project: String
    /// An epic's own cards, where the page was opened from one.
    let only: Set<String>?
    /// Kept by the page that opened this one, for the visit.
    @Binding var selection: [String]
    @State private var note = ""
    /// The press this page is waiting on, and the report count before it.
    @State private var sent = ""
    @State private var before = 0
    @State private var refusal = ""
    @State private var pendingTool: String?
    @StateObject private var sortMemos = PhoneSortMemos()
    @StateObject private var rows = BoardSelectRows()
    @Environment(\.dismiss) private var dismiss

    /// Counted for the tests: rows built, and walks of the board.
    static private(set) var rowsBuilt = 0
    static private(set) var walks = 0
    static func countRow() { rowsBuilt += 1 }

    init(client: PhoneClient, stage: BoardStage, project: String,
         selection: Binding<[String]>, only: Set<String>? = nil) {
        self.only = only
        self.client = client
        self.stage = stage
        self.project = project
        _selection = selection
    }

    private var board: Board { client.snapshot.board }
    private var column: String { stage.column }

    private var cards: [BoardCard] {
        BoardSelectView.walks += 1
        return board.shownCards(in: column).filter {
            BoardProjects.matches(project: $0.project, active: project)
                && only?.contains($0.id) != false
        }
    }

    /// What a press would act on: ticked, on this page, one folder.
    private var ids: [String] {
        PhoneRowSelection.acting(column, selected: selection, cards: cards,
                                 dispatchEnabled: board.dispatchEnabled)
    }

    private var chosen: [BoardCard] {
        let all = cards
        return ids.compactMap { id in all.first { $0.id == id } }
    }

    var body: some View {
        // Asked of the whole board once a pass, never once a row.
        let chosen = self.chosen
        let ids = chosen.map(\.id)
        let listed = PhoneRowSelection.listed(
            column, cards: board.sorted(cards, memo: sortMemos.memo(column)),
            selected: selection,
            dispatchEnabled: board.dispatchEnabled)
        let main = mainVerb(ids)
        let tools = toolVerbs(chosen)
        return BoardPageFrame(title: "\(ids.count) chosen", screen: "board_select",
                              cancels: true, lazy: true) {
            ForEach(listed) { card in row(card, given: chosen) }
            if !note.isEmpty {
                Text(note).lookFont(.fine).foregroundStyle(Look.warning)
            }
        } bottom: {
            if refusal.isEmpty {
                // One card ticked and no assistant to offer: no bar at all.
                if main != nil || !tools.isEmpty {
                    LookActionBar(state: .verbs(main: main, more: tools))
                }
            } else {
                LookActionBar(state: .refused(words: refusal, verb: main, more: tools))
            }
        }
        .onReceive(BoardPressReports.shared.$last) { report in
            guard let report, report.id == sent, report.number > before else { return }
            sent = ""
            if report.refusal.isEmpty {
                selection = []
                dismiss()
            } else {
                refusal = report.refusal
            }
        }
        .sensoryFeedback(.selection, trigger: selection)
        .onChange(of: client.snapshot.generatedAt) { _, _ in prune() }
        .onAppear { prune() }
    }

    private func mainVerb(_ ids: [String]) -> LookVerb? {
        guard ids.count >= (stage == .done ? 1 : PhoneRowSelection.minimum) else {
            return nil
        }
        let words = PhoneRowSelection.verb(column, count: ids.count)
        return LookVerb(id: "board-batch", title: words,
                        symbol: stage == .done ? "arrow.triangle.merge" : "play.fill",
                        role: .main) { press() }
    }

    /// The assistant for every chosen card, behind the three dots.
    private func toolVerbs(_ chosen: [BoardCard]) -> [LookVerb] {
        guard stage != .done, !selection.isEmpty else { return [] }
        let shared = pendingTool ?? PhoneRowSelection.sharedTool(chosen)
        return board.tools.filter { board.isInstalled($0) }.map { tool in
            LookVerb(id: "tool-\(tool)", title: "Use \(tool.capitalized)",
                     symbol: shared == tool ? "checkmark" : "person",
                     role: .plain) { retool(tool) }
        }
    }

    private func row(_ card: BoardCard, given chosen: [BoardCard]) -> some View {
        let tick: PhoneRowSelection.Tick = selection.contains(card.id) ? .ticked
            : (PhoneRowSelection.admits(column, card: card, given: chosen,
                                        dispatchEnabled: board.dispatchEnabled)
               ? .open : .barred)
        let why = tick == .barred
            ? PhoneRowSelection.barredReason(column, card: card, given: chosen,
                                             dispatchEnabled: board.dispatchEnabled)
            : ""
        let ticks = $selection
        let id = card.id
        return BoardSelectRow(held: rows.row(BoardSelectRowFacts(
            card: card, reading: client.boardReading(card), stage: stage,
            tick: tick, why: why, leaving: client.cardLeaving(card.id))) {
            if let index = ticks.wrappedValue.firstIndex(of: id) {
                ticks.wrappedValue.remove(at: index)
            } else if tick == .open {
                ticks.wrappedValue.append(id)
            }
        })
    }

    private func press() {
        let picked = ids
        refusal = ""
        before = BoardPressReports.shared.count
        switch stage {
        case .prep: sent = BoardPress.planId(picked)
        case .backlog: sent = BoardPress.startId(picked)
        case .done: sent = BoardPress.mergeId(picked, all: false)
        case .queue, .active: return
        }
        Task { @MainActor in
            switch stage {
            case .prep: await BoardPress.plan(picked, client: client)
            case .backlog: await BoardPress.start(picked, client: client)
            case .done: await BoardPress.merge(picked, all: false, client: client)
            case .queue, .active: return
            }
        }
    }

    private func retool(_ tool: String) {
        let targets = PhoneRowSelection.retoolIds(chosen, to: tool)
        guard !targets.isEmpty else { return }
        note = ""
        pendingTool = tool
        Task { @MainActor in
            for id in targets {
                let result = await client.enqueue(action: PhoneActions.boardUpdate,
                                                  fields: ["card_id": id, "tool": tool],
                                                  scope: id)
                if !result.ok {
                    pendingTool = nil
                    note = result.detail
                    return
                }
            }
        }
    }

    /// Ticks the new board no longer allows are dropped.
    private func prune() {
        let kept = PhoneRowSelection.prune(column, selected: selection,
                                           in: board.cards(in: column),
                                           dispatchEnabled: board.dispatchEnabled)
        if kept != selection { selection = kept }
    }
}
