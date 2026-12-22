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
    /// The tab bar's label: three letters, so five tabs still fit.
    static let tabLabel = "Chief Agent"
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
/// Every press is `PhoneActions.chiefQueueAnswer` through `client.post` (the
/// sealed door, the receipt token), at home and away.
struct ChiefQueueView: View {
    @ObservedObject var client: PhoneClient
    let items: [ChiefQueueItem]
    /// What Snooze offers, as the Mac sent it; empty hides the control.
    var snoozeChoices: [ChiefQueueSnoozeChoice] = []
    /// The cards on the board: what **Open the card** shows.
    var cards: [BoardCard] = []
    @EnvironmentObject private var sheets: PhoneSheetRouter
    @Environment(\.openURL) private var openURL

    @State private var otherFor: String?
    @State private var otherText = ""
    @State private var refusals: [String: String] = [:]
    @State private var sending = false
    /// Each several-part item's picks, by item id.
    @State private var picks: [String: [ChiefQueuePane.PartPick]] = [:]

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
                            DecryptButton(ChiefQueuePane.answerAllLabel) {
                                send(["group": group.key], refusalKey: group.key)
                            }
                            .font(Theme.Text.meta.mono())
                            .foregroundStyle(Theme.accent)
                            .frame(minHeight: 44)
                            .disabled(sending)
                            if let words = refusals[group.key], !words.isEmpty {
                                refusal(words)
                            }
                        }
                        ForEach(group.items) { item in
                            card(item)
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
        }
    }

    private func refusal(_ words: String) -> some View {
        Text(words)
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.attention)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func meta(_ item: ChiefQueueItem) -> String {
        let expiry = ChiefQueuePane.expiresLine(item, now: Date())
        return expiry.isEmpty ? item.who : "\(item.who) \u{00B7} \(expiry)"
    }

    private func card(_ item: ChiefQueueItem) -> some View {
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
                singleBody(item)
            } else {
                partsBody(item)
            }
            openButton(item)
            if let words = refusals[item.id], !words.isEmpty { refusal(words) }
            snoozeRow(item)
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
    private func snoozeRow(_ item: ChiefQueueItem) -> some View {
        if item.snoozedUntil > 0 {
            DecryptButton(ChiefQueuePane.bringBackLabel) {
                send(["id": item.id, "choice": "wake"], refusalKey: item.id,
                     action: PhoneActions.chiefQueueSnooze)
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.accent)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(sending)
        } else if ChiefQueuePane.canSnooze(item), !snoozeChoices.isEmpty {
            Menu(ChiefQueuePane.snoozeLabel) {
                ForEach(snoozeChoices, id: \.key) { choice in
                    DecryptButton(choice.label) {
                        send(["id": item.id, "choice": choice.key],
                             refusalKey: item.id,
                             action: PhoneActions.chiefQueueSnooze)
                    }
                }
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44, alignment: .leading)
            .disabled(sending)
        }
    }

    /// One part per heading, one pick or one typed line each, one Send. The
    /// press posts `option_N` / `text_N` (the sealed door's strings only).
    @ViewBuilder
    private func partsBody(_ item: ChiefQueueItem) -> some View {
        let current = picks[item.id]
            ?? Array(repeating: ChiefQueuePane.PartPick(), count: item.questions.count)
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
                               selected: current[index].option == optIndex + 1)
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
            send(fields, refusalKey: item.id) { picks[item.id] = nil }
        }
        .font(Theme.Text.meta.mono(.medium))
        .frame(minHeight: 44)
        .disabled(sending
                  || !ChiefQueuePane.canSend(parts: item.questions, picks: current))
    }

    private func partOption(_ item: ChiefQueueItem, part: Int, index: Int,
                            option: ChiefQueueItem.Option, selected: Bool) -> some View {
        let recommended = index == 0
        return DecryptButton(action: {
            var next = picks[item.id]
                ?? Array(repeating: ChiefQueuePane.PartPick(), count: item.questions.count)
            next[part] = ChiefQueuePane.PartPick(option: index + 1, text: "")
            picks[item.id] = next
        }) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Image(systemName: selected ? "largecircle.fill.circle" : "circle")
                        .accessibilityHidden(true)
                    Text(option.label)
                        .font(Theme.Text.meta.mono(.medium))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if recommended {
                        Text(ChiefQueuePane.recommendedMark)
                            .font(Theme.Text.micro.mono())
                            .opacity(0.75)
                    }
                }
                if !option.detail.isEmpty {
                    Text(option.detail)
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
        .disabled(sending)
    }

    @ViewBuilder
    private func singleBody(_ item: ChiefQueueItem) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(item.question)
                .font(Theme.Text.meta.mono(.medium))
                .foregroundStyle(Theme.text)
                .fixedSize(horizontal: false, vertical: true)
            ForEach(Array(item.options.enumerated()), id: \.offset) { index, option in
                optionButton(item, index: index, option: option)
            }
            if otherFor == item.id {
                HStack(spacing: 8) {
                    TextField("Your answer", text: $otherText)
                        .textFieldStyle(.roundedBorder)
                        .font(Theme.Text.meta.mono())
                        .submitLabel(.send)
                        .hidesKeyboard()
                        .onSubmit { sendOther(item) }
                    DecryptButton(ChiefQueuePane.sendLabel) { sendOther(item) }
                        .font(Theme.Text.meta.mono(.medium))
                        .frame(minHeight: 44)
                        .disabled(sending
                                  || otherText.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
            DecryptButton(ChiefQueuePane.otherLabel) {
                otherText = ""
                otherFor = otherFor == item.id ? nil : item.id
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44, alignment: .leading)
        }
    }

    private func optionButton(_ item: ChiefQueueItem, index: Int,
                              option: ChiefQueueItem.Option) -> some View {
        let recommended = index == 0
        return DecryptButton(action: {
            send(["id": item.id, "option": String(index + 1)], refusalKey: item.id)
        }) {
            VStack(alignment: .leading, spacing: 2) {
                HStack(spacing: 6) {
                    Text(option.label)
                        .font(Theme.Text.meta.mono(.medium))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if recommended {
                        Text(ChiefQueuePane.recommendedMark)
                            .font(Theme.Text.micro.mono())
                            .opacity(0.75)
                    }
                }
                if !option.detail.isEmpty {
                    Text(option.detail)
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
        .disabled(sending)
    }

    private func sendOther(_ item: ChiefQueueItem) {
        let words = otherText.trimmingCharacters(in: .whitespaces)
        guard !words.isEmpty else { return }
        send(["id": item.id, "text": words], refusalKey: item.id) {
            otherFor = nil
            otherText = ""
        }
    }

    private func send(_ fields: [String: String], refusalKey: String,
                      action: String = PhoneActions.chiefQueueAnswer,
                      landed: @escaping () -> Void = {}) {
        guard !sending else { return }
        sending = true
        Task { @MainActor in
            let result = await client.post(action: action, fields: fields)
            sending = false
            refusals[refusalKey] = result.ok ? "" : result.detail
            if result.ok { landed() }
        }
    }
}
