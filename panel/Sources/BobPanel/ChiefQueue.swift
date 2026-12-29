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

    static let blockingTitle = "Blocking \u{00B7} an agent is waiting"
    static let riskyTitle = "Risky \u{00B7} spends, deletes or publishes"
    static let nextTitle = "Next \u{00B7} his suggestions"

    /// The last section: what the person put off, each with its return time.
    static let snoozedLane = "snoozed"
    static let snoozedTitle = "Snoozed"
    static let wakeLabel = "Wake"
    static let sendAnswersLabel = "Send answers"
    static let recommendedMark = "recommended"
    static let emptyTitle = "No questions wait"
    static let emptyDetail = "When an agent or the Chief asks, it shows here first."
    /// A group press whose group is no longer the one that was read.
    static let listChanged = "The list changed. Look again."

    static func laneTitle(_ lane: String) -> String {
        switch lane {
        case "risky": return riskyTitle
        case "next": return nextTitle
        case snoozedLane: return snoozedTitle
        default: return blockingTitle
        }
    }

    /// A section's heading; the put-off ones say when the first is back.
    static func heading(_ section: Section, now: Date, calendar: Calendar = .current) -> String {
        guard section.lane == snoozedLane, let first = section.groups.first?.asks.first
        else { return section.title }
        let back = backAtLine(first, now: now, calendar: calendar)
        return back.isEmpty ? section.title : "\(section.title) \u{00B7} \(back)"
    }

    enum Tone { case waits, risky, quiet }

    static func laneLook(_ lane: String) -> (symbol: String, tone: Tone) {
        switch lane {
        case "risky": return ("exclamationmark.triangle.fill", .risky)
        case "next": return ("lightbulb.fill", .quiet)
        case snoozedLane: return ("moon.fill", .quiet)
        default: return ("hand.raised.fill", .waits)
        }
    }

    // MARK: - the fold

    /// Whether the queue is one line: his own question stands first, or
    /// nothing in it holds anybody up.
    static func folds(_ asks: [ChiefAsk], behindHis: Bool) -> Bool {
        !asks.isEmpty && (behindHis || !queueIsUrgent(asks))
    }

    static func foldedWords(_ asks: [ChiefAsk], behindHis: Bool) -> String {
        let awake = awakeCount(asks), snoozed = snoozedCount(asks)
        guard awake > 0 else { return "\(snoozed) snoozed" }
        let words = behindHis ? "Also queued \u{00B7} \(awake)"
            : "\(awake) question\(awake == 1 ? "" : "s") queued \u{00B7} not urgent"
        return snoozed > 0 ? "\(words) \u{00B7} \(snoozed) snoozed" : words
    }

    // MARK: - one press for several

    /// What the daemon answers for `group`: its awake items it marked, never
    /// a risky one.
    static func bulkMembers(of group: String, in asks: [ChiefAsk]) -> [ChiefAsk] {
        asks.filter {
            $0.groupBulk && $0.snoozedUntil <= 0 && $0.lane != "risky" && groupKey($0) == group
        }
    }

    static func groupPress(_ count: Int) -> String {
        count == 2 ? "Do both" : "Do all \(count)"
    }

    static func groupAnswer(_ count: Int) -> String {
        "the recommended choice for " + (count == 2 ? "both" : "all \(count)")
    }

    // MARK: - an item

    /// What an item offers beside its answers.
    enum Entry: Hashable {
        case chat, copy, link(URL), card(String), dismiss

        var title: String {
            switch self {
            case .chat: return "Answer in his chat"
            case .copy: return "Copy the question"
            case .link(let url): return ChiefLink.label(url)
            case .card: return ChiefLink.cardLabel
            case .dismiss: return "Dismiss"
            }
        }
    }

    /// Its link, else its card where that is on the board.
    static func opens(_ ask: ChiefAsk, cardIds: Set<String>) -> Entry? {
        if let url = ChiefLink.url(ask.link) { return .link(url) }
        return cardIds.contains(ask.cardId) ? .card(ask.cardId) : nil
    }

    static func menu(_ ask: ChiefAsk, cardIds: Set<String>) -> [Entry] {
        [.chat, .copy] + (opens(ask, cardIds: cardIds).map { [$0] } ?? []) + [.dismiss]
    }

    /// The question with all its choices, as plain lines.
    static func copied(_ ask: ChiefAsk) -> String {
        func lines(_ question: String, _ options: [ChiefAsk.Option]) -> [String] {
            [question] + options.enumerated().map { index, option in
                "\(index + 1). \(option.label)" + (option.detail.isEmpty ? "" : ": \(option.detail)")
            }
        }
        let body = ask.questions.isEmpty ? lines(ask.question, ask.options)
            : ask.questions.flatMap { lines($0.question, $0.options) }
        return ((ask.about.isEmpty ? [] : [ask.about]) + body).joined(separator: "\n")
    }

    /// The item as the question card draws it. Snooze is the item's own menu,
    /// with every choice the daemon offers.
    static func card(_ item: ChiefAsk, now: Date) -> Ask {
        var ask = AskModel.ask(queue: item, inColumn: true)
        ask.canSnooze = false
        let label = item.groupLabel == item.who ? "" : item.groupLabel
        if item.snoozedUntil > 0 {
            ask.since = 0
            ask.place = [label, backAtLine(item, now: now)].filter { !$0.isEmpty }
                .joined(separator: " \u{00B7} ")
            return ask
        }
        let left = item.expiresAt - now.timeIntervalSince1970
        let ends = item.lane == "next" || left < 3600 ? expiresLine(item, now: now) : ""
        if item.lane == "next" { ask.since = 0 }
        ask.place = [label, ends].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
        return ask
    }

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

    private static func section(of ask: ChiefAsk) -> String {
        ask.snoozedUntil > 0 ? snoozedLane : ask.lane
    }

    /// The order drawn: lanes and groups as the daemon sent them (first
    /// appearance), the put-off ones last, soonest return first.
    static func order(_ asks: [ChiefAsk]) -> [OrderHold<String>.Group] {
        var lanes: [String] = []
        for ask in asks where !lanes.contains(section(of: ask)) { lanes.append(section(of: ask)) }
        lanes = lanes.filter { $0 != snoozedLane } + lanes.filter { $0 == snoozedLane }
        return lanes.map { lane in
            let mine = asks.filter { section(of: $0) == lane }
            guard lane != snoozedLane else { return .init(key: lane, ids: mine.map(\.id)) }
            var groups: [String] = []
            for ask in mine where !groups.contains(groupKey(ask)) { groups.append(groupKey(ask)) }
            return .init(key: lane, ids: groups.flatMap { group in
                mine.filter { groupKey($0) == group }.map(\.id)
            })
        }
    }

    /// The queue as sections, in the daemon's order or in the one `order`
    /// holds still.
    static func sections(_ asks: [ChiefAsk],
                         order: [OrderHold<String>.Group]? = nil) -> [Section] {
        let byId = Dictionary(asks.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
        return (order ?? self.order(asks)).compactMap { lane in
            let mine = lane.ids.compactMap { byId[$0] }
            guard !mine.isEmpty else { return nil }
            if lane.key == snoozedLane {
                return Section(lane: lane.key, groups: [
                    Group(key: snoozedLane, label: "", bulk: false, asks: mine)])
            }
            var keys: [String] = []
            for ask in mine where !keys.contains(groupKey(ask)) { keys.append(groupKey(ask)) }
            return Section(lane: lane.key, groups: keys.map { key in
                let members = mine.filter { groupKey($0) == key }
                let first = members.first
                let label = first?.groupLabel ?? ""
                let together = bulkMembers(of: key, in: asks)
                return Group(key: key, label: label.isEmpty ? (first?.who ?? "") : label,
                             // The daemon answers every marked item of the
                             // group, so the press stands only beside them all.
                             bulk: members.count > 1
                                 && Set(together.map(\.id)) == Set(members.map(\.id)),
                             asks: members)
            })
        }
    }

    /// The items that count as waiting: not snoozed.
    static func awakeCount(_ asks: [ChiefAsk]) -> Int {
        asks.filter { $0.snoozedUntil <= 0 }.count
    }

    static func snoozedCount(_ asks: [ChiefAsk]) -> Int {
        asks.filter { $0.snoozedUntil > 0 }.count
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

    /// `lapses in 3 h`, `lapses in 12 min`; `""` for an item that never
    /// lapses, `lapses soon` once it is due.
    static func expiresLine(_ ask: ChiefAsk, now: Date) -> String {
        guard ask.expiresAt > 0 else { return "" }
        let left = ask.expiresAt - now.timeIntervalSince1970
        if left <= 0 { return "lapses soon" }
        if left < 3600 {
            return "lapses in \(max(1, Int((left / 60).rounded(.up)))) min"
        }
        return "lapses in \(Int((left / 3600).rounded(.up))) h"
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

/// One quiet line under the queue that opens in place: who asks what, **Show
/// it to me now**, and what he settled today. Information, never a call: no
/// needs-you colour, no hand and no count anywhere else.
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
            VStack(alignment: .leading, spacing: 10) {
                ChatCardButton { open.toggle() } label: {
                    HStack(spacing: 8) {
                        Image(systemName: "chevron.right")
                            .lookFont(.fine, .semibold)
                            .rotationEffect(.degrees(open ? 90 : 0))
                            .accessibilityHidden(true)
                        Text(line)
                            .lookFont(.detail)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(Look.muted)
                }
                .accessibilityValue(open ? "shown" : "hidden")
                if open { rows }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .environment(\.lookWordsSelect, true)
        }
    }

    @ViewBuilder
    private var rows: some View {
        ForEach(held.waiting) { ask in
            LookCard {
                VStack(alignment: .leading, spacing: 6) {
                    words(ask.who, .fine, Look.muted)
                    words(ask.question, .body, Look.text)
                    LookVerbButton(verb: LookVerb(
                        id: "show-\(ask.id)", title: ChiefHeldRules.showNowLabel, role: .plain,
                        spoken: "\(ChiefHeldRules.showNowLabel), \(ask.who)'s question",
                        action: { show(ask.id) }))
                        .fixedSize()
                    if let why = refusals[ask.id], !why.isEmpty {
                        LookRefused(words: why, dismiss: { refusals[ask.id] = nil })
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        if !held.settled.isEmpty {
            Text(ChiefHeldRules.settledTitle)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .accessibilityAddTraits(.isHeader)
            ForEach(Array(held.settled.enumerated()), id: \.offset) { _, done in
                VStack(alignment: .leading, spacing: 2) {
                    words("\(done.who): \(done.question)", .detail, Look.text)
                    let answer = ChiefHeldRules.answerLine(done.answer)
                    if !answer.isEmpty { words(answer, .detail, Look.muted) }
                }
            }
        }
    }

    private func words(_ text: String, _ style: LookType, _ ink: LookColor) -> some View {
        LookReadWords(text)
            .lookFont(style)
            .foregroundStyle(ink)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func show(_ id: String) {
        refusals[id] = nil
        Task { @MainActor in refusals[id] = await onShowNow(id) }
    }
}

/// The person's queue in the Chief Agent's column, drawn with the one
/// question card (`AskCard`); every answer goes through `AskPresses`
/// (`docs/answering-in-place.md`, *The queue*).
struct ChiefQueueList: View {
    let asks: [ChiefAsk]
    /// What Snooze offers, as the daemon sent it; empty hides the control.
    let snoozeChoices: [ChiefSnoozeChoice]
    /// He asks a question of his own, which stands first: this one folds.
    var behindHis = false
    /// Before the first picture, and while Dark Army is silent, nothing is
    /// said about an empty queue.
    var known = true
    /// Each answers with the refusal's words, `""` when it landed.
    let onSnooze: (ChiefAsk, String) async -> String
    let onDismiss: (ChiefAsk) async -> String
    let onChat: (ChiefAsk) -> Void
    /// The cards on the board, and how one is shown.
    var cardIds: Set<String> = []
    var onOpenCard: (String) -> Void = { _ in }
    @ObservedObject var presses: AskPresses = .shared

    @State private var opened = false
    @State private var refusals: [String: String] = [:]
    /// Half-typed answers and each several-part item's picks, by item id;
    /// dropped only when the id leaves the wire.
    @State private var drafts: [String: String] = [:]
    @State private var picks: [String: [ChiefQueueRules.PartPick]] = [:]
    @State private var fields: Set<String> = []
    @State private var order = OrderHold<String>()

    /// The order drawn: the live one, or the one held under the pointer.
    private var drawn: [OrderHold<String>.Group] {
        var now = order
        now.update(ChiefQueueRules.order(asks))
        return now.drawn
    }

    private var folds: Bool { ChiefQueueRules.folds(asks, behindHis: behindHis) }

    /// What a folded queue still shows: an item with a refusal to read or an
    /// answer to take back.
    private func stands(_ ask: ChiefAsk) -> Bool {
        if !folds || opened { return true }
        return refusals[ask.id]?.isEmpty == false
            || presses.state(.queue(id: ask.id)) != .open
            || presses.pressed(group: ChiefQueueRules.groupKey(ask)) != nil
    }

    private var sections: [ChiefQueueRules.Section] {
        ChiefQueueRules.sections(asks.filter(stands), order: drawn)
    }

    /// Answers given here to what is no longer listed, with what became of them.
    private func left(_ sections: [ChiefQueueRules.Section]) -> [Ask] {
        let groups = sections.flatMap(\.groups).compactMap { presses.pressed(group: $0.key)?.id }
        return presses.kept(besides: Set(asks.map { .queue(id: $0.id) }).union(groups),
                            inQueue: true)
            .filter { if case .queue = $0.id { return true } else { return false } }
    }

    var body: some View {
        TimelineView(.periodic(from: .now, by: 60)) { context in
            content(context.date)
        }
        .environment(\.lookWordsSelect, true)
        .onHover { order.hold(.pointer, $0) }
        .onReceive(NotificationCenter.default.publisher(
            for: NSMenu.didBeginTrackingNotification)) { _ in
            if order.reasons.contains(.pointer) { order.hold(.menu, true) }
        }
        .onReceive(NotificationCenter.default.publisher(
            for: NSMenu.didEndTrackingNotification)) { _ in order.hold(.menu, false) }
        .onChange(of: fields) { _, now in order.hold(.question, !now.isEmpty) }
        .onChange(of: asks, initial: true) { _, now in
            order.update(ChiefQueueRules.order(now))
            let ids = Set(now.map(\.id))
            picks = picks.filter { ids.contains($0.key) }
            drafts = drafts.filter { ids.contains($0.key) }
            refusals = refusals.filter { ids.contains($0.key) }
            fields.formIntersection(ids)
        }
        .onDisappear { OrderHold<String>.Reason.allCases.forEach { order.hold($0, false) } }
    }

    @ViewBuilder
    private func content(_ now: Date) -> some View {
        let sections = sections
        let left = left(sections)
        if !asks.isEmpty || !left.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                if folds { foldLine }
                ForEach(left) { ask in
                    LookCard { AskCard(ask: ask, from: .queue, framed: false, live: false,
                                       presses: presses) }
                }
                ForEach(sections) { section in
                    head(section, now: now)
                    ForEach(section.groups) { group in
                        self.group(group, lane: section.lane, now: now)
                    }
                }
            }
            .padding(12)
            // As wide as the column and as tall as the questions: the column
            // owns the one scroll (`ChiefColumn.scrolled`).
            .frame(maxWidth: .infinity, alignment: .leading)
        } else if known, !behindHis {
            VStack(alignment: .leading, spacing: 1) {
                Text(ChiefQueueRules.emptyTitle).lookFont(.fine, .semibold)
                Text(ChiefQueueRules.emptyDetail).lookFont(.fine)
            }
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .combine)
        }
    }

    // MARK: - the lines between

    private var foldLine: some View {
        HStack(spacing: 8) {
            Image(systemName: "tray.fill")
                .foregroundStyle(Look.muted)
                .accessibilityHidden(true)
            Text(ChiefQueueRules.foldedWords(asks, behindHis: behindHis))
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            LookVerbButton(verb: LookVerb(id: "fold", title: opened ? "Hide" : "Show",
                                          role: .quiet,
                                          spoken: opened ? "Hide the queue" : "Show the queue",
                                          action: { opened.toggle() }))
                .fixedSize()
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 4)
        .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
            .fill(Look.card))
    }

    private func head(_ section: ChiefQueueRules.Section, now: Date) -> some View {
        let look = ChiefQueueRules.laneLook(section.lane)
        return HStack(spacing: 6) {
            Image(systemName: look.symbol).accessibilityHidden(true)
            Text(ChiefQueueRules.heading(section, now: now))
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Text("\(section.groups.reduce(0) { $0 + $1.asks.count })")
        }
        .lookFont(.detail, .semibold)
        .foregroundStyle(look.tone == .waits ? Look.needsYou
                         : look.tone == .risky ? Look.warning : Look.muted)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }

    // MARK: - a group

    @ViewBuilder
    private func group(_ group: ChiefQueueRules.Group, lane: String, now: Date) -> some View {
        let waits = lane == "blocking" || lane == "risky"
        let together = presses.pressed(group: group.key)
        let state = together.map { presses.state(of: $0) } ?? .open
        if let together, state != .open {
            // While it waits its one Undo stands for all of them.
            LookCard(needsYou: waits) {
                AskCard(ask: together, from: .queue, framed: false, live: false,
                        presses: presses)
            }
        }
        if !busy(state) {
            if group.bulk, state == .open,
               group.asks.allSatisfy({ presses.state(.queue(id: $0.id)) == .open }) {
                HStack(spacing: 6) {
                    Text(group.label)
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    LookVerbButton(verb: LookVerb(
                        id: "all-\(group.key)", title: ChiefQueueRules.groupPress(group.asks.count),
                        role: .plain,
                        spoken: "\(ChiefQueueRules.groupPress(group.asks.count)), "
                            + "each with its recommended choice",
                        action: {
                            ColumnPress.settle(Set(group.asks.map(\.id)))
                            presses.answerAll(group.asks, group: group.key, from: .queue)
                        }))
                        .fixedSize()
                }
            }
            ForEach(group.asks) { item($0, waits: waits, now: now) }
        }
    }

    private func busy(_ state: AskPresses.State) -> Bool {
        switch state {
        case .held, .sending: return true
        case .open, .refused: return false
        }
    }

    // MARK: - an item

    private func item(_ ask: ChiefAsk, waits: Bool, now: Date) -> some View {
        let shown = ChiefQueueRules.card(ask, now: now)
        let state = presses.state(of: shown)
        let asleep = ask.snoozedUntil > 0
        return LookCard(needsYou: waits) {
            VStack(alignment: .leading, spacing: 9) {
                if asleep {
                    sleeping(ask, shown)
                } else if !ask.questions.isEmpty, !busy(state) {
                    parts(ask, shown, state)
                } else {
                    AskCard(ask: shown, from: .queue, framed: false,
                            onField: { field(ask.id, $0) },
                            dismiss: busy(state) ? nil : AnyView(menu(ask)),
                            draft: Binding(get: { drafts[ask.id] ?? "" },
                                           set: { drafts[ask.id] = $0 }),
                            presses: presses)
                }
                if !busy(state) { foot(ask, asleep: asleep) }
                if let words = refusals[ask.id], !words.isEmpty {
                    LookRefused(words: words, dismiss: { refusals[ask.id] = nil })
                }
            }
        }
    }

    private func field(_ id: String, _ open: Bool) {
        if open { fields.insert(id) } else { fields.remove(id) }
    }

    /// Put off: what it is, when it comes back and one way to have it now.
    private func sleeping(_ ask: ChiefAsk, _ shown: Ask) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            LookAskHead(face: shown.slug, who: "\(shown.who) asks", place: shown.place,
                        corner: AnyView(menu(ask)), state: .quiet)
            LookReadWords(ask.question)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// Its link or its card, and Snooze or Wake.
    @ViewBuilder
    private func foot(_ ask: ChiefAsk, asleep: Bool) -> some View {
        let open = ChiefQueueRules.opens(ask, cardIds: cardIds)
        let snoozes = ChiefQueueRules.canSnooze(ask) && !snoozeChoices.isEmpty
        if open != nil || snoozes || asleep {
            HStack(spacing: 6) {
                if let open {
                    LookVerbButton(verb: LookVerb(id: "open-\(ask.id)", title: open.title,
                                                  role: .plain, action: { press(open, ask) }))
                }
                if asleep {
                    LookVerbButton(verb: LookVerb(
                        id: "wake-\(ask.id)", title: ChiefQueueRules.wakeLabel, role: .plain,
                        spoken: "Wake \(ask.who)'s question",
                        action: { tell(ask) { await onSnooze(ask, "wake") } }))
                } else if snoozes {
                    Menu {
                        ForEach(snoozeChoices, id: \.key) { choice in
                            Button(choice.label) {
                                tell(ask) { await onSnooze(ask, choice.key) }
                            }
                        }
                    } label: { Label(LookWords.snooze, systemImage: "moon.fill") }
                        .menuStyle(.borderlessButton)
                        .fixedSize()
                        .clickable()
                }
                Spacer(minLength: 0)
            }
        }
    }

    private func menu(_ ask: ChiefAsk) -> some View {
        Menu {
            ForEach(ChiefQueueRules.menu(ask, cardIds: cardIds), id: \.self) { entry in
                Button(entry.title) { press(entry, ask) }
            }
        } label: { Image(systemName: "ellipsis") }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
            .clickable()
            .accessibilityLabel("More for \(ask.who)'s question")
    }

    private func press(_ entry: ChiefQueueRules.Entry, _ ask: ChiefAsk) {
        ColumnPress.settle([ask.id])
        switch entry {
        case .chat: onChat(ask)
        case .copy:
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(ChiefQueueRules.copied(ask), forType: .string)
        case .link(let url): NSWorkspace.shared.open(url)
        case .card(let id): onOpenCard(id)
        case .dismiss: tell(ask) { await onDismiss(ask) }
        }
    }

    /// A press that goes at once: its refusal stands under the item.
    private func tell(_ ask: ChiefAsk, _ send: @escaping () async -> String) {
        ColumnPress.settle([ask.id])
        refusals[ask.id] = nil
        Task { @MainActor in refusals[ask.id] = await send() }
    }

    // MARK: - several parts

    /// One part per heading, one pick or one typed line each, and one Send.
    @ViewBuilder
    private func parts(_ ask: ChiefAsk, _ shown: Ask, _ state: AskPresses.State) -> some View {
        let empty = Array(repeating: ChiefQueueRules.PartPick(), count: ask.questions.count)
        let held = picks[ask.id] ?? empty
        let current = held.count == empty.count ? held : empty
        LookAskHead(face: shown.slug, who: "\(shown.who) asks", place: shown.place,
                    since: shown.since, corner: AnyView(menu(ask)))
        if !ask.about.isEmpty {
            ColumnText(text: ask.about, size: 12, color: Theme.muted, face: .prose)
        }
        ForEach(Array(ask.questions.enumerated()), id: \.offset) { index, part in
            VStack(alignment: .leading, spacing: 4) {
                if !part.header.isEmpty {
                    Text(part.header)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.muted)
                }
                ColumnText(text: part.question, size: 13, weight: .semibold,
                           color: Theme.text, face: .prose)
                ForEach(Array(part.options.enumerated()), id: \.offset) { optIndex, option in
                    partOption(ask, part: index, index: optIndex, option: option,
                               selected: current[index].option == optIndex + 1)
                }
                TextField(LookWords.somethingElse, text: Binding(
                    get: { current[index].text },
                    set: { words in
                        // A pick still waiting lands first, then the words.
                        ColumnPress.settle([ask.id])
                        var next = picks[ask.id] ?? current
                        next[index] = ChiefQueueRules.PartPick(option: 0, text: words)
                        picks[ask.id] = next
                    }))
                    .textFieldStyle(.roundedBorder)
                    .lookFont(.body)
            }
        }
        LookVerbButton(verb: LookVerb(id: "send-\(ask.id)", title: ChiefQueueRules.sendAnswersLabel,
                                      role: .outlined, action: {
            // A pick made on an option's words and still waiting counts.
            ColumnPress.settle([ask.id])
            let sent = picks[ask.id] ?? current
            guard ChiefQueueRules.canSend(parts: ask.questions, picks: sent) else { return }
            presses.answer(shown, parts: sent, from: .queue)
        }))
            .disabled(!ChiefQueueRules.canSend(parts: ask.questions, picks: current))
        if case .refused(let why) = state {
            LookRefused(words: why,
                        retry: presses.canRetry(shown.id) ? { presses.retry(shown.id) } : nil,
                        dismiss: { presses.putAway(shown.id) })
        }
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
