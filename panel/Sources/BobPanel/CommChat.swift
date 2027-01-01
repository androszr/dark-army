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
        /// The card this turn is drawn as (`CommChat.Shape`), nil for the
        /// plain bubble and from an older Mac.
        var shape: Shape? = nil
        /// What the codes in this turn stand for (`chat_names.py`); empty
        /// from an older Mac.
        var names: [NameRef] = []

        init(seq: Int, kind: String, ts: Double, text: String,
             tool: String = "", brief: String = "", files: [String] = [],
             shape: Shape? = nil, names: [NameRef] = []) {
            self.seq = seq
            self.kind = kind
            self.ts = ts
            self.text = text
            self.tool = tool
            self.brief = brief
            self.files = files
            self.shape = shape
            self.names = names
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
        /// For `.person` and `.agent`: the turn's card, or nil.
        var shape: Shape? = nil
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
        /// For `.person`: set when the words are a line Dark Army typed
        /// itself (`CommChat.fold`). The role stays `.person`.
        var fold: Fold? = nil
        /// The turns' `names`: what the drawn words are renamed from.
        var names: [NameRef] = []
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
                out.append(Bubble(id: turn.seq, role: .person, text: words, shape: turn.shape,
                                  ts: turn.ts, lastSeq: turn.seq, files: turn.files,
                                  fold: fold(words), names: turn.names))
            case "agent":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .agent, text: words, shape: turn.shape,
                                  ts: turn.ts, lastSeq: turn.seq, files: turn.files,
                                  names: turn.names))
            case "tool":
                let name = turn.tool.isEmpty ? "tool" : turn.tool
                let brief = turn.brief.trimmingCharacters(in: .whitespacesAndNewlines)
                if var last = out.last, last.role == .steps {
                    last.tools.append(name)
                    last.briefs.append(brief)
                    last.names += turn.names
                    last.lastSeq = turn.seq
                    last.ts = turn.ts
                    out[out.count - 1] = last
                } else {
                    out.append(Bubble(id: turn.seq, role: .steps, text: "",
                                      ts: turn.ts, lastSeq: turn.seq,
                                      tools: [name], briefs: [brief], names: turn.names))
                }
            case "note":
                guard !words.isEmpty else { continue }
                out.append(Bubble(id: turn.seq, role: .note, text: words,
                                  ts: turn.ts, lastSeq: turn.seq, names: turn.names))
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
    /// clients slow. The person asks for more with **Load more**; this is
    /// the most the chat opens on (`firstWindow`).
    static let shownAtFirst = 30
    /// How many more bubbles each **Load more** press draws.
    static let shownPerPress = 30

    /// The index of the first bubble drawn, out of `count`, when `shown`
    /// of the newest are asked for.
    static func firstShown(count: Int, shown: Int) -> Int {
        max(0, count - max(1, shown))
    }

    // MARK: the first window

    /// The chat opens on about this long before its newest message.
    static let windowSeconds = 3600.0
    /// Never fewer rows than this: an hour is empty after a night.
    static let shownAtLeast = 10

    /// How many of the newest bubbles the chat opens on: those within
    /// `windowSeconds` of the newest one that has a time (a bubble without
    /// one ends nothing), never under `shownAtLeast` nor over `shownAtFirst`.
    static func firstWindow(_ bubbles: [Bubble]) -> Int {
        var newest = 0.0
        var count = 0
        for bubble in bubbles.reversed() {
            if bubble.ts > 0 {
                if newest == 0 { newest = bubble.ts }
                if newest - bubble.ts > windowSeconds { break }
            }
            count += 1
            if count >= shownAtFirst { break }
        }
        return max(shownAtLeast, count)
    }

    /// Whether older messages brought by **Load more** fold away again: the
    /// reader has been away from the end since, is back on it, and nothing
    /// is under way that rows leaving would disturb.
    static func foldsBack(loaded: Bool, wentAway: Bool, atBottom: Bool, gap: Double,
                          busy: Bool) -> Bool {
        loaded && wentAway && atBottom && gap <= 1 && !busy
    }

    // MARK: reading only what is new

    /// What the chat works out from the held turns, and where the next
    /// reading may start.
    struct Built {
        var turns: [Turn] = []
        var bubbles: [Bubble] = []
        var names: [NameRef] = []
        var receipts: [Int: String] = [:]
        var step = LiveStep(line: "", count: 0, since: 0)
        var running = false
        var calendar = Calendar.current
        /// Where the person last spoke, as an index into `turns`; nil when
        /// they never did or the turns are out of order.
        var cut: Int?
        /// The names of the turns before `cut`.
        var namesBefore: [NameRef] = []
    }

    #if DEBUG
    /// Tests: how many turns went through the rules.
    nonisolated(unsafe) static var turnsRead = 0
    #endif

    /// `turns` worked out, keeping what `old` already read. Everything before
    /// the person's last words is settled: when those turns are unchanged
    /// only the ones from there on are read. Anything else (a reset, nobody
    /// has spoken, another order, another calendar) reads all of them.
    static func grown(_ old: Built?, to turns: [Turn], running: Bool,
                      calendar: Calendar = .current) -> Built {
        var before = Built()
        var from = 0
        if let old, let cut = old.cut, old.calendar == calendar, cut < turns.count,
           old.turns[...cut] == turns[...cut], rises(turns, after: cut) {
            if old.running == running, old.turns == turns { return old }
            before = old
            from = cut
        }
        let tail = from == 0 ? turns : Array(turns[from...])
        #if DEBUG
        turnsRead += tail.count
        #endif
        let at = before.cut == nil ? Int.min : turns[from].seq
        var out = Built()
        out.turns = turns
        out.running = running
        out.calendar = calendar
        out.bubbles = before.bubbles.prefix { $0.id < at } + chatBubbles(tail)
        out.receipts = receipts(tail, running: running, calendar: calendar)
        for (seq, line) in before.receipts where seq < at { out.receipts[seq] = line }
        out.step = liveStep(tail)
        let last = turns[from...].lastIndex {
            $0.kind == "user" && drawsBubble(kind: $0.kind, text: $0.text)
        }
        out.cut = before.cut != nil || rises(turns, after: 0) ? last : nil
        let split = out.cut ?? from
        out.namesBefore = joined(before.namesBefore, allNames(Array(turns[from..<split])))
        out.names = joined(out.namesBefore, allNames(Array(turns[split...])))
        return out
    }

    private static func rises(_ turns: [Turn], after index: Int) -> Bool {
        var at = index + 1
        while at < turns.count {
            if turns[at].seq <= turns[at - 1].seq { return false }
            at += 1
        }
        return true
    }

    private static func joined(_ first: [NameRef], _ then: [NameRef]) -> [NameRef] {
        var seen = Set(first.map(\.code))
        return first + then.filter { seen.insert($0.code).inserted }
    }

    // MARK: holding the place (22 Dec 2026)

    /// `firstShown` while the reader is scrolled up: drawn from the bubble
    /// that was first when they left the bottom (`heldFrom`, or the next one
    /// still there, since folding can merge bubbles), so an arrival never
    /// drops a row from above them. Without a hold, or with every held
    /// bubble gone, the newest `shown`.
    static func firstShown(bubbles: [Bubble], shown: Int, heldFrom: Int?) -> Int {
        if let held = heldFrom,
           let index = bubbles.firstIndex(where: { $0.id >= held }) {
            return index
        }
        return firstShown(count: bubbles.count, shown: shown)
    }

    /// How many bubbles arrived after the one whose last turn was `lastSeq`.
    static func arrivals(_ bubbles: [Bubble], after lastSeq: Int) -> Int {
        bubbles.reversed().prefix { $0.id > lastSeq }.count
    }

    /// The button over a chat scrolled up: what waits below, or the way back.
    static func newestLabel(unseen: Int, needsOK: Bool) -> String {
        if needsOK { return "↓ Needs your OK" }
        return unseen > 0 ? "↓ \(unseen) new" : "↓ Newest"
    }

    /// The same three states as the closed set the press is counted with.
    static func newestKind(unseen: Int, needsOK: Bool) -> String {
        if needsOK { return "needs_ok" }
        return unseen > 0 ? "new" : "plain"
    }

    /// What a screen reader says for the button.
    static func newestSpoken(unseen: Int, needsOK: Bool) -> String {
        if needsOK { return "Needs your OK, go to it" }
        if unseen == 1 { return "1 new message, go to it" }
        return unseen > 1 ? "\(unseen) new messages, go to them" : "Go to the newest messages"
    }

    /// Within this many points of the end counts as at the bottom.
    static let bottomSlack: Double = 40

    /// The scroll's geometry: the content's height, how far the reader is
    /// from its end, and the viewport's height.
    struct BottomSpot: Equatable {
        var height: Double
        var gap: Double
        var frame: Double = 0
    }

    enum BottomStep: Equatable {
        case follow
        case reader(atBottom: Bool)
        case stay
    }

    /// Following the bottom: content that grew (or a viewport that shrank)
    /// under a reader who was following is followed, unless the gap grew by
    /// more than that explains, which is the reader leaving in the same
    /// step. A move with nothing resized is the reader's own and says where
    /// they now are, except a move *towards* the end that has not reached it,
    /// which is the follow's own animation under way.
    static func bottomStep(old: BottomSpot, new: BottomSpot, following: Bool) -> BottomStep {
        if new.height != old.height || new.frame != old.frame {
            guard following else {
                // The end came to a reader who was not following: a card
                // answered, a working line gone, the box grown. They are at
                // the bottom again.
                let closer = new.height < old.height || new.frame > old.frame
                return closer && new.gap <= bottomSlack ? .reader(atBottom: true) : .stay
            }
            let explained = (new.height - old.height) - (new.frame - old.frame)
            if explained > 0, new.gap - max(old.gap, 0) - explained > 1 { return .reader(atBottom: false) }
            return .follow
        }
        if new.gap <= bottomSlack { return .reader(atBottom: true) }
        if new.gap > old.gap { return .reader(atBottom: false) }
        return .stay
    }

    /// Whether the reader's own moves have brought them to the end. Only a
    /// move counts: content that grows under them afterwards does not take
    /// them away, and one that shrinks does not bring them there.
    static func reachedEnd(_ before: Bool, gap: Double, from last: Double, resized: Bool) -> Bool {
        guard gap <= bottomSlack else { return false }
        return resized ? before : max(gap, 0) <= max(last, 0)
    }

    /// Where a chat that has come to rest counts: at the end, whatever was
    /// heard, or missed, on the way there.
    static func restsAtEnd(gap: Double, reachedEnd: Bool) -> Bool {
        reachedEnd || gap <= bottomSlack
    }

    /// The button above a chat holding older messages, empty while nothing
    /// is hidden.
    static func earlierLabel(hidden: Int) -> String {
        hidden > 0 ? "Load more" : ""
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
        /// The `seq` of the turn that recorded it: held while the echo would
        /// still wait, so that turn never answers for a second message.
        var turn: Int? = nil
        /// Set when that turn holds its words in another order: it arrived
        /// changed, and `arrived` is what the turn says.
        var changedSeq: Int? = nil
        var arrived: String = ""
    }

    /// Which turn recorded a message, and whether the words arrived changed.
    struct Heard: Equatable {
        /// An index into the turns asked about.
        var turn: Int
        var changed: Bool
    }

    static let sendingMark = "sending…"
    static let takenMark = "sent"
    /// How long an echo waits for its turn before it is dropped.
    static let echoLifetime = 180.0
    /// How long a resend is still waited for: a long turn records it late,
    /// and the button must not offer a second one meanwhile.
    static let resendHold = 3600.0
    /// A sent message is matched only to a person's turn written after the
    /// press, less this much for two clocks to differ.
    static let clockSlack = 30.0

    static func normalised(_ text: String) -> String {
        text.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    /// One message the person sent, as the matching reads it.
    struct Sent {
        /// The normalised words; "" is never matched.
        var needle: String
        var at: Double
        /// May be found inside a longer turn, or damaged.
        var loose: Bool
    }

    /// Under this many non-blank characters only equal or held words count.
    static let damagedLeast = 40

    /// Which turn of `turns` records each message, as an index, nil for
    /// none. A person's turn written no earlier than the press less
    /// `clockSlack` records it: equal words; or, for a `loose` one, words
    /// that hold them; or the same non-blank characters in another order, at
    /// least `damagedLeast` of them, which is what a reader that misplaced a
    /// piece of a typed line writes. One turn records one message, the best
    /// match first, then the earlier message. Only the last of the three is
    /// a changed arrival.
    static func heard(_ sent: [Sent], turns: [Turn]) -> [Heard?] {
        func letters(_ text: String) -> [UInt32] {
            text.unicodeScalars.filter { !$0.properties.isWhitespace }.map(\.value).sorted()
        }
        // A draw asks this each time, mostly with nothing sent: only the turns
        // that could record a message have their words read.
        let asked = sent.filter { !$0.needle.isEmpty }.map(\.at)
        guard let first = asked.min() else { return sent.map { _ in nil } }
        let said = turns.indices
            .filter { turns[$0].kind == "user"
                && (first <= 0 || turns[$0].ts <= 0 || turns[$0].ts >= first - clockSlack) }
            .map { (at: $0, ts: turns[$0].ts, text: normalised(turns[$0].text)) }
        var out: [Heard?] = sent.map { _ in nil }
        var used: Set<Int> = []
        let order = sent.indices.sorted { (sent[$0].at, $0) < (sent[$1].at, $1) }
        for rank in 0..<3 {
            for i in order where out[i] == nil {
                let message = sent[i]
                guard !message.needle.isEmpty, rank == 0 || message.loose else { continue }
                let want = rank == 2 ? letters(message.needle) : []
                if rank == 2, want.count < damagedLeast { continue }
                let found = said.first { turn in
                    if used.contains(turn.at) { return false }
                    if turn.ts > 0, message.at > 0, turn.ts < message.at - clockSlack { return false }
                    switch rank {
                    case 0: return turn.text == message.needle
                    case 1: return turn.text.contains(message.needle)
                    default: return turn.ts > 0 && letters(turn.text) == want
                    }
                }
                guard let found else { continue }
                out[i] = Heard(turn: found.at, changed: rank == 2)
                used.insert(found.at)
            }
        }
        return out
    }

    /// Has a person's turn recorded this message (`heard`)?
    static func landed(_ echo: Echo, turns: [Turn]) -> Bool {
        let want = normalised(echo.text)
        guard !want.isEmpty else { return true }
        return heard([Sent(needle: want, at: echo.sentAt, loose: true)], turns: turns)[0] != nil
    }

    /// The echoes worth holding: not older than `echoLifetime` unless
    /// refused or arrived changed, each recorded one naming its turn. A
    /// changed one goes once a later turn holds its words.
    static func settled(_ echoes: [Echo], turns: [Turn], now: Double) -> [Echo] {
        func young(_ echo: Echo) -> Bool {
            !echo.refusal.isEmpty || echo.changedSeq != nil || now - echo.sentAt < echoLifetime
        }
        var list = echoes.filter { echo in
            guard let seq = echo.changedSeq else { return true }
            return !madeGood(echo.text, after: seq, turns: turns)
        }
        var used = Set(list.compactMap(\.turn))
        func record(_ open: [Int]) {
            guard !open.isEmpty else { return }
            let free = turns.filter { !used.contains($0.seq) }
            let sent = open.map { Sent(needle: normalised(list[$0].text), at: list[$0].sentAt, loose: true) }
            for (i, found) in zip(open, heard(sent, turns: free)) {
                guard let found else { continue }
                let turn = free[found.turn]
                list[i].turn = turn.seq
                used.insert(turn.seq)
                if found.changed {
                    list[i].changedSeq = turn.seq
                    list[i].arrived = turn.text
                }
            }
        }
        let open = list.indices.filter { list[$0].refusal.isEmpty && list[$0].turn == nil }
        record(open.filter { young(list[$0]) })
        // One past its lifetime is matched after the others, and stays only
        // where it turns out to have arrived changed.
        record(open.filter { !young(list[$0]) })
        func awaitsItsTurn(_ echo: Echo) -> Bool {
            echo.turn == nil && now - echo.sentAt < resendHold && list.contains {
                $0.changedSeq != nil && resending($0.text, after: $0.sentAt, in: [echo])
            }
        }
        return list.filter { young($0) || awaitsItsTurn($0) }
    }

    /// The echoes still to draw at the foot: not recorded, and not older than
    /// `echoLifetime` unless refused (a refusal stays until the next send).
    static func pending(_ echoes: [Echo], turns: [Turn], now: Double) -> [Echo] {
        settled(echoes, turns: turns, now: now).filter {
            !$0.refusal.isEmpty || ($0.turn == nil && now - $0.sentAt < echoLifetime
                && !normalised($0.text).isEmpty)
        }
    }

    // MARK: a message that arrived changed

    /// One message recorded with its words in another order, drawn under the
    /// turn `seq` that recorded it.
    struct Changed: Equatable, Identifiable {
        var id: String
        var seq: Int
        var typed: String
        var arrived: String
        /// A send of the typed words is on its way and not yet recorded.
        var resending: Bool = false
    }

    static let changedMark = "arrived changed"
    static let typedTitle = "You typed"
    static let receivedTitle = "It received"
    static let resendTitle = "Send it again as typed"
    static let keepTitle = "It is fine"
    static let resendLead = "My last message reached you with some words out of place. "
        + "This is what I typed: "

    /// The marks to draw, out of `settled` echoes. A press the Mac never
    /// took, or refused, is never called changed.
    static func changed(_ echoes: [Echo], turns: [Turn]) -> [Changed] {
        echoes.compactMap { echo in
            guard let seq = echo.changedSeq, echo.taken, echo.refusal.isEmpty,
                  !madeGood(echo.text, after: seq, turns: turns) else { return nil }
            return Changed(id: echo.id, seq: seq, typed: echo.text, arrived: echo.arrived,
                           resending: resending(echo.text, after: echo.sentAt, in: echoes))
        }
    }

    /// Whether a message holding `typed`, sent after `at`, is still waiting
    /// for its turn. A refused one is not.
    static func resending(_ typed: String, after at: Double, in echoes: [Echo]) -> Bool {
        let want = normalised(typed)
        guard !want.isEmpty else { return false }
        return echoes.contains {
            $0.refusal.isEmpty && $0.turn == nil && $0.sentAt > at
                && normalised($0.text).contains(want)
        }
    }

    /// Whether a person's turn after `seq` holds these words: the message has
    /// since arrived whole.
    static func madeGood(_ text: String, after seq: Int, turns: [Turn]) -> Bool {
        let want = normalised(text)
        guard !want.isEmpty else { return true }
        return turns.contains { $0.kind == "user" && $0.seq > seq && normalised($0.text).contains(want) }
    }

    /// What **Send it again as typed** sends: the typed words, said to be the
    /// right ones; the words alone where both would pass `limit`.
    static func resendLine(_ typed: String, limit: Int) -> String {
        // A resend that arrived changed too is led once, not twice.
        let words = typed.hasPrefix(resendLead) ? String(typed.dropFirst(resendLead.count)) : typed
        let line = resendLead + words
        return line.unicodeScalars.count <= limit ? line : words
    }

    /// One word of either version, `moved` where the other lacks it there.
    struct WordMark: Equatable {
        var word: String
        var moved: Bool
    }

    static func wordMarks(typed: String, arrived: String) -> (typed: [WordMark], arrived: [WordMark]) {
        let before = typed.split(whereSeparator: { $0.isWhitespace }).map(String.init)
        let after = arrived.split(whereSeparator: { $0.isWhitespace }).map(String.init)
        var removed: Set<Int> = []
        var inserted: Set<Int> = []
        for change in after.difference(from: before) {
            switch change {
            case .remove(let offset, _, _): removed.insert(offset)
            case .insert(let offset, _, _): inserted.insert(offset)
            }
        }
        return (before.enumerated().map { WordMark(word: $1, moved: removed.contains($0)) },
                after.enumerated().map { WordMark(word: $1, moved: inserted.contains($0)) })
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

    /// The assistants' tool names in plain words; any other name stays.
    static let stepNames: [String: String] = [
        "Read": "Reading", "Grep": "Searching", "Glob": "Searching",
        "Edit": "Editing", "MultiEdit": "Editing", "Write": "Editing",
        "Bash": "Command", "exec_command": "Command", "run_terminal_command": "Command",
        "WebFetch": "On the web", "WebSearch": "On the web",
        "Task": "Asking a helper", "Agent": "Asking a helper",
    ]

    /// One tool call in words: "Reading · CommChat.swift", the tool alone
    /// without a brief, on one line and cut at `stepLimit`. A brief that is
    /// one absolute path shows its last part.
    static func stepWords(tool: String, brief: String) -> String {
        let raw = normalised(tool).isEmpty ? "tool" : normalised(tool)
        let name = stepNames[raw] ?? raw
        var said = normalised(brief)
        if said.hasPrefix("/"), !said.contains(" "),
           let last = said.split(separator: "/").last {
            said = String(last)
        }
        let whole = said.isEmpty ? name : "\(name) · \(said)"
        let chars = Array(whole)
        guard chars.count > stepLimit else { return whole }
        return String(chars[0..<(stepLimit - 1)]).trimmingCharacters(in: .whitespaces) + "…"
    }

    /// The live step of the turn under way: the tool calls after the
    /// person's last words. `line` is empty before the first call; `since`
    /// is the person's message time, or the first call's where nobody has
    /// spoken, so the clock does not restart each time the chat opens.
    static func liveStep(_ turns: [Turn]) -> LiveStep {
        let sorted = turns.sorted { $0.seq < $1.seq }
        var since = 0.0
        var spoke = false
        var count = 0
        var line = ""
        for turn in sorted {
            if turn.kind == "user", drawsBubble(kind: turn.kind, text: turn.text) {
                since = turn.ts
                spoke = true
                count = 0
                line = ""
            } else if turn.kind == "tool" {
                if !spoke, since == 0 { since = turn.ts }
                count += 1
                line = stepWords(tool: turn.tool,
                                 brief: named(turn.brief, names: turn.names))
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

// MARK: Dark Army's own lines (21 Dec 2026)

/// The lines Dark Army types into a conversation itself, recognised by a
/// closed list of exact leading words and drawn folded behind a chevron.
/// Case-sensitive, at position 0 of the trimmed text, so a person's own
/// words are never folded. `*` stands for one name: one or more characters
/// that are not a space, a comma or a line break.
extension CommChat {
    enum FoldKind: String, CaseIterable {
        case briefing, handoff, milestone, review, wake, nudge, account, opening
    }

    struct Fold: Equatable {
        var kind: FoldKind
        /// For a briefing: the change lines it carries; otherwise 0.
        var changes: Int
    }

    static let foldLeads: [(lead: String, kind: FoldKind)] = [
        ("BRIEFING from Dark Army", .briefing),
        ("From *, the Chief Agent, on the person's behalf, to ", .handoff),
        ("From Dark Army, for the card you coordinate", .milestone),
        ("ANALYTICS REVIEW ", .review),
        ("Goal thread: ", .wake),
        ("Dark Army noticed the same failure three times in this turn.", .nudge),
        ("Dark Army is moving this work to another Claude account.", .account),
        ("Introduce yourselves as Lead Agents in one line", .opening),
        ("Introduce yourselves as Support Agents in one line", .opening),
        ("Introduce yourself as *, the Chief Agent, in one line", .opening),
    ]

    /// Whether `text` begins with `lead`, a `*` taking one name.
    private static func leads(_ text: String, with lead: String) -> Bool {
        let parts = lead.components(separatedBy: "*")
        guard parts.count == 2 else { return text.hasPrefix(lead) }
        guard text.hasPrefix(parts[0]) else { return false }
        let rest = text.dropFirst(parts[0].count)
        let name = rest.prefix { $0 != " " && $0 != "," && !$0.isNewline }
        guard !name.isEmpty else { return false }
        return rest.dropFirst(name.count).hasPrefix(parts[1])
    }

    /// The fold for a person-role line, or nil when the person typed it.
    static func fold(_ text: String) -> Fold? {
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let hit = foldLeads.first(where: { leads(words, with: $0.lead) }) else {
            return nil
        }
        guard hit.kind == .briefing else { return Fold(kind: hit.kind, changes: 0) }
        var changes = 0
        let lines = words.components(separatedBy: "\n").dropFirst()
        for raw in lines {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            let tail = "\u{2026} and "
            if line.hasPrefix(tail), line.hasSuffix(" more"),
               let n = Int(line.dropFirst(tail.count).dropLast(" more".count)) {
                changes += n
            } else {
                changes += 1
            }
        }
        return Fold(kind: .briefing, changes: changes)
    }

    static func foldLabel(_ kind: FoldKind) -> String {
        switch kind {
        case .briefing: return "Briefing"
        case .handoff: return "Hand-off from the Chief Agent"
        case .milestone: return "Card milestone"
        case .review: return "Analytics review"
        case .wake: return "Goal thread wake"
        case .nudge: return "Nudge from Dark Army"
        case .account: return "Account hand-off"
        case .opening: return "Opening instructions"
        }
    }

    /// The collapsed row's words: "Briefing · 2 changes".
    static func foldLine(_ fold: Fold) -> String {
        let label = foldLabel(fold.kind)
        guard fold.kind == .briefing, fold.changes > 0 else { return label }
        return label + " \u{00B7} \(fold.changes) " + (fold.changes == 1 ? "change" : "changes")
    }
}

// MARK: - What the card asked, and what is happening

/// A card's run says nothing for minutes while it reads. The chat opens with
/// the card's own request, read from the board and never from the transcript,
/// and says what the agent is doing rather than that nothing was said.
extension CommChat {
    struct CardRequest: Equatable {
        var heading: String
        var title: String
        /// The card's summary on one line, "" where it only repeats the title.
        var words: String
        /// The run opened with a slash command, which the journal drops.
        var slashOpened: Bool
    }

    static let requestLimit = 240

    /// What the card asked of this run; nil for a card with no title.
    static func cardRequest(title: String, summary: String, cardKind: String,
                            originBy: String, refining: Bool) -> CardRequest? {
        let name = normalised(title)
        guard !name.isEmpty else { return nil }
        let heading: String
        var slash = false
        switch originBy {
        case "card-review", "card-review-merge": heading = "Checking what this card built"
        case "card-merge-fix": heading = "Fixing this card's merge"
        case "card-consult": heading = "Answering a question about this card"
        default:
            if cardKind == "scout" {
                heading = "This card asks for a scouting report"
                slash = true
            } else if originBy == "card-refine" || refining {
                heading = "This card asks for a plan"
                slash = true
            } else if cardKind == "goal" {
                heading = "This card runs a goal"
                slash = true
            } else if originBy == "card-start" {
                heading = "This card asks to build this"
            } else {
                heading = "From the card"
            }
        }
        var words = normalised(summary)
        if words == name { words = "" }
        if words.count > requestLimit {
            var head = words.prefix(requestLimit - 1)
            if let space = head.lastIndex(of: " ") { head = head[..<space] }
            words = head + "\u{2026}"
        }
        return CardRequest(heading: heading, title: name, words: words, slashOpened: slash)
    }

    /// What Dark Army opens such a run with where no slash command stands:
    /// `plain_prompts`' heads, a plan's split and an account hand-off.
    static let plainOpeningHeads = [
        "Write a plan for this idea: ", "Write one plan for each of the ",
        "Investigate this and write a report: ",
        "Split one card's plan into stages. ",
        "You are taking over work another Claude session started. ",
    ]

    /// The id of the bubble that holds what Dark Army typed to start the
    /// run: the very first turn of a card's chat. A run opened with a slash
    /// command must also look like one, because its own line was dropped and
    /// the first words held may be the person's.
    static func openingId(_ bubbles: [Bubble], request: CardRequest?) -> Int? {
        guard let request, let first = bubbles.first, first.id == 0, first.role == .person,
              first.fold == nil, first.shape == nil else { return nil }
        if request.slashOpened, !first.text.hasPrefix("/"),
           !plainOpeningHeads.contains(where: { first.text.hasPrefix($0) }) {
            return nil
        }
        return first.id
    }

    /// The bubble drawn folded as opening instructions when it is that one.
    static func folded(_ bubble: Bubble, opening: Int?) -> Bubble {
        guard bubble.id == opening else { return bubble }
        var folded = bubble
        folded.fold = Fold(kind: .opening, changes: 0)
        return folded
    }

    /// An empty chat in words: never "nothing" while something is happening.
    static func quietTitle(name: String, running: Bool, asking: Bool, steps: Int,
                           carded: Bool) -> String {
        let who = name.components(separatedBy: " \u{00B7} ").first ?? name
        if asking { return "\(who) is waiting for you" }
        if running { return "\(who) is working" }
        if steps > 0 || carded { return "\(who) has not written yet" }
        return "Nothing said here yet"
    }

    /// `conversation.NO_TRANSCRIPT_REASON`: the Mac's words for a session
    /// whose transcript it has not found yet. Not a failure, and not shown.
    static let noTranscriptYet = "Dark Army has not found this session's transcript yet"
}

// MARK: - Chat cards

/// The card a turn is drawn as (`chat_cards.py` reads the words once and
/// serves the reading; neither client parses them). Every field is defaulted
/// and a bad value gives no shape at all, so the turn draws as it did.
extension CommChat {
    enum CardKind: String, Codable, Equatable {
        case briefing, handoff, milestone, question, report, work
    }

    struct ShapeOption: Codable, Equatable {
        var label = ""
        var detail = ""

        init(label: String = "", detail: String = "") {
            self.label = label
            self.detail = detail
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            label = try c.decodeIfPresent(String.self, forKey: .label) ?? ""
            detail = try c.decodeIfPresent(String.self, forKey: .detail) ?? ""
        }
    }

    struct ShapeCommit: Codable, Equatable {
        var hash = ""
        /// `merged`, `pushed`, `local` or "" (the words did not say).
        var state = ""
        var title = ""
        var verdict = ""

        init(hash: String = "", state: String = "", title: String = "", verdict: String = "") {
            self.hash = hash
            self.state = state
            self.title = title
            self.verdict = verdict
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            hash = try c.decodeIfPresent(String.self, forKey: .hash) ?? ""
            state = try c.decodeIfPresent(String.self, forKey: .state) ?? ""
            title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
            verdict = try c.decodeIfPresent(String.self, forKey: .verdict) ?? ""
        }
    }

    /// One card a row or a report names, drawn as a button.
    struct ShapeCard: Codable, Equatable {
        var id = ""
        var title = ""

        init(id: String = "", title: String = "") {
            self.id = id
            self.title = title
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
            title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        }
    }

    struct ShapeRow: Codable, Equatable {
        var mark = ""
        var needs = false
        var text = ""
        var lead = ""
        var who = ""
        var about = ""
        var ask = ""
        var quote = ""
        var full = ""
        var cardId = ""
        var cardTitle = ""
        var commits: [ShapeCommit] = []
        /// Every card the row names; empty from an older Mac.
        var cards: [ShapeCard] = []
        /// An asking row's numbered options, `ask` being the question alone.
        var options: [ShapeOption] = []
        /// The daemon cut the options short; absent reads false.
        var optionsCut = false

        enum CodingKeys: String, CodingKey {
            case options
            case optionsCut = "options_cut"
            case mark, needs, text, lead, who, about, ask, quote, full, commits, cards
            case cardId = "card_id"
            case cardTitle = "card_title"
        }

        init() {}

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            func s(_ key: CodingKeys) throws -> String {
                try c.decodeIfPresent(String.self, forKey: key) ?? ""
            }
            mark = try s(.mark)
            needs = try c.decodeIfPresent(Bool.self, forKey: .needs) ?? false
            text = try s(.text)
            lead = try s(.lead)
            who = try s(.who)
            about = try s(.about)
            ask = try s(.ask)
            quote = try s(.quote)
            full = try s(.full)
            cardId = try s(.cardId)
            cardTitle = try s(.cardTitle)
            commits = try c.decodeIfPresent([ShapeCommit].self, forKey: .commits) ?? []
            cards = try c.decodeIfPresent([ShapeCard].self, forKey: .cards) ?? []
            options = try c.decodeIfPresent([ShapeOption].self, forKey: .options) ?? []
            optionsCut = try c.decodeIfPresent(Bool.self, forKey: .optionsCut) ?? false
        }
    }

    struct Shape: Codable, Equatable {
        var kind: CardKind
        var rows: [ShapeRow] = []
        var more = 0
        var title = ""
        var tasks: [String] = []
        var body = ""
        var rules = ""
        var cardId = ""
        var step = ""
        var ask = ""
        var above = ""
        var about = ""
        /// A question card's asker, as the queue names it; "" is nobody the
        /// queue would hold, and the card then has no buttons.
        var who = ""
        var question = ""
        var options: [ShapeOption] = []
        var commits: [ShapeCommit] = []
        var verdicts: [String] = []
        var checks: [String] = []
        /// A report's cards; empty from an older Mac.
        var cards: [ShapeCard] = []
        /// The work card's counts as Dark Army noted them, or none.
        var counts: [String: Int] = [:]

        enum CodingKeys: String, CodingKey {
            case kind, rows, more, title, tasks, body, rules, step, ask, above, about
            case who, question, options, commits, verdicts, checks, cards, counts
            case cardId = "card_id"
        }

        init(kind: CardKind) { self.kind = kind }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            kind = try c.decode(CardKind.self, forKey: .kind)
            func s(_ key: CodingKeys) throws -> String {
                try c.decodeIfPresent(String.self, forKey: key) ?? ""
            }
            func list<T: Decodable>(_ key: CodingKeys) throws -> [T] {
                try c.decodeIfPresent([T].self, forKey: key) ?? []
            }
            rows = try list(.rows)
            more = try c.decodeIfPresent(Int.self, forKey: .more) ?? 0
            title = try s(.title)
            tasks = try list(.tasks)
            body = try s(.body)
            rules = try s(.rules)
            cardId = try s(.cardId)
            step = try s(.step)
            ask = try s(.ask)
            above = try s(.above)
            about = try s(.about)
            who = try s(.who)
            question = try s(.question)
            options = try list(.options)
            commits = try list(.commits)
            verdicts = try list(.verdicts)
            checks = try list(.checks)
            cards = try list(.cards)
            counts = try c.decodeIfPresent([String: Int].self, forKey: .counts) ?? [:]
        }
    }

    /// The bubble that raised the chat's newest work card: the one that may
    /// be live.
    static func newestWork(in bubbles: [Bubble]) -> Int? {
        bubbles.last(where: { $0.shape?.kind == .work })?.id
    }

    /// The shape of a turn as `JSONSerialization` read it, or nil.
    static func shape(fromJSON object: Any?) -> Shape? {
        guard let object, JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object) else { return nil }
        return try? JSONDecoder().decode(Shape.self, from: data)
    }

    // MARK: the question queue's buttons

    /// One item of the person's question queue, as either client holds it.
    struct QueueEntry: Equatable {
        var id: String
        var who: String
        var question: String
        var options: [ShapeOption]
        /// How many parts a several-part item has; such an item is answered
        /// on the queue alone.
        var parts: Int = 0
    }

    private static func queueWords(_ text: String) -> String {
        // Bold and edge emphasis are dropped on both sides: the queue keeps
        // them as written, a briefing row may not.
        let edges = CharacterSet(charactersIn: "*_").union(.whitespaces)
        var words = normalised(text.replacingOccurrences(of: "**", with: ""))
            .trimmingCharacters(in: edges)
        while words.hasSuffix("\u{2026}") { words.removeLast() }
        return words.trimmingCharacters(in: edges)
    }

    /// The items a card at `id` may be: an asker has one question waiting at
    /// a time, so once a later bubble holds another of its questions, this
    /// card's is over and the item is the later card's.
    static func openEntries(_ entries: [QueueEntry], after id: Int,
                            in bubbles: [Bubble]) -> [QueueEntry] {
        guard !entries.isEmpty else { return [] }
        var later: Set<String> = []
        for bubble in bubbles.reversed() {
            if bubble.id <= id { break }
            guard let shape = bubble.shape else { continue }
            if shape.kind == .question { later.insert(shape.who) }
            for row in shape.rows where row.mark == "\u{2753}" { later.insert(row.who) }
        }
        return entries.filter { !later.contains($0.who) }
    }

    /// Every queue item that asks this: its words and its asker, for two
    /// Leads often ask in the same words. A briefing row's `ask` may run on
    /// past the question, so `prefix`.
    private static func queueHits(question: String, who: String, prefix: Bool,
                                  among entries: [QueueEntry]) -> [QueueEntry] {
        let asked = queueWords(question)
        guard !asked.isEmpty, !who.isEmpty else { return [] }
        return entries.filter { entry in
            let words = queueWords(entry.question)
            guard !words.isEmpty else { return false }
            if entry.who != who { return false }
            return prefix ? asked.hasPrefix(words) : asked == words
        }
    }

    /// The queue item a card's buttons are, or nil: the one item asking this
    /// that has options and a single part. Two matches are none, so a wrong
    /// button is never drawn.
    static func queueMatch(question: String, who: String, prefix: Bool,
                           among entries: [QueueEntry]) -> QueueEntry? {
        let hits = queueHits(question: question, who: who, prefix: prefix, among: entries)
            .filter { $0.parts == 0 && !$0.options.isEmpty }
        return hits.count == 1 ? hits[0] : nil
    }

    /// What a card with no buttons says: the Chief Agent still has the
    /// question (`held`), it waits in the queue but is not answerable from
    /// here, or it is not waiting at all.
    static func unmatchedLine(question: String, who: String, prefix: Bool,
                              among entries: [QueueEntry],
                              held: [QueueEntry] = []) -> String {
        if !queueHits(question: question, who: who, prefix: prefix, among: held).isEmpty {
            return withChiefLine
        }
        return queueHits(question: question, who: who, prefix: prefix, among: entries).isEmpty
            ? answeredLine : answerInQueueLine
    }

    /// A briefing's question row that calls nobody and still gets the
    /// question box: the Chief Agent has it, or it waits in the queue.
    static func quietAsk(_ row: ShapeRow, among entries: [QueueEntry],
                         held: [QueueEntry]) -> Bool {
        guard !row.needs, row.mark == "\u{2753}", !row.who.isEmpty else { return false }
        return [held, entries].contains {
            !queueHits(question: row.ask, who: row.who, prefix: true, among: $0).isEmpty
        }
    }

    /// An option's words without the "(recommended)" or leading
    /// "Recommended:" that its own mark already says. For the option that
    /// wears the mark alone; the words come back whole when nothing else
    /// would be left.
    static func optionLabel(_ label: String) -> String {
        let out = label
            .replacingOccurrences(of: "\\s*\\(recommended\\)", with: "",
                                  options: [.regularExpression, .caseInsensitive])
            .replacingOccurrences(of: "^\\s*recommended\\s*:\\s*", with: "",
                                  options: [.regularExpression, .caseInsensitive])
            .trimmingCharacters(in: .whitespaces)
        return out.isEmpty ? label : out
    }

    /// Under a briefing's plain options when its line stopped short.
    static let optionsCutLine =
        "Cut short in this briefing. The whole text is in the asker's own chat."

    static let answerHold: Double = 3.0
    static let answeredLine = "Not waiting in your question queue."
    static let answerInQueueLine = "Answer this in the question queue"
    static let withChiefLine = "With the Chief Agent"
    static let otherAnswersLine = "Other answers: in the question queue"
    static let recommendedMark = "RECOMMENDED"

    /// The wait before a pressed option is sent, per card. Pure: the clients'
    /// holds drive it with their own clock and queue.
    struct AnswerHold: Equatable {
        struct Pick: Equatable {
            var itemId: String
            /// 1-based, as `chief_queue_answer` counts.
            var option: Int
            var label: String
            var at: Double
        }

        enum State: Equatable {
            case held(Pick)
            case sending(Pick)
            case sent(Pick)
            case refused(String)
        }

        private(set) var states: [String: State] = [:]

        /// False while this card is already held, sending or sent.
        @discardableResult
        mutating func press(_ key: String, itemId: String, option: Int, label: String,
                            now: Double) -> Bool {
            switch states[key] {
            case .held, .sending, .sent: return false
            default: break
            }
            states[key] = .held(Pick(itemId: itemId, option: option, label: label, at: now))
            return true
        }

        mutating func undo(_ key: String) {
            if case .held = states[key] { states[key] = nil }
        }

        /// The pick to send once the hold is over, or nil: not due yet, undone,
        /// or its item is no longer among `live`, when nothing is sent.
        mutating func release(_ key: String, now: Double, live: [String],
                              force: Bool = false) -> Pick? {
            guard case .held(let pick) = states[key] else { return nil }
            guard force || now - pick.at >= CommChat.answerHold else { return nil }
            guard live.contains(pick.itemId) else {
                states[key] = nil
                return nil
            }
            states[key] = .sending(pick)
            return pick
        }

        /// Every held key, for a client that must send now.
        var heldKeys: [String] {
            states.compactMap { key, state in
                if case .held = state { return key }
                return nil
            }.sorted()
        }

        mutating func settle(_ key: String, refusal: String) {
            guard case .sending(let pick) = states[key] else { return }
            states[key] = refusal.isEmpty ? .sent(pick) : .refused(refusal)
        }

        /// Free a sent card whose answer turned out not to have landed.
        mutating func reopen(_ key: String) {
            if case .sent = states[key] { states[key] = nil }
        }
    }

    // MARK: drawing rules

    /// A briefing row's SF Symbol.
    static func markSymbol(_ mark: String) -> String {
        switch mark {
        case "\u{2753}": return "questionmark.circle"
        case "\u{21A9}": return "arrow.uturn.backward"
        case "\u{23F3}": return "hourglass"
        case "\u{26D4}": return "xmark.octagon"
        case "\u{26A0}": return "exclamationmark.triangle"
        case "\u{23CF}": return "tray.full"
        case "\u{23F8}": return "pause.circle"
        case "\u{2713}": return "checkmark"
        case "\u{25B8}": return "play"
        case "\u{2934}": return "arrow.merge"
        case "\u{1F50D}": return "magnifyingglass"
        case "\u{FF0B}": return "plus"
        case "\u{1F4C4}": return "doc.text"
        case "\u{21E0}": return "tray.and.arrow.up"
        default: return "circle"
        }
    }

    /// A needs-you row's coloured tag.
    static func markTag(_ mark: String) -> String {
        switch mark {
        case "\u{2753}": return "ASKS YOU"
        case "\u{21A9}": return "ANSWERED"
        case "\u{23F3}": return "NEEDS YOU"
        case "\u{26D4}": return "STOP"
        case "\u{26A0}": return "WORRYING"
        case "\u{23F8}": return "IDLE"
        case "\u{23CF}": return "HOLDS A PLACE"
        default: return ""
        }
    }

    private static func updateWord(_ mark: String) -> String {
        switch mark {
        case "\u{2713}": return "done"
        case "\u{25B8}": return "started"
        case "\u{21C4}": return "moved"
        case "\u{FF0B}": return "new"
        case "\u{1F4C4}": return "planned"
        case "\u{2934}": return "merged"
        case "\u{1F50D}": return "reviewing"
        case "\u{2714}": return "approved"
        case "\u{22EF}": return "waiting for review"
        case "\u{21E2}": return "handed on"
        case "\u{21E0}": return "Lead full"
        case "\u{21A9}": return "answered"
        case "\u{23E9}": return "sped up"
        case "\u{23F9}": return "speed-up ended"
        case "\u{1F4A4}": return "snoozed"
        case "\u{2212}": return "removed"
        default: return "other"
        }
    }

    /// The folded updates in one line, "2 done · 1 started", in the order
    /// each kind first appears; `more` is the count the briefing left out.
    static func updateLine(_ rows: [ShapeRow], more: Int = 0) -> String {
        var order: [String] = []
        var counts: [String: Int] = [:]
        for row in rows where !row.needs {
            let word = updateWord(row.mark)
            if counts[word] == nil { order.append(word) }
            counts[word, default: 0] += 1
        }
        var parts = order.map { "\(counts[$0] ?? 0) \($0)" }
        if more > 0 { parts.append("\(more) more") }
        return parts.joined(separator: " \u{00B7} ")
    }

    static let briefingTitle = "Dark Army briefing"

    /// The header's two counts: "2 NEED YOU" and "3 updates".
    static func cardHeader(_ rows: [ShapeRow], more: Int = 0) -> (needs: String, updates: String) {
        let needs = rows.filter(\.needs).count
        let updates = rows.count - needs + more
        return (needs == 0 ? "" : "\(needs) NEED\(needs == 1 ? "S" : "") YOU",
                updates == 0 ? "" : (updates == 1 ? "1 update" : "\(updates) updates"))
    }

    /// The hand-off and milestone row: the fold line and what it is about.
    static func titledLine(_ fold: Fold, title: String) -> String {
        let words = normalised(title)
        return words.isEmpty ? foldLine(fold) : foldLine(fold) + " \u{00B7} " + words
    }

    static func milestoneStep(_ step: String) -> String {
        switch step {
        case "question": return "Its agent asks in a dialog"
        case "decision": return "A question is parked on the card"
        case "waiting": return "Its agent is waiting on an answer"
        case "planned": return "Its plan is attached"
        case "finished": return "Finished and in Done"
        default: return ""
        }
    }

    static let previewLines = 6
    static let previewChars = 480

    /// The first six lines of a long answer, or nil when it is whole already.
    static func preview(_ text: String) -> String? {
        let lines = text.components(separatedBy: "\n")
        var kept = lines.prefix(previewLines).joined(separator: "\n")
        if kept.count > previewChars {
            kept = String(kept.prefix(previewChars)).trimmingCharacters(in: .whitespaces) + "\u{2026}"
        }
        return kept == text ? nil : kept
    }

    static let showAllWord = "Show all"
    static let showLessWord = "Show less"
    static let rawWord = "Raw"
    static let rulesWord = "rules"

    /// What a commit chip says under its hash.
    static func commitState(_ state: String) -> String {
        switch state {
        case "merged": return "merged"
        case "pushed": return "pushed"
        case "local": return "local only"
        default: return ""
        }
    }
}

// MARK: - Names instead of codes

/// A card, its branch, its plan, a commit and an agent's tab read as a name
/// (`chat_names.py` works out which codes stand for what; the daemon sends them
/// beside the turn as `names`). The words themselves are never changed: these
/// rules run on what is drawn, after the markdown is parsed, so a title can
/// never become formatting. Raw, Copy reply, the queue match and everything
/// sent use the original words.
extension CommChat {
    /// What one code stands for.
    struct NameRef: Codable, Equatable {
        var code = ""
        /// `card`, `branch`, `plan`, `commit` or `tab`.
        var kind = ""
        /// The card a press opens; "" for none.
        var id = ""
        var name = ""

        init(code: String = "", kind: String = "card", id: String = "", name: String = "") {
            self.code = code
            self.kind = kind
            self.id = id
            self.name = name
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            code = try c.decodeIfPresent(String.self, forKey: .code) ?? ""
            kind = try c.decodeIfPresent(String.self, forKey: .kind) ?? ""
            id = try c.decodeIfPresent(String.self, forKey: .id) ?? ""
            name = try c.decodeIfPresent(String.self, forKey: .name) ?? ""
        }
    }

    /// The turn's `names` as `JSONSerialization` read it; a bad one is none.
    static func names(fromJSON object: Any?) -> [NameRef] {
        guard let object, JSONSerialization.isValidJSONObject(object),
              let data = try? JSONSerialization.data(withJSONObject: object),
              let list = try? JSONDecoder().decode([NameRef].self, from: data) else { return [] }
        return list
    }

    /// Every name the turns carry, one per code: what a helper's line, which
    /// has no turn of its own, is renamed with.
    static func allNames(_ turns: [Turn]) -> [NameRef] {
        var seen: Set<String> = []
        var out: [NameRef] = []
        for turn in turns {
            for name in turn.names where seen.insert(name.code).inserted { out.append(name) }
        }
        return out
    }

    /// One change to a paragraph's drawn text, in UTF-16 units.
    struct NameEdit: Equatable {
        var location: Int
        var length: Int
        /// "" removes: the title already stands beside the code.
        var text: String
        /// The card a press on the name opens; "" is no press.
        var cardId: String
    }

    /// The longest name drawn; a screen reader is given the whole one.
    static let nameLimit = 60
    /// Said when a pressed card is off the board and cannot be read.
    static let cardUnreadLine = "That card could not be read from the Mac."
    static let goneName = "a card that is gone"

    static func clippedName(_ name: String, limit: Int = nameLimit) -> String {
        guard name.count > limit else { return name }
        return String(name.prefix(limit - 1)).trimmingCharacters(in: .whitespaces) + "\u{2026}"
    }

    /// A title as one plain line: no control characters or line breaks.
    static func plainName(_ name: String) -> String {
        let kept = name.unicodeScalars.map { scalar -> Character in
            CharacterSet.controlCharacters.contains(scalar)
                || CharacterSet.newlines.contains(scalar) ? " " : Character(scalar)
        }
        return String(kept).split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
    }

    private static func words(_ text: String) -> [String] {
        text.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber }).map(String.init)
    }

    private static func matches(_ text: String, _ pattern: String) -> Bool {
        text.range(of: pattern, options: [.regularExpression, .caseInsensitive]) != nil
    }

    private static let gapMarks = CharacterSet(charactersIn:
        " \t\"'\u{201C}\u{201D}\u{2018}\u{2019}\u{AB}\u{BB}*_`:,;\u{2014}\u{2013}-()[]{}")

    /// Whether the title, or its first three words or more, stands directly
    /// before or after the span, so the code adds nothing.
    private static func titleBeside(_ ns: NSString, start: Int, end: Int, titles: [String]) -> Bool {
        let before = ns.substring(to: start).trimmingCharacters(in: gapMarks)
        let after = ns.substring(from: end).trimmingCharacters(in: gapMarks)
        let head = words(before)
        let tail = words(after)
        for title in titles {
            let want = words(title)
            guard !want.isEmpty else { continue }
            // The whole title, then the shortened forms, longest first.
            var sizes = [want.count]
            if want.count > 3 { sizes += (3..<want.count).reversed() }
            for size in sizes {
                let part = Array(want.prefix(size))
                if head.count >= size, Array(head.suffix(size)) == part,
                   let last = before.last, !".!?".contains(last) || title.hasSuffix(String(last)) {
                    return true
                }
                if tail.count >= size, Array(tail.prefix(size)) == part,
                   let first = after.first, first.isLetter || first.isNumber {
                    return true
                }
            }
        }
        return false
    }

    /// The literal backtick spans and fenced blocks of a paragraph that was
    /// never parsed as markdown: the contents are inline code.
    private static func literalCode(_ ns: NSString) -> (inline: [NSRange], fenced: [NSRange]) {
        var inline: [NSRange] = []
        var fenced: [NSRange] = []
        let text = ns as String
        if let fence = try? NSRegularExpression(pattern: "(?m)^[ \\t]*```[\\s\\S]*?(^[ \\t]*```[ \\t]*$|\\z)") {
            fence.enumerateMatches(in: text, range: NSRange(location: 0, length: ns.length)) { m, _, _ in
                if let m { fenced.append(m.range) }
            }
        }
        if let span = try? NSRegularExpression(pattern: "`([^`\\n]+)`") {
            span.enumerateMatches(in: text, range: NSRange(location: 0, length: ns.length)) { m, _, _ in
                if let m { inline.append(m.range(at: 1)) }
            }
        }
        return (inline, fenced)
    }

    private static func isWordUnit(_ ns: NSString, _ at: Int) -> Bool {
        guard at >= 0, at < ns.length, let scalar = Unicode.Scalar(ns.character(at: at)) else {
            return false
        }
        return CharacterSet.alphanumerics.contains(scalar) || scalar == "_"
    }

    private static func unit(_ ns: NSString, _ at: Int) -> String {
        at >= 0 && at < ns.length ? ns.substring(with: NSRange(location: at, length: 1)) : ""
    }

    /// Given one paragraph's drawn text, its inline-code ranges (nil when the
    /// text was never parsed: the backticks are then in it) and the names, the
    /// edits to make, in reading order and not overlapping. `titles` is the
    /// app's own title per card id, which wins over the one sent.
    static func nameEdits(_ text: String, code: [NSRange]? = nil, names: [NameRef],
                          titles: [String: String] = [:], limit: Int = nameLimit) -> [NameEdit] {
        guard !names.isEmpty, !text.isEmpty else { return [] }
        let ns = text as NSString
        var inline = code ?? []
        var fenced: [NSRange] = []
        if code == nil { (inline, fenced) = literalCode(ns) }
        var taken: [NSRange] = []
        var edits: [NameEdit] = []
        for name in names.sorted(by: { $0.code.count > $1.code.count }) where !name.code.isEmpty {
            var from = 0
            while from < ns.length {
                let found = ns.range(of: name.code, options: .literal,
                                     range: NSRange(location: from, length: ns.length - from))
                if found.location == NSNotFound { break }
                from = found.location + max(found.length, 1)
                if let edit = nameEdit(ns, found, name: name, inline: inline, fenced: fenced,
                                       literal: code == nil, titles: titles, limit: limit) {
                    let range = NSRange(location: edit.location, length: edit.length)
                    if !taken.contains(where: { NSIntersectionRange($0, range).length > 0 }) {
                        taken.append(range)
                        edits.append(edit)
                    }
                }
            }
        }
        return edits.sorted { $0.location < $1.location }
    }

    private static func nameEdit(_ ns: NSString, _ found: NSRange, name: NameRef,
                                 inline: [NSRange], fenced: [NSRange], literal: Bool,
                                 titles: [String: String], limit: Int) -> NameEdit? {
        var start = found.location
        var end = NSMaxRange(found)
        let path = name.kind == "branch" || name.kind == "plan"
        // Never inside a longer word or a file name.
        if isWordUnit(ns, start - 1) || isWordUnit(ns, end) { return nil }
        if unit(ns, start - 1) == "-" || unit(ns, end) == "-" { return nil }
        if unit(ns, start - 1) == "." && isWordUnit(ns, start - 2) { return nil }
        if unit(ns, end) == "." && isWordUnit(ns, end + 1) { return nil }
        if path {
            if unit(ns, start - 1) == "/" || unit(ns, end) == "/" { return nil }
        } else {
            // Never inside a web address or a path.
            var left = start
            var right = end
            let space = CharacterSet.whitespacesAndNewlines
            while left > 0, unit(ns, left - 1).rangeOfCharacter(from: space) == nil { left -= 1 }
            while right < ns.length, unit(ns, right).rangeOfCharacter(from: space) == nil { right += 1 }
            let chunk = ns.substring(with: NSRange(location: left, length: right - left))
            if chunk.contains("/") || chunk.contains("\\") { return nil }
        }
        if fenced.contains(where: { NSIntersectionRange($0, found).length > 0 }) { return nil }
        // Longer inline code is left alone; backticks around only the code
        // count as text.
        if let span = inline.first(where: { NSIntersectionRange($0, found).length > 0 }) {
            guard span == found else { return nil }
            if literal { start -= 1; end += 1 }
        }
        let before = ns.substring(to: start)
        let afterCard = before.range(of: "\\bcard[ \\t]+[`*]*$",
                                     options: [.regularExpression, .caseInsensitive])
        if name.kind == "card" {
            if matches(before, "\\b(commits?|merged as)[\\s:`*\"'(\\[]*$") { return nil }
            if name.code.count == 8, afterCard == nil,
               !(name.code.contains(where: \.isNumber) && name.code.contains(where: \.isLetter)) {
                return nil
            }
        }
        let sent = plainName(name.name)
        let own = plainName(titles[name.id] ?? "")
        let shown = own.isEmpty || name.id.isEmpty ? sent : own
        guard !shown.isEmpty else { return nil }
        var unitStart = start
        if let afterCard { unitStart = before.utf16.distance(from: before.startIndex, to: afterCard.lowerBound) }
        if name.kind == "card", name.id.isEmpty {
            // Only said where the text calls it a card.
            guard afterCard != nil else { return nil }
            return NameEdit(location: unitStart, length: end - unitStart,
                            text: clippedName(shown, limit: limit), cardId: "")
        }
        var unitEnd = end
        let pairs = ["(": ")", "[": "]", "{": "}"]
        if unitStart > 0, let close = pairs[unit(ns, unitStart - 1)], unit(ns, unitEnd) == close {
            unitStart -= 1
            unitEnd += 1
        }
        if name.kind != "tab",
           titleBeside(ns, start: unitStart, end: unitEnd, titles: [shown, sent]) {
            var head = unitStart
            var rest = unitEnd
            if " \t\n.,;:!?)]}".contains(unit(ns, rest)) || rest >= ns.length {
                while head > 0, " \t".contains(unit(ns, head - 1)) { head -= 1 }
            }
            if head == 0 || "\n([{".contains(unit(ns, head - 1)) {
                if ":\u{2014}\u{2013}-".contains(unit(ns, rest)), rest < ns.length { rest += 1 }
                while rest < ns.length, " \t".contains(unit(ns, rest)) { rest += 1 }
            }
            return NameEdit(location: head, length: rest - head, text: "", cardId: "")
        }
        return NameEdit(location: start, length: end - start,
                        text: clippedName(shown, limit: limit), cardId: name.id)
    }

    /// `text` with the edits made: for a plain string (a tool line, a label
    /// read aloud). `full` keeps the whole name.
    static func named(_ text: String, names: [NameRef], titles: [String: String] = [:],
                      full: Bool = false) -> String {
        let edits = nameEdits(text, names: names, titles: titles,
                              limit: full ? Int.max : nameLimit)
        guard !edits.isEmpty else { return text }
        let out = NSMutableString(string: text)
        for edit in edits.reversed() {
            out.replaceCharacters(in: NSRange(location: edit.location, length: edit.length),
                                  with: edit.text)
        }
        return out as String
    }

    // MARK: the pressable name

    /// The scheme of a name's press. The markdown parser strips every address
    /// that is not a web one, and `named` strips this one too, so only a name
    /// Dark Army drew carries it.
    static let cardScheme = "darkarmy-card"

    static func cardLink(_ id: String) -> URL? {
        guard !id.isEmpty, id.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "-" }) else {
            return nil
        }
        return URL(string: "\(cardScheme):\(id)")
    }

    static func linkedCard(_ url: URL) -> String? {
        guard url.scheme == cardScheme else { return nil }
        let id = String(url.absoluteString.dropFirst(cardScheme.count + 1))
        return id.isEmpty ? nil : id
    }

    /// Parsed words (a `Text`) with the names put in and a card's name made a
    /// link. A code block never comes here.
    static func named(_ attributed: AttributedString, names: [NameRef],
                      titles: [String: String] = [:]) -> AttributedString {
        var out = attributed
        let written = out.runs.compactMap { run in
            run.link?.scheme == cardScheme ? run.range : nil
        }
        for range in written { out[range].link = nil }
        guard !names.isEmpty else { return out }
        let text = String(out.characters)
        var code: [NSRange] = []
        var at = 0
        for run in out.runs {
            let length = String(out[run.range].characters).utf16.count
            if run.inlinePresentationIntent?.contains(.code) == true {
                code.append(NSRange(location: at, length: length))
            }
            at += length
        }
        for edit in nameEdits(text, code: code, names: names, titles: titles).reversed() {
            guard let range = Range(NSRange(location: edit.location, length: edit.length),
                                    in: out) else { continue }
            var piece = AttributedString(edit.text)
            // Bold and italic stay; a code span's face and tint go with it.
            piece.inlinePresentationIntent = out[range].runs.first?
                .inlinePresentationIntent?.subtracting(.code)
            piece.link = cardLink(edit.cardId)
            out.replaceSubrange(range, with: piece)
        }
        return out
    }

    /// What `named` would read: equal keys draw the same words.
    static func namingKey(_ names: [NameRef], titles: [String: String]) -> String {
        names.map { "\($0.code)\u{1F}\($0.name)\u{1F}\($0.id)\u{1F}\(titles[$0.id] ?? "")" }
            .joined(separator: "\u{1E}")
    }

    /// A plain string (never parsed) with the names put in as links.
    static func linked(_ text: String, names: [NameRef],
                       titles: [String: String] = [:]) -> AttributedString {
        var out = AttributedString()
        let ns = text as NSString
        var at = 0
        for edit in nameEdits(text, names: names, titles: titles) {
            out += AttributedString(ns.substring(with: NSRange(location: at,
                                                              length: edit.location - at)))
            var piece = AttributedString(edit.text)
            piece.link = cardLink(edit.cardId)
            out += piece
            at = edit.location + edit.length
        }
        out += AttributedString(ns.substring(from: at))
        return out
    }

    /// The name a commit button shows, "" when none is known.
    static func commitName(_ hash: String, names: [NameRef],
                           titles: [String: String] = [:]) -> String {
        guard let found = names.first(where: { $0.code == hash && $0.kind == "commit" })
        else { return "" }
        let own = plainName(titles[found.id] ?? "")
        return found.id.isEmpty || own.isEmpty ? plainName(found.name) : own
    }

    /// The buttons under a row or a report: every card it names, with the
    /// older single card when the list does not hold it.
    static func cardButtons(_ cards: [ShapeCard], cardId: String = "",
                            cardTitle: String = "") -> [ShapeCard] {
        var out = cards
        if !cardId.isEmpty, !out.contains(where: { $0.id == cardId }) {
            out.insert(ShapeCard(id: cardId, title: cardTitle), at: 0)
        }
        return out
    }

    /// A card's state word on its button, from the app's own board.
    static func cardState(_ column: String) -> String {
        switch column {
        case "prep": return "Prep"
        case "backlog": return "Backlog"
        case "in_progress": return "In progress"
        case "done": return "Done"
        default: return ""
        }
    }
}
