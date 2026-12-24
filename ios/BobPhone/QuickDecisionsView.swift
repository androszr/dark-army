import SwiftUI

/// Quick decisions: one card at a time, swiped like pages, each with its
/// change digest and the card's own verb. Every press is the Board's own —
/// armed, then sent through `client.enqueue` under the card's scope — so its
/// receipt, mark and refusal read as they do on the Board. Skip sends
/// nothing. Rules and words: `QuickDecisions.swift`.
struct QuickDecisionsView: View {
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @ObservedObject var client: PhoneClient
    @StateObject private var arm = Arm()
    @State private var index = 0
    /// The Mac's refusal of a press, or the phone's own, by card id.
    @State private var refusals: [String: String] = [:]

    private var snapshot: Snapshot { client.snapshot }

    private var items: [QuickDecisions.Item] {
        let ids = Set(snapshot.decisionItems.compactMap { $0.cardId.isEmpty ? nil : $0.cardId })
        return QuickDecisions.items(board: snapshot.board, needsYouIds: ids)
    }

    var body: some View {
        let list = items
        VStack(spacing: 0) {
            if list.isEmpty {
                ScrollView {
                    CommentLine(text: QuickDecisions.emptyLine, size: 13)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 12)
                }
            } else {
                let at = QuickDecisions.clamp(index, count: list.count)
                header(count: list.count, at: at)
                TabView(selection: $index) {
                    ForEach(Array(list.enumerated()), id: \.element.id) { offset, item in
                        QuickDecisionPage(client: client, item: item, arm: arm,
                                          refusal: refusals[item.id] ?? "",
                                          press: { press(item) },
                                          approve: { plan in approve(item, plan) },
                                          open: { sheets.show(.card(item.card)) })
                            .tag(offset)
                    }
                }
                .tabViewStyle(.page(indexDisplayMode: .never))
                footer(count: list.count, at: at)
            }
        }
        .background(Theme.bg)
        .navigationTitle("quick decisions")
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(Theme.bar, for: .navigationBar)
        .toolbarBackground(.visible, for: .navigationBar)
        .decryptSurface("QuickDecisionsView")
        .onChange(of: list.count) { _, count in
            index = QuickDecisions.clamp(index, count: count)
        }
        .onChange(of: index) { _, _ in arm.disarm() }
        .onDisappear { arm.disarm() }
    }

    private func header(count: Int, at: Int) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text(QuickDecisions.counter(index: at, count: count))
                .font(Theme.mono(13, weight: .semibold))
                .foregroundStyle(Theme.phosphorBright)
                .accessibilityLabel("Card \(QuickDecisions.counter(index: at, count: count))")
            Spacer()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }

    private func footer(count: Int, at: Int) -> some View {
        HStack(spacing: 10) {
            DecryptButton(QuickDecisions.skipLabel) {
                index = min(at + 1, count - 1)
            }
            .buttonStyle(AlarmOutline(color: Theme.dim, size: 13))
            .frame(maxWidth: .infinity, minHeight: 44)
            .disabled(!QuickDecisions.canSkip(index: at, count: count))
            .accessibilityLabel(QuickDecisions.skipSpoken)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(Theme.bar)
    }

    /// First press arms, the second sends — the Board line verb's rule, in
    /// the card screen's own slots.
    private func press(_ item: QuickDecisions.Item) {
        let held: String?
        let slot: Arm.Slot
        switch item.verb {
        case .start: held = arm.start; slot = .start
        case .reviewMerge: held = arm.reviewMerge; slot = .reviewMerge
        case .fix: held = arm.mergeFix; slot = .mergeFix
        }
        guard held == item.card.id else {
            arm.arm(slot, id: item.card.id)
            return
        }
        arm.disarm()
        refusals[item.id] = nil
        let wire = QuickDecisions.send(item.verb, card: item.card)
        Task {
            let result = await client.enqueue(action: wire.action, fields: wire.fields,
                                              scope: item.id)
            if !result.ok { refusals[item.id] = result.detail }
        }
    }

    private func approve(_ item: QuickDecisions.Item, _ plan: CardPlan) {
        refusals[item.id] = nil
        let fields = QuickDecisions.approveFields(card: item.card, planPath: plan.path,
                                                  planDigest: plan.digest)
        Task {
            let result = await client.enqueue(action: PhoneActions.boardApprovePlan,
                                              fields: fields, scope: item.id)
            if !result.ok { refusals[item.id] = result.detail }
        }
    }
}

/// One page: the card, its digest and its verbs. Reads the plan and the work
/// record by the two existing reads when the page appears, and never on the
/// poll; a read that fails leaves its section out.
private struct QuickDecisionPage: View {
    @ObservedObject var client: PhoneClient
    let item: QuickDecisions.Item
    @ObservedObject var arm: Arm
    let refusal: String
    let press: () -> Void
    let approve: (CardPlan) -> Void
    let open: () -> Void

    @State private var full: CardFull?
    @State private var record: WorkRecord?
    /// Sections the person flipped from their default.
    @State private var flipped: Set<String> = []

    private var card: BoardCard {
        client.snapshot.board.cards.first { $0.id == item.id } ?? item.card
    }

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

    private var armedHere: Bool {
        switch item.verb {
        case .start: return arm.start == card.id
        case .reviewMerge: return arm.reviewMerge == card.id
        case .fix: return arm.mergeFix == card.id
        }
    }

    private var verbWords: String {
        if let mark = client.queueMark(for: card.id), client.queuedAction(for: card.id)
            == QuickDecisions.send(item.verb, card: card).action {
            return mark
        }
        let plain = QuickDecisions.label(item.verb)
        return armedHere ? PhoneCardSwipe.armedLabel(plain) : plain
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                Text(QuickDecisions.groupWords[item.group] ?? "")
                    .font(Theme.mono(11, weight: .medium))
                    .tracking(0.8)
                    .foregroundStyle(Theme.faint)
                Text(card.title.isEmpty ? "Untitled card" : card.title)
                    .font(Theme.prose(18, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !card.project.isEmpty {
                    Text(card.project)
                        .font(Theme.mono(12))
                        .foregroundStyle(Theme.dim)
                        .fixedSize(horizontal: false, vertical: true)
                }
                digestBlock
                verbs
                note
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .task(id: card.id) { await load() }
    }

    @ViewBuilder
    private var digestBlock: some View {
        let d = digest
        if !d.headline.isEmpty {
            Text(d.headline)
                .font(Theme.prose(15))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        if d.isEmpty {
            Text(QuickDecisions.nothingYet)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.faint)
                .fixedSize(horizontal: false, vertical: true)
        }
        ForEach(d.sections) { section in
            let open = section.openByDefault != flipped.contains(section.id)
            VStack(alignment: .leading, spacing: 6) {
                DecryptButton {
                    if flipped.contains(section.id) { flipped.remove(section.id) }
                    else { flipped.insert(section.id) }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                            .font(Theme.mono(11))
                            .accessibilityHidden(true)
                        Text(section.title.uppercased())
                            .font(Theme.mono(11, weight: .medium))
                            .tracking(0.8)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Theme.faint)
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(section.title)
                .accessibilityHint(open ? "Folds this part" : "Opens this part")
                if open {
                    ForEach(Array(section.lines.enumerated()), id: \.offset) { _, line in
                        Text(line)
                            .font(Theme.prose(14))
                            .foregroundStyle(Theme.muted)
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var verbs: some View {
        VStack(alignment: .leading, spacing: 8) {
            DecryptButton(verbWords) { press() }
                .buttonStyle(AlarmOutline())
                .frame(maxWidth: .infinity, minHeight: 44)
                .disabled(client.queuedAction(for: card.id) != nil)
                .accessibilityLabel(armedHere
                    ? "\(QuickDecisions.spoken(item.verb)), press again to confirm"
                    : QuickDecisions.spoken(item.verb))
            if item.verb == .start, let plan = full?.plan,
               QuickDecisions.approveOffered(
                   supported: client.snapshot.board.planApprovalSupported,
                   planDigest: plan.digest, approved: card.planApproved) {
                DecryptButton("Approve this plan") { approve(plan) }
                    .buttonStyle(AlarmOutline(color: Theme.dim, size: 13))
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .disabled(client.queuedAction(for: card.id) != nil)
                    .accessibilityLabel("Approve this plan")
            }
            DecryptButton(QuickDecisions.openCardLabel) { open() }
                .font(Theme.mono(12, weight: .medium))
                .foregroundStyle(Theme.phosphor)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
                .buttonStyle(.plain)
                .accessibilityLabel("Open the card \(card.title)")
        }
    }

    @ViewBuilder
    private var note: some View {
        let words = client.queueNote(for: card.id)?.text ?? refusal
        if !words.isEmpty {
            Text(words)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The plan by the `card` read and the files by `work_record`, once per
    /// page; either failing leaves the digest without that part.
    private func load() async {
        async let fetched = client.fetchCard(item.id)
        if item.group == .done {
            if case .ok(let report) = await client.workRecord(cardId: item.id),
               report.available {
                record = report.record
            }
        }
        if let value = await fetched, value.available { full = value }
    }
}
