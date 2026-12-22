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
    static let chatLabel = "Chat"
    static let emptyLine = "Nothing is waiting for you."
    static let blockingTitle = "BLOCKING \u{00B7} an agent is waiting"
    static let riskyTitle = "RISKY \u{00B7} spends, deletes or publishes"
    static let nextTitle = "NEXT \u{00B7} the Chief Agent's suggestions"
    static let answerAllLabel = "Answer all with the recommended choice"
    static let recommendedMark = "recommended"
    static let otherLabel = "Other\u{2026}"
    static let sendLabel = "Send"

    static func laneTitle(_ lane: String) -> String {
        switch lane {
        case "risky": return riskyTitle
        case "next": return nextTitle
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
        for item in items {
            let key = item.group.isEmpty ? item.id : item.group
            if !lanes.contains(item.lane) { lanes.append(item.lane) }
            let slot = item.lane + "\u{1F}" + key
            if members[slot] == nil { keysByLane[item.lane, default: []].append(key) }
            members[slot, default: []].append(item)
        }
        return lanes.map { lane in
            Section(lane: lane, groups: (keysByLane[lane] ?? []).map { key in
                let list = members[lane + "\u{1F}" + key] ?? []
                return Group(key: key,
                             bulk: list.count > 1 && list.allSatisfy(\.groupBulk),
                             items: list)
            })
        }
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

    @State private var otherFor: String?
    @State private var otherText = ""
    @State private var refusals: [String: String] = [:]
    @State private var sending = false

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
                        .foregroundStyle(section.lane == "next" ? Theme.dim : Theme.needsYou)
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
            if !item.about.isEmpty {
                Text(item.about)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(Theme.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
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
            if let words = refusals[item.id], !words.isEmpty { refusal(words) }
            DecryptButton(ChiefQueuePane.otherLabel) {
                otherText = ""
                otherFor = otherFor == item.id ? nil : item.id
            }
            .font(Theme.Text.micro.mono())
            .foregroundStyle(Theme.dim)
            .frame(minHeight: 44, alignment: .leading)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.card)
        .overlay(Rectangle().stroke(Theme.hair, lineWidth: 1))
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
                      landed: @escaping () -> Void = {}) {
        guard !sending else { return }
        sending = true
        Task { @MainActor in
            let result = await client.post(action: PhoneActions.chiefQueueAnswer,
                                           fields: fields)
            sending = false
            refusals[refusalKey] = result.ok ? "" : result.detail
            if result.ok { landed() }
        }
    }
}
