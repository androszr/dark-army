import SwiftUI

/// One plan opened on the phone: the title (drawn in the body — a bar title
/// cannot wrap), its project and day, `status · area` where the plan states
/// them, then the text through the same renderer the scout reader uses. The
/// text is fetched when this screen appears and at no other time — never on
/// the poll, the background refresh or the widget. Where the plan belongs to
/// a card on the board the phone already holds, a CARD button opens that
/// card's screen — `PhoneInbox.sheet(for:snapshot:)`'s rule, resolved at the
/// draw, so a card no longer on the board draws no button at all.
///
/// Where the card is on the board it is read once more for the plan's digest,
/// and the bar offers *Approve and start* or *Approve the plan*, held with
/// Undo like every card verb. A plan with no card has no bar.
@MainActor
struct PlanReaderView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var presses = LookPresses.shared
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    let row: PlanRow

    @State private var fetch: Fetched<PlanBody>

    /// `body` is handed for a picture; a plan in hand is never read again.
    init(client: PhoneClient, row: PlanRow, body: PlanBody? = nil) {
        self.client = client
        self.row = row
        _fetch = State(initialValue: body.map { Fetched(state: .shown($0, old: nil)) }
                       ?? Fetched())
    }
    private var plan: PlanBody? { fetch.value }
    /// The card's own read, for what an approval echoes back.
    @State private var full: CardFull?
    @State private var fullFailed = false
    /// Why Face ID or the Mac did not take the press.
    @State private var refused = ""

    private var title: String {
        if let plan, !plan.title.isEmpty { return plan.title }
        return row.displayTitle
    }

    private var headerLine: String {
        guard let plan else { return row.headerLine }
        var fields = row
        fields.status = plan.status
        fields.area = plan.area
        return fields.headerLine
    }

    /// The card this plan belongs to, only while it is on the board.
    private var card: BoardCard? {
        guard !row.cardId.isEmpty else { return nil }
        return client.snapshot.board.cards.first(where: { $0.id == row.cardId })
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                Text(title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !row.metaLine.isEmpty {
                    Text(row.metaLine)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !headerLine.isEmpty {
                    Text(headerLine)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let card {
                    LookRow(symbol: "square.stack.fill", title: card.title, detail: "Open the card") {
                        sheets.show(.card(card))
                    }
                    .accessibilityLabel("Open the card \(card.title)")
                }
                content
                Text(plan.map { $0.path.isEmpty ? row.path : $0.path } ?? row.path)
                    .font(Theme.mono(12))
                    .foregroundStyle(Look.subtle)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, Look.Size.edge)
            .padding(.vertical, Look.Size.gap)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { dismiss() }, title: "Plan") },
                  bottom: { approvalBar })
        .toolbar(.hidden, for: .navigationBar)
        .decryptSurface("PlanReaderView")
        .task { await load() }
        .task(id: card?.id) { await loadCard() }
        .onChange(of: client.queueNote(for: card?.id ?? ""), initial: true) { _, queued in
            noteArrived(queued)
        }
    }

    /// The Mac's words about a refused approval or Start, drawn once.
    private func noteArrived(_ queued: QueueNote?) {
        guard let queued, let id = card?.id else { return }
        refused = queued.text
        client.readQueueNote(for: id)
    }

    @ViewBuilder
    private var approvalBar: some View {
        if let card {
            LookActionBar(state: barState(card))
        }
    }

    private func barState(_ card: BoardCard) -> LookBarState {
        if let press = CardPress.held(card: card.id) {
            let verb = CardPress.verb(of: press)
            return .holding(words: verb.map(CardVerbWords.held) ?? press.words,
                            since: press.since) {
                PhoneAnalytics.shared.undoPressed(verb)
                CardPress.undo(card: card.id)
            }
        }
        if !refused.isEmpty {
            return .refused(words: "Not done", detail: refused,
                            verb: LookVerb(id: "dismiss", title: "Close", role: .plain) {
                                refused = ""
                            })
        }
        if let mark = client.queueMark(for: card.id) {
            return .waiting(words: Receipt.spoken(mark: mark))
        }
        if fullFailed {
            return .refused(words: "The card could not be read",
                            retry: LookVerb(id: "retry", title: "Try again",
                                            symbol: "arrow.clockwise", role: .main) {
                                Task { await loadCard() }
                            })
        }
        guard let full else { return .waiting(words: "Reading the card\u{2026}") }
        let document = full.plan
        guard client.snapshot.board.planApprovalSupported, document.available,
              !document.digest.isEmpty else {
            return .waiting(words: document.reason.isEmpty
                            ? "This plan cannot be approved from here" : document.reason)
        }
        // The digest is the card read's. It is offered only while that read
        // holds the very text on screen.
        guard let plan else {
            if case .failed = fetch.state { return .waiting(words: "The plan could not be read") }
            if fetch.state == .empty { return .waiting(words: "The plan is empty") }
            return .waiting(words: "Reading the plan\u{2026}")
        }
        guard PlanShown.matches(body: plan.body, planText: document.text) else {
            return .refused(words: "The plan changed",
                            retry: LookVerb(id: "reload", title: "Read it again",
                                            symbol: "arrow.clockwise", role: .main) {
                                Task { await reload() }
                            })
        }
        let status = PlanApprovalStatus.decide(approved: card.planApproved,
                                               digest: document.digest,
                                               approvedAt: card.planApprovedAt)
        guard status.offersButton else { return .waiting(words: status.sentence) }
        let approve = LookVerb(id: "approve", title: CardVerbWords.title(.approve),
                               symbol: CardVerbWords.symbol(.approve), role: .main) {
            press(.approve, card: card, document: document)
        }
        guard PhoneCardSwipe.canStart(card: card,
                                      dispatchEnabled: client.snapshot.board.dispatchEnabled)
        else { return .verbs(main: approve) }
        return .verbs(main: LookVerb(id: "approveStart", title: CardVerbWords.title(.approveStart),
                                     symbol: CardVerbWords.symbol(.approveStart), role: .main) {
            press(.approveStart, card: card, document: document)
        }, second: LookVerb(id: "approve", title: CardVerbWords.title(.approve), symbol: nil,
                            role: .plain) {
            press(.approve, card: card, document: document)
        })
    }

    /// Approve, then Start where asked, in that order through the card's
    /// queue. Held with Undo; the closure carries only the fields.
    private func press(_ verb: CardVerb, card: BoardCard, document: CardPlan) {
        PhoneAnalytics.shared.cardVerbPressed(
            verb, from: "plan_page",
            state: CardStateRule.read(card, facts: CardStateFacts(),
                                      now: client.snapshot.generatedAt).kind)
        let client = client, id = card.id, why = $refused
        let fields = ["card_id": id, "plan_path": document.path,
                      "plan_digest": document.digest]
        Task {
            let held = await CardPress.hold(verb, card: id, title: card.title, client: client) {
                let approved = client.enqueueHeld(action: PhoneActions.boardApprovePlan,
                                                  fields: fields, scope: id)
                if !approved.ok {
                    why.wrappedValue = approved.detail
                } else if verb == .approveStart {
                    let started = client.enqueueHeld(action: PhoneActions.boardDispatch,
                                                     fields: ["card_id": id], scope: id)
                    if !started.ok { why.wrappedValue = started.detail }
                }
            }
            if !held { refused = ReceiptLedger.faceNeededLine }
        }
    }

    private var content: some View {
        FetchedPage(
            thing: "The plan", state: fetch,
            empty: LookEmptyPage(symbol: "doc.text", title: "An empty plan",
                                 detail: "There is nothing written in it."),
            retry: { fetch.retrying(); Task { await load() } }) { plan in
                LookProse(plan.body)
            }
    }

    /// Both reads again, so the text and the digest are of one moment.
    private func reload() async {
        fetch.reset()
        full = nil
        await load()
        await loadCard()
    }

    private func loadCard() async {
        guard let id = card?.id else { return }
        fullFailed = false
        let answer = await client.fetchCard(id, thread: false)
        guard id == card?.id else { return }
        full = answer
        fullFailed = answer == nil
    }

    private func load() async {
        // A refused or failed read may be retried when the view comes back;
        // only a plan already in hand is kept.
        guard fetch.value == nil else { return }
        if fetch.state != .loading { fetch.reset() }
        let requested = row.path
        let fetched = await client.planBody(path: requested)
        guard let outcome = PlansLoad.apply(requested: requested,
                                            current: row.path,
                                            fetched: fetched)
        else { return }
        let good = fetched?.available == true
        fetch.take(good ? outcome.value : nil, reason: good ? "" : outcome.detail,
                   isEmpty: { $0.body.isEmpty })
    }
}
