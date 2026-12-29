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

    /// *Try again* in a chat that never loaded: it is loading again at once.
    func retry(_ session: String, client: DaemonClient) async {
        misses[session] = 0
        var log = self.log(session)
        log.linkDown = false
        store(log, session)
        await pull(session, client: client)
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
        echoes[session, default: []].append(echo)
    }

    /// Taken, or gone from the chat: a refused message stands above the field
    /// (`NotSentStrip`).
    func settleEcho(_ id: String, session: String, accepted: Bool) {
        guard var list = echoes[session],
              let at = list.firstIndex(where: { $0.id == id }) else { return }
        if accepted { list[at].taken = true } else { list.remove(at: at) }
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

/// The cyber cursor's green (`CyberLook.cursorHex`), for the carets and the
/// newest reply's edge.
enum CommChatLook {
    static let cyber = Color(red: 0x50 / 255, green: 0xe0 / 255, blue: 0x80 / 255)
        .inLight(Look.accent)
    /// The person's words, at most this much of the column wide.
    static let personShare: CGFloat = 0.8
}

/// One child at the trailing edge, at most a share of the width offered.
struct ChatShare: Layout {
    let most: CGFloat

    private func offered(_ width: CGFloat?) -> CGFloat? {
        width.map { $0.isFinite ? $0 * most : $0 }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let child = subviews.first else { return .zero }
        let size = child.sizeThatFits(.init(width: offered(proposal.width), height: nil))
        let width = proposal.width.map { $0.isFinite ? $0 : size.width } ?? size.width
        return CGSize(width: max(width, 0), height: size.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews,
                       cache: inout ()) {
        subviews.first?.place(at: CGPoint(x: bounds.maxX, y: bounds.minY), anchor: .topTrailing,
                              proposal: .init(width: offered(bounds.width), height: nil))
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

/// The strip above the conversation while the Mac does not answer: amber,
/// "Dark Army is not answering · last update 14:07" and *Try again*. The next
/// good read says "Back · up to date" for a second, then it goes.
struct CommLinkStrip: View {
    let down: Bool
    let lastGood: Double
    let retry: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var phase: CommLinkPhase = .hidden

    var body: some View {
        Group {
            if phase != .hidden {
                let back = phase == .back
                HStack(spacing: 8) {
                    Image(systemName: back ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .accessibilityHidden(true)
                    Text(back ? MessageFieldDesk.linkBack
                              : CommChat.linkLostLine(lastGood: lastGood))
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    if phase == .lost {
                        LookVerbButton(verb: LookVerb(id: "retry", title: LookWords.tryAgain,
                                                      role: .outlined,
                                                      spoken: "Try again to read the conversation",
                                                      action: retry), size: .small)
                    }
                }
                .lookFont(.detail)
                .foregroundStyle(back ? Look.accent : Look.warning)
                .padding(.horizontal, ChatColumn.side)
                .padding(.vertical, 5)
                .frame(maxWidth: .infinity, minHeight: 34)
                .background(back ? Look.accentSoft : Look.warningSoft)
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

/// What the chat's question and verbs are built from:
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
    /// Lead Agents' phrases in the "/" list, *Needs me* among them.
    var chips: Bool = true
    /// The Chief Agent's own chat: typing "/" in his box lists his phrases,
    /// **Status & next** first (`CommRules.chiefChips`).
    var chief: Bool = false
    /// The question above the field has the keyboard (`KeyRouter.askHeld`).
    var onAskHold: (Bool) -> Void = { _ in }
    /// What the question and the verbs above the message field are built from
    /// (`AgentAskView`, `AgentVerbBars`), in place of the plain ask card. Plain values, so an unchanged ask compares equal (`==` below).
    var answers: CommAnswers? = nil
    /// False while his question stands as a card above this chat (the Chief
    /// Agent's column), so it is asked once.
    var showsAskDock = true
    /// The Delivery Agent's and the Scout Agent's: one quiet line above the
    /// message box and this press. It never stops a message.
    var askChief: (() -> Void)? = nil
    /// The question that ends the main Lead, for the `···` on top; nil for
    /// every other chat.
    var end: (() -> LookAsk)? = nil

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
    /// line above the bar (`ChatFootLine`), never the conversation.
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
    /// What the window's keys and a drop on the chat reach in the field.
    @State private var handle = FieldHandle()
    @State private var clearAsk: LookAsk?
    /// Moves the chat to its newest message.
    @State private var jumper = ChatJumper()
    /// Messages drawn as they were received, by a right-click.
    @State private var received: Set<Int> = []
    @State private var copied = ChatCopied()
    @AccessibilityFocusState private var heard: Int?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let foot = "commchat.foot"
    private static let edge: CGFloat = 14
    private var side: CGFloat { chief ? ChatColumn.sideInColumn : ChatColumn.side }
    private var face: String {
        let nickname = facts.facts.agent?.nickname ?? ""
        return chief ? "chief" : isMission ? Cast.leadFace(nickname: nickname)
            : Cast.character(forNickname: nickname.isEmpty ? MessageFieldDesk.short(name) : nickname)
    }

    /// Point the range at this pane's conversation and speaker name.
    private func bindSelection() {
        selection.source = { [session, name] in
            (CommChatFeed.shared.bubbles(session), name)
        }
        selection.titles = { [client] in
            Dictionary(client.snapshot.board.cards.map { ($0.id, $0.title) },
                       uniquingKeysWith: { first, _ in first })
        }
        selection.rows = { [session, handle] id in
            guard let bubble = CommChatFeed.shared.bubbles(session).first(where: { $0.id == id }),
                  bubble.role == .person || bubble.role == .agent else { return [] }
            return ChatMenuRow.rows(quotes: handle.drop != nil,
                                    received: received.contains(id))
        }
        selection.act = { row, id in choose(row, id) }
        selection.copied = { [copied] in copied.tell() }
    }

    /// A right-click row on one message.
    private func choose(_ row: ChatMenuRow, _ id: Int) {
        guard let bubble = feed.bubbles(session).first(where: { $0.id == id }) else { return }
        let words = CommTranscript.words(bubble, titles: titles(for: bubble.names))
        switch row {
        case .copy, .copyMarkdown:
            let markdown = row == .copyMarkdown
            CommClipboard.copy(markdown || bubble.role == .person ? words : CommChat.plainText(words))
            PanelAnalytics.track("comm_copy_pressed",
                                 ["surface": "mac", "what": markdown ? "markdown" : "reply"])
            copied.tell()
        case .quote:
            handle.quote(bubble.role == .person ? words : CommChat.plainText(words))
        case .received, .hideReceived:
            if received.contains(id) {
                received.remove(id)
            } else {
                received.insert(id)
                if let shape = bubble.shape { trackCard(ChatCardView.word(shape.kind), "raw") }
            }
        }
    }
    /// The pane's height, for the dock's cap (view-local, moves by > 1 pt).
    @State private var paneHeight: Double = 0
    /// The ask ids already counted in `comm_ask_dock_shown`.
    @State private var dockSeen = CommDockSeen()
    private var dockCap: Double { max(120, paneHeight * CommChat.askDockMaxFraction) }
    private var askKey: String { questions.first?.id ?? permissions.first?.requestId ?? "" }

    private func trackDock(_ key: String, bubbles: [CommChat.Bubble] = []) {
        guard showsAskDock, !key.isEmpty, dockSeen.ids.insert(key).inserted else { return }
        PanelAnalytics.track("comm_ask_dock_shown", [
            "surface": "mac",
            "kind": permissions.isEmpty ? "question" : "permission",
            "chief": chief,
            "lead": CommAskStub.lead(bubbles, open: questions.map(\.text)),
        ])
        // Once per question, however often it is drawn.
        AccessibilityNotification.Announcement(permissions.isEmpty
            ? "\(name) asks: \(questions.first?.text ?? "")"
            : "\(name) waits for your permission").post()
    }

    init(session: String, client: DaemonClient, status: String,
         onInputFocus: @escaping (Bool) -> Void = { _ in },
         onShowTerminal: @escaping () -> Void = {},
         name: String = CommChat.title, canSend: Bool? = nil, chips: Bool = true,
         chief: Bool = false,
         askChief: (() -> Void)? = nil,
         end: (() -> LookAsk)? = nil,
         answers: CommAnswers? = nil,
         onAskHold: @escaping (Bool) -> Void = { _ in },
         showsAskDock: Bool = true) {
        self.showsAskDock = showsAskDock
        self.onAskHold = onAskHold
        self.askChief = askChief
        self.end = end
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

    /// The draft lives in `MessageField`, not here: a keystroke redraws
    /// the field alone, never the conversation above it. The bubbles and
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
            status(bubbles, echoes)
            if log.loaded {
                CommLinkStrip(down: log.linkDown, lastGood: log.lastGood) {
                    let sid = session
                    Task { @MainActor in await feed.pull(sid, client: client) }
                }
            }
            messages(bubbles, echoes)
                .overlay(alignment: .bottom) { ChatCopiedNote(copied: copied) }
            foot(silent: bubbles.isEmpty && echoes.isEmpty)
        }
        .modifier(ChatDrop(handle: handle))
        .background(Theme.bg)
        .background(GeometryReader { geo in
            Color.clear.onAppear { paneHeight = geo.size.height }
                .onChange(of: geo.size.height) { _, h in
                    if abs(h - paneHeight) > 1 { paneHeight = h }
                }
        })
        .onChange(of: askKey, initial: true) { _, key in trackDock(key, bubbles: bubbles) }
        .task(id: "\(session)|\(running)|\(echoes.count)") {
            await follow()
        }
        .onChange(of: visible) { _, now in if now { pace.touch() } }
        .onAppear {
            ChatNewest.shared.join(reader, handle, column: chief)
            // Written while this conversation had no session yet, or to the
            // session it had before.
            if chief {
                ChatUnsent.shared.stands(ChatUnsent.chief, in: session)
            } else if canSend == nil, let tab = leadTab,
                      let place = ChatUnsent.place(of: session, in: client.snapshot.mission) {
                ChatUnsent.shared.move(from: ChatUnsent.lead(tab), to: session)
                ChatUnsent.shared.stands(place, in: session)
            }
        }
        .onDisappear {
            ChatNewest.shared.leave(reader)
            jumper.cancel()
            // They hold this view, and so what they hang on: let it go.
            reader.jump = nil
            selection.rows = { _ in [] }
            selection.act = { _, _ in }
            onInputFocus(false)
        }
    }

    /// The one quiet line on top, *Clear chat…* and the main Lead's *End* at
    /// its end.
    private func status(_ bubbles: [CommChat.Bubble], _ echoes: [CommChat.Echo]) -> some View {
        let step = feed.liveStep(session)
        return ChatStatusLine(phase: phase, says: MessageFieldDesk.saysStatus(chat: chat, phase: phase),
                              steps: step.count, since: step.since,
                              permission: !permissions.isEmpty,
                              at: bubbles.last(where: { $0.role == .agent })?.ts ?? 0,
                              ticking: visible,
                              clear: offersClear(bubbles, echoes) ? askToClear : nil,
                              end: end.map { ask in { clearAsk = ask() } }, name: name)
            .lookAsk($clearAsk)
    }

    /// What stands under the messages, as one block (`ChatFoot`). `silent`:
    /// nothing was said yet, so the chat itself offers how to begin.
    private func foot(silent: Bool) -> some View {
        let route = self.route
        return ChatFoot(handle: handle, column: chief,
                        onHeight: { if reader.atBottom { reader.snapToFoot?() } }) {
            if let answers, !asking, showsAskDock || answers.agent.replyOptions.isEmpty {
                answerBars(answers)
            }
        } line: {
            ChatFootLine(handle: handle, reader: reader,
                         status: MessageFieldDesk.showsStatus(chat: chat, empty: true, asking: asking,
                                                              route: route, silent: silent),
                         options: MessageFieldDesk.answers(
                            showsAskDock ? answers?.agent.replyOptions ?? [] : [], empty: true, asking: asking,
                            stopped: !running, route: route),
                         send: { send($0) })
        } unsent: {
            NotSentStrip(chat: session, who: MessageFieldDesk.spoken(chat: chat, name: name),
                         pane: paneHeight.rounded(), handle: handle,
                         canRetry: canRetry, retry: retry)
            if let queue = facts.facts.queue, !queue.items.isEmpty {
                MessageQueueBand(queue: queue).padding(.bottom, 6)
            }
        } question: {
            // One fixed place, always in the layout: it holds its height from
            // one question to the next, so the messages above never jump
            // (`CommChat.askDockShows`, 21 Dec 2026).
            ChatAskBar(hasAsk: showsAskDock && asking, cap: dockCap, key: askKey) { askDockContent }
        } field: {
            if let askChief { AskChiefAdvice(ask: askChief) }
            field
        }
    }

    private var asking: Bool { !permissions.isEmpty || !questions.isEmpty }

    private var chat: MessageFieldDesk.Chat { chief ? .chief : chips ? .lead : .agent }

    /// How a message leaves this chat (`MessageRoute`): the field only says it.
    private var route: MessageRoute {
        guard let canSend else {
            return CommRules.canAsk(status: status) ? .terminal
                : chief ? .opening(who: ChatOpener.Target.chief.name)
                : .later(reason: "\(MessageFieldDesk.short(name)) is \(status)")
        }
        guard let a = answers else {
            return canSend ? .terminal : .none(reason: MessageRoute.elsewhere)
        }
        let agent = a.agent
        let ended = a.category == .abandoned || (!agent.channel
            && (AgentPaneBar.whereabouts(agent) == .gone
                || a.category == .finished && agent.alive != true))
        let note = !agent.askNote.isEmpty ? agent.askNote
            : !agent.interactionNote.isEmpty ? agent.interactionNote
            : agent.tabGone ? MessageRoute.tabGone : ""
        return .of(terminal: canSend, channel: agent.channel, replyVia: agent.replyVia,
                   stopped: a.category == .waiting || a.category == .sleeping,
                   asking: asking,
                   replyReaches: MessageRoute.replyReaches(
                    permission: !permissions.isEmpty,
                    ownWords: ChiefTalkPick.ownWordsQuestion(questions) != nil,
                    shape: ask?.shape),
                   gone: ended, note: note)
    }

    private var field: some View {
        let route = self.route
        return VStack(alignment: .leading, spacing: 0) {
            if case .none = route, answers?.agent.canJump == true {
                LookVerbButton(verb: LookVerb(id: "jump", title: ProcessRow.jumpLabel, role: .outlined,
                                              action: onShowTerminal), size: .small)
                    .padding(.horizontal, 18)
                    .padding(.top, 8)
            }
            MessageField(session: session, name: name, chat: chat, route: route,
                         folder: row?.0.cwd ?? "",
                         working: running, asking: asking,
                         placeholder: MessageFieldDesk.words(
                            chat: chat, name: name, route: route, linkDown: log.linkDown,
                            ownWords: ChiefTalkPick.ownWordsQuestion(questions) != nil),
                         column: chief, pane: paneHeight.rounded(),
                         handle: handle,
                         onInputFocus: onInputFocus,
                         press: press, send: { send($0) }, complete: complete,
                         decide: decide, pick: pick,
                         drafts: FieldDrafts(who: { ChatNames.who($0, client: client) },
                                             open: { ChatNames.open($0, client: client) }))
                .equatable()
        }
    }

    // MARK: clearing

    /// A chat with words in it, typed into its own terminal, can be cleared.
    private func offersClear(_ bubbles: [CommChat.Bubble], _ echoes: [CommChat.Echo]) -> Bool {
        route == .terminal && !(bubbles.isEmpty && echoes.isEmpty)
    }

    private func askToClear() {
        clearAsk = LookAsk(id: "clear-chat", title: CommRules.clearQuestion,
                           detail: "\(MessageFieldDesk.short(name)) forgets what was said here.",
                           act: CommRules.clearVerb, keep: "Cancel",
                           perform: { press(CommRules.clearLine) })
    }

    /// What a line spoken here does: send, answer his open question (the same
    /// press the answer bars make) or keep the words.
    private func decide(_ words: String) -> ChiefTalkDecision {
        ChiefTalkDecision.after(words: words, canAsk: route.sends, questions: questions)
    }

    private func pick(_ index: Int) async -> ActionResult {
        guard let open = ChiefTalkPick.openQuestion(questions), open.options.indices.contains(index)
        else { return ActionResult(ok: false, detail: "That question is no longer open.") }
        AskPresses.shared.drop(session: session)
        return await client.answerQuestion(session, questionId: open.id, index: index)
    }

    /// The lead's tab this chat is, "" for the main one; nil for any other.
    private var leadTab: String? {
        let mission = client.snapshot.mission
        return session == mission.sessionId ? "" : mission.tabs.first { $0.sessionId == session }?.id
    }

    private func follow() async {
        pace.touch()
        while !Task.isCancelled {
            await feed.pull(session, client: client)
            feed.prune(session)
            ChatUnsent.shared.landed(session, turns: log.turns,
                                     taken: Set((feed.echoes[session] ?? []).compactMap(\.turn)),
                                     changed: { feed.addEcho($0, session: session) })
            let waiting = echoes.count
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
                    // The card's request stands first, before a word is read:
                    // it is there while the conversation still loads.
                    if let request = facts.facts.request,
                       CommChat.firstShown(bubbles: bubbles, shown: shown,
                                           heldFrom: reader.heldFrom) == 0 {
                        CardRequestBlock(request: request)
                    }
                    switch MessageFieldDesk.showing(loaded: log.loaded, linkDown: log.linkDown,
                                                    empty: bubbles.isEmpty && echoes.isEmpty) {
                    case .loading:
                        LookLoading(MessageFieldDesk.loadingWords).padding(.top, 40)
                    case .failed:
                        LookFailed(title: MessageFieldDesk.failedTitle,
                                   detail: log.reason.isEmpty ? MessageFieldDesk.failedReason : log.reason,
                                   retry: {
                                       let sid = session
                                       Task { @MainActor in await feed.retry(sid, client: client) }
                                   })
                            .padding(.top, 40)
                    case .empty: empty
                    case .talk: EmptyView()
                    }
                    // Only the newest bubbles are drawn, and none until the
                    // first read has landed: the chat opens on its newest
                    // message instead of scrolling down through each page.
                    let start = CommChat.firstShown(bubbles: bubbles, shown: shown,
                                                    heldFrom: reader.heldFrom)
                    let opening = CommChat.openingId(bubbles, request: facts.facts.request)
                    let _ = reader.drew(from: bubbles.indices.contains(start) ? bubbles[start].id : nil)
                    let edgedId = CommChat.edged(bubbles, baseline: log.baseline)
                    if log.loaded, start > 0 {
                        earlierButton(hidden: start) { showEarlier(bubbles, proxy) }
                    } else if log.loaded, !bubbles.isEmpty, facts.facts.request == nil {
                        Text(MessageFieldDesk.startWords)
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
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
                            bubbleView(CommChat.folded(bubble, opening: opening),
                                       opens: CommChat.opensRun(bubbles, at: start + offset,
                                                                firstShown: start),
                                       edgedId: edgedId,
                                       runEnd: bubble.role == .agent
                                           ? runEnd(bubbles, at: start + offset) : nil,
                                       current: start + offset > lastAsk)
                            .background(bubble.role == .person || bubble.role == .agent
                                ? AnyView(CommRangeMark(id: bubble.id, selection: selection))
                                : AnyView(EmptyView()))
                            .background(CommPlaceMark(keeper: keeper))
                            .accessibilityFocused($heard, equals: bubble.id)
                            .spokenHere(bubble.role == .person || bubble.role == .agent
                                ? ChatSpokenTime.words(bubble.ts) : "")
                            .id(bubble.id)
                            if bubble.role == .person,
                               let change = changes[bubble.id],
                               CommChat.normalised(bubble.text) == CommChat.normalised(change.arrived) {
                                CommChangedRow(
                                    change: change, chat: session,
                                    canSend: canResend,
                                    resend: { resend(change) },
                                    keep: {
                                        feed.countChanged("kept", id: change.id, typed: change.typed)
                                        feed.keepChanged(change.id, session: session)
                                    })
                            }
                            if bubble.role == .agent, let receipt = receipts[bubble.id],
                               !(open && bubble.id > lastAskId) {
                                CommReceiptRow(text: receipt)
                            }
                        }
                    }
                    ForEach(echoes) { echoView($0).spokenHere(ChatSpokenTime.words($0.sentAt)) }
                    Group {
                        if running {
                            CommWorkingRow(name: name, face: face, step: feed.liveStep(session),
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
                    // The foot is the column's own edge, so following rests
                    // exactly at the end.
                    Color.clear.frame(height: Self.edge).id(Self.foot)
                        .onAppear { reader.reached() }
                        .onDisappear {
                            // On macOS 15 the scroll geometry says where the
                            // reader is (`CommFollowsBottom`); a growing last
                            // answer pushing the foot out is not scrolling away.
                            if #unavailable(macOS 15) { reader.left() }
                        }
                }
                .padding(.horizontal, side)
                .padding(.top, Self.edge)
                .frame(maxWidth: ChatColumn.width + 2 * side)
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
                                        unseen: reader.unseenBinding, keeper: keeper,
                                        jumping: { reader.jumping }) {
                if !ChatStackKind.lazy, keeper.followEnd() { return }
                withTransaction(Transaction(animation: nil)) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
            })
            .onAppear {
                bindSelection()
                keeper.reading = { [reader] in !reader.atBottom }
                proxy.scrollTo(Self.foot, anchor: .bottom)
                reader.snapToFoot = { [weak reader] in
                    // The jump reads the end on every step by itself.
                    guard reader?.jumping != true else { return }
                    if !ChatStackKind.lazy, keeper.followEnd() { return }
                    withTransaction(Transaction(animation: nil)) {
                        proxy.scrollTo(Self.foot, anchor: .bottom)
                    }
                }
                reader.jump = { via in jump(proxy, via: via) }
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
                received = []
                jumper.cancel()
                keeper.release()
                reader.reached()
                proxy.scrollTo(Self.foot, anchor: .bottom)
            }
            .onChange(of: bubbles.last?.lastSeq) { old, new in
                guard new != old, log.loaded else { return }
                if old == nil {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                } else if reader.jumping {
                    // On its way to the end, wherever that is now.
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
                guard reader.atBottom, !reader.jumping else { return jump(proxy) }
                keeper.release()
                Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
            }
            .onChange(of: running) { _, _ in
                if reader.atBottom { reader.snapToFoot?() }
            }
        }
    }

    /// To the newest message (`docs/comm-composer.md`, *Jump to the newest*):
    /// the button's and the key's press, counted, and the person's own message
    /// sent while they were scrolled up.
    private func jump(_ proxy: ScrollViewProxy, via: String? = nil) {
        guard !reader.jumping else { return }
        guard let scroll = keeper.scroll else {
            reader.reached()
            reader.snapToFoot?()
            return
        }
        if let via {
            PanelAnalytics.track("comm_newest_pressed", [
                "surface": "mac", "via": via, "distance": ChatJumper.distance(scroll),
                "kind": CommChat.newestKind(unseen: reader.unseen, needsOK: false),
            ])
        }
        keeper.release()
        reader.jumping = true
        reader.reached()
        jumper.go(in: scroll, reduced: reduceMotion) {
            // The lazy column has not laid its end out: go there first.
            if ChatStackKind.lazy {
                withTransaction(Transaction(animation: nil)) {
                    proxy.scrollTo(Self.foot, anchor: .bottom)
                }
            }
            scroll.window?.contentView?.layoutSubtreeIfNeeded()
        } ended: { landed in
            reader.jumping = false
            guard landed else {
                if ChatJumper.end(scroll) - Double(scroll.contentView.bounds.origin.y)
                    > CommChat.bottomSlack { reader.left() }
                return
            }
            if ChatStackKind.lazy { reader.snapToFoot?() }
            if via != nil { heard = feed.bubbles(session).last?.id }
        }
    }

    /// The Mac's reason there is nothing to read, "" where it is only that
    /// the transcript is not written yet.
    private var emptyReason: String {
        log.reason == CommChat.noTranscriptYet ? "" : log.reason
    }

    private var emptyTitle: String {
        MessageFieldDesk.emptyTitle(chat: chat, name: name, running: running,
                                    asking: !permissions.isEmpty || !questions.isEmpty,
                                    steps: feed.liveStep(session).count,
                                    carded: facts.facts.request != nil)
    }

    /// Nothing said yet. Under a card's request, one quiet line and not even
    /// that while the working row speaks; else whose chat it is and how to
    /// begin.
    @ViewBuilder private var empty: some View {
        if facts.facts.request != nil {
            if !running {
                Text(emptyTitle)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            if !emptyReason.isEmpty {
                Text(emptyReason)
                    .lookFont(.body)
                    .foregroundStyle(Look.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        } else {
            introduction
        }
    }

    private var introduction: some View {
        let starters = MessageFieldDesk.starters(chat: chat, route: route)
        return VStack(spacing: 8) {
            LookFace(slug: face, state: .quiet, size: 56)
                .padding(.bottom, 4)
            Text(emptyTitle)
                .lookFont(.lead)
                .foregroundStyle(Look.text)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            Text(emptyReason.isEmpty
                 ? MessageFieldDesk.emptyWords(chat: chat, name: name,
                                               started: row?.0.startedAt ?? 0,
                                               starters: !starters.isEmpty)
                 : emptyReason)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
                .fixedSize(horizontal: false, vertical: true)
            if !starters.isEmpty {
                VStack(spacing: 4) {
                    ForEach(starters, id: \.key) { starter($0) }
                }
                .padding(.top, 12)
            }
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: 420)
        .padding(.top, 40)
        .frame(maxWidth: .infinity)
    }

    private func starter(_ phrase: MessageFieldDesk.Phrase) -> some View {
        let shape = RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
        return Button { handle.phrase(phrase.key) } label: {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 1) {
                    Text(phrase.label).lookFont(.body, .semibold).foregroundStyle(Look.text)
                    Text(phrase.about).lookFont(.detail).foregroundStyle(Look.muted)
                }
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Image(systemName: "arrow.up")
                    .accessibilityHidden(true)
                    .foregroundStyle(Look.muted)
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .background(shape.fill(Look.card))
        }
        .buttonStyle(LookBareStyle(shape: shape))
        .accessibilityLabel("\(phrase.label). \(phrase.about)")
    }

    /// The Claude app's shape: the person's words in a soft bubble on the
    /// right; the agent's as plain text across the column, a little apart
    /// where a run of its turns begins (`CommChat.opensRun`).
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
                Label(stub, systemImage: "arrow.down")
                    .lookFont(.detail)
                    .foregroundStyle(Look.muted)
                    .labelStyle(.titleAndIcon)
                    .lineLimit(1)
                    .truncationMode(.tail)
                .padding(.top, opens ? 8 : 0)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("\(name): \(stub)")
            } else {
            VStack(alignment: .leading, spacing: 4) {
                VStack(alignment: .leading, spacing: 6) {
                    if let shape = bubble.shape {
                        // The card keeps the reply's own wrapper; a report's
                        // words are drawn below it as any reply's are.
                        cardView(bubble, shape: shape, prose: shape.kind == .report
                            ? AnyView(agentProse(bubble, edgedId: edgedId, current: current))
                            : nil)
                    } else if received.contains(bubble.id) {
                        receivedWords(bubble)
                    } else {
                        agentProse(bubble, edgedId: edgedId, current: current)
                    }
                }
                .modifier(CommSpoken(label: "\(name): \(CommChat.named(bubble.text, names: bubble.names, titles: titles(for: bubble.names), full: true))",
                                     combine: bubble.shape == nil))
                .modifier(messageActions(bubble))
                if !bubble.files.isEmpty {
                    CommSentFiles(files: bubble.files)
                }
                // Outside `measuredOnce` and the combined element: the copy
                // is found after the words were measured.
                PageCopyRow(text: bubble.text, root: row?.0.cwd ?? "",
                            place: .chat, client: client)
                if let run = runEnd, let markdown = run.markdown {
                    CommCopyRow(endId: run.id, ts: bubble.ts, markdown: markdown, hover: hover,
                                copied: copied)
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
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
        }
    }

    private func messageActions(_ bubble: CommChat.Bubble) -> ChatMessageActions {
        ChatMessageActions(rows: ChatMenuRow.rows(quotes: handle.drop != nil,
                                                  received: received.contains(bubble.id))) {
            choose($0, bubble.id)
        }
    }

    /// A message exactly as Dark Army got it: no markdown, no names for codes.
    private func receivedWords(_ bubble: CommChat.Bubble) -> some View {
        ChatProseView(source: bubble.text, base: 12, plain: true,
                      messageId: bubble.id, selection: selection)
            .equatable()
            .foregroundStyle(Look.muted)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                .fill(Look.raised))
    }

    private var personShape: UnevenRoundedRectangle {
        UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: 16,
                               bottomTrailingRadius: 5, topTrailingRadius: 16, style: .continuous)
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
                ask: { [client] id in
                    ChatCardEnv.ask(id, among: client.snapshot.mission.chiefAsks)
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
            prose: prose,
            raw: received.contains(bubble.id),
            toggleRaw: { choose(.received, bubble.id) })
        .contextMenu {
            ForEach(selection.rows(bubble.id), id: \.self) { row in
                Button(row.title) { choose(row, bubble.id) }
            }
        }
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
                        .lookFont(.fine, .semibold)
                    Text(CommChat.foldLine(fold))
                        .lookFont(.detail)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                }
                .foregroundStyle(Look.muted)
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
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(sent.words.isEmpty
                        ? SentPictures.spoken(pictures: files.count, words: "") : "")
            }
            if received.contains(bubble.id) {
                receivedWords(bubble).modifier(messageActions(bubble))
            } else if let label {
                // One of the Chief Agent's buttons: the chat shows its name,
                // the full words went to him (`CommRules.chipLabel`).
                ChatShare(most: CommChatLook.personShare) {
                    Text(label)
                        .lookFont(.body, .semibold)
                        .foregroundStyle(Look.accent)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(personShape.fill(Look.accentSoft))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("You pressed \(label)")
                .modifier(messageActions(bubble))
            } else if !sent.words.isEmpty {
                ChatShare(most: CommChatLook.personShare) {
                    ChatProseView(source: sent.words, base: 13, plain: true,
                                  messageId: bubble.id, selection: selection,
                                  names: bubble.names, titles: titles(for: bubble.names),
                                  onOpenCard: { openName($0, kind: "message") }, hugs: true)
                        .equatable()
                        .measuredOnce("hugs|" + ChatProse.measureKey(sent.words, bubble.names,
                                                                     titles(for: bubble.names)))
                        .foregroundStyle(Look.text)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                        .background(personShape.fill(Look.accentSoft))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel(files.isEmpty ? "You: \(spoken)"
                    : SentPictures.spoken(pictures: files.count, words: spoken))
                .modifier(messageActions(bubble))
            }
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .overlay(alignment: .bottomLeading) {
            CommSentRow(id: bubble.id, ts: bubble.ts, words: spoken, hover: hover, copied: copied)
        }
        .onHover { hover.set(bubble.id, row: bubble.id, inside: $0) }
    }

    private func echoView(_ echo: CommChat.Echo) -> some View {
        let pressed = CommRules.chipLabel(for: echo.text)
        let sent = pressed == nil ? CommSentMemo.split(echo.text)
            : SentPictures.Split(words: echo.text, pictures: [])
        let shown = pressed ?? sent.words
        return ChatShare(most: CommChatLook.personShare) {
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
                        .lookFont(.body, pressed == nil ? nil : .semibold)
                        .foregroundStyle(pressed == nil ? Look.text : Look.accent)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, pressed == nil ? 14 : 10)
                        .padding(.vertical, pressed == nil ? 9 : 6)
                        .background(personShape.fill(Look.accentSoft))
                }
                Text(echo.taken ? CommChat.takenMark : CommChat.sendingMark)
                    .lookFont(.fine)
                    .foregroundStyle(Look.muted)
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
        LookVerbButton(verb: LookVerb(id: "earlier", title: CommChat.earlierLabel(hidden: hidden),
                                      role: .outlined, action: action), size: .small)
        .frame(maxWidth: .infinity)
        .padding(.bottom, 4)
        .accessibilityHint("\(hidden) earlier messages are hidden")
    }

    // MARK: the ask

    /// The open question, read as every other place reads it. The pane does
    /// not observe the snapshot: `facts` redraws it when an ask moves.
    private var ask: Ask? {
        guard !permissions.isEmpty || !questions.isEmpty else { return nil }
        return AskModel.ask(session: session, in: client.snapshot)
    }

    /// The question and, in an agent's own chat, its verbs. A standing chat
    /// (the Chief Agent's, Lead Agents') never closes: answers only.
    private func answerBars(_ a: CommAnswers) -> some View {
        let ask = self.ask
        let standing = CommAskStub.answersOnly(standing: chief || isMission)
        return VStack(alignment: .leading, spacing: 8) {
            if let ask {
                ChatAskQuestion(handle: handle, ask: ask,
                                parts: AgentAskView.parts(of: a.agent, ask: ask),
                                ownWords: route.sends
                                    && ChiefTalkPick.ownWordsQuestion(questions) != nil,
                                jump: a.agent.canJump || standing ? onShowTerminal : nil,
                                onHold: onAskHold)
            }
            AgentAskNotes(agent: a.agent, ask: ask, prompt: a.prompt)
            if standing {
                AgentRefusal(agent: a.agent, ask: ask, actions: a.actions)
            } else {
                AgentVerbBars(agent: a.agent, category: a.category, prompt: a.prompt,
                              actions: a.actions, client: client, place: .chat)
                    .equatable()
            }
        }
    }

    /// What the bar holds: the question with its answers (or the plain ask),
    /// then the terminal route.
    @ViewBuilder
    private var askDockContent: some View {
        VStack(alignment: .leading, spacing: 8) {
            if ask == nil || answers == nil {
                Text(askLead)
                    .lookFont(.body, .semibold)
                    .foregroundStyle(Look.text)
            }
            if let answers {
                answerBars(answers)
                if ask?.answerableHere == true,
                   answers.agent.canJump || CommAskStub.answersOnly(standing: chief || isMission) {
                    toTerminal
                }
            } else {
                ForEach(permissions) { prompt in
                    Text("Wants to run \(prompt.toolName)\(prompt.detail.isEmpty ? "" : ": \(prompt.detail)")")
                        .lookFont(.body)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(Array(questions.enumerated()), id: \.offset) { _, question in
                    Text(question.text)
                        .lookFont(.strong)
                        .foregroundStyle(Look.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !question.options.isEmpty {
                        Text(question.options.map { "· \($0)" }.joined(separator: "   "))
                            .lookFont(.detail)
                            .foregroundStyle(Look.muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                toTerminal
            }
        }
    }

    private var toTerminal: some View {
        LookVerbButton(verb: LookVerb(id: "terminal", title: "Answer in the terminal", role: .quiet,
                                      spoken: "Answer in the terminal, where an answer that is not on the list can be typed",
                                      action: onShowTerminal), size: .small)
    }

    // MARK: the composer

    private var isMission: Bool { name == CommChat.title }
    /// The ask card's lead names whoever is asking: a card run's chat is not
    /// Lead Agents, and its card said so before this.
    private var askLead: String { isMission ? CommChat.askLead : "\(name) is waiting on you" }

    /// What the `/` and `@` popover lists, from the daemon's own record of
    /// this session's folder (`DaemonClient.commComplete`).
    private func complete(_ kind: String, _ q: String) async -> [CommCompletionItem] {
        await client.commComplete(session: session, kind: kind, q: q)
    }

    /// A chip: Stop is the Escape key, every other chip a line.
    private func press(_ question: String) {
        guard CommRules.isKey(question) else { _ = send(question, ownWords: false); return }
        guard route == .terminal, !session.isEmpty else { return }
        let sid = session
        PanelAnalytics.track("comm_stop_pressed", ["surface": "mac"])
        Task { @MainActor in
            _ = await client.terminalBytes(session: sid, data: Data(question.utf8))
        }
    }

    /// The field's own way out, but never into an open question.
    private var canResend: Bool { route.sends && !asking }

    /// The typed words again, said to be the right ones. The mark stays
    /// until a turn holds them, so a refused send keeps it.
    private func resend(_ change: CommChat.Changed) {
        // A quick second press finds the first one written down.
        guard ChatUnsent.shared.canResend(change, chat: session, sends: canResend) else { return }
        if send(CommChat.resendLine(change.typed, limit: CommRules.maxChars), ownWords: false) {
            feed.countChanged("resent", id: change.id, typed: change.typed)
        }
    }

    /// One line through the text route: written down (`ChatUnsent`), then
    /// shown as a bubble marked *sending*, then *sent*, until the journal
    /// records it. Answers whether the field may let go of the words.
    @discardableResult
    private func send(_ text: String, ownWords: Bool = true) -> Bool {
        // A picture's `[image-N]` goes out as its path (`CommImageRefs`).
        let expanded = CommImageRefs.expand(text, scope: session)
        let line = CommRules.message(from: expanded)
        let route = self.route
        guard !line.isEmpty, route.sends, !session.isEmpty else { return false }
        // Over the cap is refused in words, never clamped (the picture
        // paths an `[image-N]` expands to count), and the field keeps it.
        let tooLong = { handle.say(CommRules.overCapLine(length: CommRules.length(of: expanded))) }
        guard !CommRules.isOverCap(expanded) else { tooLong(); return false }
        let pictures = CommImageRefs.paths(in: text, scope: session)
        if case .opening = route {
            let held = ChatOpener.shared.hold(line, pictures: pictures, phrase: !ownWords,
                                              chat: session, target: .chief, transport: client)
            if !held { tooLong() }
            return held
        }
        PanelAnalytics.track("comm_message_sent", [
            "surface": "mac",
            "target": isMission ? "mission" : "agent",
            "chars_bucket": CommRules.charsBucket(CommRules.length(of: expanded))])
        // His open single pick-one question: the line answers it in the
        // person's own words instead of being typed (the daemon refuses a
        // typed line while a question is open). A pasted picture keeps the
        // typed route, which the daemon refuses in words, and so does a
        // pressed line ("/clear", a chip), which is no answer.
        let own = ownWords && expanded == text && !CommRules.line(from: expanded).isEmpty
            ? ChiefTalkPick.ownWordsQuestion(questions) : nil
        let record = ChatUnsent.Record(text: line, pictures: pictures,
                                       question: (own ?? questions.first)?.id ?? "",
                                       answers: own != nil, phrase: !ownWords)
        ChatUnsent.shared.add(record, chat: session)
        feed.addEcho(CommChat.Echo(id: record.id, text: line, sentAt: record.at), session: session)
        deliver(record, again: false)
        return true
    }

    /// The write itself, by the route of the moment.
    private func deliver(_ record: ChatUnsent.Record, again: Bool) {
        pace.touch()
        let sid = session, route = self.route
        // Words that answer an open question drop an answer still held here.
        if record.answers || route != .terminal { AskPresses.shared.drop(session: sid) }
        Task { @MainActor in
            await ChatUnsent.shared.send(record, again: again, session: sid, feed: feed) {
                if record.answers {
                    return await client.answerQuestionInOwnWords(
                        sid, questionId: record.question, text: CommRules.line(from: record.text))
                }
                if case .reply = route, let answers {
                    return await answers.actions.sendReply(answers.agent, text: record.text,
                                                           client: client)
                }
                return await client.terminalInput(session: sid, text: record.text)
            }
            await feed.pull(sid, client: client)
        }
    }

    /// Whether a message not sent may go out again as it is: an answer only
    /// while its question is still the open one, and no other words where
    /// they would become an answer.
    private func canRetry(_ record: ChatUnsent.Record) -> Bool {
        guard route.sends else { return false }
        if record.answers { return ChiefTalkPick.ownWordsQuestion(questions)?.id == record.question }
        guard case .reply = route, asking else { return true }
        return !record.question.isEmpty && questions.first?.id == record.question
    }

    private func retry(_ record: ChatUnsent.Record) {
        guard canRetry(record) else { return }
        if case .opening = route {
            ChatOpener.shared.again(record.id, chat: session, target: .chief, transport: client)
        } else if let claimed = ChatUnsent.shared.claim(record.id) {
            deliver(claimed, again: true)
        }
    }
}

// MARK: a message that arrived changed

/// Under the bubble that recorded it: the mark, the two versions with the
/// moved words lit, and the two ways on.
struct CommChangedRow: View {
    let change: CommChat.Changed
    let chat: String
    let canSend: Bool
    let resend: () -> Void
    let keep: () -> Void
    /// The same words above the field already have their own way out.
    @ObservedObject private var store = ChatUnsent.shared
    @State private var open = false
    @Environment(\.self) private var surroundings

    var body: some View {
        ChatShare(most: CommChatLook.personShare) {
            VStack(alignment: .trailing, spacing: 6) {
                head
                if open {
                    let marks = CommChat.wordMarks(typed: change.typed, arrived: change.arrived)
                    version(CommChat.typedTitle, marks.typed)
                    version(CommChat.receivedTitle, marks.arrived)
                    AdaptiveRow {
                        LookVerbButton(verb: LookVerb(id: "resend", title: CommChat.resendTitle,
                                                      role: .outlined, action: resend), size: .small)
                            .disabled(!store.canResend(change, chat: chat, sends: canSend))
                        LookVerbButton(verb: LookVerb(id: "keep", title: CommChat.keepTitle,
                                                      role: .plain, action: keep), size: .small)
                    }
                }
            }
        }
    }

    private var head: some View {
        Button { open.toggle() } label: {
            HStack(spacing: 6) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundStyle(Look.warning)
                Text(CommChat.changedMark)
                    .foregroundStyle(Look.text)
                Image(systemName: open ? "chevron.down" : "chevron.right")
                    .foregroundStyle(Look.muted)
            }
            .lookFont(.detail)
            .frame(minHeight: 24)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .clickable()
        .accessibilityLabel("Your message \(CommChat.changedMark), "
                            + (open ? "both versions shown" : "show both versions"))
    }

    private func version(_ title: String, _ words: [CommChat.WordMark]) -> some View {
        var line = AttributedString()
        for word in words {
            var part = AttributedString(word.word)
            if word.moved {
                part.foregroundColor = Look.warning.color(in: surroundings)
                part.underlineStyle = .single
            }
            line.append(part)
            line.append(AttributedString(" "))
        }
        return VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .lookFont(.fine, .semibold)
                .foregroundStyle(Look.muted)
            Text(line)
                .lookFont(.body)
                .foregroundStyle(Look.text)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
            .fill(Look.card))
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

// MARK: where the reader is

/// Where the reader is in the conversation and how many messages arrived
/// below them. The pane holds it without observing it, so leaving or
/// reaching the bottom while scrolling re-runs no conversation; only
/// the line above the bar watches it (`ChatFootLine`).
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
    /// The chat is on its way to the newest message: what its geometry says
    /// meanwhile is not the reader's doing.
    var jumping = false
    /// Go to the newest message, pressed by `button` or `key` (set by the
    /// pane's scroll reader).
    var jump: ((_ via: String) -> Void)?
    /// Scroll to the newest message without animation (the dock's height moved).
    var snapToFoot: (() -> Void)?

    func reached() {
        if !atBottom { atBottom = true }
        if unseen != 0 { unseen = 0 }
    }

    func left() {
        if atBottom, !jumping { atBottom = false }
    }

    func press(via: String) {
        guard !atBottom, !jumping else { return }
        jump?(via)
    }

    var atBottomBinding: Binding<Bool> {
        Binding(get: { self.atBottom }, set: { if $0 != self.atBottom { self.atBottom = $0 } })
    }

    var unseenBinding: Binding<Int> {
        Binding(get: { self.unseen }, set: { if $0 != self.unseen { self.unseen = $0 } })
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

/// Which of its two columns the chat draws.
enum ChatStackKind {
    #if DEBUG
    /// Tests: the column of a Mac before macOS 15.
    @MainActor static var lazyForTests = false
    #endif

    @MainActor static var lazy: Bool {
        #if DEBUG
        if lazyForTests { return true }
        #endif
        if #available(macOS 15, *) { return false }
        return true
    }
}

private struct CommChatStack<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        if !ChatStackKind.lazy {
            VStack(alignment: .leading, spacing: 10) { content }
        } else {
            LazyVStack(alignment: .leading, spacing: 10) { content }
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
            && (l.askChief == nil) == (r.askChief == nil)
            && (l.end == nil) == (r.end == nil)
            && l.answers == r.answers
            && l.showsAskDock == r.showsAskDock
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
