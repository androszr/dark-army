import SwiftUI
import UIKit

/// Whether the Board's list is scrolled off its top. A plain class held in
/// `@State`: it is written on every crossing and read only at a chip press.
private final class BoardScrollSpot {
    var down = false
    var atEnd = true
    var queueLanded = false
    var landing = 0
}

/// A row of the Board's list: no separator, no system ground.
struct BoardListRow: ViewModifier {
    func body(content: Content) -> some View {
        content
            .listRowInsets(EdgeInsets(top: 4, leading: Look.Size.edge,
                                      bottom: 4, trailing: Look.Size.edge))
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
    }
}

/// A page pushed from the Board.
private enum BoardPage: Hashable {
    case select(BoardStage)
    case epic(String)
    case finishedEpics
    case ship
    case unsent
}

/// The card open on one side of a swipe.
private struct OpenCard: Equatable {
    var id: String
    var side: PhoneCardSwipe.Side
}

/// The Board shows one stage at a time (`docs/phone-contract.md`, *The Board
/// shows one stage at a time*): the project row, the stages, and the chosen
/// stage's cards, the ones that wait for the person first. It opens on Active
/// each time the app is opened. A tap opens the card; a swipe right offers
/// its next step and left the rest.
struct BoardView: View {
    @Environment(\.phoneSheets) private var sheets
    /// The one project choice every tab reads (`PhoneProjectChoice`), `""`
    /// for `ALL`, resolved through `FleetProjects.resolve` on every read.
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject var client: PhoneClient
    @ObservedObject var outbox: OutboxStore
    @ObservedObject private var presses = CardPress.presses
    /// The cards a Merge was last pressed on, kept until the person closes it.
    @AppStorage(MergeRunRule.key) private var mergeRun = ""
    @AppStorage(MergeRunRule.notesKey) private var mergeNotes = ""
    /// The notes above the list that were put away.
    @State private var dismissedNotes: Set<String> = []

    @State private var stage: BoardStage
    @State private var page: BoardPage?
    @State private var opened: OpenCard?
    /// The drawn layout while a finger is on a card or a side is open, so
    /// nothing moves under it; and the card the finger is on.
    @State private var frozen: BoardStageRule.Sections?
    @State private var dragged = ""
    /// Done sorted by newest, for this visit.
    @State private var newestFirst = false
    /// Each stage's last sort.
    @StateObject private var sortMemos = PhoneSortMemos()
    @State private var ask: LookAsk?
    /// Done's clear: the scope asked about, the one sent, and why not.
    @State private var askedClear: ClearDoneScope?
    @State private var pendingClear: ClearDoneScope?
    @State private var clearRefusal = ""
    /// Whether the list is scrolled off its top, for the project choice's
    /// count. A plain class, so a scroll redraws nothing.
    @State private var spot = BoardScrollSpot()
    /// The card a hold just ticked, so the release is not also a tap.
    @State private var held: (id: String, at: Date)?
    /// What each stage's choosing page has ticked, for this visit.
    @State private var ticks: [BoardStage: [String]] = [:]
    /// The card a hold found nothing to choose beside, for a moment.
    @State private var tooFew = ""
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    /// The scroll anchors of the list's first and last content.
    private static let listTop = "board:top"
    private static let listEnd = "board:end"

    private var board: Board { client.snapshot.board }

    /// `opening` and `swiped` are for a test or a picture; the app opens on
    /// Active with nothing swiped.
    init(client: PhoneClient, outbox: OutboxStore,
         opening: BoardStage = BoardStage.launch,
         swiped: (id: String, side: PhoneCardSwipe.Side)? = nil) {
        self.client = client
        self.outbox = outbox
        _stage = State(initialValue: opening)
        _opened = State(initialValue: swiped.map { OpenCard(id: $0.id, side: $0.side) })
    }

    /// Queue is not drawn for a Mac that publishes no places.
    private var shownStage: BoardStage {
        BoardStage.shown(queue: board.queueColumnSupported).contains(stage)
            ? stage : BoardStage.launch
    }

    var body: some View {
        VStack(spacing: 0) {
            // The project row is pinned above the one scroll, so another
            // project is always one tap away. `ALL` stays pressable while a
            // choice is up, even one with no names listed.
            if board.available && (!projects.isEmpty || !activeProject.isEmpty) {
                projectStrip.background(Look.canvas)
            }
            // Queue opens at its bottom, so its stages stand above the list.
            // At the largest text they can outgrow their share: then
            // they scroll, the chosen one in the middle.
            if board.available && shownStage == .queue {
                ViewThatFits(in: .vertical) {
                    head(project: activeProject)
                    ScrollView { head(project: activeProject) }
                        .defaultScrollAnchor(.center)
                }
            }
            ScrollViewReader { proxy in
                List {
                    if board.available { stageRows } else { unavailable }
                }
                .listStyle(.plain)
                .listRowSpacing(0)
                .scrollContentBackground(.hidden)
                .environment(\.defaultMinListRowHeight, 1)
                .onScrollSpot({ spot.down = $0 }, atEnd: { spot.atEnd = $0 })
                .refreshable { PhoneAnalytics.shared.pulled(); await client.refreshNow() }
                // Another project or stage is another list: from its top.
                .onChange(of: activeProject) { _, _ in land(proxy) }
                .onChange(of: stage) { _, _ in land(proxy) }
                .onAppear {
                    if shownStage == .queue && !spot.queueLanded { land(proxy) }
                }
                // A card that joins at the top moves nothing being read.
                .onChange(of: queueCount) { _, _ in
                    // A sorted Queue opens at its top and stays put.
                    guard board.ranksByHand else { return }
                    // Only where the list can say it stands at its end.
                    if #available(iOS 18.0, *), shownStage == .queue, spot.atEnd {
                        land(proxy)
                    }
                }
            }
        }
        .background(Look.canvas)
        .safeAreaInset(edge: .bottom, spacing: 0) { BoardUndoBar() }
        .navigationDestination(item: $page) { pushed($0) }
        .lookAsk($ask)
        // Kept or swiped away: nothing stays armed. Clear's own press has
        // run by now.
        .onChange(of: ask?.id) { _, now in
            if now == nil { askedClear = nil }
        }
        // The hold's one tick, as it opens the choosing page.
        .sensoryFeedback(trigger: held?.id) { _, new in
            new == nil ? nil : .selection
        }
        .onChange(of: client.snapshot.generatedAt) { _, _ in noteClearSnapshot() }
        .onChange(of: stage) { old, new in
            opened = nil
            // The Mac's report of a batch start stands until the stage changes.
            if old == .backlog {
                client.notePipeline(PhoneRowSelection.startScope, "")
            }
            spot.atEnd = true
            frozen = nil
            dragged = ""
            PhoneAnalytics.shared.boardStageChosen(new, previous: old)
        }
        // Another page asked for a stage: now, or as the Board is first drawn.
        .onReceive(PhoneRouter.shared.$boardAsk) { _ in
            guard let asked = PhoneRouter.shared.takeBoardStage() else { return }
            page = nil
            stage = asked
        }
        .onChange(of: choice.name) { _, _ in
            opened = nil
            frozen = nil
            dragged = ""
        }
        .onChange(of: opened) { _, now in
            if now == nil && dragged.isEmpty { frozen = nil }
        }
        .onDisappear {
            opened = nil
            frozen = nil
            ask = nil
        }
    }

    // MARK: - The project row

    private var projectStrip: some View {
        PhoneProjectStrip(names: projects, active: activeProject,
                          total: openProjects.count,
                          counts: BoardProjects.counts(openProjects),
                          live: client.snapshot.projectChipFacts,
                          noun: (one: "open card", many: "open cards"),
                          addable: PhoneProjectShow.addable(board: board, choice: choice),
                          onShow: PhoneProjectShow.onShow(board: board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.board.rawValue),
                          onHide: PhoneProjectShow.onHide(board: board, client: client,
                                                          choice: choice,
                                                          surface: PhoneTab.board.rawValue),
                          surface: PhoneTab.board.rawValue,
                          pinned: true,
                          press: { press in
                              noteProjectPress(press)
                              choice.handle(press, on: .board)
                          })
    }

    private var openProjects: [String] {
        BoardProjects.openColumns.flatMap { board.cards(in: $0).map(\.project) }
            + board.missingOpenProjects
    }

    /// Only the projects the Mac says have a live session.
    private var projects: [String] {
        choice.names(board: board)
    }

    /// The stored choice resolved against the names on screen.
    private var activeProject: String {
        // `""` is `ALL` whatever the names are, so the walk is skipped.
        guard !choice.name.isEmpty else { return choice.name }
        return choice.active(board: board)
    }

    private func inProject(_ card: BoardCard, _ project: String) -> Bool {
        BoardProjects.matches(project: card.project, active: project)
    }

    /// A chip tap that changes the project is counted: one or ALL, and
    /// whether the list was scrolled down. Never a name.
    private func noteProjectPress(_ press: ProjectChipFacts.Press) {
        guard case .choose(let name) = press, name != activeProject else { return }
        PhoneAnalytics.shared.boardProjectChosen(
            scope: name.isEmpty ? "all" : "one", scrolled: spot.down)
    }

    /// A stage is read from its top, Queue from its bottom, where Next is,
    /// unless the Mac sorts the board another way.
    private func land(_ proxy: ScrollViewProxy) {
        let queue = shownStage == .queue
        let foot = queue && board.ranksByHand
        spot.queueLanded = queue
        spot.landing += 1
        let mine = spot.landing
        DispatchQueue.main.async {
            if foot {
                proxy.scrollTo(Self.listEnd, anchor: .bottom)
                // A lazy list only guesses the height of rows not yet drawn,
                // so the first jump can stop short: go again once they are.
                for wait in [0.1, 0.3] {
                    DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
                        if spot.landing == mine {
                            proxy.scrollTo(Self.listEnd, anchor: .bottom)
                        }
                    }
                }
            } else {
                proxy.scrollTo(Self.listTop, anchor: .top)
            }
        }
    }

    private var queueCount: Int {
        shownStage == .queue ? stageCards(.queue, project: activeProject).count : 0
    }

    /// The stages and the thin line, above Queue's list.
    private func head(project: String) -> some View {
        VStack(spacing: 8) {
            segments(project: project)
            thinLine(cards: stageCards(.queue, project: project), project: project)
        }
        .padding(.horizontal, Look.Size.edge)
        .padding(.vertical, 4)
    }

    // MARK: - The stages and the thin line

    /// The stage's number: the Mac's tally under `ALL`, else the cards drawn
    /// and the ones known to be missing.
    private func count(_ stage: BoardStage, project: String) -> Int {
        let id = stage.column
        if !project.isEmpty || board.counts.isEmpty || id == "queue" {
            return board.shownCards(in: id).filter { inProject($0, project) }.count
                + board.missing(in: id, project: project).count
        }
        if id == "done" { return board.doneShownCount }
        // The Mac counts by the stored column: a queued card is counted in
        // Queue, so it comes off its stored column's number.
        let queued = board.queueColumnSupported
            ? board.cards(in: id).filter(\.isQueued).count : 0
        return (board.counts[id] ?? 0) - queued
    }

    private func segments(project: String) -> some View {
        let shown = BoardStage.shown(queue: board.queueColumnSupported)
        var counts: [String: String] = [:]
        for one in shown {
            counts[one.rawValue] = ShortRow.number(
                count(one, project: project),
                board.missing(in: one.column, project: project))
        }
        return LookSegments(items: shown.map { (id: $0.rawValue, title: $0.title) },
                            choice: Binding(get: { shownStage.rawValue },
                                            set: { stage = BoardStage(rawValue: $0) ?? stage }),
                            counts: counts)
    }

    @ViewBuilder
    private func thinLine(cards: [BoardCard], project: String) -> some View {
        let facts = menuFacts(cards: cards, project: project)
        let entries = BoardStageRule.menu(shownStage, facts)
        let drawn = shownStage == .done ? doneDrawn(cards) : []
        let needsYou = drawn.filter { $0.band == .needsYou }.count
        let inLine = drawn.filter { $0.band == .line }.count
        let fact = BoardStageRule.fact(shownStage, count: cards.count,
                                       mergeable: facts.mergeable,
                                       needsYou: needsYou, inLine: inLine)
        // And the Mac's order, where it is not the usual one and Sort by
        // newest is not standing over it.
        let order = shownStage == .done && newestFirst
            ? "" : BoardSort.words(board.sort, turned: board.sortTurned)
        let line = [fact, order]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        if !line.isEmpty || !entries.isEmpty {
            HStack(spacing: 8) {
                Text(line)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if !entries.isEmpty {
                    LookMoreMenu(more: entries.map { verb($0, project: project) },
                                 round: true)
                }
            }
        }
    }

    private var autostartShown: Bool {
        if let want = client.settlingPreferences[PhoneClient.autostartSettlingKey] {
            return want == "on"
        }
        return board.autostartEnabled
    }

    private var clearOffered: Bool {
        board.clearDoneWritable && board.hasSafeDoneClearToken && board.doneCount > 0
    }

    private func menuFacts(cards: [BoardCard], project: String) -> BoardStageRule.MenuFacts {
        var facts = BoardStageRule.MenuFacts()
        let stage = shownStage
        facts.cards = cards.count
        facts.newestFirst = newestFirst
        if BoardStageRule.selects(stage) {
            let supported = stage == .prep ? board.refineBatchSupported
                : (stage == .backlog ? board.startBatchSupported : board.mergeWritable)
            facts.selectable = supported && PhoneRowSelection.offersSelect(
                stage.column, cards: cards, dispatchEnabled: board.dispatchEnabled)
        }
        switch stage {
        case .backlog:
            if board.dispatchEnabled && board.startProjectWritable {
                for name in Set(cards.map(\.project)).sorted() {
                    let planned = board.backlog(in: name)
                    let root = Board.pipelineRoot(cards: planned)
                    if !root.isEmpty {
                        facts.startProjects.append(.init(id: root, name: name,
                                                         count: planned.count))
                    }
                }
            }
        case .queue, .active:
            // With a Queue stage, its menu holds these and Active's holds none.
            if stage == .active && board.queueColumnSupported { break }
            if board.preferencesWritable {
                if stage == .active { facts.parallel = parallelSteps(project: project) }
                facts.autostart = autostartShown
                for (root, _) in board.parallelOverrides.sorted(by: { $0.key < $1.key }) {
                    let name = board.cards.first { $0.root == root }?.project ?? ""
                    if !name.isEmpty
                        && BoardProjects.matches(project: name, active: project) {
                        facts.sharedNumbers.append(.init(id: root, name: name,
                                                         count: max(1, board.parallelLimit)))
                    }
                }
            }
        case .done:
            if board.mergeWritable {
                facts.mergeable = mergeable(cards).count
            }
            facts.finishedEpics = finishedEpics(project: project).map {
                .init(id: $0.id, name: $0.title, count: 1)
            }
            if clearOffered {
                if project.isEmpty {
                    facts.clear.append(.init(id: "", name: "", count: board.doneCount))
                }
                if board.clearDoneProjectWritable {
                    for one in board.doneScopes
                    where BoardProjects.matches(project: one.project, active: project) {
                        facts.clear.append(.init(
                            id: one.root,
                            name: DoneScope.name(one.project, root: one.root,
                                                 among: board.doneScopes),
                            count: one.count))
                    }
                }
            }
        case .prep:
            break
        }
        return facts
    }

    private func verb(_ entry: BoardStageRule.Entry, project: String) -> LookVerb {
        let title = BoardStageRule.title(entry)
        func make(_ id: String, _ symbol: String, destructive: Bool = false,
                  _ action: @escaping () -> Void) -> LookVerb {
            LookVerb(id: id, title: title, symbol: symbol,
                     role: destructive ? .destructive : .plain, action: action)
        }
        switch entry {
        case .selectCards:
            return make("select", "checkmark.circle") {
                page = .select(shownStage)
            }
        case .startProject(let root, _, _):
            return make("start-project-\(root)", "play.fill") {
                ask = LookAsk(id: "start-project-\(root)", title: title,
                              detail: "Each planned card starts as places free up.",
                              act: "Start all", keep: "Not yet") { startProject(root) }
            }
        case .autostart(let on):
            return make("autostart", on ? "checkmark" : "circle") { setAutostart(!on) }
        case .sharedNumber(let root, _, _):
            return make("shared-\(root)", "arrow.uturn.backward") {
                PhoneQueueGroup.setLimit(0, root: root, client: client)
            }
        case .parallel(let root, _, let to):
            return make("parallel-\(root)-\(to)", "person.2") {
                PhoneQueueGroup.setLimit(to, root: root, client: client)
            }
        case .mergeAll:
            return make("merge-all", "arrow.triangle.merge") {
                // The board's own order, so a view choice never changes
                // what merges first.
                let ids = mergeable(board.shownCards(in: "done")
                    .filter { inProject($0, project) }).map(\.id)
                Task { @MainActor in
                    await BoardPress.merge(ids, all: true, client: client)
                }
            }
        case .sortNewest, .sortImportance:
            return make("sort", "arrow.up.arrow.down") { newestFirst.toggle() }
        case .epics:
            return make("epics", "square.stack.3d.up") { page = .finishedEpics }
        case .clearFinished(let root, _, _):
            return make("clear-\(root)", "xmark.bin", destructive: true) {
                askClear(root: root)
            }
        }
    }

    private func setAutostart(_ on: Bool) {
        let key = PhoneClient.autostartSettlingKey
        let want = on ? "on" : "off"
        Task { @MainActor in
            let result = await client.enqueue(action: PhoneActions.setBoardAutostart,
                                              fields: ["enabled": want], scope: key)
            if result.ok {
                client.beginSettlingPreference(key, want: want)
            } else if !result.detail.isEmpty {
                client.notePipeline(key, result.detail)
            }
        }
    }

    private func startProject(_ root: String) {
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.boardStartProject,
                                           fields: ["root": root], scope: root)
            client.notePipeline("board:project", result.detail)
        }
    }

    // MARK: - The chosen stage

    private func stageCards(_ stage: BoardStage, project: String) -> [BoardCard] {
        board.sorted(BoardVisibleCards(columns: [stage.column],
                                       cards: { board.shownCards(in: $0) },
                                       keepProject: { inProject($0, project) })
                         .visible(in: stage.column),
                     memo: sortMemos.memo(stage.rawValue))
    }

    @ViewBuilder
    private var stageRows: some View {
        let project = activeProject
        let stage = shownStage
        let cards = stageCards(stage, project: project)
        let readings = Dictionary(cards.map { ($0.id, client.boardReading($0)) },
                                  uniquingKeysWith: { a, _ in a })
        if stage != .queue {
            segments(project: project)
                .modifier(BoardListRow())
                .id(Self.listTop)
            thinLine(cards: cards, project: project)
                .modifier(BoardListRow())
        } else if !board.ranksByHand {
            // Where a sorted Queue opens.
            Color.clear.frame(height: 1)
                .modifier(BoardListRow())
                .id(Self.listTop)
        }
        notes(stage)
        if stage == .done {
            shipRow(project: project)
            mergeResult
        }
        if stage == .prep {
            IdeaDraftRow(client: client, outbox: outbox, project: project)
            unsentRow
        }
        if cards.isEmpty {
            empty(stage, project: project)
            // An empty line still says how many agents each project runs.
            if stage == .queue { queueGroups(atWork(project: project), cards: []) }
        } else if stage == .queue {
            queueRows(cards, project: project)
        } else {
            cardRows(stage, cards: cards, readings: readings)
            missingLine(stage, project: project)
        }
        if stage == .queue {
            Color.clear.frame(height: 1)
                .modifier(BoardListRow())
                .id(Self.listEnd)
        }
    }

    /// The projects with an agent running.
    private func atWork(project: String) -> [String] {
        Set(board.cards(in: "in_progress").map(\.project))
            .filter { BoardProjects.matches(project: $0, active: project) }
            .sorted()
    }

    /// The project's counter steps, for an older Mac's Active menu.
    private func parallelSteps(project: String) -> [BoardStageRule.Parallel] {
        let names = Set(board.cards(in: "in_progress").map(\.project)
                        + board.cards(in: "backlog").map(\.project))
        return names.filter { BoardProjects.matches(project: $0, active: project) }
            .sorted()
            .compactMap { name in
                let root = Board.pipelineRoot(
                    cards: board.running(in: name) + board.backlog(in: name))
                guard !root.isEmpty else { return nil }
                let limit = Board.resolvedLimit(
                    cards: board.queued(in: name) + board.running(in: name),
                    fallback: board.parallelLimit)
                let shown = BoardQueueRules.shown(
                    nil,
                    settling: client.settlingPreferences[
                        PhoneClient.parallelSettlingKey(root)],
                    limit: max(1, limit), shared: max(1, board.parallelLimit))
                return BoardStageRule.Parallel(
                    root: root, name: name,
                    fewer: BoardQueueRules.step(shown, by: -1,
                                                choices: board.parallelChoices),
                    more: BoardQueueRules.step(shown, by: 1,
                                               choices: board.parallelChoices))
            }
    }

    private static func noteKeys(_ stage: BoardStage) -> [String] {
        switch stage {
        case .prep: return [PhoneRowSelection.scope]
        case .backlog: return [PhoneRowSelection.startScope, "board:project"]
        case .queue, .active: return [PhoneClient.autostartSettlingKey]
        case .done: return []
        }
    }

    /// What the Mac answered to a press that has no card to sit under.
    @ViewBuilder
    private func notes(_ stage: BoardStage) -> some View {
        ForEach(Self.noteKeys(stage), id: \.self) { key in
            // A read refusal stays in the queue for ten minutes, so the one
            // put away is remembered by its press.
            let kept = client.queueNote(for: key)
            let queued = kept.flatMap { dismissedNotes.contains($0.id) ? nil : $0 }
            if let text = queued?.text ?? client.pipelineNotices[key], !text.isEmpty {
                DecryptButton {
                    if let kept { dismissedNotes.insert(kept.id) }
                    client.readQueueNote(for: key)
                    client.notePipeline(key, "")
                } label: {
                    Text(text)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                               alignment: .leading)
                }
                .buttonStyle(.plain)
                .accessibilityHint("Puts this note away")
                .modifier(BoardListRow())
            }
        }
        if stage == .active && !board.queueColumnSupported {
            ForEach(parallelSteps(project: activeProject), id: \.root) { one in
                let key = PhoneClient.parallelSettlingKey(one.root)
                if let text = client.queueNote(for: key)?.text
                    ?? client.pipelineNotices[key], !text.isEmpty {
                    Text(text)
                        .lookFont(.fine)
                        .foregroundStyle(Look.warning)
                        .modifier(BoardListRow())
                }
            }
        }
        if stage == .done && !clearRefusal.isEmpty {
            Text(clearRefusal)
                .lookFont(.fine)
                .foregroundStyle(Look.warning)
                .modifier(BoardListRow())
        }
        if stage == .done && pendingClear != nil {
            AgentChatterView(.line, wait: .clearingDone, seed: "clear-done",
                             spoken: "Clearing done items")
                .id("clear-done")
                .modifier(BoardListRow())
        }
    }

    @ViewBuilder
    private func cardRows(_ stage: BoardStage, cards: [BoardCard],
                          readings: [String: CardStateReading]) -> some View {
        let byId = Dictionary(cards.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let sections = BoardStageRule.steady(
            stageSections(stage, cards: cards, readings: readings), held: frozen)
        let first = sections.waiting
        ForEach(first, id: \.self) { id in
            if let card = byId[id], let reading = readings[id] {
                cardRow(card, reading: reading, stage: stage)
            }
        }
        ForEach(sections.groups, id: \.epic) { group in
            if stage == .done {
                bandHeading(group.epic)
                ForEach(group.ids, id: \.self) { id in
                    if let card = byId[id], let reading = readings[id] {
                        cardRow(card, reading: reading, stage: stage)
                    }
                }
            } else {
                epicRow(group, byId: byId)
            }
        }
        ForEach(sections.rest, id: \.self) { id in
            if let card = byId[id], let reading = readings[id] {
                cardRow(card, reading: reading, stage: stage)
            }
        }
        if BoardStageRule.hinted(stage) {
            Text(BoardStageRule.swipeHint)
                .lookFont(.fine)
                .foregroundStyle(Look.subtle)
                .frame(maxWidth: .infinity)
                .multilineTextAlignment(.center)
                .modifier(BoardListRow())
        }
    }

    /// The cards as the rule reads them, Done newest first where asked.
    private func drawnMembers(_ stage: BoardStage,
                              cards: [BoardCard]) -> [BoardEpics.Member] {
        let members = cards.map {
            BoardEpics.Member(id: $0.id, epic: $0.epicId,
                              rank: BoardEpics.rank($0.epicRank))
        }
        guard stage == .done && newestFirst else { return members }
        let doneAt = Dictionary(cards.map { ($0.id, $0.doneAt) },
                                uniquingKeysWith: { a, _ in a })
        let order = BoardStageRule.newestFirst(members.map(\.id), doneAt: doneAt)
        let byId = Dictionary(members.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return order.compactMap { byId[$0] }
    }

    private func stageSections(
        _ stage: BoardStage, cards: [BoardCard],
        readings: [String: CardStateReading]) -> BoardStageRule.Sections {
        BoardStageRule.sections(
            stage, cards: drawnMembers(stage, cards: cards),
            waiting: Set(readings.filter { $0.value.waitsOnPerson }.map(\.key)),
            // None while the Mac has epics hidden: every card in one list.
            epics: board.showEpics ? Set(board.epics.map(\.id)) : [],
            bands: stage == .done ? doneBands(cards) : [])
    }

    private static let bandKey = "band:"

    private func doneDrawn(_ cards: [BoardCard]) -> [(card: BoardCard, band: DoneBand)] {
        CardStateRule.doneOrder(cards) { client.boardReading($0) }
    }

    /// Done's groups. Sort by newest works inside Ready and Finished, a card
    /// a Lead has still last among the ready ones.
    private func doneBands(_ cards: [BoardCard]) -> [BoardStageRule.Group] {
        let drawn = doneDrawn(cards)
        return DoneBand.allCases.compactMap { band in
            var members = drawn.filter { $0.band == band }.map(\.card)
            if newestFirst && (band == .ready || band == .rest) {
                let doneAt = Dictionary(members.map { ($0.id, $0.doneAt) },
                                        uniquingKeysWith: { a, _ in a })
                let held = Set(members.filter { CardStateRule.spot($0) != nil }.map(\.id))
                let order = BoardStageRule.newestFirst(members.map(\.id), doneAt: doneAt)
                let ids = order.filter { !held.contains($0) } + order.filter { held.contains($0) }
                let byId = Dictionary(members.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
                members = ids.compactMap { byId[$0] }
            }
            return members.isEmpty ? nil
                : BoardStageRule.Group(epic: Self.bandKey + String(band.rawValue),
                                       ids: members.map(\.id))
        }
    }

    @ViewBuilder
    private func bandHeading(_ key: String) -> some View {
        if let raw = Int(key.dropFirst(Self.bandKey.count)),
           let band = DoneBand(rawValue: raw) {
            Text(band.title)
                .lookFont(.detail, .semibold)
                .foregroundStyle(band == .needsYou ? Look.warning : Look.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityAddTraits(.isHeader)
                .modifier(BoardListRow())
        }
    }

    /// The layout as it would be drawn now.
    private func liveSections(_ stage: BoardStage) -> BoardStageRule.Sections {
        let cards = stageCards(stage, project: activeProject)
        return stageSections(stage, cards: cards, readings: Dictionary(
            cards.map { ($0.id, client.boardReading($0)) },
            uniquingKeysWith: { a, _ in a }))
    }

    private func epicRow(_ group: BoardStageRule.Group,
                         byId: [String: BoardCard]) -> some View {
        let all = board.cards.filter { $0.epicId == group.epic }
        let stages = BoardEpics.stageCounts(
            group.epic, cards: all.map { (epic: $0.epicId, row: $0.column) })
        let total = stages.reduce(0, +)
        let done = stages.last ?? 0
        let title = board.epics.first { $0.id == group.epic }?.title ?? ""
        let project = group.ids.compactMap { byId[$0]?.project }.first ?? ""
        let detail = [project, BoardEpics.tallyLine(stages: stages,
                                                    here: group.ids.count)]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        // A card that needs the person outranks one merely ready to merge.
        let waiting = all.map { client.boardReading($0) }.filter { $0.waitsOnPerson }
        let calling = waiting.first { $0.tone == .needsYou } ?? waiting.first
        return LookCard(needsYou: calling?.tone == .needsYou) {
            VStack(alignment: .leading, spacing: 8) {
                LookRow(symbol: "square.stack.3d.up",
                        title: title.isEmpty ? "Epic" : title,
                        detail: detail, opens: { page = .epic(group.epic) })
                LookProgressBar(value: total > 0 ? Double(done) / Double(total) : 0,
                                spoken: tallySpoken(done, total))
                if let calling { CardStateChip(calling) }
            }
        }
        .modifier(BoardListRow())
    }

    private func cardRow(_ card: BoardCard, reading: CardStateReading,
                         stage: BoardStage) -> some View {
        let facts = rowFacts(card, stage: stage)
        let next = BoardStageRule.next(stage, facts)
        let rest = BoardStageRule.rest(stage, facts)
        let nextButtons = next.map { verb in
            [BoardSwipeButton(id: "next", title: CardVerbWords.title(verb),
                              symbol: CardVerbWords.symbol(verb) ?? "play.fill") {
                swiped(card, stage: stage, side: "next", word: verb.rawValue)
                press(verb, card: card)
            }]
        } ?? []
        let heldPress = CardPress.held(card: card.id)
        let holding = heldPress != nil
        let leaving = client.cardLeaving(card.id)
        let mark = leaving ? PhoneClient.cardLeavingLine
            : (holding ? "" : (client.queueMark(for: card.id) ?? ""))
        let note = (tooFew == card.id ? PhoneCardHold.tooFewLine : nil)
            ?? client.queueNote(for: card.id)?.text
            ?? nonEmpty(client.pipelineNotices[card.id])
            ?? nonEmpty(client.boardNotices[card.id]) ?? ""
        // In the line the place stands where the portrait would.
        let spot = stage == .done ? CardStateRule.spot(card) : nil
        let place = spot.flatMap { ["line", "held"].contains($0.state) && $0.place > 0
            ? $0.place : nil }
        var made = BoardTileFacts(
            card: card, reading: reading,
            face: place == nil ? client.boardFace(card, lead: stage == .active) : nil,
            stage: stage,
            merged: card.mergeState == "merged", mark: mark, note: note,
            leaving: leaving, goalLine: card.goalLine, goalMark: card.goalMark,
            goalWarns: card.goalMarkTone == "warn",
            prepare: card.worktreePrepare)
        made.place = place
        if let heldPress, let verb = CardPress.verb(of: heldPress) {
            made.heldWords = CardVerbWords.held(verb)
            made.heldSince = heldPress.since
        }
        if stage == .done && !holding && !leaving, let next {
            made.verb = LookVerb(id: "tile-\(card.id)", title: CardVerbWords.title(next),
                                 role: .plain) { self.press(next, card: card) }
        }
        let large = dynamicTypeSize.isAccessibilitySize
        let tile = made
        return BoardSwipeRow(
            next: holding ? [] : nextButtons,
            rest: !holding
                ? restButtons(rest, card: card, stage: stage) : [],
            open: opened?.id == card.id ? opened?.side : nil,
            onOpen: { side in opened = side.map { OpenCard(id: card.id, side: $0) } },
            onDragging: { moving in
                if moving {
                    dragged = card.id
                    frozen = frozen ?? liveSections(stage)
                } else {
                    dragged = ""
                    if opened == nil { frozen = nil }
                }
            }) {
            VStack(spacing: 6) {
                DecryptButton {
                    tap(card)
                } label: {
                    BoardTile(facts: tile, faceOutside: true)
                }
                .buttonStyle(.borderless)
                .disabled(leaving)
                .accessibilityElement(children: .combine)
                .accessibilityLabel(tile.spoken)
                .simultaneousGesture(LongPressGesture(
                    minimumDuration: PhoneCardHold.minimumDuration,
                    maximumDistance: PhoneCardHold.maximumDistance)
                    .onEnded { _ in hold(card, stage: stage) })
                // A borderless button draws an image as a flat tint, and the
                // row needs that style, so the portrait lies over the card.
                .overlay(alignment: .topLeading) {
                    if let face = tile.face {
                        LookFace(slug: face.slug, state: face.state, size: BoardTile.faceSize)
                            .padding(Look.Size.edge)
                            .lookQuiet(leaving, dark: 0.45)
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                }
                .overlay(alignment: .topTrailing) {
                    if let button = tile.verb, !large {
                        TileVerbButton(verb: button)
                            .padding(Look.Size.edge)
                    }
                }
                if let button = tile.verb, large {
                    TileVerbButton(verb: button, wide: true)
                }
            }
        }
        .modifier(BoardListRow())
        // A row that leaves the list takes its hold on the order with it.
        .onDisappear {
            if dragged == card.id { dragged = "" }
            if opened?.id == card.id { opened = nil }
            if dragged.isEmpty && opened == nil { frozen = nil }
        }
        .onChange(of: client.queueNote(for: card.id)) { _, queued in
            guard let queued else { return }
            client.notePipeline(card.id, queued.text)
            client.readQueueNote(for: card.id)
        }
    }

    private func tallySpoken(_ done: Int, _ total: Int) -> String {
        "\(done) of \(total) done"
    }

    private func nonEmpty(_ text: String?) -> String? {
        text.flatMap { $0.isEmpty ? nil : $0 }
    }

    /// The card's screen, where everything about it is.
    private func tap(_ card: BoardCard) {
        if let held, PhoneCardHold.consumesTap(held: held.id, tapped: card.id,
                                               heldAt: held.at, now: Date()) {
            self.held = nil
            return
        }
        held = nil
        if opened != nil {
            opened = nil
            return
        }
        sheets?.show(.card(card))
    }

    /// A hold ticks the card and opens the page where several are chosen.
    private func hold(_ card: BoardCard, stage: BoardStage) {
        let supported = stage == .prep ? board.refineBatchSupported
            : (stage == .backlog ? board.startBatchSupported : board.mergeWritable)
        let cards = stageCards(stage, project: activeProject)
        guard !client.cardLeaving(card.id) else { return }
        if PhoneCardHold.tooFew(column: stage.column, cards: cards, supported: supported,
                                dispatchEnabled: board.dispatchEnabled) {
            held = (card.id, Date())
            tooFew = card.id
            Task { @MainActor in
                try? await Task.sleep(for: .seconds(3))
                if tooFew == card.id { tooFew = "" }
            }
            return
        }
        guard PhoneCardHold.entersSelect(
            column: stage.column, card: card, cards: cards,
            supported: supported, pressOut: false, selecting: nil,
            dispatchEnabled: board.dispatchEnabled)
        else { return }
        held = (card.id, Date())
        opened = nil
        ticks[stage] = PhoneRowSelection.holding(
            stage.column, card: card, selected: ticks[stage] ?? [], cards: cards,
            dispatchEnabled: board.dispatchEnabled)
        page = .select(stage)
    }

    private func ticked(_ stage: BoardStage) -> Binding<[String]> {
        Binding(get: { ticks[stage] ?? [] }, set: { ticks[stage] = $0 })
    }

    // MARK: - The swipe

    private func rowFacts(_ card: BoardCard, stage: BoardStage) -> BoardStageRule.Facts {
        var facts = BoardStageRule.Facts()
        facts.leaving = client.cardLeaving(card.id)
        facts.primary = PhoneCardSwipe.primary(
            column: card.column,
            // A card with nothing left to do offers neither, as on its screen.
            canRefine: !card.noWorkDue
                && PhoneRowSelection.tickable("prep", card: card,
                                              dispatchEnabled: board.dispatchEnabled),
            canStart: !card.noWorkDue
                && PhoneCardSwipe.canStart(card: card,
                                           dispatchEnabled: board.dispatchEnabled),
            reviewMerge: showsReviewMerge(card),
            fix: showsFix(card),
            finish: PhoneCardSwipe.finishOffered(column: card.column,
                                                 mergeState: card.mergeState),
            mergeNext: board.queueWritable && card.column == "done"
                && CardStateRule.offersMergeNext(card))
        facts.answer = PhoneCardAck.showsDecisionAnswer(card: card, board: board)
        facts.working = card.beingWorked
        facts.canSooner = board.parityVerbsWritable && board.ranksByHand
            && sooner(card) != nil
        facts.canRemove = true
        facts.merged = stage == .done
            && PhoneCardSwipe.finishOffered(column: card.column, mergeState: card.mergeState)
        return facts
    }

    private func showsFix(_ card: BoardCard) -> Bool {
        board.mergeWritable && card.column == "done"
            && CardMerge.fixOffered(mergeState: card.mergeState,
                                    daemonOffers: card.mergeOffered,
                                    fixRunning: card.mergeFixRunning)
    }

    private func showsReviewMerge(_ card: BoardCard) -> Bool {
        board.mergeWritable
            && CardStateRule.offersReviewMerge(card)
            && CardMerge.reviewMergeOffered(
                column: card.column, branch: card.worktreeBranch,
                running: card.reviewMergeRunning || card.reviewRunning,
                daemonOffers: card.reviewMergeOffered)
    }

    private func sooner(_ card: BoardCard) -> PhoneCardReorder.Slot? {
        client.index.sooner(id: card.id)
    }

    private func restButtons(_ rest: [BoardStageRule.Rest], card: BoardCard,
                             stage: BoardStage) -> [BoardSwipeButton] {
        rest.map { one in
            BoardSwipeButton(id: one.rawValue, title: BoardStageRule.restTitle(one),
                             symbol: BoardStageRule.restSymbol(one),
                             destructive: one == .remove || one == .clear) {
                swiped(card, stage: stage, side: "rest", word: one.rawValue)
                pressRest(one, card: card)
            }
        }
    }

    private func swiped(_ card: BoardCard, stage: BoardStage, side: String, word: String) {
        opened = nil
        PhoneAnalytics.shared.boardCardSwiped(stage: stage, side: side, verb: word)
    }

    /// The card screen's own rule for each press: at once, held for Undo, or
    /// asked about.
    private func press(_ verb: CardVerb, card: BoardCard) {
        var verb = verb
        if verb == .answer {
            sheets?.show(.card(card))
            return
        }
        if verb == .start && card.planPath.isEmpty && !card.isScout {
            verb = .startUnplanned
        }
        client.notePipeline(card.id, "")
        let live = card.linkState == "live" && !card.sessionId.isEmpty
        switch CardVerbWords.confirm(verb, working: card.beingWorked, sessionLive: live) {
        case .ask:
            ask = verb == .done
                ? LookAsk(id: card.id, title: "Mark this card done?",
                          detail: "Its agent may still be at work, and its terminal closes.",
                          act: CardVerbWords.title(.done), keep: "Keep it open") {
                    write(.done, card: card)
                }
                : LookAsk(id: card.id, title: "Start without a plan?",
                          detail: "The agent starts on the card as it is.",
                          act: "Start unplanned", keep: "Not yet") {
                    write(.startUnplanned, card: card)
                }
        case .undo:
            Task { @MainActor in
                await CardPress.hold(verb, card: card.id, title: card.title,
                                     client: client) {
                    write(verb, card: card, held: true)
                }
            }
        case .now:
            write(verb, card: card)
        }
    }

    private func write(_ verb: CardVerb, card: BoardCard, held: Bool = false) {
        let action: String
        var fields = ["card_id": card.id]
        if verb == .reviewMerge || verb == .fix { forgetMergeNote(card.id) }
        switch verb {
        case .start, .startUnplanned:
            action = PhoneActions.boardDispatch
            if card.planPath.isEmpty && !card.isScout { fields["skip_plan_gate"] = "true" }
        case .refine: action = PhoneActions.boardRefine
        case .reviewMerge: action = PhoneActions.boardReviewMerge
        case .fix: action = PhoneActions.boardMergeFix
        case .mergeNext:
            action = PhoneActions.boardQueueMove
            fields["before_id"] = "first"
        case .done:
            let done = PhoneCardSwipe.doneWrite(card: card, closes: true)
            send(card, action: done.action, fields: done.fields,
                 now: done.action == PhoneActions.closeTerminal, held: held)
            return
        default:
            return
        }
        send(card, action: action, fields: fields, held: held)
    }

    /// `now` is a press that must not be banked: sent with `post`. `held` is
    /// one whose five seconds are over: written down at once, as the card
    /// screen does it, a terminal close included, so leaving the app within
    /// them cannot lose it.
    private func send(_ card: BoardCard, action: String, fields: [String: String],
                      now: Bool = false, held: Bool = false) {
        if held {
            let result = client.enqueueHeld(action: action, fields: fields, scope: card.id)
            client.notePipeline(card.id, result.ok ? "" : result.detail)
            return
        }
        Task { @MainActor in
            let result = now
                ? await client.post(action: action, fields: fields, scope: card.id)
                : await client.enqueue(action: action, fields: fields, scope: card.id)
            client.notePipeline(card.id, result.ok ? "" : result.detail)
        }
    }

    private func pressRest(_ rest: BoardStageRule.Rest, card: BoardCard) {
        client.notePipeline(card.id, "")
        switch rest {
        case .sooner:
            guard let slot = sooner(card) else { return }
            send(card, action: PhoneActions.boardReorder,
                 fields: PhoneCardReorder.fields(cardId: card.id, slot: slot), now: true)
        case .takeOut:
            send(card, action: PhoneActions.boardUnqueue, fields: ["card_id": card.id])
        case .remove:
            ask = LookAsk(id: card.id, title: "Remove this card?",
                          detail: "It leaves the board.",
                          act: "Remove card", keep: "Keep it") { delete(card) }
        case .clear:
            ask = LookAsk(id: card.id, title: "Clear this card?",
                          detail: "Its terminal closes and it leaves the board.",
                          act: "Clear", keep: "Keep it") { [id = card.id] in
                    clearNow(id)
                }
        }
    }

    private func delete(_ card: BoardCard) {
        send(card, action: PhoneActions.boardDelete, fields: ["card_id": card.id])
    }

    /// The card as it is when the question is answered: still in Done and
    /// still merged, with its run as it now stands.
    private func clearNow(_ id: String) {
        guard let card = board.shownCards(in: "done").first(where: { $0.id == id }),
              PhoneCardSwipe.finishOffered(column: card.column,
                                           mergeState: card.mergeState) else {
            clearRefusal = Self.clearChanged
            return
        }
        clear(card)
    }

    /// The card's terminal first, while its run is still live, sent at once
    /// and awaited: a refused close deletes nothing.
    private func clear(_ card: BoardCard) {
        guard card.linkState == "live" && !card.sessionId.isEmpty else {
            delete(card)
            return
        }
        Task { @MainActor in
            let closed = await client.post(
                action: PhoneActions.closeTerminal,
                fields: ["session_id": card.sessionId, "by_person": "1"],
                scope: card.id)
            guard closed.ok else {
                client.notePipeline(card.id, closed.detail)
                return
            }
            delete(card)
        }
    }

    // MARK: - Queue

    private func queueRows(_ cards: [BoardCard], project: String) -> some View {
        queueGroups(Set(cards.map(\.project)).sorted(), cards: cards)
    }

    private func queueGroups(_ names: [String], cards: [BoardCard]) -> some View {
        ForEach(names, id: \.self) { name in
            PhoneQueueGroup(client: client, project: name,
                            cards: cards.filter { $0.project == name }) { card in
                var facts = BoardStageRule.Facts()
                facts.leaving = client.cardLeaving(card.id)
                let line = PhoneQueueGroup.line(name, in: board)
                facts.canSooner = board.queueWritable
                    && BoardQueueLine.sooner(card.id, in: line) != nil
                facts.canTakeOut = board.queueWritable
                let buttons = BoardStageRule.rest(.queue, facts).map { one in
                    BoardSwipeButton(id: one.rawValue, title: BoardStageRule.restTitle(one),
                                     symbol: BoardStageRule.restSymbol(one)) {
                        swiped(card, stage: .queue, side: "rest", word: one.rawValue)
                        if one == .takeOut {
                            pressRest(.takeOut, card: card)
                        } else if let before = BoardQueueLine.sooner(card.id, in: line) {
                            send(card, action: PhoneActions.boardQueueMove,
                                 fields: ["card_id": card.id, "before_id": before])
                        }
                    }
                }
                return (buttons, opened?.id == card.id ? opened?.side : nil,
                        { side in opened = side.map { OpenCard(id: card.id, side: $0) } })
            }
        }
    }

    // MARK: - Done: Ship, a merge's result, clearing

    /// Merge all's reach, the Mac's own rule over the shown cards.
    private func mergeable(_ cards: [BoardCard]) -> [BoardCard] {
        let ids = Set(ReviewMergeAll.ids(cards))
        return cards.filter { ids.contains($0.id) && showsReviewMerge($0) }
    }

    private func finishedEpics(project: String) -> [BoardEpic] {
        if !board.showEpics { return [] }
        return board.epics.filter { epic in
            let members = board.cards.filter { $0.epicId == epic.id }
            return !members.isEmpty
                && !members.contains { $0.column == "prep" || $0.column == "backlog" }
                && members.contains { inProject($0, project) }
        }
    }

    @ViewBuilder
    private func shipRow(project: String) -> some View {
        let group = ShipView.group(board, project: project)
        let live = ShipView.live(board, project: project)
        if (group.available && !(group.projects.isEmpty && group.releases.isEmpty))
            || !live.isEmpty {
            LookCard {
                LookRow(symbol: "paperplane.fill", title: ShipWords.title,
                        detail: ShipView.rowDetail(group, live: !live.isEmpty),
                        opens: { page = .ship })
            }
            .modifier(BoardListRow())
        }
    }

    @ViewBuilder
    private var mergeResult: some View {
        let ids = MergeRunRule.decode(mergeRun)
        if !ids.isEmpty {
            let byId = Dictionary(board.cards.map { ($0.id, $0) },
                                  uniquingKeysWith: { a, _ in a })
            let archiveReady = client.doneArchiveState == .ready
            let busy = Set(ids.filter { id in
                byId[id].map { MergeRunRule.underWay(client.boardReading($0).kind) } ?? false
            })
            // At work, or with a press on its way: no old refusal counts.
            let active = busy.union(ids.filter { client.mergeInPlay($0) })
            let notes = Dictionary(
                ids.filter { !active.contains($0) }
                    .compactMap { id in mergeNote(id).map { (id, $0) } },
                uniquingKeysWith: { a, _ in a })
            let outcomes = ids.map { id -> (String, MergeRunRule.Outcome) in
                let card = byId[id]
                let reading = card.map { client.boardReading($0) }
                return (id, MergeRunRule.outcome(MergeRunRule.Card(
                    present: card?.column == "done",
                    merged: card?.mergeState == "merged",
                    needsYou: reading.map { $0.waitsOnPerson && $0.kind != .ready } ?? false,
                    note: notes[id] ?? "",
                    idle: !active.contains(id)
                        && card.map { $0.column == "done" && showsReviewMerge($0) } == true,
                    archiveReady: archiveReady)))
            }
            LookCard(needsYou: outcomes.contains { $0.1 == .needsYou }) {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(MergeRunRule.headline(outcomes.map(\.1)))
                            .lookFont(.lead)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                        DecryptButton {
                            mergeRun = ""
                            mergeNotes = ""
                        } label: {
                            Image(systemName: "xmark")
                                .foregroundStyle(Look.muted)
                                .frame(width: Look.Size.target, height: Look.Size.target)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Close the merge result")
                    }
                    ForEach(outcomes.filter { $0.1 == .needsYou }.map(\.0), id: \.self) { id in
                        if let card = byId[id] {
                            stopped(card)
                        }
                    }
                }
            }
            .modifier(BoardListRow())
            // The queue forgets a refusal after ten minutes; the run does not.
            .onChange(of: notes, initial: true) { _, now in
                let kept = MergeRunRule.decodeNotes(mergeNotes)
                    .merging(now) { _, new in new }
                let text = MergeRunRule.encodeNotes(kept)
                if !now.isEmpty && text != mergeNotes { mergeNotes = text }
            }
            // Tried again from anywhere, the card's own screen included.
            .onChange(of: active, initial: true) { _, now in
                for id in now { forgetMergeNote(id) }
            }
        }
    }

    /// A new press is going out for this card: its old refusal goes.
    private func forgetMergeNote(_ id: String) {
        client.notePipeline("merge:\(id)", "")
        client.readQueueNote(for: id)
        let notes = MergeRunRule.decodeNotes(mergeNotes)
        if notes[id] != nil {
            mergeNotes = MergeRunRule.encodeNotes(MergeRunRule.without(notes, [id]))
        }
    }

    /// The Mac's refusal of a run's card: this session's, the queue's, or
    /// the one kept with the run. An empty one is none.
    private func mergeNote(_ id: String) -> String? {
        nonEmpty(client.pipelineNotices["merge:\(id)"])
            ?? nonEmpty(client.mergeRefusal(for: id)?.text)
            ?? nonEmpty(MergeRunRule.decodeNotes(mergeNotes)[id])
    }

    private func stopped(_ card: BoardCard) -> some View {
        let why = mergeNote(card.id)
            ?? client.boardReading(card).headline
        let reading = client.boardReading(card)
        let offersMerge = showsReviewMerge(card) && !client.mergeInPlay(card.id)
            && !MergeRunRule.underWay(reading.kind)
        // Under the title at the largest text, where beside it has no room.
        let layout = dynamicTypeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(spacing: 10))
        return layout {
            DecryptButton { sheets?.show(.card(card)) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(card.title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    Text(why)
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
                .multilineTextAlignment(.leading)
                .frame(maxWidth: .infinity, minHeight: Look.Size.target, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            if showsFix(card) {
                TileVerbButton(verb: LookVerb(
                    id: "merge-fix-\(card.id)", title: PhoneCardSwipe.fixShort,
                    role: .main) { press(.fix, card: card) })
            }
            if offersMerge {
                // Never filled: several rows must not show several of those.
                let word = CardVerbWords.title(.reviewMerge)
                let named = word + ", " + card.title
                TileVerbButton(verb: LookVerb(
                    id: "result-merge-\(card.id)", title: word, role: .plain,
                    spoken: named) { press(.reviewMerge, card: card) })
            }
        }
    }

    private func currentClear(_ scope: ClearDoneScope) -> ClearDoneScope {
        guard let root = scope.root else { return .every(board) }
        guard let one = board.doneScopes.first(where: { $0.root == root })
        else {
            return ClearDoneScope(count: 0, token: "", root: root,
                                  project: scope.project)
        }
        return ClearDoneScope(one, among: board.doneScopes)
    }

    private static let clearChanged = "Done changed while you were confirming. "
        + "Nothing was cleared; confirm again against the new set."

    private func askClear(root: String) {
        clearRefusal = ""
        guard let scope = ClearDoneScope.asked(root: root, board: board) else {
            clearRefusal = Self.clearChanged
            return
        }
        askedClear = scope
        ask = LookAsk(id: scope.armId, title: "Clear finished cards?",
                      detail: scope.warning, act: scope.word, keep: "Keep them") {
            confirmClear()
        }
    }

    private func confirmClear() {
        guard let expected = askedClear else { return }
        askedClear = nil
        if currentClear(expected) != expected {
            clearRefusal = Self.clearChanged
            return
        }
        clearRefusal = ""
        pendingClear = expected
        var fields = [
            "expected_count": String(expected.count),
            "expected_done_token": expected.token,
        ]
        if let root = expected.root { fields["root"] = root }
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.boardClearDone,
                                           fields: fields, scope: "clear-done")
            if result.ok {
                if currentClear(expected) != expected { pendingClear = nil }
                return
            }
            pendingClear = nil
            clearRefusal = (result.detail == PhoneActions.olderMac
                            || result.detail == "not found")
                ? PhoneActions.olderMac : result.detail
        }
    }

    private func noteClearSnapshot() {
        if let sent = pendingClear {
            if currentClear(sent) != sent { pendingClear = nil }
            return
        }
        if let expected = askedClear, ask?.id == expected.armId,
           currentClear(expected) != expected {
            ask = nil
            askedClear = nil
            clearRefusal = Self.clearChanged
        }
    }

    // MARK: - Empty, and no board

    @ViewBuilder
    private var unsentRow: some View {
        if !outbox.entries.isEmpty {
            LookCard {
                LookRow(symbol: "paperplane.fill",
                        title: BoardStageRule.unsentIdeas(outbox.entries.count),
                        detail: "Kept on this phone", opens: { page = .unsent },
                        tone: .warning)
            }
            .modifier(BoardListRow())
        }
    }

    /// The cards of this stage that have not reached the phone, said in
    /// words and never left to look like the end of the list.
    @ViewBuilder
    private func missingLine(_ stage: BoardStage, project: String) -> some View {
        let line = ShortRow.line(stage.title, board.missing(in: stage.column, project: project))
        if !line.isEmpty {
            let state = missingState(stage)
            let failed = state == .failed
            let older = stage != .done && board.leftOut.token.isEmpty
            LookCard {
                LookRow(symbol: failed ? "exclamationmark.triangle"
                            : state == .onMac ? "desktopcomputer" : "hourglass",
                        title: state == .onMac ? BoardStageRule.olderDone : line,
                        detail: state == .onMac ? "" : older ? "Update Dark Army on your Mac to see them"
                            : failed ? "Try again" : "Reading them from your Mac",
                        opens: failed && !older
                            ? { follow(stage == .done ? .retryDone : .retryMissing) } : nil,
                        tone: failed ? .warning : .plain)
            }
            .modifier(BoardListRow())
        }
    }

    private func missingState(_ stage: BoardStage) -> BoardStageRule.DoneState {
        if stage == .done {
            return client.doneArchiveState == .failed ? .failed
                : board.doneReadEnded ? .onMac : .loading
        }
        // An older Mac cannot hand them over at all.
        return board.leftOut.token.isEmpty || client.leftOutState == .failed
            ? .failed : .loading
    }

    private func empty(_ stage: BoardStage, project: String) -> some View {
        let elsewhere = !project.isEmpty && !board.shownCards(in: stage.column).isEmpty
        // A count above nothing with no card to draw is never "nothing": it
        // is still being read, or it did not load.
        let done: BoardStageRule.DoneState
        if board.doneShownCount == 0 || !board.shownCards(in: "done").isEmpty {
            done = .ready
        } else {
            done = client.doneArchiveState == .loading ? .loading : .failed
        }
        let here = board.missing(in: stage.column, project: project)
        let empty = BoardStageRule.empty(
            stage, elsewhere: elsewhere,
            done: stage != .done ? .ready : (here == .none ? done : missingState(.done)),
            missing: stage == .done || here == .none ? .ready : missingState(stage))
        let older = here != .none && stage != .done && board.leftOut.token.isEmpty
        let verb: LookVerb? = empty.action == .none || older ? nil
            : LookVerb(id: "board-empty", title: empty.button,
                       symbol: empty.action == .newIdea ? "plus" : nil, role: .main) {
                follow(empty.action)
            }
        return LookEmptyPage(symbol: empty.symbol, title: empty.title,
                             detail: older ? "Update Dark Army on your Mac to see them" : "",
                             verb: verb)
            .frame(maxWidth: .infinity)
            .padding(.top, 40)
            .modifier(BoardListRow())
    }

    private func follow(_ action: BoardStageRule.EmptyAction) {
        switch action {
        case .newIdea: PhoneRouter.shared.openComposer()
        case .open(let other): stage = other
        case .allProjects:
            noteProjectPress(.choose(""))
            choice.handle(.choose(""), on: .board)
        case .retryDone: client.retryDoneArchive()
        case .retryMissing: client.retryLeftOut()
        case .refresh: Task { await client.refreshNow() }
        case .none: break
        }
    }

    /// Stated, never inferred from an empty card list: a board that is not
    /// there and a board with nothing on it are different facts.
    @ViewBuilder
    private var unavailable: some View {
        let heard = client.lastHeard.map { $0.formatted(date: .omitted, time: .shortened) }
        LookEmptyPage(symbol: "wifi.slash", title: BoardStageRule.noBoardTitle,
                      detail: BoardStageRule.lastHeard(heard ?? ""),
                      verb: LookVerb(id: "board-retry", title: "Try again",
                                     symbol: "arrow.clockwise", role: .main) {
                          follow(.refresh)
                      })
            .frame(maxWidth: .infinity)
            .padding(.top, 60)
            .modifier(BoardListRow())
        unsentRow
    }

    // MARK: - Pushed pages

    @ViewBuilder
    private func pushed(_ page: BoardPage) -> some View {
        switch page {
        case .select(let stage):
            BoardSelectView(client: client, stage: stage, project: activeProject,
                            selection: ticked(stage))
        case .epic(let id):
            BoardEpicView(client: client, epic: id) { sheets?.show(.card($0)) }
        case .finishedEpics:
            BoardPageFrame(title: "Epics", screen: "epic") {
                ForEach(finishedEpics(project: activeProject)) { epic in
                    LookRow(symbol: "square.stack.3d.up",
                            title: epic.title.isEmpty ? "Epic" : epic.title,
                            detail: epic.project, opens: { self.page = .epic(epic.id) })
                }
            } bottom: {
                EmptyView()
            }
        case .ship:
            ShipView(client: client, activeProject: activeProject) { id in
                // A card outside the Done preview is left alone.
                if let card = board.cards.first(where: { $0.id == id }) {
                    sheets?.show(.card(card))
                }
            }
        case .unsent:
            UnsentSheet(client: client, outbox: outbox)
        }
    }
}

extension View {
    /// Reports whether a list is scrolled off its top and whether it stands
    /// at its end, on the systems that can say; elsewhere neither changes.
    @ViewBuilder
    fileprivate func onScrollSpot(_ down: @escaping (Bool) -> Void,
                                  atEnd: @escaping (Bool) -> Void) -> some View {
        if #available(iOS 18.0, *) {
            onScrollGeometryChange(for: Bool.self,
                                   of: { $0.contentOffset.y + $0.contentInsets.top > 44 },
                                   action: { _, now in down(now) })
                .onScrollGeometryChange(for: Bool.self,
                                        of: { $0.visibleRect.maxY >= $0.contentSize.height - 44 },
                                        action: { _, now in atEnd(now) })
        } else {
            self
        }
    }
}

/// The Board tab's project filter as pure rules. The resolution step is
/// Fleet's own `FleetProjects`; this adds only what is the board's.
enum BoardProjects {
    /// The rows whose cards a chip counts — every row but Done, as a Fleet
    /// chip counts live agents and not finished ones.
    static let openColumns = ["prep", "backlog", "in_progress"]

    /// Chip names: the Mac's open projects only (an enrolled folder with a live
    /// session), through `FleetProjects.names` (unique, non-empty, sorted).
    static func names(open: [String]) -> [String] {
        FleetProjects.names(open)
    }

    /// `""` is `ALL` and matches every card, an unnamed one included.
    static func matches(project: String, active: String) -> Bool {
        active.isEmpty || project == active
    }

    static func counts(_ projects: [String]) -> [String: Int] {
        projects.reduce(into: [:]) { $0[$1, default: 0] += 1 }
    }

    /// A row that has cards, none of them the chosen project's.
    static func rowLine(project: String) -> String {
        "no \(project) cards in this row"
    }

    /// Every row hidden by the filter.
    static func boardLine(project: String) -> String {
        "no \(project) cards on the board · ALL shows every project"
    }
}

/// Which rows are folded, as one pure rule — a **byte-equal copy** of the
/// panel's `panel/Sources/BobPanel/BoardRowFold.swift` from the `enum` line
/// down (`host/tests/test_board_rows.py` pins the two equal; edit both
/// copies together). Foundation only; the rows are the daemon's column ids
/// as plain strings.
enum BoardRowFold {
    /// The five rows, top to bottom: the column ids the daemon speaks, and
    /// `queue`, a view of the queued cards that is never sent as one.
    static let rows = ["prep", "backlog", "queue", "in_progress", "done"]

    /// Done starts folded; the three working rows start open.
    static func defaultFolded(_ id: String) -> Bool {
        id == "done"
    }

    /// Folded right now, given the rows a person has flipped away from the
    /// default. XOR: flipping a row that starts folded opens it.
    static func folded(_ id: String, flipped: Set<String>) -> Bool {
        defaultFolded(id) != flipped.contains(id)
    }

    /// What is drawn: a search overrides every fold, so a matching card is
    /// never hidden behind a heading.
    static func drawnFolded(_ id: String, flipped: Set<String>, searching: Bool) -> Bool {
        !searching && folded(id, flipped: flipped)
    }

    /// The set after a press on this row's heading — symmetric difference
    /// on `id`. An id that names no row is a no-op, so a stray value can
    /// never be written into the habit file.
    static func toggled(_ id: String, flipped: Set<String>) -> Set<String> {
        guard rows.contains(id) else { return flipped }
        var out = flipped
        if out.contains(id) {
            out.remove(id)
        } else {
            out.insert(id)
        }
        return out
    }

    /// A stored array back to the flipped set. Members of `rows` only —
    /// anything else is dropped, and nil (never saved) is the defaults.
    static func decode(_ raw: [String]?) -> Set<String> {
        Set((raw ?? []).filter { rows.contains($0) })
    }

    /// The flipped set as an array in `rows` order, so the stored value is
    /// stable across runs. Empty for the defaults.
    static func encode(_ flipped: Set<String>) -> [String] {
        rows.filter { flipped.contains($0) }
    }

    /// The comma-joined spelling the phone's `@AppStorage` string holds.
    static func decode(joined: String) -> Set<String> {
        decode(joined.split(separator: ",").map(String.init))
    }

    static func encode(joined flipped: Set<String>) -> String {
        encode(flipped).joined(separator: ",")
    }
}

/// How Prep and Backlog group their cards under epics — a **byte-equal copy**
/// of the panel's `panel/Sources/BobPanel/BoardEpics.swift` from the `enum`
/// line down (`host/tests/test_board_epics_pin.py` pins the two equal; edit
/// both copies together). Foundation only; plain strings and integers.
enum BoardEpics {
    /// The rows that draw epic headings; In progress and Done stay flat.
    static let groupedRows = ["prep", "backlog"]

    /// Folds kept on disk, a bound so a long-lived board cannot grow the file.
    static let foldCap = 200

    static func groups(_ row: String) -> Bool {
        groupedRows.contains(row)
    }

    /// A card's place in its epic: the daemon's string as a positive number,
    /// 0 for empty or garbage (unranked, drawn after the ranked ones).
    static func rank(_ raw: String) -> Int {
        guard let n = Int(raw.trimmingCharacters(in: .whitespaces)), n > 0 else { return 0 }
        return n
    }

    struct Member: Equatable {
        var id: String
        var epic: String
        var rank: Int
    }

    enum Section: Equatable {
        case epic(id: String, members: [String])
        case loose([String])
    }

    /// Cut one row's cards, in the order given, into sections: every epic
    /// first, in the order of its best-placed member, its members in the
    /// order given (the board's order: priority first, so a row reads by
    /// priority inside every epic; the epic's own rank orders its starts,
    /// not its drawing); then **one** loose section holding
    /// every card with no epic (or an epic the board does not know), in the
    /// order given. A row with no epic card at all is that one loose section
    /// and is drawn flat; with epics, the loose section gets its own
    /// collapsible heading (`looseKey`, `hasEpics`).
    static func sections(_ cards: [Member], known: Set<String>) -> [Section] {
        var out: [Section] = []
        var done = Set<String>()
        var loose: [String] = []
        for card in cards {
            if known.contains(card.epic) && !card.epic.isEmpty {
                if done.contains(card.epic) { continue }
                done.insert(card.epic)
                let ordered = cards.filter { $0.epic == card.epic }
                out.append(.epic(id: card.epic, members: ordered.map(\.id)))
            } else {
                loose.append(card.id)
            }
        }
        if !loose.isEmpty { out.append(.loose(loose)) }
        return out
    }

    /// Whether any section is an epic, i.e. whether the loose section needs
    /// its own heading rather than being the whole row.
    static func hasEpics(_ sections: [Section]) -> Bool {
        sections.contains { if case .epic = $0 { return true } else { return false } }
    }

    /// The fold key of a row's "No epic" section; never an epic id.
    static func looseKey(_ row: String) -> String {
        "none:" + row
    }

    /// Whether an epic's cards are hidden: folded, unless a search is on, in
    /// which case every matching card is shown inside its epic.
    static func drawnFolded(_ epic: String, folds: Set<String>, searching: Bool) -> Bool {
        !searching && folds.contains(epic)
    }

    static func toggled(_ folds: Set<String>, _ epic: String) -> Set<String> {
        var next = folds
        if next.contains(epic) { next.remove(epic) } else { next.insert(epic) }
        return next
    }

    /// Folds for epics the board still knows, so a deleted epic's fold does
    /// not linger on disk.
    static func pruned(_ folds: Set<String>, known: Set<String>) -> Set<String> {
        folds.filter { known.contains($0) || $0.hasPrefix("none:") }
    }

    /// The stored form: sorted, comma-joined, at most `foldCap` ids.
    static func encode(joined folds: Set<String>) -> String {
        folds.filter { !$0.isEmpty && !$0.contains(",") }
            .sorted().prefix(foldCap).joined(separator: ",")
    }

    static func decode(joined text: String) -> Set<String> {
        Set(text.split(separator: ",").map(String.init).filter { !$0.isEmpty }.prefix(foldCap))
    }

    /// The four stages an epic's bar is cut into, in board order.
    static let stageRows = ["prep", "backlog", "in_progress", "done"]

    /// How many of an epic's cards sit in each stage, in `stageRows` order,
    /// counted across the whole board; a card in any other row is left out.
    static func stageCounts(_ epic: String, cards: [(epic: String, row: String)]) -> [Int] {
        stageRows.map { row in cards.filter { $0.epic == epic && $0.row == row }.count }
    }

    /// The fact line under an epic's name: `3 of 7 done · 2 here`.
    static func tallyLine(stages: [Int], here: Int) -> String {
        let total = stages.reduce(0) { $0 + max(0, $1) }
        let done = stages.count == stageRows.count ? max(0, stages[3]) : 0
        return "\(done) of \(total) done · \(max(0, here)) here"
    }

    /// START's words on an epic, before and after the first press.
    static func startWord(planned: Int, armed: Bool) -> String {
        let n = max(0, planned)
        return armed ? "CONFIRM START \(n)" : "START \(n) PLANNED"
    }

    /// The heading over a row's cards that belong to no epic.
    static let looseTitle = "Not in an epic"
}
