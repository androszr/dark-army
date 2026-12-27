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
         card: BoardCard, part: Part, shown: OutcomeReport? = nil) {
        _client = ObservedObject(wrappedValue: client)
        _state = ObservedObject(wrappedValue: state)
        _editor = ObservedObject(wrappedValue: model.editor)
        _model = ObservedObject(wrappedValue: model)
        self.card = card
        self.part = part
        // A report already read, for a picture.
        var requests = OutcomeRequestState()
        if let shown {
            let request = requests.begin(cardId: card.id, revision: card.outcomeRevision)
            requests.apply(shown, request: request, currentCardId: card.id,
                           currentRevision: card.outcomeRevision)
        }
        _requests = State(initialValue: requests)
    }
    @State private var requests: OutcomeRequestState
    private var report: OutcomeReport? { requests.report }
    @State private var note = ""
    /// Not quite was pressed: it needs words.
    @State private var refusing = false
    @State private var history = false
    @FocusState private var noting: Bool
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
            } else if let report, report.available, report.card != nil {
                reading(report)
            } else { CardLine("Outcome information unavailable", ink: Look.warning) }
            if !note.isEmpty { Text(note).foregroundStyle(Theme.attention).fixedSize(horizontal: false, vertical: true) }
        }
        .font(Theme.Text.body.prose())
        .disabled(model.saving)
        .task(id: "\(card.id)-\(card.outcomeRevision)") { await load() }
        .onChange(of: client.snapshot.generatedAt) { _, _ in
            if Date().timeIntervalSince(lastFetch) >= 30 { Task { await load() } }
        }
    }

    // MARK: - Is this what you wanted?

    /// What was wanted beside what was shown, one note, and the two answers.
    @ViewBuilder
    private func reading(_ report: OutcomeReport) -> some View {
        let objective = report.card?.objective ?? OutcomeObjective()
        CardFact("Wanted") {
            CardLine(Self.wanted(objective), ink: Look.text)
        }
        CardFact("Shown") {
            CardLine(Self.shown(report), ink: Look.text)
        }
        if report.card?.accepted == true {
            LookTag(words: "Accepted", symbol: "checkmark", tone: .good)
        }
        if hasObjectiveEdits {
            CardLine("Save the card first: what is wanted was edited and not saved.",
                     ink: Look.warning)
        }
        if !draftMatches {
            LookBanner(tone: .warning, title: "This changed while you wrote",
                       detail: "Your note is kept. Read what is wanted and shown above again.",
                       verb: LookVerb(id: "use-current", title: "Go on with this one",
                                      role: .plain) {
                           if let revision = report.card?.revision {
                               editor.draft.outcomeRevision = revision
                           }
                           key = UUID().uuidString
                       })
        }
        TextField("", text: $model.outcomeNote,
                  prompt: Text(refusing ? "What is not right yet?" : "A note (optional)")
                    .foregroundStyle(Look.muted), axis: .vertical)
            .lineLimit(1...6)
            .focused($noting)
            .modifier(CardBox(on: noting))
            .accessibilityLabel(refusing ? "What is not right yet?" : "A note")
        HStack(spacing: 8) {
            if refusing {
                LookVerbButton(verb: LookVerb(id: "not-quite", title: "Not quite",
                                              role: .outlined) {
                    Task { await decide(accept: false) }
                })
                .disabled(!Self.mayRefuse(model.outcomeNote) || blocked)
                LookVerbButton(verb: LookVerb(id: "cancel", title: "Cancel", role: .quiet) {
                    refusing = false
                })
            } else {
                LookVerbButton(verb: LookVerb(id: "refusing", title: "Not quite\u{2026}",
                                              role: .plain) {
                    refusing = true
                    noting = true
                })
                .disabled(blocked)
                LookVerbButton(verb: LookVerb(id: "yes", title: "Yes", symbol: "checkmark",
                                              role: .outlined) {
                    Task { await decide(accept: true) }
                })
                .disabled(blocked)
            }
        }
        CardLine("Accepting or asking for changes moves no card and starts no work.",
                 style: .fine)
        CardFold("Earlier decisions and figures", open: $history) {
            VStack(alignment: .leading, spacing: 8) {
                OutcomeReadView(report: report)
                if let next = report.nextOffset {
                    LookVerbButton(verb: LookVerb(id: "earlier", title: "Earlier decisions",
                                                  role: .plain) {
                        Task { await load(offset: next) }
                    })
                }
            }
        }
    }

    private var blocked: Bool { !draftMatches || hasObjectiveEdits }

    /// The daemon refuses an empty note, so a bare Yes says so in words.
    static let acceptedWithoutNote = "Accepted on the Mac, without a note."

    static func acceptNote(_ typed: String) -> String {
        typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? acceptedWithoutNote : typed
    }

    static func mayRefuse(_ typed: String) -> Bool {
        !typed.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    static func wanted(_ objective: OutcomeObjective) -> String {
        let words = objective.successCriterion.isEmpty ? objective.intendedBenefit
            : objective.successCriterion
        return words.isEmpty ? "Not stated" : words
    }

    /// The newest evidence anybody recorded.
    static func shown(_ report: OutcomeReport) -> String {
        report.events.filter { !$0.evidence.isEmpty }.max { $0.ts < $1.ts }?.evidence
            ?? "Nothing recorded yet"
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
                     "request_key": key, "evidence": accept ? Self.acceptNote(model.outcomeNote) : model.outcomeNote])
        guard model.applyOutcomeDecision(reply, state: state, expectedRevision: submittedRevision) else { return }
        requests.invalidate(cardId: wanted, revision: editor.draft.outcomeRevision)
        note = reply.detail
        if reply.ok, reply.revision != nil {
            key = UUID().uuidString
            model.outcomeNote = ""
            refusing = false
        }
        await client.refresh()
        // A stale refusal retains both text drafts, including evidence.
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
