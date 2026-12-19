import Foundation

/// The hard-rules counts a project's readiness summary carries as `rules`
/// (`docs/goal-readiness.md`). `line` is the daemon's one sentence, drawn
/// verbatim; the panel counts nothing and reads `proseOnly` only to choose
/// amber (the words say "only asked for", so colour is never alone). Every
/// field is defaulted: an older or newer daemon never blanks the card.
struct HardRulesSummary: Decodable, Hashable {
    var total = 0
    var enforced = 0
    var judgment = 0
    var proseOnly = 0
    var truncated = false
    var line = ""

    enum CodingKeys: String, CodingKey {
        case total, enforced, judgment, truncated, line
        case proseOnly = "prose_only"
    }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        total = c.value(.total, 0)
        enforced = c.value(.enforced, 0)
        judgment = c.value(.judgment, 0)
        proseOnly = c.value(.proseOnly, 0)
        truncated = c.value(.truncated, false)
        line = c.value(.line, "")
    }

    /// Whether anything is worth drawing: the daemon's line, nothing else.
    var hasLine: Bool { !line.isEmpty }
}

/// One rule in `GET /api/hard-rules`. Drawn by `kind`'s group, never by a
/// switch that drops an unknown kind: it lands under "Only asked for"'s
/// neighbour, `Other`, so a newer daemon's kind still shows.
struct HardRule: Decodable, Hashable, Identifiable {
    var text = ""
    var source = ""
    var line = 0
    var kind = ""
    var how = ""
    var subject = ""

    var id: String { "\(source)|\(text)" }

    enum CodingKeys: String, CodingKey { case text, source, line, kind, how, subject }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        text = c.value(.text, "")
        source = c.value(.source, "")
        line = c.value(.line, 0)
        kind = c.value(.kind, "")
        how = c.value(.how, "")
        subject = c.value(.subject, "")
    }
}

/// The groups the window lists, in the daemon's order.
enum HardRuleGroup: Int, CaseIterable {
    case proseOnly, enforced, judgment, other

    var heading: String {
        switch self {
        case .proseOnly: return "Only asked for"
        case .enforced: return "Enforced"
        case .judgment: return "Left to judgement"
        case .other: return "Other"
        }
    }

    static func of(_ kind: String) -> HardRuleGroup {
        switch kind {
        case "prose": return .proseOnly
        case "deny", "ask", "hook", "ci": return .enforced
        case "judgment": return .judgment
        default: return .other
        }
    }
}

struct HardRulesReport: Decodable, Equatable {
    var available = false
    var root = ""
    var line = ""
    var truncated = false
    var rules: [HardRule] = []

    enum CodingKeys: String, CodingKey { case available, root, line, truncated, rules }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        root = c.value(.root, "")
        line = c.value(.line, "")
        truncated = c.value(.truncated, false)
        rules = c.value(.rules, [])
    }

    static let unavailableLine = "Dark Army has not measured this project yet. Try Refresh in a moment."
    static let fetchFailedLine = "Dark Army could not read the rules."
    static let truncatedLine = "Only the first 400 rules are listed"

    /// The non-empty groups in the daemon's order, each rule in the order
    /// the daemon sent.
    var groups: [(group: HardRuleGroup, rules: [HardRule])] {
        HardRuleGroup.allCases.compactMap { group in
            let mine = rules.filter { HardRuleGroup.of($0.kind) == group }
            return mine.isEmpty ? nil : (group, mine)
        }
    }

    var proseOnlyCount: Int { rules.filter { $0.kind == "prose" }.count }
}

extension HardRulesReport {
    static func == (a: HardRulesReport, b: HardRulesReport) -> Bool {
        a.available == b.available && a.root == b.root && a.line == b.line
            && a.truncated == b.truncated && a.rules == b.rules
    }
}
