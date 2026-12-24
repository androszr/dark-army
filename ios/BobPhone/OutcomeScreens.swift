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

struct PhoneOutcomeProjects: View {
    @Environment(\.decryptFeedback) private var decryptFeedback
    @ObservedObject var client: PhoneClient
    /// The project this is drawn under, chosen at the start.
    var preset = ""
    @State private var root = ""
    @State private var expanded = false
    @State private var report: OutcomeReport?
    @State private var lastFetch = Date.distantPast
    var body: some View {
        // The hint belongs to the *header*, never to the group. SwiftUI
        // propagates a label, value, hint or trait put on a container that is
        // not itself an element down onto everything inside it — on the group
        // this hint reached the Project picker and every row of the report,
        // describing none of them.
        DisclosureGroup(isExpanded: $expanded.decrypting(decryptFeedback)) {
            Picker("Project", selection: $root.decrypting(decryptFeedback)) {
                Text("Choose a project").tag("")
                ForEach(client.snapshot.board.projects, id: \.root) { project in
                    Text(project.name).tag(project.root)
                }
            }
            .accessibilityLabel("Project")
            if let report { ScrollView { OutcomeSummaryView(report: report) }.frame(maxHeight: 260) }
        } label: {
            Text("Project outcomes · last 30 UTC days")
                .accessibilityHint(expanded ? "Hides the project outcome report"
                                            : "Shows the project outcome report")
        }
        .font(Theme.mono(12))
        .padding(8)
        .onAppear { if root.isEmpty { root = preset } }
        .task(id: "\(expanded)-\(root)") { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if expanded && Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }
    private func load() async {
        guard expanded, !root.isEmpty else { report = nil; return }
        lastFetch = Date()
        let wanted = root
        let fresh = await client.outcomeReport(root: wanted)
        guard !Task.isCancelled, root == wanted else { return }
        report = fresh
    }
}
