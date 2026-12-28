import ActivityKit
import Foundation

/// The Live Activity's attributes and content state — the one shape the app
/// starts, the Mac updates through `relay/api/push.js` and the widget draws.
/// Compiled into the app, the widget extension and the widget tests.
///
/// Foundation + ActivityKit only. The content state is the closed set of
/// at most twenty keys `push.js` writes into `aps.content-state` — the
/// six face keys `nickname`, `slug`, `kind`, `work`, `since`, `session_id`,
/// the optional `run_id` (a review run waiting on picks), the optional
/// `request_id` (a permission card's open ask, for the Allow / Deny buttons
/// — an opaque id, never the ask's words), the optional `tool_class` (one
/// word of `ToolClass.words`, classed from the tool's name), the relay's own
/// send time `updated_at`, plus the seven optional fleet fields and the three
/// optional queue fields (`queue_count`, `queue_top_source`, `queue_top_since`:
/// a count, the first blocking question's asker kind and its stamp — never the
/// question's words) — spelled as the Mac spells them,
/// and decoded tolerantly: a missing key takes its default, so a Mac one
/// field ahead or behind never leaves the Lock Screen blank. A missing
/// count or cost is unknown, never zero.
struct NeedsYouAttributes: ActivityAttributes {
    /// How long a card may go without an update before it is drawn dim: the
    /// Mac went quiet (asleep, relay down). `push.js` sends the same figure
    /// as `stale-date`; iOS ends the activity itself after eight hours.
    static let staleAfter: TimeInterval = 1800
    /// An ended card leaves at once: the app's own end and the Mac's push
    /// both dismiss immediately, so nothing stale sits on the Lock Screen.
    static let dismissalDelay: TimeInterval = 0

    struct ContentState: Codable, Hashable {
        /// The agent's cast name, as the row wears it.
        var nickname: String = ""
        /// The portrait slug (`Cast.character(for:)` on the app, the Mac's
        /// `cast.character_for`), lowercase; empty draws an initial.
        var slug: String = ""
        /// `permission`, `question`, `picks` or `attention`; anything else is
        /// drawn as attention.
        var kind: String = "attention"
        /// The bound card's title, else the session's own name — the buzz's
        /// `work` line, clamped to 80 on the Mac.
        var work: String = ""
        /// When the row went quiet, as a UTC epoch — the timer's start.
        var since: Double = 0
        /// The session the card is about; the deep link's target. Empty
        /// means nobody is waiting and the face row is not drawn.
        var sessionId: String = ""
        /// The review run the card is about (`picks`), or empty. A run with
        /// no bound agent has no `sessionId`; this id alone then gives the
        /// card a face row (the project's initial).
        var runId: String = ""
        /// The open permission ask the card drew (`permission` only), the id
        /// Allow / Deny on the card aims its verdict at. Empty on every
        /// other card, and on a card from a relay that predates the key —
        /// which then draws no Allow / Deny. Opaque; never the ask's words.
        var requestId: String = ""
        /// What the permission ask wants to do — one word of
        /// `ToolClass.words`, classed from the tool's name alone (the Mac's
        /// `live_activity.tool_class`). Empty on every other card and from
        /// an older Mac, and the card then reads its kind word.
        var toolClass: String = ""
        /// The strip's three counts. Nil when the mailbox dropped them —
        /// drawn as a dash, never as zero.
        var working: Int?
        var needsYou: Int?
        var standingBy: Int?
        /// Measured dollars, to the cent. Nil is unknown, never zero.
        var costUsd: Double?
        /// Tokens spent, in thousands. Nil draws a dash.
        var tokensK: Int?
        /// The fleet's burn over the last hour (the Mac's `BurnMeter`):
        /// dollars and thousands of tokens per hour. Nil until the Mac has
        /// watched long enough to say one — drawn as the totals alone.
        var costUsdHour: Double?
        var tokensKHour: Int?
        /// When this state was sent, as a UTC epoch: the relay's clock for a
        /// push from the Mac, the phone's for the app's own refresh. The card
        /// says "N min ago" from it; 0 (an older relay) draws a dash.
        var updatedAt: Double = 0
        /// How many questions wait in the Chief Agent's queue. Nil is
        /// unknown (an older Mac or relay, or a phone-side card without the
        /// Mac's flag) and draws nothing; 0 draws nothing too.
        var queueCount: Int?
        /// The asker kind of the first blocking question, one word of
        /// `QueueSource.words`; empty when none blocks or the word is
        /// unknown. Never a name or the question's words.
        var queueTopSource: String = ""
        /// When that question was asked, a UTC epoch; 0 is unknown.
        var queueTopSince: Double = 0

        enum CodingKeys: String, CodingKey {
            case nickname, slug, kind, work, since
            case sessionId = "session_id"
            case runId = "run_id"
            case requestId = "request_id"
            case toolClass = "tool_class"
            case working = "working"
            case needsYou = "needs_you"
            case standingBy = "standing_by"
            case costUsd = "cost_usd"
            case tokensK = "tokens_k"
            case costUsdHour = "cost_usd_hour"
            case tokensKHour = "tokens_k_hour"
            case updatedAt = "updated_at"
            case queueCount = "queue_count"
            case queueTopSource = "queue_top_source"
            case queueTopSince = "queue_top_since"
        }

        init(nickname: String = "", slug: String = "", kind: String = "attention",
             work: String = "", since: Double = 0, sessionId: String = "",
             runId: String = "", requestId: String = "", toolClass: String = "",
             working: Int? = nil, needsYou: Int? = nil, standingBy: Int? = nil,
             costUsd: Double? = nil, tokensK: Int? = nil,
             costUsdHour: Double? = nil, tokensKHour: Int? = nil,
             updatedAt: Double = 0, queueCount: Int? = nil,
             queueTopSource: String = "", queueTopSince: Double = 0) {
            self.nickname = nickname
            self.slug = slug
            self.kind = kind
            self.work = work
            self.since = since
            self.sessionId = sessionId
            self.runId = runId
            self.requestId = requestId
            self.toolClass = toolClass
            self.working = working
            self.needsYou = needsYou
            self.standingBy = standingBy
            self.costUsd = costUsd
            self.tokensK = tokensK
            self.costUsdHour = costUsdHour
            self.tokensKHour = tokensKHour
            self.updatedAt = updatedAt
            self.queueCount = queueCount
            self.queueTopSource = queueTopSource
            self.queueTopSince = queueTopSince
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            nickname = (try? c.decodeIfPresent(String.self, forKey: .nickname)) ?? ""
            slug = (try? c.decodeIfPresent(String.self, forKey: .slug)) ?? ""
            let kindWord = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? ""
            kind = kindWord.isEmpty ? "attention" : kindWord
            work = (try? c.decodeIfPresent(String.self, forKey: .work)) ?? ""
            if let number = try? c.decodeIfPresent(Double.self, forKey: .since) {
                since = number
            } else if let whole = try? c.decodeIfPresent(Int.self, forKey: .since) {
                since = Double(whole)
            } else {
                since = 0
            }
            sessionId = (try? c.decodeIfPresent(String.self, forKey: .sessionId)) ?? ""
            runId = (try? c.decodeIfPresent(String.self, forKey: .runId)) ?? ""
            requestId = (try? c.decodeIfPresent(String.self, forKey: .requestId)) ?? ""
            toolClass = (try? c.decodeIfPresent(String.self, forKey: .toolClass)) ?? ""
            working = (try? c.decodeIfPresent(Int.self, forKey: .working)) ?? nil
            needsYou = (try? c.decodeIfPresent(Int.self, forKey: .needsYou)) ?? nil
            standingBy = (try? c.decodeIfPresent(Int.self, forKey: .standingBy)) ?? nil
            if let number = try? c.decodeIfPresent(Double.self, forKey: .costUsd) {
                costUsd = number
            } else if let whole = try? c.decodeIfPresent(Int.self, forKey: .costUsd) {
                costUsd = Double(whole)
            } else {
                costUsd = nil
            }
            tokensK = (try? c.decodeIfPresent(Int.self, forKey: .tokensK)) ?? nil
            if let number = try? c.decodeIfPresent(Double.self, forKey: .costUsdHour) {
                costUsdHour = number
            } else if let whole = try? c.decodeIfPresent(Int.self, forKey: .costUsdHour) {
                costUsdHour = Double(whole)
            } else {
                costUsdHour = nil
            }
            tokensKHour = (try? c.decodeIfPresent(Int.self, forKey: .tokensKHour)) ?? nil
            if let number = try? c.decodeIfPresent(Double.self, forKey: .updatedAt) {
                updatedAt = number
            } else if let whole = try? c.decodeIfPresent(Int.self, forKey: .updatedAt) {
                updatedAt = Double(whole)
            } else {
                updatedAt = 0
            }
            queueCount = (try? c.decodeIfPresent(Int.self, forKey: .queueCount)) ?? nil
            queueTopSource = (try? c.decodeIfPresent(String.self, forKey: .queueTopSource)) ?? ""
            if let number = try? c.decodeIfPresent(Double.self, forKey: .queueTopSince) {
                queueTopSince = number
            } else if let whole = try? c.decodeIfPresent(Int.self, forKey: .queueTopSince) {
                queueTopSince = Double(whole)
            } else {
                queueTopSince = 0
            }
        }

        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encode(nickname, forKey: .nickname)
            try c.encode(slug, forKey: .slug)
            try c.encode(kind, forKey: .kind)
            try c.encode(work, forKey: .work)
            try c.encode(since, forKey: .since)
            try c.encode(sessionId, forKey: .sessionId)
            if !runId.isEmpty { try c.encode(runId, forKey: .runId) }
            if !requestId.isEmpty { try c.encode(requestId, forKey: .requestId) }
            if !toolClass.isEmpty { try c.encode(toolClass, forKey: .toolClass) }
            try c.encodeIfPresent(working, forKey: .working)
            try c.encodeIfPresent(needsYou, forKey: .needsYou)
            try c.encodeIfPresent(standingBy, forKey: .standingBy)
            try c.encodeIfPresent(costUsd, forKey: .costUsd)
            try c.encodeIfPresent(tokensK, forKey: .tokensK)
            try c.encodeIfPresent(costUsdHour, forKey: .costUsdHour)
            try c.encodeIfPresent(tokensKHour, forKey: .tokensKHour)
            if updatedAt > 0 { try c.encode(updatedAt, forKey: .updatedAt) }
            try c.encodeIfPresent(queueCount, forKey: .queueCount)
            if !queueTopSource.isEmpty { try c.encode(queueTopSource, forKey: .queueTopSource) }
            if queueTopSince > 0 { try c.encode(queueTopSince, forKey: .queueTopSince) }
        }

        /// The Lock Screen's queue words: "3 queued" and, when a blocking
        /// question waits, " · an agent's question". Nil when the count is
        /// unknown or zero. Never the question's words.
        var queueWords: String? {
            guard let count = queueCount, count > 0 else { return nil }
            var words = "\(count) queued"
            if let top = QueueSource.phrase(queueTopSource) { words += " · \(top)" }
            return words
        }

        /// The moment the card was last refreshed, or nil when no sender
        /// stamped it.
        var updatedDate: Date? {
            updatedAt > 0 ? Date(timeIntervalSince1970: updatedAt) : nil
        }

        /// A face row is drawn only while somebody is waiting.
        var hasFace: Bool { !sessionId.isEmpty || !runId.isEmpty }

        /// The one place the cost is spelled. A missing figure is the
        /// words, never `$0`.
        var costWord: String {
            guard let costUsd, costUsd.isFinite else { return "cost unknown" }
            return String(format: "$%.2f", locale: Locale(identifier: "en_US_POSIX"), costUsd)
        }

        /// Tokens, scaled to read at a glance, or a dash when the Mac
        /// published none: 45k, 990k, 1.1M, 23M.
        var tokensWord: String {
            guard let tokensK else { return "\u{2013}" }
            return "\(Self.tokenFigure(tokensK)) tok"
        }

        /// Dollars per hour over the last hour, or nil until the Mac said.
        var costRateWord: String? {
            guard let costUsdHour, costUsdHour.isFinite else { return nil }
            return String(format: "$%.2f/h", locale: Locale(identifier: "en_US_POSIX"),
                          costUsdHour)
        }

        /// Tokens per hour over the last hour, or nil until the Mac said.
        var tokensRateWord: String? {
            guard let tokensKHour else { return nil }
            return "\(Self.tokenFigure(tokensKHour)) tok/h"
        }

        /// Whether the card has a rate to lead with.
        var hasRate: Bool { costRateWord != nil || tokensRateWord != nil }

        /// A thousands figure as the eye reads it: under a thousand "k",
        /// under ten million one decimal "M", then whole "M".
        static func tokenFigure(_ thousands: Int) -> String {
            let k = max(0, thousands)
            if k < 1000 { return "\(k)k" }
            if k < 10_000 {
                return String(format: "%.1fM", locale: Locale(identifier: "en_US_POSIX"),
                              Double(k) / 1000)
            }
            return "\(k / 1000)M"
        }

        /// The kind's word for the card, from the closed set; a word this
        /// build does not know is attention.
        var kindWord: String {
            switch kind {
            case "permission": return "permission"
            case "question": return "question"
            case "picks": return "pick fixes"
            default: return "attention"
            }
        }

        /// What the agent wants, as the card's sentence after its name:
        /// "wants to run a command" for a classed permission ask, "wants
        /// permission" where the class is missing (an older Mac) or unknown,
        /// and the kind's own words otherwise. Never the ask's words.
        var askLine: String { Self.askLine(kind: kind, toolClass: toolClass) }

        /// The same words from a kind and a class alone, so the Siri answer
        /// and the Lock Screen card share one rule.
        static func askLine(kind: String, toolClass: String) -> String {
            switch kind {
            case "permission":
                if let phrase = ToolClass.phrase(toolClass) { return "wants to \(phrase)" }
                return "wants permission"
            case "question": return "has a question"
            case "picks": return "wants you to choose fixes"
            default: return "needs you"
            }
        }

        /// The instant the clock counts from.
        var sinceDate: Date { Date(timeIntervalSince1970: since) }

        /// The quiet card's first line: how many work, in the past once old.
        /// A count the card does not carry is said, never zero.
        func quietTitle(stale: Bool) -> String {
            guard let working else { return "Working count not known" }
            if working == 0 { return stale ? "Nobody was working" : "Nobody is working" }
            let agents = working == 1 ? "1 agent" : "\(working) agents"
            if stale { return agents + (working == 1 ? " was working" : " were working") }
            return agents + " working"
        }

        /// The quiet card's second line: who needs you and who stands by,
        /// each left out while unknown. An old card says neither.
        func quietDetail(stale: Bool) -> String {
            guard !stale else { return "" }
            var parts: [String] = []
            if let needsYou {
                parts.append(needsYou > 0
                             ? (needsYou == 1 ? "1 needs you" : "\(needsYou) need you")
                             : "Nobody needs you")
            }
            if let standingBy { parts.append("\(standingBy) standing by") }
            return parts.joined(separator: " \u{00B7} ")
        }

        /// The island's right-hand mark while no face is drawn: a check when
        /// nobody needs you, a clock once old or unknown, a hand otherwise.
        func quietMark(stale: Bool) -> (symbol: String, spoken: String) {
            if stale { return ("clock", "Last heard a while ago") }
            guard let needsYou else { return ("clock", "Waiting count not known") }
            if needsYou == 0 { return ("checkmark", "Nobody needs you") }
            return ("hand.raised.fill", needsYou == 1 ? "1 needs you" : "\(needsYou) need you")
        }
    }

    /// The queue's asker kinds, both ends: the Mac's
    /// `live_activity.QUEUE_SOURCES` (`test_live_activity_queue.py` pins the
    /// two). A word off the set draws nothing.
    enum QueueSource {
        static let words = ["delegate", "card", "chief"]

        /// The words for the first blocking question, or nil off the set.
        static func phrase(_ word: String) -> String? {
            switch word {
            case "delegate": return "an agent's question"
            case "card": return "a card's decision"
            case "chief": return "the Chief Agent's question"
            default: return nil
            }
        }
    }

    /// The ask's class, both ends: the Mac's `live_activity.TOOL_CLASSES` and
    /// its name table, restated name for name (`test_live_activity_tool_class.py`
    /// pins the two), so the card the app starts reads what the Mac's update
    /// will say. Classed from the tool's **name** alone; whatever the name
    /// held, the answer is one of `words`.
    enum ToolClass {
        static let words = ["bash", "edit", "write", "web", "mcp", "other"]
        static let bash: Set<String> = ["bash", "bashoutput", "killshell", "killbash", "shell",
                                        "local_shell", "exec_command", "run_shell_command"]
        static let edit: Set<String> = ["edit", "multiedit", "notebookedit", "apply_patch",
                                        "str_replace", "str_replace_editor"]
        static let write: Set<String> = ["write", "write_file", "create_file"]
        static let web: Set<String> = ["webfetch", "websearch", "web_fetch", "web_search"]

        static func of(toolName: String) -> String {
            let name = toolName.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if name.isEmpty { return "other" }
            if name.hasPrefix("mcp__") { return "mcp" }
            if bash.contains(name) { return "bash" }
            if edit.contains(name) { return "edit" }
            if write.contains(name) { return "write" }
            if web.contains(name) { return "web" }
            return "other"
        }

        /// The words after "wants to", or nil for a word off the set.
        static func phrase(_ word: String) -> String? {
            switch word {
            case "bash": return "run a command"
            case "edit": return "edit a file"
            case "write": return "write a file"
            case "web": return "use the web"
            case "mcp": return "use a connected tool"
            case "other": return "use a tool"
            default: return nil
            }
        }
    }
}
