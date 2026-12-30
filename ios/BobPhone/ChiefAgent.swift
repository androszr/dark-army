import SwiftUI
import UIKit

/// **Bob, the Chief Agent** (`plans/2026-12-20-chief-agent.md`): the
/// phone's **Chief Agent** tab, where the person delegates everything through one
/// conversation (`CommView(chief: true)`, `PhoneActions.chiefOpen`). Every
/// word a person reads about him lives here: the persona's name may stand
/// only in the closed list of files `test_product_name.py` keeps.
enum ChiefAgent {
    static let persona = "Bob"
    static let role = "Chief Agent"
    static let title = "Bob \u{2014} Chief Agent"
    /// The tab bar's label.
    static let tabLabel = "Chief"
    /// The tab bar's icon, the Mac rail tile's twin.
    static let tabSymbol = "briefcase"
    static let intro = "Bob is your Chief Agent. Tell him what you want done: he files and starts cards, hands work to Lead Agents and Support Agents, and keeps you briefed on everything that happens."
}

/// His off, starting and empty pages: his portrait, one heading, one line and
/// what can be done about it.
struct ChiefAgentIntro: View {
    enum Page { case older, off, starting, empty }

    var page: Page = .off
    var line = ""
    /// Off: start him. Empty: a starter was pressed, `fills` for one the
    /// person finishes himself.
    var start: () -> Void = {}
    var starter: (String, Bool) -> Void = { _, _ in }

    static let offTitle = "The Chief Agent is off"
    static let startVerb = "Start the Chief Agent"
    static let readyingTitle = "He is getting ready"
    static let readyingLine = "You can already write."
    static let olderLine = "This Mac's Dark Army is too old for Lead Agents."
    /// Label, line, and whether it only fills the field.
    static let starters: [(label: String, line: String, fills: Bool)] = [
        ("What needs me?", "What needs me right now?", false),
        ("What finished?", "What finished?", true),
        ("Plan something new", "Plan something new: ", true),
    ]

    private var title: String {
        switch page {
        case .older: return ChiefAgent.role
        case .off: return Self.offTitle
        case .starting: return Self.readyingTitle
        case .empty: return ChatPageRules.greeting(
            hour: Calendar.current.component(.hour, from: Date()))
        }
    }

    private var detail: String {
        switch page {
        case .older: return Self.olderLine
        case .off: return ChiefAgent.intro
        case .starting: return Self.readyingLine
        case .empty: return line
        }
    }

    var body: some View {
        VStack(spacing: Look.Size.gap) {
            // The round face the bar wears, its ring the same circle.
            LookFace(slug: "chief",
                     state: page == .off || page == .older ? .quiet : .working,
                     size: 96)
                .accessibilityHidden(true)
            Text(title)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(detail)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if page == .off {
                DecryptButton(Self.startVerb, action: start)
                    .buttonStyle(.look(.main))
            }
            if page == .empty {
                ForEach(Self.starters, id: \.label) { item in
                    DecryptButton(item.label) { starter(item.line, item.fills) }
                        .buttonStyle(.look(.plain, wide: true))
                }
            }
        }
        .multilineTextAlignment(.center)
        .padding(.horizontal, 30)
        .padding(.vertical, Look.Size.edge)
        .frame(maxWidth: .infinity)
    }
}

/// The Chief Agent tab's Queue side: the line about his own question over the
/// queue, in place under the switch. Nothing here is pushed but Needs you.
struct ChiefQueueSide: View {
    @ObservedObject var client: PhoneClient
    /// The tab the Needs you page belongs to.
    let page: PhoneTab
    let desk: ChiefQueueDesk
    /// `ChatPageRules.hisLine`, `""` while he asks nothing.
    var hisLine = ""
    var openChat: () -> Void = {}
    @ObservedObject private var router = PhoneRouter.shared
    @State private var showingNeedsYou = false

    private var mission: MissionSection { client.snapshot.mission }

    var body: some View {
        VStack(spacing: 0) {
            // Outside the scroll, so it never goes out of sight.
            if !hisLine.isEmpty {
                LookRow(symbol: "exclamationmark.bubble", title: hisLine,
                        detail: "Answer in Chat", opens: openChat, tone: .needsYou)
                    .background(ChatFrameMark(kind: "his-ask"))
                    .padding(.horizontal, Look.Size.edge)
                    .padding(.vertical, 4)
            }
            ChiefQueueView(client: client, desk: desk, items: mission.chiefAsks,
                           snoozeChoices: mission.chiefQueueSnoozeChoices,
                           cards: client.snapshot.board.cards,
                           held: mission.chiefHeld,
                           openNeedsYou: { showingNeedsYou = true })
                .background(ChatFrameMark(kind: "queue"))
        }
        .background(ChatInk.bg)
        .navigationDestination(isPresented: $showingNeedsYou) {
            NeedsYouView(client: client, page: page)
        }
        // A link leaves the page pushed from here.
        .onChange(of: router.talkSignal) { _, _ in showingNeedsYou = false }
        .onChange(of: router.queueSignal) { _, _ in showingNeedsYou = false }
        .onAppear { PhoneAnalytics.shared.pushOverlay("chief_questions") }
        .onDisappear { PhoneAnalytics.shared.popOverlay("chief_questions") }
    }
}

/// What the queue remembers while the Chat side shows: picks, typed words and
/// presses on their way. The Chief Agent's tab owns it.
@MainActor
final class ChiefQueueDesk: ObservableObject {
    /// Other's open state and typed text, by item id, so typing on one
    /// question is never cleared by another.
    @Published var otherOpen: [String: Bool] = [:]
    @Published var otherText: [String: String] = [:]
    /// Each several-part item's picks, by item id.
    @Published var picks: [String: [ChiefQueuePane.PartPick]] = [:]
    /// The quiet line about held questions, opened in place.
    @Published var heldOpen = false
    /// The several-part item last picked in: the one the bottom bar sends.
    @Published var lastPicked: String?
    /// A press between the tap and its record (Face ID, from away), by scope.
    @Published var pressing: [String: ChiefQueueSend.Pick] = [:]
    /// The phone's own refusal of a press that left no record, by scope.
    @Published var declined: [String: ChiefQueueSend.State] = [:]

    /// Drop what belongs to questions that are no longer listed.
    func prune(_ ids: [String]) {
        let keptPicks = picks.filter { ids.contains($0.key) }
        let keptText = otherText.filter { ids.contains($0.key) }
        let keptOpen = otherOpen.filter { ids.contains($0.key) }
        if keptPicks.count != picks.count { picks = keptPicks }
        if keptText.count != otherText.count { otherText = keptText }
        if keptOpen.count != otherOpen.count { otherOpen = keptOpen }
    }
}

// MARK: the person's question queue

/// The Chief Agent tab's **Queue | Chat** switch and the queue's words.
enum ChiefQueuePane: Equatable {
    case queue
    case chat

    static let showNowLabel = "Show it to me now"
    static let settledTitle = "Settled today"

    /// The quiet line about held questions, `""` with nothing to say: the
    /// Mac's `ChiefHeldRules.line`.
    static func heldLine(waiting: Int, settled: Int) -> String {
        if waiting == 1 { return "1 question is with the Chief Agent" }
        if waiting > 1 { return "\(waiting) questions are with the Chief Agent" }
        return settled > 0 ? "The Chief Agent settled \(settled) today" : ""
    }

    /// The items that count as waiting: not snoozed.
    static func awakeCount(_ items: [ChiefQueueItem]) -> Int {
        items.filter { $0.snoozedUntil <= 0 }.count
    }

    static func snoozedCount(_ items: [ChiefQueueItem]) -> Int {
        items.filter { $0.snoozedUntil > 0 }.count
    }

    /// `2 queued`, `2 queued \u{00B7} 1 snoozed`, `1 snoozed`, `""` for none.
    /// The same words, from the same table, as the Mac's
    /// `ChiefQueueRules.countWords`.
    static func countWords(awake: Int, snoozed: Int) -> String {
        var parts: [String] = []
        if awake > 0 { parts.append("\(awake) queued") }
        if snoozed > 0 { parts.append("\(snoozed) snoozed") }
        return parts.joined(separator: " \u{00B7} ")
    }

    /// Whether Snooze is offered: an awake Blocking or Risky item.
    static func canSnooze(_ item: ChiefQueueItem) -> Bool {
        item.snoozedUntil <= 0 && (item.lane == "blocking" || item.lane == "risky")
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

    /// Send is enabled only when every part has an answer: the Mac's
    /// `ChiefQueueRules.canSend`, tested against the same table.
    static func canSend(parts: [ChiefQueuePart], picks: [PartPick]) -> Bool {
        guard !parts.isEmpty, picks.count == parts.count else { return false }
        return zip(parts, picks).allSatisfy { part, pick in
            pick.option > 0 ? pick.option <= part.options.count : pick.isAnswered
        }
    }

    /// `back at 09:00`, `back tomorrow at 09:00`; formats the Mac's time only.
    static func backAtLine(_ item: ChiefQueueItem, now: Date = Date(),
                           calendar: Calendar = .current) -> String {
        guard item.snoozedUntil > 0 else { return "" }
        let when = Date(timeIntervalSince1970: item.snoozedUntil)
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
    static let emptyLine = "Nothing is waiting for you."
    static let blockingTitle = "BLOCKING \u{00B7} an agent is waiting"
    static let riskyTitle = "RISKY \u{00B7} spends, deletes or publishes"
    static let nextTitle = "NEXT \u{00B7} the Chief Agent's suggestions"
    static let answerAllLabel = "Answer all with the recommended choice"
    static let recommendedMark = "recommended"
    static let otherLabel = "Other\u{2026}"
    static let sendLabel = "Send"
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

    /// One lane and its groups, in the order the Mac sent them.
    struct Group: Equatable, Identifiable {
        let key: String
        let bulk: Bool
        let items: [ChiefQueueItem]
        var id: String { key }
    }

    struct Section: Equatable, Identifiable {
        let lane: String
        let groups: [Group]
        var id: String { lane }
    }

    static func sections(_ items: [ChiefQueueItem]) -> [Section] {
        var lanes: [String] = []
        var keysByLane: [String: [String]] = [:]
        var members: [String: [ChiefQueueItem]] = [:]
        // A snoozed item sits in the last section, in the Mac's order.
        let snoozed = items.filter { $0.snoozedUntil > 0 }
        for item in items where item.snoozedUntil <= 0 {
            let key = item.group.isEmpty ? item.id : item.group
            if !lanes.contains(item.lane) { lanes.append(item.lane) }
            let slot = item.lane + "\u{1F}" + key
            if members[slot] == nil { keysByLane[item.lane, default: []].append(key) }
            members[slot, default: []].append(item)
        }
        var out = lanes.map { lane in
            Section(lane: lane, groups: (keysByLane[lane] ?? []).map { key in
                let list = members[lane + "\u{1F}" + key] ?? []
                return Group(key: key,
                             bulk: list.count > 1 && list.allSatisfy(\.groupBulk),
                             items: list)
            })
        }
        if !snoozed.isEmpty {
            out.append(Section(lane: snoozedLane, groups: [
                Group(key: snoozedLane, bulk: false, items: snoozed)]))
        }
        return out
    }

    /// `expires in 3 h`, `expires in 12 min`; `""` for an item that never lapses.
    static func expiresLine(_ item: ChiefQueueItem, now: Date) -> String {
        guard item.expiresAt > 0 else { return "" }
        let left = item.expiresAt - now.timeIntervalSince1970
        if left <= 0 { return "expires soon" }
        if left < 3600 {
            return "expires in \(max(1, Int((left / 60).rounded(.up)))) min"
        }
        return "expires in \(Int((left / 3600).rounded(.up))) h"
    }
}

/// The queue on the Chief Agent tab: lanes, groups, option buttons with the
/// recommended one first and marked, **Other…** and a group's answer-all.
/// A press is **queued, not awaited** (`client.enqueue`): each question reads
/// its own state off the press records (`ChiefQueueSend`), so only the one
/// being answered goes quiet and the next can be answered straight away.
struct ChiefQueueView: View {
    @ObservedObject var client: PhoneClient
    @ObservedObject var desk: ChiefQueueDesk
    let items: [ChiefQueueItem]
    /// What Snooze offers, as the Mac sent it; empty hides the control.
    var snoozeChoices: [ChiefQueueSnoozeChoice] = []
    /// The cards on the board: what **Open the card** shows.
    var cards: [BoardCard] = []
    /// What the Chief Agent still has and what he settled today.
    var held = ChiefHeld()
    var openNeedsYou: () -> Void = {}
    @ObservedObject private var presses = LookPresses.shared
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.openURL) private var openURL

    /// The *Something else* field with the caret, by item id.
    @FocusState private var editing: String?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Look.Size.gap) {
                if items.isEmpty {
                    // Before the first picture, nothing is known to be empty.
                    if client.snapshot.generatedAt == 0 {
                        LookEmptyPage(symbol: "antenna.radiowaves.left.and.right",
                                      title: "Connecting to your Mac", detail: "")
                    } else {
                        LookEmptyPage(symbol: "checkmark.circle", title: "No questions",
                                      detail: ChiefQueuePane.emptyLine)
                    }
                }
                ForEach(ChiefQueuePane.sections(items)) { section in
                    Text(ChiefQueuePane.laneTitle(section.lane))
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.muted)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(section.groups) { group in
                        if group.bulk {
                            answerAll(group)
                        }
                        ForEach(group.items) { item in
                            card(item, group: group, state: state(item, in: group))
                        }
                    }
                }
                heldBlock
                let other = client.needsYouCount
                if other > 0 {
                    LookRow(symbol: "hand.raised", title: ChatPageRules.otherNeeds(other),
                            detail: "", opens: openNeedsYou)
                }
            }
            .padding(Look.Size.edge)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(ChatInk.bg)
        // Its own inset: there only while a several-part question is open,
        // and coming or going never rebuilds the page under it.
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if heldParts == nil, let ask = barAsk {
                answersBar(ask.item, group: ask.group)
                    .background(LookFade(fromTop: false))
            } else if let held = heldParts {
                // A several-part press is undone where it was made.
                LookBarShell { undoBar(held) }
                    .background(LookFade(fromTop: false))
            }
        }
        // The view is gone while Chat shows, so it prunes on return too.
        .onAppear { desk.prune(items.map(\.id)) }
        .onChange(of: items.map(\.id)) { _, ids in desk.prune(ids) }
    }

    /// Whether the question is taken: held here or in a chat card, or written
    /// down and not yet judged.
    private func taken(_ item: ChiefQueueItem, group: ChiefQueuePane.Group) -> Bool {
        ChatAnswerHold.shared.holds(item: item.id)
            || ChiefQueueSend.inPlay(id: item.id, groupKey: group.bulk ? group.key : "",
                                     held: presses.current?.id,
                                     receipts: client.receipts.receipts,
                                     pictureStamp: client.snapshot.generatedAt)
    }

    /// The Undo where this press is the held one.
    @ViewBuilder
    private func undoBar(_ id: String) -> some View {
        if presses.current?.id == id, let press = presses.current {
            LookUndoBar(words: press.words, since: press.since) {
                presses.undo()
                PhoneAnalytics.shared.undoPressed("answer")
            }
        }
    }

    // MARK: held with the Chief Agent

    /// One quiet line that opens: who asks what, **Show it to me now**, and
    /// what he settled today. Information, so no accent and no count
    /// elsewhere.
    @ViewBuilder
    private var heldBlock: some View {
        let line = ChiefQueuePane.heldLine(waiting: held.waiting.count,
                                           settled: held.settled.count)
        if !line.isEmpty {
            DecryptButton(action: { desk.heldOpen.toggle() }) {
                HStack(spacing: 6) {
                    Image(systemName: desk.heldOpen ? "chevron.down" : "chevron.right")
                        .accessibilityHidden(true)
                    Text(line)
                }
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
                .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            if desk.heldOpen {
                ForEach(held.waiting) { ask in heldRow(ask) }
                if !held.settled.isEmpty {
                    Text(ChiefQueuePane.settledTitle)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.muted)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(Array(held.settled.enumerated()), id: \.offset) { _, done in
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(done.who): \(done.question)")
                            if !done.answer.isEmpty {
                                Text("He answered: \(done.answer)")
                            }
                        }
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private func heldRow(_ ask: ChiefHeld.Waiting) -> some View {
        let scope = ReceiptLedger.queueScope(ask.id)
        let now = resolved(scope, ChiefQueueSend.state(
            itemId: ask.id, receipts: client.receipts.receipts,
            pictureStamp: client.snapshot.generatedAt))
        return VStack(alignment: .leading, spacing: 4) {
            Text(ask.who)
                .lookFont(.fine)
                .foregroundStyle(Look.muted)
            Text(ask.question)
                .lookFont(.fine)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton(ChiefQueuePane.showNowLabel) {
                press(["id": ask.id, "choice": "wake"],
                      action: PhoneActions.chiefQueueSnooze, scope: scope)
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(ChatInk.accent)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(now.isSending)
            .opacity(now.isSending ? 0.5 : 1)
            statusLine(now, scope: scope)
        }
    }

    // MARK: per-question state

    /// A tap not yet written down, then a press in play, then the phone's own
    /// refusal, then the last record's.
    private func resolved(_ scope: String,
                          _ recorded: ChiefQueueSend.State) -> ChiefQueueSend.State {
        if let pick = desk.pressing[scope] {
            return .sending(word: ReceiptLedger.queuedLine, pick: pick)
        }
        if recorded.isSending { return recorded }
        return desk.declined[scope] ?? recorded
    }

    private func state(_ item: ChiefQueueItem,
                       in group: ChiefQueuePane.Group) -> ChiefQueueSend.State {
        if group.bulk,
           let pick = desk.pressing[ReceiptLedger.queueGroupScope(group.key)] {
            return .sending(word: ReceiptLedger.queuedLine, pick: pick)
        }
        return resolved(ReceiptLedger.queueScope(item.id),
                        ChiefQueueSend.state(itemId: item.id,
                                             receipts: client.receipts.receipts,
                                             pictureStamp: client.snapshot.generatedAt))
    }

    /// Where an *Answer all* is, and whether it may be pressed. Disabled
    /// while any member is in play: a held-up personal pick must never be
    /// overtaken by the group's recommended one.
    private func groupState(_ group: ChiefQueuePane.Group)
        -> (state: ChiefQueueSend.State, busy: Bool) {
        let mine = resolved(ReceiptLedger.queueGroupScope(group.key), ChiefQueueSend.state(
            groupKey: group.key, receipts: client.receipts.receipts,
            pictureStamp: client.snapshot.generatedAt))
        let busy = mine.isSending
            || group.items.contains { state($0, in: group).isSending }
        return (mine, busy)
    }

    private func pressAll(_ group: ChiefQueuePane.Group) {
        hold(["group": group.key], id: ChiefQueueSend.heldGroupId(group.key),
             words: "Answering all", scope: ReceiptLedger.queueGroupScope(group.key),
             expiresAt: 0) {
            let listed = Set(client.snapshot.mission.chiefAsks.map(\.id))
            return group.items.allSatisfy {
                listed.contains($0.id) && !ChatAnswerHold.shared.holds(item: $0.id)
            }
        }
    }

    @ViewBuilder
    private func answerAllState(_ group: ChiefQueuePane.Group) -> some View {
        undoBar(ChiefQueueSend.heldGroupId(group.key))
        statusLine(groupState(group).state,
                   scope: ReceiptLedger.queueGroupScope(group.key))
    }

    @ViewBuilder
    private func answerAll(_ group: ChiefQueuePane.Group) -> some View {
        if presses.current?.id != ChiefQueueSend.heldGroupId(group.key) {
            DecryptButton(ChiefQueuePane.answerAllLabel) { pressAll(group) }
                .buttonStyle(.look(.plain, wide: true))
                .disabled(groupState(group).busy)
        }
        answerAllState(group)
    }

    /// Where this answer is, or why it did not go. Drawing the Mac's words
    /// is reading them (`readQueueNote`), the rule every screen keeps.
    @ViewBuilder
    private func statusLine(_ state: ChiefQueueSend.State, scope: String) -> some View {
        switch state {
        case .idle:
            EmptyView()
        case .sending(let word, _):
            Text(word == ChiefQueueSend.waitingLine ? "Sent. Waiting for your Mac." : word)
                .lookFont(.detail, .semibold)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
        case .failed(let reason, _):
            Text(reason)
                .lookFont(.detail)
                .foregroundStyle(Look.warning)
                .fixedSize(horizontal: false, vertical: true)
                .onAppear { client.readQueueNote(for: scope) }
                .onChange(of: reason) { client.readQueueNote(for: scope) }
        }
    }

    private func meta(_ item: ChiefQueueItem) -> String {
        let expiry = ChiefQueuePane.expiresLine(item, now: Date())
        let about = cards.first { $0.id == item.cardId }?.title ?? item.about
        return [about, expiry].filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }

    private func card(_ item: ChiefQueueItem, group: ChiefQueuePane.Group,
                      state: ChiefQueueSend.State) -> some View {
        let held = ChiefQueueSend.heldId(item.id)
        let isHeld = presses.current?.id == held
        let busy = taken(item, group: group)
        return LookCard(needsYou: item.snoozedUntil <= 0 && item.lane != "next") {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 10) {
                    LookFace(slug: item.who.lowercased(),
                             state: item.lane == "next" ? .quiet : .needsYou)
                    VStack(alignment: .leading, spacing: 1) {
                        Text("\(item.who) asks")
                            .lookFont(.strong)
                            .foregroundStyle(Look.text)
                        Text(meta(item))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    .accessibilityElement(children: .combine)
                    Spacer(minLength: 0)
                    if item.lane == "risky" { LookTag(words: "Risky", tone: .needsYou) }
                }
                if item.snoozedUntil > 0 {
                    Text(ChiefQueuePane.backAtLine(item))
                        .lookFont(.detail, .semibold)
                        .foregroundStyle(Look.muted)
                }
                Group {
                    if item.questions.isEmpty {
                        singleBody(item, group: group, state: state, busy: busy)
                    } else {
                        partsBody(item, group: group, state: state, busy: busy)
                    }
                }
                // Only this card is dimmed while its answer is held.
                .lookQuiet(isHeld, dark: 0.55)
                if item.questions.isEmpty { undoBar(held) }
                openButton(item)
                statusLine(state, scope: ReceiptLedger.queueScope(item.id))
                if case .failed(_, let pick) = state, pick.option > 0 || !pick.text.isEmpty {
                    DecryptButton("Try again") {
                        var fields = ["id": item.id]
                        if pick.option > 0 {
                            fields["option"] = String(pick.option)
                        } else {
                            fields["text"] = pick.text
                        }
                        press(fields, scope: ReceiptLedger.queueScope(item.id), pick: pick)
                    }
                    .buttonStyle(.look(.plain, .small))
                    if item.questions.isEmpty {
                        DecryptButton("Edit") { edit(item, pick: pick) }
                            .buttonStyle(.look(.plain, .small))
                    }
                }
                snoozeRow(item, busy: busy)
            }
        }
    }

    /// The words of a failed answer back in the field, ready to change. The
    /// record stays, so nothing is lost until the next send replaces it.
    private func edit(_ item: ChiefQueueItem, pick: ChiefQueueSend.Pick) {
        desk.otherText[item.id] = pick.text
        desk.otherOpen[item.id] = true
        DispatchQueue.main.async { editing = item.id }
    }

    /// One Open button: the item's link (host shown), else its card on the
    /// board. Nothing when neither holds. Opening is local.
    @ViewBuilder
    private func openButton(_ item: ChiefQueueItem) -> some View {
        if let url = ChiefLink.url(item.link) {
            DecryptButton(ChiefLink.label(url)) { openURL(url) }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.accent)
                .frame(minHeight: 44, alignment: .leading)
        } else if !item.cardId.isEmpty,
                  let card = cards.first(where: { $0.id == item.cardId }) {
            DecryptButton(ChiefLink.cardLabel) { sheets.show(.card(card)) }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.accent)
                .frame(minHeight: 44, alignment: .leading)
        }
    }

    /// Snooze (a menu of the Mac's choices) or Bring back now.
    @ViewBuilder
    private func snoozeRow(_ item: ChiefQueueItem, busy: Bool) -> some View {
        if item.snoozedUntil > 0 {
            DecryptButton(ChiefQueuePane.bringBackLabel) {
                press(["id": item.id, "choice": "wake"],
                      action: PhoneActions.chiefQueueSnooze,
                      scope: ReceiptLedger.queueScope(item.id))
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(ChatInk.accent)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        } else if ChiefQueuePane.canSnooze(item), !snoozeChoices.isEmpty {
            Menu(ChiefQueuePane.snoozeLabel) {
                ForEach(snoozeChoices, id: \.key) { choice in
                    DecryptButton(choice.label) {
                        press(["id": item.id, "choice": choice.key],
                              action: PhoneActions.chiefQueueSnooze,
                              scope: ReceiptLedger.queueScope(item.id))
                    }
                }
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(ChatInk.dim)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        }
    }

    /// One part per heading, one pick or one typed line each. Send answers is
    /// the bottom bar's (`answersBar`).
    @ViewBuilder
    private func partsBody(_ item: ChiefQueueItem, group: ChiefQueuePane.Group,
                           state: ChiefQueueSend.State, busy: Bool) -> some View {
        let current = partPicks(item, state: state)
        ForEach(Array(item.questions.enumerated()), id: \.offset) { index, part in
            let options = partOptions(part)
            let chosen: String? = current[index].option > 0
                ? String(current[index].option - 1)
                : current[index].text.isEmpty ? nil : "other"
            VStack(alignment: .leading, spacing: 8) {
                Text("\(index + 1) of \(item.questions.count)")
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
                if !part.header.isEmpty {
                    Text(part.header)
                        .lookFont(.fine, .semibold)
                        .foregroundStyle(Look.muted)
                }
                Text(part.question)
                    .lookFont(.lead)
                    .foregroundStyle(Look.text)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                ForEach(options) { option in
                    LookOptionButton(option: option,
                                     look: LookOptionButton.look(of: option, in: options,
                                                                 chosen: chosen,
                                                                 pickFirst: true),
                                     checked: chosen == option.id) {
                        var next = current
                        next[index] = ChiefQueuePane.PartPick(
                            option: (Int(option.id) ?? 0) + 1, text: "")
                        desk.picks[item.id] = next
                        desk.lastPicked = item.id
                    }
                    .disabled(busy)
                }
                TextField("", text: Binding(
                    get: { current[index].text },
                    set: { words in
                        var next = current
                        next[index] = ChiefQueuePane.PartPick(option: 0, text: words)
                        desk.picks[item.id] = next
                        desk.lastPicked = item.id
                    }), prompt: Text(ChiefQueuePane.otherLabel).foregroundStyle(Look.muted))
                    .accessibilityLabel(ChiefQueuePane.otherLabel)
                    .textFieldStyle(.plain)
                    .lookFont(.body)
                    .foregroundStyle(Look.text)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .frame(minHeight: Look.Size.main)
                    .background(RoundedRectangle(cornerRadius: Look.Radius.option,
                                                 style: .continuous).fill(Look.raised))
                    .hidesKeyboard()
                    .disabled(busy)
            }
        }
    }

    private func partOptions(_ part: ChiefQueuePart) -> [LookOption] {
        part.options.enumerated().map { index, option in
            let detail = index == 0 ? CommChat.optionLabel(option.detail) : option.detail
            let mark = index == 0 ? ChiefQueuePane.recommendedMark.capitalized : ""
            return LookOption(
                id: String(index),
                label: index == 0 ? CommChat.optionLabel(option.label) : option.label,
                detail: [detail, mark].filter { !$0.isEmpty }.joined(separator: ". "),
                recommended: index == 0)
        }
    }

    /// The several-part question the bottom bar speaks for: the one last
    /// picked in while it is still open, else the first open one.
    private var barAsk: (item: ChiefQueueItem, group: ChiefQueuePane.Group)? {
        let open = partsOpen
        return open.first { $0.item.id == desk.lastPicked } ?? open.first
    }

    private var heldParts: String? {
        items.filter { !$0.questions.isEmpty }
            .map { ChiefQueueSend.heldId($0.id) }
            .first { $0 == presses.current?.id }
    }

    private var partsOpen: [(item: ChiefQueueItem, group: ChiefQueuePane.Group)] {
        ChiefQueuePane.sections(items).flatMap(\.groups).flatMap { group in
            group.items
                .filter { !$0.questions.isEmpty && !taken($0, group: group)
                    && !state($0, in: group).isSending }
                .map { (item: $0, group: group) }
        }
    }

    /// What is missing, then Send answers.
    private func answersBar(_ item: ChiefQueueItem,
                            group: ChiefQueuePane.Group) -> some View {
        let current = partPicks(item, state: state(item, in: group))
        let missing = current.filter { !$0.isAnswered }.count
        return LookBarShell {
            VStack(spacing: 8) {
                // With more than one open, which this bar is for.
                if partsOpen.count > 1, let first = item.questions.first {
                    Text("For: \(first.question)")
                        .lookFont(.fine)
                        .foregroundStyle(Look.muted)
                        .lineLimit(2)
                        .truncationMode(.tail)
                }
                if missing > 0 {
                    Text(missing == 1 ? "1 answer is missing" : "\(missing) answers are missing")
                        .lookFont(.detail)
                        .foregroundStyle(Look.muted)
                }
                DecryptButton(ChiefQueuePane.sendAnswersLabel) {
                    sendAnswers(item, picks: current)
                }
                .buttonStyle(.look(.main, wide: true))
                .disabled(!ChiefQueuePane.canSend(parts: item.questions, picks: current))
            }
        }
    }

    /// The press posts `option_N` / `text_N` (the sealed door's strings only).
    private func sendAnswers(_ item: ChiefQueueItem, picks current: [ChiefQueuePane.PartPick]) {
        var fields = ["id": item.id]
        for (index, pick) in current.enumerated() {
            if pick.option > 0 {
                fields["option_\(index + 1)"] = String(pick.option)
            } else {
                let words = pick.text.trimmingCharacters(in: .whitespaces)
                if !words.isEmpty { fields["text_\(index + 1)"] = words }
            }
        }
        desk.picks[item.id] = current
        hold(fields, id: ChiefQueueSend.heldId(item.id), words: "Sending answers",
             scope: ReceiptLedger.queueScope(item.id), expiresAt: item.expiresAt) {
            stillAsked(item.id)
        }
    }

    /// What the person has picked here, else what the last press carried.
    private func partPicks(_ item: ChiefQueueItem,
                           state: ChiefQueueSend.State) -> [ChiefQueuePane.PartPick] {
        let held = desk.picks[item.id] ?? state.pick.parts
        return (0..<item.questions.count).map {
            $0 < held.count ? held[$0] : ChiefQueuePane.PartPick()
        }
    }

    @ViewBuilder
    private func singleBody(_ item: ChiefQueueItem, group: ChiefQueuePane.Group,
                            state: ChiefQueueSend.State, busy: Bool) -> some View {
        let typed = desk.otherText[item.id] ?? state.pick.text
        let open = desk.otherOpen[item.id] ?? !state.pick.text.isEmpty
        let options = item.options.enumerated().map { index, option in
            let detail = index == 0 ? CommChat.optionLabel(option.detail) : option.detail
            let mark = index == 0 ? ChiefQueuePane.recommendedMark.capitalized : ""
            return LookOption(
                id: String(index),
                label: index == 0 ? CommChat.optionLabel(option.label) : option.label,
                detail: [detail, mark].filter { !$0.isEmpty }.joined(separator: ". "),
                recommended: index == 0)
        }
        VStack(alignment: .leading, spacing: 8) {
            Text(item.question)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            // Sent and waiting for the Mac: no buttons, however long it takes.
            if !state.isSending {
                ForEach(Array(options.enumerated()), id: \.element.id) { index, option in
                    LookOptionButton(option: option,
                                     look: LookOptionButton.look(of: option, in: options,
                                                                 chosen: nil)) {
                        hold(["id": item.id, "option": String(index + 1)],
                             id: ChiefQueueSend.heldId(item.id),
                             words: "Answering \(option.label)",
                             scope: ReceiptLedger.queueScope(item.id),
                             expiresAt: item.expiresAt) {
                            stillAsked(item.id)
                        }
                    }
                    // While *Answer all* is held its Undo comes first: a pick
                    // here would send the recommended answer for this one too.
                    .disabled(ChatAnswerHold.shared.holds(item: item.id)
                              || (group.bulk && presses.current?.id
                                  == ChiefQueueSend.heldGroupId(group.key)))
                }
                if open {
                    HStack(spacing: 8) {
                        TextField("", text: Binding(
                            get: { typed },
                            set: { desk.otherText[item.id] = $0 }),
                                  prompt: Text("Your answer").foregroundStyle(Look.muted))
                            .accessibilityLabel("Your answer")
                            .textFieldStyle(.roundedBorder)
                            .lookFont(.body)
                            .submitLabel(.send)
                            .hidesKeyboard()
                            .focused($editing, equals: item.id)
                            .onSubmit { if !busy { sendOther(item, words: typed) } }
                            .disabled(busy)
                        DecryptButton(ChiefQueuePane.sendLabel) {
                            sendOther(item, words: typed)
                        }
                        .buttonStyle(.look(.plain, .small))
                        .disabled(busy
                                  || typed.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
                LookOptionButton(option: LookOption(id: "other", label: "Something else\u{2026}",
                                                    detail: "", recommended: false),
                                 look: .plain) { desk.otherOpen[item.id] = !open }
                    .disabled(busy)
            }
        }
    }

    private func sendOther(_ item: ChiefQueueItem, words typed: String) {
        let words = typed.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return }
        desk.otherText[item.id] = typed
        desk.otherOpen[item.id] = true
        hold(["id": item.id, "text": words], id: ChiefQueueSend.heldId(item.id),
             words: "Sending your answer", scope: ReceiptLedger.queueScope(item.id),
             expiresAt: item.expiresAt) {
            stillAsked(item.id)
        }
    }

    /// Read again after Face ID: still listed, and not held by a chat card.
    private func stillAsked(_ id: String) -> Bool {
        client.snapshot.mission.chiefAsks.contains { $0.id == id }
            && !ChatAnswerHold.shared.holds(item: id)
    }

    /// An answer is held for its five seconds (`ChatHeldPress`): Face ID at the
    /// tap, then written down synchronously. A second answer sends the first.
    private func hold(_ fields: [String: String], id: String, words: String, scope: String,
                      expiresAt: Double, still: @escaping () -> Bool) {
        let client = client
        desk.declined[scope] = nil
        Task { @MainActor in
            let refusal = await ChatHeldPress.press(
                id: id, words: words,
                expiresIn: expiresAt > 0 ? expiresAt - Date().timeIntervalSince1970 : nil,
                away: client.knowsItIsAway, still: still,
                send: {
                    let result = client.enqueueHeld(action: PhoneActions.chiefQueueAnswer,
                                                    fields: fields, scope: scope)
                    if !result.ok {
                        desk.declined[scope] = .failed(reason: result.detail, pick: .init())
                    }
                })
            if !refusal.isEmpty {
                desk.declined[scope] = .failed(reason: refusal, pick: .init())
            }
        }
    }

    /// Write the press down and hand it to the one ordered sender. Only this
    /// question waits; the phone's own refusal is said on it and keeps the pick.
    private func press(_ fields: [String: String],
                       action: String = PhoneActions.chiefQueueAnswer,
                       scope: String, pick: ChiefQueueSend.Pick = .init()) {
        guard desk.pressing[scope] == nil else { return }
        desk.pressing[scope] = pick
        desk.declined[scope] = nil
        Task { @MainActor in
            let result = await client.enqueue(action: action, fields: fields,
                                              scope: scope)
            desk.pressing[scope] = nil
            if !result.ok {
                desk.declined[scope] = .failed(reason: result.detail, pick: pick)
            }
        }
    }
}
