import SwiftUI

extension LogEntry: CatchUpDiaryLine {}
extension DecisionItem: CatchUpRecord {}

/// Catch up's two reads. The page uses the client's own; a test or a picture
/// hands in its own.
struct CatchUpReads {
    /// Nil: the diary did not load.
    var diary: () async -> [LogEntry]?
    var page: (String) async -> CatchUpPage?
}

enum CatchUpPaging {
    /// Every page still missing, pinned to the list the page opened with.
    /// Nil when one of them does not arrive: nothing may be marked then.
    @MainActor
    static func loadRest(_ state: CatchUpState, base: String,
                         load: (String) async -> CatchUpPage?) async -> CatchUpState? {
        var held = state
        while let next = held.nextCursor, let upper = held.upperCursor {
            guard let page = await load("\(base)&page_cursor=\(next)&upper_cursor=\(upper)"),
                  page.available, page.upperCursor == upper, page.nextCursor != next
            else { return nil }
            held.append(page)
        }
        return held
    }
}

/// "I am caught up", held with Undo before it is written.
@MainActor
enum CatchUpPress {
    static let id = "caught-up"
    static let words = "Marking you as caught up"

    static func hold(presses: LookPresses, marks: CatchUpMarks, cursor: Int, at: Double,
                     written: @escaping @MainActor () -> Void) {
        presses.press(id: id, words: words) {
            marks.write(cursor: cursor, at: at)
            written()
        }
    }
}

extension PastQuestion {
    /// The one writer of "Change my answer": the draft the agent's chat
    /// field reads, only while it is empty. Nothing is sent.
    @MainActor
    static func write(into drafts: ChatDrafts, session: String, question: String) {
        let key = ChatDrafts.agentKey(session)
        if let text = fill(current: drafts.text(key), question: question) {
            drafts.setText(text, for: key)
        }
    }
}

/// Catch up: the diary and the decision history in one list. Pushed on Agents;
/// a group of notifications is the same rows in a sheet, with no bar.
@MainActor
struct CatchUpView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    var notificationItems: [DecisionItem]? = nil
    private let reads: CatchUpReads?
    private let marks: CatchUpMarks
    @ObservedObject private var presses = LookPresses.shared
    @State private var state = CatchUpState()
    @State private var page: CatchUpPage?
    @State private var log: [LogEntry] = []
    @State private var fetched: Fetched<String> = Fetched()
    @State private var filter: CatchUpFilter
    @State private var mark: CatchUpMark
    /// When this list was opened or pulled: what "I am caught up" covers.
    @State private var openedAt: Double = 0
    @State private var loading = false
    @State private var loadingRest = false
    @State private var offline = false
    @State private var diaryFailed = false
    @State private var historyFailed = false
    /// The window `state` was read for, and whether a fresh read is running.
    @State private var loadedWindow: CatchUpWindow?
    @State private var reading = false
    @State private var loadedGeneration = ""
    @State private var loadSequence = 0
    /// The row last pressed, marked when the person comes back.
    @State private var pressed: String?
    /// The seen-notification rows unfolded in place (the words fallback).
    @State private var expandedEntries: Set<String> = []

    init(client: PhoneClient, notificationItems: [DecisionItem]? = nil,
         reads: CatchUpReads? = nil, marks: CatchUpMarks? = nil,
         filter: CatchUpFilter = CatchUpFilter()) {
        self.client = client
        self.notificationItems = notificationItems
        self.reads = reads
        let marks = marks ?? CatchUpMarks(defaults: .standard,
                                          generation: PhoneRouter.shared.generation)
        self.marks = marks
        _filter = State(initialValue: filter)
        _mark = State(initialValue: marks.mark)
    }

    private var calendar: Calendar { .current }

    private var rows: [CatchUpRow] {
        if let notificationItems {
            return CatchUpTimeline.rows(log: [LogEntry](), decisions: notificationItems,
                                        mark: mark)
        }
        return CatchUpTimeline.rows(log: log, decisions: state.items, mark: mark)
    }

    private var projects: [CatchUpProject] { CatchUpTimeline.projects(rows) }
    private var chosenProject: CatchUpProject? {
        projects.first { $0.id == filter.projectKey }
    }
    private var shownRows: [CatchUpRow] {
        CatchUpTimeline.filtered(rows, filter: filter, project: chosenProject,
                                 now: Date(), calendar: calendar)
    }

    var body: some View {
        Group {
            if client.status == .unpaired
                || (!loadedGeneration.isEmpty && loadedGeneration != PhoneRouter.shared.generation) {
                Text("Pair with Dark Army to read decision history.")
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .padding(Look.Size.edge)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Look.canvas)
            } else if notificationItems != nil {
                ScrollView {
                    sectionList(rows).padding(Look.Size.edge)
                }
                .background(Look.canvas)
            } else {
                pageBody
            }
        }
        .decryptSurface("CatchUpView")
    }

    private var pageBody: some View {
        ScrollView {
            listContent
                .padding(.horizontal, Look.Size.edge)
                .padding(.bottom, Look.Size.gap)
        }
        .background(Look.canvas)
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await client.refreshNow()
            await load(reset: true)
        }
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: "Catch up",
                       detail: CatchUpTimeline.since(mark, now: Date(), calendar: calendar),
                       buttons: [filterButton])
        }, bottom: {
            LookActionBar(state: barState)
        })
        .task {
            loadedGeneration = PhoneRouter.shared.generation
            mark = marks.mark
            await load(reset: true)
        }
        .onChange(of: client.log) {
            if reads == nil { log = client.log }
        }
        .onChange(of: presses.current?.id) { mark = marks.mark }
    }

    private var listContent: some View {
        LazyVStack(alignment: .leading, spacing: Look.Size.gap) {
            if filter.isOn {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8) {
                    Text(CatchUpTimeline.filterLine(filter, project: chosenProject))
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    LookVerbButton(verb: LookVerb(id: "clear", title: "Clear", role: .plain,
                                                  action: clearFilter), size: .small)
                }
            }
            if offline || client.status != .live {
                seenOnThisPhone
            }
            FetchedPage(thing: "Catch up", state: fetched,
                        empty: LookEmptyPage(
                            symbol: "checkmark.circle", title: "Nothing new",
                            detail: "What your agents finish and ask shows up here."),
                        retry: retry) { missing in
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    if !missing.isEmpty {
                        fine(missing)
                        LookVerbButton(verb: tryAgain, size: .small)
                    }
                    if shownRows.isEmpty {
                        fine("Nothing matches this filter.")
                    }
                    sectionList(shownRows)
                    ForEach(notes, id: \.self) { fine($0) }
                }
            }
            if let next = state.nextCursor {
                Color.clear
                    .frame(height: 1)
                    .id(next)
                    .accessibilityHidden(true)
                    .onAppear { Task { await load(reset: false) } }
            }
        }
    }

    private var notes: [String] {
        CatchUpTimeline.notes(
            historyGap: page?.historyGap ?? false,
            storageGap: page?.coverage.storageGap ?? false,
            observationStart: page?.coverage.observationStart ?? 0,
            calendar: calendar)
    }

    private func fine(_ words: String) -> some View {
        Text(words)
            .lookFont(.fine)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: - the rows

    private func sectionList(_ rows: [CatchUpRow]) -> some View {
        let now = Date()
        return LazyVStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(CatchUpTimeline.sections(rows, now: now, calendar: calendar)) { section in
                VStack(alignment: .leading, spacing: 8) {
                    Text(section.title)
                        .lookFont(.strong)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    LookCard {
                        LazyVStack(alignment: .leading, spacing: 0) {
                            ForEach(section.rows) { row in
                                if row.id != section.rows.first?.id { MacDivider() }
                                line(row, now: now)
                            }
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func line(_ row: CatchUpRow, now: Date) -> some View {
        if let open = opening(row) {
            DecryptButton(action: {
                pressed = row.id
                open()
            }) {
                lineLabel(row, now: now, opens: true)
            }
            .buttonStyle(.plain)
        } else {
            lineLabel(row, now: now, opens: false)
        }
    }

    private func lineLabel(_ row: CatchUpRow, now: Date, opens: Bool) -> some View {
        AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: Look.Size.gap) {
            Image(systemName: row.kind.symbol)
                .accessibilityHidden(true)
                .lookFont(.body, .semibold)
                .foregroundStyle(row.unresolved ? Look.needsYou
                                 : row.isNew ? Look.accent : Look.muted)
                .frame(width: dynamicTypeSize.isAccessibilitySize ? nil : LookRow.iconSide)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.text)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(under(row, now: now))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if opens {
                Image(systemName: "chevron.right")
                    .accessibilityHidden(true)
                    .lookFont(.fine, .semibold)
                    .foregroundStyle(Look.subtle)
            }
        }
        .padding(.vertical, 10)
        .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
        .background(pressed == row.id ? Look.raised : Look.card)
        .contentShape(Rectangle())
        // On the label, so the DecryptButton around it keeps its press.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken(row, now: now))
    }

    private func under(_ row: CatchUpRow, now: Date) -> String {
        [row.who.isEmpty ? row.project : row.who,
         CatchUpTimeline.time(row.at, now: now, calendar: calendar)]
            .filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private func spoken(_ row: CatchUpRow, now: Date) -> String {
        [row.kind.spoken, row.text, row.who, row.project,
         CatchUpTimeline.time(row.at, now: now, calendar: calendar),
         row.isNew ? "new" : ""]
            .filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// The agent, then the card, then the record. Nil: a row that opens
    /// nothing.
    private func opening(_ row: CatchUpRow) -> (() -> Void)? {
        if let recordId = row.recordId {
            let item = (notificationItems ?? state.items).first { $0.id == recordId }
                ?? DecisionItem()
            return { sheets.show(.decision(item)) }
        }
        if !row.sessionId.isEmpty, let (agent, category) = PhoneInbox.uniqueAgent(
            session: row.sessionId, agents: client.snapshot.agents) {
            return { sheets.show(.agent(agent, category)) }
        }
        if !row.cardId.isEmpty, let card = client.boardCard(id: row.cardId) {
            return { sheets.show(.card(card)) }
        }
        return nil
    }

    // MARK: - the filter and the bar

    private var filterButton: LookBarButton {
        var menu = CatchUpWindow.allCases.map { window in
            LookVerb(id: window.rawValue, title: window.title,
                     symbol: filter.window == window ? "checkmark" : nil, role: .plain) {
                setWindow(window)
            }
        }
        menu.append(LookVerb(id: "all-projects", title: "All projects",
                             symbol: filter.projectKey.isEmpty ? "checkmark" : nil,
                             role: .plain) { filter.projectKey = "" })
        menu += projects.map { project in
            LookVerb(id: "project-" + project.id, title: project.title,
                     symbol: filter.projectKey == project.id ? "checkmark" : nil,
                     role: .plain) { filter.projectKey = project.id }
        }
        return LookBarButton(id: "filter", symbol: "line.3.horizontal.decrease",
                             label: "Filter", menu: menu)
    }

    private func setWindow(_ window: CatchUpWindow) {
        guard filter.window != window else { return }
        filter.window = window
        Task { await load(reset: true) }
    }

    private func clearFilter() {
        filter.projectKey = ""
        setWindow(.since)
    }

    private var tryAgain: LookVerb {
        LookVerb(id: "try-again", title: "Try again", symbol: "arrow.clockwise",
                 role: .plain, action: retry)
    }

    private var covered: Bool {
        CatchUpBar.covers(loaded: loadedWindow, reading: reading)
    }

    private var barState: LookBarState {
        if let held = presses.current, held.id == CatchUpPress.id {
            return .holding(words: held.words, since: held.since, undo: {
                PhoneAnalytics.shared.undoPressed("caught_up")
                presses.undo()
            })
        }
        let kind = CatchUpBar.state(
            loaded: page?.available == true,
            failed: offline,
            filtered: filter.isOn, newCount: CatchUpTimeline.newCount(rows),
            hasMore: state.nextCursor != nil, loadingRest: loadingRest,
            partial: diaryFailed || historyFailed, current: covered)
        switch kind {
        case .mark:
            return .verbs(main: LookVerb(id: CatchUpPress.id, title: "I am caught up",
                                         symbol: "checkmark", role: .main,
                                         action: { Task { await caughtUp() } }))
        case .loadingRest:
            return .waiting(words: "Loading the rest…")
        case .showEverything:
            return .verbs(main: LookVerb(id: "show-everything", title: "Show everything",
                                         role: .main, action: clearFilter))
        case .caughtUp:
            return .waiting(words: "You are caught up", symbol: "checkmark.circle")
        case .noAnswer:
            return .waiting(words: "Your Mac did not answer", symbol: "wifi.slash",
                            verb: tryAgain)
        case .notLoaded:
            return .waiting(words: "Not everything loaded", symbol: "exclamationmark.triangle",
                            verb: tryAgain)
        case .waiting:
            return .waiting(words: "Reading your history")
        }
    }

    /// Loads what is still missing, then holds the mark. A page that does not
    /// arrive marks nothing.
    private func caughtUp() async {
        guard !loadingRest, covered else { return }
        let sequence = loadSequence
        let at = openedAt
        var held = state
        var loadedRest = false
        if held.nextCursor != nil {
            loadingRest = true
            defer { loadingRest = false }
            let full = await CatchUpPaging.loadRest(held, base: baseQuery(), load: readPage)
            guard sequence == loadSequence else { return }
            guard let full else {
                historyFailed = true
                return
            }
            held = full
            state = full
            loadedRest = true
        }
        guard !filter.isOn,
              let cursor = held.checkpoint(project: "", timeFilter: "since") else { return }
        let items = CatchUpTimeline.newCount(rows)
        CatchUpPress.hold(presses: presses, marks: marks, cursor: cursor, at: at) {
            mark = marks.mark
            PhoneAnalytics.shared.caughtUp(items: items, loadedRest: loadedRest)
            // What arrived since the page opened is still new: read it, so the
            // button covers it too.
            if CatchUpTimeline.newCount(rows) > 0 { Task { await load(reset: true) } }
        }
    }

    // MARK: - the reads

    private func retry() {
        fetched.retrying()
        Task { await load(reset: true) }
    }

    private func baseQuery() -> String {
        var query = "limit=100&cursor=\(filter.window == .since ? marks.mark.cursor : 0)"
        if filter.window == .today {
            query += "&since=\(calendar.startOfDay(for: Date()).timeIntervalSince1970)"
        }
        if filter.window == .week {
            query += "&since=\(Date().timeIntervalSince1970 - 7 * 86400)"
        }
        return query
    }

    private func readPage(_ query: String) async -> CatchUpPage? {
        if let reads { return await reads.page(query) }
        return await client.fetchCatchUp(query: query)
    }

    private func readDiary() async -> (lines: [LogEntry], failed: Bool) {
        if let reads {
            let lines = await reads.diary()
            return CatchUpTimeline.diaryRead(answered: lines != nil, held: lines ?? log)
        }
        let answered = await client.fetchLog(force: true)
        return CatchUpTimeline.diaryRead(answered: answered, held: client.log)
    }

    private func load(reset: Bool) async {
        // More of a list that was read for another window is not more of this one.
        if !reset && (loading || loadingRest || loadedWindow != filter.window) { return }
        loadSequence += 1
        let sequence = loadSequence
        let window = filter.window
        loading = true
        if reset { reading = true }
        defer {
            if sequence == loadSequence {
                loading = false
                reading = false
            }
        }
        let started = Date().timeIntervalSince1970
        var next = reset ? CatchUpState() : state
        var query = baseQuery()
        if let cursor = next.nextCursor { query += "&page_cursor=\(cursor)" }
        if let upper = next.upperCursor { query += "&upper_cursor=\(upper)" }
        let diary = reset ? await readDiary() : nil
        let result = await readPage(query)
        guard !Task.isCancelled, sequence == loadSequence,
              loadedGeneration == PhoneRouter.shared.generation else { return }
        offline = result == nil
        let decisions = result?.available == true
        historyFailed = !decisions
        if let diary {
            diaryFailed = diary.failed
            log = diary.lines
        }
        if let result, reset || decisions {
            page = result
            next.append(result)
            if decisions {
                state = next
                if reset {
                    openedAt = started
                    loadedWindow = window
                }
            }
        }
        // More rows that did not arrive never write over the list that did.
        guard let diary else { return }
        let reason = result?.reason ?? ""
        let missing = CatchUpTimeline.missingLine(diary: !diary.failed, decisions: decisions,
                                                  reason: reason)
        let nothing = diary.failed && diary.lines.isEmpty && !decisions
        let empty = rows.isEmpty && !filter.isOn
        fetched.take(nothing ? nil : missing,
                     reason: reason.isEmpty ? client.lastError : reason,
                     isEmpty: { $0.isEmpty && empty })
    }

    // MARK: - out of reach

    /// The buzzes this phone saw, newest first, for a Mac out of reach: each
    /// row opens the card or agent it names from the held picture, or, when
    /// neither is in it any more, unfolds its own words in place. Read off
    /// the log this phone keeps; nothing here asks the Mac.
    @ViewBuilder private var seenOnThisPhone: some View {
        let seen = client.notificationLog.entries
        if !seen.isEmpty {
            ClockReader(clock: client.clock) {
                if let asOf = client.pictureAsOf ?? seen.first.map({ Date(timeIntervalSince1970: $0.seenAt) }) {
                    // The fleet's rule for the tail: "checking with the Mac"
                    // until the poller has actually given up on it.
                    HeldPictureBanner(asOf: asOf, reaching: client.status != .unreachable)
                }
            }
            Text("Notifications this phone saw")
                .lookFont(.strong)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(seen) { entry in
                        if entry.id != seen.first?.id { MacDivider() }
                        seenRow(entry)
                    }
                }
            }
        }
    }

    private func seenRow(_ entry: NotificationLogEntry) -> some View {
        DecryptButton(action: { openHeld(entry) }) {
            VStack(alignment: .leading, spacing: 4) {
                Text(entry.title.isEmpty ? "A notification" : entry.title)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                if !entry.subtitle.isEmpty {
                    Text(entry.subtitle)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                TimelineView(.periodic(from: .now, by: 60)) { context in
                    Text("\(FleetAge.text(startedAt: entry.seenAt, now: context.date.timeIntervalSince1970)) ago")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                }
                if expandedEntries.contains(entry.id) {
                    Text("arrived \(Date(timeIntervalSince1970: entry.seenAt).formatted())")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Text("The card or agent this was about is no longer in the picture this phone holds.")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, minHeight: Look.Size.row, alignment: .leading)
            .contentShape(Rectangle())
            // `.combine`, not `.ignore`: this sits on a DecryptButton's
            // label and the press must survive the replacement.
            .accessibilityElement(children: .combine)
            .accessibilityLabel(entry.spoken(now: Date().timeIntervalSince1970))
        }
        .buttonStyle(.plain)
    }

    /// The row's press: the held card or agent opens as its own sheet; the
    /// words fallback unfolds the row where it is.
    private func openHeld(_ entry: NotificationLogEntry) {
        switch HeldDestination.resolve(entry: entry, snapshot: client.snapshot) {
        case .card(let card)?: sheets.show(.card(card))
        case .agent(let agent, let category)?: sheets.show(.agent(agent, category))
        case .words(_)?, .none:
            if expandedEntries.contains(entry.id) { expandedEntries.remove(entry.id) }
            else { expandedEntries.insert(entry.id) }
        }
    }
}

/// What a decision's sheet draws.
@MainActor
enum DecisionRoute {
    case unpaired, gone, card(BoardCard), agent(Agent), record

    /// A card event and a question still open go to the live card or agent;
    /// an answered question is read as it was.
    static func of(_ item: DecisionItem, client: PhoneClient) -> DecisionRoute {
        if client.status == .unpaired { return .unpaired }
        if item.id.isEmpty { return .gone }
        if item.kind.hasPrefix("card_") || CatchUpTimeline.stillWaiting(item),
           !item.cardId.isEmpty, let card = client.boardCard(id: item.cardId) {
            return .card(card)
        }
        if let agent = item.liveAgent(in: client.snapshot) { return .agent(agent) }
        return .record
    }
}

/// A past question. Re-evaluated for every fresh snapshot: an old destination
/// never inherits a replacement question's controls, even if it changes while
/// this view is up.
struct DecisionDetailView: View {
    @Environment(\.phoneSheetEntry) private var sheetEntry
    @Environment(\.phoneSheetChrome) private var chrome
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @EnvironmentObject private var sheets: PhoneSheetRouter
    let item: DecisionItem
    @ObservedObject var client: PhoneClient

    private var currentAgent: Agent? {
        let a = client.snapshot.agents
        return (a.waiting + a.running + a.sleeping).first { $0.sessionId == item.sessionId }
    }

    private var usedIn: BoardCard? {
        client.boardCard(id: item.cardId) ?? client.boardCard(forSession: item.sessionId)
    }

    var body: some View {
        switch DecisionRoute.of(item, client: client) {
        case .unpaired:
            Text("Pair with Dark Army to read this decision.")
                .decryptSurface("unpaired decision")
        case .card(let card):
            PhoneCardDetailView(seed: card, client: client,
                                retained: sheetEntry?.cardDraft(for: card.id))
        case .agent(let agent):
            AgentDetailView(seed: agent, category: .waiting, client: client,
                            targetRequestId: item.kind == "permission" ? item.sourceId : nil)
                .id(item.id)
        case .gone:
            framed {
                LookEmptyPage(symbol: "questionmark.folder",
                              title: "This record is no longer on your Mac",
                              detail: "Catch up shows what the Mac still keeps.")
                    .frame(minHeight: 280)
            }
        case .record:
            framed { record }
        }
    }

    private func framed<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        ScrollView {
            content()
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: {
            if let chrome {
                LookTopBar(lead: chrome.back.map { back in .back { back() } }
                           ?? .close(chrome.close))
            }
        }, bottom: { EmptyView() })
    }

    private var question: String {
        item.questionText.isEmpty ? item.title : item.questionText
    }

    private var options: [[String]] {
        item.questions.map(\.options)
    }

    private var answer: String? {
        PastQuestion.answer(kind: item.kind, status: item.status, outcome: item.outcome,
                            options: options)
    }

    private var record: some View {
        let now = Date()
        let wasAsked = PastQuestion.wasAsked(kind: item.kind)
        return VStack(alignment: .leading, spacing: Look.Size.gap) {
            Text(wasAsked
                 ? PastQuestion.asked(who: currentAgent?.nickname ?? "", at: item.openedAt,
                                      now: now, calendar: .current)
                 : PastQuestion.happened(kind: item.kind, status: item.status,
                                         outcome: item.outcome, at: item.updatedAt,
                                         now: now, calendar: .current))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            Text(question)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            if wasAsked {
                if let answer { bubble(answer, now: now) }
                Text([PastQuestion.statusWords(kind: item.kind, status: item.status,
                                               outcome: item.outcome),
                      PastQuestion.sourceWords(item.provenance)]
                    .filter { !$0.isEmpty }.joined(separator: ". "))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let card = usedIn {
                LookCard {
                    LookRow(symbol: "rectangle.stack", title: "Used in: \(card.title)",
                            detail: [card.project, Self.stage(card)]
                                .filter { !$0.isEmpty }.joined(separator: " · "),
                            opens: { sheets.show(.card(card)) })
                }
            } else if !item.cardId.isEmpty {
                Text("This card is no longer on the board.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            change
            choices
            if item.truncated {
                Text("Some text was shortened to the storage limit.")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func bubble(_ words: String, now: Date) -> some View {
        HStack {
            Spacer(minLength: 40)
            VStack(alignment: .trailing, spacing: 4) {
                Text(words)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text(CatchUpTimeline.time(item.updatedAt, now: now, calendar: .current))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
            .padding(Look.Size.gap)
            .background(RoundedRectangle(cornerRadius: Look.Radius.card, style: .continuous)
                .fill(Look.accentSoft))
            .accessibilityElement(children: .combine)
        }
    }

    static func stage(_ card: BoardCard) -> String {
        if card.mergeState == "merged" { return "merged" }
        switch card.column {
        case "prep": return "Prep"
        case "backlog": return "Backlog"
        case "in_progress": return "In progress"
        case "done": return "Done"
        default: return ""
        }
    }

    @ViewBuilder private var change: some View {
        let kind = item.kind
        if (kind == "question" || kind == "response_request") && item.status != "open" {
            let agent = currentAgent
            if PastQuestion.canChange(kind: kind, status: item.status, present: agent != nil,
                                      writable: agent.map { $0.channel || $0.canType } ?? false) {
                LookVerbButton(verb: LookVerb(id: "change-answer", title: "Change my answer",
                                              symbol: "bubble.left", role: .plain,
                                              action: changeAnswer), wide: true)
            } else {
                Text(PastQuestion.cannotChange(present: agent != nil))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// The agent's chat, with the question named in an empty field.
    private func changeAnswer() {
        guard let (agent, category) = PhoneInbox.uniqueAgent(
            session: item.sessionId, agents: client.snapshot.agents) else { return }
        // The kept draft is read first: written words are left alone.
        client.openChatDrafts()
        PastQuestion.write(into: client.chatDrafts, session: agent.sessionId, question: question)
        sheets.terminalRequest = agent.sessionId
        sheets.show(.agent(agent, category))
    }

    @ViewBuilder private var choices: some View {
        let others = PastQuestion.others(options, answer: answer)
        if !others.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                Text(answer == nil ? "The choices" : "Other choices")
                    .lookFont(.strong)
                    .foregroundStyle(Look.muted)
                    .accessibilityAddTraits(.isHeader)
                ForEach(Array(others.enumerated()), id: \.offset) { _, option in
                    Text(option)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}

/// A tapped notification. Held first: `model.open()` composes the card or
/// agent the buzz names from the picture this phone already holds (or the
/// buzz's own words) before anything is asked of the Mac, and draws it under
/// the amber "as of" line; the live page replaces it the moment the Mac
/// answers. The held view consumes no receipt and retains nothing on the
/// sheet entry — both stay on the live page's branch, so `resolve()` keeps
/// running until the real page lands or Close is pressed.
struct NotificationDestinationView: View {
    @Environment(\.phoneSheetEntry) private var sheetEntry
    let route: PendingReceipt
    @ObservedObject var client: PhoneClient
    @ObservedObject private var router = PhoneRouter.shared
    var onAvailability: (Bool) -> Void = { _ in }
    @StateObject private var model: NotificationDestinationModel
    @ObservedObject private var press = AskPress.shared
    @ObservedObject private var verdicts = VerdictHold.shared
    /// The first try has come back, landed or not.
    @State private var tried = false

    /// `model` is the pictures' seam: one held mid-try.
    init(route: PendingReceipt, client: PhoneClient, onAvailability: @escaping (Bool) -> Void = { _ in },
         model: NotificationDestinationModel? = nil) {
        self.route = route
        self.client = client
        self.onAvailability = onAvailability
        _model = StateObject(wrappedValue: model ?? NotificationDestinationModel(
            route: route, log: client.notificationLog,
            snapshot: { client.snapshot },
            isLive: { client.status == .live },
            accepts: { PhoneRouter.shared.accepts(route) },
            refresh: { await client.refreshNow() },
            fetch: { await client.fetchCatchUp(query: $0) }))
    }

    private var page: CatchUpPage? { model.page }
    private var loading: Bool { model.loading }
    private var offline: Bool { model.offline }

    /// An answer pressed on the held card, still inside its Undo: a page
    /// that lands meanwhile waits for it.
    private var holding: PhoneInboxItem? {
        guard let held = model.held, let ask = heldAsk(held),
              case .held = press.state(ask, client: client) else { return nil }
        return ask
    }

    var body: some View {
            Group {
                if let ask = holding {
                    opening(ask)
                } else if let page, page.available {
                    Group {
                        if page.items.count == 1, let item = page.items.first {
                            DecisionDetailView(item: item, client: client)
                        } else { CatchUpView(client: client, notificationItems: page.items) }
                    }.onAppear { router.consume(route) }
                } else if page == nil, let held = model.held {
                    // Only while no page has landed: a page the Mac answered
                    // with but marked unavailable (expired, an older Mac, no
                    // history) falls through to its reason below — the Mac
                    // has spoken, and a held view under "out of reach" would
                    // contradict it.
                    VStack(spacing: 0) {
                        // A held ask says its own state; the banner is for
                        // every other held view.
                        if let ask = heldAsk(held) {
                            opening(ask)
                        } else {
                        ClockReader(clock: client.clock) {
                            HeldPictureBanner(
                                asOf: client.pictureAsOf ?? Date(timeIntervalSince1970: model.entry?.seenAt ?? 0),
                                reaching: loading)
                        }
                        HeldDestinationView(held: held, client: client)
                        if offline {
                            // A live Mac that answered nothing this once
                            // leaves something to press; with the radios
                            // off the press is harmless.
                            DecryptButton("Retry") { Task { await resolve() } }.disabled(loading)
                                .font(Theme.mono(12))
                                .padding()
                        }
                        }
                    }
                } else {
                    VStack(spacing: 16) {
                        if loading {
                            AgentChatterView(.line, wait: .opening, seed: route.receiptId,
                                             spoken: "Opening notification")
                                .id(route.receiptId)
                        }
                        if let page { Text(page.reason.isEmpty ? "This notification is unavailable." : page.reason) }
                        if offline && model.held == nil { Text("Offline. This notification will open after Dark Army reconnects.") }
                        if page == nil { DecryptButton("Retry") { Task { await resolve() } }.disabled(loading) }
                    }.padding().font(Theme.mono(12))
                    .decryptSurface("notification")
                }
            }
            .background(Theme.bg)
        .task {
            model.open()
            if let held = sheetEntry?.resolvedNotification(
                for: route, unlocked: router.unlocked,
                generation: router.generation, requestGeneration: router.requestGeneration) {
                model.page = held
            } else {
                await resolve()
            }
            tried = true
        }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if page == nil && !loading { Task { await resolve() } }
        }
        // The Mac coming back is a reason of its own, even before a fresh
        // picture changes `generatedAt`.
        .onChange(of: client.status == .live) { _, live in
            if live && page == nil && !loading { Task { await resolve() } }
        }
        .interactiveDismissDisabled(page == nil || page?.available == false)
        .onChange(of: page?.available, initial: true) { _, available in
            onAvailability(available == true)
        }
    }
    /// The ask the held picture still has for this notification, if any.
    private func heldAsk(_ held: HeldDestination) -> PhoneInboxItem? {
        guard case .agent(let agent, _) = held else { return nil }
        return client.decisionItems.first {
            // A notification about an agent keeps opening the agent.
            $0.sessionId == agent.sessionId && $0.wire != .decision
                && AskRules.answersHere(AskPress.shape($0, snapshot: client.snapshot))
        }
    }

    /// Who asked, while the first try runs, then the same card as everywhere.
    /// Its buttons work once that try is over: a press then waits in the
    /// queue with the same checks.
    private func opening(_ item: PhoneInboxItem) -> some View {
        let answerable = offline || (tried && !loading)
        let trying = loading || (!tried && !offline)
        return ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if offline && !loading {
                    LookCard {
                        VStack(alignment: .leading, spacing: Look.Size.gap) {
                            Text("This notification did not load")
                                .lookFont(.lead)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                                .accessibilityAddTraits(.isHeader)
                            Text(client.lastError.isEmpty
                                 ? "Your Mac did not answer." : client.lastError)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                            LookVerbButton(verb: LookVerb(
                                id: "try-again", title: "Try again",
                                symbol: "arrow.clockwise", role: .plain,
                                action: { Task { await resolve() } }), wide: true)
                        }
                    }
                }
                AskCard(item: item, client: client, press: press, answerable: answerable,
                        placeOverride: trying ? "Getting the latest…" : nil)
            }
            .padding(Look.Size.edge)
            .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .background(Look.canvas)
    }

    private func resolve() async {
        guard router.accepts(route) else { return }
        guard let result = await model.resolve() else { return }
        guard !Task.isCancelled, router.accepts(route) else { return }
        sheetEntry?.rememberNotification(result, route: route,
                                         authorized: router.accepts(route),
                                         requestGeneration: router.requestGeneration)
    }
}
