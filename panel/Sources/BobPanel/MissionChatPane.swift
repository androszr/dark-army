import SwiftUI

/// The chat over a hosted terminal (5 Dec 2026, `CommChat`): Lead
/// Agents' conversation in Comm, and every agent's Terminal tab, drawn in
/// the Claude app's shape instead of the raw terminal, on Settings ▸ General
/// ▸ Hosted terminal ▸ *Terminals as a chat* (on by default). The terminal
/// keeps running underneath; the chat reads its journal and types into it. The words are the
/// session's journal (`GET /api/conversation`, either token), read about
/// every second while Lead Agents works or a sent message waits and
/// every four seconds otherwise, and only while this pane is on screen. A
/// message goes out on `terminal_input`'s text route, exactly as the old
/// rail's Send did. A new answer arrives whole — a 150 ms fade, selectable
/// from the first frame, a green edge on the newest for two seconds; history a
/// person opens onto is simply there. A permission dialog or a picker cannot be drawn from the journal,
/// so the chat names the ask and offers the terminal (`onShowTerminal`).

// MARK: the feed

/// When a message last went out or a tab took focus, for `CommChat.followPause`'s
/// burst. A class held in `@State`: stamping it redraws nothing.
final class CommPace {
    private var at = Date.distantPast
    func touch() { at = Date() }
    var sinceActive: Double { Date().timeIntervalSince(at) }
}

/// One session's journal as the chat holds it.
struct CommChatLog: Equatable {
    var turns: [CommChat.Turn] = []
    var nextSeq = 0
    var key = ""
    var total = 0
    /// The highest `seq` held when the chat first drew; -1 until then.
    var baseline = -1
    /// When each animating bubble arrived (by `seq`), for the reveal.
    var arrived: [Int: Date] = [:]
    /// The Mac's sentence when it has no journal for the session yet.
    var reason = ""
    var loaded = false
    /// Two reads in a row failed: the Mac is not answering (the strip).
    var linkDown = false
    /// When the last good read landed, set as the link goes down.
    var lastGood: Double = 0
    /// The work card's reading (`WorkInHand`): memory only, stored only when
    /// its revision or its minute moved.
    var work: WorkInHandReading?
}

/// The chat's memory, per session, for the life of the panel: switching
/// Lead Agents' tabs back and forth shows what was held at once.
/// Memory only, never written to disk.
@MainActor
final class CommChatFeed: ObservableObject {
    static let shared = CommChatFeed()
    @Published private(set) var logs: [String: CommChatLog] = [:]
    @Published var echoes: [String: [CommChat.Echo]] = [:]
    private var inFlight: Set<String> = []
    /// Reads that failed in a row, and when one last landed: held apart from
    /// the log so a poll that changes neither publishes nothing.
    private var misses: [String: Int] = [:]
    private var lastGoodAt: [String: Double] = [:]

    /// A present further than this from the cursor is jumped to: the chat
    /// shows the newest turns, never minutes of paging from turn 0.
    static let tailTurns = 400

    func log(_ session: String) -> CommChatLog { logs[session] ?? CommChatLog() }

    /// Read every page the Mac has past the cursor, up to a few hops.
    func pull(_ session: String, client: DaemonClient) async {
        guard !session.isEmpty, !inFlight.contains(session),
              !adopted.contains(session) else { return }
        inFlight.insert(session)
        defer { inFlight.remove(session) }
        for _ in 0..<6 {
            var log = self.log(session)
            guard let page = await client.conversationPage(
                session: session, since: log.nextSeq, key: log.key,
                work: log.work?.rev ?? "0") else {
                let n = (misses[session] ?? 0) + 1
                misses[session] = n
                if n >= CommChat.missesBeforeLost {
                    var down = self.log(session)
                    if !down.linkDown {
                        down.linkDown = true
                        down.lastGood = lastGoodAt[session] ?? 0
                        store(down, session)
                        // Once per outage, where it begins: the strip is
                        // rebuilt on every remount and counted nothing.
                        PanelAnalytics.track("comm_link_lost_shown", ["surface": "mac"])
                    }
                }
                return
            }
            misses[session] = 0
            lastGoodAt[session] = Date().timeIntervalSince1970
            log = self.log(session)
            log.linkDown = false
            if !page.available {
                log.reason = page.reason
                log.loaded = true
                if log.baseline < 0 { log.baseline = 0 }
                store(log, session)
                return
            }
            log.reason = ""
            if page.reset || (!log.key.isEmpty && page.key != log.key) {
                log.turns = []
                log.arrived = [:]
                log.work = nil
                // Their turns' numbers begin anew.
                echoes[session]?.removeAll { $0.turn != nil && $0.refusal.isEmpty }
            }
            log.work = WorkInHand.merged(page.work, into: log.work)
            log.key = page.key
            log.total = page.total
            let known = Set(log.turns.map(\.seq))
            let fresh = page.turns.filter { !known.contains($0.seq) }
            let now = Date()
            if log.loaded {
                for turn in fresh where turn.kind == "agent" { log.arrived[turn.seq] = now }
            }
            log.turns.append(contentsOf: fresh)
            log.nextSeq = max(log.nextSeq, page.nextSeq)
            // First read: jump to the tail of a long history.
            if !log.loaded, page.total - log.nextSeq > Self.tailTurns {
                log.nextSeq = page.total - Self.tailTurns
                log.turns = []
                store(log, session)
                continue
            }
            if !page.more {
                if !log.loaded {
                    log.loaded = true
                    log.baseline = log.turns.map(\.seq).max() ?? 0
                }
                store(log, session)
                return
            }
            store(log, session)
        }
        var log = self.log(session)
        if !log.loaded {
            log.loaded = true
            log.baseline = log.turns.map(\.seq).max() ?? 0
            store(log, session)
        }
    }

    /// Sessions whose journal a test handed in (`adopt`): never read from
    /// the Mac, so a hosted test counts only what it did itself.
    private var adopted: Set<String> = []

    /// Tests: hold `turns` as `session`'s whole journal, already read, as
    /// the first read landing would (`baseline` the newest `seq`, so
    /// nothing reveals), through `store` like every read.
    func adopt(turns: [CommChat.Turn], session: String) {
        adopted.insert(session)
        var log = CommChatLog()
        log.turns = turns
        log.nextSeq = (turns.map(\.seq).max() ?? -1) + 1
        log.total = turns.count
        log.key = "adopted"
        log.loaded = true
        log.baseline = turns.map(\.seq).max() ?? 0
        store(log, session)
    }

    /// Tests: the link to the Mac, as two failed reads or a good one set it.
    func adoptLink(down: Bool, session: String) {
        var log = self.log(session)
        log.linkDown = down
        store(log, session)
    }

    /// Tests: forget a session's journal, its echoes and its adoption.
    func forget(_ session: String) {
        adopted.remove(session)
        misses[session] = nil
        lastGoodAt[session] = nil
        built[session] = nil
        receipts[session] = nil
        steps[session] = nil
        if logs[session] != nil { logs[session] = nil }
        if echoes[session] != nil { echoes[session] = nil }
    }

    /// A poll that brought nothing new publishes nothing: an unchanged
    /// write would still fire `objectWillChange` and redraw every chat on
    /// screen once a second, the composer included.
    private func store(_ log: CommChatLog, _ session: String) {
        guard logs[session] != log else { return }
        if logs[session]?.turns != log.turns {
            built[session] = CommChat.chatBubbles(log.turns)
            named[session] = CommChat.allNames(log.turns)
            receipts[session] = CommChat.receipts(log.turns, running: false)
            steps[session] = CommChat.liveStep(log.turns)
        }
        logs[session] = log
    }

    /// The bubbles of each session's journal, rebuilt only when its turns
    /// change.
    private var built: [String: [CommChat.Bubble]] = [:]
    private var named: [String: [CommChat.NameRef]] = [:]
    /// Each finished exchange's receipt and the step under way, rebuilt with
    /// the bubbles (`CommChat.receipts`, `CommChat.liveStep`).
    private var receipts: [String: [Int: String]] = [:]
    private var steps: [String: CommChat.LiveStep] = [:]

    func bubbles(_ session: String) -> [CommChat.Bubble] { built[session] ?? [] }
    /// Every name the held turns carry.
    func names(_ session: String) -> [CommChat.NameRef] { named[session] ?? [] }
    func receipts(_ session: String) -> [Int: String] { receipts[session] ?? [:] }
    func liveStep(_ session: String) -> CommChat.LiveStep {
        steps[session] ?? CommChat.LiveStep(line: "", count: 0, since: 0)
    }

    func pending(_ session: String) -> [CommChat.Echo] {
        CommChat.pending(echoes[session] ?? [], turns: log(session).turns,
                         now: Date().timeIntervalSince1970)
    }

    /// The messages recorded with their words in another order.
    func changed(_ session: String) -> [CommChat.Changed] {
        let turns = log(session).turns
        return CommChat.changed(
            CommChat.settled(echoes[session] ?? [], turns: turns,
                             now: Date().timeIntervalSince1970),
            turns: turns)
    }

    /// Each message and outcome is counted once.
    private var countedChanged: Set<String> = []

    func countChanged(_ outcome: String, id: String, typed: String) {
        guard countedChanged.insert("\(id) \(outcome)").inserted else { return }
        PanelAnalytics.track("comm_message_changed", [
            "surface": "mac", "outcome": outcome,
            "chars_bucket": CommRules.charsBucket(CommRules.length(of: typed))])
    }

    /// *It is fine*: the mark goes and nothing is sent.
    func keepChanged(_ id: String, session: String) {
        echoes[session]?.removeAll { $0.id == id }
    }

    func addEcho(_ echo: CommChat.Echo, session: String) {
        // A refusal stays until the next send, then goes.
        var list = (echoes[session] ?? []).filter { $0.refusal.isEmpty }
        list.append(echo)
        echoes[session] = list
    }

    func settleEcho(_ id: String, session: String, refusal: String) {
        guard var list = echoes[session],
              let at = list.firstIndex(where: { $0.id == id }) else { return }
        if refusal.isEmpty { list[at].taken = true } else { list[at].refusal = refusal }
        echoes[session] = list
    }

    /// Drop the echoes the journal recorded or that aged out.
    func prune(_ session: String) {
        guard let list = echoes[session] else { return }
        let kept = CommChat.settled(list, turns: log(session).turns,
                                    now: Date().timeIntervalSince1970)
        for echo in kept where echo.changedSeq != nil && echo.taken && echo.refusal.isEmpty {
            countChanged("shown", id: echo.id, typed: echo.text)
        }
        if kept != list { echoes[session] = kept }
    }
}

/// One page of `GET /api/conversation`, decoded leniently: one absent key
/// must never blank the chat.
struct CommChatPage {
    var available = false
    var key = ""
    var reset = false
    var turns: [CommChat.Turn] = []
    var nextSeq = 0
    var total = 0
    var more = false
    var reason = ""
    var work: WorkInHandPayload?
    /// Where the journal ends now. A long journal's first page stops well
    /// short of it, so `nextSeq` alone would call old turns new.
    var end: Int { max(nextSeq, total) }

    init(json: [String: Any]) {
        available = json["available"] as? Bool ?? false
        key = json["key"] as? String ?? ""
        reset = json["reset"] as? Bool ?? false
        nextSeq = (json["next_seq"] as? NSNumber)?.intValue ?? 0
        total = (json["total"] as? NSNumber)?.intValue ?? 0
        more = json["more"] as? Bool ?? false
        reason = json["reason"] as? String ?? ""
        work = WorkInHand.payload(fromJSON: json["work"])
        let raw = json["turns"] as? [[String: Any]] ?? []
        turns = raw.map { t in
            CommChat.Turn(seq: (t["seq"] as? NSNumber)?.intValue ?? 0,
                          kind: t["kind"] as? String ?? "",
                          ts: (t["ts"] as? NSNumber)?.doubleValue ?? 0,
                          text: t["text"] as? String ?? "",
                          tool: t["tool"] as? String ?? "",
                          brief: t["brief"] as? String ?? "",
                          files: (t["files"] as? [Any] ?? []).compactMap { $0 as? String },
                          shape: CommChat.shape(fromJSON: t["shape"]),
                          names: CommChat.names(fromJSON: t["names"]))
        }
    }
}

extension DaemonClient {
    /// One page of a session's journal, on loopback. The token rides
    /// `request(_:)`; a 403 is noted; anything else is nil.
    func conversationPage(session: String, since: Int, key: String) async -> CommChatPage? {
        await conversationPage(session: session, since: since, key: key, work: "")
    }

    /// `work` is the work card's revision this chat holds, or "0"; "" asks
    /// for none (the talk bubble reads the words instead).
    func conversationPage(session: String, since: Int, key: String,
                          work: String) async -> CommChatPage? {
        guard let s = session.addingPercentEncoding(withAllowedCharacters: .alphanumerics),
              let k = key.addingPercentEncoding(withAllowedCharacters: .alphanumerics)
        else { return nil }
        var path = "/api/conversation?session=\(s)&since=\(max(0, since))"
        if !k.isEmpty { path += "&key=\(k)" }
        if !work.isEmpty { path += "&work=\(work)" }
        var req = request(path)
        req.timeoutInterval = 8
        guard let (data, response) = try? await URLSession.shared.data(for: req) else {
            return nil
        }
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        noteAuthRefused(code)
        if code == 404 {
            var page = CommChatPage(json: [:])
            page.reason = "Dark Army is not watching that session yet."
            return page
        }
        guard code == 200,
              let json = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        else { return nil }
        return CommChatPage(json: json)
    }
}

// MARK: the look

/// The cyber cursor's green (`CyberLook.cursorHex`), for the caret, the
/// decrypt tail and the thinking pulse.
enum CommChatLook {
    static let cyber = Color(red: 0x50 / 255, green: 0xe0 / 255, blue: 0x80 / 255)
        .inLight(Look.accent)
    /// "Your turn": the one blue, apart from the working green by hue and
    /// by lightness (`CommChat.Phase`).
    static let turn = Color(red: 0x7c / 255, green: 0xb4 / 255, blue: 0xff / 255)
        .inLight(Look.text)
    static let personFill = Theme.accent.opacity(0.14)
    static let personStroke = Theme.accent.opacity(0.38)
    static let agentFill = Theme.raised
    static let radius: CGFloat = 14
    /// The left gutter every chat row keeps, wide enough for "23:59".
    static let clockGutter: CGFloat = 40
}

/// A row's time in the left gutter, "14:07", faint: grey for the person's
/// own words, a dim green for the agent's, so the two read apart at a
/// glance. Empty (but still as wide) when there is no time to show.
struct CommChatClock: View {
    var ts: Double
    var mine: Bool

    private static let format: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f
    }()
    private static let full: DateFormatter = {
        let f = DateFormatter()
        f.dateStyle = .medium
        f.timeStyle = .short
        return f
    }()

    var body: some View {
        Group {
            if ts > 0 {
                let date = Date(timeIntervalSince1970: ts)
                Text(Self.format.string(from: date))
                    .font(Theme.mono(10))
                    .foregroundStyle(mine ? Theme.faint.opacity(0.7) : CommChatLook.cyber.opacity(0.45))
                    .accessibilityLabel(Self.full.string(from: date))
            } else {
                Text(" ").font(Theme.mono(10)).accessibilityHidden(true)
            }
        }
        .frame(width: CommChatLook.clockGutter, alignment: .leading)
    }
}

/// A green block caret that breathes; still under Reduce Motion.
struct CommCaret: View {
    var size: CGFloat = 13
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        LayerLoop(kind: .breath(corner: 1.5, low: 0.45, seconds: 1.1, halo: true),
                  tint: CommChatLook.cyber, moving: !reduceMotion)
            .frame(width: size * 0.55, height: size * 1.05)
            .accessibilityHidden(true)
    }
}

/// Lead Agents' mark beside its bubbles: the tab's own portrait
/// (`Cast.leadFace(nickname:)`), the monogram only where the art is missing.
struct CommBadge: View {
    var nickname: String = ""
    var body: some View {
        ZStack {
            Circle().fill(Theme.accent.opacity(0.16))
            if let face = Cast.portrait(Cast.leadFace(nickname: nickname)) {
                Image(nsImage: face)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fill)
                    .clipShape(Circle())
            } else {
                Text("LA")
                    .font(Theme.mono(9, weight: .bold))
                    .foregroundStyle(Theme.accent)
            }
            Circle().stroke(Theme.accent.opacity(0.55), lineWidth: 1)
        }
        .frame(width: 26, height: 26)
        .accessibilityHidden(true)
    }
}

/// A reply arriving whole (13 Dec 2026): a `CommChat.fadeIn` fade of the
/// finished text, never a typed reveal, and — on the newest reply — a green
/// left edge that holds `CommChat.edgeHold` seconds and fades. `arrived` nil
/// is history: simply there. Both are pure functions of the arrival time, so
/// a redraw or a remount never restarts them; reduced motion cuts, never
/// fades.
struct CommArrival: ViewModifier {
    let arrived: Date?
    let edged: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var shown = false
    @State private var edge: Double?

    private var elapsed: Double { arrived.map { Date().timeIntervalSince($0) } ?? .infinity }

    func body(content: Content) -> some View {
        content
            .opacity(arrived == nil || shown || elapsed >= CommChat.fadeIn ? 1 : 0)
            .overlay(alignment: .leading) {
                if edged {
                    Rectangle()
                        .fill(CommChatLook.cyber)
                        .frame(width: CommChat.edgeWidth)
                        .opacity(edge ?? CommChat.edgeOpacity(elapsed: elapsed))
                        .offset(x: -5)
                        .accessibilityHidden(true)
                }
            }
            .onAppear {
                guard arrived != nil, !shown else { return }
                Motion.animate(.easeOut(duration: CommChat.fadeIn), reduced: reduceMotion) { shown = true }
            }
            .task(id: edged) {
                guard edged, arrived != nil else { return }
                let wait = CommChat.edgeHold - elapsed
                if wait > 0 { try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000)) }
                guard !Task.isCancelled else { return }
                edge = 1
                Motion.animate(.linear(duration: CommChat.edgeFade), reduced: reduceMotion) { edge = 0 }
            }
    }
}

/// The strip between the tab strip and the conversation while the Mac does
/// not answer (13 Dec 2026): 26 pt, amber at 8% with a 1 pt amber bottom
/// border at 50%, "Dark Army is not answering · last update 14:07" and an
/// outlined Retry. The next good read turns it mint for a second reading
/// "back", then it collapses.
struct CommLinkStrip: View {
    let down: Bool
    let lastGood: Double
    let retry: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var phase: CommLinkPhase = .hidden

    var body: some View {
        Group {
            if phase != .hidden {
                let color = phase == .back ? CommChatLook.cyber : Theme.amber
                HStack(spacing: 8) {
                    Text(phase == .back ? "● \(CommChat.linkBackWord)"
                                        : "● \(CommChat.linkLostLine(lastGood: lastGood))")
                        .font(Theme.mono(10))
                        .foregroundStyle(color)
                        .lineLimit(1)
                    Spacer(minLength: 8)
                    if phase == .lost {
                        Button(action: retry) {
                            Text(CommChat.linkRetryWord)
                                .font(Theme.mono(10))
                                .foregroundStyle(color)
                                .padding(.horizontal, 10)
                                .padding(.vertical, 2)
                                .overlay(RoundedRectangle(cornerRadius: 6)
                                    .stroke(color.opacity(0.6), lineWidth: 1))
                        }
                        .buttonStyle(.plain)
                        .clickable()
                        .accessibilityLabel("Retry reading the conversation")
                    }
                }
                .padding(.horizontal, 14)
                .frame(height: 26)
                .frame(maxWidth: .infinity)
                .background(color.opacity(0.08))
                .overlay(alignment: .bottom) {
                    Rectangle().fill(color.opacity(0.5)).frame(height: 1)
                }
                .accessibilityElement(children: .contain)
            }
        }
        .task(id: down) {
            if down {
                phase = .lost
            } else if phase == .lost {
                phase = .back
                try? await Task.sleep(nanoseconds: UInt64(CommChat.linkBackHold * 1_000_000_000))
                guard !Task.isCancelled else { return }
                Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) { phase = .hidden }
            }
        }
    }
}

enum CommLinkPhase: Equatable { case hidden, lost, back }

// MARK: the pane

/// What the chat's answer bars are built from (`StdoutPane`, message hidden):
/// the plain facts both callers hand the chat, never a built view, so the
/// chat can tell an unchanged ask from a changed one and skip its redraw
/// (`plans/2026-12-06-chat-answer-bars-plain-inputs.md`). Copied from the
/// caller's own values; nothing here is re-derived.
struct CommAnswers: Equatable {
    let agent: Agent
    let category: Category
    let card: Notification?
    let prompt: PermissionPrompt?
    let actions: RowActions
    var uncheckedFlagged = false
    /// Which check `onOpenCheck` opens, so a changed card is a changed key.
    var checkKey = ""
    var onReplyFocus: (Bool) -> Void = { _ in }
    var onOpenCheck: (() -> Void)? = nil

    /// The row without the clocks and meters every fleet frame re-sends for
    /// every row. No bar draws them (`test_answer_bars_read_no_ticking_agent_field`);
    /// a bar that starts reading one takes it out of here first.
    static func steady(_ agent: Agent) -> Agent {
        var row = agent
        row.idleSeconds = 0
        row.stats = Stats()
        row.metrics = Metrics()
        row.trend = Trend()
        return row
    }

    /// The closures are left out: `onReplyFocus` is the panel's one
    /// `setStripEditing`, and `onOpenCheck` opens the card `checkKey` names.
    static func == (l: CommAnswers, r: CommAnswers) -> Bool {
        steady(l.agent) == steady(r.agent)
            && l.category == r.category
            && l.card?.sessionId == r.card?.sessionId
            && l.card?.message == r.card?.message
            && l.card?.hook == r.card?.hook
            && l.card?.errorKind == r.card?.errorKind
            && l.prompt == r.prompt
            && ObjectIdentifier(l.actions) == ObjectIdentifier(r.actions)
            && l.uncheckedFlagged == r.uncheckedFlagged
            && l.checkKey == r.checkKey
    }
}

struct MissionChatPane: View {
    let session: String
    /// Calls only — the journal, the text route, the keys. The pane observes
    /// `facts` (`CommRowFeed`), never the client: every published change on
    /// the client, any agent's frame included, re-ran this whole pane.
    let client: DaemonClient
    /// What `CommRules.status` says for this tab.
    let status: String
    /// The key monitor stands aside while the composer holds the caret.
    var onInputFocus: (Bool) -> Void = { _ in }
    /// Flip this tab to the raw terminal.
    var onShowTerminal: () -> Void = {}
    /// Who speaks: Lead Agents, or an agent's name and provider.
    var name: String = CommChat.title
    /// Whether the composer may send; nil reads Lead Agents' status.
    var canSend: Bool? = nil
    /// Lead Agents' suggested questions, in a row above the composer.
    var chips: Bool = true
    /// The Chief Agent's own chat: typing "/" in his box lists his phrases,
    /// **Status & next** first (`CommRules.chiefChips`).
    var chief: Bool = false
    /// What the answer bars the agent's detail already draws (permission,
    /// questions, reply, wrap-up) are built from: drawn above the composer in
    /// place of the plain ask card, so a dialog is answered from the chat
    /// itself. Plain values, so an unchanged ask compares equal (`==` below).
    var answers: CommAnswers? = nil
    /// Set for a conversation the person only reads (the Delivery Lead's):
    /// in place of the message box, one line and this press.
    var onAskChief: (() -> Void)? = nil

    /// The few facts about this session the pane draws (`CommRowFacts`),
    /// published only when one of them moved.
    @ObservedObject private var facts: CommRowBox
    @ObservedObject private var feed = CommChatFeed.shared
    @State private var openHelpers: Set<String> = []
    /// Folded lines of Dark Army's own the person opened (21 Dec 2026). View
    /// state only: never persisted, never sent.
    @State private var unfolded: Set<Int> = []
    /// Where the reader is and how many arrived below them: held, not
    /// observed — a scroll that leaves or reaches the bottom redraws the
    /// pill (`CommNewPill`), never the conversation.
    @State private var reader = CommReader()
    /// Holds what a scrolled-up reader sees where it is (`CommPlaceKeeper`).
    @State private var keeper = CommPlaceKeeper()
    /// How many of the newest bubbles are drawn (`CommChat.shownAtFirst`);
    /// *Show earlier* adds `CommChat.shownPerPress`.
    @State private var shown = CommChat.shownAtFirst
    /// When a message last went out or this tab took focus: a reference, so
    /// stamping it redraws nothing.
    @State private var pace = CommPace()
    /// Which run the pointer is over, for its copy row (`CommCopyRow`): held,
    /// never observed here, so hovering redraws the rows alone.
    @State private var hover = CommHover()
    /// The range of whole messages the person selected (21 Dec 2026). Held,
    /// never observed here: only the highlight behind each row watches it.
    @State private var selection = CommTranscriptSelection()
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let foot = "commchat.foot"

    /// Point the range at this pane's conversation and speaker name.
    private func bindSelection() {
        selection.source = { [session, name] in
            (CommChatFeed.shared.bubbles(session), name)
        }
        selection.titles = { [client] in
            Dictionary(client.snapshot.board.cards.map { ($0.id, $0.title) },
                       uniquingKeysWith: { first, _ in first })
        }
    }
    /// The pane's height, for the dock's cap (view-local, moves by > 1 pt).
    @State private var paneHeight: Double = 0
    /// The ask ids already counted in `comm_ask_dock_shown`.
    @State private var dockSeen = CommDockSeen()
    private var dockCap: Double { max(120, paneHeight * CommChat.askDockMaxFraction) }
    private var askKey: String { questions.first?.id ?? permissions.first?.requestId ?? "" }

    private func trackDock(_ key: String, bubbles: [CommChat.Bubble] = []) {
        guard !key.isEmpty, dockSeen.ids.insert(key).inserted else { return }
        PanelAnalytics.track("comm_ask_dock_shown", [
            "surface": "mac",
            "kind": permissions.isEmpty ? "question" : "permission",
            "chief": chief,
            "lead": CommAskStub.lead(bubbles, open: questions.map(\.text)),
        ])
    }

    init(session: String, client: DaemonClient, status: String,
         onInputFocus: @escaping (Bool) -> Void = { _ in },
         onShowTerminal: @escaping () -> Void = {},
         name: String = CommChat.title, canSend: Bool? = nil, chips: Bool = true,
         chief: Bool = false,
         onAskChief: (() -> Void)? = nil,
         answers: CommAnswers? = nil) {
        self.onAskChief = onAskChief
        self.session = session
        self.client = client
        self.status = status
        self.onInputFocus = onInputFocus
        self.onShowTerminal = onShowTerminal
        self.name = name
        self.canSend = canSend
        self.chips = chips
        self.chief = chief
        self.answers = answers
        _facts = ObservedObject(wrappedValue: CommRowFeed.shared.box(session))
    }

    /// The session's row as `CommRowFeed` copied it: the fields the pane
    /// draws, verbatim, and the bucket.
    private var row: (Agent, String)? { facts.facts.agent.map { ($0, facts.facts.bucket) } }
    private var visible: Bool { facts.facts.visible }
    private var running: Bool { row?.1 == "running" }
    private var log: CommChatLog { feed.log(session) }
    /// Built once per journal change (`CommChatFeed.bubbles`), never per
    /// body: the pane redraws on every snapshot the daemon pushes.
    private var bubbles: [CommChat.Bubble] { feed.bubbles(session) }
    private var echoes: [CommChat.Echo] { feed.pending(session) }
    private var canAsk: Bool { canSend ?? CommRules.canAsk(status: status) }
    /// The speaker's live subagents, each drawn as its own working line.
    private var helpers: [CommChat.Helper] {
        (row?.0.subagentRows ?? []).map {
            CommChat.Helper(id: $0.agentId, kind: $0.subagentType,
                            work: CommChat.named($0.description, names: feed.names(session),
                                                 titles: titles(for: feed.names(session)),
                                                 full: true),
                            model: $0.model, activity: $0.activity, depth: $0.depth,
                            card: $0.cardTitle)
        }
    }

    private var permissions: [PermissionPrompt] {
        facts.facts.permissions
    }
    private var questions: [AgentQuestion] { row?.0.questionList ?? [] }
    /// Where the chat stands (`CommChat.phase`): the bar on top, the
    /// composer's words and the working line all read it.
    private var phase: CommChat.Phase {
        CommChat.phase(status: status, running: running,
                       waiting: !permissions.isEmpty || !questions.isEmpty)
    }

    /// The draft lives in `CommComposerMac`, not here: a keystroke redraws
    /// the composer alone, never the conversation above it. The bubbles and
    /// echoes are built once per body and handed down, never recomputed per
    /// row.
    #if DEBUG
    /// Tests: how many times the pane's body ran (`CommChatRedrawTests`).
    /// Debug builds only; a release panel counts nothing.
    @MainActor static var bodyEvaluations = 0
    #endif

    var body: some View {
        #if DEBUG
        let _ = Self.bodyEvaluations += 1
        #endif
        let bubbles = self.bubbles
        let echoes = self.echoes
        VStack(spacing: 0) {
            // His chat: no pill while he asks — the dock below is that
            // signal (`ChiefColumnRules.showsPhaseBar`).
            if !chief || ChiefColumnRules.showsPhaseBar(phase) {
                CommPhaseBar(phase: phase, detail: phaseDetail(bubbles), ticking: visible)
            }
            CommLinkStrip(down: log.linkDown, lastGood: log.lastGood) {
                let sid = session
                Task { @MainActor in await feed.pull(sid, client: client) }
            }
            messages(bubbles, echoes)
                // Over the chat's lower edge, taking no height, and above the
                // dock, never on it.
                .overlay(alignment: .bottom) { CommNewPill(reader: reader) }
                .background {
                    // The empty chat: a quiet matrix rain behind the welcome.
                    if log.loaded, bubbles.isEmpty, echoes.isEmpty {
                        CommMatrixRainMac(paused: !visible)
                    }
                }
                // No veil (13 Dec 2026): a conversation already held shows at
                // once at its newest message; a cold read is one quiet row.
            if let answers, permissions.isEmpty, questions.isEmpty {
                answerBars(answers)
            }
            // One fixed dock, always in the layout: it holds its height from
            // one question to the next, so the messages above never jump
            // (`CommChat.askDockShows`, 21 Dec 2026).
            CommAskDock(hasAsk: !permissions.isEmpty || !questions.isEmpty,
                        cap: dockCap,
                        key: questions.first?.id ?? permissions.first?.requestId ?? "",
                        onHeight: { if reader.atBottom { reader.snapToFoot?() } }) {
                askDockContent
            }
            if let onAskChief {
                DeliveryFoot(ask: onAskChief)
            } else {
                composer(bubbles, echoes)
            }
        }
        .background(Theme.bg)
        .background(GeometryReader { geo in
            Color.clear.onAppear { paneHeight = geo.size.height }
                .onChange(of: geo.size.height) { _, h in
                    if abs(h - paneHeight) > 1 { paneHeight = h }
                }
        })
        .onChange(of: askKey, initial: true) { _, key in trackDock(key, bubbles: bubbles) }
        .task(id: "\(session)|\(running)|\(echoes.filter { $0.refusal.isEmpty }.count)") {
            await follow()
        }
        .onChange(of: visible) { _, now in if now { pace.touch() } }
        .onDisappear { onInputFocus(false) }
    }

    private func composer(_ bubbles: [CommChat.Bubble], _ echoes: [CommChat.Echo]) -> some View {
            CommComposerMac(session: session, name: name, canAsk: canAsk,
                            folder: row?.0.cwd ?? "",
                            busy: running,
                            chips: chips,
                            chief: chief,
                            hasMessages: !bubbles.isEmpty || !echoes.isEmpty,
                            placeholder: log.linkDown ? CommChat.sendWaitsPlaceholder
                                : canAsk ? (ChiefTalkPick.ownWordsQuestion(questions) != nil
                                            ? CommChat.ownWordsPlaceholder : phasePlaceholder) : unavailable,
                            dictation: facts.facts.dictation,
                            onInputFocus: onInputFocus,
                            press: press, send: { send($0) }, complete: complete,
                            chiefRelease: chief ? chiefRelease : nil)
                .equatable()
    }

    /// A line spoken into the Chief Agent's mic: send, pick his open option
    /// (the same press the answer bars make) or keep the words.
    private func chiefRelease(_ words: String) -> ChiefTalkDecision {
        let decision = ChiefTalkDecision.after(words: words, canAsk: canAsk, questions: questions)
        if case .pick(let index) = decision, let open = ChiefTalkPick.openQuestion(questions) {
            let sid = session
            AskPresses.shared.drop(session: sid)
            Task { @MainActor in
                _ = await client.answerQuestion(sid, questionId: open.id, index: index)
            }
        }
        return decision
    }

    private func follow() async {
        pace.touch()
        while !Task.isCancelled {
            await feed.pull(session, client: client)
            feed.prune(session)
            let waiting = echoes.filter { $0.refusal.isEmpty }.count
            let pause = CommChat.followPause(running: running, waiting: waiting,
                                             sinceActive: pace.sinceActive)
            try? await Task.sleep(nanoseconds: UInt64(pause * 1_000_000_000))
        }
    }

    // MARK: messages

    private func messages(_ bubbles: [CommChat.Bubble], _ echoes: [CommChat.Echo]) -> some View {
        ScrollViewReader { proxy in
            ScrollView {
                CommChatStack {
                    if log.loaded, bubbles.isEmpty, echoes.isEmpty {
                        empty
                    } else if !log.loaded, !log.linkDown {
                        HStack(spacing: 8) {
                            CommCaret(size: 11)
                            Text("loading the conversation…")
                                .font(Theme.mono(11))
                                .foregroundStyle(Theme.dim)
                        }
                        .padding(.top, 20)
                        .frame(maxWidth: .infinity)
                    }
                    // Only the newest bubbles are drawn, and none until the
                    // first read has landed: the chat opens on its newest
                    // message instead of scrolling down through each page.
                    let start = CommChat.firstShown(bubbles: bubbles, shown: shown,
                                                    heldFrom: reader.heldFrom)
                    let _ = reader.drew(from: bubbles.indices.contains(start) ? bubbles[start].id : nil)
                    let edgedId = CommChat.edged(bubbles, baseline: log.baseline)
                    if log.loaded, start > 0 {
                        earlierButton(hidden: start) { showEarlier(bubbles, proxy) }
                    } else if log.loaded, let first = log.turns.first, first.seq > 0 {
                        Text("— earlier messages are in the terminal —")
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.faint)
                            .frame(maxWidth: .infinity)
                    }
                    if log.loaded {
                        let now = Date().timeIntervalSince1970
                        // Banners after the person's last message are this
                        // turn's: only they light up for a running helper.
                        let lastAsk = bubbles.lastIndex(where: { $0.role == .person }) ?? -1
                        // The newest exchange's receipt waits for the turn to end.
                        let lastAskId = lastAsk >= 0 ? bubbles[lastAsk].id : -1
                        let receipts = feed.receipts(session)
                        let changes = Dictionary(feed.changed(session).map { ($0.seq, $0) },
                                                 uniquingKeysWith: { _, newer in newer })
                        // A helper still at work keeps the exchange open.
                        let open = CommChat.exchangeOpen(running: running, helpers: helpers.count)
                        ForEach(Array(bubbles[start...].enumerated()), id: \.element.id) { offset, bubble in
                            if CommChat.startsDay(bubbles, at: start + offset) {
                                CommDayDivider(label: CommChat.dayLabel(bubble.ts, now: now))
                            }
                            // The time sits in a left gutter, on the first
                            // line of the row: the person's words and the
                            // agent's replies carry one, a folded run of
                            // steps and a note keep the gutter empty.
                            HStack(alignment: .firstTextBaseline, spacing: 6) {
                                CommChatClock(ts: bubble.role == .person || bubble.role == .agent
                                                  ? bubble.ts : 0,
                                              mine: bubble.role == .person)
                                bubbleView(bubble, opens: CommChat.opensRun(bubbles, at: start + offset,
                                                                            firstShown: start),
                                           edgedId: edgedId,
                                           runEnd: bubble.role == .agent
                                               ? runEnd(bubbles, at: start + offset) : nil,
                                           current: start + offset > lastAsk)
                            }
                            .background(bubble.role == .person || bubble.role == .agent
                                ? AnyView(CommRangeMark(id: bubble.id, selection: selection))
                                : AnyView(EmptyView()))
                            .background(CommPlaceMark(keeper: keeper))
                            .id(bubble.id)
                            if bubble.role == .person,
                               let change = changes[bubble.id],
                               CommChat.normalised(bubble.text) == CommChat.normalised(change.arrived) {
                                CommChangedRow(
                                    change: change, canAsk: canAsk,
                                    resend: { resend(change) },
                                    keep: {
                                        feed.countChanged("kept", id: change.id, typed: change.typed)
                                        feed.keepChanged(change.id, session: session)
                                    })
                            }
                            if bubble.role == .agent, let receipt = receipts[bubble.id],
                               !(open && bubble.id > lastAskId) {
                                CommReceiptRow(text: receipt)
                                    .padding(.leading, CommChatLook.clockGutter + 6)
                            }
                        }
                    }
                    ForEach(echoes) { echo in
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            CommChatClock(ts: echo.sentAt, mine: true)
                            echoView(echo)
                        }
                    }
                    Group {
                        if running {
                            CommWorkingRow(name: name, step: feed.liveStep(session),
                                           ticking: visible)
                        }
                        // Under the working line while the turn runs, alone when
                        // idle. Nothing past the daemon's limit.
                        if let since = row?.0.compactingSince,
                           CompactingRule.elapsed(since: since, now: Date().timeIntervalSince1970) != nil {
                            CompactingRow(name: name, since: since, ticking: visible)
                        }
                        ForEach(helpers) { helper in
                            CommHelperRow(helper: helper, open: Binding(
                                get: { openHelpers.contains(helper.id) },
                                set: { if $0 { openHelpers.insert(helper.id) } else { openHelpers.remove(helper.id) } }),
                                ticking: visible)
                        }
                    }
                    .padding(.leading, CommChatLook.clockGutter + 6)
                    Color.clear.frame(height: 1).id(Self.foot)
                        .onAppear { reader.reached() }
                        .onDisappear {
                            // On macOS 15 the scroll geometry says where the
                            // reader is (`CommFollowsBottom`); a growing last
                            // answer pushing the foot out is not scrolling away.
                            if #unavailable(macOS 15) { reader.left() }
                        }
                }
                .padding(.horizontal, 18)
                .padding(.vertical, 14)
                .frame(maxWidth: 860)
                .frame(maxWidth: .infinity)
                .background(CommPlaceProbe(keeper: keeper))
            }
            .defaultScrollAnchor(.bottom)
            // Scrolling up to the top loads the earlier messages (macOS 15
            // and later); *Show earlier* stays the way before that.
            .modifier(CommLoadsAtTop(hidden: log.loaded
                                         && CommChat.firstShown(bubbles: bubbles, shown: shown,
                                                                heldFrom: reader.heldFrom) > 0) {
                showEarlier(bubbles, proxy)
            })
            // Content growing under a reader at the bottom — an answer
            // revealing itself a dozen times a second — is followed at once:
            // an eased scroll restarted every 83 ms never finished and fought
            // the reveal. A new message still glides (`bubbles.last` below).
            .modifier(CommFollowsBottom(atBottom: reader.atBottomBinding,
                                        unseen: reader.unseenBinding, keeper: keeper) {
                withTransaction(Transaction(animation: nil)) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
            })
            .onAppear {
                bindSelection()
                keeper.reading = { [reader] in !reader.atBottom }
                proxy.scrollTo(Self.foot, anchor: .bottom)
                reader.snapToFoot = {
                    withTransaction(Transaction(animation: nil)) {
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    }
                }
                // The pill's press: to the newest message, gliding.
                reader.jump = {
                    keeper.release()
                    reader.reached()
                    Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    }
                }
            }
            // The first read landing jumps straight to the newest message,
            // never an animated scroll down the history.
            .onChange(of: log.loaded) { _, loaded in
                if loaded { proxy.scrollTo(Self.foot, anchor: .bottom) }
            }
            .onChange(of: session) { _, _ in
                // The pane outlives a session change: a held range belongs to
                // the old conversation and must not light or copy the new one.
                selection.reset()
                bindSelection()
                shown = CommChat.shownAtFirst
                keeper.release()
                reader.reached()
                proxy.scrollTo(Self.foot, anchor: .bottom)
            }
            .onChange(of: bubbles.last?.lastSeq) { old, new in
                guard new != old, log.loaded else { return }
                if old == nil {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                } else if reader.atBottom {
                    Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    }
                } else {
                    reader.unseen += CommChat.arrivals(bubbles, after: old ?? 0)
                }
            }
            .onChange(of: echoes.count) { old, new in
                guard new > old else { return }
                // Their own message: go to it, wherever they were.
                keeper.release()
                reader.reached()
                Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
            }
            .onChange(of: running) { _, _ in
                if reader.atBottom { proxy.scrollTo(Self.foot, anchor: .bottom) }
            }
        }
    }

    private var empty: some View {
        VStack(spacing: 12) {
            if isMission {
                CommBadge(nickname: facts.facts.agent?.nickname ?? "").scaleEffect(1.6).padding(.bottom, 6)
            } else {
                Text("✻")
                    .font(Theme.mono(30, weight: .bold))
                    .foregroundStyle(CommChatLook.cyber)
                    .accessibilityHidden(true)
            }
            Text(isMission ? CommChat.emptyTitle : name)
                .font(Theme.prose(16, weight: .semibold))
                .foregroundStyle(Theme.text)
            Text(!log.reason.isEmpty ? log.reason
                 : isMission ? CommChat.emptyHint : "Nothing said here yet.")
                .font(Theme.prose(12))
                .foregroundStyle(Theme.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: 460)
        .padding(.top, 40)
        .frame(maxWidth: .infinity)
    }

    /// The Claude app's shape: the person's words in a soft bubble on the
    /// right; the agent's as plain text across the column under its name,
    /// drawn once per run of its turns (`CommChat.opensRun`).
    @ViewBuilder
    private func bubbleView(_ bubble: CommChat.Bubble, opens: Bool, edgedId: Int?,
                            runEnd: (id: Int, markdown: String?)? = nil,
                            current: Bool = false) -> some View {
        switch bubble.role {
        case .person where bubble.shape != nil:
            cardView(bubble, shape: bubble.shape!)
        case .person where bubble.fold != nil:
            foldRow(bubble, fold: bubble.fold!)
        case .person:
            personView(bubble)
        case .agent:
            if let stub = CommAskStub.line(bubble.text,
                                           open: (permissions.isEmpty ? questions : []).map(\.text))
                .map({ CommChat.named($0, names: bubble.names, titles: titles(for: bubble.names)) }) {
                // The open question's words are in the dock; the transcript
                // keeps one line (21 Dec 2026: it was drawn in full twice).
                VStack(alignment: .leading, spacing: 4) {
                    if opens { speaker }
                    Label(stub, systemImage: "arrow.down")
                        .font(Theme.prose(12))
                        .foregroundStyle(Theme.dim)
                        .labelStyle(.titleAndIcon)
                        .lineLimit(1)
                        .truncationMode(.tail)
                }
                .padding(.top, opens ? 8 : 0)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(name): \(stub)")
            } else {
            VStack(alignment: .leading, spacing: 4) {
                VStack(alignment: .leading, spacing: 6) {
                    if opens { speaker }
                    if let shape = bubble.shape {
                        // The card keeps the reply's own wrapper; a report's
                        // words are drawn below it as any reply's are.
                        cardView(bubble, shape: shape, prose: shape.kind == .report
                            ? AnyView(agentProse(bubble, edgedId: edgedId, current: current))
                            : nil)
                    } else {
                        agentProse(bubble, edgedId: edgedId, current: current)
                    }
                }
                .modifier(CommSpoken(label: "\(name): \(CommChat.named(bubble.text, names: bubble.names, titles: titles(for: bubble.names), full: true))",
                                     combine: bubble.shape == nil))
                if !bubble.files.isEmpty {
                    CommSentFiles(files: bubble.files)
                }
                // Outside `measuredOnce` and the combined element: the copy
                // is found after the words were measured.
                PageCopyRow(text: bubble.text, root: row?.0.cwd ?? "",
                            place: .chat, client: client)
                if let run = runEnd, let markdown = run.markdown {
                    CommCopyRow(endId: run.id, ts: bubble.ts, markdown: markdown, hover: hover)
                }
            }
            .padding(.top, opens ? 8 : 0)
            .onHover { inside in
                if let run = runEnd { hover.set(run.id, row: bubble.id, inside: inside) }
            }
            }
        case .steps:
            // Left out of the chat (`CommChat.chatBubbles`).
            EmptyView()
        case .note:
            Text(bubble.text)
                .font(Theme.mono(10))
                .foregroundStyle(Theme.faint)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
        }
    }

    /// The speaker above a run: a small green mark and the name.
    private var speaker: some View {
        HStack(spacing: 6) {
            Text("✻")
                .font(Theme.mono(13, weight: .bold))
                .foregroundStyle(CommChatLook.cyber)
                .accessibilityHidden(true)
            Text(name)
                .font(Theme.prose(12, weight: .semibold))
                .foregroundStyle(Theme.dim)
        }
    }

    private var personShape: RoundedRectangle {
        RoundedRectangle(cornerRadius: 18, style: .continuous)
    }

    /// A reply's own words, with everything a reply carries.
    private func agentProse(_ bubble: CommChat.Bubble, edgedId: Int?,
                            current: Bool) -> some View {
        ChatProseView(source: bubble.text, base: 13, messageId: bubble.id,
                      selection: selection, onCopyCode: {
            PanelAnalytics.track("comm_copy_pressed", ["surface": "mac", "what": "code"])
        }, onOpenBanner: { live in
            PanelAnalytics.track("comm_banner_opened",
                                 ["surface": "mac", "state": "\(live)"])
        }, names: bubble.names, titles: titles(for: bubble.names),
           onOpenCard: { openName($0, kind: "message") }).equatable()
            .environment(\.agentBannerHelpers,
                         current ? helpers.map(\.kind) : [])
            .measuredOnce(ChatProse.measureKey(bubble.text, bubble.names,
                                               titles(for: bubble.names)))
            .modifier(CommArrival(
                arrived: CommChat.animates(bubble, baseline: log.baseline)
                    ? log.arrived[bubble.id] : nil,
                edged: bubble.id == edgedId))
        .foregroundStyle(Theme.text)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// A turn the page read as one of the card kinds (`ChatCardView.swift`).
    private func cardView(_ bubble: CommChat.Bubble, shape: CommChat.Shape,
                          prose: AnyView? = nil) -> some View {
        ChatCardView(
            bubble: bubble, shape: shape,
            env: ChatCardEnv(
                session: session,
                speaker: row.flatMap { $0.0.nickname.isEmpty ? nil : $0.0.nickname } ?? name,
                entries: ChatCardEnv.entries(for: shape,
                                             all: ChatCardEnv.entries(facts.facts.asks),
                                             after: bubble.id, in: bubbles),
                selection: selection,
                openCard: { [client] id in Self.showCard(id, client: client) },
                live: { [client] in client.snapshot.mission.chiefAsks.map(\.id) },
                answer: { [client] id, option in
                    let result = await client.chiefQueueAnswer(id: id, option: option)
                    return result.ok ? "" : result.detail
                },
                names: bubble.names,
                titles: titles(for: bubble.names),
                columns: Dictionary(client.snapshot.board.cards.map { ($0.id, $0.column) },
                                    uniquingKeysWith: { first, _ in first }),
                work: log.work,
                newestWork: CommChat.newestWork(in: bubbles),
                linkDown: log.linkDown,
                visible: visible,
                openSession: { id in
                    NotificationCenter.default.post(name: .panelShowSession, object: id)
                },
                openBoard: {
                    NotificationCenter.default.post(name: .panelOpenBoard, object: nil)
                },
                held: ChatCardEnv.entries(for: shape,
                                          all: ChatCardEnv.heldEntries(facts.facts.held),
                                          after: bubble.id, in: bubbles)),
            open: unfolded.contains(bubble.id),
            toggleOpen: {
                if unfolded.contains(bubble.id) {
                    unfolded.remove(bubble.id)
                } else {
                    unfolded.insert(bubble.id)
                    if let fold = bubble.fold {
                        PanelAnalytics.track("comm_fold_expanded",
                                             ["surface": "mac", "kind": fold.kind.rawValue])
                    }
                }
            },
            prose: prose)
    }

    /// The panel's own title for each card the names point at.
    private func titles(for names: [CommChat.NameRef]) -> [String: String] {
        guard !names.isEmpty else { return [:] }
        let ids = Set(names.map(\.id))
        var out: [String: String] = [:]
        for card in client.snapshot.board.cards where ids.contains(card.id) {
            out[card.id] = card.title
        }
        return out
    }

    private static func showCard(_ id: String, client: DaemonClient) {
        guard let card = client.snapshot.board.cards.first(where: { $0.id == id }) else { return }
        NotificationCenter.default.post(name: .panelShowCard, object: card)
    }

    /// A press on a card's name inside the words.
    private func openName(_ id: String, kind: String) {
        guard client.snapshot.board.cards.contains(where: { $0.id == id }) else { return }
        PanelAnalytics.track("comm_card_action",
                             ["surface": "mac", "kind": kind, "action": "open_name"])
        Self.showCard(id, client: client)
    }

    /// A line Dark Army typed itself, folded to one quiet row (21 Dec 2026).
    /// Pressing it shows the words verbatim beneath, pressing again folds it.
    @ViewBuilder
    private func foldRow(_ bubble: CommChat.Bubble, fold: CommChat.Fold) -> some View {
        let open = unfolded.contains(bubble.id)
        VStack(alignment: .leading, spacing: 4) {
            Button {
                if open {
                    unfolded.remove(bubble.id)
                } else {
                    unfolded.insert(bubble.id)
                    PanelAnalytics.track("comm_fold_expanded",
                                         ["surface": "mac", "kind": fold.kind.rawValue])
                }
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                    Text(CommChat.foldLine(fold))
                        .font(Theme.mono(11))
                    Spacer(minLength: 0)
                }
                .foregroundStyle(Theme.faint)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("\(CommChat.foldLabel(fold.kind)), from Dark Army, "
                                + (open ? "open" : "folded"))
            if open {
                // Verbatim, never markdown: a briefing's marks are not bullets.
                // One selectable run, like every message (`ChatProse.swift`).
                ChatProseView(source: bubble.text, base: 12, plain: true,
                              messageId: bubble.id, selection: selection,
                              names: bubble.names, titles: titles(for: bubble.names),
                              onOpenCard: { openName($0, kind: "message") })
                    .equatable()
                    .foregroundStyle(Theme.dim)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }

    /// The person's message: the pictures they sent above only the words
    /// they typed (`SentPictures`). Everything that compares or sends keeps
    /// the message as it was.
    @ViewBuilder
    private func personView(_ bubble: CommChat.Bubble) -> some View {
        let label = CommRules.chipLabel(for: bubble.text)
        let sent = label == nil ? CommSentMemo.split(bubble.text)
            : SentPictures.Split(words: bubble.text, pictures: [])
        // Pictures pasted into the message (`conversation.pasted_pictures`)
        // and the ones named in its words.
        let files = CommSentFiles.merged(bubble.files, sent.pictures)
        let spoken = CommChat.named(sent.words, names: bubble.names,
                                    titles: titles(for: bubble.names), full: true)
        VStack(alignment: .trailing, spacing: 6) {
            if !files.isEmpty {
                CommSentFiles(files: files, alignment: .trailing,
                              guarded: Set(sent.pictures), from: "person")
                    .padding(.leading, 80)
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(sent.words.isEmpty
                        ? SentPictures.spoken(pictures: files.count, words: "") : "")
            }
            if let label {
                // One of the Chief Agent's buttons: the chat shows its name,
                // the full words went to him (`CommRules.chipLabel`).
                HStack {
                    Spacer(minLength: 80)
                    Text(label)
                        .font(Theme.prose(12, weight: .medium))
                        .foregroundStyle(Theme.accent)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(personShape.fill(CommChatLook.personFill))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("You pressed \(label)")
            } else if !sent.words.isEmpty {
                HStack {
                    Spacer(minLength: 80)
                    ChatProseView(source: sent.words, base: 13, plain: true,
                                  messageId: bubble.id, selection: selection,
                                  names: bubble.names, titles: titles(for: bubble.names),
                                  onOpenCard: { openName($0, kind: "message") })
                        .equatable()
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                        .background(personShape.fill(CommChatLook.personFill))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel(files.isEmpty ? "You: \(spoken)"
                    : SentPictures.spoken(pictures: files.count, words: spoken))
            }
        }
    }

    private func echoView(_ echo: CommChat.Echo) -> some View {
        let pressed = CommRules.chipLabel(for: echo.text)
        let sent = pressed == nil ? CommSentMemo.split(echo.text)
            : SentPictures.Split(words: echo.text, pictures: [])
        let shown = pressed ?? sent.words
        return HStack {
            Spacer(minLength: 80)
            VStack(alignment: .trailing, spacing: 3) {
                if !sent.pictures.isEmpty {
                    CommSentFiles(files: sent.pictures, alignment: .trailing,
                                  guarded: Set(sent.pictures), from: "person")
                        .accessibilityElement(children: .contain)
                        .accessibilityLabel(
                            SentPictures.spoken(pictures: sent.pictures.count, words: ""))
                }
                if !shown.isEmpty {
                    Text(shown)
                        .font(pressed == nil ? Theme.prose(13) : Theme.prose(12, weight: .medium))
                        .foregroundStyle(pressed == nil
                            ? Theme.text.opacity(echo.refusal.isEmpty ? 0.7 : 0.55)
                            : Theme.accent.opacity(echo.refusal.isEmpty ? 1 : 0.7))
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, pressed == nil ? 14 : 10)
                        .padding(.vertical, pressed == nil ? 9 : 6)
                        .background(personShape.fill(CommChatLook.personFill.opacity(0.6)))
                        .overlay(personShape.stroke(echo.refusal.isEmpty ? Color.clear : Theme.attention,
                                                    style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                }
                Text(echo.refusal.isEmpty
                     ? (echo.taken ? CommChat.takenMark : CommChat.sendingMark)
                     : echo.refusal)
                    .font(Theme.mono(9))
                    .foregroundStyle(echo.refusal.isEmpty ? Theme.faint : Theme.attention)
                    .multilineTextAlignment(.trailing)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 6)
            }
        }
        // A press on a picture stays a button of its own.
        .accessibilityElement(children: sent.pictures.isEmpty ? .combine : .contain)
    }

    /// Draws `CommChat.shownPerPress` more of the history, keeping the
    /// reader's place: the bubble that was on top stays on top, the earlier
    /// ones above it. The button's press and the scroll to the top share it.
    private func showEarlier(_ bubbles: [CommChat.Bubble], _ proxy: ScrollViewProxy) {
        let start = CommChat.firstShown(bubbles: bubbles, shown: shown,
                                        heldFrom: reader.heldFrom)
        guard start > 0 else { return }
        let keep = bubbles[start].id
        shown = bubbles.count - start + CommChat.shownPerPress
        // The hold moves back with it.
        reader.showEarlier(from: bubbles[max(0, start - CommChat.shownPerPress)].id)
        // macOS 15 draws every row, so the keeper holds the place exactly;
        // the lazy column before it has to be scrolled there.
        if #unavailable(macOS 15) {
            DispatchQueue.main.async { proxy.scrollTo(keep, anchor: .top) }
        }
    }

    /// The id of the last bubble of the agent run `index` belongs to, and
    /// the run's raw markdown when `index` is that last bubble.
    private func runEnd(_ bubbles: [CommChat.Bubble], at index: Int) -> (id: Int, markdown: String?) {
        var end = index
        while end + 1 < bubbles.count, bubbles[end + 1].role == .agent { end += 1 }
        return (bubbles[end].id,
                CommChat.endsRun(bubbles, at: index)
                    ? CommChat.runMarkdown(bubbles, endingAt: index) : nil)
    }

    /// *Show earlier*: draws `CommChat.shownPerPress` more of the history.
    private func earlierButton(hidden: Int, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(CommChat.earlierLabel(hidden: hidden))
                .font(Theme.mono(10, weight: .semibold))
                .foregroundStyle(Theme.accent)
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(Capsule().stroke(Theme.accent.opacity(0.4), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .clickable()
        .frame(maxWidth: .infinity)
        .padding(.bottom, 4)
        .accessibilityHint("\(hidden) earlier messages are hidden")
    }

    // MARK: the ask

    /// The live answer bars in the chat's own column, under the same lead
    /// the plain ask card wears: what is asked in reading type, the answers
    /// at reading size, and the terminal as the route for an answer that is
    /// not on the list. Keyed on the dialog so a new question fades in
    /// rather than morphing out of the last one.
    /// The bars themselves: the detail's `StdoutPane`, message hidden, with
    /// no well of its own — the card around it is the chat's.
    private func answerBars(_ a: CommAnswers) -> some View {
        StdoutPane(agent: a.agent, category: a.category, card: a.card, prompt: a.prompt,
                   actions: a.actions, client: client, onReplyFocus: a.onReplyFocus,
                   uncheckedFlagged: a.uncheckedFlagged, onOpenCheck: a.onOpenCheck,
                   checkKey: a.checkKey,
                   messageHidden: true, chrome: false,
                   composerReplies: true,
                   answersOnly: CommAskStub.answersOnly(standing: chief || isMission))
            .equatable()
            .environment(\.answerProse, true)
    }

    /// What the dock holds: the lead, then the answer bars (or the plain
    /// ask), then the terminal route. The dock's own frame, tint and
    /// padding wrap it (`CommAskDock`).
    @ViewBuilder
    private var askDockContent: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(askLead.uppercased())
                .font(Theme.mono(10, weight: .semibold))
                .tracking(0.8)
                .foregroundStyle(Theme.attention)
            if let answers {
                if permissions.isEmpty, questions.count == 1 {
                    Text(questions[0].text)
                        .font(Theme.prose(13, weight: .medium))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                answerBars(answers)
                Button("Answer in the terminal") { onShowTerminal() }
                    .buttonStyle(.plain)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .clickable()
                    .accessibilityHint("Opens the terminal, to type an answer that is not on the list")
            } else {
                ForEach(permissions) { prompt in
                    Text("Wants to run \(prompt.toolName)\(prompt.detail.isEmpty ? "" : ": \(prompt.detail)")")
                        .font(Theme.prose(12))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(Array(questions.enumerated()), id: \.offset) { _, question in
                    Text(question.text)
                        .font(Theme.prose(12))
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !question.options.isEmpty {
                        Text(question.options.map { "· \($0)" }.joined(separator: "   "))
                            .font(Theme.mono(10))
                            .foregroundStyle(Theme.dim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Button("Answer in the terminal") { onShowTerminal() }
                    .buttonStyle(AlarmOutline(color: Theme.attention, size: 10))
                    .clickable()
            }
        }
    }

    // MARK: the composer

    private var isMission: Bool { name == CommChat.title }
    private var placeholder: String { isMission ? CommChat.placeholder : "Message \(name)" }
    /// The composer's empty words say what typing does now.
    private var phasePlaceholder: String {
        let hint = CommChat.phaseHint(phase, name: name)
        return hint.isEmpty ? placeholder : hint
    }

    /// The pill's second words: the step count while working, what waits
    /// while waiting, when the last answer finished on your turn.
    private func phaseDetail(_ bubbles: [CommChat.Bubble]) -> String {
        switch phase {
        case .working:
            let step = feed.liveStep(session)
            return step.count > 0 ? CommChat.stepCount(step.count) : ""
        case .needsYou:
            return !permissions.isEmpty ? "permission" : "question"
        case .yourTurn:
            guard let last = bubbles.last(where: { $0.role == .agent }), last.ts > 0 else { return "" }
            return "finished \(CommChat.clock(last.ts))"
        case .starting, .ended:
            return ""
        }
    }
    /// The ask card's lead names whoever is asking: a card run's chat is not
    /// Lead Agents, and its card said so before this.
    private var askLead: String { isMission ? CommChat.askLead : "\(name) is waiting on you" }
    private var unavailable: String {
        isMission ? "Lead Agents is \(status)" : "\(name) cannot be typed into right now"
    }

    /// What the `/` and `@` popover lists, from the daemon's own record of
    /// this session's folder (`DaemonClient.commComplete`).
    private func complete(_ kind: String, _ q: String) async -> [CommCompletionItem] {
        await client.commComplete(session: session, kind: kind, q: q)
    }

    /// A chip: Stop is the Escape key, every other chip a line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { _ = send(question, ownWords: false); return }
        guard canAsk, !session.isEmpty else { return }
        let sid = session
        PanelAnalytics.track("comm_stop_pressed", ["surface": "mac"])
        Task { @MainActor in
            _ = await client.terminalBytes(session: sid, data: Data(question.utf8))
        }
    }

    /// The typed words again, said to be the right ones. The mark stays
    /// until a turn holds them, so a refused send keeps it.
    private func resend(_ change: CommChat.Changed) {
        if send(CommChat.resendLine(change.typed, limit: CommRules.maxChars), ownWords: false) {
            feed.countChanged("resent", id: change.id, typed: change.typed)
        }
    }

    /// One line through the text route; the words show at once as a bubble
    /// marked *sending*, then *sent*, until the journal records them.
    /// Answers whether the line went out, so the composer clears its draft.
    @discardableResult
    private func send(_ text: String, ownWords: Bool = true) -> Bool {
        // A picture's `[image-N]` goes out as its path (`CommImageRefs`).
        let expanded = CommImageRefs.expand(text, scope: session)
        let line = CommRules.message(from: expanded)
        guard !line.isEmpty, canAsk, !session.isEmpty else { return false }
        // Over the cap is refused in words, never clamped (the picture
        // paths an `[image-N]` expands to count).
        if CommRules.isOverCap(expanded) {
            feed.addEcho(CommChat.Echo(id: UUID().uuidString, text: line,
                                       sentAt: Date().timeIntervalSince1970,
                                       refusal: CommRules.overCapLine(length: CommRules.length(of: expanded))),
                         session: session)
            return false
        }
        PanelAnalytics.track("comm_message_sent", [
            "surface": "mac",
            "target": isMission ? "mission" : "agent",
            "chars_bucket": CommRules.charsBucket(CommRules.length(of: expanded))])
        let echo = CommChat.Echo(id: UUID().uuidString, text: line,
                                 sentAt: Date().timeIntervalSince1970)
        feed.addEcho(echo, session: session)
        pace.touch()
        let sid = session
        // His open single pick-one question: the line answers it in the
        // person's own words instead of being typed (the daemon refuses a
        // typed line while a question is open). A pasted picture keeps the
        // typed route, which the daemon refuses in words, and so does a
        // pressed line ("/clear", a chip), which is no answer.
        let own = ownWords && expanded == text ? ChiefTalkPick.ownWordsQuestion(questions) : nil
        let words = CommRules.line(from: expanded)
        // Words that answer his open question drop an answer still held here.
        if own != nil, !words.isEmpty { AskPresses.shared.drop(session: sid) }
        Task { @MainActor in
            let result: ActionResult
            if let own, !words.isEmpty {
                result = await client.answerQuestionInOwnWords(sid, questionId: own.id, text: words)
            } else {
                result = await client.terminalInput(session: sid, text: line)
            }
            feed.settleEcho(echo.id, session: sid, refusal: result.ok ? "" : result.detail)
            // Refused: the words go back into the composer, never lost.
            if !result.ok { CommDrafts.restore(sid, line) }
            await feed.pull(sid, client: client)
        }
        return true
    }
}

// MARK: a message that arrived changed

/// Under the bubble that recorded it: the mark, the two versions with the
/// moved words lit, and the two ways on.
struct CommChangedRow: View {
    let change: CommChat.Changed
    let canAsk: Bool
    let resend: () -> Void
    let keep: () -> Void
    @State private var open = false

    var body: some View {
        VStack(alignment: .trailing, spacing: 6) {
            Button {
                open.toggle()
            } label: {
                HStack(spacing: 5) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                        .font(.system(size: 9, weight: .semibold))
                    Text(CommChat.changedMark)
                        .font(Theme.mono(10))
                }
                .foregroundStyle(Theme.attention)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .clickable()
            .accessibilityLabel("Your message \(CommChat.changedMark), "
                                + (open ? "both versions shown" : "show both versions"))
            if open {
                let marks = CommChat.wordMarks(typed: change.typed, arrived: change.arrived)
                version(CommChat.typedTitle, marks.typed)
                version(CommChat.receivedTitle, marks.arrived)
                HStack(spacing: 8) {
                    Button(CommChat.resendTitle, action: resend)
                        .buttonStyle(AlarmOutline(color: Theme.attention, size: 10))
                        .disabled(!canAsk || change.resending)
                        .clickable()
                    Button(CommChat.keepTitle, action: keep)
                        .buttonStyle(.plain)
                        .font(Theme.mono(10))
                        .foregroundStyle(Theme.dim)
                        .clickable()
                }
            }
        }
        .padding(.leading, 80)
        .frame(maxWidth: .infinity, alignment: .trailing)
    }

    private func version(_ title: String, _ words: [CommChat.WordMark]) -> some View {
        var line = AttributedString()
        for word in words {
            var part = AttributedString(word.word)
            if word.moved {
                part.foregroundColor = Theme.attention
                part.underlineStyle = .single
            }
            line.append(part)
            line.append(AttributedString(" "))
        }
        return VStack(alignment: .leading, spacing: 2) {
            Text(title.uppercased())
                .font(Theme.mono(9, weight: .semibold))
                .foregroundStyle(Theme.faint)
            Text(line)
                .font(Theme.prose(12))
                .foregroundStyle(Theme.dim)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: the question dock

/// **One copy of a question** (21 Dec 2026). The dock holds the open
/// question's words and its buttons; the transcript turn that asked it keeps
/// one line pointing down at the dock, and a standing conversation's dock
/// (the Chief Agent's, Lead Agents') carries answers only — no "Close this
/// terminal tab" footer, which a conversation that never closes cannot use.
enum CommAskStub {
    /// A question shorter than this is too generic to match a turn by.
    static let minMatch = 8
    static let maxWords = 90
    static let suffix = " \u{2014} answer below"

    /// The one-line stub for an agent turn that carries an open question,
    /// or nil when it carries none (the turn draws in full).
    static func line(_ text: String, open: [String]) -> String? {
        // Only the question's own turn: `conversation.question_text` opens
        // it with the question (`**Next** · <q>`). A status whose last line
        // merely repeats the question draws in full (21 Dec 2026).
        let firstLine = text.replacingOccurrences(of: "**", with: "")
            .split(whereSeparator: \.isNewline).first.map(String.init)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        for question in open {
            let q = question.trimmingCharacters(in: .whitespacesAndNewlines)
                .replacingOccurrences(of: "**", with: "")
            let first = (q.split(whereSeparator: \.isNewline).first.map(String.init) ?? q)
                .trimmingCharacters(in: .whitespacesAndNewlines)
            guard q.count >= minMatch, !first.isEmpty, firstLine.hasSuffix(first) else { continue }
            let cut = first.count > maxWords ? String(first.prefix(maxWords)) + "\u{2026}" : first
            return "Asked: " + cut + suffix
        }
        return nil
    }

    /// The label the daemon puts ahead of an agent's reasoning shown in place
    /// of reply text (`conversation.THINKING_LEAD`, byte for byte).
    static let thinkingLead = "*From its thinking (no reply text came with this question):*"

    /// What came with the newest question: `text` (written words above it),
    /// `thinking` (the labelled reasoning) or `none`. Counted on
    /// `comm_ask_dock_shown`, never the words.
    static func lead(_ bubbles: [CommChat.Bubble], open: [String]) -> String {
        guard let at = bubbles.lastIndex(where: {
            $0.role == .agent && line($0.text, open: open) != nil
        }) else { return "none" }
        var spoke = false
        var i = at - 1
        while i >= 0, bubbles[i].role != .person {
            // An earlier question's own turn is not words written for this one.
            if bubbles[i].role == .agent, line(bubbles[i].text, open: open) == nil {
                if bubbles[i].text.hasPrefix(thinkingLead) { return "thinking" }
                spoke = true
            }
            i -= 1
        }
        return spoke ? "text" : "none"
    }

    /// Whether the dock's answer bars leave out the session's housekeeping
    /// (close terminal, hide, dismiss, low priority …): for a standing chat.
    static func answersOnly(standing: Bool) -> Bool { standing }
}

/// Ask ids already counted (a reference, so counting redraws nothing).
final class CommDockSeen { var ids: Set<String> = [] }

private struct CommDockHeight: PreferenceKey {
    static let defaultValue: Double = 0
    static func reduce(value: inout Double, nextValue: () -> Double) { value = max(value, nextValue()) }
}

/// The fixed box above the composer that holds the open question or
/// permission. Always in the layout; its height is the largest its content
/// measured within one run of questions, capped (`CommChat.askDockHeight`),
/// so a new question changes the words in place and the messages above never
/// move. For `CommChat.askSettle` after the last ask clears it stays and says
/// the answer went in.
private struct CommAskDock<Content: View>: View {
    let hasAsk: Bool
    let cap: Double
    let key: String
    let onHeight: () -> Void
    @ViewBuilder let content: () -> Content

    @State private var shown = false
    @State private var measured: Double = 0
    @State private var held: Double = 0
    @State private var clearedAt: Double?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var height: Double { CommChat.askDockHeight(measured: measured, held: held, cap: cap) }

    private var measuredContent: some View {
        ZStack {
            if hasAsk {
                content().id(key).transition(.opacity)
            } else {
                Text(CommChat.askAnsweredLine)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .transition(.opacity)
            }
        }
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion),
                   value: hasAsk ? key : "")
        .padding(.vertical, 12)
        .background(GeometryReader { geo in
            Color.clear.preference(key: CommDockHeight.self, value: geo.size.height)
        })
    }

    var body: some View {
        Group {
            if shown || hasAsk {
                Group {
                    if height > 0 {
                        ScrollView { measuredContent }
                            .scrollBounceBehavior(.basedOnSize)
                            .frame(height: height)
                    } else {
                        // Before the first measure: size to the content, never
                        // to everything a ScrollView is offered.
                        measuredContent
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .padding(.horizontal, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 10).fill(Theme.attention.opacity(0.08)))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(Theme.attention.opacity(0.5), lineWidth: 1))
                .padding(.horizontal, 18)
                .padding(.bottom, 6)
                .frame(maxWidth: 860)
                .frame(maxWidth: .infinity)
            }
        }
        .onPreferenceChange(CommDockHeight.self) { h in
            guard abs(h - measured) > 1 else { return }
            measured = h
            held = max(held, min(h, cap))
            onHeight()
        }
        .onChange(of: hasAsk, initial: true) { _, now in
            if now {
                clearedAt = nil
                if !shown { shown = true; onHeight() }
            } else if shown {
                let at = Date().timeIntervalSince1970
                clearedAt = at
                Task { @MainActor in
                    try? await Task.sleep(nanoseconds: UInt64(CommChat.askSettle * 1_000_000_000) + 50_000_000)
                    guard clearedAt == at,
                          !CommChat.askDockShows(hasAsk: hasAsk, clearedAt: at,
                                                 now: Date().timeIntervalSince1970) else { return }
                    shown = false
                    measured = 0
                    held = 0
                    clearedAt = nil
                    onHeight()
                }
            }
        }
    }
}

// MARK: where the reader is

/// Where the reader is in the conversation and how many messages arrived
/// below them. The pane holds it without observing it, so leaving or
/// reaching the bottom while scrolling re-runs no conversation; only
/// `CommNewPill` watches it.
@MainActor
final class CommReader: ObservableObject {
    @Published var atBottom = true {
        didSet {
            // Leaving the bottom holds the first drawn bubble; reaching it
            // lets go, and the next redraw trims above a reader at the foot.
            if atBottom != oldValue { heldFrom = atBottom ? nil : drawnFirst }
        }
    }
    @Published var unseen = 0
    /// The bubble the drawn window is held at, and the first one last drawn:
    /// plain fields, so setting them redraws nothing.
    private(set) var heldFrom: Int?
    private var drawnFirst: Int?

    func drew(from id: Int?) { drawnFirst = id }

    func showEarlier(from id: Int) {
        if !atBottom { heldFrom = id }
    }
    /// Scroll to the newest message (set by the pane's scroll reader).
    var jump: (() -> Void)?
    /// Scroll to the newest message without animation (the dock's height moved).
    var snapToFoot: (() -> Void)?

    func reached() {
        if !atBottom { atBottom = true }
        if unseen != 0 { unseen = 0 }
    }

    func left() {
        if atBottom { atBottom = false }
    }

    var atBottomBinding: Binding<Bool> {
        Binding(get: { self.atBottom }, set: { if $0 != self.atBottom { self.atBottom = $0 } })
    }

    var unseenBinding: Binding<Int> {
        Binding(get: { self.unseen }, set: { if $0 != self.unseen { self.unseen = $0 } })
    }
}

/// The button over the lower edge of a chat scrolled up: "↓ Newest", or
/// "↓ n new" once messages arrived; nothing at the bottom. Its own view so the
/// reader's place redraws it alone.
private struct CommNewPill: View {
    @ObservedObject var reader: CommReader

    var body: some View {
        if !reader.atBottom {
            Button {
                PanelAnalytics.track("comm_newest_pressed", [
                    "surface": "mac",
                    "kind": CommChat.newestKind(unseen: reader.unseen, needsOK: false),
                ])
                reader.unseen = 0
                reader.jump?()
            } label: {
                Text(CommChat.newestLabel(unseen: reader.unseen, needsOK: false))
                    .font(Theme.mono(10, weight: .semibold))
                    .foregroundStyle(Theme.accentInk)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 4)
                    .background(Capsule().fill(Theme.accent))
            }
            .buttonStyle(.plain)
            .clickable()
            .padding(.vertical, 6)
            .accessibilityLabel(CommChat.newestSpoken(unseen: reader.unseen, needsOK: false))
        }
    }
}

// MARK: the stack

/// The conversation's column. Eager on macOS 15 and later, where the scroll
/// geometry says where the reader is (`CommFollowsBottom`): at most a few
/// windows of `CommChat.shownPerPress` bubbles are drawn, and a lazy column
/// tore each row down as it left the view and rebuilt it — its markdown, its
/// code blocks' scroll views — as it came back. Lazy before macOS 15, where
/// the foot row's appearing and disappearing is the only at-bottom signal
/// and an eager column would never fire it. Keep both branches.
///
/// Eager matters for a second reason too: a lazy column keeps the height it
/// first measured for a row, and a reply that grows inside its
/// row (until 13 Dec 2026 one typed itself out) — held at the bottom, the scroll
/// then lands past the end of the drawn content and the chat goes dark until
/// the reader scrolls (6 Dec 2026). The macOS 14 branch still carries that
/// risk; at most `shownAtFirst` bubbles plus each *Show earlier* page are
/// drawn, so eager layout stays cheap on 15.
/// A settled message's size, measured once per proposal (6 Dec 2026). The
/// chat's stack is eager on macOS 15, so any re-layout anywhere in it — a new
/// message, the working row, a scroll — asked every drawn bubble for its
/// size again, and a long answer is a `Text` per paragraph, bullet and table
/// cell: hundreds of text measurements a pass. A finished message's size is a
/// pure function of its words and the width offered, so it is remembered by
/// both. `key` must change whenever the content does; a message still
/// revealing itself is never wrapped.
struct CommMeasuredOnce: Layout {
    let key: String

    struct Proposal: Hashable {
        var width: CGFloat?
        var height: CGFloat?
    }

    struct Cache {
        var key: String
        var sizes: [Proposal: CGSize] = [:]
    }

    /// One layout pass in a real window asks this memo for 12 distinct
    /// proposals in the chat's shape (widths nil/0/318/778 by heights
    /// nil/40/43), 29 without the scroll view. The wholesale `removeAll`
    /// below, at 8, evicted every entry before it was reused: 0 hits in 144
    /// lookups, so the memo measured more than no memo (8 Dec 2026). 64
    /// leaves room for a resize's extra widths.
    static let held = 64

    func makeCache(subviews: Subviews) -> Cache { Cache(key: key) }

    func updateCache(_ cache: inout Cache, subviews: Subviews) {
        if cache.key != key { cache = Cache(key: key) }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout Cache) -> CGSize {
        guard let child = subviews.first else { return .zero }
        let at = Proposal(width: proposal.width, height: proposal.height)
        if let held = cache.sizes[at] { return held }
        let size = child.sizeThatFits(proposal)
        if cache.sizes.count >= Self.held { cache.sizes.removeAll(keepingCapacity: true) }
        cache.sizes[at] = size
        return size
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout Cache) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading,
                              proposal: ProposedViewSize(width: bounds.width, height: bounds.height))
    }
}

extension View {
    /// `CommMeasuredOnce` around this view, for content fixed by `key`.
    func measuredOnce(_ key: String) -> some View {
        CommMeasuredOnce(key: key) { self }
    }
}

private struct CommChatStack<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        if #available(macOS 15, *) {
            VStack(alignment: .leading, spacing: 10) { content }
        } else {
            LazyVStack(alignment: .leading, spacing: 10) { content }
        }
    }
}

// MARK: the composer

/// The chat's composer, its own view so the draft is its own state: a
/// keystroke (or a Shift-Return) redraws this dock and nothing above it.
/// Held in the pane, every letter re-ran the whole conversation — every
/// bubble rebuilt from the journal, every row's markdown re-laid — which is
/// what made fast typing lag.
private struct CommComposerMac: View, Equatable {
    /// Whose draft this is: kept per session in `CommDrafts`, so switching
    /// tabs, windows or projects and coming back finds the words unsent.
    let session: String
    let name: String
    let canAsk: Bool
    /// The session's working folder (`Agent.cwd`, verbatim): a dropped file
    /// inside it is named relative, by the terminal's rule (`CommDrop`).
    let folder: String
    let busy: Bool
    let chips: Bool
    /// The Chief Agent's chat: "/" lists his phrases, and no row stands
    /// above the box.
    let chief: Bool
    /// Any bubble or echo is drawn: the chips fold into the "…" menu.
    let hasMessages: Bool
    let placeholder: String
    /// `DictateButton.available`, worked out by `CommRowFeed`.
    let dictation: Bool
    let onInputFocus: (Bool) -> Void
    let press: (String) -> Void
    let send: (String) -> Bool
    /// The `/` and `@` popover's read (kind, typed text).
    let complete: (String, String) async -> [CommCompletionItem]
    /// The Chief Agent's chat mic: what a spoken line does. Nil elsewhere.
    let chiefRelease: ((String) -> ChiefTalkDecision)?

    /// Skipped (`.equatable()`) when none of its values moved: a frame for
    /// the session re-runs the pane, never the field. The closures are not
    /// compared; every value they read is either in the key (`session`,
    /// `canAsk`) or a reference fixed for the pane's life (`client`, the
    /// feed — the pane is rebuilt per session by `.id(session)`).
    static func == (a: CommComposerMac, b: CommComposerMac) -> Bool {
        a.session == b.session && a.name == b.name && a.canAsk == b.canAsk
            && a.folder == b.folder && a.busy == b.busy && a.chips == b.chips && a.chief == b.chief
            && a.hasMessages == b.hasMessages
            && a.placeholder == b.placeholder && a.dictation == b.dictation
    }

    @State private var draft: String
    /// A drop is being held over the dock.
    @State private var dropping = false
    /// Where the field's caret last was. A reference box, so a caret move
    /// redraws nothing; the dock's drop reads it to land at the caret.
    private final class CaretBox { var at: Int? }
    @State private var caret = CaretBox()
    /// Whether the person has typed or clicked in the field during this
    /// mount: Escape stops a running turn only then (`CommFocusRules`).
    @State private var engagement = CommEngagement()
    /// The mount followed a person's gesture but could not ask yet; the
    /// caret follows when it can, while the gesture is still the reason.
    @State private var awaitingAsk = false

    init(session: String, name: String, canAsk: Bool,
         folder: String = "", busy: Bool,
         chips: Bool, chief: Bool = false, hasMessages: Bool = false, placeholder: String, dictation: Bool,
         onInputFocus: @escaping (Bool) -> Void,
         press: @escaping (String) -> Void, send: @escaping (String) -> Bool,
         complete: @escaping (String, String) async -> [CommCompletionItem] = { _, _ in [] },
         chiefRelease: ((String) -> ChiefTalkDecision)? = nil) {
        self.chiefRelease = chiefRelease
        self.session = session
        self.name = name
        self.canAsk = canAsk
        self.folder = folder
        self.busy = busy
        self.chips = chips
        self.chief = chief
        self.hasMessages = hasMessages
        self.placeholder = placeholder
        self.dictation = dictation
        self.onInputFocus = onInputFocus
        self.press = press
        self.send = send
        self.complete = complete
        _draft = State(initialValue: CommDrafts.text(session))
    }
    /// The cyber composer holds the caret (`CyberTextFieldMac`, AppKit, so a
    /// plain flag rather than `@FocusState`).
    @State private var focused = false
    /// The `/` and `@` popover.
    @StateObject private var completion = CommCompletionModel()
    /// When the last message went out: the dock plays the terminal's Enter
    /// episode from then (`CyberField`), nil at rest.
    @State private var sentAt: Double?
    /// A line about the last spoken hold ("pick an answer above"), cleared
    /// by the next hold.
    @State private var voiceNote = ""

    var body: some View {
        VStack(spacing: 8) {
            if !voiceNote.isEmpty {
                Text(voiceNote)
                    .font(Theme.mono(10))
                    .foregroundStyle(Theme.dim)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if CommRules.showsChips(messageCount: hasMessages ? 1 : 0), chips, !chief {
                chipRow
            }
            if !imageNumbers.isEmpty {
                CommImageStrip(session: session, numbers: imageNumbers) { number in
                    draft = CommThumbs.removing(number, from: draft)
                }
            }
            HStack(alignment: .bottom, spacing: 8) {
                if hasMessages { moreMenu }
                HStack(alignment: .bottom, spacing: 6) {
                    Text("›")
                        .font(Theme.mono(14, weight: .bold))
                        .foregroundStyle(focused ? CommChatLook.cyber : Theme.faint)
                        .padding(.bottom, 1)
                        .accessibilityHidden(true)
                    CyberTextFieldMac(text: $draft,
                                      placeholder: placeholder,
                                      focused: $focused,
                                      busy: busy,
                                      sentAt: sentAt,
                                      font: .systemFont(ofSize: 13),
                                      textColor: NSColor(Theme.text),
                                      placeholderColor: NSColor(Theme.faint),
                                      fill: NSColor(Theme.well),
                                      accessibilityLabel: "Message for \(name)",
                                      dropFolder: folder,
                                      dropScope: session,
                                      onSubmit: { submit() },
                                      onKey: { handle($0) },
                                      onEngage: { [engagement] in engagement.engaged = true },
                                      onCaret: { [caret] at in
                                          caret.at = at
                                          refreshCompletion()
                                      })
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
                // The glow is the well's own shadow: a shadow over the field
                // was re-rendered from the caret's 30 Hz repaint.
                .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Theme.well)
                    .shadow(color: focused ? CommChatLook.cyber.opacity(0.25) : .clear, radius: 6))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .stroke(dropping || focused ? CommChatLook.cyber.opacity(0.7) : Theme.hair,
                            lineWidth: dropping ? 2 : 1))
                .overlay(CyberEdgeSweepMac(sentAt: sentAt))
                .contentShape(Rectangle())
                .onTapGesture {
                    engagement.engaged = true
                    focused = true
                }
                if dictation {
                    DictateButton(focus: {
                        engagement.engaged = true
                        focused = true
                    })
                }
                if let chiefRelease {
                    ChiefTalkButton(draft: $draft, note: $voiceNote, canAsk: canAsk,
                                    release: chiefRelease, submit: { submit() })
                }
                if stopShown {
                    Button { press(CommRules.stopKey) } label: {
                        RoundedRectangle(cornerRadius: 2.5, style: .continuous)
                            .fill(Theme.amber)
                            .frame(width: 11, height: 11)
                            .frame(width: 32, height: 32)
                            .background(Circle().stroke(Theme.amber, lineWidth: 1.5))
                    }
                    .buttonStyle(.plain)
                    .clickable(true)
                    .accessibilityLabel("Stop \(name)")
                } else {
                    Button { submit() } label: {
                        Image(systemName: "arrow.up")
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(sendable ? Theme.accentInk : Theme.dim)
                            .frame(width: 32, height: 32)
                            .background(Circle().fill(sendable ? Theme.accent : Theme.control))
                    }
                    .buttonStyle(.plain)
                    .disabled(!sendable)
                    .clickable(sendable)
                    .keyboardShortcut(.return, modifiers: .command)
                    .accessibilityLabel("Send to \(name)")
                }
            }
            // The terminal's Enter episode over the whole dock on send.
            .overlay(CyberDockRainMac(sentAt: sentAt, ground: Theme.bg).padding(-6))
            if !counterText.isEmpty {
                HStack {
                    Spacer()
                    Text(counterText)
                        .font(Theme.mono(9))
                        .foregroundStyle(overCap || atCap ? Theme.amber : Theme.faint)
                        .accessibilityLabel(overCap ? CommRules.overCapLine(length: length) : "\(length) of \(CommRules.maxChars) characters")
                }
            }
        }
        .padding(.horizontal, 18)
        .padding(.top, 8)
        .padding(.bottom, 12)
        // Glass on: the dock floats as a glass bar; the field inside stays
        // an opaque well (content, with its own scanline-free ground).
        .floatingGlassBar()
        .frame(maxWidth: 860)
        .frame(maxWidth: .infinity)
        .backgroundUnlessGlass(Theme.bg)
        .overlay(alignment: .topLeading) {
            if completion.isOpen {
                CommCompletionPopover(items: completion.items, selected: completion.selected) { index in
                    completion.select(index)
                    insertCompletion()
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 6)
                // The popover's bottom edge sits on the dock's top edge.
                .alignmentGuide(.top) { $0[.bottom] }
            }
        }
        .onChange(of: focused) { _, isFocused in onInputFocus(isFocused) }
        // The caret is asked for, not assumed (`CommFocusRules`): it comes to
        // the field when a person's gesture opened this chat — Lead
        // Agents from the rail, one of its tabs, the chat flipped on — with
        // the panel key and no other field holding a caret. A remount nobody
        // asked for, an agent opened by the arrow keys or a hidden panel
        // leave it where it is.
        .onAppear {
            DispatchQueue.main.async {
                if canAsk {
                    if CommFocusGesture.mayAutoFocus() { focused = true }
                } else {
                    awaitingAsk = CommFocusRules.gestureIsFresh(
                        armedAt: CommFocusGesture.armedAt, now: Date(),
                        window: CommFocusRules.retryWindow)
                }
            }
        }
        .onChange(of: canAsk) { _, now in
            // A "/" typed before he could be asked gains his phrases now.
            if now, focused { refreshCompletion() }
            guard now, awaitingAsk else { return }
            awaitingAsk = false
            if !focused, CommFocusGesture.mayAutoFocus(window: CommFocusRules.retryWindow) {
                focused = true
            }
        }
        .onChange(of: draft) { _, text in
            refreshCompletion()
            CommDrafts.set(session, text)
            // Emptied by hand: the next picture is `[image-1]` again.
            if text.isEmpty { CommImageRefs.forget(session) }
        }
        // Leaving the chat writes what is held now, not after the pause.
        .onDisappear { CommDrafts.flush() }
        .onReceive(NotificationCenter.default.publisher(for: CommDrafts.restored)) { note in
            guard note.object as? String == session else { return }
            draft = CommDrafts.text(session)
        }
        // Files, screenshots and images dropped anywhere on the dock land as
        // paths at the caret the field last had (`CommDrop.inserting`; the
        // end when it has had none); over the field itself the text view
        // takes them at the drop point. A drop only edits the draft.
        .onDrop(of: CommDrop.dropTypes, isTargeted: $dropping) { providers in
            Task { @MainActor in
                let text = await CommDrop.text(from: providers, folder: folder,
                                                scope: session)
                guard !text.isEmpty else { return }
                draft = CommDrop.inserting(text, into: draft, at: caret.at)
                engagement.engaged = true
                focused = true
            }
            return true
        }
    }

    private var length: Int { CommRules.length(of: draft) }
    private var overCap: Bool { length > CommRules.maxChars }
    private var atCap: Bool { length == CommRules.maxChars }
    /// Past 80% of the cap "n / 2,000"; over it, the refusal in words.
    private var counterText: String {
        overCap ? "\(CommRules.counter(length: length)) · \(CommRules.overCapLine(length: length))"
                : CommRules.counter(length: length)
    }
    /// The send circle is Stop while the session works and nothing is typed.
    private var stopShown: Bool {
        busy && canAsk && CommRules.message(from: draft).isEmpty
    }

    private var sendable: Bool {
        canAsk && !overCap && !CommRules.message(from: draft).isEmpty
    }

    private var imageNumbers: [Int] {
        CommThumbs.numbers(in: draft).filter { CommImageRefs.path($0, scope: session) != nil }
    }

    private func refreshCompletion() {
        // Never inside a view update: the caret reports from AppKit, which
        // may be mid-update, and the model publishes.
        let text = draft, at = caret.at ?? (draft as NSString).length
        let read = complete
        let phrases = chiefPhraseRows
        DispatchQueue.main.async { [completion] in
            completion.update(text: text, caret: at, phrases: phrases, fetch: read)
        }
    }

    /// The Chief Agent's phrases for the "/" word under the caret, only
    /// while that word is everything in the box.
    private var chiefPhraseRows: [CommCompletionItem] {
        guard chief, canAsk, let query = CommRules.phraseQuery(in: draft),
              CommComplete.trigger(in: draft,
                                   caret: caret.at ?? (draft as NSString).length)?.query == query
        else { return [] }
        return CommRules.chiefPhrases(matching: query).map {
            CommCompletionItem(name: $0.label, detail: $0.question, phrase: $0.key)
        }
    }

    private func insertCompletion() {
        guard let item = completion.chosen, let trigger = completion.trigger else { return }
        guard item.phrase.isEmpty else { sendPhrase(item.phrase); return }
        let done = CommComplete.applying(item, trigger: trigger, to: draft)
        PanelAnalytics.track("comm_completion_used", ["kind": trigger.kind.rawValue])
        completion.close()
        draft = done.text
        caret.at = done.caret
        focused = true
    }

    /// A picked phrase goes at once. The list can outlive the words it was
    /// drawn for, so the box is read again as it fires.
    private func sendPhrase(_ key: String) {
        completion.close()
        guard canAsk, CommRules.phraseQuery(in: draft) != nil,
              let chip = CommRules.chiefChips.first(where: { $0.key == key }) else { return }
        if chip.key == "status" {
            PanelAnalytics.track("chief_status_pressed", ["surface": "mac"])
        } else {
            PanelAnalytics.track("chief_chip_pressed", ["surface": "mac", "chip": chip.key])
        }
        draft = ""
        CommDrafts.set(session, "")
        CommDrafts.flush()
        press(chip.question)
        focused = true
    }

    /// The field's keys, before it acts on them. True when taken.
    private func handle(_ key: CyberKey) -> Bool {
        if completion.isOpen {
            switch key {
            case .up: completion.move(-1); return true
            case .down: completion.move(1); return true
            case .tab, .enter:
                // Tab on a phrase does nothing: it would send, not insert.
                if CommComplete.accepts(key, completion.chosen) { insertCompletion() }
                return true
            case .escape: completion.dismiss(); return true
            }
        }
        switch key {
        case .escape:
            // A running turn stops (the send circle is Stop then) only for a
            // person who is in the field; a caret nobody asked for is given
            // up and the ladder goes on, so one Escape still leaves the chat.
            // At rest the ladder gives the caret up.
            switch CommFocusRules.escape(stopShown: stopShown, engaged: engagement.engaged) {
            case .stop:
                press(CommRules.stopKey)
                return true
            case .blur:
                focused = false
                onInputFocus(false)
                NSApp.keyWindow?.makeFirstResponder(nil)
                return false
            case .pass:
                return false
            }
        case .up, .down:
            guard let next = CommRecall.step(key, draft: draft, session: session) else { return false }
            draft = next
            return true
        case .tab, .enter:
            return false
        }
    }

    /// The "…" menu: what the chips were, once the chat has words in it.
    private var moreMenu: some View {
        Menu {
            ForEach(CommRules.menuLines(mission: chips), id: \.label) { line in
                Button(line.label) { press(line.question) }
            }
            Divider()
            // Picking it from the menu is the confirmation: no second strip.
            Button("Clear chat", role: .destructive) { press(CommRules.clearLine) }
        } label: {
            Text("…")
                .font(Theme.mono(14, weight: .bold))
                .foregroundStyle(Theme.dim)
                .frame(width: 28, height: 28)
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous)
                    .stroke(Theme.hair, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .menuStyle(.borderlessButton)
        .menuIndicator(.hidden)
        .fixedSize()
        .disabled(!canAsk)
        .opacity(canAsk ? 1 : 0.45)
        .clickable(canAsk)
        .accessibilityLabel("More for \(name)")
        .padding(.bottom, 2)
    }

    private var chipRow: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(Array(CommRules.chips.enumerated()), id: \.offset) { _, chip in
                    CommChipButton(chip: chip, canAsk: canAsk) { press(chip.question) }
                }
            }
        }
    }

    /// The words scramble away and the dock plays the Enter episode.
    private func submit() {
        let sentWords = CommImageRefs.expand(draft, scope: session)
        guard send(draft) else { return }
        CommRecall.set(session, sentWords)
        completion.close()
        let stamp = CyberClockMac.now
        sentAt = stamp
        draft = ""
        // Gone from disk at once, not after the pause: a sent message is
        // never found waiting in the box after a relaunch.
        CommDrafts.set(session, "")
        CommDrafts.flush()
        Task { @MainActor in
            try? await Task.sleep(for: .seconds(CyberField.enterTime + 0.1))
            if sentAt == stamp { sentAt = nil }
        }
    }
}

/// One suggested question, in the row above the composer.
private struct CommChipButton: View {
    let chip: (label: String, question: String)
    let canAsk: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(chip.label)
                .font(Theme.prose(11, weight: .medium))
                .foregroundStyle(Theme.accent)
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(Capsule().fill(Theme.accent.opacity(0.08)))
                .overlay(Capsule().stroke(Theme.accent.opacity(0.35), lineWidth: 1))
        }
        .buttonStyle(.plain)
        .disabled(!canAsk)
        .opacity(canAsk ? 1 : 0.45)
        .clickable(canAsk)
        .accessibilityLabel(CommRules.isKey(chip.question) ? chip.label : chip.question)
    }
}

/// The empty chat's backdrop: slow columns of green glyphs falling behind
/// the welcome, faded at the edges so the words over it stay readable.
/// Still under Reduce Motion, paused while the window is hidden.
struct CommMatrixRainMac: View {
    var paused: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let atlas = CommMatrixRain.atlas(font: Theme.mono(CommMatrixRain.glyphSize),
                                         head: Theme.text, trail: CommChatLook.cyber,
                                         scheme: scheme)
        TimelineView(.animation(minimumInterval: 1.0 / 15, paused: paused || reduceMotion)) { context in
            Canvas { ctx, size in
                CommMatrixRain.paint(&ctx, size: size,
                                     time: reduceMotion ? 0 : context.date.timeIntervalSinceReferenceDate,
                                     atlas: atlas)
            }
            .accessibilityHidden(true)
        }
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0),
                                     .init(color: .black, location: 0.15),
                                     .init(color: .black, location: 0.7),
                                     .init(color: .clear, location: 1)],
                             startPoint: .top, endPoint: .bottom))
        .opacity(0.22)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The rain's arithmetic, shared by every frame: each column's speed,
/// start and glyphs come from its index, so a frame is a pure function of
/// the clock and nothing is stored between frames.
enum CommMatrixRain {
    static let glyphs = Array("ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜ0123456789").map(String.init)
    static let glyphSize: CGFloat = 13
    static let cell = CGSize(width: 16, height: 18)
    static let trail = 14

    static func mix(_ a: Int, _ b: Int) -> Int {
        var h = UInt64(bitPattern: Int64(a &* 73_856_093 ^ b &* 19_349_663))
        h ^= h >> 33; h &*= 0xff51afd7ed558ccd; h ^= h >> 33
        return Int(h % 1_000_003)
    }

    /// Each glyph drawn once per colour, as a picture: a frame draws
    /// pictures instead of laying out a hundred pieces of text fifteen
    /// times a second. Built on first use and kept for the panel's life.
    struct Atlas {
        var lit: [Image]
        var bright: [Image]
    }

    @MainActor private static var atlases: [String: Atlas] = [:]

    /// The glyphs in `trail` (lit) and `head` (bright) at `font`, rendered
    /// by the same `Text` a frame used to lay out, at 2x, in the view's
    /// `scheme`: a picture drawn off screen is light unless told.
    @MainActor
    static func atlas(font: Font, head: Color, trail: Color, scheme: ColorScheme) -> Atlas {
        let key = "\(font)|\(head)|\(trail)|\(scheme)"
        if let held = atlases[key] { return held }
        func pictures(_ color: Color) -> [Image] {
            glyphs.map { glyph in
                let renderer = ImageRenderer(content: Text(glyph).font(font).foregroundColor(color)
                    .environment(\.colorScheme, scheme))
                renderer.scale = 2
                guard let image = renderer.cgImage else { return Image(nsImage: NSImage(size: .zero)) }
                return Image(decorative: image, scale: 2)
            }
        }
        let made = Atlas(lit: pictures(trail), bright: pictures(head))
        atlases[key] = made
        return made
    }

    static func paint(_ ctx: inout GraphicsContext, size: CGSize, time: Double, atlas: Atlas) {
        let cols = Int(size.width / cell.width) + 1
        let rows = Int(size.height / cell.height) + 1
        let span = rows + trail
        let lit = atlas.lit
        let bright = atlas.bright
        for col in 0..<cols {
            let seed = mix(col, 7)
            if seed % 3 == 0 { continue }                    // a third of the columns rest
            let speed = 3.0 + Double(seed % 70) / 10         // rows per second
            let headRow = Int((time * speed + Double(seed % span))
                .truncatingRemainder(dividingBy: Double(span)))
            let tick = Int(time * 4)
            for k in 0..<trail {
                let row = headRow - k
                guard row >= 0, row < rows else { continue }
                let g = mix(col &* 31 &+ row, tick / (k == 0 ? 1 : 3) &+ seed) % glyphs.count
                var c = ctx
                c.opacity = k == 0 ? 1 : 0.85 * (1 - Double(k) / Double(trail))
                c.draw(k == 0 ? bright[g] : lit[g],
                       at: CGPoint(x: CGFloat(col) * cell.width + cell.width / 2,
                                   y: CGFloat(row) * cell.height + cell.height / 2))
            }
        }
    }
}

// MARK: skipped when nothing it draws moved

/// What lets a caller's `.equatable()` skip the pane: `AgentDetailPane`
/// re-creates it on every frame the client applies, and with nothing here
/// changed the whole conversation would re-run for another agent's frame.
/// `facts` and `feed` are observed, so the pane still redraws when they
/// publish. The two closures are left out: `onInputFocus` is the panel's one
/// `setStripEditing`, and `onShowTerminal` flips this `session`'s view
/// through objects held by reference. A closure that captures anything else
/// must put that thing in this key.
extension MissionChatPane: Equatable {
    static func == (l: MissionChatPane, r: MissionChatPane) -> Bool {
        l.session == r.session
            && l.status == r.status
            && l.name == r.name
            && l.canSend == r.canSend
            && l.chips == r.chips
            && l.chief == r.chief
            && (l.onAskChief == nil) == (r.onAskChief == nil)
            && l.answers == r.answers
            && ObjectIdentifier(l.client) == ObjectIdentifier(r.client)
    }
}

/// A plain reply reads as one element; a card keeps each of its buttons.
private struct CommSpoken: ViewModifier {
    let label: String
    let combine: Bool

    func body(content: Content) -> some View {
        if combine {
            content.accessibilityElement(children: .combine).accessibilityLabel(label)
        } else {
            content
        }
    }
}
