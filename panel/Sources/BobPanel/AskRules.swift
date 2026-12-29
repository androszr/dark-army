import Foundation

// What waits, read one way on the Mac and the iPhone: which ask leads, how an
// ask may be answered and all its words. From `enum AskShape` down this file is
// byte-equal with `ios/BobPhone/AskRules.swift` (`test_mac_ask_first.py`): edit
// both together. `PhoneInboxItem` and `PhoneInboxVerdict` are the small Mac
// types the copied rules read (`AskModel.swift`).

/// How one Needs you entry may be answered where it is read.
enum AskShape: Equatable {
    /// One question, one choice, and the Mac can type: the answers are here.
    case pickOne
    /// Several questions or several choices: the agent's sheet reads them back.
    case openAgent(parts: Int)
    /// Nothing can be pressed from the phone; the Mac says why.
    case readOnly(note: String)
    /// Allow or Deny.
    case permission
    /// Not an ask: a row that opens its page.
    case row
}

/// One answer's words, without any view.
struct LookOptionWords: Equatable {
    var label: String
    var detail: String
    var recommended: Bool
}

/// What a permission card says.
struct PermissionWords: Equatable {
    var question: String
    /// The thing the agent wants to do.
    var block: String
    /// Said under the block only where it adds something.
    var preview: String
    /// Said where the Mac cut a text short, else `""`.
    var cut: String
}

enum AskRules {
    static let cutLine = "Shortened by the Mac. Read all of it there before you allow it."
    static let answeredAlready = "This was already answered."
    static let sentWaiting = "Sent. Waiting for your Mac."
    static let goingOut = "Sending to your Mac."
    static let notGoneYet = "Waiting to be sent to your Mac."
    static let cannotType =
        "Dark Army cannot type into this terminal, so answer it at the Mac."

    static func shape(_ item: PhoneInboxItem, question: AgentQuestion?,
                      parts: Int, canType: Bool, note: String = "") -> AskShape {
        switch item.wire {
        case .permission:
            if item.requestId.isEmpty { return .row }
            return PhoneInboxVerdict.offered(item)
                ? .permission : .readOnly(note: item.answerNote)
        case .question:
            guard let question, !question.options.isEmpty else { return .row }
            if !canType { return .readOnly(note: note.isEmpty ? item.answerNote : note) }
            if parts > 1 || question.multiSelect { return .openAgent(parts: parts) }
            return .pickOne
        case .decision:
            // A parked question with choices is answered from its row.
            return item.choices > 1 ? .pickOne : .row
        default:
            return .row
        }
    }

    /// Longest waiting first, undated last, id breaks a tie. Only asks that
    /// can be answered in place.
    static func lead(_ items: [PhoneInboxItem],
                     shape: (PhoneInboxItem) -> AskShape) -> PhoneInboxItem? {
        let answerable = items.filter {
            answersHere(shape($0))
        }
        return answerable.min {
            let left = $0.since > 0 ? $0.since : .greatestFiniteMagnitude
            let right = $1.since > 0 ? $1.since : .greatestFiniteMagnitude
            return left == right ? $0.id < $1.id : left < right
        }
    }

    /// Every answer with all its words. Recommended only where the label says
    /// so, and then the detail ends in "Recommended." once.
    static func options(_ question: AgentQuestion) -> [LookOptionWords] {
        question.options.enumerated().map { index, raw in
            let label = CommChat.optionLabel(raw)
            let recommended = label != raw.trimmingCharacters(in: .whitespaces)
            var detail = question.detail(at: index)
            if recommended && !detail.hasSuffix("Recommended.") {
                detail = detail.isEmpty ? "Recommended." : detail + " Recommended."
            }
            return LookOptionWords(label: label, detail: detail,
                                   recommended: recommended)
        }
    }

    static func permission(tool: String, detail: String,
                           preview: String) -> PermissionWords {
        let question: String
        switch tool {
        case "Bash": question = "Run this command?"
        case "Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch":
            question = "Change this file?"
        default: question = "Use \(tool.isEmpty ? "a tool" : tool)?"
        }
        let block = detail.isEmpty ? preview : detail
        var extra = detail.isEmpty ? "" : preview
        var bare = extra.trimmingCharacters(in: .whitespacesAndNewlines)
        if bare.hasSuffix("…") { bare.removeLast() }
        if bare.isEmpty || detail.contains(bare) { extra = "" }
        let cut = detail.hasSuffix("…") || preview.hasSuffix("…") ? cutLine : ""
        return PermissionWords(question: question, block: block, preview: extra,
                               cut: cut)
    }

    /// Shapes whose answer buttons stand on the card itself.
    static func answersHere(_ shape: AskShape) -> Bool {
        shape == .pickOne || shape == .permission
    }

    /// Needs you with no entry. A silent Mac is never "All clear": the
    /// picture held may be old.
    static func emptyPage(offline: Bool, working: Int, slow: Bool = false)
        -> (symbol: String, title: String, detail: String) {
        if offline {
            return ("wifi.slash", headline(count: 0, offline: true, slow: slow),
                    "Nothing was waiting when it last answered.")
        }
        let detail = working == 0 ? "No agent is working."
            : working == 1 ? "1 agent is working." : "\(working) agents are working."
        return ("checkmark.circle.fill", "All clear", detail)
    }

    /// `slow` is the silence with no failed try behind it (the phone's
    /// `MacSilence`); the Mac app never passes it.
    static func headline(count: Int, offline: Bool, slow: Bool = false) -> String {
        if offline { return slow ? "Your Mac is slow to answer" : "Your Mac is not answering" }
        if count <= 0 { return "Nothing needs you" }
        return count == 1 ? "One thing needs you" : "\(count) things need you"
    }

    static func heldPermission(behavior: String, tool: String) -> String {
        let verb = behavior == "allow" ? "You allowed: " : "You denied: "
        switch tool {
        case "Bash": return verb + "run a command"
        case "Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch":
            return verb + "change a file"
        default: return verb + "use \(tool.isEmpty ? "a tool" : tool)"
        }
    }

    static func heldAnswer(label: String) -> String { "You answered: \(label)" }

    /// The way into Quick decisions, `""` where there is nothing to walk.
    static func decideTitle(done: Int, planned: Int) -> String {
        if done > 0 {
            return "Decide on \(done) finished card" + (done == 1 ? "" : "s")
        }
        if planned > 0 {
            return "Decide on \(planned) planned card" + (planned == 1 ? "" : "s")
        }
        return ""
    }

    /// How long something has waited: "2 min", "1 h", "3 d"; `""` undated.
    static func waited(since: Double, now: Double) -> String {
        guard since > 0 else { return "" }
        let seconds = Int(max(0, now - since))
        if seconds < 60 { return "under a minute" }
        if seconds < 3600 { return "\(seconds / 60) min" }
        if seconds < 86400 { return "\(seconds / 3600) h" }
        return "\(seconds / 86400) d"
    }
}

/// What a held press is called: its subject and its action.
enum PressID {
    static func answer(session: String, question: String) -> String {
        answerPrefix(session: session) + question
    }

    static func answerPrefix(session: String) -> String { "answer:\(session):" }

    /// The one id meant to repeat: a second dismiss carries the first's rows.
    static let dismiss = "inbox:dismiss"
}
