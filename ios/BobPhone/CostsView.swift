import SwiftUI

/// Where the money went, on the phone: the day's total and its roles, a
/// pushed page per role, and one per card or terminal with its steps and
/// helpers (`docs/phone-contract.md`). Read only when the page appears,
/// changes range or is pulled.
struct CostsView: View {
    @ObservedObject var client: PhoneClient
    @Environment(\.dismiss) private var dismiss
    @State private var range: String
    @State private var reports: [String: Fetched<CostReport>]
    @State private var openRole: String?
    private let preview: Bool

    /// `preview` hands the page its answer, for a test or a picture.
    init(client: PhoneClient, preview: CostReport? = nil) {
        self.client = client
        self.preview = preview != nil
        _range = State(initialValue: "today")
        _reports = State(initialValue: preview.map {
            ["today": Fetched(state: .shown($0, old: nil))]
        } ?? [:])
    }

    private var shown: Fetched<CostReport> { reports[range] ?? Fetched() }

    var body: some View {
        CostPage(title: CostRules.pageTitle, back: { dismiss() }, pull: { await load() }) {
            LookSegments(items: CostRules.ranges,
                         choice: Binding(get: { range }, set: { choose($0) }))
            FetchedPage(thing: "The costs", state: shown,
                        empty: LookEmptyPage(symbol: "dollarsign",
                                             title: "Nothing to show",
                                             detail: CostRules.nothing),
                        retry: { Task { await load() } }) { report in
                figures(report)
            }
        }
        .navigationDestination(isPresented: Binding(get: { openRole != nil },
                                                    set: { if !$0 { openRole = nil } })) {
            if let report = shown.value,
               let role = report.roles.first(where: { $0.key == openRole }) {
                CostsRoleView(client: client, role: role, total: report.totalUsd,
                              range: range)
            }
        }
        .onAppear { PhoneAnalytics.shared.pushOverlay("costs") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("costs") }
        .task(id: range) { await load() }
    }

    private func choose(_ next: String) {
        guard next != range else { return }
        range = next
        openRole = nil
        PhoneAnalytics.shared.costsPressed(verb: "range", level: nil, role: nil, range: next)
    }

    private func load() async {
        guard !preview else { return }
        let asked = range
        var held = reports[asked] ?? Fetched()
        held.hold(client.heldCosts(range: asked), isEmpty: { _ in false })
        held.retrying()
        reports[asked] = held
        let answer = await client.costs(range: asked)
        var next = reports[asked] ?? Fetched()
        if let answer, answer.available {
            next.take(answer, isEmpty: { _ in false })
        } else {
            next.take(nil, reason: answer?.reason ?? "", isEmpty: { _ in false })
        }
        reports[asked] = next
    }

    @ViewBuilder
    private func figures(_ report: CostReport) -> some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            Text(CostRules.total(report))
                .lookFont(.headline)
                .monospacedDigit()
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            ForEach([CostRules.timeLine(report)] + CostRules.notes(report), id: \.self) { words in
                if !words.isEmpty { CostNote(words: words) }
            }
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    if report.roles.isEmpty { CostNote(words: CostRules.nothing) }
                    ForEach(report.roles) { role in
                        CostRow(name: CostRules.roleName(role), usd: role.usd,
                                total: report.totalUsd,
                                line: CostRules.line(role, total: report.totalUsd),
                                spoken: CostRules.spoken(
                                    CostRules.roleName(role), usd: role.usd,
                                    total: report.totalUsd, opens: CostRules.opens(role))) {
                            openRole = role.key
                            PhoneAnalytics.shared.costsPressed(verb: "open", level: "role",
                                                               role: role.key, range: range)
                        }
                    }
                }
            }
            limits
        }
    }

    /// Each plan's share of its limit, in percentages only.
    @ViewBuilder
    private var limits: some View {
        if !client.usage.isEmpty {
            CostHeading(words: CostRules.limitsTitle)
            ForEach(Self.accounts(client.usage), id: \.id) { group in
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        CostNote(words: group.name)
                        ForEach(group.bars) { UsageWindowRow(bar: $0) }
                    }
                }
            }
        }
    }

    /// The bars the app holds, one group per account under its own name.
    static func accounts(_ bars: [UsageBar]) -> [(id: String, name: String, bars: [UsageBar])] {
        var out: [(id: String, name: String, bars: [UsageBar])] = []
        for bar in bars {
            let id = "\(bar.provider)|\(bar.account)"
            if let at = out.firstIndex(where: { $0.id == id }) {
                out[at].bars.append(bar)
            } else {
                let name = PhoneProviderMark.label(for: bar.provider)
                    + UsageChipText.accountCaption(bar.accountLabel)
                out.append((id: id, name: name, bars: [bar]))
            }
        }
        return out
    }
}

/// One role's cards or terminals.
struct CostsRoleView: View {
    @ObservedObject var client: PhoneClient
    let role: CostRole
    let total: Double?
    let range: String
    @Environment(\.dismiss) private var dismiss
    @State private var openItem: String?

    var body: some View {
        CostPage(title: CostRules.roleName(role), back: { dismiss() }) {
            LookCard {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(role.items) { item in
                        CostRow(name: item.title, usd: item.usd, total: total,
                                line: CostRules.line(item, total: total),
                                spoken: CostRules.spoken(
                                    item.title, usd: item.usd, total: total,
                                    opens: item.opens ? CostRules.opensItem : ""),
                                press: item.opens ? {
                                    openItem = item.id
                                    PhoneAnalytics.shared.costsPressed(
                                        verb: "open", level: "item", role: role.key,
                                        range: range)
                                } : nil)
                    }
                }
            }
        }
        .navigationDestination(isPresented: Binding(get: { openItem != nil },
                                                    set: { if !$0 { openItem = nil } })) {
            if let item = role.items.first(where: { $0.id == openItem }) {
                CostsItemView(client: client, item: item, role: role.key, total: total,
                              range: range)
            }
        }
    }
}

/// One card's or terminal's steps and helpers.
struct CostsItemView: View {
    @ObservedObject var client: PhoneClient
    let item: CostItem
    let role: String
    let total: Double?
    let range: String
    @Environment(\.dismiss) private var dismiss
    @Environment(\.phoneSheets) private var sheets
    @State private var reading = false
    @State private var failed = false

    var body: some View {
        CostPage(title: item.title, back: { dismiss() }) {
            CostRow(name: item.title, usd: item.usd, total: total,
                    line: CostRules.line(item, total: total),
                    spoken: CostRules.spoken(item.title, usd: item.usd, total: total))
            if !item.steps.isEmpty {
                CostHeading(words: CostRules.byStep)
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(item.steps, id: \.key) { step in
                            CostRow(name: step.name, usd: step.usd, total: total,
                                    line: CostRules.percent(step.usd, of: total),
                                    spoken: CostRules.spoken(step.name, usd: step.usd,
                                                             total: total))
                        }
                    }
                }
            }
            if !item.helpers.isEmpty {
                CostHeading(words: CostRules.byHelper)
                LookCard {
                    VStack(alignment: .leading, spacing: 0) {
                        ForEach(item.helpers, id: \.name) { helper in
                            CostRow(name: CostRules.helperName(helper), usd: helper.usd,
                                    total: total,
                                    line: CostRules.helperLine(helper, total: total),
                                    spoken: CostRules.spoken(CostRules.helperName(helper),
                                                             usd: helper.usd, total: total))
                        }
                    }
                }
            }
            if item.kind == "card", !item.cardId.isEmpty {
                LookVerbButton(verb: LookVerb(id: "open-card",
                                              title: reading ? "Opening…" : CostRules.openCard,
                                              role: .plain, action: openCard), wide: true)
                if failed { CostNote(words: Self.couldNotOpen) }
            }
        }
    }

    static let couldNotOpen = "That card could not be opened. It may have been deleted."

    /// Show the card once no other sheet is up: reached through Limits, this
    /// page is inside the usage sheet, and SwiftUI drops a sheet asked for
    /// over another.
    static func present(_ card: BoardCard, on sheets: PhoneSheetRouter,
                        after router: PhoneRouter = .shared) {
        router.whenSheetGone(keeping: PhoneRouter.sharedSheet) { sheets.show(.card(card)) }
    }

    private func openCard() {
        PhoneAnalytics.shared.costsPressed(verb: "card", level: "item", role: role,
                                           range: range)
        failed = false
        if let card = client.snapshot.board.cards.first(where: { $0.id == item.cardId }) {
            show(card)
        } else if !reading {
            // An older finished card is not in the phone's picture.
            reading = true
            Task {
                let card = await client.fetchCard(item.cardId)?.card
                reading = false
                if let card, card.id == item.cardId { show(card) } else { failed = true }
            }
        }
    }

    private func show(_ card: BoardCard) {
        guard let sheets else { failed = true; return }
        Self.present(card, on: sheets)
    }
}

/// The frame the three levels share: the top bar and one column that never
/// scrolls sideways.
private struct CostPage<Content: View>: View {
    let title: String
    let back: () -> Void
    var pull: (() async -> Void)?
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) { content }
                .padding(Look.Size.edge)
                .containerRelativeFrame(.horizontal, alignment: .leading)
        }
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .refreshable {
            guard let pull else { return }
            PhoneAnalytics.shared.pulled()
            await pull()
        }
        .background(Look.canvas)
        .lookBars(top: { LookTopBar(lead: .back { back() }, title: title) },
                  bottom: { EmptyView() })
        .toolbar(.hidden, for: .navigationBar)
        .background(SwipeBackKeeper())
    }
}

private struct CostNote: View {
    let words: String

    var body: some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }
}

private struct CostHeading: View {
    let words: String

    var body: some View {
        Text(words)
            .lookFont(.strong)
            .foregroundStyle(Look.text)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityAddTraits(.isHeader)
    }
}

/// Name and amount, a plain bar and one line, read as one element. A button
/// where it opens something.
private struct CostRow: View {
    let name: String
    let usd: Double
    let total: Double?
    let line: String
    let spoken: String
    var press: (() -> Void)?
    @Environment(\.dynamicTypeSize) private var dynamicTypeSize

    var body: some View {
        if let press {
            DecryptButton(action: press) { drawn }
                .buttonStyle(.plain)
                .accessibilityLabel(spoken)
        } else {
            drawn
                .accessibilityElement(children: .combine)
                .accessibilityLabel(spoken)
        }
    }

    private var drawn: some View {
        VStack(alignment: .leading, spacing: 6) {
            AdaptiveStack(stacked: dynamicTypeSize.isAccessibilitySize, spacing: 8,
                          rowAlignment: .firstTextBaseline) {
                Text(name)
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Text(CostRules.money(usd))
                    .lookFont(.strong)
                    .monospacedDigit()
                    .foregroundStyle(Look.text)
            }
            ZStack(alignment: .leading) {
                Capsule().fill(Look.raised)
                Capsule().fill(Look.accent)
                    .scaleEffect(x: CostRules.fraction(usd, of: total), y: 1, anchor: .leading)
            }
            .clipShape(Capsule())
            .frame(height: 6)
            .accessibilityHidden(true)
            Text(line)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Look.Size.target, alignment: .leading)
        .contentShape(Rectangle())
    }
}
