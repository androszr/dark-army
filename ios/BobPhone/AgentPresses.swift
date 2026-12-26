import SwiftUI

/// The one place that holds, asks for and sends a verb on an agent, and keeps
/// its refusal. The list calls it today; the agent's sheet and the Map are
/// meant to call it too.
///
/// A press that can be taken back (Hide, Low priority, Dismiss) waits five
/// seconds under Undo and then leaves through `enqueueHeld`, after the verb is
/// checked again against the agent's own `can_*`. One that cannot (Close, Wrap
/// up, Stop, Switch to local) asks once. The guards are the Mac's: Stop
/// re-checks the process identity, Close and Dismiss re-check when they fire.
@MainActor
final class AgentPresses: ObservableObject {
    static let shared = AgentPresses()

    static let prefix = "agent:"
    static let awayKey = "agents.notes.away"
    static let awayKept = 50
    static let keptKey = "agents.notes.kept"

    static func id(_ session: String, _ verb: InboxAgentVerb) -> String {
        "\(prefix)\(session):\(verb.rawValue)"
    }

    static func session(ofPressId id: String) -> String? {
        guard id.hasPrefix(prefix) else { return nil }
        let rest = id.dropFirst(prefix.count)
        guard let cut = rest.lastIndex(of: ":") else { return nil }
        return String(rest[..<cut])
    }

    static func undoable(_ verb: InboxAgentVerb) -> Bool {
        verb == .hide || verb == .lowPriority || verb == .dismissFinished
    }

    /// What the Undo bar says while the press waits.
    static func holding(_ verb: InboxAgentVerb, name: String) -> String {
        switch verb {
        case .hide: return "Hiding \(name)"
        case .lowPriority: return "Lowering \(name)'s priority"
        case .dismissFinished: return "Dismissing \(name)"
        default: return "\(verb.label) \(name)"
        }
    }

    /// The word the usage note carries for an Undo.
    static func undoWord(_ verb: InboxAgentVerb) -> String {
        switch verb {
        case .hide: return "hide"
        case .lowPriority: return "low_priority"
        case .dismissFinished: return "dismiss"
        default: return "other"
        }
    }

    struct Refusal: Equatable, Codable {
        /// The receipt's id, or `""` where the press never reached the ledger.
        let id: String
        let action: String
        let text: String
        /// When the press it answers was made.
        let at: Double
    }

    typealias Send = @MainActor (PhoneClient, InboxAgentVerb, String) async -> PhoneActionResult
    typealias SendHeld = @MainActor (PhoneClient, InboxAgentVerb, String) -> PhoneActionResult

    let presses: LookPresses
    private let authorise: () async -> Bool
    private let isAway: @MainActor (PhoneClient) -> Bool
    private let send: Send
    private let sendHeld: SendHeld
    private let defaults: UserDefaults

    /// Refusals held until the person tries again or puts them away, by
    /// session: the phone's own answers, and the Mac's once a row drew one,
    /// so the ledger ageing it off takes nothing away.
    @Published private var kept: [String: Refusal]
    /// Refusals the person has put away, by receipt id.
    @Published private var away: [String]
    /// The held press's verb and session, for the bar's Undo.
    private(set) var held: (verb: InboxAgentVerb, id: String)?

    init(presses: LookPresses? = nil,
         authorise: @escaping () async -> Bool = { await RemoteAuth.shared.authorize() },
         isAway: @escaping @MainActor (PhoneClient) -> Bool = { $0.knowsItIsAway },
         send: @escaping Send = { client, verb, session in
             await client.enqueue(action: verb.action, fields: verb.fields(session: session),
                                  scope: session)
         },
         sendHeld: @escaping SendHeld = { client, verb, session in
             client.enqueueHeld(action: verb.action, fields: verb.fields(session: session),
                                scope: session)
         },
         defaults: UserDefaults = .standard) {
        self.presses = presses ?? .shared
        self.authorise = authorise
        self.isAway = isAway
        self.send = send
        self.sendHeld = sendHeld
        self.defaults = defaults
        self.away = defaults.stringArray(forKey: Self.awayKey) ?? []
        self.kept = defaults.data(forKey: Self.keptKey)
            .flatMap { try? JSONDecoder().decode([String: Refusal].self, from: $0) } ?? [:]
    }

    // MARK: - pressing

    /// A menu or swipe press. Returns the question to ask for a verb that
    /// cannot be taken back; holds any other and returns nil.
    func press(_ verb: InboxAgentVerb, session: String, name: String,
               client: PhoneClient) async -> LookAsk? {
        forget(verb, session: session, client: client)
        guard Self.undoable(verb) else {
            return question(verb, session: session, name: name, client: client)
        }
        if isAway(client) {
            guard await authorise() else {
                hold(Refusal(id: "", action: verb.action, text: ReceiptLedger.faceNeededLine,
                             at: Date().timeIntervalSince1970), session: session)
                return nil
            }
        }
        let id = Self.id(session, verb)
        held = (verb, id)
        presses.press(id: id, words: Self.holding(verb, name: name)) { [weak self] in
            self?.deliverHeld(verb, session: session, client: client)
        }
        return nil
    }

    func question(_ verb: InboxAgentVerb, session: String, name: String,
                  client: PhoneClient) -> LookAsk {
        LookAsk(id: Self.id(session, verb), title: "\(verb.label) \(name)?",
                detail: verb.warning, act: verb.label, keep: "Keep it") { [weak self] in
            Task { @MainActor in
                await self?.deliver(verb, session: session, client: client)
            }
        }
    }

    /// Undo the held press, if it is an agent's.
    func undo() {
        guard let id = presses.current?.id, id.hasPrefix(Self.prefix) else { return }
        if let held, held.id == id {
            PhoneAnalytics.shared.undoPressed(Self.undoWord(held.verb))
        }
        presses.undo()
    }

    func deliver(_ verb: InboxAgentVerb, session: String, client: PhoneClient) async {
        forget(verb, session: session, client: client)
        note(await send(client, verb, session), verb: verb, session: session)
    }

    private func deliverHeld(_ verb: InboxAgentVerb, session: String, client: PhoneClient) {
        // The agent may have changed during the five seconds: the verb is
        // sent only while its own row still offers it.
        guard let agent = client.snapshot.agents.all.first(where: { $0.sessionId == session }),
              InboxAgentVerb.offered(for: agent,
                                     wrapUpWritable: client.snapshot.board.parityVerbsWritable)
                .contains(verb) else { return }
        note(sendHeld(client, verb, session), verb: verb, session: session)
    }

    /// The phone's own "no". "Already queued" is not one: the press it
    /// doubles is on its way and wears its mark on the row.
    private func note(_ result: PhoneActionResult, verb: InboxAgentVerb, session: String) {
        guard !result.ok, !result.detail.isEmpty,
              result.detail != PhoneClient.queuedTwiceRefusal else { return }
        hold(Refusal(id: "", action: verb.action, text: result.detail,
                     at: Date().timeIntervalSince1970), session: session)
    }

    // MARK: - the refusal

    static let verbActions = Set(InboxAgentVerb.allCases.map(\.action))

    /// The refusal standing on one agent, read off the ledger and what was
    /// kept. It has no age: it stands until that verb is pressed again or it
    /// is put away. An answer's or a card's refusal is another verb's, and
    /// the phone's own "nothing has changed" is no refusal.
    static func standing(session: String, receipts: [Receipt], kept: Refusal?,
                         away: [String]) -> Refusal? {
        var newest: [String: Receipt] = [:]
        for receipt in receipts
        where receipt.scope == session && verbActions.contains(receipt.action) {
            if receipt.createdAt >= newest[receipt.action]?.createdAt ?? 0 {
                newest[receipt.action] = receipt
            }
        }
        var found = newest.values
            .filter { !$0.lastError.isEmpty && $0.lastError != ReceiptLedger.stuckLine
                && !away.contains($0.id) }
            .map { Refusal(id: $0.id, action: $0.action, text: $0.lastError, at: $0.createdAt) }
        if let kept {
            // A later press of the same verb, made anywhere, is trying again.
            let retried = newest[kept.action].map {
                $0.id == kept.id ? $0.lastError.isEmpty : $0.createdAt > kept.at
            } ?? false
            if !retried { found.append(kept) }
        }
        return found.max { $0.at < $1.at }
    }

    /// A later press of a verb that went without an error drops its refusal
    /// for good, whoever made it: the ledger trims that receipt after a day,
    /// and nothing older may come back behind it. Fed the ledger on every
    /// change, never from a view body.
    func retire(_ receipts: [Receipt]) {
        for good in receipts
        where good.lastError.isEmpty && Self.verbActions.contains(good.action) {
            for old in receipts
            where old.scope == good.scope && old.action == good.action
                && !old.lastError.isEmpty && old.createdAt < good.createdAt {
                remember(old.id)
            }
            if let held = kept[good.scope], held.action == good.action,
               good.id == held.id || good.createdAt > held.at {
                hold(nil, session: good.scope)
            }
        }
    }

    /// Un-pairing: the words are the old Mac's, so none stays.
    func forget() {
        held = nil
        kept = [:]
        away = []
        defaults.removeObject(forKey: Self.keptKey)
        defaults.removeObject(forKey: Self.awayKey)
    }

    func note(for session: String, client: PhoneClient) -> Refusal? {
        Self.standing(session: session, receipts: client.receipts.receipts,
                      kept: kept[session], away: away)
    }

    /// The row has drawn its refusal: keep a copy of the ledger's.
    func keep(session: String, client: PhoneClient) {
        guard let refusal = note(for: session, client: client), kept[session] != refusal
        else { return }
        hold(refusal, session: session)
    }

    /// Put a refusal away for good.
    func putAway(session: String, client: PhoneClient) {
        guard let refusal = note(for: session, client: client) else { return }
        remember(refusal.id)
        // Every copy of the same words, so none comes back behind it.
        for receipt in client.receipts.receipts
        where receipt.scope == session && receipt.action == refusal.action
            && !receipt.lastError.isEmpty {
            remember(receipt.id)
        }
        hold(nil, session: session)
    }

    /// Pressing a verb again clears that verb's refusal, and no other's.
    private func forget(_ verb: InboxAgentVerb, session: String, client: PhoneClient) {
        if kept[session]?.action == verb.action { hold(nil, session: session) }
        for receipt in client.receipts.receipts
        where receipt.scope == session && receipt.action == verb.action
            && !receipt.lastError.isEmpty {
            remember(receipt.id)
        }
    }

    private func hold(_ refusal: Refusal?, session: String) {
        var next = kept
        next[session] = refusal
        while next.count > Self.awayKept,
              let oldest = next.min(by: { $0.value.at < $1.value.at })?.key {
            next[oldest] = nil
        }
        kept = next
        defaults.set(try? JSONEncoder().encode(next), forKey: Self.keptKey)
    }

    private func remember(_ id: String) {
        guard !id.isEmpty, !away.contains(id) else { return }
        away = Array((away + [id]).suffix(Self.awayKept))
        defaults.set(away, forKey: Self.awayKey)
    }
}
