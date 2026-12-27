import SwiftUI
import UIKit

/// Quick decisions: one card at a time, swiped like pages, the report over a
/// bar that stays. A press is held five seconds with Undo and then queued
/// through `client.enqueueHeld` under the card's scope, so its receipt, mark
/// and refusal read as they do on the Board. Skip sends nothing. Which cards
/// and verbs: `QuickDecisions.swift`; the place and the tally:
/// `DecisionWalk.swift`.
struct QuickDecisionsView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize
    @ObservedObject var client: PhoneClient
    @ObservedObject private var presses = CardPress.presses
    @StateObject private var sends = DecisionSends()
    @State private var walk: DecisionWalk
    /// Every card this walk has shown, as last listed, so one the Board
    /// dropped can still be drawn, undone or brought back.
    @State private var shown: [String: QuickDecisions.Item]
    /// The newest press tried per card, whatever came of it: what a refusal
    /// is about and what Try again repeats.
    @State private var tried: [String: DecisionPress] = [:]
    /// The press behind each counted card.
    @State private var counted: [String: DecisionPress] = [:]
    @State private var ticked: [String: Set<Int>] = [:]
    @State private var flipped: [String: Set<String>] = [:]
    @State private var fulls: [String: CardFull]
    @State private var records: [String: WorkRecord] = [:]
    @State private var pressing = false
    @State private var openedAt = Date()
    /// The walk as last drawn, held by reference: it is read once the page has
    /// been taken down, when its own state no longer is.
    @State private var soFar = WalkSoFar()

    /// The card whose plan is approved as the page appears: a test's way to a
    /// press that lives in a closed menu.
    private let approving: String?

    init(client: PhoneClient, fulls: [String: CardFull] = [:], approving: String? = nil) {
        self.client = client
        self.approving = approving
        _fulls = State(initialValue: fulls)
        let items = Self.items(client.snapshot)
        var walk = DecisionWalk()
        walk.sync(items.map(\.id))
        _walk = State(initialValue: walk)
        _shown = State(initialValue: Dictionary(items.map { ($0.id, $0) },
                                                uniquingKeysWith: { first, _ in first }))
    }

    private static func items(_ snapshot: Snapshot) -> [QuickDecisions.Item] {
        let ids = Set(snapshot.decisionItems.compactMap { $0.cardId.isEmpty ? nil : $0.cardId })
        return QuickDecisions.items(board: snapshot.board, needsYouIds: ids)
    }

    var body: some View {
        let listed = Self.items(client.snapshot)
        let refused = walk.ids.filter { refusalWords($0) != nil }
        let drawn = walk.finished ? refused : refused.filter { $0 == walk.current }
        return VStack(spacing: 0) {
            LookTopBar(lead: .back { dismiss() }, title: QuickDecisions.title,
                       detail: walk.counter.isEmpty ? nil : walk.counter,
                       menu: menuVerbs)
            content
            if let item = current {
                bar(item)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Look.canvas)
        .navigationTitle("Decide")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
        .background(PageLeftWatcher { [soFar, openedAt] in
            Self.closed(soFar.walk, since: openedAt)
        })
        .onChange(of: walk, initial: true) { _, walk in soFar.walk = walk }
        .decryptSurface("QuickDecisionsView")
        .onAppear { PhoneAnalytics.shared.pushOverlay("quick_decisions") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("quick_decisions") }
        .onChange(of: listed, initial: true) { _, items in
            for item in items { shown[item.id] = item }
            walk.sync(items.map(\.id))
            reconcile()
        }
        .onChange(of: presses.current) { _, _ in reconcile() }
        .onChange(of: client.receipts.receipts.map(\.id)) { _, _ in reconcile() }
        .onAppear {
            reconcile()
            if let id = approving, tried[id] == nil, let item = entry(id),
               let plan = fulls[id]?.plan {
                approve(item, plan)
            }
        }
        .onChange(of: sends.stamp) { _, _ in
            // The next card comes once this one's press has gone.
            guard let sent = sends.last, sent.ok, sent.action != PhoneActions.boardApprovePlan,
                  walk.current == sent.card else { return }
            walk.show(walk.next(after: sent.card))
        }
        .onChange(of: refused) { before, ids in
            // A refusal is taken once: a Skip after it stands, whatever
            // another card's refusal does to this list.
            for id in ids where !before.contains(id) && tried[id]?.verb != .approve {
                walk.takeBack(id)
                counted[id] = nil
            }
        }
        // The Mac's words are on this screen: the press is no longer unsent.
        .onChange(of: drawn) { _, ids in
            for id in ids { client.readQueueNote(for: id) }
        }
    }

    private var current: QuickDecisions.Item? {
        walk.current.flatMap(entry)
    }

    /// The card as listed now; as last listed once the Board has dropped it.
    private func entry(_ id: String) -> QuickDecisions.Item? {
        Self.items(client.snapshot).first { $0.id == id } ?? shown[id]
    }

    /// A counted card stays counted only while its press is held or has a
    /// receipt (Undo on the card screen leaves neither), and while the Board
    /// offers no other verb for it.
    private func reconcile() {
        let listed = Self.items(client.snapshot)
        for id in walk.ids where CardPress.held(card: id) == nil {
            let offered = listed.first { $0.id == id }.map { Self.cardVerb($0.verb) }
            if let press = counted[id],
               receipt(id, press) == nil || (offered != nil && offered != press.verb) {
                walk.takeBack(id)
                counted[id] = nil
            }
            // Another verb now: the old refusal's Try again would not be a retry.
            if let offered, let press = tried[id], press.verb != .approve, press.verb != offered {
                tried[id] = nil
                sends.forget(id)
            }
        }
    }

    private func live(_ item: QuickDecisions.Item) -> BoardCard {
        client.snapshot.board.cards.first { $0.id == item.id } ?? item.card
    }

    @ViewBuilder
    private var content: some View {
        if walk.ids.isEmpty {
            LookEmptyPage(symbol: "tray", title: QuickDecisions.emptyTitle,
                          detail: QuickDecisions.emptyLine)
        } else if walk.finished {
            endPage
        } else {
            TabView(selection: Binding(
                get: { walk.current ?? "" },
                set: { if !$0.isEmpty { walk.show($0) } })) {
                ForEach(walk.ids, id: \.self) { id in
                    if let item = entry(id) {
                        DecisionPage(
                            client: client, item: item, card: live(item),
                            ticked: Binding(get: { ticked[id] ?? [] },
                                            set: { ticked[id] = $0 }),
                            flipped: Binding(get: { flipped[id] ?? [] },
                                             set: { flipped[id] = $0 }),
                            full: Binding(get: { fulls[id] }, set: { fulls[id] = $0 }),
                            record: Binding(get: { records[id] }, set: { records[id] = $0 }))
                            .tag(id)
                    }
                }
            }
            .tabViewStyle(.page(indexDisplayMode: .never))
        }
    }

    private var endPage: some View {
        let waiting = walk.ids.filter(waitsForMac).count
        let refused = walk.ids.filter { refusalWords($0) != nil }
        var detail = walk.tally
        if waiting > 0 { detail += "\n" + QuickDecisions.waitingLine(waiting) }
        return ScrollView {
            VStack(spacing: Look.Size.gap) {
                LookEmptyPage(symbol: walk.left == 0 ? "checkmark.circle.fill" : "circle.dashed",
                              title: QuickDecisions.endTitle(left: walk.left),
                              detail: detail,
                              verb: LookVerb(id: "done", title: QuickDecisions.doneLabel,
                                             role: .main) { dismiss() })
                    .padding(.top, 60)
                if !refused.isEmpty {
                    LookCard {
                        VStack(spacing: 0) {
                            ForEach(refused, id: \.self) { id in
                                LookRow(symbol: "exclamationmark.triangle.fill",
                                        title: entry(id).map { title(live($0)) } ?? "Card",
                                        detail: refusalWords(id) ?? "",
                                        opens: { walk.show(id) }, tone: .warning)
                            }
                        }
                    }
                    .padding(.horizontal, Look.Size.edge)
                }
            }
            .padding(.bottom, Look.Size.edge)
        }
    }

    private func title(_ card: BoardCard) -> String {
        card.title.isEmpty ? "Untitled card" : card.title
    }

    private var menuVerbs: [LookVerb] {
        guard let item = current else { return [] }
        let card = live(item)
        let openSpoken = "Open the card \(card.title)"
        var out = [LookVerb(id: "open", title: QuickDecisions.openCardLabel,
                            symbol: "rectangle.stack", role: .plain,
                            spoken: openSpoken) {
            sheets.show(.card(card))
        }]
        if item.verb == .start, let plan = fulls[item.id]?.plan,
           QuickDecisions.approveOffered(
               supported: client.snapshot.board.planApprovalSupported,
               planDigest: plan.digest, approved: card.planApproved) {
            out.append(LookVerb(id: "approve", title: "Approve this plan",
                                symbol: CardVerbWords.symbol(.approve), role: .plain) {
                approve(item, plan)
            })
        }
        if let before = walk.previous(before: item.id) {
            out.append(LookVerb(id: "previous", title: "Previous card", symbol: "arrow.left",
                                role: .plain) { walk.show(before) })
        }
        if let after = walk.next(after: item.id) {
            out.append(LookVerb(id: "next", title: "Next card", symbol: "arrow.right",
                                role: .plain) { walk.show(after) })
        }
        return out
    }

    // MARK: The bar

    private static func cardVerb(_ verb: QuickDecisions.Verb) -> CardVerb {
        switch verb {
        case .reviewMerge: return .reviewMerge
        case .fix: return .fix
        case .start: return .start
        }
    }

    private static func outcome(_ verb: QuickDecisions.Verb) -> DecisionWalk.Outcome {
        switch verb {
        case .reviewMerge: return .merged
        case .fix: return .fixed
        case .start: return .started
        }
    }

    private static func sentWords(_ outcome: DecisionWalk.Outcome) -> String {
        switch outcome {
        case .merged: return "Sent to merge"
        case .fixed: return "Sent to be fixed"
        case .started: return "Start sent"
        case .skipped: return "Skipped"
        }
    }

    @ViewBuilder
    private func bar(_ item: QuickDecisions.Item) -> some View {
        let card = live(item)
        if let press = CardPress.held(card: item.id), let verb = CardPress.verb(of: press) {
            LookActionBar(state: .holding(words: CardVerbWords.held(verb), since: press.since) {
                undo(item.id, verb)
            })
        } else if let why = refusalWords(item.id) {
            let approving = tried[item.id]?.verb == .approve
            LookActionBar(state: .refused(
                words: approving ? "Not approved"
                    : item.verb == .start ? "Not started" : "Not done",
                retry: retryVerb(item), detail: why, verb: skipVerb(item)))
        } else if let mark = client.queueMark(for: item.id) {
            LookActionBar(state: .waiting(words: Receipt.spoken(mark: mark),
                                          verb: onward(item)))
        } else if let outcome = walk.outcomes[item.id], outcome != .skipped {
            LookActionBar(state: .waiting(words: Self.sentWords(outcome), symbol: "checkmark",
                                          verb: onward(item)))
        } else {
            LookBarShell {
                AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize) {
                    LookVerbButton(verb: skipVerb(item))
                        .lookProbe("decide-skip")
                    LookVerbButton(verb: mainVerb(item, card: card), wide: true)
                        .lookProbe("decide-main")
                }
            }
        }
    }

    private func mainVerb(_ item: QuickDecisions.Item, card: BoardCard) -> LookVerb {
        let verb = Self.cardVerb(item.verb)
        return LookVerb(id: verb.rawValue, title: CardVerbWords.title(verb),
                        symbol: CardVerbWords.symbol(verb), role: .main,
                        spoken: QuickDecisions.spoken(item.verb)) { press(item) }
    }

    private func retryVerb(_ item: QuickDecisions.Item) -> LookVerb {
        let approving = tried[item.id]?.verb == .approve
        return LookVerb(id: "retry", title: "Try again", symbol: "arrow.clockwise",
                        role: .main) {
            if approving, let plan = fulls[item.id]?.plan {
                approve(item, plan)
            } else {
                press(item)
            }
        }
    }

    private func skipVerb(_ item: QuickDecisions.Item) -> LookVerb {
        LookVerb(id: "skip", title: QuickDecisions.skipLabel, role: .plain,
                 spoken: QuickDecisions.skipSpoken) {
            if walk.outcomes[item.id] == nil { walk.decide(item.id, .skipped) }
            walk.show(walk.next(after: item.id))
        }
    }

    private func onward(_ item: QuickDecisions.Item) -> LookVerb {
        LookVerb(id: "onward", title: walk.next(after: item.id) == nil ? "Finish" : "Next card",
                 role: .plain) { walk.show(walk.next(after: item.id)) }
    }

    // MARK: The presses

    /// The fields come from the card as last listed, never the live record: a
    /// kept card whose plan was cleared since must not send `skip_plan_gate`
    /// from a button that said Start.
    private func press(_ item: QuickDecisions.Item) {
        let card = item.card
        let wire = QuickDecisions.send(item.verb, card: card)
        hold(Self.cardVerb(item.verb), card: card, action: wire.action, fields: wire.fields,
             outcome: Self.outcome(item.verb))
    }

    private func approve(_ item: QuickDecisions.Item, _ plan: CardPlan) {
        let card = live(item)
        let fields = QuickDecisions.approveFields(card: card, planPath: plan.path,
                                                  planDigest: plan.digest)
        hold(.approve, card: card, action: PhoneActions.boardApprovePlan, fields: fields,
             outcome: nil)
    }

    /// Held five seconds, then queued. The held closure carries the fields
    /// read at the tap and the client, never anything of this page: it runs
    /// after the page is gone.
    private func hold(_ verb: CardVerb, card: BoardCard, action: String,
                      fields: [String: String], outcome: DecisionWalk.Outcome?) {
        guard !pressing else { return }
        pressing = true
        PhoneAnalytics.shared.cardVerbPressed(verb, from: "decide",
                                              state: client.boardReading(card).kind)
        let at = Date().timeIntervalSince1970
        let id = card.id, title = card.title, client = client, outbound = sends
        sends.forget(id)
        let attempt = DecisionPress(action: action, at: at, verb: verb)
        tried[id] = attempt
        Task {
            let ok = await CardPress.hold(verb, card: id, title: title, client: client) {
                let result = client.enqueueHeld(action: action, fields: fields, scope: id)
                outbound.sent(id, action: action, result: result)
            }
            pressing = false
            guard ok else {
                outbound.refuse(id, ReceiptLedger.faceNeededLine)
                return
            }
            if let outcome {
                counted[id] = attempt
                walk.decide(id, outcome)
            }
        }
    }

    private func undo(_ id: String, _ verb: CardVerb) {
        PhoneAnalytics.shared.undoPressed(verb)
        CardPress.undo(card: id)
        if tried[id]?.verb == verb { tried[id] = nil }
        guard counted[id]?.verb == verb else { return }
        counted[id] = nil
        walk.takeBack(id)
    }

    /// The Mac's (or the phone's) words for this walk's newest press of this
    /// card, by action too: the same card can be refused from the Board.
    private func refusalWords(_ id: String) -> String? {
        guard CardPress.held(card: id) == nil else { return nil }
        if let words = sends.refusals[id] { return words }
        guard let press = tried[id],
              let newest = receipt(id, press),
              DecisionWalk.refused(state: newest.state.rawValue, words: newest.lastError,
                                   unconfirmed: ReceiptLedger.stuckLine)
        else { return nil }
        return newest.lastError
    }

    private func receipt(_ id: String, _ press: DecisionPress) -> Receipt? {
        client.receipts.receipts
            .filter { $0.scope == id && $0.action == press.action && $0.createdAt >= press.at }
            .max { $0.createdAt < $1.createdAt }
    }

    private func waitsForMac(_ id: String) -> Bool {
        guard let outcome = walk.outcomes[id], outcome != .skipped else { return false }
        if CardPress.held(card: id) != nil { return true }
        guard let press = counted[id], let newest = receipt(id, press) else { return false }
        return [.queued, .sending, .sent].contains(newest.state)
    }

    private static func closed(_ walk: DecisionWalk, since openedAt: Date) {
        PhoneAnalytics.shared.decisionsClosed(
            merged: walk.count(.merged), fixed: walk.count(.fixed),
            started: walk.count(.started), skipped: walk.count(.skipped),
            left: walk.left, seconds: Date().timeIntervalSince(openedAt))
    }
}

/// One press of this walk, to find its receipt by.
private struct DecisionPress {
    let action: String
    let at: Double
    let verb: CardVerb
}

/// What became of the held presses. The held closure writes here, so it needs
/// nothing of the page.
@MainActor
final class DecisionSends: ObservableObject {
    struct Sent {
        let card: String
        let action: String
        let ok: Bool
    }

    @Published private(set) var stamp = 0
    private(set) var last: Sent?
    /// A press the phone turned down before any receipt, by card id.
    @Published private(set) var refusals: [String: String] = [:]

    func sent(_ card: String, action: String, result: PhoneActionResult) {
        if !result.ok { refusals[card] = result.detail }
        last = Sent(card: card, action: action, ok: result.ok)
        stamp += 1
    }

    func refuse(_ card: String, _ words: String) { refusals[card] = words }

    func forget(_ card: String) { refusals[card] = nil }
}

/// What `phone_decisions_closed` counts.
private final class WalkSoFar {
    var walk = DecisionWalk()
}

/// Tells when the page under it is popped for good, not merely covered or left
/// behind a tab. SwiftUI takes a page down only then; a popped page's child
/// controller is not told it disappeared.
struct PageLeftWatcher: UIViewControllerRepresentable {
    let left: () -> Void

    final class Watcher: UIViewController {
        var left: (() -> Void)?
    }

    func makeUIViewController(context: Context) -> Watcher { Watcher() }

    func updateUIViewController(_ watcher: Watcher, context: Context) {
        watcher.left = left
    }

    static func dismantleUIViewController(_ watcher: Watcher, coordinator: ()) {
        watcher.left?()
        watcher.left = nil
    }
}

/// One card: its state, its report and what is left to check. Reads the plan
/// and the work record by the two existing reads when the page appears, and
/// never on the poll; a read that fails leaves its part out.
private struct DecisionPage: View {
    @ObservedObject var client: PhoneClient
    let item: QuickDecisions.Item
    let card: BoardCard
    @Binding var ticked: Set<Int>
    @Binding var flipped: Set<String>
    @Binding var full: CardFull?
    @Binding var record: WorkRecord?
    @State private var planDetail = false

    private static let planRow = "plan"

    private var report: WorkReport.Parsed? {
        guard !card.sessionId.isEmpty else { return nil }
        return client.snapshot.agents.all.first { $0.sessionId == card.sessionId }?.workReport
    }

    private var planText: String? {
        if let full, full.plan.available, !full.plan.text.isEmpty { return full.plan.text }
        return client.cardCache.planText(card.id)
    }

    private var digest: QuickDecisions.Digest {
        QuickDecisions.digest(card: card, report: report, record: record, planText: planText)
    }

    private var stopped: Bool {
        item.verb == .fix || card.reviewVerdict == "STOP"
            || ["conflict", "checks_failed", "blocked"].contains(card.mergeState)
    }

    var body: some View {
        let digest = digest
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ClockReader(clock: client.clock) {
                    TimelineView(.periodic(from: .now, by: 5)) { context in
                        if MacSilent.now(client, at: context.date) {
                            MacSilentCard(client: client)
                        }
                    }
                }
                head(digest)
                if stopped { warning(digest) }
                checks(digest)
                rows(digest)
                Color.clear
                    .frame(height: 1)
                    .lookProbe("decide-end")
                    .accessibilityHidden(true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task(id: card.id) { await load() }
    }

    private func head(_ digest: QuickDecisions.Digest) -> some View {
        var facts = [card.project]
        let face = client.boardFace(card, lead: false)?.slug ?? card.leadFace
        if !face.isEmpty { facts.append(face.prefix(1).uppercased() + face.dropFirst()) }
        if let seconds = card.runFigures?.activeSeconds, seconds >= 60 {
            facts.append("\(seconds / 60) min")
        }
        let line = facts.filter { !$0.isEmpty }.joined(separator: " · ")
        return LookCard {
            VStack(alignment: .leading, spacing: 8) {
                CardStateChip(client.boardReading(card))
                Text(card.title.isEmpty ? "Untitled card" : card.title)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !line.isEmpty {
                    Text(line)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if !digest.headline.isEmpty {
                    Text(digest.headline)
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if digest.isEmpty {
                    Text(QuickDecisions.nothingYet)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    /// A stopped merge or review stands open.
    @ViewBuilder
    private func warning(_ digest: QuickDecisions.Digest) -> some View {
        if let review = digest.sections.first(where: { $0.kind == .review }) {
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    LookTag(words: review.title, symbol: "exclamationmark.triangle.fill",
                            tone: .warning)
                    lines(review.lines, ink: Look.text)
                }
            }
        }
    }

    /// The Unchecked and Manual check lines, as rows to tick. The ticks stay
    /// on the screen and send nothing.
    @ViewBuilder
    private func checks(_ digest: QuickDecisions.Digest) -> some View {
        let all = digest.sections.filter { $0.kind == .unchecked || $0.kind == .manualCheck }
            .flatMap(\.lines)
        let notes = all.filter {
            $0.hasPrefix("Why not automated") || $0 == WorkReport.nothingUnchecked
        }
        let text = all.filter { !notes.contains($0) && $0 != "A check is waiting for a person." }
            .joined(separator: "\n")
        let steps = CardCheckRule.steps(text)
        if !steps.isEmpty || !notes.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 8) {
                    Text(QuickDecisions.checkTitle)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    CardCheckSteps(steps: steps, ticked: $ticked)
                    lines(notes, ink: Look.muted)
                }
            }
        }
    }

    private func lines(_ lines: [String], ink: LookColor) -> some View {
        ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
            Text(line)
                .lookFont(.detail)
                .foregroundStyle(ink)
                .fixedSize(horizontal: false, vertical: true)
                .textSelection(.enabled)
        }
    }

    private func folded(_ digest: QuickDecisions.Digest) -> [QuickDecisions.Section] {
        digest.sections.filter {
            $0.kind != .unchecked && $0.kind != .manualCheck && !(stopped && $0.kind == .review)
        }
    }

    @ViewBuilder
    private func rows(_ digest: QuickDecisions.Digest) -> some View {
        let sections = folded(digest)
        let planned = item.group == .backlog
        if planned || !sections.isEmpty {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    if planned {
                        let open = flipped.contains(Self.planRow)
                        LookRow(symbol: "doc.text", title: "The plan",
                                detail: planText == nil ? "Fetching it from your Mac" : "Read it here",
                                opens: { toggle(Self.planRow) })
                            .accessibilityValue(open ? "shown" : "hidden")
                        if open, let planText {
                            CardPlanBody(source: planText, detailOpen: $planDetail)
                        }
                    }
                    ForEach(sections) { section in
                        row(section)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func row(_ section: QuickDecisions.Section) -> some View {
        // Only a run the Mac marks starts open.
        let open = (section.kind == .health && section.openByDefault)
            != flipped.contains(section.id)
        let risk = section.kind == .risks
        LookRow(symbol: symbol(section.kind), title: title(section),
                detail: open ? "" : detail(section), opens: { toggle(section.id) },
                tone: risk ? .warning : .good)
            .accessibilityValue(open ? "shown" : "hidden")
        if open {
            VStack(alignment: .leading, spacing: 6) {
                lines(section.lines, ink: Look.muted)
            }
            .padding(.bottom, 8)
        }
    }

    private func toggle(_ id: String) {
        if flipped.contains(id) { flipped.remove(id) } else { flipped.insert(id) }
    }

    private func symbol(_ kind: QuickDecisions.Kind) -> String {
        switch kind {
        case .asked: return "text.bubble"
        case .changed: return "doc.text.fill"
        case .verified: return "checkmark.seal"
        case .risks: return "exclamationmark.triangle.fill"
        case .review: return "arrow.triangle.merge"
        case .cost: return "clock"
        case .health: return "waveform.path.ecg"
        case .unchecked, .manualCheck: return "checklist"
        }
    }

    private func title(_ section: QuickDecisions.Section) -> String {
        switch section.kind {
        case .risks:
            return section.lines.count == 1 ? "One risk" : "\(section.lines.count) risks"
        case .changed: return "What changed"
        default: return section.title
        }
    }

    private func detail(_ section: QuickDecisions.Section) -> String {
        if section.kind == .changed,
           let files = QuickDecisions.filesLine(card: card, record: record) {
            return files
        }
        return section.lines.first ?? ""
    }

    /// The plan by the `card` read and the files by `work_record`, once per
    /// page; either failing leaves the page without that part.
    private func load() async {
        async let fetched = client.fetchCard(item.id)
        if item.group == .done {
            if case .ok(let answer) = await client.workRecord(cardId: item.id),
               answer.available {
                record = answer.record
            }
        }
        if let value = await fetched, value.available { full = value }
    }
}
