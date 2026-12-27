import SwiftUI

struct OutcomeEditor: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: BoardState
    /// The draft, staged files and staging count (`CardEditorState`): a
    /// keystroke publishes this object, not `BoardState`.
    @ObservedObject var editor: CardEditorState
    @ObservedObject var model: CardWindowModel
    let card: BoardCard
    /// The objective's boxes stand in the form; what was recorded and the
    /// decision stand on Summary.
    enum Part { case objective, reading }
    let part: Part

    init(client: DaemonClient, state: BoardState, model: CardWindowModel,
         card: BoardCard, part: Part) {
        _client = ObservedObject(wrappedValue: client)
        _state = ObservedObject(wrappedValue: state)
        _editor = ObservedObject(wrappedValue: model.editor)
        _model = ObservedObject(wrappedValue: model)
        self.card = card
        self.part = part
    }
    @State private var requests = OutcomeRequestState()
    private var report: OutcomeReport? { requests.report }
    @State private var note = ""
    @State private var key = UUID().uuidString
    @State private var lastFetch = Date.distantPast
    private var draftMatches: Bool { editor.draft.outcomeRevision == report?.card?.revision }
    private var hasObjectiveEdits: Bool { editor.draft.outcome != report?.card?.objective }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let report, report.available, part == .objective {
                labelled("Who benefits", "Who benefits", $editor.draft.outcome.beneficiary, lines: 1...4)
                labelled("Intended benefit", "Intended benefit", $editor.draft.outcome.intendedBenefit, lines: 2...8)
                labelled("Success criterion", "Success criterion", $editor.draft.outcome.successCriterion, lines: 2...8)
                labelled("Later check (optional)", "YYYY-MM-DD", $editor.draft.outcome.checkOn, lines: 1...1)
                if report.card?.accepted == true && hasObjectiveEdits {
                    Toggle("Confirm objective change and remove current acceptance", isOn: $editor.draft.confirmOutcomeScopeChange)
                        .clickable()
                }
            } else if let report, report.available {
                Text("Save the objective before recording a decision. Done and Reviewed do not accept an outcome.")
                    .font(Theme.Text.meta.prose()).foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                OutcomeReadView(report: report)
                if let next = report.nextOffset {
                    Button("Earlier decisions") { Task { await load(offset: next) } }
                        .clickable()
                }
                if !draftMatches {
                    Text("The outcome changed. Your draft is preserved. Review the current objective and evidence above.").foregroundStyle(Theme.attention)
                    Button("Use current revision, keep my draft") {
                        if let revision = report.card?.revision { editor.draft.outcomeRevision = revision }
                        key = UUID().uuidString
                    }
                    .clickable()
                }
                labelled("Evidence of success", "Required to accept", $model.outcomeEvidence, lines: 2...8)
                Button("Accept outcome") { Task { await decide(accept: true) } }
                    .clickable()
                    .disabled(model.outcomeEvidence.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !draftMatches || hasObjectiveEdits)
                labelled("Reason for revision", "Required to request a revision", $model.outcomeReason, lines: 2...8)
                Button("Request revision") { Task { await decide(accept: false) } }
                    .clickable()
                    .disabled(model.outcomeReason.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !draftMatches || hasObjectiveEdits)
                Text("These decisions change no column and start no work.")
                    .font(Theme.Text.meta.prose()).foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            } else { Text("Outcome information unavailable").foregroundStyle(Theme.attention) }
            if !note.isEmpty { Text(note).foregroundStyle(Theme.attention).fixedSize(horizontal: false, vertical: true) }
        }
        .font(Theme.Text.body.prose())
        .disabled(model.saving)
        .task(id: "\(card.id)-\(card.outcomeRevision)") { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }

    /// One field under its own small label, so a filled box still says what
    /// it is; it wraps to its full text rather than cutting at the edge.
    private func labelled(_ label: String, _ prompt: String, _ text: Binding<String>,
                          lines: ClosedRange<Int>) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(label).font(Theme.Text.meta.prose(.semibold)).foregroundStyle(Theme.dim)
            WrappingField(prompt, text: text, lines: lines)
                .accessibilityLabel(label)
        }
    }

    private var currentRevision: Int {
        max(editor.draft.outcomeRevision,
            client.snapshot.board.cards.first(where: { $0.id == card.id })?.outcomeRevision ?? card.outcomeRevision)
    }

    private func load(offset: Int = 0) async {
        lastFetch = Date()
        let wanted = card.id
        let request = requests.begin(cardId: wanted, revision: currentRevision, offset: offset)
        guard let fresh = await client.outcomeReport(cardId: wanted, offset: request.offset),
              !Task.isCancelled,
              requests.apply(fresh, request: request, currentCardId: wanted,
                             currentRevision: currentRevision) else { return }
        model.applyOutcomeReport(fresh, expectedRevision: max(request.revision, fresh.card?.revision ?? 0))
    }

    private func decide(accept: Bool) async {
        guard !model.saving, draftMatches, !hasObjectiveEdits else { return }
        model.saving = true
        defer { model.saving = false }
        let wanted = card.id
        let submittedRevision = editor.draft.outcomeRevision
        requests.invalidate(cardId: wanted, revision: submittedRevision)
        let reply = await client.outcomeWrite(
            action: accept ? "board_accept_outcome" : "board_request_revision", cardId: wanted,
            fields: ["expected_outcome_revision": String(submittedRevision),
                     "request_key": key, "evidence": accept ? model.outcomeEvidence : model.outcomeReason])
        guard model.applyOutcomeDecision(reply, state: state, expectedRevision: submittedRevision) else { return }
        requests.invalidate(cardId: wanted, revision: editor.draft.outcomeRevision)
        note = reply.detail
        if reply.ok, reply.revision != nil {
            key = UUID().uuidString
            model.outcomeEvidence = ""
            model.outcomeReason = ""
        }
        await client.refresh()
        // A stale refusal retains both text drafts, including evidence.
        await load()
    }
}

struct MacOutcomeProjects: View {
    @ObservedObject var client: DaemonClient
    @State private var root = ""
    @State private var expanded = false
    @State private var report: OutcomeReport?
    @State private var lastFetch = Date.distantPast
    var body: some View {
        DisclosureGroup("Project outcomes · last 30 UTC days", isExpanded: $expanded) {
            Picker("Project", selection: $root) {
                Text("Choose a project").tag("")
                ForEach(client.snapshot.board.projects, id: \.root) { project in
                    Text(project.name).tag(project.root)
                }
            }
            .clickable()
            if let report { OutcomeSummaryView(report: report) }
        }
        .padding(8)
        .task(id: "\(expanded)-\(root)") { await load() }
        .onChange(of: client.snapshot.board) { _, _ in if expanded { Task { await load() } } }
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
