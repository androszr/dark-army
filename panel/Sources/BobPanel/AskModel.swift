import Foundation

// The one ask: what waits, read by one set of rules, for every surface that
// answers in place (`docs/panel-window-contract.md`, *Answering in place*).
// Foundation only; no view.

/// The small Mac form of the iPhone's inbox entry, holding what the copied
/// `AskRules` reads.
struct PhoneInboxItem: Identifiable, Equatable {
    var wire: InboxWireKind
    var id: String
    var requestId = ""
    var answerable = true
    var answerNote = ""
    var since: Double = 0
    var choices: Int = 0
}

/// Whether a permission ask may be answered here.
enum PhoneInboxVerdict {
    static func offered(_ item: PhoneInboxItem) -> Bool {
        item.wire == .permission && !item.requestId.isEmpty && item.answerable
    }
}

/// One thing that waits on a person, with everything a card draws of it.
struct Ask: Identifiable, Equatable {
    enum Key: Hashable {
        case question(session: String), permission(request: String),
             choices(session: String), queue(id: String), item(id: String),
             decision(card: String)
    }
    var id: Key
    /// Question id, request id, the choices joined, queue id, or a parked
    /// decision's whole question: what must still be true when a held answer
    /// goes.
    var proof: String
    /// `""` for a queue item or a card.
    var session: String
    var who: String
    var slug: String
    /// "pocket-weather · <card title>".
    var place: String
    /// 0 unknown.
    var since: Double
    var question: String
    /// A queue item's background, drawn quietly above the question, else `""`.
    var about: String
    var options: [LookOptionWords]
    var permission: PermissionWords?
    var shape: AskShape
    /// The named choices at the end of a turn.
    var isChoices: Bool
    /// "Something else…".
    var takesWords: Bool
    var canSnooze: Bool
    /// Ask once, then send; no Undo.
    var risky: Bool
    /// 0 never.
    var expiresAt: Double
    /// THE decision; false also when `proof` is empty.
    var answerableHere: Bool
    /// Why not, in the daemon's words.
    var note: String
    /// The tool a permission asks about, `""` for every other ask.
    var tool = ""
    /// The Needs you entry this was read from, `""` for a queue item.
    var itemID = ""
    /// What each of a parked decision's `options` sends.
    var answers: [String] = []
    /// Words of a parked question were left out of `question`.
    var more = false
    /// The session of a parked decision's card, for its held line only:
    /// `session` stays `""`, so nothing typed to that agent drops the answer.
    var cardSession = ""

    /// The word on the held answer's analytics row.
    var kindWord: String {
        switch id {
        case .permission: return "permission"
        case .choices: return "choices"
        case .queue: return "queue"
        case .question, .item: return "question"
        case .decision: return "decision"
        }
    }
}

enum AskModel {
    /// The cut sentence of a permission card here: the reader is at the Mac.
    static let cutLine = "Shortened. Read all of it in the terminal before you allow it."
    /// The same for a question here: `AskRules.cannotType` sends its reader to
    /// the Mac, where this one already sits.
    static let cannotType =
        "Dark Army cannot type into this terminal, so answer it in the terminal itself."
    /// The separator of a choices ask's `proof`; a label is one line.
    static let choiceSeparator = "\n"

    /// Every Needs you entry as one `Ask`, order kept.
    static func asks(_ items: [InboxItem], in snapshot: Snapshot) -> [Ask] {
        var seen: Set<Ask.Key> = []
        return items.map { item in
            var ask = ask(item: item, in: snapshot)
            // One session's two entries cannot both be its one ask.
            if !seen.insert(ask.id).inserted {
                ask = plain(item, in: snapshot)
                ask.itemID = item.id
            }
            return ask
        }
    }

    /// The ask a session is stopped on, the Chief Agent's and the Leads'
    /// included (they are not on Needs you).
    static func ask(session: String, in snapshot: Snapshot) -> Ask? {
        guard let (agent, bucket) = snapshot.agents.row(session: session) else { return nil }
        if let prompt = snapshot.permissions.first(where: { $0.sessionId == session }) {
            return permissionAsk(prompt, session: session, in: snapshot)
        }
        if let question = agent.questionList.first(where: { !$0.text.isEmpty }) {
            return questionAsk(agent, question: question, in: snapshot)
        }
        if let choices = choicesAsk(agent, bucket: bucket, in: snapshot) { return choices }
        return nil
    }

    /// `inColumn`: a question without choices is answered there in words.
    /// `asleepToo`: a chat's card answers one put off as well.
    static func ask(queue: ChiefAsk, inColumn: Bool = false, asleepToo: Bool = false) -> Ask {
        let several = queue.questions.count > 1
        let inWords = inColumn && queue.questions.isEmpty
        let options = queue.options.enumerated().map { index, option in
            LookOptionWords(label: CommChat.optionLabel(option.label),
                            detail: CommChat.optionLabel(option.detail),
                            recommended: index == 0)
        }
        let asleep = queue.snoozedUntil > 0
        let awake = (asleepToo || !asleep) && !queue.id.isEmpty
        return Ask(
            id: .queue(id: queue.id), proof: queue.id, session: "", who: queue.who,
            slug: Cast.character(forNickname: queue.who), place: queue.groupLabel,
            since: queue.at, question: queue.question, about: queue.about,
            options: options, permission: nil,
            shape: several ? .openAgent(parts: queue.questions.count)
                : options.isEmpty && !inWords ? .row : .pickOne,
            isChoices: false, takesWords: !several,
            canSnooze: !asleep && ChiefQueueRules.canSnooze(queue),
            risky: queue.lane == "risky", expiresAt: queue.expiresAt,
            answerableHere: awake && !several && (inWords || !options.isEmpty), note: "")
    }

    /// Several queued questions one press answers, nil for fewer than two. Its
    /// id and proof name every one of them, so a group that grew or shrank is
    /// another ask.
    static func ask(group asks: [ChiefAsk]) -> Ask? {
        guard asks.count > 1, let first = asks.first else { return nil }
        let ids = asks.map(\.id).sorted().joined(separator: groupSeparator)
        let ends = asks.map(\.expiresAt).filter { $0 > 0 }.min() ?? 0
        return Ask(
            id: .queue(id: groupPrefix + ids), proof: ids, session: "", who: first.who,
            slug: Cast.character(forNickname: first.who), place: "\(asks.count) questions",
            since: 0, question: asks.map(\.question).joined(separator: "\n"), about: "",
            options: [], permission: nil, shape: .openAgent(parts: asks.count),
            isChoices: false, takesWords: false, canSnooze: false, risky: false,
            expiresAt: ends, answerableHere: true, note: "")
    }

    private static let groupPrefix = "group:"
    private static let groupSeparator = ","

    /// The ask a key names as it stands now, nil where it is gone: the check
    /// when a held answer's wait ends.
    static func current(_ key: Ask.Key, in snapshot: Snapshot,
                        asleepToo: Bool = false) -> Ask? {
        switch key {
        case .question(let session):
            guard let (agent, _) = snapshot.agents.row(session: session),
                  let question = agent.questionList.first(where: { !$0.text.isEmpty })
            else { return nil }
            return questionAsk(agent, question: question, in: snapshot)
        case .permission(let request):
            guard let prompt = snapshot.permissions.first(where: { $0.requestId == request })
            else { return nil }
            return permissionAsk(prompt, session: prompt.sessionId, in: snapshot)
        case .choices(let session):
            guard let (agent, bucket) = snapshot.agents.row(session: session),
                  agent.questionList.allSatisfy({ $0.text.isEmpty }),
                  !snapshot.permissions.contains(where: { $0.sessionId == session })
            else { return nil }
            return choicesAsk(agent, bucket: bucket, in: snapshot)
        case .queue(let id) where id.hasPrefix(groupPrefix):
            let ids = Set(id.dropFirst(groupPrefix.count).components(separatedBy: groupSeparator))
            let asks = snapshot.mission.chiefAsks
            guard let first = asks.first(where: { ids.contains($0.id) }),
                  let now = ask(group: ChiefQueueRules.bulkMembers(
                      of: ChiefQueueRules.groupKey(first), in: asks)),
                  now.id == key else { return nil }
            return now
        case .queue(let id):
            guard let queued = snapshot.mission.chiefAsks.first(where: { $0.id == id }),
                  asleepToo || queued.snoozedUntil <= 0 else { return nil }
            return ask(queue: queued, asleepToo: asleepToo)
        case .decision(let card):
            return snapshot.board.cards.first { $0.id == card && $0.decisionDue }
                .map { decisionAsk($0, in: snapshot) }
        case .item:
            return nil
        }
    }

    // MARK: - one kind each

    private static func ask(item: InboxItem, in snapshot: Snapshot) -> Ask {
        var out: Ask?
        let row = snapshot.agents.row(session: item.sessionId)
        switch item.wire {
        case .permission:
            // By its request alone: two asks may start alike, and a press
            // must never land on another question.
            if let prompt = snapshot.permissions.first(where: {
                $0.sessionId == item.sessionId && $0.requestId == item.requestId
            }) {
                out = permissionAsk(prompt, session: item.sessionId, in: snapshot)
            }
        case .question:
            if let (agent, _) = row,
               let question = agent.questionList.first(where: { !$0.text.isEmpty }) {
                out = questionAsk(agent, question: question, in: snapshot)
            }
        case .waiting:
            if let (agent, bucket) = row {
                out = choicesAsk(agent, bucket: bucket, in: snapshot)
            }
        case .decision:
            if let card = snapshot.board.cards.first(where: {
                $0.id == item.cardId && $0.decisionDue
            }) {
                // Without choices to press it stays the row it was.
                let asked = decisionAsk(card, in: snapshot)
                if asked.shape == .pickOne { out = asked }
            }
        default:
            break
        }
        var ask = out ?? plain(item, in: snapshot)
        ask.itemID = item.id
        ask.since = item.since
        return ask
    }

    /// A row that is opened, never answered here.
    private static func plain(_ item: InboxItem, in snapshot: Snapshot) -> Ask {
        let agent = snapshot.agents.row(session: item.sessionId)?.0
        let card = item.cardId.isEmpty ? nil
            : snapshot.board.cards.first { $0.id == item.cardId }
        let title = card?.title ?? ""
        return Ask(
            id: .item(id: item.id), proof: "", session: item.sessionId, who: item.title,
            slug: agent.map { Cast.character(for: $0) } ?? "",
            place: [item.project, title == item.title ? "" : title]
                .filter { !$0.isEmpty }.joined(separator: " · "),
            since: item.since, question: item.detail, about: "", options: [],
            permission: nil, shape: .row, isChoices: false, takesWords: false,
            canSnooze: false, risky: false, expiresAt: 0, answerableHere: false, note: "")
    }

    private struct Who {
        var name: String
        var slug: String
        var place: String
    }

    private static func who(_ session: String, agent: Agent?, in snapshot: Snapshot) -> Who {
        if let lead = LeadFacts.leads(in: snapshot).first(where: { $0.session == session }) {
            return Who(name: lead.name, slug: lead.face,
                       place: LeadFacts.projectsLine(LeadFacts.projects(of: lead, in: snapshot)))
        }
        guard let agent else { return Who(name: session, slug: "", place: "") }
        let name = agent.nickname.isEmpty
            ? (agent.name.isEmpty ? agent.sessionId : agent.name) : agent.nickname
        let card = snapshot.board.card(forSession: session)?.title ?? agent.cardTitle
        return Who(name: name, slug: Cast.character(for: agent),
                   place: [agent.project, card].filter { !$0.isEmpty }.joined(separator: " · "))
    }

    private static func questionAsk(_ agent: Agent, question: AgentQuestion,
                                    in snapshot: Snapshot) -> Ask {
        let parts = agent.questionList.filter { !$0.text.isEmpty }.count
        let session = agent.sessionId
        let note = !agent.interactionNote.isEmpty ? agent.interactionNote : cannotType
        let shape = AskRules.shape(
            PhoneInboxItem(wire: .question, id: session), question: question,
            parts: parts, canType: agent.canType, note: note)
        let who = who(session, agent: agent, in: snapshot)
        var words = note
        if case .readOnly(let said) = shape { words = said }
        return Ask(
            id: .question(session: session), proof: question.id, session: session,
            who: who.name, slug: who.slug, place: who.place, since: 0,
            question: question.header.isEmpty
                ? question.text : "\(question.header): \(question.text)",
            about: "", options: AskRules.options(question), permission: nil,
            shape: shape, isChoices: false, takesWords: shape == .pickOne,
            canSnooze: false, risky: false, expiresAt: 0,
            answerableHere: shape == .pickOne && !question.id.isEmpty,
            note: shape == .pickOne ? "" : words)
    }

    private static func permissionAsk(_ prompt: PermissionPrompt, session: String,
                                      in snapshot: Snapshot) -> Ask {
        let shape = AskRules.shape(
            PhoneInboxItem(wire: .permission, id: session, requestId: prompt.requestId,
                           answerable: prompt.answerable, answerNote: prompt.answerNote),
            question: nil, parts: 0, canType: false)
        var words = AskRules.permission(tool: prompt.toolName, detail: prompt.detail,
                                        preview: prompt.inputPreview)
        if !words.cut.isEmpty { words.cut = cutLine }
        let who = who(session, agent: snapshot.agents.row(session: session)?.0, in: snapshot)
        var ask = Ask(
            id: .permission(request: prompt.requestId), proof: prompt.requestId,
            session: session, who: who.name, slug: who.slug, place: who.place, since: 0,
            question: words.question, about: "", options: [], permission: words,
            shape: shape, isChoices: false, takesWords: false, canSnooze: false,
            risky: false, expiresAt: 0,
            answerableHere: shape == .permission && !prompt.requestId.isEmpty,
            note: prompt.answerable ? "" : prompt.answerNote)
        ask.tool = prompt.toolName
        return ask
    }

    /// A question parked on a card. It has choices here only where the
    /// card's own agent is not stopped on a permission or a question of its
    /// own, which comes first.
    private static func decisionAsk(_ card: BoardCard, in snapshot: Snapshot) -> Ask {
        let agent = snapshot.agents.row(session: card.sessionId)?.0
        let stopped = !card.sessionId.isEmpty
            && (snapshot.permissions.contains { $0.sessionId == card.sessionId }
                || agent?.questionList.contains { !$0.text.isEmpty } ?? false)
        let choices = stopped ? nil : card.decisionChoices
        let listed = choices?.options ?? []
        let shape = AskRules.shape(
            PhoneInboxItem(wire: .decision, id: card.id, choices: listed.count),
            question: nil, parts: 0, canType: false)
        let options = listed.enumerated().map { index, choice in
            LookOptionWords(label: choice.label, detail: choice.detail,
                            recommended: index == 0)
        }
        let title = card.title.isEmpty ? "Untitled card" : card.title
        var ask = Ask(
            id: .decision(card: card.id), proof: card.decisionQuestion, session: "",
            who: title, slug: agent.map { Cast.character(for: $0) } ?? title,
            place: card.project, since: 0,
            question: choices?.question ?? card.decisionQuestion, about: "",
            options: options, permission: nil, shape: shape, isChoices: false,
            takesWords: shape == .pickOne, canSnooze: false,
            risky: choices?.risky ?? false, expiresAt: 0,
            answerableHere: shape == .pickOne && !card.decisionQuestion.isEmpty,
            note: "", answers: listed.map(\.answer), more: choices?.more ?? false)
        ask.cardSession = card.sessionId
        return ask
    }

    /// The named choices at the end of a turn, only for an idle agent Dark
    /// Army can reach.
    private static func choicesAsk(_ agent: Agent, bucket: String,
                                   in snapshot: Snapshot) -> Ask? {
        let raw = agent.replyOptions
        guard !raw.isEmpty, agent.channel, bucket == "waiting" || bucket == "sleeping"
        else { return nil }
        let session = agent.sessionId
        let who = who(session, agent: agent, in: snapshot)
        let options = raw.map { option -> LookOptionWords in
            let label = CommChat.optionLabel(option)
            return LookOptionWords(
                label: label, detail: "",
                recommended: label != option.trimmingCharacters(in: .whitespaces))
        }
        let headline = agent.workReport?.headline ?? ""
        return Ask(
            id: .choices(session: session), proof: raw.joined(separator: choiceSeparator),
            session: session, who: who.name, slug: who.slug, place: who.place, since: 0,
            question: !agent.lastSummary.isEmpty ? agent.lastSummary
                : !headline.isEmpty ? headline : "What next?",
            about: "", options: options, permission: nil, shape: .pickOne,
            isChoices: true, takesWords: false, canSnooze: false, risky: false,
            expiresAt: 0, answerableHere: true, note: "")
    }
}
