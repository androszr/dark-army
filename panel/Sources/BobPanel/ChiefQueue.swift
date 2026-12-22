import AppKit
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

    /// The last section: what the person put off, each with its return time.
    static let snoozedLane = "snoozed"
    static let snoozedTitle = "SNOOZED \u{00B7} back when you said"
    static let snoozeLabel = "Snooze"
    static let bringBackLabel = "Bring back now"
    static let sendAnswersLabel = "Send answers"

    static func laneTitle(_ lane: String) -> String {
        switch lane {
        case "risky": return riskyTitle
        case "next": return nextTitle
        case snoozedLane: return snoozedTitle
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
        // A snoozed item sits in the last section, in the daemon's order
        // (soonest return first), whatever its lane.
        let snoozed = asks.filter { $0.snoozedUntil > 0 }
        for ask in asks where ask.snoozedUntil <= 0 {
            let key = groupKey(ask)
            if !lanes.contains(ask.lane) { lanes.append(ask.lane) }
            let slot = ask.lane + "\u{1F}" + key
            if members[slot] == nil {
                groupsByLane[ask.lane, default: []].append(key)
            }
            members[slot, default: []].append(ask)
        }
        var out = lanes.map { lane in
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
        if !snoozed.isEmpty {
            out.append(Section(lane: snoozedLane, groups: [
                Group(key: snoozedLane, label: "", bulk: false, asks: snoozed)]))
        }
        return out
    }

    /// The items that count as waiting: not snoozed.
    static func awakeCount(_ asks: [ChiefAsk]) -> Int {
        asks.filter { $0.snoozedUntil <= 0 }.count
    }

    static func snoozedCount(_ asks: [ChiefAsk]) -> Int {
        asks.filter { $0.snoozedUntil > 0 }.count
    }

    /// `2 queued`, `2 queued \u{00B7} 1 snoozed`, `1 snoozed`, `""` for none.
    /// The same words, from the same table, as the phone's
    /// `ChiefQueuePane.countWords`.
    static func countWords(awake: Int, snoozed: Int) -> String {
        var parts: [String] = []
        if awake > 0 { parts.append("\(awake) queued") }
        if snoozed > 0 { parts.append("\(snoozed) snoozed") }
        return parts.joined(separator: " \u{00B7} ")
    }

    /// The muted note beside the `queued` tally: `1 snoozed` or `""`.
    static func snoozedNote(_ asks: [ChiefAsk]) -> String {
        let n = snoozedCount(asks)
        return n > 0 ? "\(n) snoozed" : ""
    }

    /// Whether Snooze is offered: an awake Blocking or Risky item. A Next
    /// lapses on its own and a snoozed item has Bring back now instead.
    static func canSnooze(_ ask: ChiefAsk) -> Bool {
        ask.snoozedUntil <= 0 && (ask.lane == "blocking" || ask.lane == "risky")
    }

    /// One part's pick in a several-part item: a 1-based option, or typed
    /// words (`option` is 0 then). Never both.
    struct PartPick: Equatable {
        var option = 0
        var text = ""
        var isAnswered: Bool {
            option > 0 || !text.trimmingCharacters(in: .whitespaces).isEmpty
        }
    }

    /// Send is enabled only when every part has an answer. The same rule,
    /// tested against the same table, as the phone's `ChiefQueuePane.canSend`.
    static func canSend(parts: [ChiefAskPart], picks: [PartPick]) -> Bool {
        guard !parts.isEmpty, picks.count == parts.count else { return false }
        return zip(parts, picks).allSatisfy { part, pick in
            pick.option > 0 ? pick.option <= part.options.count : pick.isAnswered
        }
    }

    /// `back at 09:00`, or `back tomorrow at 09:00` when it returns on
    /// another day. Only formats what the daemon sent; the panel never
    /// decides whether the item is snoozed from the clock.
    static func backAtLine(_ ask: ChiefAsk, now: Date = Date(),
                           calendar: Calendar = .current) -> String {
        guard ask.snoozedUntil > 0 else { return "" }
        let when = Date(timeIntervalSince1970: ask.snoozedUntil)
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.dateFormat = "HH:mm"
        let clock = f.string(from: when)
        if calendar.isDate(when, inSameDayAs: now) { return "back at \(clock)" }
        if let tomorrow = calendar.date(byAdding: .day, value: 1, to: now),
           calendar.isDate(when, inSameDayAs: tomorrow) {
            return "back tomorrow at \(clock)"
        }
        f.dateFormat = "EEE d MMM"
        return "back \(f.string(from: when)) at \(clock)"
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
        asks.contains {
            $0.snoozedUntil <= 0 && ($0.lane == "blocking" || $0.lane == "risky")
        }
    }
}

struct ChiefQueueList: View {
    let asks: [ChiefAsk]
    /// What Snooze offers, as the daemon sent it; empty hides the control.
    let snoozeChoices: [ChiefSnoozeChoice]
    /// Each answers with the refusal's words, `""` when it landed.
    let onSnooze: (ChiefAsk, String) async -> String
    let onParts: (ChiefAsk, [ChiefQueueRules.PartPick]) async -> String
    let onOption: (ChiefAsk, Int) async -> String
    let onText: (ChiefAsk, String) async -> String
    let onGroup: (String) async -> String
    let onChat: (ChiefAsk) -> Void
    let onDismiss: (ChiefAsk) -> Void
    /// The cards on the board, and how one is shown.
    var cardIds: Set<String> = []
    var onOpenCard: (String) -> Void = { _ in }

    @State private var otherFor: String?
    @State private var otherText = ""
    @State private var refusals: [String: String] = [:]
    /// Each several-part item's picks, by item id; dropped when the id
    /// leaves the wire.
    @State private var picks: [String: [ChiefQueueRules.PartPick]] = [:]

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    if asks.isEmpty {
                        Text(ChiefQueueRules.emptyLine)
                            .font(Theme.mono(11))
                            .foregroundStyle(Theme.dim)
                    }
                    let counts = ChiefQueueRules.countWords(
                        awake: ChiefQueueRules.awakeCount(asks),
                        snoozed: ChiefQueueRules.snoozedCount(asks))
                    if !counts.isEmpty && ChiefQueueRules.snoozedCount(asks) > 0 {
                        Text(counts)
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                    }
                    ForEach(ChiefQueueRules.sections(asks)) { section in
                        Text(section.title)
                            .font(Theme.mono(10).weight(.semibold))
                            .foregroundStyle(
                                section.lane == "next" || section.lane == ChiefQueueRules.snoozedLane
                                    ? Theme.dim : Theme.needsYou)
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
        .onChange(of: asks.map(\.id)) { _, ids in
            picks = picks.filter { ids.contains($0.key) }
        }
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
            if ask.snoozedUntil > 0 {
                Text(ChiefQueueRules.backAtLine(ask, now: now))
                    .font(Theme.mono(10).weight(.semibold))
                    .foregroundStyle(Theme.muted)
            }
            if !ask.questions.isEmpty {
                partsBody(ask)
            } else {
                singleBody(ask)
            }
            openButton(ask)
            if let words = refusals[ask.id], !words.isEmpty { refusal(words) }
            HStack(spacing: 12) {
                if ask.questions.isEmpty {
                    Button(ChiefQueueRules.otherLabel) {
                        otherText = ""
                        otherFor = otherFor == ask.id ? nil : ask.id
                    }
                }
                Button("Answer in chat") { onChat(ask) }
                Button("Dismiss") { onDismiss(ask) }
                snoozeControl(ask)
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

    /// One Open button: the item's link (host shown), else its card on the
    /// board. Nothing when neither holds. Opening is local.
    @ViewBuilder
    private func openButton(_ ask: ChiefAsk) -> some View {
        if let url = ChiefLink.url(ask.link) {
            Button(ChiefLink.label(url)) { NSWorkspace.shared.open(url) }
                .buttonStyle(.bordered)
                .font(Theme.mono(10))
                .clickable()
        } else if !ask.cardId.isEmpty, cardIds.contains(ask.cardId) {
            Button(ChiefLink.cardLabel) { onOpenCard(ask.cardId) }
                .buttonStyle(.bordered)
                .font(Theme.mono(10))
                .clickable()
        }
    }

    /// Snooze (a menu of the daemon's choices) or Bring back now.
    @ViewBuilder
    private func snoozeControl(_ ask: ChiefAsk) -> some View {
        if ask.snoozedUntil > 0 {
            Button(ChiefQueueRules.bringBackLabel) {
                Task { @MainActor in refusals[ask.id] = await onSnooze(ask, "wake") }
            }
        } else if ChiefQueueRules.canSnooze(ask), !snoozeChoices.isEmpty {
            Menu(ChiefQueueRules.snoozeLabel) {
                ForEach(snoozeChoices, id: \.key) { choice in
                    Button(choice.label) {
                        Task { @MainActor in
                            refusals[ask.id] = await onSnooze(ask, choice.key)
                        }
                    }
                }
            }
            .menuStyle(.borderlessButton)
            .fixedSize()
            .clickable()
        }
    }

    /// One part per heading, one pick or one typed line each, and one Send.
    @ViewBuilder
    private func partsBody(_ ask: ChiefAsk) -> some View {
        if !ask.about.isEmpty {
            Text(ask.about)
                .font(Theme.mono(11))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        }
        let current = picks[ask.id]
            ?? Array(repeating: ChiefQueueRules.PartPick(), count: ask.questions.count)
        ForEach(Array(ask.questions.enumerated()), id: \.offset) { index, part in
            VStack(alignment: .leading, spacing: 4) {
                if !part.header.isEmpty {
                    Text(part.header.uppercased())
                        .font(Theme.mono(9).weight(.semibold))
                        .padding(.horizontal, 5)
                        .background(Theme.hair)
                        .clipShape(RoundedRectangle(cornerRadius: 3))
                        .foregroundStyle(Theme.muted)
                }
                Text(part.question)
                    .font(Theme.mono(12))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(part.options.enumerated()), id: \.offset) { optIndex, option in
                    partOption(ask, part: index, index: optIndex, option: option,
                               selected: current[index].option == optIndex + 1)
                }
                TextField("Other\u{2026}", text: Binding(
                    get: { current[index].text },
                    set: { words in
                        var next = current
                        next[index] = ChiefQueueRules.PartPick(option: 0, text: words)
                        picks[ask.id] = next
                    }))
                    .textFieldStyle(.roundedBorder)
                    .font(Theme.mono(11))
            }
        }
        Button(ChiefQueueRules.sendAnswersLabel) {
            let sent = current
            Task { @MainActor in
                let refused = await onParts(ask, sent)
                refusals[ask.id] = refused
                if refused.isEmpty { picks[ask.id] = nil }
            }
        }
        .buttonStyle(.borderedProminent)
        .disabled(!ChiefQueueRules.canSend(parts: ask.questions, picks: current))
        .clickable()
    }

    private func partOption(_ ask: ChiefAsk, part: Int, index: Int,
                            option: ChiefAsk.Option, selected: Bool) -> some View {
        let recommended = index == ChiefQueueRules.recommendedIndex
        return Button {
            var next = picks[ask.id]
                ?? Array(repeating: ChiefQueueRules.PartPick(), count: ask.questions.count)
            next[part] = ChiefQueueRules.PartPick(option: index + 1, text: "")
            picks[ask.id] = next
        } label: {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                        .font(Theme.mono(10))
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
                        .foregroundStyle(Theme.dim)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .buttonStyle(.bordered)
        .clickable()
    }

    @ViewBuilder
    private func singleBody(_ ask: ChiefAsk) -> some View {
        VStack(alignment: .leading, spacing: 6) {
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
        }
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
