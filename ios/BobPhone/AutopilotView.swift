import SwiftUI

/// The Menu's **Goals**: the running and waiting ones first, then the paused,
/// then the finished; a pressed goal pushes its page (`GoalPageBody`). Every
/// word is the Mac's (`autopilot_view.py`, `AutopilotModels.swift`). Read
/// when the screen appears and re-read while it shows — never on the poll or
/// the background refresh. *Go on* is the card's Start, held with Undo.
struct AutopilotView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject private var presses = LookPresses.shared
    @Environment(\.dismiss) private var dismiss
    @State private var fetch: Fetched<AutopilotList>
    /// The pages behind the first five unfinished goals: days and budget, kept
    /// for the tap.
    @State private var pages: [String: AutopilotPage]
    @State private var opened: String?
    @State private var refused = ""
    /// Each kept page's goal as it stood when the page was read.
    @State private var stamps: [String: String] = [:]
    private let handed: Bool

    static let pagesRead = 5

    init(client: PhoneClient, list: AutopilotList? = nil,
         pages: [String: AutopilotPage] = [:]) {
        self.client = client
        handed = list != nil
        _fetch = State(initialValue: list.map {
            Fetched(state: $0.goals.isEmpty ? .empty : .shown($0, old: nil))
        } ?? Fetched())
        _pages = State(initialValue: pages)
    }

    /// Running and waiting first, then paused, then finished.
    static func ordered(_ goals: [AutopilotGoalRow]) -> [AutopilotGoalRow] {
        let rank = { (state: String) -> Int in
            switch state {
            case "running", "waiting": return 0
            case "paused", "lapsed": return 1
            case "finished": return 3
            default: return 2
            }
        }
        return goals.enumerated().sorted {
            rank($0.element.state) != rank($1.element.state)
                ? rank($0.element.state) < rank($1.element.state) : $0.offset < $1.offset
        }.map(\.element)
    }

    private static func isEmpty(_ list: AutopilotList) -> Bool { list.goals.isEmpty }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if !refused.isEmpty {
                    Text(refused)
                        .lookFont(.body)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
                FetchedPage(
                    thing: "The goals", state: fetch,
                    empty: LookEmptyPage(
                        symbol: "flag", title: "No goals yet",
                        detail: "Write one with your Mac's assistant, then press Start "
                            + "on its card."),
                    retry: { fetch.retrying(); Task { await load() } }) { list in
                        ForEach(Self.ordered(list.goals)) { goal in row(goal) }
                    }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Goals") },
                  bottom: { undoBar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("AutopilotView")
        .navigationDestination(item: $opened) { id in
            AutopilotGoalView(client: client, goalId: id,
                              row: fetch.value?.goals.first { $0.id == id },
                              page: pages[id], handed: handed)
        }
        // The Mac's words for a *Go on* it did not take; the goal's own page
        // reads its own while it is open.
        .onChange(of: refusedGoal) { _, id in
            guard let id, let queued = client.queueNote(for: id) else { return }
            refused = queued.text
            client.readQueueNote(for: id)
        }
        .task { await load() }
        .rereadWhileShowing { await load() }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load(pulled: true)
        }
    }

    private var refusedGoal: String? {
        guard opened == nil else { return nil }
        return fetch.value?.goals.first { client.queueNote(for: $0.id) != nil }?.id
    }

    private func card(_ id: String) -> BoardCard? {
        client.snapshot.board.cards.first { $0.id == id }
    }

    private func row(_ goal: AutopilotGoalRow) -> some View {
        let header = pages[goal.id]?.detail.header
        let paused = goal.state == "paused"
        let words = goal.total > 0 ? "\(goal.done) of \(goal.total) steps done"
            : "No steps filed yet"
        let line = [goal.project, header?.daysWords ?? ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
        let face = card(goal.id).flatMap { client.fleetRow(session: $0.sessionId)?.0 }
        return LookCard(needsYou: goal.state == "waiting") {
            VStack(alignment: .leading, spacing: 8) {
                DecryptButton { opened = goal.id } label: {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack(spacing: Look.Size.gap) {
                            if let face {
                                LookFace(slug: Cast.character(for: face), state: .working,
                                         size: 36)
                            }
                            VStack(alignment: .leading, spacing: 2) {
                                Text(goal.displayTitle)
                                    .lookFont(.strong)
                                    .foregroundStyle(Look.text)
                                    .fixedSize(horizontal: false, vertical: true)
                                if !line.isEmpty {
                                    Text(line)
                                        .lookFont(.detail)
                                        .foregroundStyle(Look.muted)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        LookProgressBar(
                            value: AutopilotProgress.fraction(done: goal.done,
                                                              total: goal.total),
                            spoken: words, fill: paused ? Look.warning : Look.accent)
                        if paused { LookTag(words: "Paused", tone: .warning) }
                        ForEach([words, header?.budgetWords ?? ""].filter { !$0.isEmpty },
                                id: \.self) { fact in
                            Text(fact)
                                .lookFont(.detail)
                                .foregroundStyle(Look.muted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .multilineTextAlignment(.leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityHint("Opens the goal")
                if goal.state == "lapsed" {
                    Text("Renew it on your Mac")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                } else if paused, card(goal.id) != nil {
                    DecryptButton("Go on") { goOn(goal.id) }
                        .buttonStyle(.look(.main, .small))
                }
            }
        }
    }

    private func goOn(_ id: String) {
        guard let card = card(id) else { return }
        let client = client, why = $refused
        refused = ""
        Task {
            let held = await CardPress.hold(.start, card: id, title: card.title,
                                            client: client) {
                let result = client.enqueueHeld(action: PhoneActions.boardDispatch,
                                                fields: ["card_id": id], scope: id)
                if !result.ok { why.wrappedValue = result.detail }
            }
            if !held { refused = ReceiptLedger.faceNeededLine }
        }
    }

    @ViewBuilder
    private var undoBar: some View {
        if let goal = fetch.value?.goals.first(where: { CardPress.held(card: $0.id) != nil }),
           let press = CardPress.held(card: goal.id) {
            let id = goal.id
            LookActionBar(state: .holding(words: press.words, since: press.since) {
                PhoneAnalytics.shared.undoPressed(CardPress.verb(of: press)?.rawValue ?? "other")
                CardPress.undo(card: id)
            })
        }
    }

    private func load(pulled: Bool = false) async {
        guard !handed else { return }
        let fetched = await client.autopilotList()
        guard !Task.isCancelled else { return }
        let good = fetched?.available == true
        // An answer without the goals is not silence from the Mac.
        fetch.take(good ? fetched : nil,
                   reason: good || fetched == nil ? "" : "Your Mac could not read the goals.",
                   isEmpty: Self.isEmpty)
        guard let list = fetch.value else { return }
        let unfinished = Self.ordered(list.goals).filter { $0.state != "finished" }
        for goal in unfinished.prefix(Self.pagesRead) {
            // Read again on a pull, or once the goal's state or steps moved.
            let stamp = "\(goal.state):\(goal.done)"
            guard pulled || pages[goal.id] == nil || stamps[goal.id] != stamp else { continue }
            let page = await client.autopilotPage(goal: goal.id)
            guard !Task.isCancelled else { return }
            if page?.available == true {
                pages[goal.id] = page
                stamps[goal.id] = stamp
            }
        }
    }
}

/// One goal's page: `GoalPageBody`, and the bar that pauses it, lets it go on
/// or opens the card to write to it.
struct AutopilotGoalView: View {
    @ObservedObject var client: PhoneClient
    let goalId: String
    let row: AutopilotGoalRow?

    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject private var presses = LookPresses.shared
    @Environment(\.dismiss) private var dismiss
    @State private var page: AutopilotPage?
    @State private var refused = ""
    @State private var pulls = 0
    private let handed: Bool

    static let pauseSentence = "What is being built is finished; nothing new starts."

    init(client: PhoneClient, goalId: String, row: AutopilotGoalRow?,
         page: AutopilotPage? = nil, handed: Bool = false) {
        self.client = client
        self.goalId = goalId
        self.row = row
        self.handed = handed && page != nil
        _page = State(initialValue: page)
    }

    private var card: BoardCard? {
        client.snapshot.board.cards.first { $0.id == goalId }
    }

    private var title: String {
        let header = page?.detail.header.title ?? ""
        return header.isEmpty ? (row?.displayTitle ?? card?.title ?? "Goal") : header
    }

    private var state: String {
        let header = page?.detail.header.state ?? ""
        return header.isEmpty ? (row?.state ?? "") : header
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                GoalPageBody(client: client, goalId: goalId, page: handed ? page : nil,
                             kept: page, pulls: pulls, open: open, onPage: { page = $0 })
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Goal") },
                  bottom: { bar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("AutopilotGoalView")
        .refreshable {
            PhoneAnalytics.shared.pulled()
            pulls += 1
        }
        // A pause or a *Go on* moved the card: the page is read again.
        .onChange(of: card?.column) { _, _ in pulls += 1 }
        .onChange(of: client.queueNote(for: goalId), initial: true) { _, queued in
            guard let queued else { return }
            refused = queued.text
            client.readQueueNote(for: goalId)
        }
    }

    private func open(_ cardId: String) -> Bool {
        guard let step = client.snapshot.board.cards.first(where: { $0.id == cardId }) else {
            return false
        }
        sheets.show(.card(step))
        return true
    }

    private var canMessage: Bool {
        guard let card, client.snapshot.board.cardMessageWritable,
              card.linkState == "live", !card.sessionId.isEmpty,
              let (agent, _) = client.fleetRow(session: card.sessionId) else { return false }
        return agent.canMessage
    }

    // MARK: the bar

    @ViewBuilder
    private var bar: some View {
        if let press = CardPress.held(card: goalId) {
            let pausing = CardPress.verb(of: press) == .pause
            LookBarShell {
                VStack(spacing: 6) {
                    LookUndoBar(words: CardPress.verb(of: press).map(CardVerbWords.held)
                                    ?? press.words,
                                since: press.since) {
                        PhoneAnalytics.shared.undoPressed(
                            CardPress.verb(of: press)?.rawValue ?? "other")
                        CardPress.undo(card: goalId)
                    }
                    if pausing {
                        Text(Self.pauseSentence)
                            .lookFont(.fine)
                            .foregroundStyle(Look.muted)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        } else if let barState {
            LookActionBar(state: barState)
        }
    }

    private var barState: LookBarState? {
        if state == "finished" { return .waiting(words: "Finished") }
        if state == "lapsed" { return .waiting(words: "Renew it on your Mac") }
        if !refused.isEmpty {
            return .refused(words: "Not done", detail: refused,
                            verb: LookVerb(id: "close", title: "Close", role: .plain) {
                                refused = ""
                            })
        }
        guard let card else { return nil }
        if let mark = client.queueMark(for: goalId) {
            return .waiting(words: Receipt.spoken(mark: mark))
        }
        if card.column == "in_progress" {
            let pause = LookVerb(id: "pause", title: CardVerbWords.title(.pause),
                                 symbol: CardVerbWords.symbol(.pause),
                                 role: .plain) { press(.pause, card: card) }
            guard canMessage else { return .verbs(main: pause) }
            // As drawn: Pause, then Message filled.
            return .verbs(main: LookVerb(id: "message", title: "Message",
                                         symbol: "text.bubble", role: .main) {
                sheets.show(.card(card))
            }, second: pause)
        }
        if state == "paused" {
            return .verbs(main: LookVerb(id: "go", title: "Go on",
                                         symbol: CardVerbWords.symbol(.start),
                                         role: .main) { press(.start, card: card) })
        }
        return nil
    }

    /// Pause is the board's move back to Backlog; Go on is Start. Both are
    /// held with Undo and every guard on the Mac runs again.
    private func press(_ verb: CardVerb, card: BoardCard) {
        let client = client, id = card.id, why = $refused
        refused = ""
        let action = verb == .pause ? PhoneActions.boardReset : PhoneActions.boardDispatch
        var fields = ["card_id": id]
        if verb == .pause { fields["column_name"] = "backlog" }
        Task {
            let held = await CardPress.hold(verb, card: id, title: card.title, client: client) {
                let result = client.enqueueHeld(action: action, fields: fields, scope: id)
                if !result.ok { why.wrappedValue = result.detail }
            }
            if !held { refused = ReceiptLedger.faceNeededLine }
        }
    }
}
