import Foundation

// The one holding step in front of the ways of answering that already exist
// (`docs/panel-window-contract.md`, *Answering in place*). Each ask has its
// own `LookPresses`, so each waits its own five seconds with its own Undo and
// one answer never sends another. It writes no waiting code of its own.

/// What leaves for Dark Army, one case per existing verb.
enum AskWire: Equatable {
    case option(session: String, questionId: String, index: Int)
    case words(session: String, questionId: String, text: String)
    case picks(session: String, questionId: String, picks: [[Int]])
    case permission(request: String, session: String, allow: Bool)
    case reply(session: String, text: String)
    /// `option` counts from 1; 0 where the answer is `text`.
    case queue(id: String, option: Int, text: String)
    case queueParts(id: String, picks: [ChiefQueueRules.PartPick])
    /// Every named item of `group`, each with its recommended choice.
    case queueGroup(group: String)
    case snooze(id: String, choice: String)
    /// A parked question on a card: the whole question goes with the words.
    case decision(card: String, question: String, text: String)

    /// The daemon's verb, for `RefusalRecovery`.
    var verb: String {
        switch self {
        case .option, .words: return "answer_question"
        case .picks: return "answer_questions"
        case .permission: return "permission_verdict"
        case .reply: return "reply"
        case .queue, .queueParts, .queueGroup: return "chief_queue_answer"
        case .snooze: return "chief_queue_snooze"
        case .decision: return "board_decision_answer"
        }
    }
}

@MainActor
final class AskPresses: ObservableObject {
    static let shared = AskPresses()

    enum State: Equatable {
        case open
        case held(words: String, since: Date)
        case sending
        case refused(String)
    }

    enum Place: String { case band, list, map, queue, agent, chat, menu, goal }

    /// How a held press was over, for whoever still shows it.
    enum Ending: Equatable { case sent, undone, refused(String) }

    typealias Send = @MainActor (AskWire) async -> ActionResult

    static let noReason = "Dark Army said no and gave no reason."
    static let movedOn = "The question changed, so your last answer was not sent."
    static let wordsMoved = "Your words are in this agent's chat."

    static func wordsKept(_ words: String) -> String { "You wrote: “\(words)”" }
    /// How long a sent answer waits for the picture to move before the card
    /// opens again.
    static let settleTimeout: TimeInterval = 8

    private struct Slot {
        var ask: Ask
        var presses: LookPresses
        var wire: AskWire
        var words: String
        var from: Place
        var byKey: Bool
        var state: State
        /// Press order; newest is largest.
        var stamp: Int
        var confirmed = false
        /// The wait ended on an ask that had changed or gone.
        var gone = false
        /// Gone, and another question stands under its key: said as a note
        /// beside that one, never as its state.
        var replaced = false
        var refusalCode = ""
        /// The person's own words, "" for a choice.
        var typed = ""
        /// Those words left with their question for the agent's chat, or are
        /// said on the card where the agent has none.
        var returned = false
        /// The questions one press for several answers, each with its words.
        var members: [Ask.Key: String] = [:]
    }

    @Published private var slots: [Ask.Key: Slot] = [:]
    /// The answer Dark Army last took for a queued question, in words. What
    /// was only pressed, taken back or refused is never here.
    @Published private var sent: [Ask.Key: String] = [:]
    @Published private var visible: [Place: Int] = [:]
    /// Single cards on screen whose place is not.
    @Published private var cards: [Ask.Key: Int] = [:]
    private var stamp = 0

    /// Told once for each press that is over, with its `Pressed.stamp`.
    var onEnd: ((Ask.Key, Int, Ending) -> Void)?

    let seconds: Double
    private var send: Send?
    private var snapshot: () -> Snapshot
    private let now: () -> Double
    private let track: @MainActor (String, [String: Any]) -> Void
    private let countUndo: @MainActor (UndoAction) -> Void
    /// Puts words back in an agent's chat field.
    private let giveBack: @MainActor (String, String) -> Void

    init(seconds: Double = BoardUndoOffer.seconds, send: Send? = nil,
         snapshot: @escaping () -> Snapshot = { Snapshot() },
         now: @escaping () -> Double = { Date().timeIntervalSince1970 },
         track: @escaping @MainActor (String, [String: Any]) -> Void = {
             PanelAnalytics.track($0, $1)
         },
         countUndo: @escaping @MainActor (UndoAction) -> Void = {
             PanelUsage.shared.undoPressed($0)
         },
         giveBack: @escaping @MainActor (String, String) -> Void = {
             CommDrafts.restore($0, $1)
         }) {
        self.seconds = seconds
        self.send = send
        self.snapshot = snapshot
        self.now = now
        self.track = track
        self.countUndo = countUndo
        self.giveBack = giveBack
    }

    /// The window's own client and row verbs; once.
    func attach(client: DaemonClient, actions: RowActions) {
        snapshot = { [weak client] in client?.snapshot ?? Snapshot() }
        send = { [weak client, weak actions] wire in
            guard let client, let actions else {
                return ActionResult(ok: false, detail: "Dark Army is not answering.")
            }
            return await Self.perform(wire, client: client, actions: actions)
        }
    }

    /// The strip's menu before the window was ever on screen: its own verbs,
    /// until the window's arrive.
    func attachIfNeeded(client: DaemonClient, actions: RowActions) {
        if send == nil { attach(client: client, actions: actions) }
    }

    private static func perform(_ wire: AskWire, client: DaemonClient,
                                actions: RowActions) async -> ActionResult {
        let gone = ActionResult(ok: false, detail: AskRules.answeredAlready)
        func agent(_ session: String) -> Agent? {
            client.snapshot.agents.row(session: session)?.0
        }
        switch wire {
        case .option(let session, let questionId, let index):
            guard let agent = agent(session) else { return gone }
            return await actions.sendAnswer(agent, questionId: questionId, index: index,
                                            client: client)
        case .words(let session, let questionId, let text):
            return await client.answerQuestionInOwnWords(session, questionId: questionId,
                                                         text: text)
        case .picks(let session, let questionId, let picks):
            guard let agent = agent(session) else { return gone }
            return await actions.sendAnswers(agent, questionId: questionId, choices: picks,
                                             client: client)
        case .permission(let request, let session, let allow):
            guard let prompt = client.snapshot.permissions.first(where: {
                $0.requestId == request
            }), let agent = agent(session) else { return gone }
            return await actions.sendPermission(prompt, allow: allow, agent: agent,
                                                client: client)
        case .reply(let session, let text):
            guard let agent = agent(session) else { return gone }
            return await actions.sendReply(agent, text: text, client: client)
        case .queue(let id, let option, let text):
            return await client.chiefQueueAnswer(id: id, option: option, text: text)
        case .queueParts(let id, let picks):
            return await client.chiefQueueAnswerParts(id: id, picks: picks)
        case .queueGroup(let group):
            return await client.chiefQueueAnswerGroup(group)
        case .snooze(let id, let choice):
            return await client.chiefQueueSnooze(id: id, choice: choice)
        case .decision(let card, let question, let text):
            return await client.answerDecision(cardId: card, answer: text,
                                               expectedQuestion: question)
        }
    }

    // MARK: - the presses

    func answer(_ ask: Ask, option: Int, from: Place, byKey: Bool) {
        guard ask.options.indices.contains(option) else { return }
        let wire: AskWire
        switch ask.id {
        case .question(let session):
            wire = .option(session: session, questionId: ask.proof, index: option)
        case .choices(let session):
            let raw = ask.proof.components(separatedBy: AskModel.choiceSeparator)
            guard raw.indices.contains(option) else { return }
            wire = .reply(session: session, text: raw[option])
        case .queue(let id):
            wire = .queue(id: id, option: option + 1, text: "")
        case .decision(let card):
            guard ask.answers.indices.contains(option) else { return }
            wire = .decision(card: card, question: ask.proof, text: ask.answers[option])
        case .permission, .item:
            return
        }
        hold(ask, wire: wire, words: AskRules.heldAnswer(label: ask.options[option].label),
             from: from, byKey: byKey)
    }

    func answer(_ ask: Ask, words: String, from: Place) {
        let text = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        let wire: AskWire
        switch ask.id {
        case .question(let session):
            wire = .words(session: session, questionId: ask.proof, text: text)
        case .choices(let session): wire = .reply(session: session, text: text)
        case .queue(let id): wire = .queue(id: id, option: 0, text: text)
        case .decision(let card):
            wire = .decision(card: card, question: ask.proof, text: text)
        case .permission, .item: return
        }
        hold(ask, wire: wire, words: AskRules.heldAnswer(label: text),
             from: from, byKey: false, typed: text)
    }

    /// Several parts, one group of 0-based indexes per question.
    func answer(_ ask: Ask, picks: [[Int]], from: Place) {
        guard !picks.isEmpty else { return }
        let wire: AskWire
        switch ask.id {
        case .question(let session):
            wire = .picks(session: session, questionId: ask.proof, picks: picks)
        case .queue(let id):
            wire = .queueParts(id: id, picks: picks.map {
                ChiefQueueRules.PartPick(option: ($0.first ?? -1) + 1)
            })
        case .choices, .permission, .item, .decision: return
        }
        hold(ask, wire: wire,
             words: AskRules.heldAnswer(label: "\(picks.count) answers"),
             from: from, byKey: false, answerable: true)
    }

    /// Every part of a queued question: a choice or a typed line each.
    func answer(_ ask: Ask, parts: [ChiefQueueRules.PartPick], from: Place) {
        guard case .queue(let id) = ask.id, !parts.isEmpty,
              parts.allSatisfy(\.isAnswered) else { return }
        hold(ask, wire: .queueParts(id: id, picks: parts),
             words: AskRules.heldAnswer(label: "\(parts.count) answers"),
             from: from, byKey: false, answerable: true)
    }

    /// One press for several suggestions: exactly `asks`, each with its
    /// recommended choice, or nothing where the group changed meanwhile.
    func answerAll(_ asks: [ChiefAsk], group: String, from: Place) {
        guard let ask = AskModel.ask(group: asks),
              asks.allSatisfy({ state(.queue(id: $0.id)) == .open }) else { return }
        let all = ChiefQueueRules.groupAnswer(asks.count)
        let members = asks.map { one in
            (Ask.Key.queue(id: one.id), AskRules.heldAnswer(
                label: (one.options.first.map { CommChat.optionLabel($0.label) + ", " } ?? "")
                    + all))
        }
        hold(ask, wire: .queueGroup(group: group), words: AskRules.heldAnswer(label: all),
             from: from, byKey: false,
             members: Dictionary(members, uniquingKeysWith: { first, _ in first }))
    }

    func permit(_ ask: Ask, allow: Bool, from: Place, byKey: Bool) {
        guard case .permission(let request) = ask.id else { return }
        hold(ask, wire: .permission(request: request, session: ask.session, allow: allow),
             words: AskRules.heldPermission(behavior: allow ? "allow" : "deny", tool: ask.tool),
             from: from, byKey: byKey)
    }

    /// Snooze a queued question with the first choice Dark Army offers; sent
    /// at once.
    func snooze(_ ask: Ask) {
        guard case .queue(let id) = ask.id, ask.canSnooze,
              let choice = snapshot().mission.chiefQueueSnoozeChoices.first,
              !busy(ask) else { return }
        stamp += 1
        slots[ask.id] = Slot(ask: ask, presses: LookPresses(seconds: 0, count: { _ in }),
                             wire: .snooze(id: id, choice: choice.key), words: "",
                             from: .queue, byKey: false, state: .sending, stamp: stamp)
        deliver(ask.id, track: false)
    }

    private func busy(_ ask: Ask) -> Bool { busy(state(of: ask)) }

    private func busy(_ key: Ask.Key) -> Bool { busy(state(key)) }

    private func busy(_ state: State) -> Bool {
        switch state {
        case .held, .sending: return true
        case .open, .refused: return false
        }
    }

    private func hold(_ ask: Ask, wire: AskWire, words: String, from: Place,
                      byKey: Bool, answerable: Bool? = nil, typed: String = "",
                      members: [Ask.Key: String] = [:]) {
        guard answerable ?? ask.answerableHere, !ask.proof.isEmpty, !busy(ask)
        else { return }
        // A wait still running on the question before this one would send
        // nothing; it goes.
        if let old = slots[ask.id], old.ask.proof != ask.proof { old.presses.discard() }
        stamp += 1
        let presses = LookPresses(seconds: seconds, count: countUndo)
        let at = Date()
        slots[ask.id] = Slot(ask: ask, presses: presses, wire: wire, words: words,
                             from: from, byKey: byKey,
                             state: .held(words: words, since: at), stamp: stamp,
                             typed: typed, members: members)
        let key = ask.id
        for key in [key] + members.keys { sent[key] = nil }
        // Risky: the person was asked already, so it goes with no wait.
        if ask.risky {
            fire(key)
            return
        }
        presses.press(
            id: "ask", words: words, counts: .answer,
            expiresIn: ask.expiresAt > 0 ? ask.expiresAt - now() : nil,
            onDrop: { [weak self] in
                guard let self, let slot = self.slots[key] else { return }
                self.slots[key] = nil
                self.onEnd?(key, slot.stamp, .undone)
            },
            send: { [weak self] in self?.fire(key) })
        if let since = presses.current?.since {
            slots[key]?.state = .held(words: words, since: since)
        }
    }

    /// The slot's ask as it stands. A question put off is still there for the
    /// answer given on a chat's card.
    private func stands(_ slot: Slot, in picture: Snapshot) -> Ask? {
        AskModel.current(slot.ask.id, in: picture, asleepToo: slot.from == .chat)
    }

    /// The wait ended: send only what is still the same ask.
    private func fire(_ key: Ask.Key) {
        guard let slot = slots[key] else { return }
        let current = stands(slot, in: snapshot())
        guard let current, current.proof == slot.ask.proof else {
            AskStepsKept.byProof[slot.ask.proof] = nil
            var why = AskRules.answeredAlready
            if case .queueGroup = slot.wire { why = ChiefQueueRules.listChanged }
            slots[key]?.gone = true
            slots[key]?.replaced = current != nil
            slots[key]?.state = .refused(why)
            returnWords(key)
            report(slot, outcome: "gone")
            onEnd?(key, slot.stamp, .refused(why))
            return
        }
        slots[key]?.state = .sending
        deliver(key, track: true)
    }

    private func deliver(_ key: Ask.Key, track report: Bool) {
        guard let slot = slots[key], let send else {
            slots[key]?.state = .refused(Self.noReason)
            if let stamp = slots[key]?.stamp { onEnd?(key, stamp, .refused(Self.noReason)) }
            return
        }
        LastSends.run { [weak self] in
            let result = await send(slot.wire)
            guard let self else { return }
            if report { self.report(slot, outcome: result.ok ? "sent" : "refused") }
            let why = result.detail.isEmpty ? Self.noReason : result.detail
            if result.ok {
                AskStepsKept.byProof[slot.ask.proof] = nil
                self.record(slot, detail: result.detail)
            }
            self.onEnd?(key, slot.stamp, result.ok ? .sent : .refused(why))
            // Dropped or pressed again meanwhile: that press owns the card.
            guard self.slots[key]?.stamp == slot.stamp else { return }
            if result.ok {
                self.slots[key]?.confirmed = true
                self.expire(key, stamp: slot.stamp)
            } else {
                self.slots[key]?.refusalCode = result.refusalCode
                self.slots[key]?.state = .refused(why)
                // The question may have left while the answer was on the wire.
                if !slot.typed.isEmpty { self.prune() }
            }
        }
    }

    private func record(_ slot: Slot, detail: String) {
        guard case .queue = slot.ask.id, !slot.words.isEmpty else { return }
        guard !slot.members.isEmpty else {
            sent[slot.ask.id] = slot.words
            return
        }
        // Fewer went, or more, or nobody says: nothing tells which.
        guard detail == "answered \(slot.members.count)" else { return }
        sent.merge(slot.members) { _, new in new }
    }

    /// Typed words outlive their question: they go to the agent's chat, and
    /// the refusal says so. An agent with no row has no chat to open, so the
    /// card says the words themselves.
    private func returnWords(_ key: Ask.Key) {
        guard let slot = slots[key], !slot.typed.isEmpty, !slot.returned else { return }
        slots[key]?.returned = true
        let session = slot.ask.session
        let chat = !session.isEmpty && snapshot().agents.row(session: session) != nil
        if chat { giveBack(session, slot.typed) }
        guard case .refused(let why) = slot.state else { return }
        slots[key]?.state = .refused(
            why + " " + (chat ? Self.wordsMoved : Self.wordsKept(slot.typed)))
    }

    private func expire(_ key: Ask.Key, stamp: Int) {
        Task { @MainActor [weak self] in
            try? await Task.sleep(for: .seconds(Self.settleTimeout))
            guard let self, self.slots[key]?.stamp == stamp,
                  self.slots[key]?.confirmed == true else { return }
            self.slots[key] = nil
        }
    }

    private func report(_ slot: Slot, outcome: String) {
        track("ask_answered_in_place",
              ["where": slot.from.rawValue, "kind": slot.ask.kindWord,
               "via": slot.byKey ? "key" : "click", "outcome": outcome])
    }

    // MARK: - reading

    func state(_ key: Ask.Key) -> State {
        guard let group = group(over: key) else { return slots[key]?.state ?? .open }
        guard case .held(_, let since) = group.state else { return group.state }
        return .held(words: group.members[key] ?? group.words, since: since)
    }

    /// The press for several that holds or sends `key`'s answer now: until it
    /// is sent, refused or taken back, nobody answers `key` by itself.
    private func group(over key: Ask.Key) -> Slot? {
        slots.values.first {
            guard $0.members[key] != nil else { return false }
            switch $0.state {
            case .held, .sending: return true
            case .open, .refused: return false
            }
        }
    }

    /// What a card may say was answered to `key`: what went or is on its way.
    func given(_ key: Ask.Key) -> String? {
        if let slot = group(over: key) ?? slots[key], case .sending = slot.state, !slot.confirmed {
            let words = slot.members[key] ?? slot.words
            return words.isEmpty ? nil : words
        }
        return sent[key]
    }

    /// What `ask`'s card shows: nothing said about an earlier question of the
    /// same session.
    func state(of ask: Ask) -> State {
        if group(over: ask.id) != nil { return state(ask.id) }
        guard let slot = slots[ask.id], slot.ask.proof == ask.proof else { return .open }
        return slot.state
    }

    /// What `ask`'s card says about an answer to the question before it that
    /// was not sent.
    func note(for ask: Ask) -> String? {
        guard let slot = slots[ask.id], slot.gone, case .refused = slot.state,
              slot.ask.proof != ask.proof else { return nil }
        guard slot.returned else { return Self.movedOn }
        // The refusal's last sentence says where the words are.
        guard case .refused(let why) = slot.state,
              let words = [Self.wordsMoved, Self.wordsKept(slot.typed)]
                  .first(where: why.hasSuffix) else { return Self.movedOn }
        return Self.movedOn + " " + words
    }

    /// Held answers, newest last.
    var held: [(key: Ask.Key, words: String, since: Date)] {
        slots.compactMap { key, slot -> (Int, Ask.Key, String, Date)? in
            guard case .held(let words, let since) = slot.state else { return nil }
            return (slot.stamp, key, words, since)
        }
        .sorted { $0.0 < $1.0 }
        .map { (key: $0.1, words: $0.2, since: $0.3) }
    }

    struct Pressed {
        let ask: Ask
        let words: String
        let stamp: Int
        let sending: Bool
    }

    /// What was pressed at `place` and is not over yet, newest last.
    func pressed(from place: Place) -> [Pressed] {
        slots.values.compactMap { slot -> Pressed? in
            guard slot.from == place, !slot.confirmed else { return nil }
            switch slot.state {
            case .held:
                return Pressed(ask: slot.ask, words: slot.words, stamp: slot.stamp,
                               sending: false)
            case .sending:
                return Pressed(ask: slot.ask, words: slot.words, stamp: slot.stamp,
                               sending: true)
            case .open, .refused: return nil
            }
        }.sorted { $0.stamp < $1.stamp }
    }

    /// Where `key` was pressed.
    func place(of key: Ask.Key) -> Place? { (group(over: key) ?? slots[key])?.from }

    /// Asks with something to show that `listed` no longer carries, oldest
    /// press first: a held or refused answer keeps its card. What was
    /// answered in the Chief Agent's column stays there (`inQueue`).
    func kept(besides listed: Set<Ask.Key>, inQueue: Bool = false) -> [Ask] {
        slots.values.filter {
            !listed.contains($0.ask.id) && !$0.confirmed && !$0.replaced
                && ($0.from == .queue) == inQueue
        }
            .sorted { $0.stamp < $1.stamp }.map(\.ask)
    }

    /// The press that answers `group` at once, while it has something to say.
    func pressed(group: String) -> Ask? {
        slots.values.filter { $0.wire == .queueGroup(group: group) }
            .max { $0.stamp < $1.stamp }?.ask
    }

    /// Whether "Try again" is offered under this ask's refusal.
    func canRetry(_ key: Ask.Key) -> Bool {
        guard let slot = slots[key], case .refused = slot.state, !slot.gone,
              // One of them pressed by itself since then has its own answer.
              slot.members.keys.allSatisfy({ !busy($0) }) else { return false }
        return RefusalRecovery.move(verb: slot.wire.verb, refusal: slot.refusalCode,
                                    attempt: 0) == .offerRetry
    }

    func retry(_ key: Ask.Key) {
        guard canRetry(key), let slot = slots[key],
              let current = stands(slot, in: snapshot()),
              current.proof == slot.ask.proof else { return }
        hold(slot.ask, wire: slot.wire, words: slot.words, from: slot.from,
             byKey: false, answerable: true, typed: slot.typed, members: slot.members)
    }

    // MARK: - taking back

    /// Takes back `key`'s held answer, or the newest. One held with others
    /// is taken back with them.
    func undo(_ key: Ask.Key? = nil) {
        guard let key = key ?? held.last?.key, case .held = state(key) else { return }
        (group(over: key) ?? slots[key])?.presses.undo()
    }

    /// A refusal read.
    func putAway(_ key: Ask.Key) {
        guard case .refused = state(key) else { return }
        slots[key] = nil
    }

    /// A direct answer elsewhere: the held one is dropped unsent.
    func drop(session: String) {
        guard !session.isEmpty else { return }
        for (key, slot) in slots where slot.ask.session == session {
            switch slot.state {
            case .held: slot.presses.discard()
            case .refused:
                returnWords(key)
                slots[key] = nil
            case .sending, .open: break
            }
        }
    }

    /// Stop everything: no held answer is sent.
    func dropHeld() {
        for entry in held { slots[entry.key]?.presses.discard() }
    }

    /// *Stop everything*, from wherever it was confirmed: that press means
    /// stop, so nothing held anywhere in the window is sent.
    static func dropEverythingHeld(asks: AskPresses = .shared, looks: LookPresses = .shared) {
        asks.dropHeld()
        looks.discard()
    }

    /// Sends each held answer now, checked: hide and quit call it.
    func flush() {
        for entry in held {
            slots[entry.key]?.presses.flush()
        }
    }

    /// The picture moved: a confirmed answer whose ask is gone clears its
    /// card, and so does a refusal about an ask that is no longer there.
    func prune() {
        guard !slots.isEmpty else { return }
        let picture = snapshot()
        for (key, slot) in slots {
            let current = stands(slot, in: picture)
            let same = current?.proof == slot.ask.proof
            switch slot.state {
            case .sending where slot.confirmed && !same:
                slots[key] = nil
            // The person's own words stay said until they are put away.
            case .refused where !slot.gone && !same && !slot.typed.isEmpty:
                slots[key]?.gone = true
                slots[key]?.replaced = current != nil
                returnWords(key)
            case .refused where !slot.gone && !same:
                slots[key] = nil
            // Another question stands there: the note stays with it, and
            // leaves with it.
            case .refused where slot.gone && current != nil && !same:
                slots[key]?.replaced = true
            case .refused where slot.replaced && current == nil:
                slots[key] = nil
            default:
                break
            }
        }
    }

    // MARK: - where it is on screen

    /// A place drawing its cards says so, so the window's toast stays away.
    func showing(_ place: Place, _ on: Bool) {
        visible[place] = max(0, (visible[place] ?? 0) + (on ? 1 : -1))
    }

    /// One ask's own card came or went.
    func showing(_ key: Ask.Key, _ on: Bool) {
        cards[key] = max(0, (cards[key] ?? 0) + (on ? 1 : -1))
    }

    /// The newest held answer whose place and own card are both off screen.
    var awayHeld: (key: Ask.Key, words: String, since: Date)? {
        held.last {
            (visible[slots[$0.key]?.from ?? .band] ?? 0) == 0 && (cards[$0.key] ?? 0) == 0
        }
    }

    /// ⌘Z takes back the newest held press, an ask's or the window's.
    static func undoNewest(asks: AskPresses, looks: LookPresses) {
        let ask = asks.held.last
        if let ask, looks.current.map({ $0.since <= ask.since }) ?? true {
            asks.undo(ask.key)
        } else {
            looks.undo()
        }
    }
}
