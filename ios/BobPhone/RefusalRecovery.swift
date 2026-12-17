import Foundation

// What to do next when the Mac turns a press down (`docs/phone-contract.md`,
// *A refused press says what to do next*; `docs/transport-contract.md`, *A
// refusal names its kind*). The daemon labels every refusal with a short code
// (`refusals.CODES`); this is the one rule that maps a code to a move.
//
// Byte-pinned across clients: this file exists twice, the panel's and the
// phone's (`ios/BobPhone/RefusalRecovery.swift`), and everything from the
// enum's header down is identical (`host/tests/test_refusal_recovery.py`).
// Foundation only, so a `swiftc` harness can build either copy alone.

enum RefusalRecovery {
    /// `refusals.CODES`, in order.
    static let codes: [String] = [
        "stale", "already", "gone", "busy", "plan_gate", "waiting_on_you",
        "setup", "not_allowed", "invalid", "other",
    ]

    /// The one verb a refusal may resend without the person pressing
    /// anything: the guarded Save, under the merge rule. A closed list.
    static let autoRetryVerbs: Set<String> = ["board_update"]

    /// Launcher and destructive verbs. A Retry on one of these only re-arms
    /// the verb's own confirmation; nothing here is ever sent a second time
    /// by itself.
    static let armedVerbs: Set<String> = [
        "board_dispatch", "board_refine", "board_delete", "board_merge",
        "board_review_merge", "stop_session", "delete_agent",
        "board_start_batch", "board_start_epic", "board_start_project",
        "board_clear_done",
    ]

    enum Move: Equatable {
        /// Merge and resend once, as a fresh press.
        case autoRetryOnce
        /// Show the plain reason and a Retry beside it.
        case offerRetry
        /// The refusal is a question with its own confirmation (the plan
        /// gate); the existing confirmation answers it.
        case confirm
        /// The thing asked for is already so: read as done, refresh.
        case readAsDone
        /// Show the Mac's words and nothing else.
        case showReason
    }

    /// A code the client knows; absent, empty or unknown reads `other`, so an
    /// older Mac (no key) or a newer one (a code added later) shows reasons.
    static func code(_ raw: String?) -> String {
        guard let raw, codes.contains(raw) else { return "other" }
        return raw
    }

    /// The code in a refusal body, `other` when the body names none.
    static func code(in data: Data) -> String {
        let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        return code(obj?["refusal_code"] as? String)
    }

    /// `attempt` is 0 for the person's own press and 1 for the one automatic
    /// resend; the second refusal never auto-retries.
    static func move(verb: String, refusal: String, attempt: Int) -> Move {
        switch code(refusal) {
        case "already":
            return .readAsDone
        case "stale":
            if autoRetryVerbs.contains(verb) {
                return attempt == 0 ? .autoRetryOnce : .showReason
            }
            return .offerRetry
        case "busy":
            return .offerRetry
        case "plan_gate":
            return .confirm
        default:
            return .showReason
        }
    }
}

enum CardSaveMerge {
    /// The fields to resend when a guarded Save met a concurrent change: the
    /// ones the person changed (`mine != base`), only when the Mac's copy
    /// (`theirs`) still holds, for each, what the editor was seeded with or
    /// what the person is sending. `nil` when anything collides, when a field
    /// is absent from `theirs`, or when nothing of the person's changed.
    static func resend(base: [String: String], mine: [String: String],
                       theirs: [String: String]) -> [String: String]? {
        var out: [String: String] = [:]
        for (field, value) in mine where base[field] != value {
            guard let theirValue = theirs[field] else { return nil }
            guard theirValue == base[field] || theirValue == value else {
                return nil
            }
            out[field] = value
        }
        return out.isEmpty ? nil : out
    }
}
