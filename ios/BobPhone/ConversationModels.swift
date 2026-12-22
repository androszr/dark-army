import Foundation

struct ConversationTurn: Codable, Identifiable, Equatable {
    var seq: Int = 0
    var kind: String = ""
    var ts: Double = 0
    var text: String = ""
    var tool: String = ""
    var brief: String = ""
    var callId: String = ""
    var resultBytes: Int = 0
    var truncated: Bool = false
    /// The card this turn is drawn as (`CommChat.Shape`); nil from an older
    /// Mac, for any turn that is no card and for a shape this build cannot read.
    var shape: CommChat.Shape? = nil

    var id: Int { seq }

    enum CodingKeys: String, CodingKey {
        case seq, kind, ts, text, tool, brief
        case callId = "call_id"
        case resultBytes = "result_bytes"
        case truncated, shape
    }

    init(seq: Int = 0, kind: String = "", ts: Double = 0, text: String = "",
         tool: String = "", brief: String = "", callId: String = "",
         resultBytes: Int = 0, truncated: Bool = false, shape: CommChat.Shape? = nil) {
        self.seq = seq
        self.kind = kind
        self.ts = ts
        self.text = text
        self.tool = tool
        self.brief = brief
        self.callId = callId
        self.resultBytes = resultBytes
        self.truncated = truncated
        self.shape = shape
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        seq = c.value(.seq, 0)
        kind = c.value(.kind, "")
        ts = c.value(.ts, 0)
        text = c.value(.text, "")
        tool = c.value(.tool, "")
        brief = c.value(.brief, "")
        callId = c.value(.callId, "")
        resultBytes = c.value(.resultBytes, 0)
        truncated = c.value(.truncated, false)
        shape = try? c.decodeIfPresent(CommChat.Shape.self, forKey: .shape)
    }
}

struct ConversationPage: Decodable {
    var available: Bool = false
    var provider: String = ""
    var key: String = ""
    var reset: Bool = false
    var turns: [ConversationTurn] = []
    var nextSeq: Int = 0
    var total: Int = 0
    var more: Bool = false
    var reason: String = ""
    /// The work card's reading (`WorkInHand`), where this Mac sent one.
    var work: WorkInHandPayload? = nil

    enum CodingKeys: String, CodingKey {
        case available, provider, key, reset, turns, total, more, reason, work
        case nextSeq = "next_seq"
    }

    init(available: Bool = false, provider: String = "", key: String = "",
         reset: Bool = false, turns: [ConversationTurn] = [], nextSeq: Int = 0,
         total: Int = 0, more: Bool = false, reason: String = "") {
        self.available = available
        self.provider = provider
        self.key = key
        self.reset = reset
        self.turns = turns
        self.nextSeq = nextSeq
        self.total = total
        self.more = more
        self.reason = reason
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        available = c.value(.available, false)
        provider = c.value(.provider, "")
        key = c.value(.key, "")
        reset = c.value(.reset, false)
        turns = c.value(.turns, [])
        nextSeq = c.value(.nextSeq, 0)
        total = c.value(.total, 0)
        more = c.value(.more, false)
        reason = c.value(.reason, "")
        work = try? c.decodeIfPresent(WorkInHandPayload.self, forKey: .work)
    }
}

/// Where the catch-up cursor goes after a page.
///
/// A page is `pageTurns` turns (`conversation.py`'s `PAGE_TURNS`), and the
/// hops left can bring `hopsLeft × pageTurns` more. When the present is
/// further off than that — a long session opened away, three hops — paging
/// from the front would stop minutes short of it, so the cursor jumps to
/// the last page instead and that page lands as a reset (the daemon slices
/// any `since` up to `len(turns)`). Nil: keep paging in order.
enum ConversationCatchUp {
    static let pageTurns = 150

    static func jump(nextSeq: Int, total: Int, hopsLeft: Int) -> Int? {
        guard hopsLeft > 0, total - nextSeq > hopsLeft * pageTurns else { return nil }
        return max(0, total - pageTurns)
    }
}

enum ConversationRows {
    /// One formatter for every row: a `DateFormatter` is dear to make and
    /// the list holds thousands of them.
    private static let clockFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = .current
        formatter.dateFormat = "HH:mm"
        return formatter
    }()

    static func clock(_ ts: Double) -> String {
        guard ts != 0 else { return "" }
        return clockFormatter.string(from: Date(timeIntervalSince1970: ts))
    }

    static func toolLine(_ turn: ConversationTurn) -> String {
        let brief = turn.brief.trimmingCharacters(in: .whitespacesAndNewlines)
        if brief.isEmpty { return "⚙ \(turn.tool)" }
        return "⚙ \(turn.tool) · \(brief)"
    }

    static func resultLine(_ turn: ConversationTurn) -> String {
        let summary = turn.text.trimmingCharacters(in: .whitespacesAndNewlines)
        let bytes = turn.resultBytes
        if summary.isEmpty { return "↳ \(bytes) bytes" }
        return "↳ \(summary) · \(bytes) bytes"
    }

    static func spoken(_ turn: ConversationTurn, nickname: String) -> String {
        switch turn.kind {
        case "user":
            return "You said: \(turn.text)"
        case "agent":
            let name = nickname.isEmpty ? "the agent" : nickname
            return "\(name) said: \(turn.text)"
        case "tool":
            return "Tool \(turn.tool): \(turn.brief)"
        case "result":
            return "Result, \(turn.resultBytes) bytes: \(turn.text)"
        case "note":
            return turn.text
        default:
            return turn.text
        }
    }
}

/// What the conversation cache and the watch are keyed by: a session, or
/// one of its helpers. A helper is `<session>#<agent id>` — one string, so
/// the cache, the watch and the unavailable-reason map need no second key,
/// and a helper's turns never land in its parent's cache. `#` is in no
/// session id any provider mints, and the cache's file-name guard (no `/`,
/// no `..`) still holds.
enum ConversationSubject {
    static let separator: Character = "#"

    static func key(session: String, agent: String = "") -> String {
        agent.isEmpty ? session : "\(session)\(separator)\(agent)"
    }

    /// `(session, agent)`; `agent` is `""` for a session's own key.
    static func split(_ key: String) -> (session: String, agent: String) {
        guard let cut = key.firstIndex(of: separator) else { return (key, "") }
        return (String(key[..<cut]), String(key[key.index(after: cut)...]))
    }

    /// The `conversation` read's query for a watched key. `agent` rides
    /// only for a helper, so a session's query is byte-for-byte what it
    /// always was.
    /// `work` is the work card's revision held, or "0"; "" asks for none,
    /// and a helper's page has no card.
    static func query(key: String, since: Int, cursorKey: String,
                      work: String = "") -> String {
        let (session, agent) = split(key)
        var q = "session=\(session)&since=\(since)&key=\(cursorKey)"
        if !agent.isEmpty { q += "&agent=\(agent)" } else if !work.isEmpty { q += "&work=\(work)" }
        return q
    }
}

/// Comm's tab strip: Lead Agents first, then one tab per helper it has
/// running. Pure, so the phone's rules run under `swiftc` in the host suite.
enum CommHelperTabs {
    struct Tab: Equatable {
        var id: String      // "" is Lead Agents itself
        var label: String
        var live: Bool
    }

    /// `live` is the mission row's helpers in spawn order, `(agent id,
    /// label)`. A selected helper that has just finished keeps its tab —
    /// marked not live — so the screen being read does not vanish under
    /// the thumb; any other finished helper drops off. No tabs at all
    /// (an empty array) when there is nothing to switch to or the Mac
    /// cannot serve a helper's turns.
    static func tabs(live: [(id: String, label: String)], selected: String,
                     selectedLabel: String, supported: Bool) -> [Tab] {
        guard supported else { return [] }
        var out = [Tab(id: "", label: "Lead Agents", live: true)]
        var seen = Set<String>()
        for row in live where !row.id.isEmpty && !seen.contains(row.id) {
            seen.insert(row.id)
            out.append(Tab(id: row.id, label: label(row.label, id: row.id), live: true))
        }
        if !selected.isEmpty, !seen.contains(selected) {
            out.append(Tab(id: selected, label: label(selectedLabel, id: selected),
                           live: false))
        }
        return out.count > 1 ? out : []
    }

    /// The selection after the helpers changed: the same helper while it
    /// has a tab, else Lead Agents.
    static func selection(_ selected: String, tabs: [Tab]) -> String {
        tabs.contains(where: { $0.id == selected }) ? selected : ""
    }

    static func label(_ label: String, id: String) -> String {
        let trimmed = label.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? String(id.prefix(8)) : trimmed
    }
}

/// The picture paths an agent's message names, in the order written — the
/// chips under the message (`ConversationImageChips`) and the pages of the
/// picture sheet. Foundation only, so the rule is tested without a screen.
///
/// A path is one token ending in a picture extension (`extensions`), with
/// no spaces; a web address is not a path (`https://…/a.png` never
/// matches), and neither is anything inside a hidden folder, which the Mac
/// would refuse. A bare name written right after a path — within
/// `borrowGap` characters, `girl/01.jpg` through `05.jpg` — is read as that
/// folder's: agents write a run of frames that way. A bare name further
/// away keeps its own spelling. At most `limit`, duplicates once.
enum ImageLinks {
    static let extensions = ["png", "jpg", "jpeg", "gif", "svg", "webp", "heic"]
    static let limit = 12
    static let borrowGap = 24

    private static let pattern: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"(?<![A-Za-z0-9_./~@+\-:\\])((?:~/|/)?(?:\.{1,2}/)*(?:[A-Za-z0-9_@+\-][A-Za-z0-9_.@+\-]*/)*[A-Za-z0-9_@+\-][A-Za-z0-9_.@+\-]*\.(?:png|jpe?g|gif|svg|webp|heic))(?![A-Za-z0-9_\-]|\.[A-Za-z0-9])"#,
        options: [.caseInsensitive])

    /// The person's own photos, which the Mac appends to a sent line as
    /// `(attached: /…/.dark-army/attachments/…)`: absolute paths inside a
    /// hidden folder the pattern above skips, and the one hidden folder the
    /// Mac shows (`image_preview.attachment`).
    private static let attachedPattern: NSRegularExpression? = try? NSRegularExpression(
        pattern: #"(?:~|/[^\s,()]+?)/\.dark-army/attachments/[^\s,()]+?\.(?:png|jpe?g|gif|webp|heic)(?=[\s,)]|$)"#,
        options: [.caseInsensitive])

    /// The attached photos a message carries, in the order written.
    static func attached(in text: String) -> [String] {
        guard let attachedPattern, !text.isEmpty else { return [] }
        let range = NSRange(text.startIndex..., in: text)
        return attachedPattern.matches(in: text, range: range).compactMap {
            Range($0.range, in: text).map { String(text[$0]) }
        }
    }

    /// The message's words without the `(attached: …)` tail: the photos
    /// show as pictures under it, so their paths are not read out twice.
    static func withoutAttachedTail(_ text: String) -> String {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.hasSuffix(")"),
              let open = trimmed.range(of: "(attached: ", options: .backwards),
              !attached(in: String(trimmed[open.lowerBound...])).isEmpty
        else { return text }
        return String(trimmed[..<open.lowerBound])
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func paths(in text: String) -> [String] {
        guard let pattern, !text.isEmpty else { return [] }
        let range = NSRange(text.startIndex..., in: text)
        var out: [String] = []
        var seen = Set<String>()
        for path in attached(in: text) where !seen.contains(path) {
            seen.insert(path)
            out.append(path)
            if out.count == limit { return out }
        }
        var folder = ""
        var folderExtension = ""
        var lastEnd = 0
        for match in pattern.matches(in: text, range: range) {
            guard let r = Range(match.range(at: 1), in: text) else { continue }
            var path = String(text[r])
            let ext = (path as NSString).pathExtension.lowercased()
            let gap = match.range(at: 1).location - lastEnd
            lastEnd = match.range(at: 1).location + match.range(at: 1).length
            if let slash = path.lastIndex(of: "/") {
                folder = String(path[..<slash])
                folderExtension = ext
            } else if !folder.isEmpty, ext == folderExtension, gap <= borrowGap {
                path = folder + "/" + path
            } else {
                folder = ""
            }
            guard !seen.contains(path) else { continue }
            seen.insert(path)
            out.append(path)
            if out.count == limit { break }
        }
        return out
    }

    /// The chip's words: the file's own name.
    static func name(_ path: String) -> String {
        let last = (path as NSString).lastPathComponent
        return last.isEmpty ? path : last
    }
}
