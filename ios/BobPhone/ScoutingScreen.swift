import SwiftUI

/// The Menu's **Ideas to borrow**: the articles the Mac has read, newest
/// first, and a field to paste another link. One article's ideas are ticked
/// and planned in one bar, and the answer appears in that same bar. Ideas are
/// the daemon's words drawn verbatim (`ScoutingModels.swift`); the ticking
/// rule is `ScoutingRules`, byte-equal with the Mac's. Read when a page
/// appears, on a pull and after the page's own presses — never on the poll or
/// the background refresh.
@MainActor
final class BorrowModel: ObservableObject {
    @Published var fetch = Fetched<ScoutingList>()
    /// What the bar says about the last plan press.
    @Published var sending = false
    @Published var planned = 0
    @Published var refusal = ""
    @Published var refusalTitle = BorrowModel.notPlanned
    /// The cards the last confirmed press made.
    @Published var plannedCards: [String] = []
    let handed: Bool

    static let scope = "scouting:plan"
    static let notPlanned = "Not planned"
    static let notDeleted = "Not deleted"
    static let notConfirmed = "Not confirmed yet"
    /// The reads after a press before the Mac's answer is taken as it is.
    static let confirmReads = 6

    init(list: ScoutingList? = nil) {
        handed = list != nil
        if let list {
            fetch = Fetched(state: list.sources.isEmpty && list.pending.isEmpty
                            ? .empty : .shown(list, old: nil))
        }
    }

    var list: ScoutingList { fetch.value ?? ScoutingList() }

    /// Whether the Mac answered with its list.
    @discardableResult
    func load(_ client: PhoneClient) async -> Bool {
        guard !handed else { return true }
        let fetched = await client.scoutingList()
        guard !Task.isCancelled else { return false }
        let good = fetched?.available == true
        fetch.take(good ? fetched : nil, reason: good ? "" : (fetched?.detail ?? ""),
                   isEmpty: { $0.sources.isEmpty && $0.pending.isEmpty })
        return good
    }

    /// After a sent press: read until the chosen ideas have left the list. What
    /// the reload does not confirm is said in the Mac's own words.
    func confirm(_ keys: [String], client: PhoneClient) async {
        sending = true
        refusal = ""
        refusalTitle = Self.notPlanned
        planned = 0
        var seen = 0
        for read in 0..<Self.confirmReads {
            if read > 0 { try? await Task.sleep(nanoseconds: 2_000_000_000) }
            if let note = client.queueNote(for: Self.scope) {
                client.readQueueNote(for: Self.scope)
                sending = false
                refusal = note.text
                return
            }
            // A read that failed says nothing about the ideas.
            guard await load(client) else { continue }
            let ideas = list.sources.flatMap(\.ideas)
            let states = Dictionary(ideas.map { ($0.key, $0.state) },
                                    uniquingKeysWith: { first, _ in first })
            seen = BorrowRules.confirmed(keys: keys, states: states)
            plannedCards = ideas.filter { keys.contains($0.key) && $0.state == "planned" }
                .map(\.cardId)
            if seen == keys.count { break }
        }
        sending = false
        planned = seen
        if seen == 0 {
            refusalTitle = Self.notConfirmed
            refusal = "Your Mac has not said the ideas are planned yet."
        }
    }
}

struct ScoutingScreen: View {
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @StateObject private var model: BorrowModel
    @State private var link = ""
    @State private var words = ""
    @State private var opened: String?

    init(client: PhoneClient, list: ScoutingList? = nil) {
        self.client = client
        _model = StateObject(wrappedValue: BorrowModel(list: list))
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The ideas", state: model.fetch,
                    empty: LookEmptyPage(symbol: "lightbulb", title: "No articles yet",
                                         detail: "Paste a link below to read its ideas."),
                    retry: { model.fetch.retrying(); Task { await model.load(client) } }) { list in
                        articles(list)
                    }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Ideas to borrow") },
                  bottom: { addBar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("ScoutingScreen")
        .navigationDestination(item: $opened) { id in
            BorrowArticleView(client: client, model: model, sourceId: id)
        }
        .task { await model.load(client) }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await model.load(client)
        }
    }

    @ViewBuilder
    private func articles(_ list: ScoutingList) -> some View {
        if !list.pending.isEmpty {
            LookCard {
                VStack(spacing: 0) {
                    ForEach(list.pending) { row in
                        LookRow(symbol: "hourglass",
                                title: row.title.isEmpty ? "An article" : row.title,
                                detail: row.line, opens: { open(row.cardId) }, tone: .warning)
                    }
                }
            }
        }
        if !list.sources.isEmpty {
            LookCard {
                VStack(spacing: 0) {
                    ForEach(list.sources) { source in
                        LookRow(symbol: "doc.richtext",
                                title: source.title.isEmpty ? source.host : source.title,
                                detail: BorrowRules.articleLine(open: source.open,
                                                                planned: source.planned),
                                opens: { opened = source.id })
                    }
                }
            }
        }
    }

    private func open(_ cardId: String) {
        guard let card = client.snapshot.board.cards.first(where: { $0.id == cardId }) else {
            words = "That card is not on the board right now."
            return
        }
        words = ""
        sheets.show(.card(card))
    }

    private var addBar: some View {
        LookBarShell {
            VStack(alignment: .leading, spacing: 6) {
                if !words.isEmpty {
                    Text(words)
                        .lookFont(.detail)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 8)
                }
                LookWriteBar(prompt: "Paste an article link", text: $link, mic: nil,
                             cancel: nil) { add() }
            }
        }
    }

    private func add() {
        let url = link.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !url.isEmpty else { return }
        // The field empties as the link is sent and an add never holds the
        // add line, so a second link pasted while the Mac is still making the
        // first card is neither ignored nor wiped by the first reply. Its own
        // task, never a shared one: a later add or load must not cancel it.
        link = ""
        words = "Adding that page…"
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.scoutingAdd,
                                           fields: ["url": url])
            if !result.ok, link.isEmpty { link = url }
            if result.ok {
                words = result.detail.isEmpty ? "The Mac is reading that page." : result.detail
            } else {
                words = result.detail
            }
            await model.load(client)
        }
    }
}

/// One article's ideas, with the bar that plans the ticked ones. The plan
/// press is held with Undo, then queued once and never replayed after a send;
/// delete is sent at once.
struct BorrowArticleView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var model: BorrowModel
    let sourceId: String

    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject private var presses = LookPresses.shared
    @State private var selection: Set<String>
    @State private var expanded: Set<String> = []
    @State private var about = false
    @State private var note = ""
    @State private var ask: LookAsk?

    init(client: PhoneClient, model: BorrowModel, sourceId: String,
         selection: Set<String> = []) {
        self.client = client
        self.model = model
        self.sourceId = sourceId
        _selection = State(initialValue: selection)
    }

    private var source: ScoutingSource? {
        model.list.sources.first { $0.id == sourceId }
    }

    private var from: String? {
        source.map { "From “\($0.title.isEmpty ? $0.host : $0.title)”" }
    }

    private var keys: [String] {
        ScoutingRules.joined(selection, order: model.list.openKeys)
            .split(separator: ",").map(String.init)
    }

    private var pressPrefix: String { "borrow:plan:\(sourceId):" }

    /// This article's held plan press. Found by its article, so a tick
    /// changed during the five seconds never hides its Undo.
    private var heldPlan: LookPresses.Press? {
        presses.current.flatMap { $0.id.hasPrefix(pressPrefix) ? $0 : nil }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if let source {
                    if about && !source.inspiration.isEmpty {
                        LookCard {
                            Text(source.inspiration)
                                .lookFont(.body)
                                .foregroundStyle(Look.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    if !note.isEmpty {
                        Text(note)
                            .lookFont(.body)
                            .foregroundStyle(Look.warning)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    ForEach(source.ideas) { idea in ideaCard(idea) }
                } else {
                    LookEmptyPage(symbol: "lightbulb", title: "This article is gone",
                                  detail: "It is no longer on your Mac's list.")
                        .frame(minHeight: 280)
                }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Ideas to borrow",
                                    detail: from, menu: menu) },
                  bottom: { bar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("BorrowArticleView")
        .lookAsk($ask)
        // A tick on an idea that is no longer open goes: the Mac refuses the
        // whole press when one is.
        .onChange(of: model.list.openKeys) { _, open in
            selection = ScoutingRules.pruned(selection, open: Set(open))
        }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await model.load(client)
        }
        .onDisappear {
            model.planned = 0
            model.refusal = ""
        }
    }

    private var menu: [LookVerb] {
        var verbs: [LookVerb] = []
        if let source, MagpieRules.isWebLink(source.url), let url = URL(string: source.url) {
            verbs.append(LookVerb(id: "open", title: "Open the article", symbol: "safari",
                                  role: .plain) { openURL(url) })
        }
        if let source, !source.inspiration.isEmpty {
            verbs.append(LookVerb(id: "about", title: "About this article",
                                  symbol: "info.circle", role: .plain) { about.toggle() })
        }
        if !selection.isEmpty {
            verbs.append(LookVerb(id: "clear", title: "Clear", symbol: "xmark",
                                  role: .plain) { selection = [] })
            verbs.append(LookVerb(id: "delete", title: "Delete chosen…", symbol: "trash",
                                  role: .destructive) { askDelete() })
        }
        return verbs
    }

    private func askDelete() {
        let chosen = keys
        ask = LookAsk(id: "delete", title: BorrowRules.deleteTitle(chosen.count),
                      detail: "They cannot be brought back.", act: "Delete",
                      keep: "Keep them", perform: {
            Task { @MainActor in
                let result = await client.post(action: PhoneActions.scoutingDelete,
                                               fields: ["keys": chosen.joined(separator: ",")])
                if result.ok {
                    selection = []
                } else {
                    model.refusalTitle = BorrowModel.notDeleted
                    model.refusal = result.detail
                }
                await model.load(client)
            }
        })
    }

    private func ideaCard(_ idea: ScoutingIdea) -> some View {
        let open = expanded.contains(idea.key)
        let ticked = selection.contains(idea.key)
        let line = BorrowRules.sizeAndKind(effort: idea.effort, kind: idea.kind)
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 10) {
                    DecryptButton {
                        if open { expanded.remove(idea.key) } else { expanded.insert(idea.key) }
                    } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(idea.title)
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
                        .multilineTextAlignment(.leading)
                        .frame(maxWidth: .infinity, minHeight: Look.Size.target,
                               alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityHint(open ? "Folds the rest" : "Shows the rest")
                    if ScoutingRules.selectable(state: idea.state) {
                        DecryptButton {
                            selection = ScoutingRules.toggled(selection, idea.key)
                            model.planned = 0
                            model.refusal = ""
                        } label: {
                            Image(systemName: ticked ? "checkmark.circle.fill" : "circle")
                                .lookFont(.lead)
                                .foregroundStyle(ticked ? Look.accent : Look.muted)
                                .frame(width: Look.Size.target, height: Look.Size.target)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel(ticked ? "Untick \(idea.title)"
                                                   : "Tick \(idea.title)")
                    }
                }
                if idea.state == "planned" {
                    LookRow(symbol: "checkmark", title: "Planned", detail: idea.cardLine,
                            opens: { openCard(idea.cardId) })
                }
                if open { rest(idea) }
            }
        }
    }

    @ViewBuilder
    private func rest(_ idea: ScoutingIdea) -> some View {
        Text(idea.summary)
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
        ForEach(Array(idea.insights.enumerated()), id: \.offset) { _, step in
            Text("• " + step)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !idea.touches.isEmpty {
            Text("Touches: " + idea.touches.joined(separator: ", "))
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        if !idea.evidence.isEmpty {
            Text("Evidence: " + idea.evidence)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func openCard(_ cardId: String) {
        guard let card = client.snapshot.board.cards.first(where: { $0.id == cardId }) else {
            note = "That card is not on the board right now."
            return
        }
        note = ""
        sheets.show(.card(card))
    }

    // MARK: the bar

    @ViewBuilder
    private var bar: some View {
        if let press = heldPlan {
            let id = press.id
            LookActionBar(state: .holding(words: "Planning", since: press.since) {
                HeldPress.undo(id, action: "plan_ideas")
            })
        } else if model.sending {
            LookActionBar(state: .waiting(words: "Planning…"))
        } else if !model.refusal.isEmpty {
            LookActionBar(state: .refused(words: model.refusalTitle, detail: model.refusal,
                                          verb: LookVerb(id: "close", title: "Close",
                                                         role: .plain) { model.refusal = "" }))
        } else if model.planned > 0 {
            LookActionBar(state: .waiting(
                words: BorrowRules.onBoard(model.planned),
                symbol: "checkmark.circle.fill",
                verb: LookVerb(id: "show", title: "Show", role: .main) { show() }))
        } else if !selection.isEmpty {
            let count = selection.count
            LookBarShell {
                HStack(spacing: Look.Size.gap) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(BorrowRules.chosen(count))
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                        if count > ScoutingRules.maxPlan {
                            Text(BorrowRules.tooMany(max: ScoutingRules.maxPlan))
                                .lookFont(.detail)
                                .foregroundStyle(Look.warning)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilityElement(children: .combine)
                    DecryptButton(BorrowRules.plan(count)) { plan() }
                        .buttonStyle(.look(.main))
                        .disabled(!ScoutingRules.createEnabled(count: count))
                }
            }
        }
    }

    /// One card opens itself; more open the Board on Prep.
    private func show() {
        let cards = model.plannedCards
        model.planned = 0
        if cards.count == 1 {
            openCard(cards[0])
        } else {
            let projects = Set(client.snapshot.board.cards
                .filter { cards.contains($0.id) }.map(\.project))
            if projects.count == 1, let project = projects.first { choice.name = project }
            PhoneRouter.shared.openBoard(.prep)
        }
    }

    /// Held with Undo; sent once, never banked for a later replay
    /// (`ReceiptLedger.neverReplayed`).
    private func plan() {
        let chosen = keys
        guard ScoutingRules.createEnabled(count: chosen.count) else { return }
        let client = client, model = model
        let id = pressPrefix + chosen.sorted().joined(separator: ",")
        model.refusalTitle = BorrowModel.notPlanned
        model.refusal = ""
        model.planned = 0
        Task {
            let held = await HeldPress.hold(id: id, words: "Planning", client: client) {
                let result = client.enqueueHeld(
                    action: PhoneActions.scoutingPlan,
                    fields: ["keys": chosen.joined(separator: ",")], scope: BorrowModel.scope)
                if result.ok {
                    Task { @MainActor in await model.confirm(chosen, client: client) }
                } else {
                    model.refusal = result.detail
                }
            }
            if !held { model.refusal = ReceiptLedger.faceNeededLine }
        }
    }
}
