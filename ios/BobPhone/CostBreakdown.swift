import Foundation

// Where the money went: the answer of the `costs` read (`GET /api/costs`,
// sealed kind `costs`), and the words both apps say over it. The daemon sums
// and orders; nothing here adds a part up. Byte-equal in
// panel/Sources/BobPanel and ios/BobPhone (`test_agent_state_mark.py`):
// edit both together. Every key is optional, so an older or newer Mac never
// blanks a page.

/// One key, or `fallback` where it is absent or will not decode.
private func costValue<T: Decodable, K: CodingKey>(
    _ c: KeyedDecodingContainer<K>, _ key: K, _ fallback: T
) -> T {
    ((try? c.decodeIfPresent(T.self, forKey: key)) ?? nil) ?? fallback
}

/// One helper kind inside a card or a terminal; an empty name is the agent
/// itself.
struct CostHelper: Decodable, Equatable {
    var name = ""
    var count = 0
    var usd: Double = 0
    var dearestUsd: Double = 0

    enum CodingKeys: String, CodingKey {
        case name, count, usd
        case dearestUsd = "dearest_usd"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = costValue(c, .name, "")
        count = costValue(c, .count, 0)
        usd = costValue(c, .usd, 0)
        dearestUsd = costValue(c, .dearestUsd, 0)
    }
}

struct CostStep: Decodable, Equatable {
    var key = ""
    var name = ""
    var usd: Double = 0

    enum CodingKeys: String, CodingKey { case key, name, usd }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = costValue(c, .key, "")
        name = costValue(c, .name, "")
        usd = costValue(c, .usd, 0)
    }
}

/// A card, a terminal or the folded rest of a role.
struct CostItem: Decodable, Equatable, Identifiable {
    var kind = ""
    /// The Mac's opaque key for this row; two may share every other word.
    var key = ""
    var cardId = ""
    var title = ""
    var usd: Double = 0
    var turns = 0
    var steps: [CostStep] = []
    var helpers: [CostHelper] = []

    var id: String { key.isEmpty ? "\(kind)|\(cardId)|\(title)" : key }
    /// The folded rest has nothing to open.
    var opens: Bool { kind != "more" }

    enum CodingKeys: String, CodingKey {
        case kind, key, title, usd, turns, steps, helpers
        case cardId = "card_id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = costValue(c, .kind, "")
        key = costValue(c, .key, "")
        cardId = costValue(c, .cardId, "")
        title = costValue(c, .title, "")
        usd = costValue(c, .usd, 0)
        turns = costValue(c, .turns, 0)
        steps = costValue(c, .steps, [])
        helpers = costValue(c, .helpers, [])
    }
}

struct CostRole: Decodable, Equatable, Identifiable {
    var key = ""
    var name = ""
    var usd: Double = 0
    var turns = 0
    /// Counted by the Mac before rows fold into "N more"; nil from an older one.
    var count: Int? = nil
    var cardsOnly: Bool? = nil
    var helpers: Int? = nil
    var items: [CostItem] = []

    var id: String { key }

    enum CodingKeys: String, CodingKey {
        case key, name, usd, turns, count, helpers, items
        case cardsOnly = "cards_only"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = costValue(c, .key, "")
        name = costValue(c, .name, "")
        usd = costValue(c, .usd, 0)
        turns = costValue(c, .turns, 0)
        count = (try? c.decodeIfPresent(Int.self, forKey: .count)) ?? nil
        cardsOnly = (try? c.decodeIfPresent(Bool.self, forKey: .cardsOnly)) ?? nil
        helpers = (try? c.decodeIfPresent(Int.self, forKey: .helpers)) ?? nil
        items = costValue(c, .items, [])
    }
}

struct CostReport: Decodable, Equatable {
    var available = false
    var reason = ""
    var range = ""
    var asOf: Double = 0
    var counting = false
    /// Nil where replies were made and none of them could be priced.
    var totalUsd: Double? = nil
    var turns = 0
    var unpricedTurns = 0
    var codexTurns = 0
    var roles: [CostRole] = []

    enum CodingKeys: String, CodingKey {
        case available, reason, range, counting, turns, roles
        case asOf = "as_of"
        case totalUsd = "total_usd"
        case unpricedTurns = "unpriced_turns"
        case codexTurns = "codex_turns"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = costValue(c, .available, false)
        reason = costValue(c, .reason, "")
        range = costValue(c, .range, "")
        asOf = costValue(c, .asOf, 0)
        counting = costValue(c, .counting, false)
        totalUsd = (try? c.decodeIfPresent(Double.self, forKey: .totalUsd)) ?? nil
        turns = costValue(c, .turns, 0)
        unpricedTurns = costValue(c, .unpricedTurns, 0)
        codexTurns = costValue(c, .codexTurns, 0)
        roles = costValue(c, .roles, [])
    }
}

enum CostRules {
    static let ranges: [(id: String, title: String)] = [
        ("today", "Today"), ("24h", "24 hours"), ("7d", "7 days"),
    ]
    static let pageTitle = "Costs"
    static let listPricesShort = "List prices, not money charged"
    static let listPrices = "List prices, not money charged. This is what the work would cost at the makers' published prices. Your plans are paid separately."
    static let codexLine = "Codex work is not counted here."
    static let stillCounting = "Still counting"
    static let limitsTitle = "Share of each plan's limit"
    static let byStep = "By step"
    static let byHelper = "By helper"
    static let openCard = "Open card"
    static let nothing = "Nothing was spent in this time."
    static let failedTitle = "The costs did not load"

    /// Dollars on this page: always with cents, thousands separated.
    static func money(_ usd: Double) -> String { "$" + grouped(usd, decimals: 2) }

    /// The one-line day figure: whole from $100, cents below, as the Mac's
    /// Spend today cell reads it.
    static func dayMoney(_ usd: Double) -> String {
        "$" + grouped(usd, decimals: usd >= 100 ? 0 : 2)
    }

    private static func grouped(_ value: Double, decimals: Int) -> String {
        let text = String(format: "%.\(decimals)f", value)
        let parts = text.split(separator: ".", maxSplits: 1).map(String.init)
        var digits = parts.first ?? "0"
        let sign = digits.hasPrefix("-") ? "-" : ""
        if !sign.isEmpty { digits.removeFirst() }
        var groups: [String] = []
        while digits.count > 3 {
            groups.insert(String(digits.suffix(3)), at: 0)
            digits.removeLast(3)
        }
        groups.insert(digits, at: 0)
        return sign + groups.joined(separator: ",")
            + (parts.count > 1 ? "." + parts[1] : "")
    }

    static func total(_ report: CostReport) -> String {
        report.totalUsd.map(money) ?? "Not priced"
    }

    /// A share of the total on screen, whole; "under 1%" below one.
    static func percent(_ part: Double, of total: Double?) -> String {
        guard let total, total > 0, part > 0 else { return "0%" }
        let value = part / total * 100
        return value < 1 ? "under 1%" : "\(Int(value.rounded()))%"
    }

    /// The bar's length, 0...1.
    static func fraction(_ part: Double, of total: Double?) -> Double {
        guard let total, total > 0 else { return 0 }
        return max(0, min(1, part / total))
    }

    static func roleName(_ role: CostRole) -> String {
        role.name.isEmpty ? role.key : role.name
    }

    static func helperName(_ helper: CostHelper) -> String {
        helper.name.isEmpty ? "The agent itself" : helper.name
    }

    /// How many helpers worked in an item, the agent itself not counted.
    static func helpers(_ item: CostItem) -> Int {
        item.helpers.filter { !$0.name.isEmpty }.reduce(0) { $0 + $1.count }
    }

    private static func counted(_ n: Int, _ word: String) -> String {
        "\(n) \(word)\(n == 1 ? "" : "s")"
    }

    /// "38% · 46 helpers"; a role with no helpers says its cards or terminals.
    static func line(_ role: CostRole, total: Double?) -> String {
        let share = percent(role.usd, of: total)
        let count = role.helpers ?? role.items.reduce(0) { $0 + helpers($1) }
        if count > 0 { return "\(share) · \(counted(count, "helper"))" }
        let rows = role.items.filter { $0.kind != "more" }
        let cards = role.cardsOnly ?? rows.allSatisfy { $0.kind == "card" }
        return "\(share) · \(counted(role.count ?? rows.count, cards ? "card" : "terminal"))"
    }

    static func line(_ item: CostItem, total: Double?) -> String {
        let share = percent(item.usd, of: total)
        let count = helpers(item)
        return count > 0 ? "\(share) · \(counted(count, "helper"))" : share
    }

    static func helperLine(_ helper: CostHelper, total: Double?) -> String {
        let share = percent(helper.usd, of: total)
        if helper.name.isEmpty { return share }
        let dearest = helper.count > 1
            ? " · dearest \(money(helper.dearestUsd))" : ""
        return "\(share) · \(helper.count) run\(helper.count == 1 ? "" : "s")\(dearest)"
    }

    /// What a role row opens, in words.
    static func opens(_ role: CostRole) -> String {
        role.items.contains { $0.kind == "card" } ? "Opens its cards."
            : "Opens its terminals."
    }

    static let opensItem = "Opens its steps and helpers."

    /// "Card checks, 214 dollars 10 cents, 21 percent. Opens its cards."
    static func spoken(_ name: String, usd: Double, total: Double?,
                       opens: String = "") -> String {
        let cents = Int((usd * 100).rounded())
        let share = percent(usd, of: total).replacingOccurrences(of: "%", with: " percent")
        let amount = "\(cents / 100) dollar\(cents / 100 == 1 ? "" : "s") "
            + "\(cents % 100) cent\(cents % 100 == 1 ? "" : "s")"
        let words = "\(name), \(amount), \(share)."
        return opens.isEmpty ? words : "\(words) \(opens)"
    }

    /// "Still counting" while records are read, else when it was counted.
    static func timeLine(_ report: CostReport, zone: TimeZone = .current) -> String {
        if report.counting { return stillCounting }
        guard report.asOf > 0 else { return "" }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_GB")
        format.timeZone = zone
        format.dateFormat = "HH:mm"
        return "Counted at " + format.string(from: Date(timeIntervalSince1970: report.asOf))
    }

    /// The fixed sentences under the total, each only where it is true.
    static func notes(_ report: CostReport) -> [String] {
        var out = [listPrices]
        if report.unpricedTurns > 0 {
            let n = report.unpricedTurns
            out.append("\(n) \(n == 1 ? "reply" : "replies") had no known price and "
                       + "\(n == 1 ? "is" : "are") not in the total.")
        }
        if report.codexTurns > 0 { out.append(codexLine) }
        return out
    }
}
