import SwiftUI

/// The board's **Live** group (`board.live`, docs/deploy.md *Live*): the last
/// stage of a card's road. A merged Done card whose merge reached the remote
/// lands here for `days` days, then drops out on its own; **Clear** retires
/// every card shown at once. The daemon decides membership; this draws it.
struct LiveGroup: Decodable, Equatable {
    var available = false
    var days = 7
    var cards: [LiveCard] = []
    /// This snapshot's cards the daemon has recorded as deployed (shown or
    /// retired): Done's rows leave them out, so the road ends here.
    var offDone: [String] = []
    /// How many cards in the whole Done column are recorded here: the Done
    /// heading and the dashboard take them off Done's count.
    var doneRecorded = 0

    enum CodingKeys: String, CodingKey {
        case available, days, cards
        case offDone = "off_done"
        case doneRecorded = "done_recorded"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        days = max(1, c.value(.days, 7))
        cards = c.value(.cards, [])
        offDone = c.value(.offDone, [])
        doneRecorded = max(0, c.value(.doneRecorded, 0))
    }
}

struct LiveCard: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var project = ""
    var deployedAt: Double = 0

    enum CodingKeys: String, CodingKey {
        case id, title, project
        case deployedAt = "deployed_at"
    }

    init(id: String = "", title: String = "", project: String = "",
         deployedAt: Double = 0) {
        self.id = id
        self.title = title
        self.project = project
        self.deployedAt = deployedAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, "")
        title = c.value(.title, "")
        project = c.value(.project, "")
        deployedAt = c.value(.deployedAt, 0)
    }
}

enum LiveRules {
    static let title = "Live"
    static func caption(days: Int) -> String {
        "on the remote — each card leaves after \(days) days, or press Clear"
    }
    static func clearLabel(count: Int, armed: Bool) -> String {
        armed ? "Clear all \(count) from Live?" : "Clear all (\(count))"
    }
    /// "today", "1 day ago", "3 days ago" from the moment it was seen live.
    static func age(_ deployedAt: Double, now: Double) -> String {
        let days = Int(max(0, now - deployedAt) / 86_400)
        switch days {
        case 0: return "today"
        case 1: return "1 day ago"
        default: return "\(days) days ago"
        }
    }
}

struct LiveGroupView: View {
    let client: DaemonClient
    @ObservedObject var feed: BoardFeed
    @ObservedObject var state: BoardState
    var onCard: (String) -> Void = { _ in }

    @State private var folded = false
    @State private var armed = false
    @State private var sending = false
    @State private var report = ""

    private var live: LiveGroup { feed.board.live }
    private var shown: [LiveCard] {
        live.cards.filter { state.showsProject($0.project) }
    }

    var body: some View {
        if live.available && !shown.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                heading
                if !folded {
                    VStack(alignment: .leading, spacing: 4) {
                        ForEach(shown) { card in row(card) }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 8)
                }
                Rectangle().fill(Theme.hair).frame(height: 1)
            }
            .padding(.bottom, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .onChange(of: shown.map(\.id)) { _, _ in armed = false }
        }
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 1) {
            HStack(spacing: 6) {
                Image(systemName: "chevron.down")
                    .font(.system(size: 8, weight: .semibold))
                    .rotationEffect(.degrees(folded ? -90 : 0))
                    .foregroundStyle(Theme.subtle)
                    .accessibilityHidden(true)
                Text("\(LiveRules.title)  \(shown.count)")
                    .font(Theme.prose(11, weight: .semibold))
                    .foregroundStyle(Theme.text)
                Spacer()
            }
            .contentShape(Rectangle())
            .onTapGesture { folded.toggle() }
            .clickable()
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(LiveRules.title), \(shown.count) cards, "
                                + (folded ? "folded" : "open"))
            .accessibilityAddTraits([.isHeader, .isButton])
            .accessibilityAction { folded.toggle() }
            Text(LiveRules.caption(days: live.days))
                .font(Theme.prose(10))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
            if !folded {
                HStack(spacing: 8) {
                    Button(LiveRules.clearLabel(count: shown.count, armed: armed)) {
                        if armed { clearAll() } else { armed = true }
                    }
                    .buttonStyle(AlarmOutline(color: Theme.accent))
                    .clickable()
                    .disabled(sending)
                    if armed {
                        Button("Cancel") { armed = false }
                            .buttonStyle(AlarmOutline(variant: .quiet))
                            .clickable()
                    }
                }
                .padding(.top, 10)
            }
            if !report.isEmpty {
                Text(report)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 4)
            }
        }
        .padding(.horizontal, 12)
        .padding(.top, 8)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(Theme.bar)
        .overlay(alignment: .bottom) {
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }

    private func row(_ card: LiveCard) -> some View {
        Button { onCard(card.id) } label: {
            HStack(spacing: 8) {
                Text(card.title)
                    .font(Theme.prose(12, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                Spacer()
                Text("LIVE")
                    .font(Theme.mono(9, weight: .semibold))
                    .foregroundStyle(Theme.phosphor)
                Text(card.project)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
                    .lineLimit(1)
                Text(LiveRules.age(card.deployedAt,
                                   now: Date().timeIntervalSince1970))
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.faint)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("\(card.title), live, \(card.project)")
    }

    private func clearAll() {
        armed = false
        sending = true
        report = ""
        Task { @MainActor in
            let result = await client.clearLive()
            sending = false
            report = result.detail
            await client.refresh()
        }
    }
}
