import SwiftUI

/// One scout report opened on the phone: the question, the answer, why, and
/// the whole text behind one row. The bar turns it into a card. The text is
/// fetched when this screen appears and at no other time — never on the poll,
/// the background refresh or the widget. The header's labels come from
/// `ScoutReportHeader`, byte-pinned with the Mac.
///
/// *Turn into a card* and *File:* wait five seconds with Undo; the held
/// closures carry only their fields and the client.
struct ScoutReportReaderView: View {
    @ObservedObject var client: PhoneClient
    let row: ScoutReportRow

    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @EnvironmentObject private var choice: PhoneProjectChoice
    @ObservedObject private var presses = LookPresses.shared
    @State private var fetch: Fetched<ScoutReportBody>
    /// Why a press was not taken, in the Mac's words.
    @State private var refused = ""
    @State private var promoted = false
    @State private var filed: Set<String> = []
    /// Each follow-up's create token: a retried press is the same create.
    @State private var tokens: [String: String] = [:]
    @State private var wholeText = false

    init(client: PhoneClient, row: ScoutReportRow, report: ScoutReportBody? = nil) {
        self.client = client
        self.row = row
        _fetch = State(initialValue: report.map { Fetched(state: .shown($0, old: nil)) }
                       ?? Fetched())
    }

    /// The card this report is attached to, if the Mac's board still lists it.
    private var card: BoardCard? {
        guard !row.cardId.isEmpty else { return nil }
        return client.snapshot.board.cards.first { $0.id == row.cardId }
    }

    /// Promote, where the card screen offers it: a done scout with its
    /// report, against a Mac that takes `board_promote` from a phone.
    private var canPromote: Bool {
        guard let card else { return false }
        return client.snapshot.board.promoteSupported && card.isScout
            && !card.reportPath.isEmpty && card.column == "done"
    }

    private var report: ScoutReportBody? { fetch.value }

    private var followUps: [String] {
        guard let report else { return [] }
        return ScoutReportHeader.rows(report.header)
            .filter { $0.label == "Follow-up" }.map(\.value)
    }

    private var openFollowUps: [String] { followUps.filter { !filed.contains($0) } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The report", state: fetch,
                    empty: LookEmptyPage(symbol: "doc.text", title: "An empty report",
                                         detail: "There is nothing written in it."),
                    retry: { fetch.retrying(); Task { await load(force: true) } }) { report in
                        answer(report)
                    }
                Text(report.map { $0.path.isEmpty ? row.path : $0.path } ?? row.path)
                    .font(Theme.mono(12))
                    .foregroundStyle(Look.subtle)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Report",
                                    menu: menu) },
                  bottom: { bar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("ScoutReportReaderView")
        .navigationDestination(isPresented: $wholeText) {
            if let report { ReportTextView(report: report) }
        }
        .task { await load() }
        .onChange(of: refusedFollowUp) { _, line in followUpRefused(line) }
        .onChange(of: client.queueNote(for: card?.id ?? ""), initial: true) { _, queued in
            noteArrived(queued)
        }
        // A failed pull keeps the report already on screen.
        .refreshable {
            PhoneAnalytics.shared.pulled()
            await load(force: true)
        }
    }

    @ViewBuilder
    private func answer(_ report: ScoutReportBody) -> some View {
        let lines = ScoutReportHeader.rows(report.header)
        let value = { (label: String) in lines.first { $0.label == label }?.value ?? "" }
        let question = value("Question").isEmpty ? row.question : value("Question")
        let project = report.project.isEmpty ? row.project : report.project
        let verdict = value("Verdict")
        let recommendation = value("Recommendation")
        let amber = LibraryRules.amber(verdict: verdict, recommendation: recommendation)
        Text(question.isEmpty ? row.displayTitle : question)
            .lookFont(.lead)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
        if !project.isEmpty {
            Text(project)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                Text("Answer")
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(amber ? Look.warning : Look.accent)
                    .accessibilityAddTraits(.isHeader)
                Text(LibraryRules.reportTitle(verdict: verdict))
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                let word = LibraryRules.answerWord(recommendation: recommendation)
                if !word.isEmpty { LookTag(words: word, tone: .warning) }
            }
            .lookProbe("answer")
        }
        let why = LibraryRules.why(report.body)
        if !why.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Why")
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                        .accessibilityAddTraits(.isHeader)
                    LookProse(why)
                }
            }
        }
        LookCard {
            let minutes = LibraryRules.readingMinutes(words: LibraryRules.wordCount(report.body))
            LookRow(symbol: "text.alignleft", title: "Read the whole report",
                    detail: minutes == 1 ? "1 minute" : "\(minutes) minutes") {
                wholeText = true
            }
        }
    }

    // MARK: the bar

    private var promoteId: String { card.map { CardPress.id(.promote, card: $0.id) } ?? "" }

    private func followUpId(_ line: String) -> String { "report:follow:\(row.path):\(line)" }

    private var menu: [LookVerb] {
        var verbs: [LookVerb] = []
        if let card, canPromote || promoted {
            verbs.append(LookVerb(id: "open", title: "Open its card", symbol: "square.stack",
                                  role: .plain) { sheets.show(.card(card)) })
        }
        for line in openFollowUps where !(card == nil && line == openFollowUps.first) {
            verbs.append(LookVerb(id: "follow:\(line)", title: "File: \(ScoutFollowUp.title(line))",
                                  symbol: "plus.square", role: .plain) { file(line) })
        }
        return verbs
    }

    @ViewBuilder
    private var bar: some View {
        if let state = barState { LookActionBar(state: state) }
    }

    private var barState: LookBarState? {
        if let card, let press = CardPress.held(card: card.id) {
            return .holding(words: CardVerbWords.held(.promote), since: press.since) {
                PhoneAnalytics.shared.undoPressed("promote")
                CardPress.undo(card: card.id)
            }
        }
        if let line = followUps.first(where: { HeldPress.current(followUpId($0)) != nil }),
           let press = HeldPress.current(followUpId(line)) {
            return .holding(words: "Making a card", since: press.since) {
                HeldPress.undo(followUpId(line), action: "follow_up")
                filed.remove(line)
            }
        }
        if !refused.isEmpty {
            return .refused(words: "Not done", detail: refused,
                            verb: LookVerb(id: "close", title: "Close", role: .plain) {
                                refused = ""
                            })
        }
        if promoted, let card {
            if let mark = client.queueMark(for: card.id) {
                return .waiting(words: Receipt.spoken(mark: mark))
            }
            return .waiting(words: "It is on the board",
                            verb: LookVerb(id: "show", title: "Show", role: .main) {
                                if !row.project.isEmpty { choice.name = row.project }
                                PhoneRouter.shared.openBoard(.prep)
                            })
        }
        if canPromote {
            return .verbs(main: LookVerb(id: "promote", title: CardVerbWords.title(.promote),
                                         symbol: CardVerbWords.symbol(.promote),
                                         role: .main) { promote() })
        }
        if let card {
            return .verbs(main: LookVerb(id: "open", title: "Open its card",
                                         role: .main) { sheets.show(.card(card)) })
        }
        if let line = openFollowUps.first {
            return .verbs(main: LookVerb(id: "file", title: "File: \(ScoutFollowUp.title(line))",
                                         role: .main) { file(line) })
        }
        return nil
    }

    private func noteArrived(_ queued: QueueNote?) {
        guard let queued, let id = card?.id else { return }
        refused = queued.text
        promoted = false
        client.readQueueNote(for: id)
    }

    private var refusedFollowUp: String? {
        filed.sorted().first { client.queueNote(for: tokens[$0] ?? "") != nil }
    }

    /// The Mac did not make a follow-up's card: its words, and the line is
    /// offered again (the same token, so a retry is the same create).
    private func followUpRefused(_ line: String?) {
        guard let line, let token = tokens[line],
              let queued = client.queueNote(for: token) else { return }
        refused = queued.text
        filed.remove(line)
        client.readQueueNote(for: token)
    }

    /// `board_promote` on the live card, held with Undo.
    private func promote() {
        guard let card else { return }
        let client = client, id = card.id, sent = $promoted, why = $refused
        refused = ""
        Task {
            let held = await CardPress.hold(.promote, card: id, title: card.title,
                                            client: client) {
                let result = client.enqueueHeld(action: PhoneActions.boardPromote,
                                                fields: ["card_id": id], scope: id)
                if result.ok { sent.wrappedValue = true } else { why.wrappedValue = result.detail }
            }
            if !held { refused = ReceiptLedger.faceNeededLine }
        }
    }

    /// A Prep card in the report's project through `board_create`, held with
    /// Undo.
    private func file(_ line: String) {
        guard let report else { return }
        let token = tokens[line]
            ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        tokens[line] = token
        let notes = ScoutFollowUp.notes(line: line,
                                        path: report.path.isEmpty ? row.path : report.path)
        var fields = [
            "title": ScoutFollowUp.title(line),
            "summary": notes,
            "prompt": notes,
            "tool": "",
            "column_name": "prep",
            "create_token": token,
        ]
        let project = report.project.isEmpty ? row.project : report.project
        let root = report.root.isEmpty ? row.root : report.root
        if !project.isEmpty { fields["project"] = project }
        if !root.isEmpty { fields["root"] = root }
        let client = client, id = followUpId(line), done = $filed, why = $refused
        refused = ""
        let words = "Making a card: \(ScoutFollowUp.title(line))"
        Task {
            let held = await HeldPress.hold(id: id, words: words, client: client) {
                let result = client.enqueueHeld(action: PhoneActions.boardCreate,
                                                fields: fields, scope: token)
                if result.ok {
                    done.wrappedValue.insert(line)
                } else {
                    why.wrappedValue = result.detail
                }
            }
            if !held { refused = ReceiptLedger.faceNeededLine }
        }
    }

    private func load(force: Bool = false) async {
        guard force || fetch.value == nil else { return }
        let requested = row.path
        let fetched = await client.scoutReportBody(path: requested)
        guard let outcome = ReportsLoad.apply(requested: requested,
                                              current: row.path,
                                              fetched: fetched)
        else { return }
        let good = fetched?.available == true
        fetch.take(good ? outcome.value : nil, reason: good ? "" : outcome.detail,
                   isEmpty: { $0.body.isEmpty && $0.header.isEmpty })
    }
}

/// The whole report: its text at reading size, then the sources and how sure
/// the scout was.
struct ReportTextView: View {
    let report: ScoutReportBody
    @Environment(\.dismiss) private var dismiss

    private var tail: [(label: String, value: String)] {
        ScoutReportHeader.rows(report.header)
            .filter { $0.label == "Sources" || $0.label == "Confidence" }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                LookProse(report.body)
                ForEach(Array(tail.enumerated()), id: \.offset) { _, line in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(line.label)
                            .lookFont(.detail, .semibold)
                            .foregroundStyle(Look.muted)
                        Text(line.value)
                            .lookFont(.detail)
                            .foregroundStyle(Look.text)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "The whole report") },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
    }
}
