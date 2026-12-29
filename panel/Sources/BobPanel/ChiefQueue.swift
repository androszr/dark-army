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

    /// The briefcase tile's badge: the sessions waiting on the person (the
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

/// The words of the quiet line about questions held with the Chief Agent.
enum ChiefHeldRules {
    static let showNowLabel = "Show it to me now"
    static let settledTitle = "Settled today"

    /// The one line, `""` when there is nothing to say.
    static func line(waiting: Int, settled: Int) -> String {
        if waiting == 1 { return "1 question is with the Chief Agent" }
        if waiting > 1 { return "\(waiting) questions are with the Chief Agent" }
        return settled > 0 ? "The Chief Agent settled \(settled) today" : ""
    }

    static func answerLine(_ answer: String) -> String {
        answer.isEmpty ? "" : "He answered: \(answer)"
    }
}

/// One dim line under the queue that opens in place: who asks what, **Show it
/// to me now**, and what he settled today. Information, never a call: no
/// amber, no hand and no count anywhere else.
struct ChiefHeldLine: View {
    let held: ChiefHeld
    /// Answers with the refusal's words, `""` when it landed.
    let onShowNow: (String) async -> String

    @State private var open = false
    @State private var refusals: [String: String] = [:]

    var body: some View {
        let line = ChiefHeldRules.line(waiting: held.waiting.count,
                                       settled: held.settled.count)
        if !line.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                ChatCardButton { open.toggle() } label: {
                    HStack(spacing: 6) {
                        Image(systemName: open ? "chevron.down" : "chevron.right")
                        Text(line)
                    }
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                }
                if open { rows }
                Divider()
            }
            .padding(.horizontal, 12)
            .padding(.top, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    @ViewBuilder
    private var rows: some View {
        ForEach(held.waiting) { ask in
            VStack(alignment: .leading, spacing: 3) {
                ColumnText(text: ask.who, size: 10, color: Theme.faint)
                ColumnText(text: ask.question, size: 11, color: Theme.text)
                ChatCardButton {
                    Task { @MainActor in refusals[ask.id] = await onShowNow(ask.id) }
                } label: {
                    Text(ChiefHeldRules.showNowLabel)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.text)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous)
                            .stroke(Theme.line, lineWidth: 1))
                }
                if let words = refusals[ask.id], !words.isEmpty {
                    ColumnText(text: words, size: 10, color: Theme.attention)
                }
            }
        }
        if !held.settled.isEmpty {
            Text(ChiefHeldRules.settledTitle)
                .font(Theme.mono(10).weight(.semibold))
                .foregroundStyle(Theme.dim)
            ForEach(Array(held.settled.enumerated()), id: \.offset) { _, done in
                VStack(alignment: .leading, spacing: 2) {
                    ColumnText(text: "\(done.who): \(done.question)", size: 10,
                               color: Theme.dim)
                    ColumnText(text: ChiefHeldRules.answerLine(done.answer), size: 10,
                               color: Theme.faint)
                }
            }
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
                                ColumnPress.settle(Set(group.asks.map(\.id)))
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
            // As wide as the column and as tall as the questions: the column
            // owns the one scroll (`ChiefColumn.scrolled`).
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity)
        .background(Theme.bg)
        .onChange(of: asks.map(\.id)) { _, ids in
            picks = picks.filter { ids.contains($0.key) }
        }
    }

    private func refusal(_ words: String) -> some View {
        ColumnText(text: words, size: 10, color: Theme.attention)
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
                        ColumnPress.settle([ask.id])
                        otherText = ""
                        otherFor = otherFor == ask.id ? nil : ask.id
                    }
                }
                Button("Answer in chat") { ColumnPress.settle([ask.id]); onChat(ask) }
                Button("Dismiss") { ColumnPress.settle([ask.id]); onDismiss(ask) }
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
                ColumnPress.settle([ask.id])
                Task { @MainActor in refusals[ask.id] = await onSnooze(ask, "wake") }
            }
        } else if ChiefQueueRules.canSnooze(ask), !snoozeChoices.isEmpty {
            Menu(ChiefQueueRules.snoozeLabel) {
                ForEach(snoozeChoices, id: \.key) { choice in
                    Button(choice.label) {
                        ColumnPress.settle([ask.id])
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
            ColumnText(text: ask.about, size: 11, color: Theme.muted)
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
                ColumnText(text: part.question, size: 12, color: Theme.text)
                ForEach(Array(part.options.enumerated()), id: \.offset) { optIndex, option in
                    partOption(ask, part: index, index: optIndex, option: option,
                               selected: current[index].option == optIndex + 1)
                }
                TextField("Other\u{2026}", text: Binding(
                    get: { current[index].text },
                    set: { words in
                        // A pick still waiting lands first, then the words.
                        ColumnPress.settle([ask.id])
                        var next = picks[ask.id] ?? current
                        next[index] = ChiefQueueRules.PartPick(option: 0, text: words)
                        picks[ask.id] = next
                    }))
                    .textFieldStyle(.roundedBorder)
                    .font(Theme.mono(11))
            }
        }
        Button(ChiefQueueRules.sendAnswersLabel) {
            // A pick made on an option's words and still waiting counts.
            ColumnPress.settle([ask.id])
            let sent = picks[ask.id] ?? current
            guard ChiefQueueRules.canSend(parts: ask.questions, picks: sent) else { return }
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
        ChiefOptionRow(option: option, recommended: index == ChiefQueueRules.recommendedIndex,
                       prominent: false, selected: selected, subject: ask.id) {
            var next = picks[ask.id]
                ?? Array(repeating: ChiefQueueRules.PartPick(), count: ask.questions.count)
            next[part] = ChiefQueueRules.PartPick(option: index + 1, text: "")
            picks[ask.id] = next
        }
    }

    @ViewBuilder
    private func singleBody(_ ask: ChiefAsk) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if !ask.about.isEmpty {
                ColumnText(text: ask.about, size: 11, color: Theme.muted)
            }
            ColumnText(text: ask.question, size: 12, color: Theme.text)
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

    private func optionButton(_ ask: ChiefAsk, index: Int, option: ChiefAsk.Option) -> some View {
        let recommended = index == ChiefQueueRules.recommendedIndex
        return ChiefOptionRow(option: option, recommended: recommended,
                              prominent: recommended, selected: nil, subject: ask.id) {
            Task { @MainActor in
                refusals[ask.id] = await onOption(ask, index + 1)
            }
        }
    }

    private func sendOther(_ ask: ChiefAsk) {
        ColumnPress.settle([ask.id])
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

/// One answer: the words, selectable, on a button of its own size. The
/// system's bordered styles hold a macOS button to one line, and words inside
/// a `Button` cannot be selected — so the button is the row's ground (the
/// keyboard and VoiceOver press it, and so does a click on the row's empty
/// space or circle), and a click on the words presses only when it was plainly
/// a press.
struct ChiefOptionRow: View {
    let option: ChiefAsk.Option
    let recommended: Bool
    /// The accent fill of a one-question item's recommended answer.
    let prominent: Bool
    /// A part option's radio; nil for an answer that is sent at once.
    let selected: Bool?
    /// The item it answers.
    var subject = ""
    let pick: () -> Void

    @State private var pressing = false
    @Environment(\.isEnabled) private var enabled

    private var ink: Color { prominent ? Theme.accentInk : Theme.text }

    /// The words drawn: the tagged option says "recommended" once, by its tag.
    private var name: String {
        recommended ? CommChat.optionLabel(option.label) : option.label
    }
    private var explanation: String {
        recommended ? CommChat.optionLabel(option.detail) : option.detail
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 6) {
                if let selected {
                    Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                        .font(Theme.mono(10))
                        .foregroundStyle(ink)
                        .allowsHitTesting(false)
                }
                words(name, size: 11, weight: .semibold, color: ink)
                if recommended {
                    Text(ChiefQueueRules.recommendedMark)
                        .font(Theme.mono(9))
                        .foregroundStyle(ink)
                        .opacity(0.75)
                        .fixedSize()
                        .allowsHitTesting(false)
                }
            }
            if !explanation.isEmpty {
                words(explanation, size: 10,
                      color: prominent ? Theme.accentInk.opacity(0.8) : Theme.dim)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 8)
        .padding(.vertical, 5)
        .background {
            // A newer press: whatever waits on another option is settled.
            Button {
                ColumnPress.settle([subject])
                pick()
            } label: { Color.clear }
                .buttonStyle(ChiefOptionStyle(prominent: prominent))
                .accessibilityLabel([name,
                                     recommended ? ChiefQueueRules.recommendedMark : "",
                                     explanation]
                    .filter { !$0.isEmpty }.joined(separator: ". "))
                .accessibilityAddTraits(selected == true ? .isSelected : [])
        }
        .opacity(pressing ? 0.7 : 1)
        .clickable()
    }

    private func words(_ text: String, size: CGFloat,
                       weight: NSFont.Weight = .regular,
                       color: Color) -> some View {
        ColumnText(text: text, size: size, weight: weight, color: color,
                   linkColor: prominent ? Theme.accentInk : nil,
                   onPress: { if enabled { pick() } },
                   onPressing: { pressing = $0 },
                   pressIsLocal: selected != nil, pressSubject: subject)
    }
}

/// The answer's ground: the accent fill for the recommended one, the hairline
/// for the rest, with its pressed and disabled looks.
private struct ChiefOptionStyle: ButtonStyle {
    let prominent: Bool

    func makeBody(configuration: Configuration) -> some View {
        Face(configuration: configuration, prominent: prominent)
    }

    private struct Face: View {
        let configuration: Configuration
        let prominent: Bool
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            configuration.label
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(prominent ? Theme.accent : Theme.hair,
                            in: RoundedRectangle(cornerRadius: 6))
                .contentShape(RoundedRectangle(cornerRadius: 6))
                .opacity(!enabled ? 0.45 : (configuration.isPressed ? 0.7 : 1))
        }
    }
}
