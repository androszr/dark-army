import SwiftUI

struct PhoneOutcomeCard: View {
    @ObservedObject var client: PhoneClient
    let card: BoardCard
    /// Yes is the filled button only where the bar holds no filled verb.
    var filled = true
    /// Not quite: the card opens its text box, with the revision drawn here.
    var notQuite: (Int) -> Void = { _ in }
    @State private var requests = OutcomeRequestState()
    private var report: OutcomeReport? { requests.report }
    @State private var lastFetch = Date.distantPast
    @State private var decisionKey = UUID().uuidString
    @State private var deciding = false
    @State private var keyRevision = 0
    @State private var refusal = ""
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let report {
                OutcomeReadView(report: report)
                if let next = report.nextOffset {
                    DecryptButton("Earlier decisions") { Task { await load(offset: next) } }
                        .accessibilityHint("Loads the page before this one")
                }
                if client.snapshot.board.parityVerbsWritable, report.available,
                   let outcome = report.card {
                    decisionBox(revision: outcome.revision)
                }
            } else { Text("Outcome information unavailable").font(Theme.Text.body.prose()).foregroundStyle(Theme.dim) }
        }
        .task(id: "\(card.id)-\(card.outcomeRevision)") { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }
    /// What Yes records: the Mac refuses an empty note.
    static let acceptEvidence = "Accepted on the phone, without a note."

    /// Is this what you wanted? Yes accepts the outcome; Not quite opens the
    /// card's text box. The outcome's revision the screen drew is echoed, so a
    /// decision judged against an outcome that moved is refused in the Mac's
    /// words.
    @ViewBuilder
    private func decisionBox(revision: Int) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Is this what you wanted?")
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                DecryptButton("Yes") { accept(revision: revision) }
                    .buttonStyle(.look(filled ? .main : .plain, wide: true))
                    .disabled(deciding)
                DecryptButton("Not quite\u{2026}") { notQuite(revision) }
                    .buttonStyle(.look(.plain, wide: true))
                    .disabled(deciding)
            }
            if !refusal.isEmpty {
                Text(refusal)
                    .lookFont(.body)
                    .foregroundStyle(Look.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Dark Army says: \(refusal)")
            }
        }
    }

    private func accept(revision: Int) {
        guard !deciding else { return }
        deciding = true
        let wanted = card.id
        // A decision on a newer outcome is a new one and takes a new key.
        if keyRevision != revision {
            decisionKey = UUID().uuidString
            keyRevision = revision
        }
        let fields = PhoneOutcomeDecision.fields(
            cardId: wanted, revision: revision, key: decisionKey,
            note: Self.acceptEvidence)
        Task { @MainActor in
            let result = await client.post(
                action: PhoneActions.boardAcceptOutcome,
                fields: fields, scope: wanted)
            deciding = false
            refusal = result.ok ? "" : result.detail
            if result.ok {
                decisionKey = UUID().uuidString
                await load()
            }
        }
    }

    private var currentRevision: Int {
        client.snapshot.board.cards.first(where: { $0.id == card.id })?.outcomeRevision ?? card.outcomeRevision
    }
    private func load(offset: Int = 0) async {
        lastFetch = Date()
        let wanted = card.id
        let request = requests.begin(cardId: wanted, revision: currentRevision, offset: offset)
        guard let fresh = await client.outcomeReport(cardId: wanted, offset: request.offset),
              !Task.isCancelled else { return }
        requests.apply(fresh, request: request, currentCardId: card.id, currentRevision: currentRevision)
    }
}

/// A project's results over the last 30 days: what was wanted, what needed
/// another try, the accepted cards the board still holds, then *All figures*.
/// An unjudged card is never called unwanted.
struct PhoneResultsPage: View {
    @ObservedObject var client: PhoneClient
    let root: String
    let name: String
    @Environment(\.dismiss) private var dismiss
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @State private var fetch: Fetched<ResultsFacts>
    @State private var report: OutcomeReport?
    @State private var figures = false

    /// The three numbers the page draws.
    struct ResultsFacts: Equatable {
        var accepted = 0
        var submitted = 0
        var reworked = 0
    }

    /// Handed for a picture: drawn as given and never read.
    private let handed: Bool

    init(client: PhoneClient, root: String, name: String, facts: ResultsFacts? = nil) {
        self.client = client
        self.root = root
        self.name = name
        handed = facts != nil
        _fetch = State(initialValue: facts.map { Fetched(state: .shown($0, old: nil)) }
                       ?? Fetched())
    }

    private var accepted: [BoardCard] {
        client.snapshot.board.cards(in: "done").filter {
            $0.project == name && $0.outcomeStatus == "accepted"
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                FetchedPage(
                    thing: "The results", state: fetch,
                    empty: LookEmptyPage(symbol: "chart.bar", title: "No results yet",
                                         detail: "Finished work shows here."),
                    retry: { fetch.retrying(); Task { await load() } }) { facts in
                        page(facts)
                    }
            }
            .padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Results",
                                    detail: name) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("PhoneResultsPage")
        .navigationDestination(isPresented: $figures) {
            if let report { PhoneFiguresPage(report: report, name: name) }
        }
        .task { await load() }
        .refreshable { PhoneAnalytics.shared.pulled(); await load() }
    }

    @ViewBuilder
    private func page(_ facts: ResultsFacts) -> some View {
        let words = ResultsWords.make(accepted: facts.accepted, submitted: facts.submitted,
                                      reworked: facts.reworked)
        LookCard {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(words.lines.enumerated()), id: \.offset) { at, line in
                    Text(line)
                        .lookFont(at == 0 ? .headline : .body)
                        .foregroundStyle(at == 0 ? Look.text : Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let fraction = words.fraction {
                    let share = "\(facts.accepted) of \(facts.submitted)"
                    LookProgressBar(value: fraction, spoken: share)
                }
                if !words.again.isEmpty {
                    Text(words.again)
                        .lookFont(.detail)
                        .foregroundStyle(Look.warning)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        if !accepted.isEmpty {
            LookCard {
                VStack(spacing: 0) {
                    ForEach(accepted) { card in
                        LookRow(symbol: "checkmark", title: card.title, detail: "What you wanted") {
                            sheets.show(.card(card))
                        }
                    }
                }
            }
        }
        if report != nil {
            DecryptButton("All figures") { figures = true }
                .buttonStyle(.look(.plain, wide: true))
        }
    }

    private func load() async {
        guard !handed else { return }
        let fresh = await client.outcomeReport(root: root)
        guard !Task.isCancelled else { return }
        let summary = fresh?.available == true ? fresh?.summary : nil
        if summary != nil { report = fresh }
        fetch.take(summary.map {
            ResultsFacts(accepted: $0.accepted, submitted: $0.submitted,
                         reworked: $0.reworked)
        }, reason: summary != nil || fresh == nil ? "" : "Your Mac could not read the results.",
           isEmpty: { _ in false })
    }
}

/// *All figures*: the outcome summary as it always was, under the page's bar.
struct PhoneFiguresPage: View {
    let report: OutcomeReport
    let name: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ScrollView {
            OutcomeSummaryView(report: report).padding(Look.Size.edge)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "All figures",
                                    detail: name) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
    }
}
