import SwiftUI
import UIKit

/// The Comm tab's chat (5 Dec 2026, `CommChat`): Lead Agents'
/// conversation as bubbles — the person on the right, Lead Agents on the
/// left, tool runs folded into one quiet line. The phone **always** draws it;
/// the emulator is no longer mounted on Comm. The words are the session's
/// journal on the one watched conversation (`watchConversation`,
/// `catchUpConversation`), followed about every second while Lead Agents
/// works or a sent message waits — at home through `followConversationOnce`,
/// away through the Mac's pushed picture (`tookPush`), never a faster relay
/// loop. A new answer arrives whole — a 150 ms fade, selectable from the
/// first frame, a green edge on the newest for two seconds; the history the
/// tab opens onto is simply there. A
/// question or a permission ask is answered with `AnswerBox`'s buttons right
/// under the turns. The composer and every write stay `CommView`'s.
struct CommChatView: View {
    @Environment(\.phoneSheets) private var sheets
    /// A pressed card the board no longer holds and the Mac did not answer for.
    @State private var cardUnread = false

    @ObservedObject var client: PhoneClient
    /// The Lead Agents session this tab shows: main, or an extra tab's.
    let session: String
    /// Whether the Comm tab is the one showing: the watch follows it.
    let selected: Bool
    /// `CommRules.status`'s word for this session.
    let status: String
    /// What the person sent that the journal has not recorded yet.
    let echoes: [CommChat.Echo]
    /// Messages the journal has not recorded yet (`ChatOutgoing`), with the
    /// two presses a message that did not go offers.
    var outgoing: [ChatOutgoing.Bubble] = []
    /// Messages recorded with their words in another order, and the send
    /// that puts the typed words again.
    var changed: [CommChat.Changed] = []
    var resend: (CommChat.Changed) -> Void = { _ in }
    /// The ones the person said were fine (record ids, never words).
    @State private var keptChanged = ChatChangedKept.all()
    var retry: (String) -> Void = { _ in }
    var edit: (String) -> Void = { _ in }
    /// Whose chat this is: Lead Agents by default; an agent's sheet
    /// passes "nickname · provider".
    var name: String = CommChat.title
    /// The word under a message the Mac took but the journal has not shown.
    var takenMark: String = CommChat.takenMark
    /// The keyboard is up over this chat: it scrolls to the foot.
    var typing: Bool = false
    /// Tests: stands in for the client's "checking with the Mac" state.
    var checking: Bool? = nil
    /// The screen draws what asks the person in the field's place and the
    /// working sign over it (the Chief's and a lead's chat). False, the
    /// agent sheet: its own dock, permission card and working line.
    var asksInField: Bool = false
    /// The agent sheet's chat asks in the field's place and still names the
    /// step under way.
    var showsStep: Bool = false
    /// The chat's reply size: the body type, growing with the person's text.
    @ScaledMetric(relativeTo: .body) private var replyBase: CGFloat = 17
    /// Whose message field folds the bar into the strip over this chat.
    var chromeOwner: String = ""
    /// The empty chat's own page.
    var emptyPage: AnyView? = nil
    /// *Edit and send again* on the person's own message.
    var reuse: (String) -> Void = { _ in }
    /// The working sign, drawn on the jump's line.
    var beside: AnyView?

    private var isMission: Bool { name == CommChat.title }

    /// The chat's working-out (bubbles, receipts and the rest), counted for
    /// the tests: one set per new message.
    nonisolated(unsafe) static fileprivate(set) var worked = 0
    /// One per message row drawn, counted for the tests.
    nonisolated(unsafe) static var rowsDrawn = 0
    /// One per wake of a clock in the chat's files, counted for the tests.
    nonisolated(unsafe) static var ticks = 0
    static func tick() { ticks += 1 }

    @State private var baseline = -1
    /// The session whose catch-up has returned in this appearance: until
    /// then nothing held is called history.
    @State private var fetched = ""
    /// Stepped each time the reader looks away, so a catch-up begun before
    /// that cannot call this appearance's history.
    @State private var looks = 0
    @State private var arrived: [Int: Date] = [:]
    /// A send or the tab's focus read the page every second for
    /// `CommChat.burstWindow` seconds even when nothing runs.
    @State private var burst = false
    /// Stepped by every send and every take: the window's timer restarts on
    /// each, so a send during a burst gets its own full window.
    @State private var burstToken = 0
    @State private var openHelpers: Set<String> = []
    /// Folded lines of Dark Army's own the person opened. View state only.
    @State private var unfolded: Set<Int> = []
    @State private var atBottom = true
    @State private var unseen = 0
    /// The held window and the held place while scrolled up: plain
    /// references, so setting them redraws nothing.
    @State private var held = ChatHold()
    /// The turns, bubbles, names and receipts, held until the conversation
    /// changes; a plain reference, written while drawing.
    @State private var reading = ChatReading()
    @State private var keeper = ChatPlaceKeeper()
    /// How many of the newest bubbles are drawn (`CommChat.shownAtFirst`);
    /// *Show earlier* adds `CommChat.shownPerPress`.
    @State private var shown = CommChat.shownAtFirst
    /// The bubble whose time a tap is showing, for `CommChat.timeHold` seconds.
    @State private var timeShown: Int?
    @State private var timeStamp = 0
    /// An earlier page was drawn by scrolling and the place-keeping scroll
    /// has not yet settled: no second page loads until it has.
    @State private var loadingEarlier = false
    /// The first read has not landed in `loadStallSeconds`.
    @State private var loadStalled = false
    /// Stepped by Try again: restarts the 20 s clock even when nothing else
    /// about the page changed.
    @State private var loadTry = 0
    private static let loadStallSeconds: UInt64 = 20
    /// A thumbnail's picture, full screen over the chat (`PicturePopup`).
    @State private var picture: PicturePick?
    /// The question dock (`CommChat.askDockShows`): a fixed box under the
    /// scroll that holds its height from one question to the next, so the
    /// messages above never jump (21 Dec 2026). View-local state.
    @State private var dockShown = false
    @State private var dockMeasured: Double = 0
    @State private var dockHeld: Double = 0
    @State private var dockClearedAt: Double?
    @State private var chatHeight: Double = 0
    @State private var chatWidth: Double = 0
    /// "Copied", for a moment after a copy.
    @State private var copied = false
    @ObservedObject private var chrome = ChatChrome.shared
    /// What a row's presses do, given again on every pass (`ChatRowDoors`).
    @State private var doors = ChatRowDoors()
    /// Settings a row draws from that SwiftUI cannot see it read
    /// (`Theme.mono` asks `UIFontMetrics` itself): part of each row's facts.
    @Environment(\.dynamicTypeSize) private var textSize
    @Environment(\.colorScheme) private var scheme
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.legibilityWeight) private var boldText
    @Environment(\.locale) private var locale
    @Environment(\.calendar) private var calendar
    @Environment(\.timeZone) private var timeZone
    @Environment(\.scenePhase) private var scenePhase

    static let failedTitle = "This chat did not load"
    static let failedSafe = "Your messages are safe there."
    static let copiedWord = "Copied"
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let foot = "commchat.foot"

    private var row: (Agent, String)? { client.snapshot.agents.row(session: session) }
    private var running: Bool { row?.1 == "running" }
    private var stopped: Bool { row.map { $0.1 != "running" } ?? true }
    /// The speaker's live subagents, each drawn as its own working line.
    private var helpers: [CommChat.Helper] {
        (row?.0.subagentRows ?? []).map {
            CommChat.Helper(id: $0.agentId, kind: $0.subagentType,
                            work: CommChat.named($0.description, names: allNames,
                                                 titles: titles(for: allNames), full: true),
                            model: $0.model, activity: $0.activity, depth: $0.depth,
                            card: $0.cardTitle)
        }
    }
    private var turns: [ConversationTurn] { client.conversationCache.turns(session) }

    private var conversation: CachedConversation? { client.conversationCache.conversations[session] }

    private var chatTurns: [CommChat.Turn] { reading.chatTurns(session, conversation) }

    private var allNames: [CommChat.NameRef] { reading.allNames(session, conversation) }

    /// The phone's own title for each card the names point at.
    private func titles(for names: [CommChat.NameRef]) -> [String: String] {
        var out: [String: String] = [:]
        for name in names {
            if let card = client.boardCard(id: name.id) { out[card.id] = card.title }
        }
        return out
    }

    private var bubbles: [CommChat.Bubble] { reading.bubbles(session, conversation) }
    /// Each finished exchange's receipt, by its last reply's `seq`
    /// (`CommChat.receipts`); the newest waits while the agent or any
    /// helper it started still runs (`CommChat.exchangeOpen`).
    private var receipts: [Int: String] {
        reading.receipts(session, conversation,
                         open: CommChat.exchangeOpen(running: running,
                                                     helpers: helpers.count))
    }

    private var waiting: Int {
        echoes.filter { $0.refusal.isEmpty }.count
            + outgoing.filter { $0.shape == .sending || $0.shape == .sent }.count
    }
    private var nothingSent: Bool { echoes.isEmpty && outgoing.isEmpty }

    private var following: Bool { selected && (running || waiting > 0 || burst) }

    /// The welcome waits for the journal: until the cursor has reached the
    /// Mac's last turn (or the Mac says why there is none) an empty page is
    /// "not read yet", never "nothing said".
    private var settled: Bool {
        caughtUp || conversationUnsupportedOrUnavailable
    }

    private var conversationUnsupportedOrUnavailable: Bool {
        client.conversationUnsupported
            || !(client.conversationUnavailable[session] ?? "").isEmpty
    }

    /// Caught up: the cursor reached the Mac's last turn.
    private var caughtUp: Bool {
        guard let held = client.conversationCache.conversations[session] else { return false }
        return held.nextSeq >= held.total
    }

    private var ask: String {
        AgentSheetLead.questionText((row?.0.questionList ?? []).map(\.text))
    }

    /// What the card that started this run asked: the one a card start
    /// stamped, else the one bound to the session. A row with no stamp names a
    /// card only where the provider stamps none (Codex, Grok): a Claude
    /// session without one may be the person's own.
    private var request: CommChat.CardRequest? {
        guard let agent = row?.0 else { return nil }
        let card: BoardCard?
        if agent.originBy.hasPrefix("card-") {
            card = client.boardCard(id: agent.originCard) ?? client.boardCard(forSession: session)
        } else if agent.originBy.isEmpty, agent.provider != "claude" {
            card = client.boardCard(forSession: session)
        } else {
            card = nil
        }
        guard let card else { return nil }
        return CommChat.cardRequest(title: card.title, summary: card.summary,
                                    cardKind: card.kind, originBy: agent.originBy,
                                    refining: card.isRefining)
    }

    /// The card's own words at the top of its chat, never a bubble of the
    /// person's.
    private func requestBlock(_ request: CommChat.CardRequest) -> some View {
        var spoken = ["From the card"]
        if request.heading != spoken[0] { spoken.append(request.heading) }
        spoken.append(request.title)
        if !request.words.isEmpty { spoken.append(request.words) }
        return VStack(alignment: .leading, spacing: 3) {
            Text(request.heading)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.dim)
            Text(request.title)
                .font(Theme.Text.body.mono(.semibold))
                .foregroundStyle(ChatInk.text)
            if !request.words.isEmpty {
                Text(request.words)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(ChatInk.dim)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken.joined(separator: ". "))
    }

    /// An empty chat in words (`CommChat.quietTitle`).
    private var quiet: String {
        CommChat.quietTitle(name: name, running: running,
                            asking: !(row?.0.questionList ?? []).isEmpty
                                || client.snapshot.permissions.contains { $0.sessionId == session },
                            steps: CommChat.liveStep(chatTurns).count,
                            carded: request != nil)
    }

    var body: some View {
        // With no actions of its own the alert draws the system's OK.
        page.picturePopup($picture, client: client)
            .alert(CommChat.cardUnreadLine, isPresented: $cardUnread) {}
            // The caret, the live dot and "Checking with the Mac" rest
            // while this chat cannot be seen.
            .environment(\.agentChatterRunning, selected && scenePhase == .active)
    }

    private var page: some View {
        ScrollViewReader { proxy in
            VStack(spacing: 0) {
            refreshLine
            ScrollView {
                ChatStack {
                    let all = bubbles
                    let start = CommChat.firstShown(bubbles: all, shown: shown,
                                                    heldFrom: held.from)
                    // The card's request stands first, before a word is read.
                    let asked = request
                    let opening = CommChat.openingId(all, request: asked)
                    if let asked, start == 0 { requestBlock(asked) }
                    if bubbles.isEmpty, nothingSent {
                        if asksInField {
                            if let reason = failure { failedPage(reason) }
                            else if !settled { loadingShapes }
                            else if let emptyPage { emptyPage }
                            else { empty }
                        } else if let reason = failure { loadingRow(reason) }
                        else if settled { empty } else { waitingRow }
                    }
                    // Only the newest bubbles are drawn: a long chat held
                    // whole made the phone slow and hungry.
                    let _ = held.drew(from: all.indices.contains(start) ? all[start].id : nil)
                    let edgedId = CommChat.edged(all, baseline: baseline)
                    let shownReceipts = receipts
                    let _ = giveDoors(all)
                    let runs = reading.runs(session, conversation)
                    let revision = reading.revision(session, conversation)
                    let nickname = row?.0.nickname ?? ""
                    if start > 0 {
                        // The button is the manual way; it also loads by
                        // itself when the reader scrolls up to it
                        // (`ChatLoadsAtTop`; before iOS 18 the lazy stack
                        // building it, which it does only then).
                        earlierButton(hidden: start) { showEarlier(all, proxy) }
                            .onAppear {
                                // One page per scroll: the next button is
                                // built the moment this page lands, and the
                                // place-keeping scroll has not yet moved.
                                if !ChatStackRule.eager, !atBottom, !loadingEarlier {
                                    loadingEarlier = true
                                    showEarlier(all, proxy)
                                }
                            }
                    } else if let first = turns.first, first.seq > 0 {
                        Text("— earlier messages are not kept on this phone —")
                            .font(Theme.Text.micro.mono())
                            .foregroundStyle(ChatInk.faint)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity)
                    }
                    ForEach(Array(all[start...].enumerated()), id: \.element.id) { offset, bubble in
                        if CommChat.startsDay(all, at: start + offset) {
                            CommPhoneDayDivider(label: CommChat.dayLabel(
                                bubble.ts, now: Date().timeIntervalSince1970))
                        }
                        ChatRow(facts: facts(CommChat.folded(bubble, opening: opening),
                                             opens: CommChat.opensRun(all, at: start + offset,
                                                                      firstShown: start),
                                             edgedId: edgedId, nickname: nickname,
                                             runs: runs, revision: revision),
                                doors: doors, client: client)
                            .equatable()
                            .id(bubble.id)
                            .background(ChatPlaceMark(id: bubble.id, keeper: keeper))
                        if bubble.role == .person, let change = changeUnder(bubble) {
                            ChatChangedRow(change: change,
                                           canAsk: CommRules.canAsk(status: status)
                                               && !change.resending,
                                           resend: { resend(change) },
                                           keep: { keptChanged = ChatChangedKept.add(change.id) })
                        }
                        if bubble.role == .agent, let receipt = shownReceipts[bubble.id] {
                            ChatReceiptLine(text: receipt)
                        }
                    }
                    ForEach(echoes) { echo in echoView(echo) }
                    ForEach(outgoing) { message in outgoingView(message) }
                    if running, !asksInField || showsStep {
                        ChatWorkingLine(step: CommChat.liveStep(chatTurns), ticking: selected, name: name)
                    }
                    // Under the working line while the turn runs, alone when
                    // idle, on the agent sheet's chat too.
                    if let since = row?.0.compactingSince,
                       CompactingRule.elapsed(since: since, now: Date().timeIntervalSince1970) != nil {
                        CompactingLine(name: name, since: since, ticking: selected)
                    }
                    ForEach(asksInField ? [] : helpers) { helper in
                        ChatHelperLine(helper: helper, open: openHelpers.contains(helper.id)) {
                            if openHelpers.contains(helper.id) { openHelpers.remove(helper.id) }
                            else { openHelpers.insert(helper.id) }
                        }
                    }
                    ForEach(client.snapshot.permissions.filter {
                        !asksInField && $0.sessionId == session
                    }) { prompt in
                        ChatPermissionCard(prompt: prompt, client: client)
                    }
                    if let reason = staleReason { staleRow(reason) }
                    // The foot holds the space below the last message, so
                    // its lower edge is the end itself: a `scrollTo` whose
                    // last frame lands late cannot leave the chat short.
                    Color.clear.frame(height: 13).id(Self.foot)
                        .onAppear {
                            // Before iOS 18 the foot row is the only signal.
                            if #unavailable(iOS 18) { setAtBottom(true) }
                        }
                        .onDisappear {
                            if #unavailable(iOS 18), !keeper.gliding { setAtBottom(false) }
                        }
                }
                .padding(.horizontal, 12)
                .padding(.top, 12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(ChatPlaceProbe(keeper: keeper))
            }
            .scrollDismissesKeyboard(.interactively)
            .defaultScrollAnchor(.bottom)
            .modifier(ChatLoadsAtTop(hidden: CommChat.firstShown(bubbles: bubbles, shown: shown,
                                                                 heldFrom: held.from) > 0) {
                // The top is never the bottom, whichever is heard first.
                setAtBottom(false)
                keeper.leaveEnd()
                showEarlier(bubbles, proxy)
            })
            .modifier(ChatFollowsBottom(atBottom: atBottom, keeper: keeper,
                                        changed: setAtBottom) { keepAtEnd() })
            .refreshable {
                PhoneAnalytics.shared.pulled()
                await client.refreshNow()
                await client.catchUpConversation(session)
            }
            .tint(Theme.phosphor)
            .background {
                // The empty chat: a quiet matrix rain behind the welcome.
                if !asksInField, settled, bubbles.isEmpty, nothingSent {
                    CommMatrixRainPhone(paused: !selected || scenePhase != .active)
                }
            }
            .onAppear {
                keeper.reading = { [held] in held.reading }
                snapToFoot(proxy)
            }
            .onChange(of: bubbles.last?.lastSeq) { old, new in
                guard new != old else { return }
                // Still catching up with what was said elsewhere: jump to
                // the newest at once, never an animated scroll per page.
                if old == nil || (baseline < 0 && atBottom) {
                    toBottom()
                    snapToFoot(proxy)
                } else if atBottom {
                    if !keeper.moving { scrollDown(proxy) }
                } else if baseline >= 0 {
                    unseen += CommChat.arrivals(bubbles, after: old ?? 0)
                }
            }
            .onChange(of: baseline) { old, new in
                // The scroll view's own offset: a `scrollTo` asked here can
                // stay pending and yank a reader who has since scrolled up.
                if old < 0, new >= 0, atBottom { keepAtEnd() }
            }
            .onChange(of: echoes.count + outgoing.count) { old, new in
                if new > old {
                    startBurst()
                    // Their own message: go to it, wherever they were. From
                    // further up it takes the jump's way (`ChatJump`).
                    let reading = !atBottom
                    toBottom()
                    if reading {
                        keeper.jumpToEnd(reduced: reduceMotion)
                    } else {
                        scrollDown(proxy)
                    }
                }
            }
            .onChange(of: running) { _, _ in
                if atBottom { scrollDown(proxy) }
            }
            // A permission waiting on the reader is drawn last in the scroll.
            // A reader at the foot follows it; one scrolled up is left where
            // they are and the button says so. A question is not in the
            // scroll: it sits in the dock below.
            .onChange(of: client.snapshot.permissions.filter { $0.sessionId == session }.count) { old, new in
                if new > old, atBottom { scrollDown(proxy) }
            }
            .onChange(of: typing) { _, up in
                guard up, atBottom else { return }
                scrollDown(proxy)
            }
            // On its own line above the field's side of the screen, so it
            // meets no word.
            jumpLine
            if !asksInField {
                askDock {
                    // The dock's height moved: keep a reader at the foot at the foot.
                    if atBottom { proxy.scrollTo(Self.foot, anchor: .bottom) }
                }
            }
            }
            .background(GeometryReader { geo in
                Color.clear.onAppear { chatHeight = geo.size.height; chatWidth = geo.size.width }
                    .onChange(of: geo.size.height) { _, h in
                        if abs(h - chatHeight) > 1 { chatHeight = h }
                    }
                    .onChange(of: geo.size.width) { _, w in chatWidth = w }
            })
        }
        .background(ChatInk.bg)
        .overlay(alignment: .top) {
            if copied {
                Text(Self.copiedWord)
                    .lookFont(.detail, .semibold)
                    .foregroundStyle(Look.text)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                    .lookGlass(in: Capsule())
                    .padding(.top, 8)
                    .transition(.opacity)
            }
        }
        .onChange(of: jumpWords) { _, words in carryJump(words) }
        .onChange(of: chrome.jumpSignal) { _, _ in
            if selected, jumpInStrip { jumpToNewest() }
        }
        .onAppear { take() }
        .onChange(of: fetched) { _, _ in noteArrivals() }
        .onDisappear {
            forgetFetched()
            setFollow(false)
            client.watchConversation(nil, ifWatching: session)
            if selected { chrome.jumpLabel = "" }
        }
        .onChange(of: selected) { _, isSelected in
            if isSelected { take() } else {
                forgetFetched()
                setFollow(false)
                client.watchConversation(nil, ifWatching: session)
            }
        }
        .onChange(of: client.conversationWatching) { _, watching in
            // Back in front with the watch gone (an agent sheet let go):
            // take it again, never fight for it.
            guard selected, watching == nil else { return }
            take()
        }
        .onChange(of: session) { _, _ in
            forgetFetched()
            arrived = [:]
            shown = CommChat.shownAtFirst
            toBottom()
            take()
        }
        .onChange(of: staleReason == nil) { _, _ in
            // The line under the last message came or went: keep a reader
            // at the foot there, and leave one scrolled up where they are.
            if atBottom { keepAtEnd() }
        }
        .task(id: "\(session)|\(settled)|\(loadTry)") {
            loadStalled = false
            guard !settled else { return }
            try? await Task.sleep(nanoseconds: Self.loadStallSeconds * 1_000_000_000)
            if !Task.isCancelled { loadStalled = true }
        }
        .task(id: burstToken) {
            guard burst else { return }
            try? await Task.sleep(nanoseconds: UInt64(CommChat.burstWindow * 1_000_000_000))
            if !Task.isCancelled { burst = false }
        }
        .onChange(of: turns.count) { _, _ in noteArrivals() }
        .onChange(of: caughtUp) { _, _ in noteArrivals() }
        .task(id: "\(session)|\(following)") {
            // The quick follow: at home a small page about every second;
            // away, the Mac's pushed picture asks instead. Only the showing
            // page writes the flag here: a neighbour mounting beside it
            // touches nothing.
            if selected { setFollow(following) }
            guard following else { return }
            while !Task.isCancelled {
                if !client.knowsItIsAway { await client.followConversationOnce() }
                try? await Task.sleep(nanoseconds: ConversationLive.followPause)
            }
        }
    }

    /// The client's one follow flag, written only by the chat that holds
    /// the watched conversation (or while nobody does): the Comm tab's pages
    /// mount neighbours beside the showing one, and a neighbour's `false`
    /// must never switch the showing page's quick follow off.
    private func setFollow(_ on: Bool) {
        guard on || client.conversationWatching == session
                || client.conversationWatching == nil else { return }
        client.followConversation(on)
    }

    private func startBurst() {
        burst = true
        burstToken += 1
    }

    private func take() {
        guard selected, !session.isEmpty else { return }
        startBurst()
        client.watchConversation(session)
        // The watch is this page's now, and so is the follow flag: a page
        // that let go after this one took over could not switch it off.
        setFollow(following)
        let own = session
        let look = looks
        Task {
            await client.catchUpConversation(own)
            if look == looks { fetched = own }
        }
    }

    /// Looked away: what is said from here is history by the next look.
    private func forgetFetched() {
        looks += 1
        fetched = ""
        baseline = -1
    }

    /// The first time the page is caught up, everything held is history;
    /// every agent turn after that fades in whole.
    private func noteArrivals() {
        let top = turns.map(\.seq).max() ?? -1
        if baseline < 0 {
            if caughtUp, fetched == session { baseline = max(0, top) }
            return
        }
        let now = Date()
        for turn in turns where turn.kind == "agent" && turn.seq > baseline
            && arrived[turn.seq] == nil {
            arrived[turn.seq] = now
        }
    }

    /// Where the reader is. Leaving the bottom holds the first drawn bubble;
    /// reaching it lets go.
    private func setAtBottom(_ value: Bool) {
        if value, unseen != 0 { unseen = 0 }
        guard value != atBottom else { return }
        held.settle(atBottom: value)
        atBottom = value
    }

    /// About to scroll to the newest on purpose: let the place go.
    private func toBottom() {
        keeper.release()
        setAtBottom(true)
    }

    private func snapToFoot(_ proxy: ScrollViewProxy) {
        withTransaction(Transaction(animation: nil)) {
            proxy.scrollTo(Self.foot, anchor: .bottom)
        }
    }

    /// The end itself, on the scroll view: a lazy stack's `scrollTo` lands on
    /// estimated heights, short of it, and can stay pending until the next
    /// redraw. A beat later, so it is never inside a layout pass.
    private func keepAtEnd() {
        DispatchQueue.main.async { [held, keeper] in
            guard !held.reading, !keeper.moving else { return }
            keeper.toEnd()
        }
    }

    private func scrollDown(_ proxy: ScrollViewProxy) {
        keeper.beginOwnScroll()
        Motion.animate(.easeOut(duration: 0.2), reduced: reduceMotion) {
            proxy.scrollTo(Self.foot, anchor: .bottom)
        }
        // The animation can rest short of the end (before iOS 18 it aims at
        // estimated heights): land there once it is over, unless they left.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { keepAtEnd() }
    }

    /// "Checking with the Mac", in room of its own above the chat that is
    /// there whether the line is or not: it covers no words and nothing
    /// moves when it comes or goes.
    private var refreshLine: some View {
        Text(" ")
            .font(Theme.mono(11))
            .frame(maxWidth: .infinity)
            .padding(.vertical, 2)
            .accessibilityHidden(true)
            .overlay(alignment: .leading) {
                if checking ?? client.refreshing {
                    AgentChatterView(.line, wait: .refreshing, seed: "refresh",
                                     spoken: "Checking with the Mac")
                        .id("refresh")
                        .padding(.horizontal, 12)
                        .allowsHitTesting(false)
                }
            }
    }

    // MARK: the rows

    @ViewBuilder private var empty: some View {
        if request != nil {
            // The request says whose chat this is; the step line speaks
            // while it runs.
            VStack(alignment: .leading, spacing: 3) {
                if !running { Text(quiet) }
                if !emptyReason.isEmpty { Text(emptyReason) }
            }
            .font(Theme.Text.meta.mono())
            .foregroundStyle(ChatInk.dim)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            introduction
        }
    }

    private var introduction: some View {
        VStack(spacing: 12) {
            if isMission {
                CommPhoneBadge(size: 44, nickname: row?.0.nickname ?? "")
            } else {
                Text("✻")
                    .font(Theme.Text.title.mono())
                    .foregroundStyle(ChatInk.phosphor)
                    .accessibilityHidden(true)
            }
            Text(isMission ? CommChat.emptyTitle : name)
                .font(Theme.Text.body.mono(.semibold))
                .foregroundStyle(ChatInk.text)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            Text(emptyHint)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.top, 36)
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity)
    }

    /// The read failed or has not landed in `loadStallSeconds`: why, and Try
    /// again, which asks again every time it is pressed.
    private func loadingRow(_ reason: String) -> some View {
        VStack(spacing: 6) {
            Text(reason)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            // The conversation's own read, not a poll: the phone has no Sync
            // button (`test_phone_top_bar.py`).
            DecryptButton("Try again") { tryAgain() }
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(ChatInk.phosphor)
                .frame(minWidth: 44, minHeight: 44)
        }
        .padding(.top, 20)
        .padding(.horizontal, 12)
        .frame(maxWidth: .infinity)
    }

    /// Under the last message: at once while the Mac is out of reach, else
    /// once two chat reads in a row have failed (`staleWords`).
    private func staleRow(_ reason: String) -> some View {
        VStack(spacing: 4) {
            Text("Not up to date. " + reason)
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.dim)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            DecryptButton("Try again") { tryAgain() }
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(ChatInk.phosphor)
                .frame(minWidth: 44, minHeight: 44)
        }
        .frame(maxWidth: .infinity)
    }

    /// One quiet row until the first read has landed: no welcome flash.
    private var waitingRow: some View {
        HStack(spacing: 8) {
            CommPhoneCaret()
            Text("loading the conversation…")
                .font(Theme.Text.meta.mono())
                .foregroundStyle(ChatInk.dim)
        }
        .padding(.top, 20)
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .combine)
    }

    /// The Mac's reason there is nothing to read, "" where it is only that
    /// the transcript is not written yet.
    private var emptyReason: String {
        let reason = client.conversationUnavailable[session] ?? ""
        return reason == CommChat.noTranscriptYet ? "" : reason
    }

    private var emptyHint: String {
        if !emptyReason.isEmpty { return emptyReason }
        return isMission ? CommChat.emptyHint : quiet
    }

    /// Everything one message row draws, read on this pass.
    private func facts(_ bubble: CommChat.Bubble, opens: Bool, edgedId: Int?,
                       nickname: String, runs: [Int: String],
                       revision: ChatReading.Key) -> ChatRowFacts {
        ChatRowFacts(
            bubble: bubble, opens: opens, edged: bubble.id == edgedId,
            arrived: CommChat.animates(bubble, baseline: baseline) ? arrived[bubble.id] : nil,
            showsTime: timeShown == bubble.id, unfolded: unfolded.contains(bubble.id),
            chatWidth: chatWidth, replyBase: replyBase, asksInField: asksInField,
            name: name, nickname: nickname, session: session,
            titles: titles(for: bubble.names),
            run: bubble.role == .agent ? runs[bubble.id] ?? bubble.text : "",
            revision: bubble.shape == nil ? nil : revision,
            textSize: textSize, scheme: scheme, contrast: contrast, boldText: boldText,
            reduceMotion: reduceMotion, locale: locale.identifier,
            calendar: "\(calendar.identifier)|\(calendar.timeZone.identifier)",
            timeZone: timeZone.identifier)
    }

    /// A row's presses, on today's state: the closures are made again on each
    /// pass, so a row left as it was still acts on the draft and the sheets
    /// there are now. They hold bindings, never this view: the doors are its
    /// own state.
    private func giveDoors(_ all: [CommChat.Bubble]) {
        let client = client, sheets = sheets, asksInField = asksInField
        let cardUnread = $cardUnread, unfolded = $unfolded, picture = $picture
        let timeShown = $timeShown, timeStamp = $timeStamp, copied = $copied
        // A press on a card: opens it, from the Mac when the board no longer
        // holds it; a press that opens nothing is said and not counted.
        let open: (String, String, String) -> Void = { id, kind, action in
            Task {
                if await sheets?.openCard(named: id, board: client.boardCard(id: id),
                                          fetch: { await client.fetchCard($0)?.card }) == true {
                    PhoneAnalytics.shared.chatCardAction(kind: kind, action: action)
                } else {
                    cardUnread.wrappedValue = true
                }
            }
        }
        doors.openCard = open
        // A press on a card's name inside the words.
        doors.openName = { url in
            guard let id = CommChat.linkedCard(url) else { return .systemAction }
            open(id, "message", "open_name")
            return .handled
        }
        doors.toggleFold = { bubble in
            if unfolded.wrappedValue.contains(bubble.id) {
                unfolded.wrappedValue.remove(bubble.id)
            } else {
                unfolded.wrappedValue.insert(bubble.id)
                if let fold = bubble.fold {
                    PhoneAnalytics.shared.chatFoldExpanded(kind: fold.kind.rawValue)
                }
            }
        }
        // A tap shows the bubble's time under it for `CommChat.timeHold`
        // seconds; a later tap elsewhere moves it.
        doors.revealTime = { id in
            timeStamp.wrappedValue += 1
            let mine = timeStamp.wrappedValue
            timeShown.wrappedValue = id
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64(CommChat.timeHold * 1_000_000_000))
                if timeStamp.wrappedValue == mine { timeShown.wrappedValue = nil }
            }
        }
        doors.openPicture = { picture.wrappedValue = $0 }
        doors.copy = { words in
            CommClipboard.copy(words)
            guard asksInField else { return }
            copied.wrappedValue = true
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                copied.wrappedValue = false
            }
        }
        doors.reuse = reuse
        doors.chat = { all }
    }

    /// The whole run of the agent's replies the bubble at `index` belongs to:
    /// from its first reply to the last, joined as `CommChat.runMarkdown` joins them.
    static func runMarkdown(_ bubbles: [CommChat.Bubble], containing index: Int) -> String {
        guard bubbles.indices.contains(index), bubbles[index].role == .agent else {
            return bubbles.indices.contains(index) ? bubbles[index].text : ""
        }
        var last = index
        while bubbles.indices.contains(last + 1), bubbles[last + 1].role == .agent { last += 1 }
        return CommChat.runMarkdown(bubbles, endingAt: last)
    }

    /// Draws `CommChat.shownPerPress` more of the history, keeping the
    /// reader's place: the bubble that was on top stays on top, the earlier
    /// ones above it.
    private func showEarlier(_ all: [CommChat.Bubble], _ proxy: ScrollViewProxy) {
        let start = CommChat.firstShown(bubbles: all, shown: shown, heldFrom: held.from)
        guard start > 0 else { loadingEarlier = false; return }
        let keep = all[start].id
        shown = all.count - start + CommChat.shownPerPress
        // The hold moves back with it, and the lazy stack is scrolled to the
        // place: rows it has not built cannot be held.
        held.showEarlier(from: all[max(0, start - CommChat.shownPerPress)].id)
        // With every row drawn the keeper holds the place exactly.
        if ChatStackRule.eager { return }
        keeper.release()
        DispatchQueue.main.async {
            proxy.scrollTo(keep, anchor: .top)
            // After the scroll has landed, one more beat for its layout.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { loadingEarlier = false }
        }
    }

    /// The mark for this bubble, unless the person said it is fine.
    private func changeUnder(_ bubble: CommChat.Bubble) -> CommChat.Changed? {
        changed.last { $0.seq == bubble.id && !keptChanged.contains($0.id)
            && CommChat.normalised($0.arrived) == CommChat.normalised(bubble.text) }
    }

    private func echoView(_ echo: CommChat.Echo) -> some View {
        ChatPersonMessage(client: client, sessionId: session, text: echo.text,
                          mark: echo.refusal.isEmpty
                              ? (echo.taken ? takenMark : CommChat.sendingMark)
                              : echo.refusal,
                          refused: !echo.refusal.isEmpty, pending: true,
                          onOpen: { picture = $0 })
    }

    /// A message on its way, waiting for the Mac, or not sent with its reason
    /// and both ways on.
    private func outgoingView(_ message: ChatOutgoing.Bubble) -> some View {
        let mark: String
        var failed = false
        switch message.shape {
        case .sending: mark = ChatOutgoing.sendingMark
        case .waitsForMac: mark = ChatOutgoing.waitsMark
        case .sent: mark = takenMark
        case .unseen: mark = ChatOutgoing.unseenMark
        case .notSent(let reason):
            mark = reason.isEmpty ? "Not sent" : "Not sent \u{2014} \(reason)"
            failed = true
        case .mayHaveArrived:
            mark = ChatOutgoing.mayHaveArrivedMark
            failed = true
        }
        return VStack(alignment: .trailing, spacing: 4) {
            ChatPersonMessage(client: client, sessionId: session,
                              text: CommAttach.echoText(message.text, photos: message.paths.count),
                              mark: mark, refused: failed, pending: true,
                              onOpen: { picture = $0 })
            if failed {
                HStack(spacing: 8) {
                    DecryptButton("Edit") { edit(message.id) }
                        .buttonStyle(.look(.plain, .small))
                    DecryptButton("Try again") { retry(message.id) }
                        .buttonStyle(.look(.plain, .small))
                }
                .frame(maxWidth: .infinity, alignment: .trailing)
            }
        }
    }

    private var askKey: String {
        row?.0.questionList.first?.id ?? ask
    }

    private var dockHeight: Double {
        CommChat.askDockHeight(measured: dockMeasured, held: dockHeld,
                               cap: max(120, chatHeight * CommChat.askDockMaxFraction))
    }

    private var dockContent: some View {
        ZStack {
            if !ask.isEmpty {
                askBlock.id(askKey).transition(.opacity)
            } else {
                Text(CommChat.askAnsweredLine)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.dim)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(12)
                    .transition(.opacity)
            }
        }
        .animation(Motion.animation(.easeInOut(duration: 0.15), reduced: reduceMotion),
                   value: ask.isEmpty ? "" : askKey)
        .background(GeometryReader { geo in
            Color.clear.preference(key: ChatDockHeightKey.self, value: geo.size.height)
        })
    }

    /// The fixed dock under the scroll: always in the layout once a question
    /// has come, its height the largest the run measured (capped), the
    /// content cross-fading in place, and a settle line after the last one.
    private func askDock(heightMoved: @escaping () -> Void) -> some View {
        Group {
            if dockShown || !ask.isEmpty {
                Group {
                if dockHeight > 0 {
                    ScrollView { dockContent }
                        .scrollBounceBehavior(.basedOnSize)
                        .frame(height: dockHeight)
                } else {
                    // Before the first measure: size to the content, never to
                    // everything a ScrollView is offered.
                    dockContent.fixedSize(horizontal: false, vertical: true)
                }
                }
                .padding(.horizontal, 12)
                .padding(.bottom, 6)
            }
        }
        .onPreferenceChange(ChatDockHeightKey.self) { h in
            guard abs(h - dockMeasured) > 1 else { return }
            dockMeasured = h
            dockHeld = max(dockHeld, min(h, max(120, chatHeight * CommChat.askDockMaxFraction)))
            heightMoved()
        }
        .onChange(of: ask.isEmpty, initial: true) { _, none in
            if !none {
                dockClearedAt = nil
                if !dockShown { dockShown = true; heightMoved() }
            } else if dockShown {
                let at = Date().timeIntervalSince1970
                dockClearedAt = at
                Task { @MainActor in
                    try? await Task.sleep(nanoseconds: UInt64(CommChat.askSettle * 1_000_000_000) + 50_000_000)
                    guard dockClearedAt == at, ask.isEmpty,
                          !CommChat.askDockShows(hasAsk: false, clearedAt: at,
                                                 now: Date().timeIntervalSince1970) else { return }
                    dockShown = false
                    dockMeasured = 0
                    dockHeld = 0
                    dockClearedAt = nil
                    heightMoved()
                }
            }
        }
    }

    /// The question or permission ask, and `AnswerBox`'s buttons for it.
    private var askBlock: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text((isMission ? CommChat.askLead : "\(name) is waiting on you").uppercased())
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(ChatInk.attention)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityAddTraits(.isHeader)
            // The box says its own question, one at a time.
            if !ask.isEmpty, row?.0.question.options.isEmpty ?? true {
                Text(ask)
                    .font(Theme.Text.body.prose(.medium))
                    .foregroundStyle(ChatInk.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let agent = row?.0 {
                AnswerBox(agent: agent, stopped: stopped, client: client, part: .sheet)
            }
        }
        .chatAskCard()
    }

    /// *Show earlier*: draws `CommChat.shownPerPress` more of the history.
    private func earlierButton(hidden: Int, action: @escaping () -> Void) -> some View {
        DecryptButton(action: action) {
            Text(CommChat.earlierLabel(hidden: hidden))
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(ChatInk.accent)
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .glassCapsule(fallback: .clear, fallbackStroke: ChatInk.accent.opacity(0.4))
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .frame(maxWidth: .infinity)
        .accessibilityHint("\(hidden) earlier messages are hidden")
    }

    /// Said only where the permission is drawn inside the scroll; where it
    /// stands at the field it is always in view.
    private var needsOK: Bool {
        !asksInField && client.snapshot.permissions.contains { $0.sessionId == session }
    }

    private var showsJump: Bool { !atBottom && !(bubbles.isEmpty && nothingSent) }

    /// With the keyboard up the jump sits in the strip instead.
    private var jumpInStrip: Bool {
        !chromeOwner.isEmpty && chrome.fieldOwner == chromeOwner
    }

    /// The strip's words, `""` while the chat draws its own pill.
    private var jumpWords: String {
        selected && showsJump && jumpInStrip
            ? CommChat.newestLabel(unseen: unseen, needsOK: needsOK) : ""
    }

    private func carryJump(_ words: String) {
        guard selected else { return }
        chrome.jumpLabel = words
    }

    private func jumpToNewest() {
        PhoneAnalytics.shared.newestPressed(
            kind: CommChat.newestKind(unseen: unseen, needsOK: needsOK),
            distance: keeper.distance)
        toBottom()
        keeper.jumpToEnd(reduced: reduceMotion)
    }

    /// Why nothing can be shown (`failureWords`).
    private var failure: String? {
        Self.failureWords(reason: client.conversationUnavailable[session] ?? "",
                          settled: settled, miss: client.conversationMisses[session],
                          unreachable: client.status == .unreachable,
                          lastError: client.lastError, stalled: loadStalled)
    }

    /// In order: the Mac's reason for this session; nothing once caught up;
    /// the read's own failure; why the Mac is out of reach; that no answer
    /// has come in `loadStallSeconds`.
    static func failureWords(reason: String, settled: Bool, miss: ReadMiss?,
                             unreachable: Bool, lastError: String,
                             stalled: Bool) -> String? {
        if !reason.isEmpty {
            return ChatPageRules.loadFailure(reason: reason, settled: settled,
                                             unreachable: false).map(ReadTrouble.plain)
        }
        if settled { return nil }
        if let miss { return ReadTrouble.plain(miss.reason) }
        if unreachable {
            return ReadTrouble.plain(lastError.isEmpty ? ReadTrouble.noAnswer : lastError)
        }
        return stalled ? ReadTrouble.notYet : nil
    }

    private var staleReason: String? {
        Self.staleWords(hasBubbles: !bubbles.isEmpty,
                        miss: client.conversationMisses[session],
                        unreachable: client.status == .unreachable,
                        lastError: client.lastError)
    }

    /// Said under messages already on screen: at once when the Mac is out of
    /// reach (no chat read is made then, so none can fail), else after a
    /// second chat read in a row has failed.
    static func staleWords(hasBubbles: Bool, miss: ReadMiss?,
                           unreachable: Bool = false, lastError: String = "") -> String? {
        guard hasBubbles else { return nil }
        if unreachable {
            return ReadTrouble.plain(lastError.isEmpty ? ReadTrouble.noAnswer : lastError)
        }
        guard let miss, miss.again else { return nil }
        return ReadTrouble.plain(miss.reason)
    }

    private func tryAgain() {
        PhoneAnalytics.shared.retryPressed()
        loadStalled = false
        loadTry += 1
        let own = session
        Task { await client.askConversationAgain(own) }
    }

    private func failedPage(_ reason: String) -> some View {
        VStack(spacing: 10) {
            Text(Self.failedTitle)
                .lookFont(.headline)
                .foregroundStyle(Look.text)
            Text(reason)
                .lookFont(.body)
                .foregroundStyle(Look.muted)
            Text(Self.failedSafe)
                .lookFont(.detail)
                .foregroundStyle(Look.muted)
            DecryptButton("Try again") { tryAgain() }
                .buttonStyle(.look(.main))
        }
        .multilineTextAlignment(.center)
        .fixedSize(horizontal: false, vertical: true)
        .padding(.top, 36)
        .padding(.horizontal, Look.Size.edge)
        .frame(maxWidth: .infinity)
    }

    /// Quiet shapes where the first messages will land.
    private var loadingShapes: some View {
        VStack(alignment: .leading, spacing: Look.Size.gap) {
            ForEach(Array([0.9, 0.6, 0.75].enumerated()), id: \.offset) { _, share in
                RoundedRectangle(cornerRadius: Look.Radius.option, style: .continuous)
                    .fill(Look.raised)
                    .frame(width: max(0, (chatWidth - 24) * share), height: 44)
            }
        }
        .padding(.top, Look.Size.edge)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Loading the conversation")
    }

    /// One line for the jump and the working sign (`beside`), the jump at
    /// the right; stacked only where the two do not fit side by side.
    @ViewBuilder
    private var jumpLine: some View {
        let jumps = showsJump && !jumpInStrip
        if let beside {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 8) {
                    beside
                    Spacer(minLength: 0)
                    if jumps { newPill }
                }
                VStack(alignment: .trailing, spacing: 0) {
                    beside
                    if jumps { newPill }
                }
            }
            .padding(.horizontal, 12)
        } else if jumps {
            HStack {
                Spacer(minLength: 0)
                newPill
            }
            .padding(.horizontal, 12)
        }
    }

    private var newPill: some View {
        let press = { jumpToNewest() }
        return DecryptButton(action: press) {
            GlassReader { glass in
                Text(CommChat.newestLabel(unseen: unseen, needsOK: needsOK))
                    .font(Theme.Text.micro.mono(.semibold))
                    .foregroundStyle(glass ? ChatInk.accent : ChatInk.accentInk)
                    .padding(.horizontal, 14)
                    .frame(minHeight: 44)
                    .glassCapsule(tint: .accent, fallback: ChatInk.accent, fallbackStroke: nil)
                    .contentShape(Capsule())
            }
        }
        .buttonStyle(.plain)
        .padding(.vertical, 4)
        .accessibilityLabel(CommChat.newestSpoken(unseen: unseen, needsOK: needsOK))
        .background(ChatPillMark(spoken: CommChat.newestSpoken(unseen: unseen, needsOK: needsOK),
                                 press: press))
    }
}

// MARK: one message row

/// Everything a message row draws. A row is drawn again only when one of
/// these changed, so **a new thing a row draws goes in here**. The equality is
/// the synthesized one: never write it by hand.
struct ChatRowFacts: Equatable {
    var bubble: CommChat.Bubble
    var opens: Bool
    var edged: Bool
    /// The fade-in's start, only for a reply that arrived with the chat open.
    var arrived: Date?
    var showsTime: Bool
    var unfolded: Bool
    var chatWidth: Double
    var replyBase: CGFloat
    var asksInField: Bool
    var name: String
    var nickname: String
    var session: String
    /// The titles of the cards the words name.
    var titles: [String: String]
    /// The whole run of replies, as Copy and Share take it.
    var run: String
    /// A card reads the whole conversation: nil for every other row.
    var revision: ChatReading.Key?
    var textSize: DynamicTypeSize
    var scheme: ColorScheme
    var contrast: ColorSchemeContrast
    var boldText: LegibilityWeight?
    var reduceMotion: Bool
    var locale: String
    var calendar: String
    var timeZone: String
}

/// What a row's presses do. One per chat, filled again on every pass of the
/// chat; it publishes nothing.
@MainActor
final class ChatRowDoors {
    var openName: (URL) -> OpenURLAction.Result = { _ in .systemAction }
    /// A card, by id, with the shape's kind and the press counted.
    var openCard: (String, String, String) -> Void = { _, _, _ in }
    var toggleFold: (CommChat.Bubble) -> Void = { _ in }
    var revealTime: (Int) -> Void = { _ in }
    var openPicture: (PicturePick) -> Void = { _ in }
    var copy: (String) -> Void = { _ in }
    var reuse: (String) -> Void = { _ in }
    /// The whole conversation, for a card.
    var chat: () -> [CommChat.Bubble] = { [] }
}

/// One message of the conversation. It holds its facts, the chat's doors and
/// the client, and nothing of the chat itself, so a forgotten input does not
/// compile instead of going stale.
///
/// The Claude app's shape: the person's words in a soft bubble on the right,
/// the agent's as plain text across the page under its name, drawn once per
/// run of its turns.
struct ChatRow: View, Equatable {
    let facts: ChatRowFacts
    let doors: ChatRowDoors
    let client: PhoneClient

    static func == (a: ChatRow, b: ChatRow) -> Bool {
        a.facts == b.facts && a.doors === b.doors && a.client === b.client
    }

    private var bubble: CommChat.Bubble { facts.bubble }
    private var asksInField: Bool { facts.asksInField }
    private var session: String { facts.session }
    private var name: String { facts.name }
    private var replyBase: CGFloat { facts.replyBase }

    private func openName(_ url: URL) -> OpenURLAction.Result { doors.openName(url) }

    var body: some View {
        let _ = CommChatView.rowsDrawn += 1
        switch bubble.role {
        case .person where bubble.shape != nil:
            cardView(shape: bubble.shape!)
        case .person where bubble.fold != nil:
            ChatFoldRow(pill: asksInField, fold: bubble.fold!, text: bubble.text, ts: bubble.ts,
                        open: facts.unfolded,
                        names: bubble.names, titles: facts.titles) {
                doors.toggleFold(bubble)
            }
            .environment(\.openURL, OpenURLAction { openName($0) })
        case .person:
            VStack(alignment: .trailing, spacing: 6) {
                ChatPersonMessage(client: client, sessionId: session, text: bubble.text,
                                  names: bubble.names, titles: facts.titles,
                                  onTapWords: { doors.revealTime(bubble.id) },
                                  onOpen: { doors.openPicture($0) })
                    .environment(\.openURL, OpenURLAction { openName($0) })
                    .modifier(OwnMessageMenu(
                        on: asksInField, text: bubble.text,
                        copy: { doors.copy($0) }, reuse: { doors.reuse($0) }))
                    .frame(maxWidth: asksInField && facts.chatWidth > 0
                               ? facts.chatWidth * 0.8 : nil,
                           alignment: .trailing)
                timeFoot(trailing: true)
            }
            .frame(maxWidth: .infinity, alignment: .trailing)
        case .agent:
            // The thumbnails sit outside the message's combined element, so
            // each is its own button.
            VStack(alignment: .leading, spacing: 6) {
                VStack(alignment: .leading, spacing: 6) {
                    // The Chief's and a lead's bar names the speaker.
                    if facts.opens, !asksInField { ChatAgentHeader(name: name) }
                    if let shape = bubble.shape {
                        // The card keeps the reply's own wrapper; a report's
                        // words are drawn below it as any reply's are.
                        cardView(shape: shape, prose: shape.kind == .report
                            ? AnyView(agentText()) : nil)
                            .foregroundStyle(ChatInk.text)
                    } else {
                        agentText()
                            .foregroundStyle(ChatInk.text)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .modifier(CommPhoneSpoken(label: "\(name): \(CommChat.named(bubble.text, names: bubble.names, titles: facts.titles, full: true))",
                                          combine: bubble.shape == nil))
                .contentShape(Rectangle())
                .onTapGesture { doors.revealTime(bubble.id) }
                .contextMenu {
                    // A reply is its whole run of replies
                    // (`CommChat.runMarkdown`), whichever of them is pressed.
                    let markdown = facts.run
                    DecryptButton(action: {
                        doors.copy(CommChat.plainText(markdown))
                    }) { Label("Copy", systemImage: "doc.on.doc") }
                    DecryptButton(action: { doors.copy(markdown) }) {
                        Label("Copy markdown", systemImage: "number")
                    }
                    ShareLink(item: markdown) { Label("Share", systemImage: "square.and.arrow.up") }
                }
                timeFoot(trailing: false)
                thumbnails(bubble.text, trailing: false)
            }
            .padding(.top, facts.opens ? 6 : 0)
        case .steps:
            // Left out of the chat (`CommChat.chatBubbles`).
            EmptyView()
        case .note:
            Text(bubble.text)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(ChatInk.faint)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
        }
    }

    @ViewBuilder
    private func timeFoot(trailing: Bool) -> some View {
        if facts.showsTime, bubble.ts > 0 {
            Text(CommChat.clock(bubble.ts))
                .font(Theme.Text.micro.mono())
                .foregroundStyle(ChatInk.subtle)
                .frame(maxWidth: .infinity, alignment: trailing ? .trailing : .leading)
                .padding(.horizontal, 6)
        }
    }

    /// A turn the page read as one of the card kinds (`ChatCardPhoneView`).
    private func cardView(shape: CommChat.Shape, prose: AnyView? = nil) -> some View {
        ChatCardPhoneView(
            client: client, session: session,
            speaker: facts.nickname.isEmpty ? name : facts.nickname,
            bubble: bubble, shape: shape, chat: doors.chat(), open: facts.unfolded,
            toggleOpen: { doors.toggleFold(bubble) }, prose: prose,
            openCard: { doors.openCard($0, $1, $2) })
    }

    /// The pictures a message names — the photos the person sent, and any
    /// the agent points at — small under it; a tap opens one full screen.
    @ViewBuilder
    private func thumbnails(_ text: String, trailing: Bool) -> some View {
        let paths = ImageLinks.paths(in: text)
        if !paths.isEmpty {
            ChatThumbnails(client: client, sessionId: session, paths: paths,
                           trailing: trailing,
                           onOpen: { doors.openPicture(PicturePick(sessionId: session, path: $0)) })
        }
    }

    /// The reply in prose — system sans 15, four points between lines, code
    /// blocks still mono — whole and selectable from its first frame; a new
    /// one fades in (`CommPhoneArrival`).
    private func agentText() -> some View {
        let names = bubble.names, own = facts.titles
        return MarkdownText(source: bubble.text, base: asksInField ? replyBase : 15).equatable()
            .environment(\.markdownNaming,
                         MarkdownNaming(key: CommChat.namingKey(names, titles: own)) {
                             CommChat.named($0, names: names, titles: own)
                         })
            .environment(\.openURL, OpenURLAction { openName($0) })
            .lineSpacing(4)
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .modifier(CommPhoneArrival(arrived: facts.arrived, edged: facts.edged))
    }
}

// MARK: where the reader is

/// The chat's working-out, held until the conversation changes: a press or a
/// check-in redraws the chat without doing it again over every held turn. It
/// publishes nothing. Each part is built when first asked for under its key.
@MainActor
final class ChatReading {
    /// `apply` stamps `updatedAt` whenever a turn or the key lands.
    struct Key: Equatable {
        var session = ""
        var updatedAt = 0.0
        var count = 0
        var last = -1
    }
    private var key = Key()
    private var heldTurns: [CommChat.Turn]?
    private var heldBubbles: [CommChat.Bubble]?
    private var heldNames: [CommChat.NameRef]?
    private var heldRuns: [Int: String]?
    /// Receipts also move with an exchange closing and the phone's clock.
    private var heldReceipts: (open: Bool, clock: String, lines: [Int: String])?

    private func read(_ session: String, _ held: CachedConversation?) {
        let now = Key(session: session, updatedAt: held?.updatedAt ?? 0,
                      count: held?.turns.count ?? 0, last: held?.turns.last?.seq ?? -1)
        guard now != key else { return }
        key = now
        heldTurns = nil
        heldBubbles = nil
        heldNames = nil
        heldRuns = nil
        heldReceipts = nil
    }

    func chatTurns(_ session: String, _ held: CachedConversation?) -> [CommChat.Turn] {
        read(session, held)
        if let turns = heldTurns { return turns }
        CommChatView.worked += 1
        let turns = (held?.turns ?? []).map {
            CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text,
                          tool: $0.tool, brief: $0.brief, shape: $0.shape, names: $0.names)
        }
        heldTurns = turns
        return turns
    }

    func bubbles(_ session: String, _ held: CachedConversation?) -> [CommChat.Bubble] {
        read(session, held)
        if let bubbles = heldBubbles { return bubbles }
        let turns = chatTurns(session, held)
        CommChatView.worked += 1
        let bubbles = CommChat.chatBubbles(turns)
        heldBubbles = bubbles
        return bubbles
    }

    func allNames(_ session: String, _ held: CachedConversation?) -> [CommChat.NameRef] {
        read(session, held)
        if let names = heldNames { return names }
        let turns = chatTurns(session, held)
        CommChatView.worked += 1
        let names = CommChat.allNames(turns)
        heldNames = names
        return names
    }

    /// Each reply's whole run of replies, by the bubble's id.
    func runs(_ session: String, _ held: CachedConversation?) -> [Int: String] {
        read(session, held)
        if let runs = heldRuns { return runs }
        let all = bubbles(session, held)
        var out: [Int: String] = [:]
        var first = 0
        while first < all.count {
            var last = first
            if all[first].role == .agent {
                while last + 1 < all.count, all[last + 1].role == .agent { last += 1 }
                let words = CommChat.runMarkdown(all, endingAt: last)
                for index in first...last { out[all[index].id] = words }
            }
            first = last + 1
        }
        heldRuns = out
        return out
    }

    /// Which conversation is held: it moves with every change of it.
    func revision(_ session: String, _ held: CachedConversation?) -> Key {
        read(session, held)
        return key
    }

    func receipts(_ session: String, _ held: CachedConversation?, open: Bool) -> [Int: String] {
        read(session, held)
        let calendar = Calendar.current
        let clock = "\(calendar.identifier)|\(calendar.timeZone.identifier)"
        if let kept = heldReceipts, kept.open == open, kept.clock == clock { return kept.lines }
        let turns = chatTurns(session, held)
        CommChatView.worked += 1
        let lines = CommChat.receipts(turns, running: open, calendar: calendar)
        heldReceipts = (open, clock, lines)
        return lines
    }
}

/// The bubble the drawn window is held at, the first one last drawn, and
/// whether the reader is scrolled up. A reference, so setting it redraws
/// nothing.
@MainActor
final class ChatHold {
    private(set) var from: Int?
    private(set) var reading = false
    private var drawnFirst: Int?

    func drew(from id: Int?) { drawnFirst = id }

    func settle(atBottom: Bool) {
        reading = !atBottom
        from = atBottom ? nil : drawnFirst
    }

    func showEarlier(from id: Int) {
        if reading { from = id }
    }
}

/// The conversation's column. Eager on iOS 18 and later, as the Mac's
/// `CommChatStack`: a lazy column guesses the height of rows it has not
/// built, guesses again on every change, and can leave the scroll at the end
/// of a guess with no message there: an empty dark chat (22 Dec 2026).
/// Lazy before iOS 18, where the foot row's appearing is the only
/// at-bottom signal. Keep both branches.
struct ChatStack<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        if #available(iOS 18, *) {
            VStack(alignment: .leading, spacing: 12) { content }
        } else {
            LazyVStack(alignment: .leading, spacing: 12) { content }
        }
    }
}

enum ChatStackRule {
    /// Whether `ChatStack` draws every row of the window.
    static var eager: Bool {
        if #available(iOS 18, *) { return true }
        return false
    }
}

/// Scrolled to the top of the drawn window, the next earlier page loads by
/// itself (iOS 18 and later; before it the lazy button's appearing does it).
/// The Mac's `CommLoadsAtTop`.
struct ChatLoadsAtTop: ViewModifier {
    let hidden: Bool
    let load: () -> Void

    /// Within this many points of the top counts as at the top.
    static let slack: CGFloat = 24

    func body(content: Content) -> some View {
        if #available(iOS 18, *) {
            content.onScrollGeometryChange(for: Bool.self) { g in
                g.contentSize.height > g.containerSize.height && g.contentOffset.y <= Self.slack
            } action: { was, now in
                if now, !was, hidden { load() }
            }
        } else {
            content
        }
    }
}

/// The bottom rule, shared by the chat and a helper's pane: on iOS 18 the
/// scroll's geometry and `CommChat.bottomStep`; before it the rows' own
/// appearing stays the signal.
struct ChatFollowsBottom: ViewModifier {
    let atBottom: Bool
    let keeper: ChatPlaceKeeper
    let changed: (Bool) -> Void
    let follow: () -> Void

    /// The geometry says they are at the end. One who was not is believed
    /// only once the place has been put back.
    private func arrived() {
        guard !atBottom else { return changed(true) }
        keeper.whenSettled { changed(true) }
    }

    func body(content: Content) -> some View {
        if #available(iOS 18, *) {
            content.onScrollGeometryChange(for: CommChat.BottomSpot.self) { g in
                // `visibleRect` is what is really on screen; offset plus
                // container counts a top safe area twice.
                CommChat.BottomSpot(
                    height: Double(g.contentSize.height),
                    gap: Double(g.contentSize.height + g.contentInsets.bottom - g.visibleRect.maxY),
                    frame: Double(g.visibleRect.height))
            } action: { old, new in
                let resized = new.height != old.height || new.frame != old.frame
                let now = ProcessInfo.processInfo.systemUptime
                if resized { keeper.resizedAt = now }
                if keeper.gliding { return }
                // While the person is moving the chat, where they are is what
                // the geometry says, and nothing follows under their finger.
                if keeper.moving {
                    if new.gap > CommChat.bottomSlack
                        || (new.gap > 1 && new.height > old.height) {
                        changed(false)
                    } else if new.gap <= CommChat.bottomSlack {
                        arrived()
                    }
                    return
                }
                switch CommChat.bottomStep(old: old, new: new, following: atBottom) {
                case .follow: follow()
                case .reader(let bottom):
                    // A move in a quiet moment is the person's, touch or
                    // not (Switch Control, Voice Control, a keyboard). A
                    // lazy stack moves the offset by itself while it
                    // measures, with and just after a resize: that one is
                    // followed again, unless it is a whole screen away.
                    let quiet = now - keeper.resizedAt > ChatPlaceKeeper.measuring
                    if bottom {
                        arrived()
                    } else if keeper.scrollingItself {
                        break
                    } else if quiet || UIAccessibility.isVoiceOverRunning
                        || new.gap > new.frame {
                        changed(false)
                    } else if atBottom {
                        follow()
                    }
                case .stay: break
                }
            }
            // The arrival above is only the quick way: once the chat has
            // come to rest, where it rests decides.
            .onAppear {
                keeper.rested = { behind in
                    changed(true)
                    if behind { follow() }
                }
            }
            // The closure holds this view, and so the keeper: let it go.
            .onDisappear { keeper.rested = nil }
        } else {
            content
        }
    }
}

/// Keeps the words a scrolled-up reader is reading where they are on screen,
/// whatever changes above them or around the chat. The topmost visible
/// message is held at its height on the page; a layout change is undone just
/// before the frame is committed, with no animation. While a finger or a
/// fling is moving the chat, only what the content itself shifted by is made
/// up, so the reader's scroll is never fought. A finer correction than the
/// held window alone: on iOS 17 it works from the same geometry, with the
/// bottom read from the rows.
@MainActor
final class ChatPlaceKeeper {
    /// Whether the reader is scrolled up: only then is the place held.
    var reading: () -> Bool = { false }
    /// A reader scrolled up whose chat has come to rest at the end, with no
    /// finger or fling on it, whatever was heard on the way; `behind` when
    /// the end has moved on since (`confirmRest`). Unset before iOS 18.
    var rested: ((_ behind: Bool) -> Void)?

    private struct Held {
        let id: Int
        var y: CGFloat
    }

    /// What tells a layout change from a scroll.
    private struct Shape: Equatable {
        var content: CGFloat = 0
        var frame: CGFloat = 0
        var top: CGFloat = 0
        var anchor: CGFloat = 0
    }

    private let marks = NSHashTable<ChatPlaceMarkView>.weakObjects()
    private weak var scroll: UIScrollView?
    private var held: [Held] = []
    private var shape = Shape()
    private var offset: CGFloat = 0
    /// When the content or the viewport last changed size, and how long a
    /// lazy stack may still be moving the offset after it.
    var resizedAt: TimeInterval = 0
    static let measuring: TimeInterval = 0.5
    /// Until when the chat's own scroll to the newest is under way
    /// (`scrollDown`): its steps are not the reader leaving.
    var glideUntil: TimeInterval = 0
    static let glide: TimeInterval = 0.35
    /// The frames that must pass after `glideUntil` too. On a slow phone the
    /// scroll's last steps land after the time is up; one was taken for the
    /// reader leaving, and a chat nobody scrolled stayed on old messages.
    static let glideFrames = 12
    private var ownScroll: CADisplayLink?
    private var framesLeft = 0
    /// Tests: a finger is on the chat, which a hosted test cannot put there.
    var touchedInTest = false
    private var correcting = false
    /// A reader the geometry says has reached the end, to be asked again
    /// once the place is put back (`whenSettled`).
    private var arrival: (() -> Void)?
    /// What the last capture saw: at the bottom an idle turn with nothing
    /// moved does no work.
    private var seen: [CGFloat] = []
    /// Whether the reader's own moves have reached the end
    /// (`CommChat.reachedEnd`), and where the chat was last seen.
    private var reachedEnd = false
    private var lastGap: CGFloat = 0
    private var lastTop: CGFloat = 0
    private var offsetWatch: NSKeyValueObservation?
    private var commitWatch: CFRunLoopObserver?

    func add(_ mark: ChatPlaceMarkView) { marks.add(mark) }

    private var link: CADisplayLink?
    /// How far above the end the glide set out. Measured from the end, so
    /// rows that turn out taller or shorter change neither the way there nor
    /// the time it takes.
    private var glideDistance: CGFloat = 0
    private var glideBegan: CFTimeInterval = 0

    private var endOffset: CGFloat {
        guard let scroll else { return 0 }
        return scroll.contentSize.height + scroll.adjustedContentInset.bottom - scroll.bounds.height
    }

    /// "near" or "far", for the event.
    var distance: String {
        guard let scroll else { return "near" }
        return ChatJump.distance(offset: scroll.contentOffset.y, end: endOffset,
                                 viewport: scroll.bounds.height)
    }

    /// The press on the jump button (`ChatJump`): the fling stops, the chat
    /// stands a little above the end at once, then glides there, reading the
    /// end again on every frame. A finger ends it.
    func jumpToEnd(reduced: Bool) {
        guard let scroll, link == nil else { return }
        release()
        scroll.setContentOffset(scroll.contentOffset, animated: false)
        glideUntil = ProcessInfo.processInfo.systemUptime + ChatJump.glideSeconds + Self.glide
        let end = endOffset
        glideDistance = end - ChatJump.start(offset: scroll.contentOffset.y, end: end,
                                             viewport: scroll.bounds.height, reduced: reduced)
        move(to: endOffset - glideDistance)
        if reduced {
            DispatchQueue.main.async { [weak self] in self?.toEnd() }
            return
        }
        // Lay out where it now stands; the end it was aimed from was a guess.
        scroll.layoutIfNeeded()
        move(to: endOffset - glideDistance)
        glideBegan = CACurrentMediaTime()
        let link = CADisplayLink(target: self, selector: #selector(glideStep))
        link.add(to: .main, forMode: .common)
        self.link = link
    }

    /// The chat starts its own scroll to the newest (`scrollDown`).
    func beginOwnScroll() {
        glideUntil = ProcessInfo.processInfo.systemUptime + Self.glide
        framesLeft = Self.glideFrames
        guard ownScroll == nil, scroll?.window != nil else { return }
        let link = CADisplayLink(target: self, selector: #selector(ownScrollStep))
        link.add(to: .main, forMode: .common)
        ownScroll = link
    }

    /// The chat's own scroll may still move it: no step is the reader's.
    var scrollingItself: Bool {
        ownScroll != nil || ProcessInfo.processInfo.systemUptime < glideUntil
    }

    @objc private func ownScrollStep() {
        guard scroll?.window != nil else { return endOwnScroll() }
        guard ProcessInfo.processInfo.systemUptime >= glideUntil else { return }
        framesLeft -= 1
        guard framesLeft <= 0 else { return }
        endOwnScroll()
        // Wherever its last step left it, a chat nobody scrolled ends here.
        if gap > 0.5, link == nil, !moving, !reading(), !UIAccessibility.isVoiceOverRunning {
            toEnd()
        }
    }

    private func endOwnScroll() {
        ownScroll?.invalidate()
        ownScroll = nil
    }

    /// A jump is under way and no finger has ended it: its steps, and what
    /// changes size around it, are not the reader leaving.
    var gliding: Bool { link != nil && scroll?.isTracking != true }

    @objc private func glideStep() {
        let elapsed = CACurrentMediaTime() - glideBegan
        guard let scroll, !scroll.isTracking else { return endGlide() }
        let end = endOffset
        move(to: ChatJump.position(elapsed: elapsed, from: end - glideDistance, end: end))
        if elapsed >= ChatJump.glideSeconds {
            endGlide()
            toEnd()
        }
    }

    private func endGlide() {
        link?.invalidate()
        link = nil
    }

    func attach(_ scroll: UIScrollView) {
        guard self.scroll !== scroll else { return }
        detach()
        reachedEnd = false
        self.scroll = scroll
        offsetWatch = scroll.observe(\.contentOffset) { [weak self] _, _ in
            MainActor.assumeIsolated { self?.scrolled() }
        }
        // Just before Core Animation commits (its observer is 2000000).
        let watch = CFRunLoopObserverCreateWithHandler(
            nil, CFRunLoopActivity.beforeWaiting.rawValue, true, 1_999_000) { [weak self] _, _ in
                MainActor.assumeIsolated { self?.settle() }
            }
        CFRunLoopAddObserver(CFRunLoopGetMain(), watch, .commonModes)
        commitWatch = watch
    }

    func detach() {
        endGlide()
        endOwnScroll()
        endLanding()
        offsetWatch?.invalidate()
        offsetWatch = nil
        if let commitWatch { CFRunLoopRemoveObserver(CFRunLoopGetMain(), commitWatch, .commonModes) }
        commitWatch = nil
        scroll = nil
        held = []
    }

    /// Forget the place: the chat is about to scroll on purpose.
    func release() {
        held = []
        arrival = nil
        reachedEnd = false
    }

    /// The reader is at the top now, not at an end once reached.
    func leaveEnd() { reachedEnd = false }

    /// The geometry says a reader who was not following has reached the
    /// end. It is read before the place is put back, so content folding
    /// above them reads the same: `arrived` runs after the next settle, and
    /// only if the end is still within reach.
    func whenSettled(_ arrived: @escaping () -> Void) {
        arrival = arrived
        // A turn of the run loop, in case this one has already settled.
        DispatchQueue.main.async {}
    }

    /// Put the newest on the lower edge.
    func toEnd() {
        guard let scroll else { return }
        // Again while the rows it lands on grow the content under it.
        for _ in 0..<4 {
            let height = scroll.contentSize.height
            move(to: height)
            scroll.layoutIfNeeded()
            if scroll.contentSize.height == height { break }
        }
        land()
    }

    private var landing: CADisplayLink?
    private var landedFrames = 0
    private var landingFrames = 0
    /// How many frames in a row the chat must stand at the end.
    static let landed = 30
    /// The most frames one watch lasts, should something keep moving it.
    static let landing = 120

    /// See the chat stay at the end it was put on. A `scrollTo` under way can
    /// write its last, older place after the correction on a busy phone, a few
    /// points short, which reads as near enough and was left there. Counted in
    /// frames, not seconds: after a stall that last write is one frame away.
    private func land() {
        landedFrames = 0
        guard landing == nil, scroll?.window != nil else { return }
        let link = CADisplayLink(target: self, selector: #selector(landStep))
        link.add(to: .main, forMode: .common)
        landing = link
        landingFrames = 0
    }

    @objc private func landStep() {
        // Theirs from here: a finger, a reader further up, or VoiceOver.
        guard scroll?.window != nil, !moving, !reading(),
              !UIAccessibility.isVoiceOverRunning else { return endLanding() }
        guard link == nil, !scrollingItself else { return }
        landingFrames += 1
        guard landingFrames <= Self.landing else { return endLanding() }
        // Further off than near enough is `CommChat.bottomStep`'s to judge.
        if gap > 0.5, Double(gap) <= CommChat.bottomSlack { return toEnd() }
        landedFrames += 1
        if landedFrames >= Self.landed { endLanding() }
    }

    private func endLanding() {
        landing?.invalidate()
        landing = nil
    }

    /// Whether the person is moving the chat: a finger or its fling.
    var moving: Bool {
        if touchedInTest { return true }
        guard let scroll else { return false }
        return scroll.isTracking || scroll.isDragging || scroll.isDecelerating
    }

    /// How far the reader is from the end.
    private var gap: CGFloat {
        guard let scroll else { return 0 }
        return scroll.contentSize.height + scroll.adjustedContentInset.bottom
            - (scroll.contentOffset.y + scroll.bounds.height)
    }

    private func scrolled() {
        guard !correcting else { return }
        let own = measure() == shape
        // A new size alone can move the offset too, and is no move.
        // Neither is a word of the offset with the offset where it was: the
        // bottom inset going as the button's line lifts the chat off the
        // phone's edge says one, and it is not the reader leaving.
        let at = scroll?.contentOffset.y ?? 0
        if at != lastTop, own || abs(at - lastTop) > 0.25 {
            reachedEnd = CommChat.reachedEnd(reachedEnd, gap: Double(gap), from: Double(lastGap),
                                             resized: !own)
        }
        lastGap = gap
        lastTop = at
        guard own else { return }
        capture()
    }

    private func confirmArrival() {
        guard let arrived = arrival, scroll != nil else { return }
        arrival = nil
        guard gap <= CommChat.bottomSlack else { return }
        DispatchQueue.main.async { arrived() }
    }

    /// The chat has settled: where it rests decides, so an arrival that was
    /// missed (a message or a resize in the same turn, or under a finger) is
    /// put right. Asked again a turn later, outside the layout pass.
    private func confirmRest() {
        lastGap = gap
        lastTop = scroll?.contentOffset.y ?? 0
        guard rested != nil, restsAtEnd else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self, self.restsAtEnd else { return }
            self.rested?(Double(self.gap) > CommChat.bottomSlack)
        }
    }

    private var restsAtEnd: Bool {
        scroll?.window != nil && reading() && !moving
            && CommChat.restsAtEnd(gap: Double(gap), reachedEnd: reachedEnd)
    }

    private func settle() {
        guard let scroll, scroll.window != nil else { return }
        defer {
            confirmArrival()
            confirmRest()
        }
        if moving, !reading(), let kept = anchorMark(), rowsMoved() {
            // A finger on a chat at its end: what lands below, and the oldest
            // row that leaves above for it, move no word from under it. The
            // end is followed once it lifts (`confirmRest`), also when the
            // finger only rested there and moved nothing.
            if lastGap <= CommChat.bottomSlack { reachedEnd = true }
            scroll.layoutIfNeeded()
            let moved = top(of: kept.mark) - kept.y
            if abs(moved) > 0.25 { move(to: scroll.contentOffset.y + moved) }
            capture()
            return
        }
        guard reading(), !held.isEmpty else {
            if held.isEmpty || sight(scroll) != seen { capture() }
            return
        }
        scroll.layoutIfNeeded()
        if moving {
            let now = measure()
            let shifted = (now.anchor - shape.anchor) + (now.top - shape.top)
            if now != shape, abs(shifted) > 0.25 { move(to: scroll.contentOffset.y + shifted) }
            capture()
            return
        }
        // A lazy stack may rebuild rows as the offset moves: try again until
        // the held message stands where it stood.
        for _ in 0..<4 {
            guard let kept = anchorMark() else {
                // Its row was dropped by a jump: go back to where we were.
                move(to: offset)
                scroll.layoutIfNeeded()
                if anchorMark() == nil { break }
                continue
            }
            let moved = top(of: kept.mark) - kept.y
            guard abs(moved) > 0.25 else { break }
            let wanted = scroll.contentOffset.y + moved
            let got = move(to: wanted)
            scroll.layoutIfNeeded()
            // No room to correct near an end: hold what was possible.
            if abs(got - wanted) > 0.25 {
                capture()
                return
            }
        }
        if anchorMark() == nil {
            capture()
            return
        }
        shape = measure()
        offset = scroll.contentOffset.y
    }

    /// The rows changed since the place was last read, not only the frame. One
    /// leaving above for an equal one below changes no height.
    private func rowsMoved() -> Bool {
        let now = measure()
        return abs(now.content - shape.content) > 0.25 || abs(now.anchor - shape.anchor) > 0.25
    }

    @discardableResult
    private func move(to y: CGFloat) -> CGFloat {
        guard let scroll else { return y }
        let start = -scroll.adjustedContentInset.top
        let end = max(start, scroll.contentSize.height + scroll.adjustedContentInset.bottom
                      - scroll.bounds.height)
        let to = min(end, max(start, y))
        correcting = true
        scroll.contentOffset = CGPoint(x: scroll.contentOffset.x, y: to)
        correcting = false
        return to
    }

    private func live() -> [ChatPlaceMarkView] {
        guard let scroll else { return [] }
        return marks.allObjects.filter { $0.window != nil && $0.isDescendant(of: scroll) }
    }

    private func anchorMark() -> (mark: ChatPlaceMarkView, y: CGFloat)? {
        let marks = live()
        for kept in held {
            if let mark = marks.first(where: { $0.id == kept.id }) { return (mark, kept.y) }
        }
        return nil
    }

    /// Hold what is on screen now: the messages from the top of the chat
    /// down, then the one the top cuts through.
    private func capture() {
        guard let scroll else { return }
        let ceiling = top(of: scroll)
        let floor = ceiling + scroll.bounds.height
        let visible = live()
            .map { (id: $0.id, y: top(of: $0), height: $0.bounds.height) }
            .filter { $0.y < floor && $0.y + $0.height > ceiling }
            .sorted { $0.y < $1.y }
        let ordered = visible.filter { $0.y >= ceiling - 0.5 } + visible.filter { $0.y < ceiling - 0.5 }
        held = ordered.map { Held(id: $0.id, y: $0.y) }
        shape = measure()
        offset = scroll.contentOffset.y
        // Every capture says so, whichever way it came: a chat back at a spot
        // seen long ago must not keep the places read somewhere else since.
        seen = sight(scroll)
    }

    private func sight(_ scroll: UIScrollView) -> [CGFloat] {
        [scroll.contentSize.height, scroll.bounds.height, scroll.contentOffset.y, top(of: scroll)]
    }

    private func measure() -> Shape {
        guard let scroll else { return Shape() }
        var out = Shape(content: scroll.contentSize.height, frame: scroll.bounds.height,
                        top: top(of: scroll))
        if let kept = anchorMark() {
            out.anchor = kept.mark.convert(kept.mark.bounds, to: scroll).minY
        }
        return out
    }

    /// A view's top on the page: in the outermost view a controller owns, so
    /// a sheet being dragged moves the whole page and is never fought.
    private func top(of view: UIView) -> CGFloat {
        var page: UIView?
        var next: UIView? = scroll
        while let at = next {
            if at.next is UIViewController { page = at }
            next = at.superview
        }
        // The scroll view's own bounds move with its offset: ask its parent.
        if view === scroll, let parent = view.superview {
            return parent.convert(view.frame, to: page).minY
        }
        return view.convert(view.bounds, to: page).minY
    }
}

/// Behind the button over a scrolled-up chat: what it says and what it does,
/// for the hosted tests, which have no accessibility tree to ask.
final class ChatPillMarkView: UIView {
    var spoken = ""
    var press: () -> Void = {}
}

/// Where one of the field's side of the screen stands (`ask`, `field`,
/// `strip-jump`), so a hosted test can see the jump button meets none.
final class ChatFrameMarkView: UIView {
    var kind = ""
}

struct ChatFrameMark: UIViewRepresentable {
    let kind: String

    func makeUIView(context: Context) -> ChatFrameMarkView {
        let view = ChatFrameMarkView()
        view.isUserInteractionEnabled = false
        view.kind = kind
        return view
    }

    func updateUIView(_ view: ChatFrameMarkView, context: Context) { view.kind = kind }
}

struct ChatPillMark: UIViewRepresentable {
    let spoken: String
    let press: () -> Void

    func makeUIView(context: Context) -> ChatPillMarkView {
        let view = ChatPillMarkView()
        view.isUserInteractionEnabled = false
        updateUIView(view, context: context)
        return view
    }

    func updateUIView(_ view: ChatPillMarkView, context: Context) {
        view.spoken = spoken
        view.press = press
    }
}

/// Behind one message: where it is on screen. Takes no press.
final class ChatPlaceMarkView: UIView {
    var id = 0
}

struct ChatPlaceMark: UIViewRepresentable {
    let id: Int
    let keeper: ChatPlaceKeeper

    func makeUIView(context: Context) -> ChatPlaceMarkView {
        let view = ChatPlaceMarkView()
        view.isUserInteractionEnabled = false
        view.id = id
        keeper.add(view)
        return view
    }

    func updateUIView(_ view: ChatPlaceMarkView, context: Context) {
        view.id = id
        keeper.add(view)
    }
}

/// Inside the chat's scroll content: hands the keeper its scroll view.
struct ChatPlaceProbe: UIViewRepresentable {
    let keeper: ChatPlaceKeeper

    final class View: UIView {
        var keeper: ChatPlaceKeeper?
        override func didMoveToWindow() {
            super.didMoveToWindow()
            if window == nil { keeper?.detach() } else { join() }
        }
        override func layoutSubviews() {
            super.layoutSubviews()
            join()
        }
        private func join() {
            guard window != nil else { return }
            var next = superview
            while let at = next {
                if let scroll = at as? UIScrollView {
                    keeper?.attach(scroll)
                    return
                }
                next = at.superview
            }
        }
    }

    func makeUIView(context: Context) -> View {
        let view = View()
        view.isUserInteractionEnabled = false
        view.keeper = keeper
        return view
    }

    func updateUIView(_ view: View, context: Context) { view.setNeedsLayout() }
}

/// The chat's colours: the cyber cursor's green (`CyberLook.cursorHex` on
/// the Mac) for the caret, the tail and the thinking pulse.
enum CommPhoneLook {
    static let cyber = LookColor(
        dark: LookRGBA(0x50E080), light: LookRGBA(0x156B37),
        darkContrast: LookRGBA(0x50E080), lightContrast: LookRGBA(0x0E5529)).adaptive
    /// "Your turn": the one blue, apart from the working green by hue and
    /// by lightness (`CommChat.Phase`).
    static let turn = LookColor(
        dark: LookRGBA(0x7CB4FF), light: LookRGBA(0x1F5AA8),
        darkContrast: LookRGBA(0x7CB4FF), lightContrast: LookRGBA(0x123E7A)).adaptive

    /// A phase's colour, the Mac's (`CommPhaseBar.tint`).
    static func tint(_ phase: CommChat.Phase) -> Color {
        switch phase {
        case .working, .starting: return cyber
        case .needsYou: return ChatInk.needsYou
        case .yourTurn: return turn
        case .ended: return ChatInk.faint
        }
    }
    static let personFill = ChatInk.accent.opacity(0.14)
    static let personStroke = ChatInk.accent.opacity(0.38)
}

/// Lead Agents' mark beside its bubbles: the tab's own portrait
/// (`Cast.leadFace(nickname:)`), the monogram only where the art is missing.
/// Decorative.
struct CommPhoneBadge: View {
    var size: CGFloat = 26
    var nickname: String = ""
    var body: some View {
        ZStack {
            Circle().fill(ChatInk.accent.opacity(0.16))
            if let face = Cast.portrait(Cast.leadFace(nickname: nickname)) {
                Image(uiImage: face)
                    .resizable()
                    .interpolation(.high)
                    .aspectRatio(contentMode: .fill)
                    .clipShape(Circle())
            } else {
                Text("LA")
                    .font(Theme.mono(size * 0.34, weight: .bold))
                    .foregroundStyle(ChatInk.accent)
            }
            Circle().stroke(ChatInk.accent.opacity(0.55), lineWidth: 1)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The header's state pill (19 Dec 2026): a dot and the phase's word
/// (`CommChat.phaseWord`) in the phase's colour, hollow once ended.
struct CommPhonePhasePill: View {
    let phase: CommChat.Phase

    var body: some View {
        let tint = CommPhoneLook.tint(phase)
        HStack(spacing: 6) {
            Circle()
                .fill(phase == .ended ? Color.clear : tint)
                .overlay(Circle().stroke(tint, lineWidth: 1.5))
                .frame(width: 7, height: 7)
                .accessibilityHidden(true)
            Text(CommChat.phaseWord(phase))
                .font(Theme.Text.micro.mono(.bold))
                .foregroundStyle(tint)
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 3)
        .background(Capsule().fill(tint.opacity(0.10)))
        .overlay(Capsule().stroke(tint.opacity(0.7), lineWidth: 1))
    }
}

/// The line under the header: a glow that sweeps while working (still
/// under Reduce Motion or off screen), the alarm colour while a person is
/// waited on, the plain hairline otherwise.
struct CommPhoneSweep: View {
    let phase: CommChat.Phase
    var ticking: Bool = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        let tint = CommPhoneLook.tint(phase)
        switch phase {
        case .working where ticking && scenePhase == .active && !reduceMotion:
            // A 140 pt glow crossing in 1.6 s (`LayerLoopView`).
            LayerLoop(kind: .sweep, tint: tint, moving: true)
                .frame(height: 2)
                .accessibilityHidden(true)
        case .working:
            Rectangle().fill(tint.opacity(0.6)).frame(height: 2).accessibilityHidden(true)
        case .needsYou:
            Rectangle().fill(tint).frame(height: 2).accessibilityHidden(true)
        default:
            Rectangle().fill(ChatInk.hair).frame(height: 1).accessibilityHidden(true)
        }
    }
}

/// The working line at the foot of the chat while the agent runs
/// (`CommChat.liveStep`): the caret, the step under way, then "step 7 ·
/// 1m 42s" counted from the person's message.
struct ChatWorkingLine: View {
    let step: CommChat.LiveStep
    var ticking: Bool = true
    var name: String = CommChat.title
    @State private var appeared = Date()
    @Environment(\.scenePhase) private var scenePhase

    private var start: Date {
        step.since > 0 ? Date(timeIntervalSince1970: step.since) : appeared
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 8) {
                CommPhoneCaret()
                Text(step.line.isEmpty ? "thinking" : step.line)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(CommPhoneLook.cyber)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Group {
                if ticking, scenePhase == .active {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        let _ = CommChatView.tick()
                        elapsed(at: context.date)
                    }
                } else {
                    // Out of sight: no clock runs.
                    elapsed(at: Date())
                }
            }
            .padding(.leading, 15)
        }
        .padding(.top, 2)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(step.line.isEmpty ? "\(name) is working"
                            : "\(name) is working: \(step.line), \(CommChat.stepCount(step.count))")
        .onAppear { appeared = Date() }
    }

    private func elapsed(at date: Date) -> some View {
        let t = date.timeIntervalSince(start)
        return Text(step.count > 0 ? "\(CommChat.stepCount(step.count)) · \(CommChat.duration(t))"
                                   : CommChat.duration(t))
            .font(Theme.Text.micro.mono().monospacedDigit())
            .foregroundStyle(ChatInk.faint)
    }
}

/// A line Dark Army typed itself, folded to one quiet row with its time
/// inside; a tap shows the words verbatim and a second tap folds it.
struct ChatFoldRow: View {
    /// A centred pill, 44 pt, on the Chief's and a lead's chat.
    var pill = false
    let fold: CommChat.Fold
    let text: String
    let ts: Double
    let open: Bool
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    let toggle: () -> Void

    private var words: String {
        CommChat.foldLine(fold) + (ts > 0 ? " \u{00B7} " + CommChat.clock(ts) : "")
    }

    private var line: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Image(systemName: open ? "chevron.down" : "chevron.right")
                .accessibilityHidden(true)
                .font(Theme.Text.micro.mono())
            Text(words)
                .font(Theme.Text.micro.mono())
                .multilineTextAlignment(.leading)
            if !pill { Spacer(minLength: 0) }
        }
        .foregroundStyle(ChatInk.subtle)
        .padding(.horizontal, pill ? 14.0 : 0.0)
        .frame(minHeight: pill ? Look.Size.target : 0)
        .background { if pill { Capsule().fill(Look.raised) } }
        .frame(maxWidth: .infinity, alignment: pill ? .center : .leading)
        .contentShape(Rectangle())
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            DecryptButton(action: toggle) { line }
            .buttonStyle(.plain)
            .accessibilityLabel("\(CommChat.foldLabel(fold.kind)), from Dark Army, "
                                + (open ? "open" : "folded"))
            if open {
                Text(CommChat.linked(text, names: names, titles: titles))
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.dim)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Long press on the person's own message: Copy, Edit and send again, Share.
private struct OwnMessageMenu: ViewModifier {
    let on: Bool
    let text: String
    let copy: (String) -> Void
    let reuse: (String) -> Void

    static let editVerb = "Edit and send again"

    @ViewBuilder
    func body(content: Content) -> some View {
        if on {
            let words = SentPictures.split(text).words
            content.contextMenu {
                DecryptButton(action: { copy(words) }) { Label("Copy", systemImage: "doc.on.doc") }
                DecryptButton(action: { reuse(words) }) {
                    Label(Self.editVerb, systemImage: "pencil")
                }
                ShareLink(item: words) { Label("Share", systemImage: "square.and.arrow.up") }
            }
        } else {
            content
        }
    }
}

/// The receipt under a finished exchange's last reply (`CommChat.receipts`).
struct ChatReceiptLine: View {
    let text: String

    var body: some View {
        Text(text)
            .font(Theme.Text.micro.mono())
            .foregroundStyle(CommPhoneLook.turn)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityLabel(text.replacingOccurrences(of: "✓ ", with: ""))
    }
}

/// A green block caret that breathes; still under Reduce Motion.
struct CommPhoneCaret: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.agentChatterRunning) private var shown

    var body: some View {
        LayerLoop(kind: .breath(corner: 1.5, low: 0.45, seconds: 1.1, halo: true, sine: true),
                  tint: CommPhoneLook.cyber,
                  moving: shown && scenePhase == .active && !reduceMotion)
            .frame(width: 7, height: 14)
            .accessibilityHidden(true)
    }
}

/// A reply arriving whole (13 Dec 2026): a `CommChat.fadeIn` fade of the
/// finished text and, on the newest reply, a 2 pt green left edge held
/// `CommChat.edgeHold` seconds, then faded. `arrived` nil is history. Pure
/// functions of the arrival time, so a redraw never restarts them; reduced
/// motion cuts, never fades.
struct CommPhoneArrival: ViewModifier {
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
                        .fill(CommPhoneLook.cyber)
                        .frame(width: CommChat.edgeWidth)
                        .opacity(edge ?? CommChat.edgeOpacity(elapsed: elapsed))
                        .offset(x: -6)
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

// MARK: the chat's look, shared by Comm and every agent's Terminal screen

/// The person's message as the chat draws it: the pictures they sent above
/// only the words they typed (`SentPictures`), and under them any picture
/// those words name. Whatever compares or sends keeps the original text.
struct ChatPersonMessage: View {
    let client: PhoneClient
    let sessionId: String
    let text: String
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    var mark = ""
    var refused = false
    var pending = false
    var onTapWords: () -> Void = {}
    let onOpen: (PicturePick) -> Void

    /// Each message's words and pictures, worked out once: the chat is drawn
    /// again about once a second.
    @MainActor private static var memo: [String: SentPictures.Split] = [:]

    @MainActor static func split(_ text: String) -> SentPictures.Split {
        if let hit = memo[text] { return hit }
        let split = SentPictures.split(text)
        if memo.count > 500 { memo = [:] }
        memo[text] = split
        return split
    }

    var body: some View {
        let label = CommRules.chipLabel(for: text)
        let sent = label == nil ? Self.split(text)
            : SentPictures.Split(words: text, pictures: [])
        let named = label == nil ? ImageLinks.paths(in: sent.words) : []
        VStack(alignment: .trailing, spacing: 6) {
            if !sent.pictures.isEmpty {
                ChatThumbnails(client: client, sessionId: sessionId, paths: sent.pictures,
                               trailing: true, sent: true,
                               onOpen: { onOpen(PicturePick(sessionId: sessionId, path: $0,
                                                            sent: true)) })
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel(sent.words.isEmpty
                        ? SentPictures.spoken(pictures: sent.pictures.count, words: "") : "")
            }
            if label != nil || !sent.words.isEmpty || !mark.isEmpty {
                ChatPersonBubble(text: sent.words, mark: mark, refused: refused,
                                 pending: pending, label: label,
                                 names: names, titles: titles,
                                 pictures: sent.words.isEmpty ? 0 : sent.pictures.count)
                    .contentShape(Rectangle())
                    .onTapGesture { onTapWords() }
            }
            if !named.isEmpty {
                ChatThumbnails(client: client, sessionId: sessionId, paths: named,
                               trailing: true,
                               onOpen: { onOpen(PicturePick(sessionId: sessionId, path: $0)) })
            }
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
    }
}

/// A message that arrived changed, under the bubble that recorded it: the
/// mark, the two versions with the moved words lit, and the two ways on.
struct ChatChangedRow: View {
    let change: CommChat.Changed
    let canAsk: Bool
    let resend: () -> Void
    let keep: () -> Void
    @State private var open = false

    var body: some View {
        VStack(alignment: .trailing, spacing: 8) {
            DecryptButton(action: { open.toggle() }) {
                HStack(spacing: 5) {
                    Image(systemName: open ? "chevron.down" : "chevron.right")
                    Text(CommChat.changedMark)
                }
                .font(Theme.Text.micro.mono())
                .foregroundStyle(ChatInk.attention)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Your message \(CommChat.changedMark), "
                                + (open ? "both versions shown" : "show both versions"))
            if open {
                let marks = CommChat.wordMarks(typed: change.typed, arrived: change.arrived)
                version(CommChat.typedTitle, marks.typed)
                version(CommChat.receivedTitle, marks.arrived)
                DecryptButton(CommChat.resendTitle) { resend() }
                    .buttonStyle(.look(.plain, .small))
                    .disabled(!canAsk)
                DecryptButton(CommChat.keepTitle) { keep() }
                    .buttonStyle(.look(.plain, .small))
            }
        }
        .padding(.leading, 44)
        .frame(maxWidth: .infinity, alignment: .trailing)
    }

    private func version(_ title: String, _ words: [CommChat.WordMark]) -> some View {
        var line = AttributedString()
        for word in words {
            var part = AttributedString(word.word)
            if word.moved {
                part.foregroundColor = ChatInk.attention
                part.underlineStyle = .single
            }
            line.append(part)
            line.append(AttributedString(" "))
        }
        return VStack(alignment: .leading, spacing: 3) {
            Text(title.uppercased())
                .font(Theme.Text.micro.mono(.semibold))
                .foregroundStyle(ChatInk.faint)
            Text(line)
                .font(Theme.Text.body.prose())
                .foregroundStyle(ChatInk.dim)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The person's words: a soft rounded bubble on the right, the Claude app's
/// shape. A message not yet in the journal is drawn dimmer with its mark
/// under it — *sending…*, *sent*, or the Mac's refusal in orange.
struct ChatPersonBubble: View {
    let text: String
    var mark = ""
    var refused = false
    var pending = false
    /// One of the Chief Agent's buttons (`CommRules.chipLabel`): its name is
    /// drawn, small, in place of the long line that went to him.
    var label: String? = nil
    var names: [CommChat.NameRef] = []
    var titles: [String: String] = [:]
    /// How many pictures are drawn above the words, for what is read out.
    var pictures = 0

    private var spoken: String {
        let text = CommChat.named(self.text, names: names, titles: titles, full: true)
        if let label {
            return mark.isEmpty ? "You pressed \(label)" : "You pressed \(label), \(mark)"
        }
        if pictures > 0 {
            let said = SentPictures.spoken(pictures: pictures, words: text)
            return mark.isEmpty ? said : "\(said), \(mark)"
        }
        return mark.isEmpty ? "You: \(text)" : "You, \(mark): \(text)"
    }

    var body: some View {
        HStack {
            Spacer(minLength: 44)
            VStack(alignment: .trailing, spacing: 4) {
                if let label {
                    Text(label)
                        .font(Theme.Text.meta.mono(.medium))
                        .foregroundStyle(ChatInk.accent)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 7)
                        .background(RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(CommPhoneLook.personFill.opacity(pending ? 0.6 : 1)))
                        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .stroke(refused ? ChatInk.attention : Color.clear,
                                    style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                } else if !text.isEmpty {
                    // A person's words are sentences: prose at body size, the
                    // Claude app's own bubble (UI audit Q6). Mono stays for the
                    // agent's replies, which quote paths and commands.
                    Text(CommChat.linked(text, names: names, titles: titles))
                        .font(Theme.Text.body.prose())
                        .foregroundStyle(pending ? ChatInk.dim : ChatInk.text)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 10)
                        .background(RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .fill(CommPhoneLook.personFill.opacity(pending ? 0.6 : 1)))
                        .overlay(RoundedRectangle(cornerRadius: 18, style: .continuous)
                            .stroke(refused ? ChatInk.attention : Color.clear,
                                    style: StrokeStyle(lineWidth: 1, dash: [4, 3])))
                }
                if !mark.isEmpty {
                    Text(mark)
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(refused ? ChatInk.attention : ChatInk.faint)
                        .multilineTextAlignment(.trailing)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 6)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(spoken)
    }
}

/// The agent's name above a run of its turns: a small green mark and the
/// name, drawn once per run (`CommChat.opensRun`). Decorative mark.
struct ChatAgentHeader: View {
    let name: String

    var body: some View {
        HStack(spacing: 6) {
            Text("✻")
                .font(Theme.Text.meta.mono(.bold))
                .foregroundStyle(CommPhoneLook.cyber)
                .accessibilityHidden(true)
            Text(name)
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(ChatInk.dim)
        }
    }
}

/// One live subagent as its own working line (5 Dec 2026): the green caret,
/// the helper's trade and piece of work (`CommChat.helperLine`) and a
/// chevron; a tap opens its facts (`CommChat.helperFacts`) beneath. A nested
/// helper is indented by its depth.
struct ChatHelperLine: View {
    let helper: CommChat.Helper
    let open: Bool
    let toggle: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            DecryptButton(action: toggle) {
                HStack(spacing: 8) {
                    CommPhoneCaret()
                    Text(CommChat.helperLine(helper))
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(CommPhoneLook.cyber)
                        .fixedSize(horizontal: false, vertical: true)
                        .multilineTextAlignment(.leading)
                    Text(open ? "▾" : "▸")
                        .font(Theme.Text.micro.mono())
                        .foregroundStyle(ChatInk.faint)
                }
                .frame(minHeight: 44, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Helper \(CommChat.helperLine(helper)) is working")
            .accessibilityHint(open ? "Hides its details" : "Shows its details")
            if open {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(Array(CommChat.helperFacts(helper).enumerated()), id: \.offset) { _, fact in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(fact.first ?? "")
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(ChatInk.faint)
                                .frame(width: 74, alignment: .leading)
                            Text(fact.last ?? "")
                                .font(Theme.Text.micro.mono())
                                .foregroundStyle(ChatInk.dim)
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .padding(12)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(ChatInk.raised))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(ChatInk.hair, lineWidth: 1))
            }
        }
        .padding(.leading, CGFloat(min(helper.depth, 3)) * 14)
    }
}

/// A folded run of tool steps — a quiet pill with a chevron, opened by a tap.
struct ChatStepsPill: View {
    let line: String
    let open: Bool

    var body: some View {
        HStack(spacing: 6) {
            Text(line)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.dim)
                .fixedSize(horizontal: false, vertical: true)
            Text(open ? "▾" : "▸")
                .font(Theme.Text.micro.mono())
                .foregroundStyle(Theme.faint)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(Capsule().fill(Theme.raised))
        .overlay(Capsule().stroke(Theme.hair, lineWidth: 1))
        .frame(minHeight: 44, alignment: .leading)
        .contentShape(Rectangle())
    }
}

extension View {
    /// The card a waiting ask sits in: rounded, edged in the attention tone.
    /// Off, the content is drawn bare.
    @ViewBuilder
    func chatAskCard(_ on: Bool = true) -> some View {
        if on { askCarded } else { self }
    }

    private var askCarded: some View {
        self
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .fill(ChatInk.attention.opacity(0.08)))
            .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous)
                .stroke(ChatInk.attention.opacity(0.5), lineWidth: 1))
    }
}

/// A permission ask inside the chat: what the agent wants to run, and Allow
/// and Deny — the press holds the verdict five seconds behind an Undo
/// (`VerdictHold`, shared with Needs you, UI audit B2), then sends the one
/// `permission_verdict` the agent screen and Needs you send — or the Mac's
/// note where the phone cannot answer it (a Codex approval; a Grok terminal
/// Dark Army does not host).
struct ChatPermissionCard: View {
    let prompt: PermissionPrompt
    @ObservedObject var client: PhoneClient
    @ObservedObject private var verdicts = VerdictHold.shared
    @State private var inPlay: String?
    @State private var note = ""
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("wants to run \(prompt.toolName.isEmpty ? "a tool" : prompt.toolName)")
                .font(Theme.Text.meta.mono(.semibold))
                .foregroundStyle(ChatInk.attention)
                .fixedSize(horizontal: false, vertical: true)
            if !prompt.detail.isEmpty {
                // The command in a dark well.
                Text(prompt.detail)
                    .font(Theme.Text.meta.mono())
                    .foregroundStyle(ChatInk.text)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(ChatInk.well))
            }
            if prompt.answerable {
                // Needs you's pair, byte for byte (UI audit Q2): Deny
                // leading, Allow trailing, equal halves, 48pt, 12pt apart.
                HStack(spacing: PermissionVerdictRow.spacing) {
                    button("deny").buttonStyle(AlarmOutline(variant: .danger))
                    button("allow").buttonStyle(AlarmOutline(variant: .primary))
                }
                // The pair is drawn for dark screens: on a light one it
                // brings its own dark ground, or Deny fades away.
                .padding(scheme == .light ? 8 : 0)
                .background(scheme == .light ? Theme.bg : Color.clear,
                            in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            } else if !prompt.answerNote.isEmpty {
                Text(prompt.answerNote)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.dim)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !note.isEmpty {
                Text(note)
                    .font(Theme.Text.micro.mono())
                    .foregroundStyle(ChatInk.attention)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .chatAskCard()
    }

    /// Needs you's half, word for word: unheld the verdict; held, the
    /// pressed half says so (inert) and the other half is Undo.
    private func button(_ behavior: String) -> some View {
        let requestId = prompt.requestId
        let held = verdicts.behavior(for: requestId)
        let label: String
        let spoken: String
        if inPlay == behavior {
            label = client.queueMark(for: prompt.sessionId) ?? "SENDING…"
            spoken = label
        } else if let held {
            label = held == behavior ? PhoneInboxVerdict.heldLabel(behavior)
                : PhoneInboxVerdict.undoLabel
            spoken = held == behavior ? PhoneInboxVerdict.heldSpoken(behavior)
                : PhoneInboxVerdict.undoSpoken(held)
        } else {
            label = PhoneInboxVerdict.pressLabel(behavior)
            spoken = PhoneInboxVerdict.pressSpoken(behavior)
        }
        return DecryptButton(action: {
            if let held {
                if held != behavior { verdicts.undo(requestId: requestId) }
                return
            }
            Task { await hold(behavior, requestId: requestId) }
        }) {
            Text(label).frame(maxWidth: .infinity)
        }
        .disabled(inPlay != nil || held == behavior)
        .frame(minHeight: 44)
        .accessibilityLabel(spoken)
    }

    /// Face ID at the press when away, then the ask read again, then the
    /// hold: the order every other Allow takes.
    private func hold(_ behavior: String, requestId: String) async {
        guard await AskPress.shared.passes(client) else {
            note = ReceiptLedger.faceNeededLine
            return
        }
        guard verdicts.behavior(for: requestId) == nil,
              client.snapshot.permissions.contains(where: { $0.requestId == requestId })
        else { return }
        note = ""
        verdicts.hold(requestId: requestId, behavior: behavior) {
            inPlay = behavior
            Task {
                let result = await client.enqueue(
                    action: PhoneActions.permissionVerdict,
                    fields: ["request_id": requestId, "behavior": behavior],
                    scope: prompt.sessionId)
                if result.ok { note = "" } else { inPlay = nil; note = result.detail }
            }
        }
    }
}

/// The empty chat's backdrop: the panel's `CommMatrixRainMac` on the phone —
/// slow green glyph columns behind the welcome, faded at the edges, still
/// under Reduce Motion and paused while the Comm tab is not showing.
struct CommMatrixRainPhone: View {
    var paused: Bool = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 15, paused: paused || reduceMotion)) { context in
            let _ = CommChatView.tick()
            Canvas { ctx, size in
                CommMatrixRain.paint(&ctx, size: size,
                                     time: reduceMotion ? 0 : context.date.timeIntervalSinceReferenceDate,
                                     font: Theme.mono(CommMatrixRain.glyphSize), head: ChatInk.text,
                                     trail: CommPhoneLook.cyber)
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

    static func paint(_ ctx: inout GraphicsContext, size: CGSize, time: Double,
                      font: Font, head: Color, trail trailColor: Color) {
        let cols = Int(size.width / cell.width) + 1
        let rows = Int(size.height / cell.height) + 1
        let span = rows + trail
        let lit = glyphs.map { ctx.resolve(Text($0).font(font).foregroundColor(trailColor)) }
        let bright = glyphs.map { ctx.resolve(Text($0).font(font).foregroundColor(head)) }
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

/// Where a copy goes: the general pasteboard, as plain text.
enum CommClipboard {
    static func copy(_ text: String) { UIPasteboard.general.string = text }
}

/// A centred day mark between hairlines: "Today", "Yesterday", "Fri 11 Dec"
/// (`CommChat.dayLabel`), the Mac's divider drawn for the phone.
struct CommPhoneDayDivider: View {
    let label: String

    var body: some View {
        HStack(spacing: 10) {
            Rectangle().fill(ChatInk.line).frame(height: 1)
            Text(label)
                .font(Theme.Text.micro.mono())
                .foregroundStyle(ChatInk.subtle)
            Rectangle().fill(ChatInk.line).frame(height: 1)
        }
        .padding(.vertical, 4)
        .accessibilityElement(children: .combine)
    }
}

private struct ChatDockHeightKey: PreferenceKey {
    static let defaultValue: Double = 0
    static func reduce(value: inout Double, nextValue: () -> Double) { value = max(value, nextValue()) }
}

/// A plain reply reads as one element; a card keeps each of its buttons.
private struct CommPhoneSpoken: ViewModifier {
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

extension PhoneSheetRouter {
    /// A press on a card's name or button in the chat: opens the board's copy,
    /// else (an older finished card) the one the Mac answers with. False opens
    /// nothing, and the caller says so.
    func openCard(named id: String, board: BoardCard?,
                  fetch: (String) async -> BoardCard?) async -> Bool {
        var card = board
        if card == nil { card = await fetch(id) }
        guard let card, card.id == id else { return false }
        show(.card(card))
        return true
    }
}
