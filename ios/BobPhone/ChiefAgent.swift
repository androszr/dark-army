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
    static let tabLabel = "Chief Agent"
    /// The tab bar's icon, the Mac rail tile's twin.
    static let tabSymbol = "briefcase"
    static let openVerb = "Open Bob"
    static let opening = "Opening Bob\u{2026}"
    static let intro = "Bob is your Chief Agent. Tell him what you want done: he files and starts cards, hands work to Lead Agents and Support Agents, and keeps you briefed on everything that happens."

    /// His portrait, the brand folder's `chief-agent.png`, through the
    /// cast's own cache.
    static var portrait: UIImage? { Cast.portrait("chief") }
}

/// The Chief Agent tab's header: his face, his name and the conversation's state.
struct ChiefAgentHeader: View {
    let status: String

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 10) {
                ChiefAgentFace(size: 34)
                VStack(alignment: .leading, spacing: 2) {
                    Text(ChiefAgent.title)
                        .font(Theme.Text.meta.mono(.semibold))
                        .foregroundStyle(Theme.phosphorBright)
                    Text(status)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(Theme.dim)
                }
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 14)
            .frame(minHeight: 48)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("\(ChiefAgent.title), \(status)")
            Rectangle().fill(Theme.hair).frame(height: 1)
        }
    }
}

/// His face in a square, the phone's portrait idiom.
struct ChiefAgentFace: View {
    var size: CGFloat = 34

    var body: some View {
        ZStack {
            Rectangle().fill(Theme.bg)
            if let face = ChiefAgent.portrait {
                Image(uiImage: face)
                    .resizable()
                    .interpolation(.high)
                    .scaledToFill()
                    .frame(width: size - 2, height: size - 2)
                    .clipShape(Rectangle())
            } else {
                Text(ChiefAgent.tabLabel)
                    .font(Theme.mono(size * 0.3, weight: .bold))
                    .foregroundStyle(Theme.phosphor)
            }
            Rectangle().strokeBorder(Theme.phosphor.opacity(0.6), lineWidth: 1)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The Chief Agent tab before Bob is running: his face large and what he does.
struct ChiefAgentIntro: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("# darkarmy \u{00b7} chief agent")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
                .accessibilityAddTraits(.isHeader)
            ChiefAgentFace(size: 120)
            Text(ChiefAgent.intro)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: the person's question queue

/// The Chief Agent tab's **Queue | Chat** switch and the queue's words.
enum ChiefQueuePane: Equatable {
    case queue
    case chat

    /// Queue when the queue holds anything at the visit's start, else Chat.
    static func initial(count: Int) -> ChiefQueuePane { count > 0 ? .queue : .chat }

    static func queueLabel(count: Int) -> String { "Queue \u{00B7} \(count)" }

    /// The segment's label: the awake count, and `1 snoozed` beside it when
    /// anything is snoozed (`countWords`).
    static func queueLabel(awake: Int, snoozed: Int) -> String {
        snoozed > 0
            ? "Queue \u{00B7} \(countWords(awake: awake, snoozed: snoozed))"
            : queueLabel(count: awake)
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
    static let chatLabel = "Chat"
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
    let items: [ChiefQueueItem]
    /// What Snooze offers, as the Mac sent it; empty hides the control.
    var snoozeChoices: [ChiefQueueSnoozeChoice] = []
    /// The cards on the board: what **Open the card** shows.
    var cards: [BoardCard] = []
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.openURL) private var openURL
    @Environment(\.dynamicTypeSize) private var typeSize

    /// Other's open state and typed text, by item id, so typing on one
    /// question is never cleared by another.
    @State private var otherOpen: [String: Bool] = [:]
    @State private var otherText: [String: String] = [:]
    /// Each several-part item's picks, by item id.
    @State private var picks: [String: [ChiefQueuePane.PartPick]] = [:]
    /// A press between the tap and its record (Face ID, from away), by scope.
    @State private var pressing: [String: ChiefQueueSend.Pick] = [:]
    /// The phone's own refusal of a press that left no record, by scope.
    @State private var declined: [String: ChiefQueueSend.State] = [:]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if items.isEmpty {
                    Text(ChiefQueuePane.emptyLine)
                        .font(Theme.Text.meta.mono())
                        .foregroundStyle(Theme.dim)
                }
                ForEach(ChiefQueuePane.sections(items)) { section in
                    Text(ChiefQueuePane.laneTitle(section.lane))
                        .font(Theme.Text.micro.mono(.semibold))
                        .foregroundStyle(
                            section.lane == "next" || section.lane == ChiefQueuePane.snoozedLane
                                ? Theme.dim : Theme.needsYou)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(section.groups) { group in
                        if group.bulk {
                            answerAll(group)
                        }
                        ForEach(group.items) { item in
                            card(item, state: state(item, in: group))
                        }
                    }
                }
            }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Theme.bg)
        .onChange(of: items.map(\.id)) { _, ids in
            picks = picks.filter { ids.contains($0.key) }
            otherText = otherText.filter { ids.contains($0.key) }
            otherOpen = otherOpen.filter { ids.contains($0.key) }
        }
    }

    // MARK: per-question state

    /// A tap not yet written down, then a press in play, then the phone's own
    /// refusal, then the last record's.
    private func resolved(_ scope: String,
                          _ recorded: ChiefQueueSend.State) -> ChiefQueueSend.State {
        if let pick = pressing[scope] {
            return .sending(word: ReceiptLedger.queuedLine, pick: pick)
        }
        if recorded.isSending { return recorded }
        return declined[scope] ?? recorded
    }

    private func state(_ item: ChiefQueueItem,
                       in group: ChiefQueuePane.Group) -> ChiefQueueSend.State {
        if group.bulk,
           let pick = pressing[ReceiptLedger.queueGroupScope(group.key)] {
            return .sending(word: ReceiptLedger.queuedLine, pick: pick)
        }
        return resolved(ReceiptLedger.queueScope(item.id),
                        ChiefQueueSend.state(itemId: item.id,
                                             receipts: client.receipts.receipts,
                                             pictureStamp: client.snapshot.generatedAt))
    }

    /// Disabled while any member is in play: a held-up personal pick must
    /// never be overtaken by the group's recommended one.
    @ViewBuilder
    private func answerAll(_ group: ChiefQueuePane.Group) -> some View {
        let scope = ReceiptLedger.queueGroupScope(group.key)
        let mine = resolved(scope, ChiefQueueSend.state(
            groupKey: group.key, receipts: client.receipts.receipts,
            pictureStamp: client.snapshot.generatedAt))
        let busy = mine.isSending
            || group.items.contains { state($0, in: group).isSending }
        DecryptButton(ChiefQueuePane.answerAllLabel) {
            press(["group": group.key], scope: scope, pick: .init(option: 1))
        }
        .font(Theme.Text.meta.mono())
        .foregroundStyle(Theme.accent)
        .frame(minHeight: 44)
        .disabled(busy)
        .opacity(busy ? 0.5 : 1)
        statusLine(mine, scope: scope)
    }

    /// Where this answer is, or why it did not go. Drawing the Mac's words
    /// is reading them (`readQueueNote`), the rule every screen keeps.
    @ViewBuilder
    private func statusLine(_ state: ChiefQueueSend.State, scope: String) -> some View {
        switch state {
        case .idle:
            EmptyView()
        case .sending(let word, _):
            Text(word)
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(Theme.muted)
                .fixedSize(horizontal: false, vertical: true)
        case .failed(let reason, _):
            Text(reason)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.attention)
                .fixedSize(horizontal: false, vertical: true)
                .onAppear { client.readQueueNote(for: scope) }
                .onChange(of: reason) { client.readQueueNote(for: scope) }
        }
    }

    private func meta(_ item: ChiefQueueItem) -> String {
        let expiry = ChiefQueuePane.expiresLine(item, now: Date())
        return expiry.isEmpty ? item.who : "\(item.who) \u{00B7} \(expiry)"
    }

    private func card(_ item: ChiefQueueItem,
                      state: ChiefQueueSend.State) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(meta(item))
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.dim)
            if item.snoozedUntil > 0 {
                Text(ChiefQueuePane.backAtLine(item))
                    .font(Theme.Text.micro.mono(.semibold))
                    .foregroundStyle(Theme.muted)
            }
            if !item.about.isEmpty {
                Text(item.about)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if item.questions.isEmpty {
                singleBody(item, state: state)
            } else {
                partsBody(item, state: state)
            }
            openButton(item)
            statusLine(state, scope: ReceiptLedger.queueScope(item.id))
            snoozeRow(item, busy: state.isSending)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
    }

    /// One Open button: the item's link (host shown), else its card on the
    /// board. Nothing when neither holds. Opening is local.
    @ViewBuilder
    private func openButton(_ item: ChiefQueueItem) -> some View {
        if let url = ChiefLink.url(item.link) {
            DecryptButton(ChiefLink.label(url)) { openURL(url) }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.accent)
                .frame(minHeight: 44, alignment: .leading)
        } else if !item.cardId.isEmpty,
                  let card = cards.first(where: { $0.id == item.cardId }) {
            DecryptButton(ChiefLink.cardLabel) { sheets.show(.card(card)) }
                .font(Theme.Text.meta.mono())
                .foregroundStyle(Theme.accent)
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
            .foregroundStyle(Theme.accent)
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
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        }
    }

    /// One part per heading, one pick or one typed line each, one Send. The
    /// press posts `option_N` / `text_N` (the sealed door's strings only).
    @ViewBuilder
    private func partsBody(_ item: ChiefQueueItem,
                           state: ChiefQueueSend.State) -> some View {
        let current = partPicks(item, state: state)
        let busy = state.isSending
        ForEach(Array(item.questions.enumerated()), id: \.offset) { index, part in
            VStack(alignment: .leading, spacing: 6) {
                if !part.header.isEmpty {
                    Text(part.header.uppercased())
                        .font(Theme.Text.micro.mono(.semibold))
                        .foregroundStyle(Theme.muted)
                }
                Text(part.question)
                    .font(Theme.Text.meta.mono(.medium))
                    .foregroundStyle(Theme.text)
                    .fixedSize(horizontal: false, vertical: true)
                ForEach(Array(part.options.enumerated()), id: \.offset) { optIndex, option in
                    partOption(item, part: index, index: optIndex, option: option,
                               current: current, busy: busy)
                }
                TextField(ChiefQueuePane.otherLabel, text: Binding(
                    get: { current[index].text },
                    set: { words in
                        var next = current
                        next[index] = ChiefQueuePane.PartPick(option: 0, text: words)
                        picks[item.id] = next
                    }))
                    .textFieldStyle(.roundedBorder)
                    .font(Theme.Text.meta.mono())
                    .hidesKeyboard()
                    .disabled(busy)
                    .opacity(busy ? 0.5 : 1)
            }
        }
        DecryptButton(ChiefQueuePane.sendAnswersLabel) {
            var fields = ["id": item.id]
            for (index, pick) in current.enumerated() {
                if pick.option > 0 {
                    fields["option_\(index + 1)"] = String(pick.option)
                } else {
                    let words = pick.text.trimmingCharacters(in: .whitespaces)
                    if !words.isEmpty { fields["text_\(index + 1)"] = words }
                }
            }
            picks[item.id] = current
            press(fields, scope: ReceiptLedger.queueScope(item.id),
                  pick: .init(parts: current))
        }
        .font(Theme.Text.meta.mono(.medium))
        .frame(minHeight: 44)
        .disabled(busy
                  || !ChiefQueuePane.canSend(parts: item.questions, picks: current))
        .opacity(busy ? 0.5 : 1)
    }

    /// What the person has picked here, else what the last press carried.
    private func partPicks(_ item: ChiefQueueItem,
                           state: ChiefQueueSend.State) -> [ChiefQueuePane.PartPick] {
        let held = picks[item.id] ?? state.pick.parts
        return (0..<item.questions.count).map {
            $0 < held.count ? held[$0] : ChiefQueuePane.PartPick()
        }
    }

    private func partOption(_ item: ChiefQueueItem, part: Int, index: Int,
                            option: ChiefQueueItem.Option,
                            current: [ChiefQueuePane.PartPick],
                            busy: Bool) -> some View {
        let recommended = index == 0
        let selected = current[part].option == index + 1
        return DecryptButton(action: {
            var next = current
            next[part] = ChiefQueuePane.PartPick(option: index + 1, text: "")
            picks[item.id] = next
        }) {
            let detail = recommended ? CommChat.optionLabel(option.detail) : option.detail
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                        .accessibilityHidden(true)
                    optionName(option, recommended: recommended)
                }
                if recommended && typeSize.isAccessibilitySize { recommendedTag }
                if !detail.isEmpty {
                    Text(detail)
                        .font(Theme.Text.micro.mono())
                        .opacity(0.8)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .foregroundStyle(selected ? Theme.accentInk : Theme.accent)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .background(selected ? Theme.accent : Theme.accent.opacity(0.08))
            .overlay(Rectangle().stroke(Theme.accent.opacity(0.35), lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(busy)
        .opacity(busy ? 0.5 : 1)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    @ViewBuilder
    private func singleBody(_ item: ChiefQueueItem,
                            state: ChiefQueueSend.State) -> some View {
        let busy = state.isSending
        let typed = otherText[item.id] ?? state.pick.text
        let open = otherOpen[item.id] ?? !state.pick.text.isEmpty
        VStack(alignment: .leading, spacing: 8) {
            Text(item.question)
                .font(Theme.Text.meta.mono(.medium))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(Array(item.options.enumerated()), id: \.offset) { index, option in
                optionButton(item, index: index, option: option,
                             selected: state.pick.option == index + 1, busy: busy)
            }
            if open {
                HStack(spacing: 8) {
                    TextField("Your answer", text: Binding(
                        get: { typed },
                        set: { otherText[item.id] = $0 }))
                        .textFieldStyle(.roundedBorder)
                        .font(Theme.Text.meta.mono())
                        .submitLabel(.send)
                        .hidesKeyboard()
                        .onSubmit { if !busy { sendOther(item, words: typed) } }
                        .disabled(busy)
                    DecryptButton(ChiefQueuePane.sendLabel) {
                        sendOther(item, words: typed)
                    }
                    .font(Theme.Text.meta.mono(.medium))
                    .frame(minHeight: 44)
                    .disabled(busy
                              || typed.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                .opacity(busy ? 0.5 : 1)
            }
            DecryptButton(ChiefQueuePane.otherLabel) {
                otherOpen[item.id] = !open
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(busy)
            .opacity(busy ? 0.5 : 1)
        }
    }

    private func optionButton(_ item: ChiefQueueItem, index: Int,
                              option: ChiefQueueItem.Option, selected: Bool,
                              busy: Bool) -> some View {
        let recommended = index == 0
        return DecryptButton(action: {
            press(["id": item.id, "option": String(index + 1)],
                  scope: ReceiptLedger.queueScope(item.id),
                  pick: .init(option: index + 1))
        }) {
            let detail = recommended ? CommChat.optionLabel(option.detail) : option.detail
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    if selected {
                        Image(systemName: "checkmark")
                            .font(Theme.Text.meta.mono(.medium))
                            .accessibilityHidden(true)
                    }
                    optionName(option, recommended: recommended)
                }
                if recommended && typeSize.isAccessibilitySize { recommendedTag }
                if !detail.isEmpty {
                    Text(detail)
                        .font(Theme.Text.micro.mono())
                        .opacity(0.8)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            .foregroundStyle(recommended ? Theme.accentInk : Theme.accent)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .background(recommended ? Theme.accent : Theme.accent.opacity(0.08))
            .overlay(Rectangle().stroke(Theme.accent.opacity(0.35), lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(busy)
        .opacity(busy ? 0.5 : 1)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }

    /// An option's name, with the tag beside it where there is room. At the
    /// largest text sizes the caller draws the tag under it instead.
    @ViewBuilder
    private func optionName(_ option: ChiefQueueItem.Option,
                            recommended: Bool) -> some View {
        Text(recommended ? CommChat.optionLabel(option.label) : option.label)
            .font(Theme.Text.meta.mono(.semibold))
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
        if recommended && !typeSize.isAccessibilitySize { recommendedTag }
    }

    private var recommendedTag: some View {
        Text(ChiefQueuePane.recommendedMark)
            .font(Theme.Text.micro.mono())
            .opacity(0.75)
    }

    private func sendOther(_ item: ChiefQueueItem, words typed: String) {
        let words = typed.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return }
        otherText[item.id] = typed
        otherOpen[item.id] = true
        press(["id": item.id, "text": words],
              scope: ReceiptLedger.queueScope(item.id),
              pick: .init(text: words))
    }

    /// Write the press down and hand it to the one ordered sender. Only this
    /// question waits; the phone's own refusal is said on it and keeps the pick.
    private func press(_ fields: [String: String],
                       action: String = PhoneActions.chiefQueueAnswer,
                       scope: String, pick: ChiefQueueSend.Pick = .init()) {
        guard pressing[scope] == nil else { return }
        pressing[scope] = pick
        declined[scope] = nil
        Task { @MainActor in
            let result = await client.enqueue(action: action, fields: fields,
                                              scope: scope)
            pressing[scope] = nil
            if !result.ok {
                declined[scope] = .failed(reason: result.detail, pick: pick)
            }
        }
    }
}
