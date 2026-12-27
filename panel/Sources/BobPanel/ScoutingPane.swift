import AppKit
import SwiftUI

/// What the Scouting page's bar and keys do, built at the press. The page
/// draws these verbs and `PanelView.mainPress` performs the same one.
@MainActor
struct ScoutingActions {
    let page: ScoutingPageState
    let client: DaemonClient

    /// The ticked ideas, in the page's order.
    private var ticked: [String] { page.order.filter(page.selection.contains) }

    var createVerb: LookVerb? {
        let keys = ticked
        guard ScoutingRules.createEnabled(count: keys.count), !page.working, !page.holdsPlan
        else { return nil }
        return LookVerb(id: "create", title: ScoutingWords.create(keys.count),
                        role: .main, key: "⌘↩") { plan(keys) }
    }

    func plan(_ keys: [String]) {
        let client = client
        page.plan(keys) { await client.scoutingPlan(keys: $0) }
    }

    func askDelete(_ keys: [String], id: String, title: String? = nil) {
        let client = client
        page.askDelete(keys, id: id, title: title) { await client.scoutingDelete(keys: $0) }
    }

    func askDeleteTicked() { askDelete(ticked, id: ScoutingPageState.deleteID) }
}

/// The Scouting page (`docs/scouting.md`): the add line, a line for each page
/// still being read, then every scouted page newest first with its ideas
/// ranked, and a floating bar that turns the ticked ones into plans or
/// deletes them. Every word that is not a label is the daemon's
/// (`ScoutingModels.swift`); the ticking rule is `ScoutingRules`, byte-pinned
/// with the phone.
struct ScoutingPane: View {
    let client: DaemonClient
    @ObservedObject var page: ScoutingPageState
    @ObservedObject private var presses: LookPresses
    let loadKey: String
    let link: WindowLink
    /// False draws what the state holds and reads nothing (a picture).
    var reads = true
    /// Something else on this page's place has the caret: the Scout Agent's terminal.
    var caretElsewhere: () -> Bool = { false }
    var onInputFocus: (Bool) -> Void = { _ in }
    var onSearchChange: () -> Void = {}
    var onOpenCard: (String) -> Void = { _ in }
    var onOpenBoard: () -> Void = {}

    @FocusState private var typing: Bool

    /// How often the page re-reads **while a page is being read**: the list
    /// is files on disk and nothing pushes when the agent writes one.
    static let pollSeconds: UInt64 = 15
    static let confirmSeconds: UInt64 = 2
    /// Kept under the last row, so the bar covers no idea.
    static let barRoom: CGFloat = 112

    init(client: DaemonClient, page: ScoutingPageState, loadKey: String,
         link: WindowLink = .live, reads: Bool = true,
         caretElsewhere: @escaping () -> Bool = { false },
         onInputFocus: @escaping (Bool) -> Void = { _ in },
         onSearchChange: @escaping () -> Void = {},
         onOpenCard: @escaping (String) -> Void = { _ in },
         onOpenBoard: @escaping () -> Void = {}) {
        self.client = client
        self.page = page
        self.presses = page.presses
        self.loadKey = loadKey
        self.link = link
        self.reads = reads
        self.caretElsewhere = caretElsewhere
        self.onInputFocus = onInputFocus
        self.onSearchChange = onSearchChange
        self.onOpenCard = onOpenCard
        self.onOpenBoard = onOpenBoard
    }

    private var actions: ScoutingActions { ScoutingActions(page: page, client: client) }
    private var query: String { page.search.text }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                addLine
                if page.list.scout.supported {
                    ScoutDayStrip(day: page.list.scout, working: page.working,
                                  set: { setScout($0, $1) })
                }
                FetchedPage(thing: "The scouted pages", reading: "Reading the scouted pages",
                            state: page.fetched, link: link, empty: empty,
                            retry: { page.retry() }) { list in
                    pages(list)
                }
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.top, 6)
            .padding(.bottom, Self.barRoom)
            .frame(maxWidth: .infinity, alignment: .topLeading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Look.canvas)
        .overlay(alignment: .bottom) {
            bar
                // The window's own Undo toast stands under it.
                .padding(.bottom, presses.current == nil ? 16 : 16 + Look.Size.toast + 8)
                .padding(.horizontal, 8)
        }
        .background { pasteKey }
        .task(id: "\(loadKey)\u{1}\(page.reload)") { await keepReading() }
        .onChange(of: link) { old, new in
            if old.isSilent, !new.isSilent { page.refresh() }
        }
        .onChange(of: typing) { _, now in onInputFocus(now) }
        .onChange(of: query) { _, _ in onSearchChange() }
        // Entering the page folds every scouted page again.
        .onAppear {
            page.openSources = []
            page.dayShown = false
            page.showNewestDay()
        }
        .onDisappear {
            page.ask = nil
            if typing { onInputFocus(false) }
        }
    }

    private var empty: LookEmptyPage {
        LookEmptyPage(symbol: "doc.text.magnifyingglass", title: "No pages scouted yet",
                      detail: "Paste an article link and an agent lists ideas Dark Army could borrow.",
                      verb: LookVerb(id: "paste", title: "Paste a link", symbol: "link",
                                     role: .outlined) {
                          _ = page.paste(NSPasteboard.general.string(forType: .string),
                                         caretElsewhere: false)
                          typing = true
                      })
    }

    // MARK: reading

    private func keepReading() async {
        guard reads else { return }
        while !Task.isCancelled {
            await read()
            // Only while a page is being read or a press is being confirmed:
            // otherwise the open, Refresh, a write of ours or the board's page
            // cards moving re-run this.
            let wait = page.confirming.isEmpty ? Self.pollSeconds : Self.confirmSeconds
            guard !page.list.pending.isEmpty || !page.confirming.isEmpty else { return }
            try? await Task.sleep(nanoseconds: wait * 1_000_000_000)
        }
    }

    private func read() async {
        page.loading = true
        let fetched = await client.scoutingList()
        guard !Task.isCancelled else { return }
        page.loading = false
        page.take(fetched)
    }

    private func setScout(_ field: String, _ value: Any) {
        guard !page.working else { return }
        page.working = true
        Task { @MainActor in
            let result = await client.scoutSet(field, value)
            page.working = false
            if !result.ok { page.words = result.detail }
            page.refresh()
        }
    }

    // MARK: the add line

    private var addLine: some View {
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                HStack(spacing: 8) {
                    Image(systemName: "link")
                        .foregroundStyle(Look.muted)
                        .accessibilityHidden(true)
                    TextField("Paste an article link", text: $page.link,
                              prompt: Text("Paste a link: article, video or repository"))
                        .textFieldStyle(.plain)
                        .foregroundStyle(Look.text)
                        .focused($typing)
                        .onSubmit { add() }
                        .accessibilityLabel("Article link")
                    if page.link.isEmpty, !typing { LookKeys("⌘V") }
                }
                .lookFont(.body)
                .padding(.horizontal, 10)
                .frame(minHeight: Look.Size.large)
                .background(shape.fill(Look.well))
                .lookContrastEdge(shape)
                .lookFocusRing(shape, on: typing)
                LookVerbButton(verb: LookVerb(id: "add", title: "Add", symbol: "plus",
                                              role: .plain) { add() }, size: .large)
                    .disabled(addDisabled)
                    .fixedSize()
            }
            if !page.words.isEmpty {
                Text(page.words)
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    /// ⌘V anywhere on the page, while nothing has the caret.
    private var pasteKey: some View {
        LookChord(character: "v") { field in
            guard page.paste(NSPasteboard.general.string(forType: .string),
                             caretElsewhere: field || caretElsewhere()) else { return false }
            typing = true
            return true
        }
    }

    private var addDisabled: Bool {
        page.link.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// The field empties as the link is sent, so a second link pasted while
    /// the first card is still being made is neither ignored nor wiped by the
    /// first reply. A refused link goes back into the field if it is empty.
    private func add() {
        guard !addDisabled else { return }
        let url = page.link.trimmingCharacters(in: .whitespacesAndNewlines)
        page.link = ""
        page.adding += 1
        page.words = page.adding > 1 ? "Adding \(page.adding) pages…" : "Adding that page…"
        Task { @MainActor in
            let reply = await client.scoutingAdd(url: url)
            page.adding = max(0, page.adding - 1)
            if !reply.ok, page.link.isEmpty { page.link = url }
            if reply.ok {
                page.words = reply.started
                    ? "Reading that page now."
                    : (reply.detail.isEmpty ? "Added; it is waiting to start." : reply.detail)
            } else {
                page.words = reply.detail
            }
            page.refresh()
        }
    }

    // MARK: the list

    @ViewBuilder
    private func pages(_ list: ScoutingList) -> some View {
        let shown = ScoutingWords.narrowed(list.sources, query: query)
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(list.pending) { row in pendingRow(row) }
            if shown.isEmpty, !list.sources.isEmpty {
                LookEmptyPage(symbol: "magnifyingglass", title: "Nothing called “\(query)”",
                              detail: "Ideas are searched by title and summary.",
                              verb: LookVerb(id: "clear", title: "Clear search",
                                             role: .outlined) { page.search.text = "" })
                    .frame(minHeight: 220)
            }
            ForEach(shown) { source in sourceView(source) }
        }
    }

    private func pendingRow(_ row: ScoutingPending) -> some View {
        LookCard {
            HStack(spacing: 8) {
                Image(systemName: "binoculars.fill")
                    .foregroundStyle(Look.accent)
                    .accessibilityHidden(true)
                Text(row.title.isEmpty ? "Scouting" : row.title)
                    .fontWeight(.semibold)
                    .foregroundStyle(Look.text)
                Text(row.line).foregroundStyle(Look.muted)
                LookCaret()
                Spacer(minLength: 4)
                if !row.cardId.isEmpty {
                    LookVerbButton(verb: LookVerb(id: "card", title: "Open card", role: .plain,
                                                  spoken: "Open the card of \(row.title)") {
                        onOpenCard(row.cardId)
                    }, size: .small)
                        .fixedSize()
                }
            }
            .lookFont(.body)
            .lineLimit(2)
        }
    }

    /// One scouted page: a heading that folds and unfolds its ideas. Folded
    /// is the default each time the page is entered (`openSources`).
    private func sourceView(_ source: ScoutingSource) -> some View {
        let isOpen = page.openSources.contains(source.id) || !query.isEmpty
        let id = "scouting:page:\(source.id)"
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                HStack(alignment: .top, spacing: 8) {
                    DecryptButton {
                        if isOpen { page.openSources.remove(source.id) }
                        else { page.openSources.insert(source.id) }
                    } label: { heading(source, isOpen: isOpen) }
                    .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 8)))
                    .accessibilityLabel(source.title.isEmpty ? source.host : source.title)
                    .accessibilityValue(ScoutingWords.source(source))
                    .accessibilityHint(isOpen ? "Folds this page's ideas" : "Shows this page's ideas")
                    if let link = Self.sourceLink(source.url) {
                        sourceButton(link, spoken: "Open the article in your browser")
                    }
                    Menu {
                        DecryptButton { askDeletePage(source, id: id) } label: { Text("Delete page…") }
                            .disabled(page.working)
                    } label: {
                        Image(systemName: "ellipsis")
                            .foregroundStyle(Look.muted)
                            .frame(width: Look.Size.control, height: Look.Size.control)
                            .contentShape(Rectangle())
                    }
                    .menuStyle(.button)
                    .buttonStyle(LookBareStyle(shape: Circle()))
                    .menuIndicator(.hidden)
                    .fixedSize()
                    .accessibilityLabel("More for this page")
                    .lookAsk(asking(id))
                }
                if isOpen {
                    if !source.inspiration.isEmpty {
                        (Text("The big picture. ").fontWeight(.semibold).foregroundStyle(Look.text)
                            + Text(source.inspiration))
                            .lookFont(.body)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                            .padding(.leading, 24)
                    }
                    VStack(spacing: 2) {
                        ForEach(source.ideas) { idea in ideaRow(idea) }
                    }
                }
            }
        }
    }

    private func heading(_ source: ScoutingSource, isOpen: Bool) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.muted)
                .frame(width: 12)
            VStack(alignment: .leading, spacing: 2) {
                Text(source.title.isEmpty ? source.host : source.title)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                Text(ScoutingWords.source(source))
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
            }
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(4)
    }

    private func sourceButton(_ link: URL, spoken: String,
                              size: LookButtonStyle.Size = .regular) -> some View {
        LookVerbButton(verb: LookVerb(id: "source", title: "Source", symbol: "arrow.up.right",
                                      role: .quiet, spoken: spoken) {
            NSWorkspace.shared.open(link)
        }, size: size)
        .fixedSize()
    }

    /// The article's own link, only when it is a web address: a link the
    /// daemon recorded is opened in the browser, never anything else.
    nonisolated static func sourceLink(_ raw: String) -> URL? {
        guard let url = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines)),
              let scheme = url.scheme?.lowercased(),
              scheme == "https" || scheme == "http",
              url.host != nil else { return nil }
        return url
    }

    /// Every open idea of the page, whatever a search shows of it; a page
    /// with nothing open left drops out of the list.
    private func askDeletePage(_ source: ScoutingSource, id: String) {
        let whole = page.list.sources.first { $0.id == source.id } ?? source
        let keys = whole.ideas.filter { $0.state == "open" }.map(\.key)
        actions.askDelete(keys, id: id,
                          title: "Delete this page and its \(ScoutingWords.ideas(keys.count))?")
    }

    /// The page's one question, drawn beside what it is about.
    private func asking(_ id: String) -> Binding<LookAsk?> {
        Binding(get: { page.ask?.id == id ? page.ask : nil },
                set: { if $0 == nil, page.ask?.id == id { page.ask = nil } })
    }

    // MARK: an idea

    private func ideaRow(_ idea: ScoutingIdea) -> some View {
        let ticked = page.selection.contains(idea.key)
        let open = ScoutingRules.selectable(state: idea.state)
        let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
        return HStack(alignment: .top, spacing: 8) {
            if open {
                DecryptButton { page.toggle(idea.key) } label: {
                    Image(systemName: ticked ? "checkmark.square.fill" : "square")
                        .lookFont(.strong, .regular)
                        .foregroundStyle(ticked ? Look.accent : Look.muted)
                        .frame(width: Look.Size.small, height: Look.Size.small)
                }
                .buttonStyle(LookBareStyle(shape: RoundedRectangle(cornerRadius: 6)))
                .accessibilityLabel(ticked ? "Untick \(idea.title)" : "Tick \(idea.title)")
            } else {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(Look.accent)
                    .frame(width: Look.Size.small, height: Look.Size.small)
                    .accessibilityLabel("Planned")
            }
            Text("\(idea.rank)")
                .lookFont(.body)
                .monospacedDigit()
                .foregroundStyle(Look.muted)
                .frame(minWidth: 16, minHeight: Look.Size.small)
            VStack(alignment: .leading, spacing: 5) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(idea.title)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.text)
                    Text(idea.summary)
                        .lookFont(.body)
                        .foregroundStyle(Look.muted)
                }
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 4)
                tags(idea)
                if page.expanded.contains(idea.key) { steps(idea) }
                verbs(idea, open: open)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(shape.fill(ticked ? Look.accentSoft : Look.card))
        .contentShape(shape)
        .contextMenu { menu(idea, open: open) }
        .lookAsk(asking("scouting:idea:\(idea.key)"))
        .accessibilityElement(children: .contain)
    }

    private func tags(_ idea: ScoutingIdea) -> some View {
        WrapRow(spacing: 6) {
            if idea.bar == "must" { LookTag(words: "Must steal", symbol: "star.fill", tone: .good) }
            ForEach(ScoutingWords.tags(idea), id: \.self) { word in
                LookTag(words: word, tone: word == ScoutingWords.value("high") ? .good : .plain)
            }
            if !idea.touches.isEmpty {
                Text("Touches " + idea.touches.joined(separator: ", "))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .frame(minHeight: Look.Size.tag)
            }
            if idea.state == "planned" {
                DecryptButton { if !idea.cardId.isEmpty { onOpenCard(idea.cardId) } } label: {
                    LookTag(words: "Planned · " + idea.cardLine, symbol: "checkmark", tone: .good)
                }
                .buttonStyle(LookBareStyle(shape: Capsule()))
                .accessibilityHint("Opens the card")
            }
        }
    }

    /// One idea's own presses, without ticking it first, and its fold.
    private func verbs(_ idea: ScoutingIdea, open: Bool) -> some View {
        let unfolded = page.expanded.contains(idea.key)
        return WrapRow(spacing: 4) {
            verb(unfolded ? "Hide steps" : "Steps",
                 symbol: unfolded ? "chevron.down" : "chevron.right",
                 spoken: "\(unfolded ? "Hide the steps" : "Show the steps") of \(idea.title)") {
                page.toggleExpanded(idea.key)
            }
            if open {
                verb("Write the plan", spoken: "Write the plan for \(idea.title)") {
                    actions.plan([idea.key])
                }
                .disabled(page.working)
                verb("Not for us", spoken: "Not for us: \(idea.title)") { askDelete(idea) }
                    .disabled(page.working)
            }
            if let link = Self.sourceLink(idea.url) {
                sourceButton(link, spoken: "Open the source: \(idea.sourceTitle)", size: .small)
            }
        }
        .padding(.leading, -9)
    }

    private func verb(_ title: String, symbol: String? = nil, spoken: String,
                      action: @escaping () -> Void) -> some View {
        LookVerbButton(verb: LookVerb(id: title, title: title, symbol: symbol, role: .quiet,
                                      spoken: spoken, action: action), size: .small)
            .fixedSize()
    }

    @ViewBuilder
    private func menu(_ idea: ScoutingIdea, open: Bool) -> some View {
        if open {
            DecryptButton { actions.plan([idea.key]) } label: { Text("Plan This Idea") }
                .disabled(page.working)
        }
        if let link = Self.sourceLink(idea.url) ?? sourceLink(of: idea) {
            DecryptButton { NSWorkspace.shared.open(link) } label: { Text("Open the Source") }
        }
        DecryptButton { copy(idea) } label: { Text("Copy the Idea") }
        if open {
            Divider()
            DecryptButton { askDelete(idea) } label: { Text("Delete Idea…") }
                .disabled(page.working)
        }
    }

    private func sourceLink(of idea: ScoutingIdea) -> URL? {
        page.list.sources.first { $0.ideas.contains { $0.key == idea.key } }
            .flatMap { Self.sourceLink($0.url) }
    }

    private func copy(_ idea: ScoutingIdea) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString("\(idea.title)\n\n\(idea.summary)", forType: .string)
    }

    private func askDelete(_ idea: ScoutingIdea) {
        actions.askDelete([idea.key], id: "scouting:idea:\(idea.key)")
    }

    private func steps(_ idea: ScoutingIdea) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            ForEach(Array(idea.insights.enumerated()), id: \.offset) { _, line in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text("•").foregroundStyle(Look.muted)
                    Text(line).foregroundStyle(Look.text)
                }
                .lookFont(.body)
            }
            if !idea.touches.isEmpty {
                Text("Touches: " + idea.touches.joined(separator: ", "))
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
            if !idea.evidence.isEmpty {
                Text("Evidence: " + idea.evidence)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
    }

    // MARK: the bar

    /// Floats while something is ticked or the last press has an answer. It
    /// steps aside while its own Create waits out the Undo.
    @ViewBuilder
    private var bar: some View {
        if !page.holdsPlan {
            if let outcome = page.outcome {
                floating { outcomeRow(outcome) }
            } else if !page.selection.isEmpty {
                floating { tickedRow }
            }
        }
    }

    private func floating<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: 22, style: .continuous)
        return content()
            .lookFont(.body)
            .padding(.leading, 16)
            .padding(.trailing, 8)
            .padding(.vertical, 6)
            .frame(minHeight: 44)
            .lookGlass(in: shape)
            .accessibilityElement(children: .contain)
    }

    private var tickedRow: some View {
        let count = page.selection.count
        let words = Text(ScoutingWords.ticked(count))
            .fontWeight(.semibold)
            .foregroundStyle(Look.text)
            .fixedSize()
        let tooMany = Text(ScoutingWords.tooMany)
            .lookFont(.detail)
            .foregroundStyle(count > ScoutingRules.maxPlan ? Look.warning : Look.muted)
            .fixedSize()
        return ViewThatFits(in: .horizontal) {
            HStack(spacing: 8) { words; tickedVerbs(count, keys: true); tooMany.padding(.trailing, 8) }
            HStack(spacing: 8) { words; tickedVerbs(count, keys: false) }
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 8) { words; tooMany }
                HStack(spacing: 8) { tickedVerbs(count, keys: false) }
            }
        }
    }

    @ViewBuilder
    private func tickedVerbs(_ count: Int, keys: Bool) -> some View {
        let create = actions.createVerb
        LookVerbButton(verb: LookVerb(id: "create", title: ScoutingWords.create(count),
                                      role: .main, key: keys ? "⌘↩" : nil) { create?.action() })
            .disabled(create == nil)
            .fixedSize()
        LookVerbButton(verb: LookVerb(id: "delete", title: ScoutingWords.delete(count),
                                      symbol: "trash", role: .destructive,
                                      spoken: "Delete \(ScoutingWords.ideas(count))") {
            actions.askDeleteTicked()
        })
        .disabled(page.working)
        .fixedSize()
        .lookAsk(asking(ScoutingPageState.deleteID))
        LookVerbButton(verb: LookVerb(id: "clear", title: "Clear", role: .quiet,
                                      key: keys ? "esc" : nil) { page.clearSelection() })
            .fixedSize()
    }

    private func outcomeRow(_ outcome: ScoutingPageState.Outcome) -> some View {
        HStack(spacing: 8) {
            switch outcome {
            case .sending(let count):
                Text(ScoutingWords.creating(count)).foregroundStyle(Look.text)
                LookCaret().padding(.trailing, 8)
            case .onBoard(let count, let note):
                outcomeWords(ScoutingWords.onBoard(count), note: note, good: true)
                verb("Show", spoken: "Show the board") { page.settleOutcome(); onOpenBoard() }
                close
            case .notConfirmed:
                outcomeWords(ScoutingWords.notConfirmed, note: "", good: false)
                verb(LookWords.tryAgain, spoken: "Read the list again") { page.readAgain() }
                close
            case .deleted(let count):
                outcomeWords("Deleted \(ScoutingWords.ideas(count))", note: "", good: true)
                close
            case .refused(let words):
                outcomeWords(words, note: "", good: false)
                close
            }
        }
    }

    private func outcomeWords(_ words: String, note: String, good: Bool) -> some View {
        HStack(spacing: 8) {
            Image(systemName: good ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                .foregroundStyle(good ? Look.accent : Look.warning)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(words).fontWeight(.semibold).foregroundStyle(Look.text)
                if !note.isEmpty { Text(note).lookFont(.detail).foregroundStyle(Look.muted) }
            }
            .lineLimit(3)
        }
    }

    private var close: some View {
        verb("Close", spoken: "Put this line away") { page.settleOutcome() }
    }
}

/// Pieces side by side, wrapping onto the next line; each keeps its own size
/// unless it is wider than the row.
struct WrapRow: Layout {
    var spacing: CGFloat = 6

    private func lines(_ subviews: Subviews, width: CGFloat)
        -> (frames: [CGRect], size: CGSize) {
        var frames: [CGRect] = []
        var x: CGFloat = 0
        var y: CGFloat = 0
        var tall: CGFloat = 0
        var widest: CGFloat = 0
        for view in subviews {
            let ideal = view.sizeThatFits(.unspecified)
            if x > 0, x + ideal.width > width {
                y += tall + spacing
                x = 0
                tall = 0
            }
            let size = ideal.width > width
                ? view.sizeThatFits(.init(width: width, height: nil)) : ideal
            frames.append(CGRect(origin: CGPoint(x: x, y: y), size: size))
            x += size.width + spacing
            widest = max(widest, x - spacing)
            tall = max(tall, size.height)
        }
        return (frames, CGSize(width: widest, height: y + tall))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews,
                      cache: inout ()) -> CGSize {
        lines(subviews, width: proposal.width ?? .infinity).size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        for (view, frame) in zip(subviews, lines(subviews, width: bounds.width).frames) {
            view.place(at: CGPoint(x: bounds.minX + frame.minX, y: bounds.minY + frame.minY),
                       proposal: .init(frame.size))
        }
    }
}
