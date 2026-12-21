import SwiftUI

/// **The person's question queue** (`plans/2026-12-21-chief-question-queue.md`,
/// `docs/chief-agent.md`, *The question queue*): one list of everything
/// waiting on the person — the Chief Agent's suggestions, each Lead's closing
/// question and each card waiting on a decision — drawn in the Chief column's
/// questions area. The daemon orders it and names each item's lane and group;
/// nothing here sorts or re-derives either. An answer goes to the daemon
/// (`DaemonClient.chiefQueueAnswer`), which delivers it to whoever asked.
enum ChiefQueueRules {
    /// The recommended option is always the first one the daemon sent.
    static let recommendedIndex = 0

    static let blockingTitle = "BLOCKING \u{00B7} an agent is waiting"
    static let riskyTitle = "RISKY \u{00B7} spends, deletes or publishes"
    static let nextTitle = "NEXT \u{00B7} the Chief Agent's suggestions"

    static func laneTitle(_ lane: String) -> String {
        switch lane {
        case "risky": return riskyTitle
        case "next": return nextTitle
        default: return blockingTitle
        }
    }

    /// The button that answers a whole group with its recommended choice.
    static let answerAllLabel = "Answer all with the recommended choice"
    static let recommendedMark = "recommended"
    static let otherLabel = "Other\u{2026}"
    static let sendLabel = "Send"
    static let emptyLine = "Nothing is waiting for you."

    /// One group of related items: the same asker or the same card.
    struct Group: Equatable, Identifiable {
        let key: String
        let label: String
        let bulk: Bool
        let asks: [ChiefAsk]
        var id: String { key }
    }

    /// One lane and its groups.
    struct Section: Equatable, Identifiable {
        let lane: String
        let groups: [Group]
        var id: String { lane }
        var title: String { ChiefQueueRules.laneTitle(lane) }
    }

    /// The key an item groups on: its group, or itself when it has none.
    static func groupKey(_ ask: ChiefAsk) -> String {
        ask.group.isEmpty ? ask.id : ask.group
    }

    /// The queue as sections: lanes and groups in the order the daemon sent
    /// them (first appearance), items inside a group in wire order.
    static func sections(_ asks: [ChiefAsk]) -> [Section] {
        var lanes: [String] = []
        var groupsByLane: [String: [String]] = [:]
        var members: [String: [ChiefAsk]] = [:]
        for ask in asks {
            let key = groupKey(ask)
            if !lanes.contains(ask.lane) { lanes.append(ask.lane) }
            let slot = ask.lane + "\u{1F}" + key
            if members[slot] == nil {
                groupsByLane[ask.lane, default: []].append(key)
            }
            members[slot, default: []].append(ask)
        }
        return lanes.map { lane in
            Section(lane: lane, groups: (groupsByLane[lane] ?? []).map { key in
                let asks = members[lane + "\u{1F}" + key] ?? []
                let first = asks.first
                return Group(key: key,
                             label: first?.groupLabel.isEmpty == false
                                 ? first!.groupLabel : (first?.who ?? ""),
                             bulk: asks.count > 1 && asks.allSatisfy(\.groupBulk),
                             asks: asks)
            })
        }
    }

    /// `expires in 3 h`, `expires in 12 min`; `""` for an item that never
    /// lapses, `expires soon` once it is due.
    static func expiresLine(_ ask: ChiefAsk, now: Date) -> String {
        guard ask.expiresAt > 0 else { return "" }
        let left = ask.expiresAt - now.timeIntervalSince1970
        if left <= 0 { return "expires soon" }
        if left < 3600 {
            return "expires in \(max(1, Int((left / 60).rounded(.up)))) min"
        }
        return "expires in \(Int((left / 3600).rounded(.up))) h"
    }

    /// `who \u{00B7} 12 min`: how long a question has waited; a Next says
    /// when it lapses instead.
    static func metaLine(_ ask: ChiefAsk, now: Date) -> String {
        if ask.lane == "next" {
            let expiry = expiresLine(ask, now: now)
            return expiry.isEmpty ? ask.who : "\(ask.who) \u{00B7} \(expiry)"
        }
        guard ask.at > 0 else { return ask.who }
        let secs = max(0, now.timeIntervalSince1970 - ask.at)
        let age: String
        if secs < 90 {
            age = "just now"
        } else if secs < 3600 {
            age = "\(Int(secs / 60)) min"
        } else if secs < 86_400 {
            age = "\(Int(secs / 3600)) h"
        } else {
            age = "\(Int(secs / 86_400)) d"
        }
        return "\(ask.who) \u{00B7} \(age)"
    }

    /// The crown tile's badge: the sessions waiting on the person (the
    /// fleet's own count) and the questions in the queue.
    static func tileBadge(sessionsWaiting: Int, queued: Int) -> Int {
        sessionsWaiting + queued
    }

    /// Whether the top bar's `queued` tally is drawn red: something has
    /// stopped, or spends, deletes or publishes, until the person answers.
    static func queueIsUrgent(_ asks: [ChiefAsk]) -> Bool {
        asks.contains { $0.lane == "blocking" || $0.lane == "risky" }
    }

    /// The column's Needs you rows without the card decisions the queue
    /// already holds: one true duplicate, each question once. A column-local
    /// filter; `Inbox` itself is untouched (`Inbox.oneEntryPerSubject` is
    /// byte-pinned to the phone).
    static func needsRows(_ items: [InboxItem], asks: [ChiefAsk]) -> [InboxItem] {
        let queued = Set(asks.filter { $0.source == "card" }.map(\.cardId))
        guard !queued.isEmpty else { return items }
        return items.filter { !($0.wire == .decision && queued.contains($0.cardId)) }
    }
}

struct ChiefQueueList: View {
    let asks: [ChiefAsk]
    /// Each answers with the refusal's words, `""` when it landed.
    let onOption: (ChiefAsk, Int) async -> String
    let onText: (ChiefAsk, String) async -> String
    let onGroup: (String) async -> String
    let onChat: (ChiefAsk) -> Void
    let onDismiss: (ChiefAsk) -> Void

    @State private var otherFor: String?
    @State private var otherText = ""
    @State private var refusals: [String: String] = [:]

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if asks.isEmpty {
                        Text(ChiefQueueRules.emptyLine)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                    }
                    ForEach(ChiefQueueRules.sections(asks)) { section in
                        Text(section.title)
                            .font(Theme.mono(10).weight(.semibold))
                            .foregroundStyle(section.lane == "next" ? Theme.dim : Theme.needsYou)
                        ForEach(section.groups) { group in
                            if group.bulk {
                                Button(ChiefQueueRules.answerAllLabel) {
                                    Task { @MainActor in
                                        refusals[group.key] = await onGroup(group.key)
                                    }
                                }
                                .buttonStyle(.bordered)
                                .font(Theme.mono(10))
                                .clickable()
                                if let words = refusals[group.key], !words.isEmpty {
                                    refusal(words)
                                }
                            }
                            ForEach(group.asks) { ask in
                                card(ask, now: context.date)
                            }
                        }
                    }
                }
                .padding(12)
                // Fill the pane: without this the scroll view shrinks to its
                // text and the pane centres a narrow dark strip.
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
    }

    private func refusal(_ words: String) -> some View {
        Text(words)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.attention)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func card(_ ask: ChiefAsk, now: Date) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(ChiefQueueRules.metaLine(ask, now: now))
                .font(Theme.mono(10))
                .foregroundStyle(Theme.dim)
            if !ask.about.isEmpty {
                Text(ask.about)
                    .font(Theme.mono(11))
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(ask.question)
                .font(Theme.mono(12))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(Array(ask.options.enumerated()), id: \.offset) { index, option in
                optionButton(ask, index: index, option: option)
            }
            if otherFor == ask.id {
                HStack(spacing: 6) {
                    TextField("Your answer", text: $otherText)
                        .textFieldStyle(.roundedBorder)
                        .font(Theme.mono(11))
                        .onSubmit { sendOther(ask) }
                    Button(ChiefQueueRules.sendLabel) { sendOther(ask) }
                        .disabled(otherText.trimmingCharacters(in: .whitespaces).isEmpty)
                        .clickable()
                }
            }
            if let words = refusals[ask.id], !words.isEmpty { refusal(words) }
            HStack(spacing: 12) {
                Button(ChiefQueueRules.otherLabel) {
                    otherText = ""
                    otherFor = otherFor == ask.id ? nil : ask.id
                }
                Button("Answer in chat") { onChat(ask) }
                Button("Dismiss") { onDismiss(ask) }
            }
            .buttonStyle(.plain)
            .font(Theme.mono(10))
            .foregroundStyle(Theme.dim)
            .clickable()
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.hair.opacity(0.4))
        .clipShape(RoundedRectangle(cornerRadius: 6))
    }

    @ViewBuilder
    private func optionButton(_ ask: ChiefAsk, index: Int, option: ChiefAsk.Option) -> some View {
        let recommended = index == ChiefQueueRules.recommendedIndex
        let button = Button {
            Task { @MainActor in
                refusals[ask.id] = await onOption(ask, index + 1)
            }
        } label: {
            // Wrapped, never truncated: an option is read whole before it is
            // pressed.
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(option.label).font(Theme.mono(11))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if recommended {
                        Text(ChiefQueueRules.recommendedMark)
                            .font(Theme.mono(9))
                            .opacity(0.75)
                    }
                }
                if !option.detail.isEmpty {
                    Text(option.detail)
                        .font(Theme.mono(10))
                        .foregroundStyle(recommended ? Theme.text.opacity(0.8) : Theme.dim)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        if recommended {
            button.buttonStyle(.borderedProminent).clickable()
        } else {
            button.buttonStyle(.bordered).clickable()
        }
    }

    private func sendOther(_ ask: ChiefAsk) {
        let words = otherText.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return }
        Task { @MainActor in
            let refused = await onText(ask, words)
            refusals[ask.id] = refused
            if refused.isEmpty {
                otherFor = nil
                otherText = ""
            }
        }
    }
}
