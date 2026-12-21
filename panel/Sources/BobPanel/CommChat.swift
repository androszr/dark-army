import Foundation

/// Lead Agents drawn as a chat (5 Dec 2026): the rules both clients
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
    static let preferenceTooltip = "Lead Agents and every agent's Terminal tab draw the "
        + "conversation as a chat whose replies arrive whole, answered from the chat. "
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
        /// Files the agent handed the person (`conversation.sent_files`), or
        /// pictures the person pasted (`conversation.pasted_pictures`):
        /// drawn under the words on the Mac, ignored where nothing can.
        var files: [String] = []

        init(seq: Int, kind: String, ts: Double, text: String,
             tool: String = "", brief: String = "", files: [String] = []) {
            self.seq = seq
            self.kind = kind
            self.ts = ts
            self.text = text
            self.tool = tool
            self.brief = brief
            self.files = files
        }
    }

    enum Role: Equatable {
        /// The person, drawn on the right.
        case person
        /// Lead Agents' own words, drawn on the left.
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
        /// For `.agent`: the files it handed the person; for `.person`: the
        /// pictures they pasted. In order.
        var files: [String] = []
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
                // A message of pictures alone still draws: its files are
                // what the person sent.
                guard !words.isEmpty || !turn.files.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .person, text: words,
                                  ts: turn.ts, lastSeq: turn.seq, files: turn.files))
            case "agent":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .agent, text: words,
                                  ts: turn.ts, lastSeq: turn.seq, files: turn.files))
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

    /// Whether one journal turn becomes a drawn bubble: words from the
    /// person, the agent or a note. `chatBubbles(turns)` is non-empty exactly
    /// when some turn passes (a tool turn only ever folds into `.steps`,
    /// which the chat leaves out), so a caller that only asks *is there
    /// anything* need not build them — the phone's dock asked on every
    /// keystroke.
    static func drawsBubble(kind: String, text: String, hasFiles: Bool = false) -> Bool {
        guard kind == "user" || kind == "agent" || kind == "note" else { return false }
        if kind == "user" && hasFiles { return true }
        return !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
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

    // MARK: a reply arriving

    /// A reply arrives whole (13 Dec 2026): the full text, selectable from
    /// the first frame, fades in over `fadeIn` seconds. Until then it typed
    /// itself in for up to 2.4 s with a decrypt tail.
    static let fadeIn = 0.15
    /// The newest reply carries a green left edge for `edgeHold` seconds,
    /// then the edge fades over `edgeFade`; `edgeWidth` is in points.
    static let edgeHold = 2.0
    static let edgeFade = 0.5
    static let edgeWidth = 2.0

    /// The edge's opacity `elapsed` seconds after the reply arrived: full
    /// for `edgeHold`, then fading to nothing. A pure function of time, so a
    /// redraw never restarts it.
    static func edgeOpacity(elapsed: Double) -> Double {
        guard elapsed >= 0 else { return 1 }
        if elapsed < edgeHold { return 1 }
        let t = (elapsed - edgeHold) / edgeFade
        return t >= 1 ? 0 : 1 - t
    }

    /// The id of the newest agent reply that arrived while the chat was
    /// open, the one that wears the edge; nil when none did. `baseline` is
    /// the highest `seq` held when the chat first drew, -1 for none yet.
    static func edged(_ bubbles: [Bubble], baseline: Int) -> Int? {
        guard let last = bubbles.last(where: { $0.role == .agent }) else { return nil }
        return animates(last, baseline: baseline) ? last.id : nil
    }

    /// Whether a bubble fades in: only Lead Agents' own words, and
    /// only ones that arrived while the chat was open — the history a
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

    // MARK: days and the foot of a bubble

    /// The calendar day a timestamp falls on, as one comparable number
    /// (20261213); 0 for no time. `calendar` is the reader's own.
    static func dayKey(_ ts: Double, calendar: Calendar = .current) -> Int {
        guard ts > 0 else { return 0 }
        let c = calendar.dateComponents([.year, .month, .day],
                                        from: Date(timeIntervalSince1970: ts))
        return (c.year ?? 0) * 10_000 + (c.month ?? 0) * 100 + (c.day ?? 0)
    }

    /// Whether a day divider is drawn above the bubble at `index`: it sits
    /// on a different calendar day from the nearest timed bubble before it.
    /// The first bubble never has one above it, and a bubble with no time
    /// neither starts a day nor ends one.
    static func startsDay(_ bubbles: [Bubble], at index: Int,
                          calendar: Calendar = .current) -> Bool {
        guard bubbles.indices.contains(index), index > 0 else { return false }
        let today = dayKey(bubbles[index].ts, calendar: calendar)
        guard today > 0 else { return false }
        var before = index - 1
        while before >= 0 {
            let day = dayKey(bubbles[before].ts, calendar: calendar)
            if day > 0 { return day != today }
            before -= 1
        }
        return false
    }

    /// The divider's words: "Today", "Yesterday", else "Fri 11 Dec".
    static func dayLabel(_ ts: Double, now: Double, calendar: Calendar = .current) -> String {
        let day = dayKey(ts, calendar: calendar)
        if day == dayKey(now, calendar: calendar) { return "Today" }
        let before = calendar.date(byAdding: .day, value: -1,
                                   to: Date(timeIntervalSince1970: now))
        if let before, day == dayKey(before.timeIntervalSince1970, calendar: calendar) {
            return "Yesterday"
        }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.dateFormat = "EEE d MMM"
        return f.string(from: Date(timeIntervalSince1970: ts))
    }

    /// A bubble's time of day, "HH:mm", empty for no time.
    static func clock(_ ts: Double, calendar: Calendar = .current) -> String {
        guard ts > 0 else { return "" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.calendar = calendar
        f.timeZone = calendar.timeZone
        f.dateFormat = "HH:mm"
        return f.string(from: Date(timeIntervalSince1970: ts))
    }

    /// How long a tapped bubble on the phone shows its time.
    static let timeHold = 3.0
    /// How long a copy button says "copied".
    static let copiedHold = 1.0

    /// Whether the agent's bubble at `index` is the last of its run — the
    /// one that carries the copy row and the time.
    static func endsRun(_ bubbles: [Bubble], at index: Int) -> Bool {
        guard bubbles.indices.contains(index), bubbles[index].role == .agent else { return false }
        return index == bubbles.count - 1 || bubbles[index + 1].role != .agent
    }

    /// The raw markdown of the whole run of the agent's replies ending at
    /// `index`, replies joined by a blank line.
    static func runMarkdown(_ bubbles: [Bubble], endingAt index: Int) -> String {
        guard bubbles.indices.contains(index), bubbles[index].role == .agent else { return "" }
        var first = index
        while first > 0, bubbles[first - 1].role == .agent { first -= 1 }
        return bubbles[first...index].map(\.text).joined(separator: "\n\n")
    }

    /// The words an agent run is copied as, plain: the markdown's marks
    /// taken out, its text kept. A fence line goes; a heading's `#`s, a
    /// quote's `>` and list stars go; `**`, `__` and backticks go; a link
    /// `[label](url)` reads as its label.
    static func plainText(_ markdown: String) -> String {
        var lines: [String] = []
        for raw in markdown.components(separatedBy: "\n") {
            var line = raw
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("```") { continue }
            if let r = line.range(of: "^\\s{0,3}#{1,6}\\s+", options: .regularExpression) {
                line.removeSubrange(r)
            }
            if let r = line.range(of: "^\\s*>\\s?", options: .regularExpression) {
                line.removeSubrange(r)
            }
            line = line.replacingOccurrences(of: "\\[([^\\]]+)\\]\\([^)]*\\)", with: "$1",
                                             options: .regularExpression)
            for mark in ["**", "__", "`"] {
                line = line.replacingOccurrences(of: mark, with: "")
            }
            lines.append(line)
        }
        return lines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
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

    /// How long after a send or a tab's focus the page is read every second
    /// even when nothing runs: a reply is about to land.
    static let burstWindow = 30.0

    /// Seconds between two reads of the page: quick while Lead Agents
    /// works, a sent message waits, or `sinceActive` seconds ago a message
    /// went out or the tab took focus; slow otherwise.
    static func followPause(running: Bool, waiting: Int, sinceActive: Double = .infinity) -> Double {
        running || waiting > 0 || sinceActive < burstWindow ? 1.0 : 4.0
    }

    // MARK: the connection

    /// Failed reads in a row before the chat says the Mac is not answering.
    static let missesBeforeLost = 2
    static let linkLostWords = "Dark Army is not answering"
    static let linkRetryWord = "Retry"
    static let linkBackWord = "back"
    /// How long the strip stays, mint, saying "back" before it collapses.
    static let linkBackHold = 1.0
    static let sendWaitsPlaceholder = "Dark Army is not answering"

    /// The strip's line: "Dark Army is not answering · last update 14:07",
    /// the clock left off when no read ever landed.
    static func linkLostLine(lastGood: Double) -> String {
        guard lastGood > 0 else { return linkLostWords }
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return "\(linkLostWords) · last update \(f.string(from: Date(timeIntervalSince1970: lastGood)))"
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

    // MARK: where the chat stands, at a glance

    /// The chat's one state, the same four words on the Mac and the phone
    /// (19 Dec 2026): working, waiting on a person, finished, gone — plus
    /// the moment before a new session has its id.
    enum Phase: String, Equatable {
        case starting
        case working
        case needsYou
        case yourTurn
        case ended
    }

    /// The phase from `CommRules.status`'s word, whether the row is running
    /// and whether a permission or a question waits on a person. A wait
    /// outranks work: nothing moves until it is answered.
    static func phase(status: String, running: Bool, waiting: Bool) -> Phase {
        switch status {
        case "ended", "off", "older Mac": return .ended
        case "starting": return .starting
        default: break
        }
        if waiting { return .needsYou }
        if running || status == "thinking" { return .working }
        return .yourTurn
    }

    /// The phase's word on the pill.
    static func phaseWord(_ phase: Phase) -> String {
        switch phase {
        case .starting: return "STARTING"
        case .working: return "WORKING"
        case .needsYou: return "NEEDS YOU"
        case .yourTurn: return "YOUR TURN"
        case .ended: return "ENDED"
        }
    }

    /// What typing does now, for the composer's empty field; empty where
    /// the caller keeps its own words (starting, ended).
    static func phaseHint(_ phase: Phase, name: String = title) -> String {
        switch phase {
        case .working: return "Working — a message now waits in line"
        case .needsYou: return "Answer above, or type to \(name)"
        case .yourTurn: return "Your turn — message \(name)"
        case .starting, .ended: return ""
        }
    }

    /// The step the agent is on, for the working line at the foot of the
    /// chat: the newest tool call since the person last spoke, how many
    /// calls that turn has made and when the turn began.
    struct LiveStep: Equatable {
        var line: String
        var count: Int
        var since: Double

        init(line: String, count: Int, since: Double) {
            self.line = line
            self.count = count
            self.since = since
        }
    }

    /// The longest step line shown before it is cut.
    static let stepLimit = 64

    /// One tool call in words: "Read · CommChat.swift", the tool alone
    /// without a brief, on one line and cut at `stepLimit`.
    static func stepWords(tool: String, brief: String) -> String {
        let name = normalised(tool).isEmpty ? "tool" : normalised(tool)
        let said = normalised(brief)
        let whole = said.isEmpty ? name : "\(name) · \(said)"
        let chars = Array(whole)
        guard chars.count > stepLimit else { return whole }
        return String(chars[0..<(stepLimit - 1)]).trimmingCharacters(in: .whitespaces) + "…"
    }

    /// The live step of the turn under way: the tool calls after the
    /// person's last words. `line` is empty before the first call; `since`
    /// is the person's message time (0 with none).
    static func liveStep(_ turns: [Turn]) -> LiveStep {
        let sorted = turns.sorted { $0.seq < $1.seq }
        var since = 0.0
        var count = 0
        var line = ""
        for turn in sorted {
            if turn.kind == "user", drawsBubble(kind: turn.kind, text: turn.text) {
                since = turn.ts
                count = 0
                line = ""
            } else if turn.kind == "tool" {
                count += 1
                line = stepWords(tool: turn.tool, brief: turn.brief)
            }
        }
        return LiveStep(line: line, count: count, since: since)
    }

    /// "1 step", "12 steps".
    static func stepCount(_ count: Int) -> String {
        count == 1 ? "1 step" : "\(count) steps"
    }

    /// A span of time, short: "9s", "3m 05s", "1h 02m".
    static func duration(_ seconds: Double) -> String {
        let s = max(0, Int(seconds))
        if s < 60 { return "\(s)s" }
        if s < 3600 { return String(format: "%dm %02ds", s / 60, s % 60) }
        return String(format: "%dh %02dm", s / 3600, (s % 3600) / 60)
    }

    /// The receipt under each finished exchange — "✓ Finished 14:32 ·
    /// 3m 05s · 12 steps" — keyed by the `seq` of the exchange's last reply,
    /// the agent bubble it is drawn under. An exchange runs from the
    /// person's words to their next; one with no reply has no receipt, and
    /// the newest has none while the agent is still `running`.
    static func receipts(_ turns: [Turn], running: Bool,
                         calendar: Calendar = .current) -> [Int: String] {
        var out: [Int: String] = [:]
        var start = 0.0
        var open = false
        var steps = 0
        var reply: Int?
        var end = 0.0
        func close() {
            guard open, let reply else { return }
            let at = clock(end, calendar: calendar)
            var parts = [at.isEmpty ? "✓ Finished" : "✓ Finished \(at)"]
            if start > 0, end >= start { parts.append(duration(end - start)) }
            if steps > 0 { parts.append(stepCount(steps)) }
            out[reply] = parts.joined(separator: " · ")
        }
        for turn in turns.sorted(by: { $0.seq < $1.seq }) {
            switch turn.kind {
            case "user" where drawsBubble(kind: turn.kind, text: turn.text):
                close()
                open = true
                start = turn.ts
                steps = 0
                reply = nil
                end = turn.ts
            case "tool":
                steps += 1
                end = max(end, turn.ts)
            case "agent" where drawsBubble(kind: turn.kind, text: turn.text):
                reply = turn.seq
                end = max(end, turn.ts)
            default:
                continue
            }
        }
        if !running { close() }
        return out
    }

    /// Whether the newest exchange is still under way, so its receipt
    /// waits: the agent's own turn running, or any helper it started still
    /// at work (20 Dec 2026). A turn that ended on "the verifier is still
    /// running" is not finished while that verifier runs.
    static func exchangeOpen(running: Bool, helpers: Int) -> Bool {
        running || helpers > 0
    }

    // MARK: - Answer in your own words

    /// Whether a line typed or spoken now answers the open question in the
    /// person's own words: one question, pick-one, with options to show. The
    /// daemon re-reads the question at the moment it types (21 Dec 2026).
    static func answersInOwnWords(questionCount: Int, multiSelect: Bool, optionCount: Int) -> Bool {
        questionCount == 1 && !multiSelect && optionCount > 0
    }

    static let ownWordsPlaceholder = "Pick an answer above, or type your own"
    static let ownWordsSentLine = "Answered in your words \u{2014} waiting for the reply"

    // MARK: - The question dock

    /// How long the dock stays after the last question cleared, so the next
    /// question changes its words in place instead of the box closing and
    /// reopening (21 Dec 2026).
    static let askSettle: TimeInterval = 1.5
    /// The dock never takes more than this share of the chat's height.
    static let askDockMaxFraction = 0.45
    static let askAnsweredLine = "Answered \u{2014} waiting for the reply"

    /// Whether the dock holds its place: while an ask waits, or for
    /// `askSettle` after the last one cleared.
    static func askDockShows(hasAsk: Bool, clearedAt: Double?, now: Double) -> Bool {
        if hasAsk { return true }
        guard let clearedAt else { return false }
        return now - clearedAt < askSettle
    }

    /// The dock's height: the larger of what the content measures and what
    /// was held, capped, so it never shrinks within one run of questions.
    static func askDockHeight(measured: Double, held: Double, cap: Double) -> Double {
        min(cap, max(measured, held))
    }

    /// The option a spoken line picks, or nil. Whole normalised labels, one
    /// containing label or an explicit ordinal; two matches are nil, never a
    /// guess. Only for a single, pick-one question.
    static func spokenPick(words: String, options: [String]) -> Int? {
        func norm(_ t: String) -> String {
            let kept = t.lowercased().unicodeScalars.map { scalar -> Character in
                CharacterSet.alphanumerics.contains(scalar) ? Character(scalar) : " "
            }
            return String(kept).split(separator: " ").joined(separator: " ")
        }
        let spoken = norm(words)
        guard !spoken.isEmpty, !options.isEmpty else { return nil }
        let labels = options.map(norm)
        let exact = labels.indices.filter { !labels[$0].isEmpty && labels[$0] == spoken }
        if exact.count == 1 { return exact[0] }
        if exact.count > 1 { return nil }
        // Containment never guesses through a negation ("don't cancel it") or a
        // long hedge around the label; only an exact label or an ordinal does.
        let spokenTokens = spoken.split(separator: " ").map(String.init)
        let negations: Set<String> = ["not", "dont", "don", "no", "never", "t", "cant", "wont", "without"]
        let negated = spokenTokens.contains { negations.contains($0) }
        let padded = " " + spoken + " "
        let inside = labels.indices.filter {
            !labels[$0].isEmpty && padded.contains(" " + labels[$0] + " ")
        }
        if !inside.isEmpty, negated { return nil }
        if inside.count == 1 {
            let extra = spokenTokens.count - labels[inside[0]].split(separator: " ").count
            return extra <= 3 ? inside[0] : nil
        }
        if inside.count > 1 { return nil }
        // A phrase of two or more words that sits inside exactly one label
        // ("stand by" for "Stand by for now"); a single word never does.
        if spoken.contains(" "), !negated {
            let within = labels.indices.filter { (" " + labels[$0] + " ").contains(padded) }
            if within.count == 1 { return within[0] }
            if within.count > 1 { return nil }
        }
        let ordinals = ["one": 1, "first": 1, "1st": 1, "two": 2, "second": 2, "2nd": 2,
                        "three": 3, "third": 3, "3rd": 3, "four": 4, "fourth": 4, "4th": 4,
                        "five": 5, "fifth": 5, "5th": 5, "six": 6, "sixth": 6]
        var tokens = spoken.split(separator: " ").map(String.init)
        if tokens.first == "option" || tokens.first == "number" { tokens.removeFirst() }
        if tokens.first == "the" { tokens.removeFirst() }
        guard tokens.count == 1 else { return nil }
        let n = Int(tokens[0]) ?? ordinals[tokens[0]]
        guard let n, n >= 1, n <= options.count else { return nil }
        return n - 1
    }

    static let title = "Lead Agents"
    static let placeholder = "Message Lead Agents"
    static let emptyTitle = "Ask Lead Agents anything"
    static let emptyHint = "What everyone is working on, where a card is, what needs you — "
        + "or tell it what to do."
    static let thinkingSpoken = "Lead Agents is thinking"
    static let askLead = "Lead Agents is waiting on you"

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
