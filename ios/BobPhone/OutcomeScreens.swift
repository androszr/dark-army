import SwiftUI

struct PhoneOutcomeCard: View {
    @ObservedObject var client: PhoneClient
    let card: BoardCard
    @State private var requests = OutcomeRequestState()
    private var report: OutcomeReport? { requests.report }
    @State private var lastFetch = Date.distantPast
    @StateObject private var arm = Arm()
    @State private var note = ""
    @State private var decisionKey = UUID().uuidString
    /// What `decisionKey` was minted for: the verb and the note. A press with
    /// other words is a different decision, so it gets a new key; the same
    /// words again keep it, so a replay stays one decision.
    @State private var keySignature = ""
    @State private var deciding = false
    @State private var refusal = ""
    @FocusState private var noteFocused: Bool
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
        .onDisappear { arm.disarm() }
        .task(id: "\(card.id)-\(card.outcomeRevision)") { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }
    /// Accept outcome and Ask for revision, the Mac's `OutcomeEditor` pair:
    /// one note (the evidence for an accept, the reason for a revision), each
    /// verb armed then confirmed in its own slot, the outcome's revision the
    /// screen drew echoed so a decision judged against an outcome that moved
    /// is refused in the Mac's words.
    @ViewBuilder
    private func decisionBox(revision: Int) -> some View {
        let ready = PhoneOutcomeDecision.canDecide(reportAvailable: true, note: note)
        VStack(alignment: .leading, spacing: 6) {
            TextField("", text: $note,
                      prompt: Text("\(PhoneOutcomeDecision.acceptPrompt) or \(PhoneOutcomeDecision.revisePrompt.lowercased())")
                          .foregroundStyle(Theme.faint),
                      axis: .vertical)
                .font(Theme.Text.body.prose())
                .foregroundStyle(Theme.phosphor)
                .focused($noteFocused)
                .fieldWell(focused: noteFocused, multiline: true,
                           onTap: { noteFocused = true })
                .accessibilityLabel("Note for the decision: evidence to accept, or the reason to ask for a revision")
            HStack(spacing: 8) {
                DecryptButton(arm.acceptOutcome == card.id ? PhoneOutcomeDecision.acceptArmed
                              : PhoneOutcomeDecision.acceptLabel) {
                    decide(.acceptOutcome, accept: true, revision: revision)
                }
                .buttonStyle(AlarmOutline(color: arm.acceptOutcome == card.id ? Theme.alarm : Theme.dim, size: 12))
                .disabled(!ready || deciding)
                DecryptButton(arm.requestRevision == card.id ? PhoneOutcomeDecision.reviseArmed
                              : PhoneOutcomeDecision.reviseLabel) {
                    decide(.requestRevision, accept: false, revision: revision)
                }
                .buttonStyle(AlarmOutline(color: arm.requestRevision == card.id ? Theme.alarm : Theme.dim, size: 12))
                .disabled(!ready || deciding)
            }
            Text(PhoneOutcomeDecision.footnote)
                .font(Theme.Text.meta.prose())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            if !refusal.isEmpty {
                Text(refusal)
                    .font(Theme.Text.body.prose())
                    .foregroundStyle(Theme.attention)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("Dark Army says: \(refusal)")
            }
        }
    }

    private func decide(_ slot: Arm.Slot, accept: Bool, revision: Int) {
        guard !deciding else { return }
        guard arm.confirm(slot, id: card.id) else {
            refusal = ""
            arm.arm(slot, id: card.id)
            return
        }
        deciding = true
        let wanted = card.id
        let signature = "\(accept)|\(PhoneOutcomeDecision.note(note))"
        if signature != keySignature {
            decisionKey = UUID().uuidString
            keySignature = signature
        }
        let fields = PhoneOutcomeDecision.fields(
            cardId: wanted, revision: revision, key: decisionKey, note: note)
        Task { @MainActor in
            let result = await client.post(
                action: accept ? PhoneActions.boardAcceptOutcome : PhoneActions.boardRequestRevision,
                fields: fields, scope: wanted)
            deciding = false
            refusal = result.ok ? "" : result.detail
            if result.ok {
                note = ""
                decisionKey = UUID().uuidString
                keySignature = ""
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
