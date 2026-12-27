import Foundation

/// Where one queued question's answer is, read off the press records for that
/// question alone, so a press on one never holds another. Pure.
enum ChiefQueueSend {
    /// What the person picked, read back from the press's own fields.
    struct Pick: Equatable {
        /// A 1-based option, `0` for none.
        var option = 0
        /// Words typed under Other, `""` for none.
        var text = ""
        /// A several-part item's pick per part, `[]` for a single question.
        var parts: [ChiefQueuePane.PartPick] = []
    }

    enum State: Equatable {
        case idle
        case sending(word: String, pick: Pick)
        case failed(reason: String, pick: Pick)

        var isSending: Bool {
            if case .sending = self { return true }
            return false
        }

        var pick: Pick {
            switch self {
            case .idle: return Pick()
            case .sending(_, let pick), .failed(_, let pick): return pick
            }
        }
    }

    /// The Mac files up to four parts (`chief.MAX_PARTS`).
    static let maxParts = 4

    /// The Mac has the press and the question is still listed.
    static let waitingLine = "sent \u{2014} waiting for the Mac to confirm"
    /// A picture made before the one that showed the question gone.
    static let answeredLine = "answered"

    /// What a chat card says once its held press has sent `label`: the tick
    /// only when the Mac has confirmed, else the record's own word.
    static func heldAnswerWords(_ label: String, state: State) -> String {
        if case .sending(let word, _) = state { return "\(label) \u{00B7} \(word)" }
        return "\u{2713} \(label)"
    }

    /// One item: its own presses, and a group press that covers it, in play
    /// or failed (what is still listed after a failure was not answered).
    /// `pictureStamp` is the Mac's time on the picture being drawn: an answer
    /// a newer one confirmed stays quiet on it.
    static func state(itemId: String, receipts: [Receipt],
                      pictureStamp: Double = .infinity) -> State {
        let (own, covering) = records(itemId: itemId, receipts: receipts)
        return state(own: own, covering: covering, pictureStamp: pictureStamp)
    }

    /// The held press's id for one question, and for a group's answer-all.
    static func heldId(_ itemId: String) -> String { "queue:answer:\(itemId)" }
    static func heldGroupId(_ key: String) -> String { "queue:group:\(key)" }

    /// Whether this question is already being answered, from either place:
    /// held for its five seconds (`held`, the press `LookPresses` shows), or
    /// written down and not yet judged. Every caller passes the picture's time.
    static func inPlay(id itemId: String, groupKey: String = "", held: String?,
                       receipts: [Receipt], pictureStamp: Double) -> Bool {
        if held == heldId(itemId) { return true }
        if !groupKey.isEmpty, held == heldGroupId(groupKey) { return true }
        return state(itemId: itemId, receipts: receipts,
                     pictureStamp: pictureStamp).isSending
    }

    /// Whether the Chat card may still print what its own press answered:
    /// after a lost reply those are the transport's words. Only while the
    /// question is listed (`itemId` nil is not) and its record is neither in
    /// play nor confirmed.
    static func showsHeldRefusal(itemId: String?, receipts: [Receipt],
                                 pictureStamp: Double) -> Bool {
        guard let itemId,
              !state(itemId: itemId, receipts: receipts,
                     pictureStamp: pictureStamp).isSending else { return false }
        let (own, covering) = records(itemId: itemId, receipts: receipts)
        return (own + covering).max { $0.createdAt < $1.createdAt }?.state != .done
    }

    private static func records(itemId: String, receipts: [Receipt])
        -> (own: [Receipt], covering: [Receipt]) {
        let scope = ReceiptLedger.queueScope(itemId)
        let own = receipts.filter {
            $0.scope == scope && ReceiptLedger.queueVerbs.contains($0.action)
        }
        let covering = receipts.filter {
            guard case .queueItem(_, _, let members) = $0.effect else { return false }
            return members.contains(itemId)
        }
        return (own, covering)
    }

    /// A group's answer-all button.
    static func state(groupKey: String, receipts: [Receipt],
                      pictureStamp: Double = .infinity) -> State {
        let scope = ReceiptLedger.queueGroupScope(groupKey)
        return state(own: receipts.filter { $0.scope == scope }, covering: [],
                     pictureStamp: pictureStamp)
    }

    static func pick(of receipt: Receipt) -> Pick {
        guard receipt.action == PhoneActions.chiefQueueAnswer else { return Pick() }
        let fields = receipt.fields
        // A group press answers each member with the recommended choice.
        if !(fields["group"] ?? "").isEmpty { return Pick(option: 1) }
        var out = Pick(option: Int(fields["option"] ?? "") ?? 0,
                       text: fields["text"] ?? "")
        var parts: [ChiefQueuePane.PartPick] = []
        for number in 1...maxParts {
            let option = Int(fields["option_\(number)"] ?? "") ?? 0
            let text = fields["text_\(number)"] ?? ""
            guard option > 0 || !text.isEmpty else { continue }
            while parts.count < number - 1 { parts.append(.init()) }
            parts.append(.init(option: option, text: text))
        }
        out.parts = parts
        return out
    }

    private static func inPlay(_ state: Receipt.State) -> Bool {
        Receipt.unresolved.contains(state) || state == .accepted
    }

    private static func state(own: [Receipt], covering: [Receipt],
                              pictureStamp: Double) -> State {
        let newest: (Receipt, Receipt) -> Bool = { $0.createdAt < $1.createdAt }
        if let going = (own + covering).filter({ inPlay($0.state) }).max(by: newest) {
            return .sending(word: word(going.state), pick: pick(of: going))
        }
        guard let last = (own + covering).max(by: newest) else { return .idle }
        // A newer picture that lists it is the Mac really asking again.
        if last.state == .done, last.action == PhoneActions.chiefQueueAnswer,
           last.landedStamp > 0, pictureStamp < last.landedStamp {
            return .sending(word: answeredLine, pick: pick(of: last))
        }
        guard last.state == .refused || last.state == .stuck else { return .idle }
        // The phone's own sentences too: `ReceiptLedger.note` hides those.
        return .failed(reason: last.lastError.isEmpty
                           ? ReceiptLedger.stuckLine : last.lastError,
                       pick: pick(of: last))
    }

    private static func word(_ state: Receipt.State) -> String {
        switch state {
        case .queued: return ReceiptLedger.queuedLine
        case .sending: return ReceiptLedger.sendingLine
        case .sent: return ReceiptLedger.unansweredLine
        default: return waitingLine
        }
    }
}
