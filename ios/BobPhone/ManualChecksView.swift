import SwiftUI

/// Menu → Checks for you: every enrolled project's manual checks, read once
/// and grouped on the phone (`ManualCheckPages`), so a count and its list
/// cannot disagree. A search asks the Mac, over title, steps and outcome. A
/// row opens the check with its steps first. Fetched when the screen appears,
/// on a pull, on a search and after a press — never on the poll. The words
/// shared with the Mac are `ManualCheckRules`'.
struct ManualChecksView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var client: PhoneClient
    /// The list read and the check's text; nil asks the Mac. A test feeds them.
    private let read: ((String) async -> ManualChecksReport?)?
    private let readText: ((String) async -> ManualCheckDocument?)?
    @State private var fetch = Fetched<ManualChecksReport>()
    @State private var choice = "open"
    @State private var neverOpen = false
    @State private var searching = false
    @State private var query = ""
    /// The reply for the typed words; nil while it is out.
    @State private var hits: ManualChecksReport?
    @State private var searchFailed = ""
    /// The check being read, by path; the reader is pushed off the list.
    @State private var openedPath: String?
    /// The entry the reader was opened on, so a reload never swaps or empties
    /// the pushed page.
    @State private var openedEntry: ManualCheckEntry?

    init(client: PhoneClient,
         read: ((String) async -> ManualChecksReport?)? = nil,
         readText: ((String) async -> ManualCheckDocument?)? = nil,
         opened: ManualCheckEntry? = nil,
         searching words: String? = nil) {
        self.client = client
        self.read = read
        self.readText = readText
        _openedEntry = State(initialValue: opened)
        _openedPath = State(initialValue: opened?.path)
        _searching = State(initialValue: words != nil)
        _query = State(initialValue: words ?? "")
    }

    private var pages: ManualCheckPages.Pages? {
        fetch.value.map { ManualCheckPages.pages($0.checks) }
    }

    private var typed: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if searching {
                    searchLine
                }
                if searching && !typed.isEmpty {
                    found
                } else {
                    FetchedPage(
                        thing: ManualCheckPages.thing, state: fetch,
                        empty: LookEmptyPage(symbol: "checklist",
                                             title: ManualCheckPages.title,
                                             detail: ManualCheckRules.emptyLine),
                        retry: { Task { fetch.retrying(); await load() } }) { report in
                        groups(report)
                    }
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: ManualCheckPages.title,
                       detail: pages.map { "\($0.open.count) open" },
                       buttons: [LookBarButton(id: "search", symbol: "magnifyingglass",
                                               label: "Search") {
                           searching.toggle()
                           if !searching { query = "" }
                       }])
        }, bottom: { EmptyView() })
        .navigationTitle("Checks for you")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        // On the page itself, never inside a lazy row.
        .navigationDestination(item: $openedPath) { path in
            if let entry = (openedEntry?.path == path ? openedEntry : nil) {
                ManualCheckReaderView(client: client, entry: entry, readText: readText) {
                    await reload()
                }
            }
        }
        .task { await load() }
        .task(id: typed) {
            hits = nil
            searchFailed = ""
            guard !typed.isEmpty else { return }
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            await search()
        }
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await reload()
        }
    }

    private var searchLine: some View {
        TextField("", text: $query,
                  prompt: Text(ManualCheckPages.searchPrompt).foregroundStyle(Look.muted))
            .lookFont(.body)
            .foregroundStyle(Look.text)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .hidesKeyboard()
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(minHeight: Look.Size.target)
            .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                .fill(Look.raised))
            .accessibilityLabel(ManualCheckPages.searchPrompt)
    }

    @ViewBuilder
    private var found: some View {
        if !searchFailed.isEmpty {
            note(searchFailed, ink: Look.warning)
            LookVerbButton(verb: LookVerb(id: "retry", title: "Try again",
                                          symbol: "arrow.clockwise", role: .plain) {
                searchFailed = ""
                Task { await search() }
            }, size: .small)
        } else if let hits {
            if hits.checks.isEmpty {
                note(ManualCheckRules.emptyLine, ink: Look.muted)
            } else {
                rows(ManualCheckRules.openFirst(hits.checks), grouped: true)
            }
            if hits.truncated { note(ManualCheckPages.truncatedLine, ink: Look.muted) }
        } else {
            note("Searching\u{2026}", ink: Look.muted)
        }
    }

    @ViewBuilder
    private func groups(_ report: ManualChecksReport) -> some View {
        let pages = ManualCheckPages.pages(report.checks)
        LookSegments(items: ManualCheckPages.segments, choice: $choice,
                     counts: ManualCheckPages.counts(pages))
        if pages.shown(choice).isEmpty {
            note(ManualCheckPages.emptyLines[choice] ?? "", ink: Look.muted)
        } else {
            rows(pages.shown(choice))
        }
        if choice == "open" && !pages.never.isEmpty {
            LookCard {
                LookRow(symbol: neverOpen ? "chevron.down" : "chevron.right",
                        title: ManualCheckPages.neverTitle(pages.never.count),
                        detail: "Settled with nobody looking, or unreadable.",
                        opens: { neverOpen.toggle() }, tone: .plain)
                    .accessibilityValue(neverOpen ? "shown" : "hidden")
            }
            if neverOpen { rows(pages.never) }
        }
        if report.truncated { note(ManualCheckPages.truncatedLine, ink: Look.muted) }
    }

    private func rows(_ entries: [ManualCheckEntry], grouped: Bool = false) -> some View {
        let now = Date().timeIntervalSince1970
        return LookCard {
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(entries) { entry in
                    var detail = ManualCheckPages.detail(entry, now: now, grouped: grouped)
                    if entry.malformed && !entry.problem.isEmpty { detail += "\n" + entry.problem }
                    return LookRow(symbol: "checklist",
                                   title: entry.check.isEmpty ? entry.title : entry.check,
                                   detail: detail,
                                   opens: {
                                       openedEntry = entry
                                       openedPath = entry.path
                                   }, tone: .warning)
                }
            }
        }
    }

    private func note(_ text: String, ink: LookColor) -> some View {
        Text(text)
            .lookFont(.detail)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func ask(_ words: String) async -> ManualChecksReport? {
        if let read { return await read(words) }
        return await client.manualChecks(query: words)
    }

    /// The whole list, unfiltered: the segments count from it.
    private func load() async {
        let fetched = await ask("")
        guard !Task.isCancelled else { return }
        let good = fetched?.available == true
        fetch.take(good ? fetched : nil, reason: good ? "" : Self.failure(fetched),
                   isEmpty: { _ in false })
    }

    private func search() async {
        let asked = typed
        let fetched = await ask(asked)
        // A stale reply — the person typed on — is dropped.
        guard ManualCheckPages.accepts(asked: asked, current: typed) else { return }
        if let fetched, fetched.available {
            hits = fetched
            searchFailed = ""
        } else {
            searchFailed = Self.failure(fetched)
        }
    }

    private func reload() async {
        await load()
        if searching && !typed.isEmpty { await search() }
    }

    private static func failure(_ fetched: ManualChecksReport?) -> String {
        guard let fetched else { return ManualCheckRules.fetchFailedLine }
        return fetched.reason.isEmpty ? ManualCheckRules.unavailableLine : fetched.reason
    }
}

/// One check: why it is by hand, its steps to tick, and Failed and Passed in
/// a bar that stays. A verdict is held five seconds, queued, and shown once
/// the Mac has it.
struct ManualCheckReaderView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    /// The tapped entry, kept: a reload never swaps or empties this page.
    @State private var entry: ManualCheckEntry
    private let readText: ((String) async -> ManualCheckDocument?)?
    /// Called once a verdict is recorded.
    private let onRecorded: () async -> Void
    @ObservedObject private var presses = CardPress.presses
    @StateObject private var sends = DecisionSends()
    @State private var document: ManualCheckDocument?
    @State private var ticked: Set<Int> = []
    @State private var note = ""
    /// The verdict whose words are being typed in the bar.
    @State private var writing: String?
    @State private var whole = false
    /// When the person last pressed: words about an older press are gone.
    @State private var pressedAt: Double = 0

    init(client: PhoneClient, entry: ManualCheckEntry,
         readText: ((String) async -> ManualCheckDocument?)? = nil,
         onRecorded: @escaping () async -> Void) {
        self.client = client
        _entry = State(initialValue: entry)
        self.readText = readText
        self.onRecorded = onRecorded
    }

    private var newest: Receipt? {
        client.receipts.receipts
            .filter { $0.scope == entry.path && $0.action == PhoneActions.boardManualOutcome
                && $0.createdAt >= pressedAt }
            .max { $0.createdAt < $1.createdAt }
    }

    private var verdict: ManualCheckPages.Verdict {
        ManualCheckPages.verdict(state: newest?.state.rawValue,
                                 status: newest?.fields["status"] ?? "",
                                 words: newest?.lastError ?? "",
                                 unconfirmed: ReceiptLedger.stuckLine)
    }

    /// The check's own words stand in the bar while they are short.
    private var shortTitle: Bool {
        entry.check.count <= 60 && !dynamicTypeSize.isAccessibilitySize
    }

    private var name: String { entry.check.isEmpty ? entry.title : entry.check }

    private var takes: Bool {
        client.snapshot.board.manualOutcomeWritable && ManualCheckRules.mayRecord(entry)
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if !shortTitle {
                    words(name, ink: Look.text, font: .lead)
                    words(entry.project, ink: Look.muted, font: .detail)
                }
                state
                content
                Color.clear
                    .frame(height: 1)
                    .lookProbe("check-end")
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: {
            LookTopBar(lead: .back { dismiss() }, title: shortTitle ? name : "Check",
                       detail: shortTitle && !entry.project.isEmpty ? entry.project : nil,
                       menu: menuVerbs)
        }, bottom: { EmptyView() })
        // No inset at all without buttons: an empty one fades the whole page.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if takes { bar.background(LookFade(fromTop: false)) }
        }
        .navigationTitle("Checks for you")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .onAppear { PhoneAnalytics.shared.pushOverlay("manual_check") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("manual_check") }
        .task { await loadDocument() }
        .onChange(of: verdict, initial: true) { _, value in
            switch value {
            case .recorded: Task { await onRecorded() }
            case .refused:
                // The typed reason comes back, from the press's own fields.
                if let typed = newest?.fields["note"], !typed.isEmpty { note = typed }
                client.readQueueNote(for: entry.path)
            case .none, .waiting: break
            }
        }
    }

    @ViewBuilder
    private var state: some View {
        if entry.malformed {
            card { words(entry.problem, ink: Look.warning, font: .body) }
        } else if !ManualCheckRules.isOpen(entry) {
            card {
                words(ManualCheckRules.outcomeLine(entry), ink: Look.text, font: .strong)
                if !entry.checkedAt.isEmpty {
                    words("Settled \(ManualCheckRules.stamp(entry.checkedAt))",
                          ink: Look.muted, font: .detail)
                }
            }
        } else if case .recorded(let status) = verdict {
            card {
                words(ManualCheckRules.outcomeLine(recorded(status)), ink: Look.text,
                      font: .strong)
                words(ManualCheckRules.recordedLine, ink: Look.muted, font: .detail)
            }
        } else if !client.snapshot.board.manualOutcomeWritable {
            card { words(ManualCheckPages.recordOnMacLine, ink: Look.muted, font: .body) }
        }
    }

    private func recorded(_ status: String) -> ManualCheckEntry {
        var landed = entry
        landed.status = status
        landed.outcome = newest?.fields["note"] ?? ""
        return landed
    }

    @ViewBuilder
    private var content: some View {
        if let document, !document.available {
            card {
                words(document.reason, ink: Look.warning, font: .detail)
                if ManualCheckPages.cutOff(preview: entry.stepsPreview) {
                    words(ManualCheckPages.cutLine, ink: Look.warning, font: .detail)
                    LookVerbButton(verb: LookVerb(id: "retry", title: "Try again",
                                                  symbol: "arrow.clockwise", role: .plain) {
                        self.document = nil
                        Task { await loadDocument() }
                    }, size: .small)
                }
            }
        } else if document == nil {
            words("The check is on your Mac. Fetching.", ink: Look.muted, font: .detail)
        }
        let text = document?.available == true ? document?.text ?? "" : entry.stepsPreview
        let reason = CardCheckRule.reason(text)
        if !reason.isEmpty {
            card { words(reason, ink: Look.muted, font: .detail) }
        }
        let steps = CardCheckRule.steps(text)
        if !steps.isEmpty {
            card { CardCheckSteps(steps: steps, ticked: $ticked) }
        }
        if whole, let document, document.available {
            card {
                LookProse(document.text)
                words(entry.path, ink: Look.subtle, font: .fine)
            }
        }
    }

    private var menuVerbs: [LookVerb] {
        var out: [LookVerb] = []
        if document?.available == true {
            out.append(LookVerb(id: "whole", title: whole ? "Hide the whole check" : "The whole check",
                                symbol: "doc.text", role: .plain) { whole.toggle() })
        }
        if takes && writing == nil
            && ManualCheckPages.offersNote(verdict, held: CardPress.held(card: entry.path) != nil) {
            out.append(LookVerb(id: "note", title: "Passed with a note\u{2026}",
                                symbol: "square.and.pencil", role: .plain) { writing = "passed" })
        }
        return out
    }

    @ViewBuilder
    private var bar: some View {
        if let press = CardPress.held(card: entry.path), let verb = CardPress.verb(of: press) {
            LookActionBar(state: .holding(words: CardVerbWords.held(verb), since: press.since) {
                PhoneAnalytics.shared.undoPressed(verb)
                CardPress.undo(card: entry.path)
            })
        } else if let status = writing {
            LookActionBar(state: .write(LookWriteBar(
                prompt: status == "failed" ? "What went wrong?" : "A note to keep with it",
                text: $note, mic: "manual-check", cancel: { writing = nil },
                send: { press(status) })))
                .onChange(of: note) { _, value in
                    if value.count > ManualCheckRules.noteLimit {
                        note = String(value.prefix(ManualCheckRules.noteLimit))
                    }
                }
        } else {
            switch verdict {
            case .waiting:
                LookActionBar(state: .waiting(
                    words: client.queueMark(for: entry.path).map { Receipt.spoken(mark: $0) }
                        ?? "Sent",
                    detail: ManualCheckPages.notRecordedLine))
            case .recorded(let status):
                LookActionBar(state: .waiting(
                    words: status == "passed" ? "Passed" : "Failed", symbol: "checkmark"))
            case .refused(let why):
                verdictButtons(refusal: why)
            case .none:
                verdictButtons(refusal: sends.refusals[entry.path] ?? "")
            }
        }
    }

    private func verdictButtons(refusal: String) -> some View {
        LookBarShell {
            VStack(spacing: 8) {
                if !refusal.isEmpty {
                    words(refusal, ink: Look.warning, font: .detail)
                }
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                    LookVerbButton(verb: LookVerb(
                        id: "failed", title: CardVerbWords.title(.failed),
                        symbol: CardVerbWords.symbol(.failed), role: .destructive) {
                        writing = "failed"
                    })
                    .lookProbe("check-failed")
                    LookVerbButton(verb: LookVerb(
                        id: "passed", title: CardVerbWords.title(.passed),
                        symbol: CardVerbWords.symbol(.passed), role: .main) {
                        press("passed")
                    }, wide: true)
                    .lookProbe("check-passed")
                }
            }
        }
    }

    /// Held five seconds, then queued. The held closure carries the fields
    /// read at the tap and the client, never anything of this page.
    private func press(_ status: String) {
        let typed = status == "failed" || writing == "passed" ? note : ""
        let path = entry.path, client = client, outbound = sends
        let fields = ManualOutcomeFields.fields(path: path, status: status, note: typed)
        let verb: CardVerb = status == "passed" ? .passed : .failed
        let title = name
        pressedAt = Date().timeIntervalSince1970
        writing = nil
        outbound.forget(path)
        Task {
            let ok = await CardPress.hold(verb, card: path, title: title, client: client) {
                let result = client.enqueueHeld(action: PhoneActions.boardManualOutcome,
                                                fields: fields, scope: path)
                outbound.sent(path, action: PhoneActions.boardManualOutcome, result: result)
            }
            if !ok { outbound.refuse(path, ReceiptLedger.faceNeededLine) }
        }
    }

    private func words(_ text: String, ink: LookColor, font: LookType) -> some View {
        Text(text)
            .lookFont(font)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        let inner = content()
        return LookCard {
            VStack(alignment: .leading, spacing: 6) { inner }
        }
    }

    private func loadDocument() async {
        let fetched: ManualCheckDocument?
        if let readText {
            fetched = await readText(entry.path)
        } else {
            fetched = await client.manualCheckText(path: entry.path)
        }
        document = fetched ?? {
            var failed = ManualCheckDocument()
            failed.reason = ManualCheckRules.fetchFailedLine
            return failed
        }()
    }
}
