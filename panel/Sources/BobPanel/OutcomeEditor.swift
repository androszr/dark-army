import SwiftUI

struct OutcomeEditor: View {
    @ObservedObject var client: DaemonClient
    @ObservedObject var state: BoardState
    /// The draft, staged files and staging count (`CardEditorState`): a
    /// keystroke publishes this object, not `BoardState`.
    @ObservedObject var editor: CardEditorState
    let card: BoardCard

    init(client: DaemonClient, state: BoardState, card: BoardCard) {
        _client = ObservedObject(wrappedValue: client)
        _state = ObservedObject(wrappedValue: state)
        _editor = ObservedObject(wrappedValue: state.editor)
        self.card = card
    }
    @State private var requests = OutcomeRequestState()
    private var report: OutcomeReport? { requests.report }
    @State private var evidence = ""
    @State private var reason = ""
    @State private var note = ""
    @State private var key = UUID().uuidString
    @State private var lastFetch = Date.distantPast
    private var draftMatches: Bool { editor.draft.outcomeRevision == report?.card?.revision }
    private var hasObjectiveEdits: Bool { editor.draft.outcome != report?.card?.objective }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let report, report.available {
                labelled("Who benefits", "Who benefits", $editor.draft.outcome.beneficiary, lines: 1...4)
                labelled("Intended benefit", "Intended benefit", $editor.draft.outcome.intendedBenefit, lines: 2...8)
                labelled("Success criterion", "Success criterion", $editor.draft.outcome.successCriterion, lines: 2...8)
                labelled("Later check (optional)", "YYYY-MM-DD", $editor.draft.outcome.checkOn, lines: 1...1)
                if report.card?.accepted == true && hasObjectiveEdits {
                    Toggle("Confirm objective change and remove current acceptance", isOn: $editor.draft.confirmOutcomeScopeChange)
                        .clickable()
                }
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
                labelled("Evidence of success", "Required to accept", $evidence, lines: 2...8)
                Button("Accept outcome") { Task { await decide(accept: true) } }
                    .clickable()
                    .disabled(evidence.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !draftMatches || hasObjectiveEdits)
                labelled("Reason for revision", "Required to request a revision", $reason, lines: 2...8)
                Button("Request revision") { Task { await decide(accept: false) } }
                    .clickable()
                    .disabled(reason.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !draftMatches || hasObjectiveEdits)
                Text("These decisions change no column and start no work.")
                    .font(Theme.Text.meta.prose()).foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
            } else { Text("Outcome information unavailable").foregroundStyle(Theme.attention) }
            if !note.isEmpty { Text(note).foregroundStyle(Theme.attention).fixedSize(horizontal: false, vertical: true) }
        }
        .font(Theme.Text.body.prose())
        .disabled(state.outcomeSaving)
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
              !Task.isCancelled, state.editing == wanted,
              requests.apply(fresh, request: request, currentCardId: state.editing ?? "",
                             currentRevision: currentRevision) else { return }
        state.applyOutcomeReport(fresh, cardId: wanted,
                                 expectedRevision: max(request.revision, fresh.card?.revision ?? 0))
    }

    private func decide(accept: Bool) async {
        guard !state.outcomeSaving, draftMatches, !hasObjectiveEdits else { return }
        state.outcomeSaving = true
        defer { state.outcomeSaving = false }
        let wanted = card.id
        let submittedRevision = editor.draft.outcomeRevision
        requests.invalidate(cardId: wanted, revision: submittedRevision)
        let reply = await client.outcomeWrite(
            action: accept ? "board_accept_outcome" : "board_request_revision", cardId: wanted,
            fields: ["expected_outcome_revision": String(submittedRevision),
                     "request_key": key, "evidence": accept ? evidence : reason])
        guard state.applyOutcomeDecision(reply, cardId: wanted, expectedRevision: submittedRevision) else { return }
        requests.invalidate(cardId: wanted, revision: editor.draft.outcomeRevision)
        note = reply.detail
        if reply.ok, reply.revision != nil {
            key = UUID().uuidString
            evidence = ""
            reason = ""
        }
        await client.refresh()
        // A stale refusal retains both text drafts, including evidence.
        guard state.editing == wanted else { return }
        await load()
    }
}

/// One project's outcomes, in the pop-up under its line's three dots.
struct MacOutcomeProjects: View {
    @ObservedObject var client: DaemonClient
    let project: String
    let root: String
    @State private var report: OutcomeReport?
    @State private var read = false
    @State private var lastFetch = Date.distantPast

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("\(project) \u{00B7} outcomes")
                .lookFont(.body, .semibold)
                .foregroundStyle(Look.text)
            Text("The last 30 UTC days")
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
            if let report {
                OutcomeSummaryView(report: report)
            } else if read {
                Text("The outcomes could not be read.")
                    .lookFont(.detail)
                    .foregroundStyle(Look.warning)
            } else {
                LookLoading("Reading the outcomes")
            }
        }
        .padding(14)
        .frame(width: 360, alignment: .leading)
        .task(id: root) { await load() }
        .onChange(of: client.snapshot.board) { _, _ in Task { await load() } }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }

    private func load() async {
        lastFetch = Date()
        let wanted = root
        let fresh = await client.outcomeReport(root: wanted)
        guard !Task.isCancelled, root == wanted else { return }
        report = fresh ?? report
        read = true
    }
}
