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

    /// One item: its own presses, and a group press that covers it, in play
    /// or failed (what is still listed after a failure was not answered).
    static func state(itemId: String, receipts: [Receipt]) -> State {
        let scope = ReceiptLedger.queueScope(itemId)
        let own = receipts.filter {
            $0.scope == scope && ReceiptLedger.queueVerbs.contains($0.action)
        }
        let covering = receipts.filter {
            guard case .queueItem(_, _, let members) = $0.effect else { return false }
            return members.contains(itemId)
        }
        return state(own: own, covering: covering)
    }

    /// A group's answer-all button.
    static func state(groupKey: String, receipts: [Receipt]) -> State {
        let scope = ReceiptLedger.queueGroupScope(groupKey)
        return state(own: receipts.filter { $0.scope == scope }, covering: [])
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

    private static func state(own: [Receipt], covering: [Receipt]) -> State {
        let newest: (Receipt, Receipt) -> Bool = { $0.createdAt < $1.createdAt }
        if let going = (own + covering).filter({ inPlay($0.state) }).max(by: newest) {
            return .sending(word: word(going.state), pick: pick(of: going))
        }
        guard let last = (own + covering).max(by: newest),
              last.state == .refused || last.state == .stuck else { return .idle }
        // The phone's own sentences too: `ReceiptLedger.note` hides those.
        return .failed(reason: last.lastError.isEmpty
                           ? ReceiptLedger.stuckLine : last.lastError,
                       pick: pick(of: last))
    }

    private static func word(_ state: Receipt.State) -> String {
        switch state {
        case .queued: return ReceiptLedger.queuedLine
        case .sending: return ReceiptLedger.sendingLine
        case .sent: return ReceiptLedger.sentLine
        default: return ReceiptLedger.acceptedLine
        }
    }
}
