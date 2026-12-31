import SwiftUI

// Costs: where the day's money went, opened from Spend today on the
// Dashboard. Three levels in one pane: roles, a role's cards or terminals,
// and one item's steps and helpers.

/// One read of `GET /api/costs`.
enum CostsRead {
    case report(CostReport)
    /// A daemon older than the page.
    case tooOld
    case failed
}

extension DaemonClient {
    /// The costs of one range; the last answer per range is held, so the
    /// page opens on figures while it reads again.
    func costs(range: String) async -> CostsRead {
        var req = request("/api/costs?range=\(range)")
        req.timeoutInterval = 30
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return .failed
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        if code == 404 { return .tooOld }
        guard code == 200,
              let report = try? JSONDecoder().decode(CostReport.self, from: data)
        else { return .failed }
        if report.available { costsHeld[range] = report }
        return .report(report)
    }
}

/// What the page holds: the chosen range, the answer and the way down.
@MainActor
final class CostsState: ObservableObject {
    @Published private(set) var range = "today"
    @Published private(set) var report: CostReport?
    @Published private(set) var failed = false
    @Published private(set) var tooOld = false
    @Published private(set) var reason = ""
    @Published private(set) var roleKey: String?
    @Published private(set) var itemID: String?

    private let read: (String) async -> CostsRead
    private let held: (String) -> CostReport?

    init(report: CostReport? = nil, held: @escaping (String) -> CostReport? = { _ in nil },
         read: @escaping (String) async -> CostsRead) {
        self.report = report ?? held("today")
        self.held = held
        self.read = read
    }

    convenience init(client: DaemonClient) {
        self.init(held: { [weak client] in client?.costsHeld[$0] },
                  read: { [weak client] in await client?.costs(range: $0) ?? .failed })
    }

    var role: CostRole? { report?.roles.first { $0.key == roleKey } }
    var item: CostItem? { role?.items.first { $0.id == itemID } }

    func load() async {
        let asked = range
        let result = await read(asked)
        guard asked == range, !Task.isCancelled else { return }
        switch result {
        case .report(let fresh):
            tooOld = false
            if fresh.available {
                if report != fresh { report = fresh }
                failed = false
            } else {
                reason = fresh.reason
                failed = true
            }
        case .tooOld:
            tooOld = true
        case .failed:
            reason = ""
            failed = true
        }
    }

    func choose(range next: String) {
        guard next != range else { return }
        range = next
        report = held(next)
        failed = false
        roleKey = nil
        itemID = nil
        count("range", level: nil)
    }

    func open(_ role: CostRole) {
        roleKey = role.key
        itemID = nil
        count("open", level: "role")
    }

    func open(_ item: CostItem) {
        guard item.opens else { return }
        itemID = item.id
        count("open", level: "item")
    }

    /// Back up the trail: to the roles, or to the chosen role.
    func back(toRoles: Bool) {
        itemID = nil
        if toRoles { roleKey = nil }
    }

    func count(_ verb: String, level: String?) {
        var props: [String: Any] = ["verb": verb, "range": range]
        if let level { props["level"] = level }
        if let roleKey { props["role"] = roleKey }
        PanelAnalytics.track("costs_pressed", props)
    }
}

struct CostsPage: View {
    @ObservedObject var client: DaemonClient
    @StateObject private var state: CostsState
    private let onOpenCard: (String) -> Void
    private let onHistory: () -> Void

    init(client: DaemonClient, state: CostsState? = nil,
         onOpenCard: @escaping (String) -> Void = { _ in },
         onHistory: @escaping () -> Void = {}) {
        self.client = client
        _state = StateObject(wrappedValue: state ?? CostsState(client: client))
        self.onOpenCard = onOpenCard
        self.onHistory = onHistory
    }

    var body: some View {
        content
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Look.canvas)
            // On opening, on a range, and every minute while it can be seen.
            .task(id: "\(client.visible)|\(state.range)") {
                guard client.visible else { return }
                while !Task.isCancelled {
                    await state.load()
                    try? await Task.sleep(nanoseconds: 60_000_000_000)
                }
            }
    }

    @ViewBuilder
    private var content: some View {
        if state.tooOld {
            LookEmptyPage(symbol: WindowPlace.costs.symbol,
                          title: "Restart Dark Army to use this page",
                          detail: "The part that runs in the background is older than this window.")
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    LookSegments(items: CostRules.ranges,
                                 choice: Binding(get: { state.range },
                                                 set: { state.choose(range: $0) }))
                    if let report = state.report {
                        figures(report)
                    } else if state.failed {
                        LookFailed(title: CostRules.failedTitle, detail: failedDetail,
                                   retry: { Task { await state.load() } })
                    } else {
                        LookLoading("Reading the costs")
                    }
                }
                .frame(maxWidth: 720, alignment: .leading)
                .padding(Look.Size.edge)
                .frame(maxWidth: .infinity, alignment: .top)
            }
        }
    }

    private var failedDetail: String {
        state.reason.isEmpty ? "Dark Army does not answer. This page fills in once it does."
            : state.reason
    }

    @ViewBuilder
    private func figures(_ report: CostReport) -> some View {
        Text(CostRules.total(report))
            .lookFont(.headline)
            .foregroundStyle(Look.text)
            .accessibilityAddTraits(.isHeader)
        ForEach([CostRules.timeLine(report)] + CostRules.notes(report), id: \.self) { words in
            if !words.isEmpty { note(words) }
        }
        if state.failed { note("These figures could not be read again.") }
        if let role = state.role {
            trail(role: role, item: state.item)
            if let item = state.item {
                detail(item, total: report.totalUsd)
            } else {
                items(role, total: report.totalUsd)
            }
        } else {
            roles(report)
            limits
            Button("Open History") {
                state.count("history", level: nil)
                onHistory()
            }
            .buttonStyle(LookButtonStyle(role: .quiet))
            .clickable()
        }
    }

    private func note(_ words: String) -> some View {
        Text(words)
            .lookFont(.detail)
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder
    private func roles(_ report: CostReport) -> some View {
        if report.roles.isEmpty {
            LookCard { note(CostRules.nothing) }
        } else {
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap) {
                    ForEach(report.roles) { role in
                        row(CostRules.roleName(role), usd: role.usd, total: report.totalUsd,
                            line: CostRules.line(role, total: report.totalUsd),
                            spoken: CostRules.spoken(CostRules.roleName(role), usd: role.usd,
                                                     total: report.totalUsd,
                                                     opens: CostRules.opens(role))) {
                            state.open(role)
                        }
                    }
                }
            }
        }
    }

    private func trail(role: CostRole, item: CostItem?) -> some View {
        HStack(spacing: 4) {
            Button("All roles") { state.back(toRoles: true) }
                .buttonStyle(LookButtonStyle(role: .plain, size: .small))
                .clickable()
            Text("/").foregroundStyle(Look.muted).accessibilityHidden(true)
            if let item {
                Button(CostRules.roleName(role)) { state.back(toRoles: false) }
                    .buttonStyle(LookButtonStyle(role: .plain, size: .small))
                    .clickable()
                Text("/").foregroundStyle(Look.muted).accessibilityHidden(true)
                Text(item.title).lineLimit(1).foregroundStyle(Look.text)
            } else {
                Text(CostRules.roleName(role)).lineLimit(1).foregroundStyle(Look.text)
            }
        }
        .lookFont(.body)
    }

    private func items(_ role: CostRole, total: Double?) -> some View {
        LookCard {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                ForEach(role.items) { item in
                    row(item.title, usd: item.usd, total: total,
                        line: CostRules.line(item, total: total),
                        spoken: CostRules.spoken(item.title, usd: item.usd, total: total,
                                                 opens: item.opens ? CostRules.opensItem : ""),
                        press: item.opens ? { state.open(item) } : nil)
                    if item.kind == "card", !item.cardId.isEmpty {
                        Button(CostRules.openCard) {
                            state.count("card", level: "role")
                            onOpenCard(item.cardId)
                        }
                        .buttonStyle(LookButtonStyle(role: .quiet, size: .small))
                        .clickable()
                        .accessibilityLabel("\(CostRules.openCard): \(item.title)")
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func detail(_ item: CostItem, total: Double?) -> some View {
        if !item.steps.isEmpty {
            section(CostRules.byStep) {
                ForEach(item.steps, id: \.key) { step in
                    row(step.name, usd: step.usd, total: total,
                        line: CostRules.percent(step.usd, of: total),
                        spoken: CostRules.spoken(step.name, usd: step.usd, total: total))
                }
            }
        }
        if !item.helpers.isEmpty {
            section(CostRules.byHelper) {
                ForEach(item.helpers, id: \.name) { helper in
                    row(CostRules.helperName(helper), usd: helper.usd, total: total,
                        line: CostRules.helperLine(helper, total: total),
                        spoken: CostRules.spoken(CostRules.helperName(helper), usd: helper.usd,
                                                 total: total))
                }
            }
        }
        if item.kind == "card", !item.cardId.isEmpty {
            Button(CostRules.openCard) {
                state.count("card", level: "item")
                onOpenCard(item.cardId)
            }
            .buttonStyle(LookButtonStyle(role: .outlined))
            .clickable()
        }
    }

    private func section<Content: View>(_ title: String,
                                        @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            LookCard {
                VStack(alignment: .leading, spacing: Look.Size.gap, content: content)
            }
        }
    }

    /// Name and amount, a plain bar and one line; a button where it opens.
    @ViewBuilder
    private func row(_ name: String, usd: Double, total: Double?, line: String,
                     spoken: String, press: (() -> Void)? = nil) -> some View {
        let drawn = VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: Look.Size.gap) {
                Text(name)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .lineLimit(2)
                Spacer(minLength: Look.Size.gap)
                Text(CostRules.money(usd))
                    .lookFont(.strong)
                    .foregroundStyle(Look.text)
                    .monospacedDigit()
                    .fixedSize()
            }
            GeometryReader { box in
                ZStack(alignment: .leading) {
                    Capsule().fill(Look.line)
                    Capsule().fill(Look.accent)
                        .frame(width: box.size.width * CostRules.fraction(usd, of: total))
                }
            }
            .frame(height: 4)
            .accessibilityHidden(true)
            note(line)
        }
        .contentShape(Rectangle())
        if let press {
            Button(action: press) { drawn }
                .buttonStyle(.plain)
                .clickable()
                .accessibilityLabel(spoken)
        } else {
            drawn
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(spoken)
        }
    }

    /// Each plan's share of its limit, in percentages only.
    private var limits: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(CostRules.limitsTitle)
                .lookFont(.strong)
                .foregroundStyle(Look.text)
                .accessibilityAddTraits(.isHeader)
            LookCard { UsageDialRow(client: client, place: .dashboard) }
        }
    }
}
