import Foundation

/// Mission Control drawn as a chat (5 Dec 2026): the rules both clients
/// share. The words come from the session's journal — the conversation Dark
/// Army already serves — never from the terminal's screen, and a message
/// goes out on `terminal_input`'s text route. Foundation only, and copied
/// **byte-equal** into `ios/BobPhone/CommChat.swift`
/// (`host/tests/test_comm_chat.py`, which also runs it under `swiftc`).
enum CommChat {
    // MARK: the setting

    /// The Mac's switch, Settings ▸ General ▸ Hosted terminal. On by default
    /// and when the key is absent; the key is never renamed.
    static let preferenceKey = "comm_chat"
    static let preferenceAction = "set_comm_chat"
    static let preferenceTitle = "Terminals as a chat"
    static let preferenceTooltip = "Mission Control and every agent's Terminal tab draw the "
        + "conversation as a chat whose replies type themselves in, answered from the chat. "
        + "Off is the raw terminal. The phone always shows the chat."

    /// Whether Comm draws the chat: always on the phone; on the Mac, the
    /// switch unless the person flipped this window to the other view.
    static func showsChat(preference: Bool, phone: Bool, flipped: Bool = false) -> Bool {
        if phone { return true }
        return flipped ? !preference : preference
    }

    // MARK: turns into bubbles

    /// One journal turn, as either client decoded it.
    struct Turn: Equatable {
        var seq: Int
        var kind: String
        var ts: Double
        var text: String
        var tool: String = ""
        var brief: String = ""

        init(seq: Int, kind: String, ts: Double, text: String,
             tool: String = "", brief: String = "") {
            self.seq = seq
            self.kind = kind
            self.ts = ts
            self.text = text
            self.tool = tool
            self.brief = brief
        }
    }

    enum Role: Equatable {
        /// The person, drawn on the right.
        case person
        /// Mission Control's own words, drawn on the left.
        case agent
        /// A run of tool calls folded into one quiet line.
        case steps
        /// Dark Army's note in the journal (a compaction, say), centred.
        case note
    }

    struct Bubble: Equatable, Identifiable {
        /// The first turn's `seq`: a run that grows keeps its id.
        var id: Int
        var role: Role
        var text: String
        var ts: Double
        /// The last turn folded in.
        var lastSeq: Int
        /// For `.steps`: each call's tool name, in order.
        var tools: [String] = []
        /// For `.steps`: each call's one-line brief, in order.
        var briefs: [String] = []
    }

    /// The journal as bubbles, oldest first: empty turns dropped, results
    /// dropped (a result belongs to its call), consecutive tool calls folded
    /// into one `.steps` bubble. A person's or the agent's words end a run.
    static func bubbles(_ turns: [Turn]) -> [Bubble] {
        var out: [Bubble] = []
        for turn in turns.sorted(by: { $0.seq < $1.seq }) {
            let words = turn.text.trimmingCharacters(in: .whitespacesAndNewlines)
            switch turn.kind {
            case "user":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .person, text: words,
                                  ts: turn.ts, lastSeq: turn.seq))
            case "agent":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .agent, text: words,
                                  ts: turn.ts, lastSeq: turn.seq))
            case "tool":
                let name = turn.tool.isEmpty ? "tool" : turn.tool
                let brief = turn.brief.trimmingCharacters(in: .whitespacesAndNewlines)
                if var last = out.last, last.role == .steps {
                    last.tools.append(name)
                    last.briefs.append(brief)
                    last.lastSeq = turn.seq
                    last.ts = turn.ts
                    out[out.count - 1] = last
                } else {
                    out.append(Bubble(id: turn.seq, role: .steps, text: "",
                                      ts: turn.ts, lastSeq: turn.seq,
                                      tools: [name], briefs: [brief]))
                }
            case "note":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .note, text: words,
                                  ts: turn.ts, lastSeq: turn.seq))
            default:
                continue
            }
        }
        return out
    }

    /// A folded run in one line: "⚙ 1 step · Read", "⚙ 5 steps · Read,
    /// Grep, Bash +1". Names are de-duplicated in order, three at most.
    static func stepsLine(_ tools: [String]) -> String {
        var names: [String] = []
        for tool in tools where !names.contains(tool) { names.append(tool) }
        let shown = names.prefix(3).joined(separator: ", ")
        let more = names.count > 3 ? " +\(names.count - 3)" : ""
        let count = tools.count == 1 ? "1 step" : "\(tools.count) steps"
        return names.isEmpty ? "⚙ \(count)" : "⚙ \(count) · \(shown)\(more)"
    }

    /// What the chat draws: the words alone, each with its time. A folded
    /// run of tool steps is left out — the detail lives in the terminal —
    /// so an agent's replies either side of one read as one run.
    static func chatBubbles(_ turns: [Turn]) -> [Bubble] {
        bubbles(turns).filter { $0.role != .steps }
    }

    // MARK: helpers at work

    /// One live subagent under the speaker, as either client decoded it from
    /// the row's `subagent_rows` (`BobDaemon._subagent_rows`). Each is drawn
    /// as a working line of its own under the chat and opens onto its facts.
    struct Helper: Equatable, Identifiable {
        var id: String
        var kind: String
        var work: String
        var model: String = ""
        var activity: String = ""
        var depth: Int = 0
        var card: String = ""

        init(id: String, kind: String, work: String, model: String = "",
             activity: String = "", depth: Int = 0, card: String = "") {
            self.id = id
            self.kind = kind
            self.work = work
            self.model = model
            self.activity = activity
            self.depth = depth
            self.card = card
        }
    }

    /// The longest piece of work a helper line shows before it is cut.
    static let helperWorkLimit = 64

    /// What to call a helper: its trade ("Explore", "bc-verifier"), else
    /// "helper" — never the bare hex id.
    static func helperName(_ helper: Helper) -> String {
        let kind = normalised(helper.kind)
        return kind.isEmpty ? "helper" : kind
    }

    /// The helper's working line: "Explore · Find the chat view", the work
    /// on one line and cut at `helperWorkLimit` with an ellipsis.
    static func helperLine(_ helper: Helper) -> String {
        let name = helperName(helper)
        let work = normalised(helper.work)
        guard !work.isEmpty else { return name }
        let chars = Array(work)
        let cut = chars.count > helperWorkLimit
            ? String(chars[0..<(helperWorkLimit - 1)]).trimmingCharacters(in: .whitespaces) + "…"
            : work
        return "\(name) · \(cut)"
    }

    /// The facts a click opens, label then value, empty ones left out.
    static func helperFacts(_ helper: Helper) -> [[String]] {
        var facts: [[String]] = [["Role", helperName(helper)]]
        let work = normalised(helper.work)
        if !work.isEmpty { facts.append(["Task", work]) }
        let model = normalised(helper.model)
        if !model.isEmpty { facts.append(["Model", model]) }
        let state = normalised(helper.activity)
        facts.append(["State", state.isEmpty ? "working" : state])
        facts.append(["Started by", helper.depth > 0 ? "another helper" : "this session"])
        let card = normalised(helper.card)
        if !card.isEmpty { facts.append(["Card", card]) }
        if !helper.id.isEmpty { facts.append(["Id", String(helper.id.prefix(12))]) }
        return facts
    }

    // MARK: the typing reveal

    /// How long a message takes to type itself in: a short line in a third
    /// of a second, a long answer never longer than `maxReveal`.
    static let minReveal = 0.35
    static let maxReveal = 2.4
    static let charsPerSecond = 240.0

    static func revealDuration(chars: Int) -> Double {
        min(maxReveal, max(minReveal, Double(chars) / charsPerSecond))
    }

    /// How many characters show `elapsed` seconds after the message
    /// arrived. A pure function of time, so a redraw never restarts it.
    static func revealed(chars: Int, elapsed: Double) -> Int {
        guard chars > 0 else { return 0 }
        guard elapsed > 0 else { return 0 }
        let duration = revealDuration(chars: chars)
        if elapsed >= duration { return chars }
        // Ease out: fast at first, settling on the last words.
        let t = elapsed / duration
        let eased = 1 - (1 - t) * (1 - t)
        return min(chars, max(0, Int((Double(chars) * eased).rounded(.down))))
    }

    /// The glyphs of the decrypt tail: half-width katakana and digits, the
    /// desktop's cyber-cursor rain.
    static let glyphs: [Character] = Array("ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜ0123456789")
    static let tailLength = 4
    /// How often the tail's glyphs change, in seconds.
    static let glyphTick = 0.05

    /// One frame of a message typing itself in: the settled words, the
    /// scrambled tail running ahead of them (never past the end) and
    /// whether it has finished. `seed` keeps two bubbles from scrambling in
    /// step.
    struct Frame: Equatable {
        var shown: String
        var tail: String
        var done: Bool
    }

    static func frame(_ text: String, elapsed: Double, seed: Int, reduced: Bool = false) -> Frame {
        let chars = Array(text)
        if reduced || chars.isEmpty { return Frame(shown: text, tail: "", done: true) }
        let count = revealed(chars: chars.count, elapsed: elapsed)
        if count >= chars.count { return Frame(shown: text, tail: "", done: true) }
        let tailCount = min(tailLength, chars.count - count)
        let tick = UInt64(max(0, elapsed) / glyphTick)
        var tail = ""
        for i in 0..<tailCount {
            let real = chars[count + i]
            if real == "\n" || real == " " {
                tail.append(real)
                continue
            }
            var v = UInt64(truncatingIfNeeded: seed) &* 6364136223846793005
                &+ tick &* 1442695040888963407 &+ UInt64(i) &* 2654435761
            v ^= v >> 29
            tail.append(glyphs[Int(v % UInt64(glyphs.count))])
        }
        return Frame(shown: String(chars[0..<count]), tail: tail, done: false)
    }

    /// Whether a bubble types itself in: only Mission Control's own words,
    /// and only ones that arrived while the chat was open — the history a
    /// person opens onto is simply there. `baseline` is the highest `seq`
    /// held when the chat first drew, -1 for none yet.
    static func animates(_ bubble: Bubble, baseline: Int) -> Bool {
        bubble.role == .agent && baseline >= 0 && bubble.id > baseline
    }

    /// Whether the agent's turn at `index` opens a run of its own turns, so
    /// its name is drawn once above the run — the Claude app's way — and not
    /// beside every reply. A run opens at the top or after the person's words.
    static func opensRun(_ bubbles: [Bubble], at index: Int) -> Bool {
        guard bubbles.indices.contains(index) else { return false }
        let role = bubbles[index].role
        guard role == .agent || role == .steps else { return false }
        guard index > 0 else { return true }
        let before = bubbles[index - 1].role
        return before == .person || before == .note
    }

    // MARK: how much of a long chat is drawn

    /// A long chat draws only its newest bubbles: every drawn row costs
    /// memory and layout, and a chat hundreds of turns long made both
    /// clients slow. The person asks for more with *Show earlier*.
    static let shownAtFirst = 30
    /// How many more bubbles each *Show earlier* press draws.
    static let shownPerPress = 30

    /// The index of the first bubble drawn, out of `count`, when `shown`
    /// of the newest are asked for.
    static func firstShown(count: Int, shown: Int) -> Int {
        max(0, count - max(1, shown))
    }

    /// The *Show earlier* button's words, empty while nothing is hidden.
    static func earlierLabel(hidden: Int) -> String {
        guard hidden > 0 else { return "" }
        let next = min(hidden, shownPerPress)
        return next == 1 ? "Show 1 earlier message" : "Show \(next) earlier messages"
    }

    /// `opensRun` within the drawn window: the first drawn agent bubble
    /// always carries the speaker's name, whatever is hidden above it.
    static func opensRun(_ bubbles: [Bubble], at index: Int, firstShown: Int) -> Bool {
        guard bubbles.indices.contains(index) else { return false }
        if index == firstShown {
            let role = bubbles[index].role
            return role == .agent || role == .steps
        }
        return opensRun(bubbles, at: index)
    }

    // MARK: what the person sent

    /// A message the person sent that the journal has not recorded yet.
    struct Echo: Equatable, Identifiable {
        var id: String
        var text: String
        var sentAt: Double
        /// The Mac took it (200). Taken is not received.
        var taken: Bool = false
        /// The Mac's refusal in its own words; empty while none.
        var refusal: String = ""
    }

    static let sendingMark = "sending…"
    static let takenMark = "sent"
    /// How long an echo waits for its turn before it is dropped.
    static let echoLifetime = 180.0
    /// A sent message is matched only to a person's turn written after the
    /// press, less this much for two clocks to differ.
    static let clockSlack = 30.0

    static func normalised(_ text: String) -> String {
        text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    /// Has a person's turn recorded this message? Equal words, or a turn
    /// that holds them, written no earlier than the press less `clockSlack`.
    static func landed(_ echo: Echo, turns: [Turn]) -> Bool {
        let want = normalised(echo.text)
        guard !want.isEmpty else { return true }
        for turn in turns.reversed() where turn.kind == "user" {
            if turn.ts > 0, echo.sentAt > 0, turn.ts < echo.sentAt - clockSlack { break }
            let have = normalised(turn.text)
            if have == want || have.contains(want) { return true }
        }
        return false
    }

    /// The echoes still to draw: not landed, and not older than
    /// `echoLifetime` unless refused (a refusal stays until the next send).
    static func pending(_ echoes: [Echo], turns: [Turn], now: Double) -> [Echo] {
        echoes.filter { echo in
            if !echo.refusal.isEmpty { return true }
            if now - echo.sentAt >= echoLifetime { return false }
            return !landed(echo, turns: turns)
        }
    }

    // MARK: the pace and the words

    /// Seconds between two reads of the page: quick while Mission Control
    /// works or a sent message waits, slow otherwise.
    static func followPause(running: Bool, waiting: Int) -> Double {
        running || waiting > 0 ? 1.0 : 4.0
    }

    /// The header's status, from `CommRules.status`'s word.
    static func headline(status: String) -> String {
        switch status {
        case "ready": return "online"
        case "thinking": return "thinking"
        case "starting": return "starting"
        case "ended": return "ended"
        case "off": return "offline"
        default: return status
        }
    }

    static let title = "Mission Control"
    static let placeholder = "Message Mission Control"
    static let emptyTitle = "Ask Mission Control anything"
    static let emptyHint = "What everyone is working on, where a card is, what needs you — "
        + "or tell it what to do."
    static let thinkingSpoken = "Mission Control is thinking"
    static let askLead = "Mission Control is waiting on you"

    /// A short age for a bubble's foot: "now", "4m", "2h", "3d".
    static func age(_ ts: Double, now: Double) -> String {
        guard ts > 0 else { return "" }
        let s = max(0, now - ts)
        if s < 60 { return "now" }
        if s < 3600 { return "\(Int(s / 60))m" }
        if s < 86_400 { return "\(Int(s / 3600))h" }
        return "\(Int(s / 86_400))d"
    }
}
