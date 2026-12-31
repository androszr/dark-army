import Combine
import Foundation
import WidgetKit

/// Polls the Mac every 4s while foregrounded: one sealed `state` frame to
/// `/api/home` under the pairing's home key (`HomeChannel`), then a sealed
/// `usage` frame on the same host. A missed usage fetch keeps the last bars
/// and does not mark the Mac unreachable. No device token travels — the seal
/// is the proof, and a copied header buys nothing.
/// No SSE: iOS suspends sockets when the app backgrounds, so a held stream
/// dies invisibly and a stale screen looks live.
/// The away standing, published once for every surface that draws it.
///
/// A singleton mirror of `PhoneClient.via` / `leaseExpiresAt` rather than
/// two more parameters threaded through every tab scaffold: exactly one
/// object produces this state, the top bar on every tab consumes it, and
/// the scaffolds in between have nothing to say about it.
@MainActor
final class AwayState: ObservableObject {
    static let shared = AwayState()

    @Published var via: PhoneClient.Via = .lan
    @Published var leaseExpiresAt: Double = 0
    /// The socket lane's standing, one word (`connecting` / `open`) or
    /// empty when there is no line — the profile's row. A word, never an
    /// address and never a health record.
    @Published var socket: String = ""
    /// Whether this phone holds the relay's pass — the profile's `relay pass`
    /// row. A bool, never the pass; stamped by `PhoneClient` alone.
    @Published var passHeld: Bool = false

    /// Whether an acting control should be offered. At home, always; away,
    /// only inside the lease window. The Mac still re-checks per write.
    var canAct: Bool {
        via == .lan || leaseExpiresAt > Date().timeIntervalSince1970
    }
}

/// The reconnection standing: what the poll loop is doing between polls.
/// Every field is stamped by `PhoneClient.noteAttempt` and by nothing
/// else — a view that counted its own attempts or ran its own clock would
/// drift from the loop the moment iOS suspended the app.
struct LinkAttempt: Equatable {
    /// Consecutive polls that did not land. Zero means the last one did.
    var failures: Int = 0
    /// When the loop's own sleep ends — `Date()` plus the pause it took.
    var nextAttemptAt: Date?
    /// That pause, in whole seconds. The progress element's denominator.
    var waitSeconds: Int = 0
    /// The way the next attempt will go, from the same `via` read that
    /// chose the pause. Never re-derived in a view.
    var route: PhoneClient.Via = .lan
}

/// The two clocks a quiet check-in moves, kept off `PhoneClient`'s own
/// publisher: a poll the Mac answers "unchanged" still stamps them (the stale
/// banner and the "as of" line read them), but the Board,
/// Fleet and Needs you tabs observe the client and must not redraw for a
/// timestamp. Written only by `PhoneClient`; observed by `LinkBanners`, the
/// profile and the catch-up screen.
@MainActor
final class LinkClock: ObservableObject {
    /// When this phone last got a 200 - its own clock, never the snapshot's.
    @Published var lastHeard: Date?
    /// When the picture on screen was decoded - a live poll's `Date()`, or the
    /// held picture's own stamp.
    @Published var pictureAsOf: Date?
    /// What the running check-in is doing (`PhoneClient.Phase`), or "".
    @Published var phase = ""
    /// The widget write's report line (`ok <stamp>`); the stamp moves every
    /// poll, so it is published here and not on the client.
    @Published var widgetWriteReport = ""
}

/// A small, capped, in-memory memo of the last good answer to a sealed read,
/// so a screen opens on the copy it had and revalidates behind it. Keyed on
/// the request's kind and every argument it carries, so a different `q` or
/// `root` is a different entry. Pairing-scoped: another Mac's answers are
/// dropped. A failed refresh never writes here, so the held copy survives.
@MainActor
final class ReadMemo {
    private var entries: [String: Any] = [:]
    /// Least recently used first.
    private var order: [String] = []
    private var token = ""
    let capacity: Int

    init(capacity: Int = 24) { self.capacity = capacity }

    static func key(_ kind: String, _ args: [String: String] = [:]) -> String {
        ([kind] + args.keys.sorted().map { "\($0)=\(args[$0] ?? "")" })
            .joined(separator: "\u{1f}")
    }

    func held<T>(_ key: String, as type: T.Type = T.self) -> T? {
        guard let value = entries[key] as? T else { return nil }
        order.removeAll { $0 == key }
        order.append(key)
        return value
    }

    func hold(_ value: Any, for key: String) {
        entries[key] = value
        order.removeAll { $0 == key }
        order.append(key)
        while order.count > capacity {
            entries[order.removeFirst()] = nil
        }
    }

    var count: Int { entries.count }

    /// A pairing to another Mac starts empty.
    func adopt(_ newToken: String) {
        if newToken != token { forget(); token = newToken }
    }

    func forget() {
        entries = [:]
        order = []
        token = ""
    }
}

/// The lookups the screens make over and over, built once per snapshot
/// change (`PhoneClient.snapshot`'s `didSet`). Every rule is the one it
/// replaces, rung for rung: first match in bucket order wins.
struct SnapshotIndex {
    var decisionItems: [PhoneInboxItem] = []
    /// `Snapshot.agents.all` order: waiting, running, sleeping, finished, abandoned.
    var agentBySession: [String: Agent] = [:]
    /// `Agents.row(session:)` order: running, waiting, sleeping, finished.
    var rowBySession: [String: (Agent, String)] = [:]
    /// `Board.card(forSession:)`'s two rungs.
    private var boundCard: [String: BoardCard] = [:]
    private var refiningCard: [String: BoardCard] = [:]
    /// The first card of each id, as `board.cards.first { $0.id == … }` finds it.
    private var cardByID: [String: BoardCard] = [:]
    /// Each card's *sooner* slot (`PhoneCardReorder`), so a Board row looks
    /// it up instead of scanning the whole board for its neighbours.
    private var soonerByID: [String: PhoneCardReorder.Slot] = [:]

    init() {}

    init(_ snapshot: Snapshot) {
        decisionItems = PhoneInbox.items(from: snapshot)
        for agent in snapshot.agents.all where agentBySession[agent.sessionId] == nil {
            agentBySession[agent.sessionId] = agent
        }
        let buckets: [(String, [Agent])] = [
            ("running", snapshot.agents.running),
            ("waiting", snapshot.agents.waiting),
            ("sleeping", snapshot.agents.sleeping),
            ("finished", snapshot.agents.finished),
        ]
        for (name, rows) in buckets {
            for agent in rows where !agent.sessionId.isEmpty
                && rowBySession[agent.sessionId] == nil {
                rowBySession[agent.sessionId] = (agent, name)
            }
        }
        for card in snapshot.board.cards {
            if cardByID[card.id] == nil { cardByID[card.id] = card }
            if !card.sessionId.isEmpty, boundCard[card.sessionId] == nil {
                boundCard[card.sessionId] = card
            }
            if card.isRefining, !card.refineSessionId.isEmpty,
               refiningCard[card.refineSessionId] == nil {
                refiningCard[card.refineSessionId] = card
            }
        }
        // Each column as drawn, once: a card's neighbour is the one above it
        // in the same project (`Board.reorderNeighbours`' rule).
        let board = snapshot.board
        for column in Set(board.cards.map(\.column)) {
            var above: [String: BoardCard] = [:]
            for card in board.projectScreenCards(in: column) where card.column == column {
                if let one = above[card.project],
                   let slot = PhoneCardReorder.slot(
                    moving: card.id, up: true, column: column,
                    in: [(id: one.id, priority: one.priority),
                         (id: card.id, priority: card.priority)]) {
                    soonerByID[card.id] = slot
                }
                above[card.project] = card
            }
        }
    }

    func sooner(id: String) -> PhoneCardReorder.Slot? { soonerByID[id] }

    func card(id: String) -> BoardCard? { cardByID[id] }

    func card(forSession id: String) -> BoardCard? {
        guard !id.isEmpty else { return nil }
        return boundCard[id] ?? refiningCard[id]
    }
}

@MainActor
final class PhoneClient: ObservableObject {
    @Published var snapshot = Snapshot() {
        // Everything below is a pure fold of the snapshot, so it is run once
        // per change here and read by every screen, never once per body.
        didSet { index = SnapshotIndex(snapshot) }
    }
    /// What the snapshot folds to: the Needs you list and the by-session
    /// lookups. Not `@Published` - it moves only with `snapshot`, which
    /// already publishes, and `didSet` has run before any body re-reads it.
    private(set) var index = SnapshotIndex()
    /// `snapshot.decisionItems`, stored.
    var decisionItems: [PhoneInboxItem] { index.decisionItems }
    /// `snapshot.needsYouCount`, off the stored list.
    var needsYouCount: Int {
        snapshot.needsYou.available ? snapshot.needsYou.count : index.decisionItems.count
    }
    /// `snapshot.agents.row(session:)` in one lookup.
    func fleetRow(session: String) -> (Agent, String)? { index.rowBySession[session] }
    /// The row for a session in any bucket (`AgentDetailView.agent`'s walk).
    func agent(session: String) -> Agent? { index.agentBySession[session] }
    /// `snapshot.board.cards.first { $0.id == id }` in one lookup.
    func boardCard(id: String) -> BoardCard? { index.card(id: id) }
    /// `snapshot.board.card(forSession:)` in one lookup.
    func boardCard(forSession id: String) -> BoardCard? { index.card(forSession: id) }
    @Published var usage: [UsageBar] = []
    /// The Mac's diary (`GET /api/log`, the sealed `log` kind), newest first,
    /// merged by id and pruned locally to a day / 500. Fetched behind a state
    /// 200 every `logInterval`, and on demand by the Fleet tab.
    @Published private(set) var log: [LogEntry] = []
    private var lastLogFetch = Date.distantPast
    /// True for the whole of `backgroundRefresh`: the diary is never fetched
    /// with nobody watching, and the widget reads nothing new.
    private var backgroundRun = false
    /// The Needs you count the last live foreground poll showed; nil until
    /// the first one, so the first load buzzes nothing.
    private var liveNeedsYouCount: Int?
    @Published var attribution = UsageAttribution()
    @Published var status: Status = .idle {
        didSet { noteStatusForUsage(from: oldValue) }
    }
    @Published var lastError = ""
    /// How the reconnection is going, for the screen to read. Written only
    /// by `noteAttempt` and cleared by `stop()`.
    @Published private(set) var link = LinkAttempt()
    /// The last check-in reached nothing and something at the home address
    /// refused this phone without proof (`DoorRefusal`).
    @Published private(set) var doorRefuses = false
    /// Whether this check-in's home look met that refusal.
    private var doorRefusalMet = false
    /// What the running check-in is doing right now, in words, or "" between
    /// check-ins. Stamped by `notePhase` at each rung of `pollOnce` /
    /// `pollDirect` / `pollViaRelay` and cleared when `poll` finishes; the
    /// screen draws it and composes nothing.
    /// Read through `clock`: it changes twice per check-in, so it must not
    /// ride the client's own publisher (a quiet poll would redraw every tab).
    var phase: String { clock.phase }

    /// The check-in's rungs, in the words the screen shows. Written here,
    /// stamped by `notePhase` alone, held by no view.
    enum Phase {
        static let homeOnFile = "Looking for your Mac at home…"
        static func homeOther(_ n: Int, of total: Int) -> String {
            "Trying another home address (\(n) of \(total))…"
        }
        static let relayAsking = "Not at home. Asking your Mac through away access…"
        /// `rested` is false when the mailbox answered this process lately.
        static func relayWaiting(rested: Bool) -> String {
            rested
                ? "Your Mac has been asked. If it was resting, it answers within about half a minute…"
                : "Your Mac has been asked. The answer takes a few seconds…"
        }
        static let homeProbe = "Checking whether the Mac is on home Wi-Fi…"
        static let networkChanged = "The network changed. Asking your Mac again…"
        static let noNetwork = "This phone has no internet right now. Still looking for your Mac…"
    }
    /// When this phone last got a 200 — **its own clock**, never the
    /// snapshot's `generated_at`. Two machines' clocks drift, and clock skew
    /// must not fake staleness on a Mac that is answering perfectly.
    /// Read through `clock`, which publishes it apart from the client.
    var lastHeard: Date? { clock.lastHeard }
    /// The two clocks a quiet check-in moves (`LinkClock`).
    let clock = LinkClock()
    /// The multi-question dialog picks, shared by every `AnswerBox` on
    /// screen. Owned here so the "Needs you" row and the agent detail read
    /// one copy; pruned beside `pruneSettling`, at poll cadence.
    let answerDrafts = AnswerDrafts()
    /// The chats' unsent words and pictures (`ChatDrafts`), beside the answer
    /// drafts: a lock drops the screen, never these.
    let chatDrafts = ChatDrafts()

    /// Read the drafts file, from a view that exists only once unlocked.
    /// Every screen that reads or writes a draft calls it first; a second
    /// call costs nothing.
    func openChatDrafts() {
        if let token = record?.token { chatDrafts.open(pairingToken: token) }
    }

    /// Sessions whose half-typed answer moved to Chat, until their sheet
    /// says so.
    @Published private(set) var wordsMoved: Set<String> = []
    static let wordsMovedLine = "Your words are in Chat."

    /// The line for this session's sheet, once.
    func takeWordsMoved(session: String) -> String {
        guard wordsMoved.contains(session) else { return "" }
        wordsMoved.remove(session)
        return Self.wordsMovedLine
    }

    /// "Something else…" as it is typed: beside the picks for the sheet, and
    /// in the drafts file so neither a lock nor iOS ending the app takes it.
    func setOwnWords(_ words: String, session: String, question: String) {
        answerDrafts.setWords(AnswerDrafts.key(sessionId: session, questionId: question), words)
        chatDrafts.setText(words, for: ChatDrafts.ownKey(session, question))
    }

    /// The saved words of a question that is still open, back in its box.
    func restoreOwnWords(session: String, question: String) {
        openChatDrafts()
        let key = AnswerDrafts.key(sessionId: session, questionId: question)
        let saved = chatDrafts.text(ChatDrafts.ownKey(session, question))
        guard !saved.isEmpty, answerDrafts.entry(key).words.isEmpty else { return }
        answerDrafts.setWords(key, saved)
        answerDrafts.setWriting(key, true)
    }

    /// Sent: gone from both, and from the file at once.
    func clearOwnWords(session: String, question: String) {
        let key = AnswerDrafts.key(sessionId: session, questionId: question)
        answerDrafts.setWords(key, "")
        answerDrafts.setWriting(key, false)
        chatDrafts.clear(ChatDrafts.ownKey(session, question))
        chatDrafts.flushNow()
    }

    private func gatherOwnWords() {
        let a = snapshot.agents
        let open = Set((a.waiting + a.running + a.sleeping).map {
            ChatDrafts.ownKey($0.sessionId, $0.question.id)
        })
        let moved = chatDrafts.gatherOwnWords(keeping: open)
        if !moved.isEmpty { wordsMoved.formUnion(moved) }
    }

    enum Status: Equatable {
        case idle
        case connecting
        case live
        case unpaired
        case unreachable
    }

    /// How the last successful poll travelled. The screen must never dress
    /// a relay answer up as home Wi-Fi — the AWAY badge reads this.
    enum Via: Equatable {
        case lan
        case relay
    }

    /// Persisted so a launch — which has no poll history — can go the way
    /// the last check-in went instead of knocking on silent home addresses
    /// first. Read by `backgroundRefresh` and by `seedRouteFromLastPoll`.
    static let lastKnownAwayKey = "lastKnownAway"

    @Published var via: Via = .lan {
        didSet {
            AwayState.shared.via = via
            UserDefaults.standard.set(via == .relay, forKey: Self.lastKnownAwayKey)
            // The socket lane follows the route: wanted while away and on
            // screen, closed at home. `suspend()` / `wake()` own the
            // background half, so a check-in landing while departed does
            // not reopen the line behind the lock.
            channel?.socket?.wanted = via == .relay && departedAt == nil
        }
    }
    /// This phone's own away-window expiry, straight from the snapshot's
    /// devices section. Display and local gating only — the Mac re-checks
    /// the lease per write and its refusal is the authority.
    @Published var leaseExpiresAt: Double = 0 {
        didSet {
            AwayState.shared.leaseExpiresAt = leaseExpiresAt
            // The local "away access ends soon" reminder follows the
            // published expiry; a moved expiry re-books it, none clears it.
            if leaseExpiresAt != oldValue {
                LeaseReminder.sync(expiresAt: leaseExpiresAt)
            }
        }
    }

    /// Whether an acting button should be offered at all. One rule, held by
    /// `AwayState` — this is a convenience read, never a second derivation.
    var canAct: Bool { AwayState.shared.canAct }

    /// Whether this phone knows it is not at home — the last successful
    /// poll travelled by relay, and there is a channel to travel by. It is
    /// the same field `BrandBar` draws as the AWAY badge (`via == .relay`),
    /// deliberately: the screen and the route can never disagree.
    ///
    /// A cold launch goes the way the last poll went: `seedRouteFromLastPoll`
    /// reads `lastKnownAwayKey` when `start()` builds a relay channel, so a
    /// phone that was away last time asks the relay first. A phone never
    /// away starts `.lan` and probes the home addresses cheaply first. A
    /// wrong guess either way self-corrects on the very first poll, and no
    /// write can be pressed before that poll lands (PREPARE is held by
    /// `offline`, and the Needs-you list is empty until a snapshot decodes).
    var knowsItIsAway: Bool { awayForTests || (via == .relay && channel != nil) }
    /// A test's stand-in for "away": no channel, so nothing can leave.
    private var awayForTests = false

    #if DEBUG
    /// A test's pairing without `start`: no channel, no poller, no network.
    func standForTests(record: PairingRecord, away: Bool = false) {
        self.record = record
        awayForTests = away
        // Nil without a home key; with one, a test's own URL protocol is
        // the door.
        homeChannel = buildHomeChannel(record)
    }
    #endif

    /// Told when the sealed-frame counters move, so the pairing store can
    /// persist them. Throttled here: at most once a minute, plus a flush on
    /// `stop()` (background, un-pair, lock). Assigned in `BobPhoneApp`
    /// beside `storedCounters` — unassigned, every relaunch would rewind
    /// the counters to the record's own and reopen the replay window.
    /// The token names which pairing the counters belong to, stamped when
    /// the channel was built: the store must refuse a mismatch, or a dead
    /// pairing's late counters would wind a fresh record's forward and turn
    /// every new answer into a refused replay.
    var onCounters: ((String, Int, Int) -> Void)?
    /// Reads the freshest *persisted* counters when a channel is built.
    /// The Keychain's, not the published record's: `persistCounters` writes
    /// without publishing (a counter bump is not news any view draws), so
    /// the record `start` receives lags on purpose.
    var storedCounters: (() -> (send: Int, recv: Int)?)?
    /// A relay pass the Mac delivered on a home `state` reply, handed to the
    /// owner to keep in the Keychain beside the counters — token-guarded and
    /// never published (a learned pass must not restart the poller). Read
    /// back through `storedRelayPass` when a channel is built.
    var onRelayPass: ((String, String) -> Void)?
    var storedRelayPass: (() -> String?)?
    /// The live line's address, the pass's twin: delivered sealed on a home
    /// check-in, kept in the Keychain, never published.
    var onSocketAddress: ((String, String) -> Void)?
    var storedSocketAddress: (() -> String?)?
    /// The address the live line holds, and its standing.
    var lineAddress: String? { channel?.socket?.base }
    var lineState: RelaySocket.State { channel?.socket?.state ?? .off }
    /// Time, sleep, mailbox, home, line and network path: `.live` on the
    /// phone, a pretend one under test.
    let world: LinkWorld
    private var channel: RelayChannel?
    /// The home pair, mirroring the relay's: the sealed home channel's
    /// counters land in the Keychain through `onHomeCounters`, and the
    /// channel is rebuilt from `storedHomeCounters` so a relaunch never
    /// rewinds a counter it already spent. Same token guard.
    var onHomeCounters: ((String, Int, Int) -> Void)?
    var storedHomeCounters: (() -> (send: Int, recv: Int)?)?
    private var homeChannel: HomeChannel?
    private var pendingHomeCounters: (token: String, send: Int, recv: Int)?
    /// Each channel's own write clock: a home probe comes first in every
    /// away check-in and must not spend the relay counter's minute.
    private var lastCounterPersist = Date.distantPast
    private var lastHomeCounterPersist = Date.distantPast
    /// The stored ceilings: a moved one is written at once, never throttled.
    private var persistedCeiling = 0
    private var persistedHomeCeiling = 0
    /// Staged counters, keyed to the pairing they were counted under. The
    /// token is the generation guard: a late answer from a channel that
    /// outlived its pairing stages here, and `flushCounters` drops it.
    private var pendingCounters: (token: String, send: Int, recv: Int)?

    /// Told when a poll was answered by an address other than the one on
    /// file, so the store can keep the winner. A closure rather than a call
    /// into `PairingStore`: the client knows which address answered and
    /// nothing about the Keychain.
    var onPromote: ((String) -> Void)?
    /// Addresses the Mac published in its snapshot, handed to the pairing
    /// store to learn. Fires only when at least one of them is not already
    /// on file, so a quiet poll writes no Keychain and restarts no client.
    var onHosts: (([String]) -> Void)?

    /// Told when a poll landed — the Mac is in reach right now. The one
    /// trigger the outbox's sweep rides: the phone is poll-only by design, so
    /// there is no push and no background socket to hang a queue off.
    /// `refreshNow` rides the same `poll`, so pull-to-refresh sweeps too.
    var onLive: (() -> Void)?

    /// What happened to every press — `Receipts.swift`. Its own object so
    /// a view can observe the PENDING list without observing the whole
    /// client; the client is what opens and closes the records.
    let receipts = ReceiptLedger()
    /// The ledger's changes, forwarded into this object's: every screen
    /// reads its queue mark and note through `queueMark(for:)` /
    /// `queueNote(for:)` on the client it already observes, so no view
    /// signature changed for the queue.
    private var receiptsForwarding: AnyCancellable?
    private var conversationForwarding: AnyCancellable?
    /// The phone's own complete copy of every card and plan it has seen.
    /// Held here rather than beside `outbox` in the app so `forgetPairing`
    /// can drop it in one place with everything else pairing-scoped.
    let cardCache = CardCacheStore()
    let conversationCache = ConversationCacheStore()
    /// The last copy of each sealed read (scout reports, plans, the week,
    /// a project's notes): a screen draws it at once and revalidates.
    let readMemo = ReadMemo()
    /// Pictures a person opened, newest last, so reopening one draws at
    /// once without asking the Mac again. **Memory only** — a picture is
    /// never written to disk by the phone — a few entries, and none older
    /// than a day (`ImageMemo.lifetime`), pruned on every applied state.
    var imageMemo = ImageMemo()
    /// The last full picture, on disk, for a cold launch with the Mac out
    /// of reach. Filled at the end of `applyState`'s applied branch and
    /// restored once by `restoreHeldPicture()`; pairing-scoped.
    let heldPicture = HeldPictureStore()
    /// The phone's own copy of Magpie's Recent (`MagpieRecentStore.swift`),
    /// merged on every live answer; pairing-scoped. A `var` for the tests'
    /// temporary folder.
    var magpieStore = MagpieRecentStore()
    private var magpieToken = ""
    /// When the last answer was applied, 0 for none: what Recent measures a
    /// missing send against. `magpieClock` is the test's handle on it.
    private var magpieAnsweredAt: Double = 0
    var magpieClock: () -> Double = { Date().timeIntervalSince1970 }
    /// Whether an answer has been applied since this launch: only then may
    /// Recent say it is empty, or that the Mac no longer lists a send.
    @Published private(set) var magpieLive = false

    /// The one Recent list (`MagpieRecent.rows`), records, live section and
    /// saved copy together.
    var magpieRecent: [MagpieRecentRow] {
        let section = snapshot.magpie
        return MagpieRecent.rows(
            records: receipts.receipts,
            sends: section.supported && section.enabled ? section.sends : nil,
            saved: magpieStore.rows(for: magpieToken),
            live: magpieLive, answeredAt: magpieAnsweredAt)
    }

    /// Merge what is on screen into the saved copy.
    func keepMagpieRecent(token: String) {
        magpieToken = token
        // A row can change by age alone, on an answer that publishes nothing.
        if magpieStore.save(magpieRecent, token: token) { objectWillChange.send() }
    }

    /// Before each lock: a press tapped since the last answer is saved too.
    func flushMagpieRecent() {
        guard !magpieToken.isEmpty else { return }
        keepMagpieRecent(token: magpieToken)
        magpieStore.flush()
    }

    /// DISCARD in the profile list. A Magpie press the Mac never took goes
    /// from Recent too, or its Failed row would keep offering Try again.
    func discardPress(_ id: String) {
        if let receipt = receipts.receipts.first(where: { $0.id == id }) {
            dropMagpieRow(of: receipt)
        }
        receipts.remove(id)
    }

    private func dropMagpieRow(of receipt: Receipt) {
        guard receipt.action == PhoneActions.magpieAdd,
              receipt.state != .accepted, receipt.state != .done else { return }
        let sendId = receipt.fields["send_id"] ?? ""
        magpieStore.drop(sendId.isEmpty ? receipt.id : sendId, keepingMac: true)
    }

    /// The rows of the not-sent list that stopped: what Discard all takes.
    /// A press still on its way is never one of them, and neither is one that
    /// holds words the person typed: this list is their only copy.
    var stoppedPresses: [Receipt] {
        receipts.queueRows.filter {
            Receipt.stoppedStates.contains($0.state) && !ReceiptLedger.holdsWords($0)
        }
    }

    /// Whether a stopped press with typed words stays behind.
    var stoppedWordsStay: Bool {
        receipts.queueRows.contains {
            Receipt.stoppedStates.contains($0.state) && ReceiptLedger.holdsWords($0)
        }
    }

    /// Discard all: the phone's own list alone. Nothing is sent, undone or
    /// cancelled on the Mac. What was taken comes back for Undo.
    func discardStopped() -> [Receipt] {
        let taken = stoppedPresses
        for receipt in taken { dropMagpieRow(of: receipt) }
        receipts.remove(Set(taken.map(\.id)))
        return taken
    }

    /// Undo of a discard: the records as they were, with the marks they had,
    /// so the Mac still knows a press it has done.
    func undoDiscard(_ taken: [Receipt]) {
        guard let record else { return }
        receipts.restore(taken, pairingToken: record.token)
    }

    /// Discard on one press, read again as it fires: a press that is going
    /// out, or has gone since the row was drawn, is kept and the returned
    /// line says so.
    func discardUnlessGone(_ id: String, asked: Receipt.State) -> String? {
        guard let now = receipts.receipts.first(where: { $0.id == id })?.state
        else { return "That press was already sent." }
        let gone = now == .sent || now == .accepted || now == .done
        if now == .sending || (gone && now != asked) {
            return "That press was already sent, so it was kept."
        }
        discardPress(id)
        return nil
    }

    /// Try again took over from this row: its record goes, so RETRY in the
    /// profile list cannot send it twice, and so does a saved row the Mac
    /// never held. The Mac's own row stays as history.
    func dropMagpie(_ row: MagpieRecentRow) {
        for receipt in receipts.receipts
        where receipt.action == PhoneActions.magpieAdd
            && (receipt.fields["send_id"] == row.id || receipt.id == row.id) {
            receipts.remove(receipt.id)
        }
        if !row.fromMac { magpieStore.drop(row.id) }
        objectWillChange.send()
    }
    /// The buzzes this phone has seen (`NotificationLog.swift`): title,
    /// second line, when, and the opaque subject ids the push carried, so a
    /// tap with the Mac out of reach opens the card or agent from the held
    /// picture. Loaded behind the gate, fed by `absorbBankedNotifications`,
    /// enriched by a fetched receipt page; pairing-scoped like the picture.
    let notificationLog = NotificationLogStore()
    /// The phone's own side of every trip's timing (`LinkTiming.swift`),
    /// fed by both channels' `onTiming` and drawn on the access-log
    /// screen. Pairing-scoped: dropped on un-pair, kept across `stop()` —
    /// a day's samples are the point.
    let linkTiming = LinkTimingStore()
    /// When the picture on screen was decoded — a live poll's `Date()`, or
    /// the held picture's own stamp. What the "as of" line counts from.
    /// Read through `clock`, which publishes it apart from the client.
    var pictureAsOf: Date? { clock.pictureAsOf }

    private var task: Task<Void, Never>?
    /// The moment the app went to the background, or nil while it is
    /// in front (an `.inactive` glance stamps nothing). Written by
    /// `suspend()`, cleared by `wake()` and `stop()`; read by the loop
    /// and by the unlock gate through `BackgroundGrace`. Memory only: a
    /// process iOS killed starts fresh.
    private(set) var departedAt: Date?
    private let catchUpRequests = CatchUpRequests()
    private var historyGeneration = 0
    private var record: PairingRecord? {
        didSet { if let record { pairedToken = record.token } }
    }
    /// The last record's token, kept past `stop()` for the un-pair.
    private var pairedToken = ""

    /// The pairing's addresses and identity for `ConnectionDetailsPage`; no
    /// token or key leaves the client.
    var connectionFacts: ConnectionFacts? { ConnectionFacts(record: record) }
    /// The write currently out, per scope — key: the scope `post` resolved
    /// (the session being written to, else the card, else `verb:<action>`),
    /// value: the action name. Published so a view can dim every acting
    /// control for that scope and swap the pressed one's label to SENDING…
    /// while the request is out; a private set here was the reported bug — a
    /// swallowed tap with nothing on screen to say so.
    @Published private(set) var writesInFlight: [String: String] = [:]
    /// Sessions whose confirmed Stop / Close / Delete the Mac accepted and
    /// that are expected to leave the list — the panel's `stopping` rule at
    /// poll cadence. Cleared by the next decoded snapshot no longer listing
    /// the session (`pruneSettling`), never by the HTTP 200, with
    /// `settlingTimeout` as the backstop.
    @Published private(set) var settling: Set<String> = []
    /// Sessions whose answer or reply the Mac accepted, each with the
    /// `question.id` the snapshot showed for that row at send time (`""`
    /// for a reply on a row with no question). An answered question stays
    /// listed until the transcript carries its `tool_result` — the daemon's
    /// `answer_question` deliberately touches nothing on success — so the
    /// HTTP 200 proves nothing about the row, and the refresh inside `post`
    /// polls a snapshot that still lists the question. The hold ends on
    /// the snapshot (`pruneSettlingAnswers`: the row out of `waiting`, or
    /// on a different question), `settlingTimeout` as the backstop.
    @Published private(set) var settlingAnswers: [String: String] = [:]
    /// Cards whose confirmed Delete the Mac accepted and that are expected
    /// to leave the board — `settling`'s shape, keyed by card id rather
    /// than session id, because `board_delete` carries no session. Cleared
    /// by the next decoded board no longer listing the card
    /// (`pruneSettlingCards`), never by the HTTP 200.
    @Published private(set) var settlingCards: Set<String> = []
    /// One phone-authored sentence per card, drawn on the board list and on
    /// the card's own screen. Written only by the settling backstop below,
    /// so the two surfaces cannot disagree.
    @Published private(set) var boardNotices: [String: String] = [:]
    /// Pipeline preferences the Mac accepted and that its board has not yet
    /// reported back. Keyed `"board_autostart"` and `"parallel:<root>"`,
    /// holding the value asked for, so the switch and the picker keep
    /// showing the press while the Mac stores it.
    ///
    /// Never cleared by the HTTP 200, and that is the whole point: the
    /// daemon hands the request to the menu-bar app and answers at once, so
    /// `refreshAfterWrite()`'s snapshot routinely still carries the old
    /// value. `settlingCards`' shape exactly, cleared by a decoded board
    /// reporting the asked-for value.
    @Published private(set) var settlingPreferences: [String: String] = [:]
    /// One phone-authored sentence per preference key, on the same keys.
    /// Written only by the settling backstop below.
    @Published private(set) var pipelineNotices: [String: String] = [:]
    /// What the lapsed backstop says. A card hidden for ever is worse than
    /// one that comes back and admits it does not know.
    static let deleteUnsettledNotice =
        "The Mac accepted the delete, but its board still lists this card."
    /// What a card being deleted says while it waits. The word is required,
    /// not decorative: greying alone would be colour-alone, which this
    /// codebase refuses.
    static let cardLeavingLine = "Deleting…"
    /// The phone's own words for a write that landed. Two sentences,
    /// spelled exactly once each, drawn in the quiet tone: the Mac's own
    /// refusals are shown verbatim in the warning tone and never mixed into
    /// this slot, which is what keeps a phone-authored line from ever
    /// reading as something the Mac said.
    static let cardMarkedDoneLine = "Marked done."
    static let cardSentBackLine = "Sent back."
    /// The preference half of the sentence above, for its reason: a switch
    /// frozen on a press the Mac never applied is worse than one that comes
    /// back and admits it does not know.
    static let preferenceUnsettledNotice =
        "The Mac accepted the change, but its board still reports the old setting."
    /// The two settling-key shapes, named once so the screen and the prune
    /// cannot spell them differently.
    static let autostartSettlingKey = "board_autostart"
    /// Scheduled maintenance's two settling-key shapes live on
    /// `MaintenanceSection` (`Models.swift`), so the receipts and the screen
    /// spell them one way.
    static func parallelSettlingKey(_ root: String) -> String {
        "parallel:\(root)"
    }
    /// The Accounts page's four dials (`AccountsView.swift`), held after a
    /// 200 until the `accounts` section carries the asked-for value.
    static let accountsChoiceKey = "accounts:choice"
    static let accountsFiveKey = "accounts:five"
    static let accountsSevenKey = "accounts:seven"
    static let accountsHandoffKey = "accounts:handoff"
    /// `Triage.stoppingTimeout`'s figure, for its reason: a row frozen
    /// forever is worse than one that admits it does not know.
    static let settlingTimeout: TimeInterval = 12
    /// The connect probe for a home address that is *not* the one on file.
    /// Named once and used everywhere the phone walks the spare addresses:
    /// a host that is silent rather than refusing costs exactly this, and
    /// with three to five addresses on file the walk is what an away action
    /// used to spend its whole patience on before the relay was even tried.
    /// The first candidate keeps its own, longer, patience — that one is
    /// load-bearing at home, where `timeoutInterval` is an inactivity
    /// timeout and a slow helper answers on a quiet socket.
    static let directProbe: TimeInterval = 4
    /// The home address's patience on the check-in a person is waiting on —
    /// a launch or a return (`wakeCheckIn`). At home the Mac answers in
    /// milliseconds; away, the address is silent and the old eight seconds
    /// were the wake. The socket is coming up alongside, so a miss here
    /// costs about this much before the relay answers, and the loop's next
    /// poll probes home again with the usual patience.
    static let wakeProbe = AwayRules.homeLook
    /// The away deadline for PREPARE, and it is arithmetic rather than a
    /// guess: `card_prepare.TIMEOUT_WITH_ATTACHMENTS_SECONDS` (120) +
    /// `relay_client.IDLE_GAP_MAX` (30, the connector's idle pickup) +
    /// two mailbox ticks (2 × `box.js` `POLL_MS` 2000) + margin. Under it,
    /// a prepare the Mac actually completed comes back after the phone has
    /// already called it silent, and the late answer is popped and thrown
    /// away by the next poll.
    static let prepareRelayTimeout: TimeInterval = 165
    /// After the deadline above passes with no answer, PREPARE does not
    /// give up: it asks the Mac again under the **same** `command_token`,
    /// and the Mac's receipt ledger hands back the draft it already wrote
    /// (or a 202 while it is still writing, which is asked again). Each
    /// replay waits this long — one relay round trip, not a whole helper —
    /// and there are `prepareReplayAttempts` of them, `prepareReplayGap`
    /// apart. Why this exists: a reply posted to the to-phone mailbox
    /// while the phone was asleep, or popped by a poll that was not
    /// waiting for it, used to be gone for good; WRITING… then sat until
    /// the deadline and the person paid for a second draft with a second
    /// press. The Mac's ledger keeps an answer for fifteen minutes, so the
    /// whole recovery window (165 + 4 × 35 s) sits well inside it.
    static let prepareReplayTimeout: TimeInterval = 30
    static let prepareReplayAttempts = 4
    static let prepareReplayGap: TimeInterval = 5
    /// How often an away phone re-walks *every* home address, in case the
    /// Mac's address changed while it was out. Between those walks it
    /// probes only the address on file, so coming home costs one short
    /// probe per poll and turns the AWAY badge off within a minute.
    static let homeRediscoveryInterval: TimeInterval = 60
    /// When the last full home walk ran. Main-actor only, like everything
    /// else on this client.
    private var lastFullDirectWalk = Date.distantPast
    /// The Mac's fingerprint of the picture this phone is holding, quoted
    /// back so a quiet Mac can answer "nothing changed" in one line.
    /// Memory-only and deliberately so: a cold launch holds no snapshot, so
    /// it must hold no digest — nothing here goes to `UserDefaults` or the
    /// Keychain.
    private var heldStateDigest = ""
    /// The newest picture applied, by the Mac's clock (`PictureOrder`). Kept
    /// over `stop()` and `start()`: the screen keeps the picture too, and an
    /// answer asked before a restart may still land. Not published.
    private var heldOrder = PictureOrder.Held()
    /// The Mac's fingerprint of each section of the picture this phone is
    /// holding, quoted back as `sections` so a busy Mac can leave out the
    /// sections that did not move and name them in `sections_unchanged`.
    /// Memory-only for `heldStateDigest`'s reason — nothing here goes to
    /// `UserDefaults` or the Keychain. Empty against an older Mac.
    private var heldSectionDigests: [String: String] = [:]
    /// The last decoded picture exactly as it came off the wire — before the
    /// held Done archive is spliced into its board. A kept section is carried
    /// from here, never from `snapshot`: `spliceDone` only adds, so carrying
    /// the on-screen board would keep a Done card the Mac has since cleared
    /// until the next whole picture. Memory-only, cleared beside
    /// `heldSectionDigests`.
    private var heldWire = Snapshot()
    /// When the whole picture last landed. See `fullStateFloor`.
    private var lastFullState: Date?
    /// The resync floor: however well the two sides agree, ask for the whole
    /// picture from scratch this often anyway, so the worst case of a
    /// disagreement about what counts as a change is a screen a minute
    /// behind rather than a screen stuck for good. This is a payload rule,
    /// not a timing one — the 4s/8s check-in rhythm is untouched.
    static let fullStateFloor: TimeInterval = 60
    /// The check-in currently running, if any. See `poll`.
    private var polling: Task<Void, Never>?
    /// A pull-to-refresh is out. Raised by the pull's own refresh alone —
    /// the one a *person* pulled for — and never by `refreshAfterWrite()`, whose
    /// presses already wear their own SENDING… labels; raising it there would
    /// draw the refresh line on every screen for every action. Read by the
    /// screens a person can pull down on, which draw one typed line at the
    /// top of their scrolled content while it is true.
    @Published private(set) var refreshing = false
    /// How many pulls are inside `poll` right now. Counted,
    /// not a bool, so two overlapping pulls (a tab's own plus the person's)
    /// cannot clear the flag while one is still waiting.
    private var refreshesOut = 0
    private var settlingTimeouts: [String: Task<Void, Never>] = [:]
    private var settlingCardTimeouts: [String: Task<Void, Never>] = [:]
    private var settlingPreferenceTimeouts: [String: Task<Void, Never>] = [:]
    private var settlingAnswerTimeouts: [String: Task<Void, Never>] = [:]
    /// Check-ins minted and check-ins finished. Only `poll`'s mint path
    /// counts — a join is not a new read. `refreshAfterWrite` compares them
    /// so a write's refresh is a read made *after* the write.
    private var pollsStarted = 0
    private var pollsCompleted = 0
    /// The verbs whose success means the agent should shortly leave the
    /// list — the writes that settle against the *list*. The answer verbs
    /// settle too, but against the row's question rather than its
    /// presence: see `answerHoldActions`.
    private static let settlingActions: Set<String> = [
        PhoneActions.stopSession, PhoneActions.closeTerminal,
        PhoneActions.wrapUp,
        PhoneActions.deleteAgent, PhoneActions.hideSession,
        PhoneActions.dismissFinished,
    ]
    /// The verbs whose success means the row's *question* should shortly
    /// go — a separate set from `settlingActions` because the session
    /// stays live, so `pruneSettling`'s test would never fire for it.
    private static let answerHoldActions: Set<String> = [
        PhoneActions.answerQuestion, PhoneActions.answerQuestions,
        PhoneActions.reply,
    ]
    /// The dedupe guard's refusal, spelled exactly once.
    /// `OutboxStore.transportSentences` carries this same constant: the
    /// collision is transport-shaped — the outbox sweep hitting a verb a
    /// live composer still holds — so the outbox must retry later rather
    /// than paint it on an entry as a refusal the Mac never uttered.
    /// `nonisolated` so the outbox's static set can read it.
    nonisolated static let stillSendingRefusal =
        "Still sending your last tap — give it a moment."
    /// The queue's own dedupe, in words: the same press — same subject,
    /// same verb — is already written down and will go in turn. In
    /// `OutboxStore.transportSentences` for `stillSendingRefusal`'s reason.
    nonisolated static let queuedTwiceRefusal =
        "That press is already in the queue — it will go in turn."
    /// A direct press on a queued question whose answer is already going.
    nonisolated static let answerInPlayRefusal =
        "An answer to this question is already being sent."
    /// Whether the single ordered sender is inside `flushReceipts`, and
    /// whether a press was queued while it was — so a kick that lands
    /// mid-sweep makes the sweep go round once more rather than starting a
    /// second one.
    private var senderRunning = false
    private var senderKicked = false
    /// Token whose bars `usage` currently holds. Empty means no bars, or
    /// bars that must not be shown for this pairing.
    private var usageToken = ""
    /// The widget's reload throttle: the figures behind the last
    /// `reloadTimelines`, and when it was asked for. The summary *file* is
    /// written on every check-in (the tile's age line must say when the app
    /// last heard); the reload is asked for when the figures changed (at
    /// most once a minute) — and, changed or not, once the last reload is
    /// nine minutes old while check-ins continue. The second rule is the
    /// tile's honesty: its timeline dims itself at ten minutes *after the
    /// last reload*, and a warm app polling every 4s behind an unchanged
    /// fleet must replace that timeline before its own tile starts admitting
    /// an age it does not have. Both throttle slots survive `stop()`, so two
    /// more rungs cover the warm return: `start()` forgets the figures
    /// (a fresh session's first check-in counts as changed), and
    /// `.background` asks for one final reload (`flushWidgetReload`) so the
    /// tile's dim clock starts from the moment the app actually left rather
    /// than from whenever the throttle last let a reload through. Worst
    /// case is still ~7 reloads an hour warm, well inside WidgetKit's
    /// budget; burning the budget on identical numbers every poll is how a
    /// tile goes stale for real.
    private var lastReloadFigures: FleetSummary?
    /// The pairings an un-pair dropped, by token, shared by every client in
    /// the process: a background or voice client still in flight writes no
    /// note for one. Only `start` takes a token back out.
    private static var widgetForgotten: Set<String> = []
    private var lastWidgetReload = Date.distantPast
    /// What the last summary write said: `"ok <epoch>"` or the failure in
    /// words, for the profile screen's WIDGET rows. Empty until the first
    /// check-in of this process.
    var widgetWriteReport: String { clock.widgetWriteReport }
    /// Whether the widget has been reloaded at all since this process
    /// started: a fresh process reads what the tile holds out of
    /// `UserDefaults` (`WidgetReloadBudget.lastReload*Key`) on its first
    /// publish, so a `BGAppRefreshTask` run — one client per run — knows
    /// the figures the tile already draws instead of reloading blind.
    private var reloadSlotsLoaded = false
    /// Changed figures reload at most this often.
    private static let reloadMinSeconds: TimeInterval = 60
    /// Unchanged figures still reload this often — under the widget's own
    /// 600s dim horizon, so a fresh note always outruns the dim entry.
    private static let reloadFreshnessSeconds: TimeInterval = 540

    /// This Mac answered the `card_sync` kind with a 404 — it predates the
    /// delta read entirely. `CardCacheStore.sync` stops asking rather than
    /// re-requesting a board that can never land. Cleared on a fresh
    /// `start(record:)`, so an upgraded Mac is asked again on the next
    /// launch, and lifted at once by a board frame carrying a real
    /// `revision`, which only a Mac that has the kind can send.
    private(set) var cardSyncUnsupported = false
    /// The Mac has said 404 to the `terminal` kind: an older Dark Army. Asked
    /// once, `cardSyncUnsupported`'s pattern exactly, and cleared on a fresh
    /// `start(record:)` so an upgraded Mac is asked again next launch.
    private(set) var terminalUnsupported = false
    /// The Mac has said 404 to the `conversation` kind: an older Dark Army.
    /// `terminalUnsupported`'s twin, cleared where it is.
    private(set) var conversationUnsupported = false
    /// The session whose conversation is on screen. The cache holds the
    /// cursor; this only names which id the poll should ask about.
    @Published private(set) var conversationWatching: String?
    /// Last `available: false` reason per session, the status line's words.
    @Published private(set) var conversationUnavailable: [String: String] = [:]
    /// The chat read that failed, per session: why, and whether the one
    /// before it failed too. A page that lands clears it.
    @Published private(set) var conversationMisses: [String: ReadMiss] = [:]
    /// The work card's reading per chat (`WorkInHandCard`): memory only,
    /// never in the conversation cache.
    @Published private(set) var workReadings: [String: WorkInHandReading] = [:]
    /// The watched conversation is being followed quickly — the agent is
    /// working or a sent message has not shown (`ConversationLive.follows`).
    /// Set by the screen; read by the home follow loop and `tookPush`.
    private(set) var conversationFollowing = false
    /// One follow ask at a time, whichever of the two asked.
    private var conversationFollowInFlight = false
    static let homeCatchUpHops = 40
    static let awayCatchUpHops = 3
    /// The session whose Dark Army-owned terminal is on screen, set by the agent
    /// screen on appear and cleared on disappear. The away feed runs
    /// **only** while this is set — a phone left on a terminal screen away
    /// from home is the worst relay case this app has — and never on the
    /// background check-in or in the widget.
    @Published private(set) var terminalWatching: String?
    /// The faster away feed's loop and its one-at-a-time guard
    /// (`restartTerminalFollow`).
    private var terminalFollowTask: Task<Void, Never>?
    private var terminalFetchInFlight = false
    /// The away feed's raw-byte cursor: the `bytes_read` the last frame
    /// quoted, `-1` asking the Mac for a whole paint. Reset by
    /// `watchTerminal` and `restartTerminalFeed`.
    private(set) var terminalCursor = -1
    /// Where the away feed's bytes go: the terminal pane's coordinator,
    /// which owns the emulator. Set while a pane is on screen and away;
    /// nil otherwise, and the bytes are simply not asked for.
    var onTerminalBytes: ((TerminalBytesFrame) -> Void)?
    /// Why an away terminal read did not land, under the same sink claim.
    var onTerminalTrouble: ((String) -> Void)?
    /// Who installed `onTerminalBytes` and the phone-size claim. A pane
    /// clears them only while the claim is still its own, so a pane torn down
    /// late never wipes the sink another pane has since installed.
    var terminalSink = TerminalSinkOwnership()

    /// The check-in loop is running. Read by the unlock path so a lock that
    /// left the poller alive is not followed by a restart.
    var isPolling: Bool { task != nil }

    init(world: LinkWorld? = nil) {
        self.world = world ?? .live
        receipts.onStopped = { PhoneClient.keepMergeStop($0) }
        receiptsForwarding = receipts.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
        conversationForwarding = conversationCache.objectWillChange.sink { [weak self] _ in
            self?.objectWillChange.send()
        }
    }

    func start(record: PairingRecord) {
        if record.token != usageToken {
            forgetUsage()
        }
        // A new pairing drops what was banked under the one before: on
        // the pairing screen no gate re-runs and `bank` keeps accepting,
        // so the first drain here would file an old Mac's buzz under the
        // new token. Compared ahead of the teardown that nils the record;
        // the unlock block drains before it calls `start`, so nothing of
        // the cold launch or a `.restart` is lost.
        if self.record?.token != record.token {
            PushRegistrar.shared.forgetBanked()
        }
        restarting = true
        stop()
        restarting = false
        doorRefusalMet = false
        doorRefuses = false
        // Forget the throttle's figures, not its clock: the first check-in
        // of a fresh session counts as changed, so a warm return does not
        // sit behind a dimmed tile because the numbers happen to match.
        lastReloadFigures = nil
        Self.widgetForgotten.remove(record.token)
        cardSyncUnsupported = false
        terminalUnsupported = false
        conversationUnsupported = false
        conversationMisses = [:]
        self.record = record
        // No home key means this record predates sealed home access: the
        // Mac refuses its every request, so say so at once and poll nothing.
        guard let home = buildHomeChannel(record) else {
            forgetPairing()
            lastError = PhoneActions.pairAgain
            return
        }
        // The one place a pairing becomes the current one, so it is the one
        // place the two pairing-scoped stores are rebased. `adopt` drops any
        // cached card stamped with a *different* Mac, document and all, and
        // `rebase` moves any press minted under one straight to `stuck`
        // rather than ever replaying it here.
        cardCache.adopt(record.token)
        conversationCache.adopt(record.token)
        readMemo.adopt(record.token)
        receipts.rebase(to: record.token)
        heldPicture.adopt(record.token)
        magpieStore.adopt(record.token)
        if magpieToken != record.token {
            magpieToken = record.token
            magpieLive = false
            magpieAnsweredAt = 0
        }
        notificationLog.adopt(record.token)
        linkTiming.adopt(record.token)
        PhoneAnalytics.shared.adopt(record.token)
        restoreHeldPicture(record.token)
        homeChannel = home
        channel = buildChannel(record, socket: true)
        // The token is captured *here*, at build time: a late fire from a
        // channel that outlives this pairing still names the pairing it
        // counted under, whatever `self.record` says by then.
        channel?.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteCounters(token: token, send: send, recv: recv)
        }
        home.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteHomeCounters(token: token, send: send, recv: recv)
        }
        // Every completed trip, either way, lands in the timing ring.
        // `backgroundRefresh` and `lockScreenWrite` wire none of this:
        // a check-in nobody is watching is not a trip anyone reads.
        channel?.onTiming = { [weak self] sample in
            self?.linkTiming.record(sample)
            self?.noteTripForUsage(sample)
        }
        home.onTiming = { [weak self] sample in
            self?.linkTiming.record(sample)
            self?.noteTripForUsage(sample)
        }
        // The socket lane, where the record carries an address: a pushed
        // picture lands through the one `applyState` site, and the line's
        // standing becomes the profile's word. Opened only by `via`'s own
        // `didSet` (away, on screen) and one check-in is made the moment
        // it opens, which arms it on the Mac and fetches the picture.
        channel?.onPush = { [weak self] payload in
            self?.tookPush(payload, record: record)
        }
        channel?.onSocketState = { [weak self] state in
            self?.socketStateChanged(state, record: record)
        }
        // The mailbox took the frame: "asking the relay" becomes "waiting
        // for the Mac". Worded here; the channel only says when.
        // Only while a check-in is running: every relay request fires this,
        // and a write pressed while offline must not leave "waiting for
        // the Mac" on screen with nothing in flight.
        channel?.onSent = { [weak self] in
            guard let self, self.polling != nil else { return }
            self.notePhase(Phase.relayWaiting(rested: AwayRules.rested(
                lastAnswered: self.channel?.lastAnswered, now: self.world.now())))
        }
        seedRouteFromLastPoll()
        // The first check-in is the one a person is waiting on
        // (`wakeCheckIn`). Away last time, the socket comes up now so it can
        // carry it; home last time, it comes up only if the quick home probe
        // misses (`pollOnce`) — a home opening costs the relay nothing.
        wakeCheckIn = true
        openLineIfLastAway()
        status = .connecting
        startWatching()
        beginOpening()
        let world = self.world
        task = Task { [weak self] in
            while !Task.isCancelled {
                // Past the grace with nobody back: shut down, so a process
                // iOS resumed for a refresh or a push never polls the
                // mailbox twice. `stop()` cancels this very task; the
                // `return` right after means nothing runs on it cancelled.
                if BackgroundGrace.expired(departedAt: self?.departedAt, now: world.now()) {
                    self?.stop()
                    return
                }
                // Departed and inside the grace: hold the picture, poll
                // nothing, look again in a second. `wake()` is what resumes
                // check-ins; this tick is no attempt and notes none.
                if self?.departedAt != nil {
                    try? await world.sleep(1)
                    continue
                }
                await self?.poll(record)
                // The pause and the note that publishes it are one call, so
                // the countdown on screen is the sleep actually taken. The
                // fallback is unreachable in practice — a nil `self` ends
                // the loop on the next `isCancelled` — and exists because
                // `self` is weak.
                let pause = await self?.noteAttempt() ?? 4_000_000_000
                try? await world.sleep(Double(pause) / 1_000_000_000)
            }
        }
    }

    /// The relay line comes up at once only when the last poll went away;
    /// after a home poll `pollOnce` opens it if the quick home probe
    /// misses. One helper, so the start loop itself never reads `via`.
    private func openLineIfLastAway() {
        if via == .relay { channel?.socket?.wanted = true }
    }

    /// The app went to the background. Nothing is torn down: the loop, the
    /// channels, the record and the digest stay for a return inside
    /// `BackgroundGrace.window`. Only the moment is written down and the
    /// counters land in the Keychain, as `stop()` lands them.
    func suspend() {
        guard task != nil else { return }
        // Leaving without a picture ends the opening.
        endOpening(.left)
        stopWatch()
        departedAt = world.now()
        // iOS suspends background sockets: the line is closed here and
        // reopened by `wake()`, never left to die invisibly.
        channel?.socket?.wanted = false
        flushCounters()
        flushHomeCounters()
    }

    /// Back inside the grace. A check-in the system cut mid-flight finishes
    /// first (it fails fast on resume); then exactly one check-in now, so
    /// the picture is fresh in seconds rather than at the loop's next tick.
    /// An `.inactive` glance never stamped a departure and wakes nothing.
    /// `probeHome: false` for the pull-to-refresh's reason: the person is
    /// waiting on this one; the loop's own polls keep probing home.
    func wake() {
        guard departedAt != nil else { return }
        let departed = departedAt ?? world.now()
        departedAt = nil
        startWatching()
        beginOpening()
        // A check-in begun before the departure is cancelled, not waited out:
        // it may sit on a request iOS froze.
        if let began = pollBeganAt, began <= departed {
            polling?.cancel()
            homeWalk?.cancel()
            homeWalk = nil
        }
        // Up now when the last poll was away; after a home poll it comes up
        // only when the quick home probe misses (`pollOnce`), so a home wake
        // neither opens the relay line nor spends the Mac's wake budget.
        openLineIfLastAway()
        wakeCheckIn = true
        guard let record else { return }
        Task { [weak self] in
            guard let self else { return }
            // Waited out, not joined: `poll` joins a running check-in and
            // would return without a fresh one. The slot is cleared by the
            // loop's own continuation of `poll`, which may run *after* this
            // waiter resumes from the task's value — so wait for the slot
            // itself, yielding so that continuation gets its turn, or the
            // check-in below would join the finished task and make none.
            while let running = self.polling {
                await running.value
                await Task.yield()
            }
            guard self.departedAt == nil, record.token == self.record?.token
            else { return }
            await self.poll(record, probeHome: false)
        }
    }

    /// The app came to the front with the Face ID sheet up: open the socket
    /// now so it is ready when the unlock's `wake()` asks. Nothing is sent —
    /// no frame leaves before the unlock — and the Mac, hearing the relay's
    /// `peer:1`, stops idling its mailbox. `suspend()` closes it again.
    func prewarm() {
        guard departedAt != nil, task != nil, via == .relay else { return }
        channel?.socket?.wanted = true
    }

    /// The unlock that `prewarm()` opened the line for failed or was
    /// cancelled: close it again rather than leave it up behind the lock
    /// until the background grace runs out. A no-op once `wake()` ran.
    func abandonPrewarm() {
        guard departedAt != nil else { return }
        channel?.socket?.wanted = false
    }

    /// Set by `start()` and `wake()`, spent by the next `pollOnce`: the
    /// check-in a person is waiting on tries the home address with
    /// `wakeProbe`'s patience rather than the walk's.
    private var wakeCheckIn = false

    // One check-in's two roads and what they learned.
    private var relayLegTask: Task<Bool, Never>?
    private var homeWalk: Task<Void, Never>?
    private var pollBeganAt: Date?
    private var landings = 0
    private var homeLandings = 0
    private var landedViaLine = false
    /// The relay refused for pace or storage: no quick retry.
    private var throttled = false

    // The network watch, on only while the app is in front.
    private var stopWatching: (() -> Void)?
    private var pathChange = PathChange()
    private var pathSettle: Task<Void, Never>?
    private var networkUsable = true

    // This opening, from a cold start or a return to the first picture.
    private var opening = OpeningRecord()
    private var openingTimer: Task<Void, Never>?
    private var openedBefore = false
    /// `start()`'s own teardown is not the person leaving.
    private var restarting = false

    /// A cold launch has no poll history. The last successful poll's route
    /// is on disk (`lastKnownAwayKey`), so a phone that was away last time
    /// starts by asking the relay — `pollOnce`'s own `knowsItIsAway` branch,
    /// reached through the same `via` field the AWAY badge reads. Only ever
    /// seeds `.relay`: a `.lan` guess costs nothing, and a warm `start()`
    /// already holds the truth in `via`.
    private func seedRouteFromLastPoll() {
        guard channel != nil,
              UserDefaults.standard.bool(forKey: Self.lastKnownAwayKey)
        else { return }
        via = .relay
    }

    /// The one writer of `phase`.
    private func notePhase(_ text: String) {
        // "No internet" changes the words and stops nothing: home Wi-Fi
        // without internet still reaches the Mac.
        let shown = !text.isEmpty && !networkUsable ? Phase.noNetwork : text
        if clock.phase != shown { clock.phase = shown }
        switch text {
        case "": break
        case Phase.homeOnFile, Phase.homeProbe: opening.note(step: .home)
        case Phase.relayAsking: opening.note(step: .asking)
        case Phase.relayWaiting(rested: true), Phase.relayWaiting(rested: false):
            opening.note(step: .waiting)
        default: break
        }
    }

    // MARK: The opening record

    private func beginOpening() {
        guard !opening.isOpen else { return }
        opening.begin(now: world.now(), cold: !openedBefore)
        openedBefore = true
        let world = self.world
        openingTimer?.cancel()
        openingTimer = Task { [weak self] in
            try? await world.sleep(AwayRules.openingLimit)
            guard !Task.isCancelled, let self, self.opening.gaveUp(now: world.now()) else { return }
            self.endOpening(.gaveUp)
        }
    }

    private func endOpening(_ outcome: OpeningRecord.Outcome) {
        let route: String
        if outcome != .connected {
            route = "none"
        } else if via == .lan {
            route = "home"
        } else {
            route = landedViaLine ? "socket" : "away"
        }
        let held = !(storedSocketAddress?() ?? record?.relayWSURL ?? "").isEmpty
        guard let ended = opening.end(outcome, route: route, now: world.now(),
                                      lineHeld: held) else { return }
        openingTimer?.cancel()
        openingTimer = nil
        PhoneAnalytics.shared.openingEnded(ended)
    }

    /// A live check-in landed, by either road.
    private func noteLanded(_ route: Via) {
        if doorRefuses { doorRefuses = false }
        doorRefusalMet = false
        landings += 1
        if route == .lan { homeLandings += 1; landedViaLine = false }
        throttled = false
        if departedAt == nil { endOpening(.connected) }
    }

    private func noteTrouble(_ failure: String) {
        typealias T = RelayChannel.Trouble
        throttled = failure == T.rateLimited || failure == T.storageDown
        let trouble: OpeningRecord.Trouble
        switch failure {
        case T.noConnection, T.rateLimited, T.storageDown: trouble = .relay
        case T.macSilent: trouble = .macSilent
        case T.noPass, T.passRefused, T.clockRefused, T.relayUnconfigured: trouble = .pass
        default: trouble = .other
        }
        opening.note(trouble: networkUsable ? trouble : .noNetwork)
    }

    // MARK: The network watch

    private func startWatching() {
        guard stopWatching == nil else { return }
        pathChange = PathChange()
        networkUsable = true
        stopWatching = world.watchPath { [weak self] in self?.notePath($0) }
    }

    private func stopWatch() {
        stopWatching?()
        stopWatching = nil
        pathSettle?.cancel()
        pathSettle = nil
        networkUsable = true
    }

    private func notePath(_ state: PathState) {
        networkUsable = state.usable
        if !state.usable {
            opening.note(trouble: .noNetwork)
            if polling != nil { notePhase(Phase.noNetwork) }
        }
        if pathChange.report(state) { settlePath(after: AwayRules.pathSettle) }
    }

    private func settlePath(after delay: TimeInterval) {
        pathSettle?.cancel()
        let world = self.world
        pathSettle = Task { [weak self] in
            try? await world.sleep(delay)
            guard !Task.isCancelled, let self else { return }
            switch self.pathChange.settle(now: world.now()) {
            case .none: return
            case .wait(let left): self.settlePath(after: left)
            case .changed: self.networkMoved()
            }
        }
    }

    /// The running check-in is on the old network: drop it and ask again at
    /// once. Presses stay waiting.
    private func networkMoved() {
        guard departedAt == nil, let record else { return }
        opening.noteNetworkChange()
        polling?.cancel()
        homeWalk?.cancel()
        homeWalk = nil
        lastFullDirectWalk = .distantPast
        channel?.networkChanged()
        notePhase(Phase.networkChanged)
        Task { [weak self] in
            guard let self else { return }
            while let running = self.polling {
                await running.value
                await Task.yield()
            }
            guard self.departedAt == nil, record.token == self.record?.token else { return }
            self.wakeCheckIn = true
            await self.poll(record)
        }
    }

    /// The loop's own pause — 8s through the mailbox, 4s at home, exactly as
    /// before — **and** the stamp that publishes it. The two are one function
    /// so the countdown on screen and the sleep the loop actually takes are
    /// the same number by construction, and so `via` is read once rather than
    /// twice. Called from `start()`'s loop and nowhere else; the loop's
    /// departed tick is not an attempt and does not call it.
    private func noteAttempt() -> UInt64 {
        switch status {
        case .live: if link.failures != 0 { link.failures = 0 }
        case .unreachable: link.failures += 1
        // `.unpaired` is not a connectivity failure and `.connecting` /
        // `.idle` have not answered the question yet: neither moves the count.
        case .unpaired, .connecting, .idle: break
        }
        // Live, remote polling is deliberately slower: 8s through the
        // mailbox against 4s at home. After a failed attempt with away
        // access to ask, the next one leaves sooner (`RetryPause`).
        let pause = UInt64(RetryPause.pause(
            live: status == .live, away: via == .relay, hasChannel: channel != nil,
            failures: link.failures, throttled: throttled) * 1_000_000_000)
        let seconds = Double(pause) / 1_000_000_000
        // Each write only on a change, and the countdown's stamp only while
        // the phone is failing to reach the Mac: `Date()` differs on every
        // pass, so a live phone stamping it would publish `link` every poll.
        // Nothing reads it live (`ReconnectBar` sits behind `failures > 0`).
        if link.waitSeconds != Int(seconds) { link.waitSeconds = Int(seconds) }
        if status != .live { link.nextAttemptAt = world.now().addingTimeInterval(seconds) }
        if link.route != via { link.route = via }
        return pause
    }

    /// After a deliberate forget: the lost pairing is answered. Left
    /// `.unpaired`, the next pairing's first screen would say the Mac no longer
    /// knows this phone, and its press would forget the new record.
    func settleAfterForget() {
        status = .idle
        lastError = ""
    }

    func stop() {
        if !restarting { endOpening(.left) }
        stopWatch()
        homeWalk?.cancel()
        homeWalk = nil
        relayLegTask?.cancel()
        relayLegTask = nil
        pollBeganAt = nil
        // Unsent reads and notes go with the session; an unsent press stays.
        channel?.leave()
        // A new foreground run starts a new baseline for the Needs you tap.
        liveNeedsYouCount = nil
        catchUpRequests.cancel()
        historyGeneration += 1
        task?.cancel()
        task = nil
        departedAt = nil
        // The check-in in flight goes with the timer, and it goes *cancelled*
        // rather than orphaned: it is holding a waiter on the relay mailbox,
        // and a pop there is a removal.
        polling?.cancel()
        polling = nil
        // The held picture stops being something to quote back the moment
        // this client stops reading.
        heldStateDigest = ""
        heldSectionDigests = [:]
        heldWire = Snapshot()
        lastFullState = nil
        // Background is one of the two moments the counters must land in
        // the Keychain (the other is the once-a-minute throttle) — flushed
        // while `record` still names the pairing they belong to.
        flushCounters()
        flushHomeCounters()
        // Sever the dying channels' callbacks: the cancelled poll task keeps
        // awaiting whatever request was in flight, and its late answer would
        // otherwise stage a dead pairing's counters into the next `start`.
        channel?.onCounters = nil
        channel?.onSent = nil
        channel?.onTiming = nil
        channel?.onPush = nil
        channel?.onSocketState = nil
        channel?.socket?.wanted = false
        channel = nil
        AwayState.shared.socket = ""
        homeChannel?.onCounters = nil
        homeChannel?.onTiming = nil
        homeChannel = nil
        // Cleared with the timer, so a pull-to-refresh on a screen that is
        // being torn down (unpair, an expired grace) cannot reach the Mac.
        record = nil
        // A queued press does not follow a torn-down pairing: the running
        // transmit finishes on its own (`post` tolerates a nil record) and
        // the sweep is not re-kicked. `start()` → `onLive` takes it up again.
        senderKicked = false
        // No stale countdown behind a stopped or un-paired app;
        // `start()` calls `stop()` first, so a fresh session begins at
        // attempt zero for free.
        link = LinkAttempt()
        notePhase("")
    }

    /// The away channel, if this record carries one. A record paired before
    /// the away path has no key — no channel, no remote, stated in the UI.
    /// Counters start from the Keychain's own where it is ahead of the
    /// record handed in, so a restart resumes where the persisted counters
    /// left off rather than replaying from the published copy's.
    /// `socket` attaches the socket lane where the record carries an
    /// address — `start()` asks for it, and `lockScreenWrite` for the one
    /// press it carries; `backgroundRefresh` never opens a line.
    private func buildChannel(_ record: PairingRecord,
                              socket: Bool = false) -> RelayChannel? {
        guard !record.relayKey.isEmpty, !record.relayURL.isEmpty,
              let key = Data(base64Encoded: record.relayKey) else {
            return nil
        }
        let stored = storedCounters?()
        // The Keychain's pass first (a home check-in may have landed it
        // without a publish), then the record's.
        let passHex = storedRelayPass?() ?? record.relayPass
        let pass = RelayPass.bytes(fromHex: passHex)
        let built = RelayChannel(key: key, base: record.relayURL,
                                 sendCtr: max(record.sendCtr, stored?.send ?? 0),
                                 recvCtr: max(record.recvCtr, stored?.recv ?? 0),
                                 pass: pass, world: world)
        persistedCeiling = built.sendCtr
        // The Keychain's address first, as for the pass.
        let address = storedSocketAddress?() ?? record.relayWSURL
        if socket, !address.isEmpty {
            built.socket = RelaySocket(base: address,
                                       channel: RelayTransport.channelId(key: key),
                                       pass: pass, world: world)
        }
        AwayState.shared.passHeld = !pass.isEmpty
        return built
    }

    /// The relay's pass, delivered by the Mac beside `timing` on a home
    /// `state` reply (sealed under the home key). Kept in the Keychain when
    /// it differs from what is held, put on the live channel and its socket
    /// at once, and never published — a learned pass restarts nothing.
    private func takeRelayPass(_ hex: String, record: PairingRecord) {
        guard RelayPass.isPassHex(hex) else { return }
        let pass = RelayPass.bytes(fromHex: hex)
        if let channel, channel.pass != pass { channel.pass = pass }
        if (storedRelayPass?() ?? record.relayPass) != hex {
            onRelayPass?(record.token, hex)
        }
        if !AwayState.shared.passHeld { AwayState.shared.passHeld = true }
    }

    /// The live line's address, off a sealed home `state` reply: kept in the
    /// Keychain when it differs and put on the live channel, closed while at
    /// home. An absent key changes nothing. Never published, and never taken
    /// from the picture, which also arrives through the relay.
    private func takeSocketAddress(_ address: String, record: PairingRecord) {
        guard RelaySocket.accepts(address) else { return }
        if (storedSocketAddress?() ?? record.relayWSURL) != address {
            onSocketAddress?(record.token, address)
        }
        guard let channel, channel.socket?.base != address else { return }
        let line = RelaySocket(base: address,
                               channel: RelayTransport.channelId(key: channel.key),
                               pass: channel.pass, world: world)
        channel.socket = line
        line.wanted = via == .relay && departedAt == nil
    }

    /// A picture the Mac pushed down the socket: applied through the one
    /// `applyState` site exactly as a check-in's answer is, the bars taken
    /// from it, the tile refreshed, and one `push` sample recorded with how
    /// old the picture was on arrival. Ignored while departed or at home,
    /// and for any pairing but the current one.
    private func tookPush(_ payload: [String: Any], record: PairingRecord) {
        guard departedAt == nil, knowsItIsAway,
              record.token == self.record?.token else { return }
        guard (payload["status"] as? Int ?? 0) == 200,
              let text = payload["body"] as? String else { return }
        let body = Data(text.utf8)
        landedViaLine = true
        guard applyState(body, record: record, route: .relay) != .unreadable else {
            return
        }
        _ = takeUsage(from: body, record: record)
        publishWidgetSummary()
        clock.lastHeard = Date()
        // Away, a pushed picture means something moved on the Mac: the
        // followed conversation is asked for now, not at the next 8s
        // check-in. No conversation text rides the push itself.
        if ConversationLive.kicksOnPush(following: conversationFollowing,
                                        watching: conversationWatching,
                                        inFlight: conversationFollowInFlight) {
            Task { [weak self] in await self?.followConversationOnce() }
        }
        let stamped = (payload["ts"] as? Double)
            ?? (payload["ts"] as? NSNumber)?.doubleValue ?? 0
        let now = Date().timeIntervalSince1970
        linkTiming.record(LinkTimingSample(
            at: stamped > 0 ? stamped : now, route: LinkTimingRoute.socket,
            kind: "push", status: 200,
            totalSeconds: stamped > 0 ? max(0, now - stamped) : 0,
            postSeconds: 0))
    }

    /// The socket's word for the profile, and one check-in the moment the
    /// line opens — which arms it on the Mac and fetches the picture —
    /// unless one is already running.
    private func socketStateChanged(_ state: RelaySocket.State,
                                    record: PairingRecord) {
        AwayState.shared.socket = state.word
        guard state == .open, departedAt == nil, polling == nil,
              record.token == self.record?.token else { return }
        Task { [weak self] in
            await self?.poll(record, probeHome: false)
        }
    }

    /// The sealed home channel — nil for a record with no home key, which
    /// `start` turns into `pairAgain`. Counters from the Keychain where it
    /// is ahead of the record handed in, the relay channel's rule.
    private func buildHomeChannel(_ record: PairingRecord) -> HomeChannel? {
        guard !record.homeKey.isEmpty,
              let key = Data(base64Encoded: record.homeKey),
              key.count == 32 else {
            return nil
        }
        let stored = storedHomeCounters?()
        let built = HomeChannel(key: key,
                                sendCtr: max(record.homeSendCtr, stored?.send ?? 0),
                                recvCtr: max(record.homeRecvCtr, stored?.recv ?? 0),
                                world: world)
        persistedHomeCeiling = built.sendCtr
        return built
    }

    private func noteHomeCounters(token: String, send: Int, recv: Int) {
        pendingHomeCounters = (token, send, recv)
        guard send > persistedHomeCeiling
            || Date().timeIntervalSince(lastHomeCounterPersist) >= 60 else { return }
        flushHomeCounters()
    }

    private func flushHomeCounters() {
        guard let pending = pendingHomeCounters else { return }
        pendingHomeCounters = nil
        guard pending.token == record?.token else { return }
        lastHomeCounterPersist = Date()
        persistedHomeCeiling = pending.send
        onHomeCounters?(pending.token, pending.send, pending.recv)
    }

    private func noteCounters(token: String, send: Int, recv: Int) {
        pendingCounters = (token, send, recv)
        // A raised ceiling is written now, before the frame that needs it.
        guard send > persistedCeiling
            || Date().timeIntervalSince(lastCounterPersist) >= 60 else { return }
        flushCounters()
    }

    private func flushCounters() {
        guard let pending = pendingCounters else { return }
        pendingCounters = nil
        // The generation guard: counters staged under one pairing must never
        // flush under another. Belt to `stop()`'s severing braces — if a
        // future path forgets to sever, the mismatch is still dropped here
        // and again at the store.
        guard pending.token == record?.token else { return }
        lastCounterPersist = Date()
        persistedCeiling = pending.send
        onCounters?(pending.token, pending.send, pending.recv)
    }

    /// Pull-to-refresh: one extra poll, right now.
    ///
    /// It does **not** touch the 4s timer. Both paths run on the main actor so
    /// their writes serialise, and `poll` always writes the newest response it
    /// got — last-writer-wins is correct here. Do not add locking and do not
    /// cancel the timer for a refresh.
    /// `probeHome: false` because this is the refresh a *person* is waiting
    /// on — the pull-to-refresh spinner, or the state re-read a tapped
    /// button is dimmed behind. Away, the homecoming probe is a 4s wait on
    /// an address that is silent by definition, and paying it here put four
    /// seconds between every away tap and its own confirmation. The timer's
    /// own polls keep probing, so coming home is still noticed within the
    /// same minute.
    func refreshNow() async {
        guard let record else { return }
        refreshesOut += 1
        refreshing = refreshesOut > 0
        defer {
            refreshesOut -= 1
            refreshing = refreshesOut > 0
        }
        await poll(record, probeHome: false)
    }

    /// The refresh a write is dimmed behind. `refreshNow` joins whatever
    /// check-in is running, and one that started before the write still
    /// lists what the write removed; this waits for that one and then makes
    /// exactly one more. Never two at once — `poll` still serialises, and
    /// the `extra < 2` bound plus the `record` guard stop the loop after
    /// `stop()` has torn the pairing off.
    func refreshAfterWrite() async {
        let wanted = pollsStarted + 1
        var extra = 0
        while pollsCompleted < wanted, extra < 2 {
            guard let record else { return }
            await poll(record, probeHome: false)
            extra += 1
        }
    }

    /// The action out for this scope, or nil — the session being written
    /// to, else the card. What the views' `busy` / `sending` and SENDING…
    /// label swaps read: one seam, so the lock and the label can never
    /// disagree about which write is out.
    func writeInFlight(for sessionId: String) -> String? {
        guard !sessionId.isEmpty else { return nil }
        return writesInFlight[sessionId]
    }

    /// True from the instant a confirmed Delete for this card goes out until
    /// the board stops listing it. Two windows, contiguous by construction:
    /// `writesInFlight` is written *before* the request and cleared by
    /// `post`'s `defer` after `refreshAfterWrite()`, and `beginSettlingCard`
    /// fires inside that window on the 200 — so there is no instant where
    /// neither holds. Delete-specific on purpose: a Save or a Start is
    /// card-scoped too, and greying the row for those would say the card is
    /// leaving when it is not.
    func cardLeaving(_ id: String) -> Bool {
        writeInFlight(for: id) == PhoneActions.boardDelete
            || settlingCards.contains(id)
    }

    /// One chosen write. Host walk matches `poll` so a VPN flip cannot make
    /// writes fail while reads still work. Every leg is a sealed frame.
    /// One in-flight POST per *scope* — the session being written to, else
    /// the card, else the bare verb — so a double-tap on a confirmed button
    /// cannot fire twice, and Dismiss on one agent no longer silently blocks
    /// Dismiss on every other. The window deliberately spans the state
    /// refresh after a 200/409: shortening it would reopen the reported gap,
    /// an un-dimmed button whose press the dedupe swallows.
    ///
    /// **Every press is written down before it goes.** `token` is the
    /// `command_token` the Mac dedupes on — minted here and **nowhere else**
    /// — so a reply lost on a flaky connection replays as the same press
    /// rather than as a second one. A non-empty `token` is a replay of a
    /// receipt already on file (`flushReceipts`), which is the one case that
    /// does not open a new record.
    ///
    /// `refreshAfter` is the one-field toggle's exemption. The dedupe window
    /// deliberately spans the state re-read, because a control that stops
    /// dimming before the board has answered is a control whose next press
    /// the dedupe swallows in silence. A toggle whose new value is already on
    /// screen has no such gap: it acknowledges on send, the next ordinary
    /// check-in carries the Mac's own answer, and holding every other button
    /// on the card dim for a whole poll cycle to learn something already
    /// drawn is the delay this exists to remove. A 409 still re-reads —
    /// that is a refusal whose current values the screen must be told about.
    ///
    /// `authorised` is the sender's word that Face ID already passed at the
    /// press (`Receipt.authorised`); the relay rung then asks for nothing.
    /// A first press passes the default and is asked here, as before.
    func post(action: String, fields: [String: String] = [:],
              scope: String = "", token: String = "",
              refreshAfter: Bool = true,
              authorised: Bool = false) async -> PhoneActionResult {
        guard let record else {
            return PhoneActionResult(ok: false, detail: "no longer paired")
        }
        PhoneAnalytics.shared.notePress()
        let scopeKey = Self.scopeKey(action: action, fields: fields, scope: scope)
        if writesInFlight[scopeKey] != nil {
            return PhoneActionResult(ok: false, detail: Self.stillSendingRefusal)
        }
        // A Chat card's press must not overtake a queued answer.
        if token.isEmpty, action == PhoneActions.chiefQueueAnswer,
           let ask = fields["id"],
           ReceiptLedger.queueAnswerInPlay(ask, in: receipts.receipts) {
            // Whichever option was pressed: only the one in play will go.
            return PhoneActionResult(ok: false, detail: Self.answerInPlayRefusal)
        }
        writesInFlight[scopeKey] = action
        defer { writesInFlight[scopeKey] = nil }

        // The one-time mark, minted in exactly one place. A replay carries
        // the token it was minted under; a fresh press opens its record
        // *before* the request goes, so a press made and then interrupted is
        // still on file when the app comes back.
        // A **first press** was made from a screen that draws the Mac's
        // refusal inline; a **resend** (`token` non-empty) had nobody
        // watching. That is what decides whether a refusal is listed in
        // PENDING or is finished business, and it is known only here.
        let firstPress = token.isEmpty
        // The success/error tap is a real first press's alone: not a replay
        // or background resend (`token` set), not the away key stream, not
        // a pace refusal (`AwayKeys.slowDown`).
        let tap = firstPress && action != PhoneActions.terminalInput
        let mark = token.isEmpty
            ? receipts.open(action: action, scope: scopeKey, fields: fields,
                            effect: ReceiptLedger.effect(for: action,
                                                         fields: fields,
                                                         scope: scopeKey),
                            pairingToken: record.token).id
            : token

        var body = fields
        body["action"] = action
        body["command_token"] = mark
        let payload = try? JSONSerialization.data(withJSONObject: body)

        // The relay rung, behind the owner's face: acting from away asks for
        // Face ID or the passcode first. Written once and called from both
        // sides of the walk — away it runs *before* the home addresses are
        // knocked on at all, at home it is the fallback it has always been.
        func viaRelay(_ channel: RelayChannel) async -> PhoneActionResult {
            // `authorised` is the sender's word that the face was checked
            // at the press; a first press is asked here.
            let admitted = authorised ? true : await RemoteAuth.shared.authorize()
            guard admitted else {
                // The press never left the phone. A **first press** has the
                // person at the sheet: there is nothing pending, so the
                // record goes rather than sitting in `sent` and re-raising
                // this same sheet on every later sweep. A **queued or
                // replayed** press (`token` non-empty) — one queued at home
                // that fell back to the relay, or a `.sent` one re-taken
                // outside the grace — is closed `.stuck` carrying the
                // sentence instead: a press that vanished with no mark, no
                // note and no row was the reported bug, and a `.stuck` row
                // offers RETRY, which asks again.
                if firstPress {
                    receipts.remove(mark)
                } else {
                    receipts.refuse(mark, detail: ReceiptLedger.faceNeededLine,
                                    surfaced: false)
                }
                return PhoneActionResult(ok: false,
                                         detail: ReceiptLedger.faceNeededLine)
            }
            let answer = await channel.request(kind: "action", body: body)
            guard answer.failure.isEmpty else {
                // Transport-shaped: the press may have landed with its
                // reply lost, so the record stays `sent` — behind a
                // doubling backoff, and nothing is painted on it.
                receipts.holdOff(mark)
                return PhoneActionResult(ok: false, detail: answer.failure)
            }
            let parsed = PhoneActionResult.parse(data: answer.body,
                                                 code: answer.status)
            if answer.status == 200 {
                if tap { receipts.tapAccepted() }
                await refreshBeforePartial(action, fields, parsed.detail)
                receipts.accept(mark, revision: parsed.revision)
                receipts.answeredInPart(mark, detail: parsed.detail)
                beginSettling(action: action,
                              sessionId: fields["session_id"] ?? scope)
                if action == PhoneActions.boardDelete,
                   let cid = fields["card_id"], !cid.isEmpty {
                    beginSettlingCard(cid)
                }
                if refreshAfter { await refreshAfterWrite() }
                // The Mac's report rides back from away exactly as it does
                // at home: a blank here was the batch Start's lost report.
                return PhoneActionResult(ok: true, detail: parsed.detail,
                                         revision: parsed.revision,
                                         current: parsed.current)
            }
            let refusal = answer.detail.isEmpty
                ? "The Mac refused (HTTP \(answer.status))."
                : answer.detail
            // **Every** answer that is not a 200 is a final answer about
            // this press, not only the 409 — a 403 for a lapsed lease, a
            // 404 for a verb this door does not carry, a 400 for a payload
            // it will not parse. Leaving those in `sent` had the sweep
            // re-send them on every poll for ever: an unprompted Face ID
            // sheet per relay attempt, a PENDING line contradicting the
            // refusal already on screen, and the press finally executing
            // hours later when the lease was renewed at home.
            if parsed.queued {
                if tap { receipts.tapAccepted() }
                receipts.putInLine(mark)
            } else {
                if tap && refusal != AwayKeys.slowDown {
                    receipts.tapRefusal(refusal, refusal: parsed.refusalCode)
                }
                receipts.refuse(mark, detail: refusal, surfaced: firstPress,
                                refusal: parsed.refusalCode)
            }
            // Away keys the Mac refused for pace alone are the terminal
            // pane's to retry (`AwayKeys`), in order and unasked: they are
            // not a refused press, so no REFUSED line and no note on the
            // agent screen for keys that land a few seconds later.
            if action == PhoneActions.terminalInput, fields["bytes"] != nil,
               refusal == AwayKeys.slowDown {
                receipts.remove(mark)
            }
            if answer.status == 409 {
                await refreshAfterWrite()
            }
            // The Mac's own words come back verbatim — the lease refusal
            // included, which views recognise by `leaseRefusalPrefix`.
            return PhoneActionResult(ok: false, detail: refusal,
                                     revision: parsed.revision,
                                     current: parsed.current,
                                     refusalCode: parsed.refusalCode)
        }

        // Away, the relay is the only route that can work: the home
        // addresses are silent rather than refusing from a foreign network,
        // so knocking on them first cost 8 + 4 × (n−1) seconds before the
        // leg that answers was even tried.
        if knowsItIsAway, let channel {
            return await viaRelay(channel)
        }

        var attempted = false
        if let home = homeChannel {
            for (index, host) in hostCandidates(record).enumerated() {
                guard case .ok = PhoneActions.homeURL(host: host, port: record.port)
                else { continue }
                attempted = true
                // nil is a transport error: nothing there, the walk moves on.
                guard let answer = await home.request(
                    kind: "action", body: body, host: host, port: record.port,
                    timeout: index == 0 ? 8 : Self.directProbe) else { continue }
                if answer.failure == RelayChannel.Trouble.cutShort {
                    receipts.holdOff(mark)
                    return PhoneActionResult(ok: false, detail: "")
                }
                // A 421 is a tunnel address the door does not serve: skip
                // the host, keep the pairing, promote nothing.
                if answer.misdirected || answer.unverified { continue }
                if index > 0 { onPromote?(host) }
                // Only the Mac's sealed goodbye means this phone is no
                // longer paired; a verb's own 403 is shown, never acted on.
                if forgetOnProof(answer.goodbye) {
                    return PhoneActionResult(ok: false, detail: "no longer paired")
                }
                guard answer.failure.isEmpty else {
                    receipts.holdOff(mark)
                    return PhoneActionResult(ok: false, detail: answer.failure)
                }
                if answer.status == 404 {
                    // A door that does not carry this verb is a final
                    // answer, `viaRelay`'s rule: re-sending it for ever
                    // would never turn into a different one.
                    if tap { receipts.tapRefusal(PhoneActions.olderMac) }
                    receipts.refuse(mark, detail: PhoneActions.olderMac,
                                    surfaced: firstPress)
                    return PhoneActionResult(ok: false, detail: PhoneActions.olderMac)
                }
                let parsed = PhoneActionResult.parse(data: answer.body,
                                                     code: answer.status)
                if answer.status == 200 {
                    if tap { receipts.tapAccepted() }
                    await refreshBeforePartial(action, fields, parsed.detail)
                    receipts.accept(mark, revision: parsed.revision)
                    receipts.answeredInPart(mark, detail: parsed.detail)
                    beginSettling(action: action,
                                  sessionId: fields["session_id"] ?? scope)
                    if action == PhoneActions.boardDelete,
                       let cid = fields["card_id"], !cid.isEmpty {
                        beginSettlingCard(cid)
                    }
                } else if parsed.queued {
                    if tap { receipts.tapAccepted() }
                    receipts.putInLine(mark)
                } else {
                    // `viaRelay`'s rule on this leg: any non-200 is final.
                    if tap && parsed.detail != AwayKeys.slowDown {
                        receipts.tapRefusal(parsed.detail, refusal: parsed.refusalCode)
                    }
                    receipts.refuse(mark, detail: parsed.detail.isEmpty
                        ? "The Mac refused (HTTP \(answer.status))."
                        : parsed.detail, surfaced: firstPress,
                                    refusal: parsed.refusalCode)
                }
                if answer.status == 409 || (answer.status == 200 && refreshAfter) {
                    await refreshAfterWrite()
                }
                return parsed
            }
        }
        // The home walk found nothing — the same relay rung, as the fallback.
        if let channel {
            return await viaRelay(channel)
        }
        let detail = attempted ? "Could not reach the Mac." : "Bad address."
        // A transport failure leaves the receipt in `sent`: the press may
        // have landed with its reply lost, and only a token replay can tell.
        // Nothing is painted on the record — `transportSentences`' rule.
        receipts.holdOff(mark)
        if status != .unpaired {
            status = .unreachable
            lastError = detail
        }
        return PhoneActionResult(ok: false, detail: detail)
    }

    /// A group answered in part: read which questions are left before the
    /// record says so, or the answered ones would flash the reason too.
    private func refreshBeforePartial(_ action: String, _ fields: [String: String],
                                      _ detail: String) async {
        guard ReceiptLedger.queuePartialReason(action: action, fields: fields,
                                               detail: detail) != nil else { return }
        await refreshAfterWrite()
    }

    /// The scope a press locks and queues under: the session being written
    /// to, else the card, else the bare verb. One function for `post` and
    /// `enqueue`, so the lock and the queue can never disagree about which
    /// subject a press belongs to.
    private static func scopeKey(action: String, fields: [String: String],
                                 scope: String) -> String {
        if !scope.isEmpty { return scope }
        // A queued question is its own subject: the wire says `id` / `group`.
        if let queued = ReceiptLedger.queueScope(action: action, fields: fields) {
            return queued
        }
        // Each link is its own subject, so a second one goes at once.
        if let link = ReceiptLedger.magpieScope(action: action, fields: fields) {
            return link
        }
        if let sid = fields["session_id"], !sid.isEmpty { return sid }
        if let cid = fields["card_id"], !cid.isEmpty { return cid }
        return "verb:\(action)"
    }

    /// **A press is queued, not awaited.** The receipt is written down at
    /// the tap in `.queued` and the control is the person's again at once;
    /// the single ordered sender (`flushReceipts`) takes it in turn, one
    /// scope's presses in the order they were made. No `writesInFlight`,
    /// no `refreshAfterWrite()`, nothing awaited on the transport: the
    /// snapshot the ordinary poll delivers is what says it landed.
    ///
    /// Two refusals are the phone's own and come back at once: the same
    /// subject and verb already in play (`queuedTwiceRefusal`), and, from
    /// away, a declined Face ID sheet — asked **before** the record exists,
    /// so a declined sheet leaves nothing queued, and remembered on the
    /// record so the sender never raises it again.
    func enqueue(action: String, fields: [String: String] = [:],
                 scope: String = "") async -> PhoneActionResult {
        guard let record else {
            return PhoneActionResult(ok: false, detail: "no longer paired")
        }
        PhoneAnalytics.shared.notePress()
        let scopeKey = Self.scopeKey(action: action, fields: fields, scope: scope)
        if let refused = refusedAsTwice(action: action, scope: scopeKey, fields: fields) {
            return refused
        }
        // Read before Face ID: a check-in may land while its sheet is up.
        let atTap = snapshot
        if knowsItIsAway && !RemoteAuth.passedAtLeaving {
            guard await RemoteAuth.shared.authorize() else {
                return PhoneActionResult(ok: false,
                                         detail: ReceiptLedger.faceNeededLine)
            }
        }
        _ = write(action: action, scopeKey: scopeKey, fields: fields, atTap: atTap,
              pairing: record.token, authorised: knowsItIsAway)
        kickSender()
        return PhoneActionResult(ok: true, detail: "")
    }

    /// Try again on words sent to a session the page no longer talks to: one
    /// copy to the new one, however often it is pressed. `enqueue` looks for
    /// a duplicate before Face ID only, so the old record is held here.
    func resendElsewhere(_ id: String, fields: [String: String],
                         to session: String) async -> PhoneActionResult {
        guard !resending.contains(id), receipts.receipts.contains(where: { $0.id == id })
        else { return PhoneActionResult(ok: true, detail: "") }
        resending.insert(id)
        defer { resending.remove(id) }
        let result = await enqueue(action: PhoneActions.terminalInput,
                                   fields: fields, scope: session)
        // The old record goes only once the new one is written down.
        if result.ok { discardPress(id) }
        return result
    }
    private var resending: Set<String> = []

    /// Same subject, same verb, **same payload**: a double-tap. A different
    /// press on the same subject queues behind the first.
    private func refusedAsTwice(action: String, scope: String,
                                fields: [String: String]) -> PhoneActionResult? {
        guard ReceiptLedger.duplicate(action: action, scope: scope,
                                      fields: fields, in: receipts.receipts) else { return nil }
        return PhoneActionResult(ok: false, detail: Self.queuedTwiceRefusal)
    }

    /// Writes the queued record, with the effect it will be judged by.
    private func write(action: String, scopeKey: String, fields: [String: String],
                       atTap: Snapshot, pairing: String,
                       authorised: Bool) -> Receipt {
        var effect = ReceiptLedger.effect(for: action, fields: fields,
                                          scope: scopeKey)
        // A reply on a waiting row takes the answer hold: judged by the row
        // leaving `waiting` or standing on a different question, so the
        // mark stays SENT and a second copy is a duplicate until then —
        // `.replyHold`, not `.questionGone`, because the reply carries the
        // person's words and is never dropped unsent as goal-achieved, and
        // a row that keeps waiting closes it `.done` after `replyHold`.
        if action == PhoneActions.reply, effect == .none,
           let waiting = snapshot.agents.waiting.first(
               where: { $0.sessionId == scopeKey }) {
            effect = .replyHold(sessionId: scopeKey,
                                questionId: waiting.question.id)
        }
        // MERGE and Run review are judged against what the person was
        // looking at; the snapshot is the only place that is.
        effect = Self.reviewAndMergeBaseline(effect, in: snapshot)
        // A queue group names the items the person saw it cover.
        effect = ReceiptLedger.queueBaseline(effect, action: action,
                                             fields: fields, in: atTap)
        effect = ReceiptLedger.magpieBaseline(effect, action: action,
                                              fields: fields, in: atTap)
        // A row verb pressed on a row that is already out of the live
        // buckets (a Hide or Close offered on a finished row) is judged by
        // the row leaving every list: `.rowGone` would read as landed on
        // the very snapshot that offered the button, and the press would
        // be dropped unsent.
        if case .rowGone(let sid) = effect {
            let a = snapshot.agents
            let live = (a.waiting + a.running + a.sleeping)
                .contains { $0.sessionId == sid }
            if !live { effect = .rowGoneAnywhere(sessionId: sid) }
        }
        return receipts.enqueue(action: action, scope: scopeKey, fields: fields,
                                effect: effect,
                                pairingToken: pairing,
                                authorised: authorised)
    }

    /// `enqueue` for a press whose five seconds are over (`AskPress`):
    /// synchronous, so the record is written while the unlock the press was
    /// made under is still in force. It keeps every guard of `enqueue` and
    /// never prompts: away with no pass, the record is closed "not sent" on
    /// `faceNeededLine`, whose Retry asks for Face ID.
    @discardableResult
    func enqueueHeld(action: String, fields: [String: String],
                     scope: String) -> PhoneActionResult {
        guard let record else {
            return PhoneActionResult(ok: false, detail: "no longer paired")
        }
        PhoneAnalytics.shared.notePress()
        let scopeKey = Self.scopeKey(action: action, fields: fields, scope: scope)
        if let refused = refusedAsTwice(action: action, scope: scopeKey, fields: fields) {
            return refused
        }
        let away = knowsItIsAway
        let pass = !away || RemoteAuth.shared.hasPass
        let written = write(action: action, scopeKey: scopeKey, fields: fields,
                            atTap: snapshot, pairing: record.token,
                            authorised: away && pass)
        guard pass else {
            receipts.refuse(written.id, detail: ReceiptLedger.faceNeededLine,
                            surfaced: false)
            return PhoneActionResult(ok: false, detail: ReceiptLedger.faceNeededLine)
        }
        kickSender()
        return PhoneActionResult(ok: true, detail: "")
    }

    /// The word a scope's pressed control wears — `QUEUED`, `SENDING…`,
    /// `SENT` — or nil. The ledger's own arithmetic over its records.
    func queueMark(for scope: String) -> String? {
        guard !scope.isEmpty else { return nil }
        return ReceiptLedger.mark(for: scope, in: receipts.receipts)
    }

    /// The press a scope's controls are wearing, whole — its verb and its
    /// fields — so a control rebuilt mid-press (`AnswerBox` inside a chat
    /// that reloads) can still tell which of its buttons was pressed.
    func queuedReceipt(for scope: String) -> Receipt? {
        guard !scope.isEmpty else { return nil }
        return ReceiptLedger.marked(for: scope, in: receipts.receipts)
    }

    /// The verb of the press a scope's controls are wearing, so a screen
    /// with several buttons on one subject can swap the right label.
    func queuedAction(for scope: String) -> String? {
        guard !scope.isEmpty else { return nil }
        return ReceiptLedger.marked(for: scope, in: receipts.receipts)?.action
    }

    /// The Mac's own words about a scope's last press, or nil — never a
    /// refusal older than `ReceiptLedger.refusedShown`, and never one of
    /// the phone's own `phoneAuthored` stops.
    func queueNote(for scope: String) -> QueueNote? {
        guard !scope.isEmpty else { return nil }
        return ReceiptLedger.note(for: scope, in: receipts.receipts,
                                  now: Date().timeIntervalSince1970)
    }

    /// The state of the newest press of one verb on a scope, or nil when
    /// no record of it remains (aged off, or never made). A screen whose
    /// confirmation is about one verb — the card's message box — reads
    /// its line off this rather than storing a word that never moves.
    func queuedState(action: String, for scope: String) -> Receipt.State? {
        guard !scope.isEmpty else { return nil }
        return receipts.receipts
            .filter { $0.scope == scope && $0.action == action }
            .max { $0.createdAt < $1.createdAt }?.state
    }

    private static let mergeVerbs: Set<String> = [PhoneActions.boardReviewMerge,
                                                  PhoneActions.boardMergeFix]

    /// A merge or a fix that stopped is saved beside the merge result at once.
    static func keepMergeStop(_ receipt: Receipt) {
        // A card waiting its turn shows no change for a while: the phone's own
        // "nothing has changed" is no refusal, and must not stand in for one.
        guard mergeVerbs.contains(receipt.action),
              receipt.lastError != ReceiptLedger.stuckLine,
              let card = receipt.fields["card_id"] else { return }
        let store = UserDefaults.standard
        guard let notes = MergeRunRule.keeping(
            store.string(forKey: MergeRunRule.notesKey) ?? "",
            run: store.string(forKey: MergeRunRule.key) ?? "",
            card: card, why: receipt.lastError) else { return }
        store.set(notes, forKey: MergeRunRule.notesKey)
    }

    /// The Mac's words about this card's last merge or fix press. Another
    /// verb's refusal says nothing about the merge.
    func mergeRefusal(for card: String) -> QueueNote? {
        ReceiptLedger.note(for: card,
                           in: receipts.receipts.filter { Self.mergeVerbs.contains($0.action) },
                           now: Date().timeIntervalSince1970)
    }

    /// A merge or a fix for this card is still on its way.
    func mergeInPlay(_ card: String) -> Bool {
        ReceiptLedger.marked(for: card, in: receipts.receipts.filter {
            Self.mergeVerbs.contains($0.action)
        }) != nil
    }

    /// The Mac refused this verb on this subject, in a press made at or
    /// after `since`.
    func refused(action: String, scope: String, since: Date) -> Bool {
        receipts.receipts.contains {
            $0.action == action && $0.scope == scope && !$0.lastError.isEmpty
                && $0.createdAt >= since.timeIntervalSince1970
        }
    }

    /// The Mac's words about a scope's last press have been **drawn on the
    /// screen it was pressed from**: the refusal is read. Called by every
    /// screen that draws a `queueNote` — arms the confirmation, sets the
    /// note — so the record goes `.refused` (REFUSED on the QUEUE list for
    /// `refusedShown`, then aged like any finished business) rather than a
    /// `.stuck` row for ever. The record is **kept**, never removed: the
    /// note stays the subject's newest receipt, so an older refusal on the
    /// same scope can never become "the newest note" and swap its stale
    /// words in under a confirmation still armed.
    func readQueueNote(for scope: String) {
        guard let note = queueNote(for: scope) else { return }
        receipts.read(note.id)
    }

    /// Start the sender if it is not running; a running one goes round
    /// again. One `Task`, owned here, never two.
    private func kickSender() {
        senderKicked = true
        guard !senderRunning else { return }
        // The sender never inherits a leaving flush's pass: only `enqueue`
        // reads it, for the press it was handed.
        RemoteAuth.$passedAtLeaving.withValue(false) {
            _ = Task { await flushReceipts() }
        }
    }

    /// The push registrar's wire: `post`'s exact walk — the LAN hosts
    /// first, then the sealed relay rung — but **never a Face ID prompt**.
    /// `register_push_token` only names where this phone's own buzzes go;
    /// the Mac still checks the device token, the away lease and
    /// `REMOTE_ACTIONS` per request, so skipping the local prompt widens
    /// nothing. The record and channel ride as parameters because the
    /// forget path runs this *after* `stop()` has torn both off the client.
    /// True only when the Mac answered 200.
    func quietPost(record: PairingRecord, channel: RelayChannel?,
                   home: HomeChannel?,
                   action: String, fields: [String: String],
                   deadline: Date? = nil) async -> Bool {
        var body = fields
        body["action"] = action
        // With no deadline every timeout is exactly what it always was; the
        // voice ask and an outside-the-app press pass one, and each leg is
        // then the lesser of its own timeout and what is left.
        func cap(_ seconds: TimeInterval) -> TimeInterval {
            guard let deadline else { return seconds }
            return min(seconds, max(0.5, deadline.timeIntervalSinceNow))
        }
        func spent() -> Bool {
            guard let deadline else { return false }
            return deadline.timeIntervalSinceNow <= 0.5
        }
        // The same sealed rung `post` rides, minus the RemoteAuth prompt
        // (the whole reason this method exists) — and, away, run before the
        // home walk rather than after it.
        func viaRelay(_ channel: RelayChannel) async -> Bool {
            let answer = deadline == nil
                ? await channel.request(kind: "action", body: body)
                : await channel.request(kind: "action", body: body, timeout: cap(45))
            return answer.failure.isEmpty && answer.status == 200
        }
        if knowsItIsAway, let channel {
            return await viaRelay(channel)
        }
        if let home {
            for (index, host) in hostCandidates(record).enumerated() {
                if spent() { return false }
                guard case .ok = PhoneActions.homeURL(host: host, port: record.port)
                else { continue }
                guard let answer = await home.request(
                    kind: "action", body: body, host: host, port: record.port,
                    timeout: cap(index == 0 ? 8 : Self.directProbe)) else { continue }
                // A tunnel host the door does not serve: skip it (the
                // four other walks' rule).
                if answer.misdirected || answer.unverified { continue }
                // Reached is reached: any answer is the Mac, so the walk
                // stops here whatever the verdict was.
                return answer.failure.isEmpty && answer.status == 200
            }
        }
        // The home walk found nothing — the same sealed rung, as the fallback.
        guard let channel, !spent() else { return false }
        return await viaRelay(channel)
    }

    /// One write from a lock-screen button, on a fresh client with nobody
    /// in front of it (`LockScreenActions`): the record from the Keychain,
    /// channels built for this send, the direction the last poll went, and
    /// `quietPost`'s walk — no Face ID sheet (iOS asked for the unlock on
    /// the action itself), no receipt, no outbox. The Mac still checks the
    /// pairing, the lease and the verb.
    ///
    /// **The press opens its own socket line and closes it when done.** A
    /// phone quiet for ten minutes has let the Mac's mailbox connector fall
    /// to its idle pacing (`relay_client.IDLE_GAP_MAX`, 30 s), so a press
    /// through the mailbox alone sat there 16-22 s and the Lock Screen card
    /// never moved while anyone was looking: the button read as dead. The
    /// line answers in milliseconds where the Mac is on it, and opening it
    /// is the relay's `peer:1` to the Mac, which cuts the mailbox's idle
    /// sleep and arms its held polls, so even the fallthrough is prompt.
    /// It is wanted for this one write only and closed before returning,
    /// so no background line is ever left for iOS to suspend.
    ///
    /// **The whole press has `lockScreenBudget`.** iOS gives a button about
    /// 30 s, and the notice saying an answer did not arrive is posted only
    /// after this returns.
    func lockScreenWrite(record: PairingRecord, action: String,
                         fields: [String: String]) async -> Bool {
        stop()
        self.record = record
        guard let home = buildHomeChannel(record) else { return false }
        homeChannel = home
        channel = buildChannel(record, socket: true)
        channel?.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteCounters(token: token, send: send, recv: recv)
        }
        home.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteHomeCounters(token: token, send: send, recv: recv)
        }
        seedRouteFromLastPoll()
        let line = channel?.socket
        line?.wanted = true
        let deadline = Date().addingTimeInterval(Self.lockScreenBudget)
        let ok = await Self.answered(within: Self.lockScreenBudget) { [self] in
            if knowsItIsAway, let line {
                _ = await line.ready(within: Self.lockScreenLineGrace)
            }
            return await quietPost(record: record, channel: channel, home: home,
                                   action: action, fields: fields, deadline: deadline)
        }
        line?.wanted = false
        flushCounters()
        flushHomeCounters()
        return ok
    }

    /// How long an away press waits for its own line to come up before it
    /// goes the mailbox way: a cold socket from a background launch needs
    /// more than `RelaySocket.readyGrace`, and the mailbox it would fall to
    /// can cost `relay_client.IDLE_GAP_MAX`.
    static let lockScreenLineGrace: TimeInterval = 3

    /// Every leg of an outside-the-app press together, the line's grace
    /// included: well inside iOS's background window.
    static let lockScreenBudget: TimeInterval = 22

    /// `walk`'s answer, or false once `budget` has passed. A leg's own
    /// timeout cannot promise that (the line's deadline, the mailbox's clock
    /// that starts after its POST, a home address that trickles), so the
    /// wait itself ends here and the walk is cancelled, never awaited:
    /// nothing it had not sent yet is sent.
    static func answered(within budget: TimeInterval,
                         _ walk: @escaping @MainActor () async -> Bool) async -> Bool {
        let race = PressRace()
        return await withCheckedContinuation { continuation in
            race.waiter = continuation
            let work = Task { @MainActor in race.finish(await walk()) }
            race.clock = Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64(budget * 1_000_000_000))
                guard !Task.isCancelled else { return }
                race.finish(false)
                work.cancel()
            }
        }
    }

    /// The first of the walk and the clock to speak.
    @MainActor
    private final class PressRace {
        var waiter: CheckedContinuation<Bool, Never>?
        var clock: Task<Void, Never>?

        func finish(_ landed: Bool) {
            guard let waiter else { return }
            self.waiter = nil
            clock?.cancel()
            waiter.resume(returning: landed)
        }
    }

    /// "Ask Dark Army" (`VoiceIntents.swift`): one check-in, then
    /// `VoiceAskFlow.run` over this client's own quiet walk — `lockScreenWrite`'s
    /// shape, a fresh client, its own socket line wanted for this run only and
    /// closed before returning, no Face ID sheet (the intent demanded the
    /// unlock), no receipt, no outbox. The line is one `terminal_input` text
    /// write to Lead Agents' session, a fresh `command_token`; this walk
    /// has no way to post anything else, and `mission_open` is never among
    /// its words. The reply is read off the sealed `conversation` kind on a
    /// timer: a background run holds no event stream.
    func voiceAsk(record: PairingRecord?, text: String,
                  mayWrite: Bool) async -> (VoiceAskRules.Outcome, String?, chief: Bool) {
        var line: RelaySocket?
        // Who is asked, chosen once from the check-in's picture: the same
        // session is checked, written to and read.
        var target = VoiceAskTarget.Choice()
        let result = await VoiceAskFlow.run(
            question: text, mayWrite: mayWrite, paired: record != nil,
            checkIn: { [self] budget in
                guard let record else { return nil }
                guard await backgroundRefresh(
                    record: record, budget: budget) else { return nil }
                let mission = snapshot.mission
                target = VoiceAskTarget.choose(
                    tabs: mission.tabs.map {
                        VoiceAskTarget.Tab(sessionId: $0.sessionId, alive: $0.alive,
                                           chief: $0.chief)
                    },
                    leadSessionId: mission.sessionId)
                let found = VoiceAskFlow.Mission(
                    available: mission.available, alive: target.chief || mission.alive,
                    exited: !target.chief && mission.exited, sessionId: target.sessionId,
                    rowState: snapshot.agents.row(session: target.sessionId)?.1 ?? "",
                    conversationSupported: snapshot.board.conversationSupported)
                // The walk for the write and the reads, built once the Mac
                // has answered: the direction the check-in learned.
                self.record = record
                homeChannel = buildHomeChannel(record)
                channel = buildChannel(record, socket: true)
                channel?.onCounters = { [weak self, token = record.token] send, recv in
                    self?.noteCounters(token: token, send: send, recv: recv)
                }
                homeChannel?.onCounters = { [weak self, token = record.token] send, recv in
                    self?.noteHomeCounters(token: token, send: send, recv: recv)
                }
                seedRouteFromLastPoll()
                line = channel?.socket
                line?.wanted = true
                return found
            },
            send: { [self] sessionId, words, budget in
                guard let record else { return .refused }
                // The write is bounded by what the whole Ask has left.
                let deadline = Date().addingTimeInterval(budget)
                let landed = await quietPost(
                    record: record, channel: channel, home: homeChannel,
                    action: PhoneActions.terminalInput,
                    fields: ["session_id": sessionId, "text": words,
                             "command_token": UUID().uuidString],
                    deadline: deadline)
                if landed { return .landed }
                // A refusal that came with the budget spent may have landed.
                return deadline.timeIntervalSinceNow <= 1 ? .unknown : .refused
            },
            read: { [self] since, key, timeout in
                await voiceRead(session: target.sessionId, since: since, key: key, timeout: timeout)
            },
            now: { Date() },
            sleep: { seconds in
                try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            })
        line?.wanted = false
        flushCounters()
        flushHomeCounters()
        stop()
        return (result.0, result.1, chief: target.chief)
    }

    /// One sealed `conversation` read for `voiceAsk`: Lead Agents' own
    /// session, from `since`. Nil when the Mac did not answer a page.
    private func voiceRead(session sid: String, since: Int, key: String,
                           timeout: TimeInterval) async -> VoiceAskFlow.Page? {
        guard let record, !record.token.isEmpty else { return nil }
        guard !sid.isEmpty else { return nil }
        let body: [String: Any] = [
            "query": ConversationSubject.query(key: sid, since: since, cursorKey: key)]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "conversation", body: body, timeout: timeout)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "conversation", body: body,
                host: hostCandidates(record).first ?? record.host,
                port: record.port, timeout: timeout)
        } else {
            return nil
        }
        guard let answer, answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(ConversationPage.self, from: answer.body)
        else { return nil }
        return VoiceAskFlow.Page(
            available: page.available,
            turns: page.turns.map {
                CommChat.Turn(seq: $0.seq, kind: $0.kind, ts: $0.ts, text: $0.text,
                              tool: $0.tool, brief: $0.brief)
            },
            nextSeq: page.nextSeq, total: page.total, key: page.key, reset: page.reset)
    }

    /// The registration send, on the client's own live record and channels.
    /// False (never a prompt, never an error surface) when unpaired.
    func registerPush(fields: [String: String]) async -> Bool {
        guard let record else { return false }
        return await quietPost(record: record, channel: channel,
                               home: homeChannel,
                               action: PhoneActions.registerPushToken,
                               fields: fields)
    }

    /// `registerPush`'s twin for the Live Activity's update token: the same
    /// quiet route, the `register_activity_token` verb. False when unpaired.
    func registerActivityToken(fields: [String: String]) async -> Bool {
        guard let record else { return false }
        return await quietPost(record: record, channel: channel,
                               home: homeChannel,
                               action: PhoneActions.registerActivityToken,
                               fields: fields)
    }

    /// The forget path's capture: the record and channels the last
    /// unregister will ride, taken **before** `stop()` tears them down.
    /// The captured channels keep their own counters, so that final sealed
    /// send never replays a number the live channel already spent.
    func pushTeardown() -> (record: PairingRecord, channel: RelayChannel?,
                            home: HomeChannel?)? {
        guard let record else { return nil }
        return (record, channel, homeChannel)
    }

    /// A confirmed Stop / Close / Delete the Mac accepted: hold the session
    /// dimmed until the snapshot stops listing it, `Triage.beginStopping`'s
    /// shape. The timeout is the backstop, not the mechanism — the prune on
    /// the next decoded snapshot is what normally ends it.
    private func beginSettling(action: String, sessionId: String) {
        if Self.answerHoldActions.contains(action) {
            beginSettlingAnswer(sessionId)
            return
        }
        guard Self.settlingActions.contains(action), !sessionId.isEmpty else {
            return
        }
        settling.insert(sessionId)
        settlingTimeouts[sessionId]?.cancel()
        settlingTimeouts[sessionId] = Task { [weak self] in
            let nanos = UInt64(Self.settlingTimeout * 1_000_000_000)
            try? await Task.sleep(nanoseconds: nanos)
            if Task.isCancelled { return }
            self?.settling.remove(sessionId)
            self?.settlingTimeouts[sessionId] = nil
        }
    }

    /// An answer or reply the Mac accepted: hold the row's answer controls
    /// dimmed until the snapshot shows the question gone. Runs inside
    /// `post` after the 200 and *before* `refreshAfterWrite()`, which is
    /// what keeps `busy` true across the gap when `writesInFlight` clears.
    /// A row that is not waiting has no question state to revert to, so no
    /// hold is taken — today's behaviour for a reply on a running row.
    private func beginSettlingAnswer(_ sessionId: String) {
        guard !sessionId.isEmpty,
              let agent = snapshot.agents.waiting.first(
                where: { $0.sessionId == sessionId }) else {
            return
        }
        settlingAnswers[sessionId] = agent.question.id
        settlingAnswerTimeouts[sessionId]?.cancel()
        settlingAnswerTimeouts[sessionId] = Task { [weak self] in
            let nanos = UInt64(Self.settlingTimeout * 1_000_000_000)
            try? await Task.sleep(nanoseconds: nanos)
            if Task.isCancelled { return }
            self?.settlingAnswers[sessionId] = nil
            self?.settlingAnswerTimeouts[sessionId] = nil
        }
    }

    /// A confirmed Delete the Mac accepted: hold the card off the board
    /// until the snapshot stops listing it. `beginSettling`'s shape, and
    /// deliberately not a member of `settlingActions` — that set is
    /// session-keyed, so `pruneSettling` would never clear a card id.
    private func beginSettlingCard(_ id: String) {
        guard !id.isEmpty else { return }
        settlingCards.insert(id)
        settlingCardTimeouts[id]?.cancel()
        settlingCardTimeouts[id] = Task { [weak self] in
            let nanos = UInt64(Self.settlingTimeout * 1_000_000_000)
            try? await Task.sleep(nanoseconds: nanos)
            if Task.isCancelled { return }
            guard let self, self.settlingCards.contains(id) else { return }
            self.settlingCards.remove(id)
            self.settlingCardTimeouts[id] = nil
            self.boardNotices[id] = Self.deleteUnsettledNotice
        }
    }

    /// The card half of the rule below: the board the Mac serves *next* is
    /// the proof the delete landed, and a card it no longer lists is gone.
    /// A board with `available == false` has no cards, so this clears on it
    /// too — correct, the card is not listed. Notices for cards the Mac has
    /// since dropped go with them.
    private func pruneSettlingCards() {
        let listed = Set(snapshot.board.cards.map(\.id))
        let done = settlingCards.subtracting(listed)
        for id in done {
            settlingCardTimeouts[id]?.cancel()
            settlingCardTimeouts[id] = nil
        }
        // Only when something left: `subtract` on a published set publishes
        // even for an empty list, on every quiet poll (`QuietPollTests`).
        if !done.isEmpty { settlingCards.subtract(done) }
        for key in boardNotices.keys where !listed.contains(key) {
            boardNotices[key] = nil
        }
    }

    /// A pipeline dial the Mac accepted: keep showing the value asked for
    /// until a board reports it. `beginSettlingCard`'s shape, and called by
    /// the pipeline screen rather than by `post` — the two verbs carry no
    /// card and no session, so `post`'s own scope rules cannot name them.
    ///
    /// `want` is the wire value: `"on"` / `"off"` for the switch, the
    /// limit's digits for a dial.
    func beginSettlingPreference(_ key: String, want: String) {
        guard !key.isEmpty else { return }
        settlingPreferences[key] = want
        pipelineNotices[key] = nil
        settlingPreferenceTimeouts[key]?.cancel()
        settlingPreferenceTimeouts[key] = Task { [weak self] in
            let nanos = UInt64(Self.settlingTimeout * 1_000_000_000)
            // The press is queued, not awaited: the backstop counts from
            // the moment the press stops being in play, not from the tap.
            repeat {
                try? await Task.sleep(nanoseconds: nanos)
                if Task.isCancelled { return }
            } while self?.queueMark(for: key) != nil
            guard let self, self.settlingPreferences[key] != nil else { return }
            // A press the Mac refused was never applied: the dial goes back
            // to the board's value with the Mac's words under it
            // (`queueNote`), not the phone's "accepted, but…" sentence.
            if self.queueNote(for: key) != nil {
                self.endSettlingPreference(key)
                return
            }
            self.settlingPreferences[key] = nil
            self.settlingPreferenceTimeouts[key] = nil
            self.pipelineNotices[key] = Self.preferenceUnsettledNotice
        }
    }

    /// The Mac refused a dial press in words: the held value ends at once,
    /// with no notice of the phone's own — the queue note carries the
    /// Mac's. Called by the sender the moment a queued preference press
    /// closes refused, and by the backstop as the belt.
    private func endSettlingPreference(_ key: String) {
        guard settlingPreferences[key] != nil else { return }
        settlingPreferenceTimeouts[key]?.cancel()
        settlingPreferenceTimeouts[key] = nil
        settlingPreferences[key] = nil
        pipelineNotices[key] = nil
    }

    /// The Mac's own refusal about one pipeline control, shown on that
    /// control. Written from the screen rather than inside `post`, because
    /// these two verbs carry neither a session nor a card — `post`'s own
    /// scope rules cannot name them — and cleared by the next press.
    func notePipeline(_ key: String, _ text: String) {
        guard !key.isEmpty else { return }
        pipelineNotices[key] = text
    }

    /// The preference half of the rule below: the board the Mac serves
    /// *next* is the proof the change landed, and a board already reporting
    /// the asked-for value ends the hold. The **board**, never the status
    /// code — the app stores and republishes on its own thread well after
    /// the 200.
    private func prunePreferenceSettling() {
        guard !settlingPreferences.isEmpty else { return }
        let board = snapshot.board
        for (key, want) in settlingPreferences {
            let landed: Bool
            if key == Self.autostartSettlingKey {
                landed = (board.autostartEnabled ? "on" : "off") == want
            } else if key == Self.accountsChoiceKey {
                landed = snapshot.accounts.choice == want
            } else if key == Self.accountsFiveKey {
                landed = String(snapshot.accounts.fiveHourPercent) == want
            } else if key == Self.accountsSevenKey {
                landed = String(snapshot.accounts.sevenDayPercent) == want
            } else if key == Self.accountsHandoffKey {
                landed = (snapshot.accounts.handoffEnabled ? "on" : "off") == want
            } else if key.hasPrefix("parallel:") {
                let root = String(key.dropFirst("parallel:".count))
                let now = board.parallelOverrides[root] ?? 0
                landed = String(now) == want
            } else if let held = MaintenanceSection.landed(
                key: key, want: want, section: snapshot.maintenance) {
                landed = held
            } else {
                landed = false
            }
            guard landed else { continue }
            settlingPreferenceTimeouts[key]?.cancel()
            settlingPreferenceTimeouts[key] = nil
            settlingPreferences[key] = nil
            pipelineNotices[key] = nil
        }
    }

    /// Cleared by the snapshot, never by the HTTP 200 —
    /// `Triage.pruneStopping`'s reasoning verbatim, at poll cadence: the
    /// hold ends when the Mac stops listing the session, which is the only
    /// proof the work actually stopped.
    private func pruneSettling() {
        let a = snapshot.agents
        let stillLive = Set((a.waiting + a.running + a.sleeping)
            .map { $0.sessionId })
        let done = settling.subtracting(stillLive)
        guard !done.isEmpty else { return }
        settling.subtract(done)
        for id in done {
            settlingTimeouts[id]?.cancel()
            settlingTimeouts[id] = nil
        }
    }

    /// The answer half of the rule above, at the same cadence. It reads
    /// `waiting` alone — never `running` or `sleeping` — because an
    /// answered session stays live and `pruneSettling`'s test would never
    /// fire: the proof the answer landed is the row leaving `waiting`, or
    /// standing on a different question than the one it was answered on.
    private func pruneSettlingAnswers() {
        guard !settlingAnswers.isEmpty else { return }
        var current: [String: String] = [:]
        for agent in snapshot.agents.waiting {
            current[agent.sessionId] = agent.question.id
        }
        let done = settlingAnswers.filter { sid, qid in
            current[sid] != qid
        }.keys
        for sid in done {
            settlingAnswers[sid] = nil
            settlingAnswerTimeouts[sid]?.cancel()
            settlingAnswerTimeouts[sid] = nil
        }
    }

    /// Drop dialog picks for questions the Mac no longer shows — the same
    /// snapshot-driven cadence as `pruneSettling`. The keys kept are exactly
    /// the ones a live `AnswerBox` could be reading: each listed agent's
    /// current flat question id, which is what the box keys on.
    func pruneAnswerDrafts() {
        let a = snapshot.agents
        var keys = Set<String>()
        for agent in a.waiting + a.running + a.sleeping {
            keys.insert(AnswerDrafts.key(sessionId: agent.sessionId,
                                         questionId: agent.question.id))
        }
        answerDrafts.prune(keeping: keys)
        gatherOwnWords()
    }

    /// The Mac said where it is. Anything this record does not already hold
    /// goes to the pairing store, and the next check-in walks **every**
    /// address rather than only the one on file — the newly learned one is at
    /// the tail of the list, and waiting a full `homeRediscoveryInterval` to
    /// try it is a minute of AWAY the phone no longer has to serve.
    ///
    /// The comparison is against `record.hosts` — the list this client was
    /// started with — so learning is idempotent: the restart `learnHosts`
    /// causes hands the next poll a record that already holds them.
    private func noteOfferedHosts(_ offered: [String], record: PairingRecord) {
        guard !offered.isEmpty else { return }
        let known = Set(record.hosts)
        guard offered.contains(where: {
            let host = $0.trimmingCharacters(in: .whitespacesAndNewlines)
            return !host.isEmpty && !known.contains(host)
        }) else { return }
        lastFullDirectWalk = .distantPast
        onHosts?(offered)
    }

    /// The addresses to try, in order: the one on file, then whatever else
    /// the Mac offered when it was paired. `post` and `poll` walk the same
    /// list, and so do the two methods below — a VPN flip must not make one
    /// route work while another fails.
    private func hostCandidates(_ record: PairingRecord) -> [String] {
        var candidates = [record.host]
        for host in record.hosts where host != record.host && !host.isEmpty {
            candidates.append(host)
        }
        return candidates
    }

    /// One staged attachment, sealed, to `POST /api/upload` — a header
    /// frame naming the file and the blob as the body (`HomeChannel.upload`).
    /// Answers with the **stored** relative path in `detail` — post-dedupe,
    /// which is what the card must record; the name the phone asked for is
    /// not it.
    ///
    /// Its own request rather than a ride on `post`: this is not JSON and not
    /// an action, and a photo over kitchen Wi-Fi outlives `post`'s 8s.
    func upload(stagingId: String, name: String, data: Data) async -> PhoneActionResult {
        guard let record, let home = homeChannel else {
            return PhoneActionResult(ok: false, detail: "no longer paired")
        }
        // Photo upload is deliberately LAN-only — `/api/upload` is not on
        // `REMOTE_ACTIONS` and never will be. Away, say so at once rather
        // than after 60 + 30 × (n−1) seconds of knocking on silent
        // addresses to arrive at the same sentence.
        if knowsItIsAway {
            return PhoneActionResult(ok: false,
                                     detail: PhoneActions.photosNeedHome)
        }
        var attempted = false
        for (index, host) in hostCandidates(record).enumerated() {
            guard case .ok = PhoneActions.uploadURL(host: host, port: record.port)
            else { continue }
            attempted = true
            guard let answer = await home.upload(
                stagingId: stagingId, name: name, data: data, host: host,
                port: record.port,
                timeout: index == 0 ? 60 : Self.directProbe) else { continue }
            if answer.failure == RelayChannel.Trouble.cutShort {
                return PhoneActionResult(ok: false, detail: "")
            }
            if answer.misdirected || answer.unverified { continue }
            if index > 0 { onPromote?(host) }
            if forgetOnProof(answer.goodbye) {
                return PhoneActionResult(ok: false, detail: "no longer paired")
            }
            guard answer.failure.isEmpty else {
                return PhoneActionResult(ok: false, detail: answer.failure)
            }
            if answer.status == 404 {
                return PhoneActionResult(ok: false, detail: PhoneActions.olderMac)
            }
            let obj = (try? JSONSerialization.jsonObject(with: answer.body)) as? [String: Any]
            if answer.status == 200, let path = obj?["path"] as? String, !path.isEmpty {
                return PhoneActionResult(ok: true, detail: path)
            }
            let detail = (obj?["detail"] as? String) ?? (obj?["error"] as? String) ?? ""
            return PhoneActionResult(
                ok: false,
                detail: detail.isEmpty ? "The Mac refused that file." : detail)
        }
        // Photo upload is deliberately LAN-only — no relay rung here, and
        // the refusal says why in one sentence rather than failing quietly.
        if channel != nil {
            return PhoneActionResult(ok: false,
                                     detail: PhoneActions.photosNeedHome)
        }
        let detail = attempted ? "Could not reach the Mac." : "Bad address."
        if status != .unpaired {
            status = .unreachable
            lastError = detail
        }
        return PhoneActionResult(ok: false, detail: detail)
    }

    /// Ask the Mac to write the card's instructions. Its own request because
    /// `prepare_card_text` spawns a helper that may take 60s, or 120s with
    /// attachments — `timeoutInterval = 135` matches the desktop panel's own
    /// prepare request exactly, and `post`'s 8s would orphan every one of them.
    /// It does not retry: a second press is refused in the daemon's own words.
    func prepareCard(title: String, summary: String, tool: String,
                     project: String, root: String,
                     attachments: String,
                     idea: String = "") async -> PhonePrepareResult {
        guard let record else {
            return PhonePrepareResult(ok: false, detail: "no longer paired",
                                      prompt: "", workflow: "")
        }
        let body: [String: String] = [
            "action": PhoneActions.prepareCard,
            "title": title, "summary": summary, "tool": tool,
            "project": project, "root": root, "attachments": attachments,
            // Additive: an older Mac ignores the key and answers as today.
            // The same body rides the relay leg and every direct candidate.
            "idea": idea,
            // The one-time mark the Mac's receipt ledger files this press
            // under, so a reply lost on the relay can be asked for again as
            // *this* press rather than paid for twice. Minted here and not
            // through `receipts.open`: this verb's whole point is the body,
            // which a resend through `post` would throw away, and a draft
            // nobody is waiting for is not a pending press to list. An
            // older Mac ignores the key, as `post`'s does.
            "command_token": Self.prepareMark(),
        ]
        // Face ID or the passcode, asked once for whichever relay leg runs —
        // the away-first one or the home fallback. One prompt site, so the
        // count of faces this file asks for is exactly `post`'s and this one.
        func face() async -> Bool { await RemoteAuth.shared.authorize() }
        let faceRefusal = PhonePrepareResult(
            ok: false,
            detail: ReceiptLedger.faceNeededLine,
            prompt: "", workflow: "")

        // Away: the relay first, so the Face ID prompt appears at the press
        // rather than after 135 + 30 × (n−1) seconds of silent home
        // addresses. That walk is what "PREPARE waits endlessly" was.
        if knowsItIsAway, let channel {
            guard await face() else { return faceRefusal }
            let answer = await channel.request(kind: "action", body: body,
                                               timeout: Self.prepareRelayTimeout)
            return await recoverPrepare(answer, body: body, over: channel)
        }

        var attempted = false
        if let home = homeChannel {
            for (index, host) in hostCandidates(record).enumerated() {
                guard case .ok = PhoneActions.homeURL(host: host, port: record.port)
                else { continue }
                attempted = true
                guard let answer = await home.request(
                    kind: "action", body: body, host: host, port: record.port,
                    timeout: index == 0 ? 135 : Self.directProbe) else { continue }
                if answer.failure == RelayChannel.Trouble.cutShort {
                    return PhonePrepareResult(ok: false, detail: "",
                                              prompt: "", workflow: "")
                }
                if answer.misdirected || answer.unverified { continue }
                if index > 0 { onPromote?(host) }
                if forgetOnProof(answer.goodbye) {
                    return PhonePrepareResult(ok: false, detail: "no longer paired",
                                              prompt: "", workflow: "")
                }
                guard answer.failure.isEmpty else {
                    return PhonePrepareResult(ok: false, detail: answer.failure,
                                              prompt: "", workflow: "")
                }
                if answer.status == 404 {
                    return PhonePrepareResult(ok: false, detail: PhoneActions.olderMac,
                                              prompt: "", workflow: "")
                }
                return PhonePrepareResult.parse(data: answer.body,
                                                code: answer.status)
            }
        }
        // Prepare is a chosen LAN action, so it rides the relay too — with
        // the deadline the mailbox's own worst pickup needs on top of the
        // helper's patience.
        if let channel {
            guard await face() else { return faceRefusal }
            let answer = await channel.request(kind: "action", body: body,
                                               timeout: Self.prepareRelayTimeout)
            return await recoverPrepare(answer, body: body, over: channel)
        }
        let detail = attempted ? "Could not reach the Mac." : "Bad address."
        if status != .unpaired {
            status = .unreachable
            lastError = detail
        }
        return PhonePrepareResult(ok: false, detail: detail,
                                  prompt: "", workflow: "")
    }

    /// The mark PREPARE rides under — `command_receipts.TOKEN_RE`'s shape,
    /// eight to a hundred of `[A-Za-z0-9._-]`, which a UUID is.
    static func prepareMark() -> String { "prepare-" + UUID().uuidString.lowercased() }

    /// The relay leg's answer, or the draft asked for again. A clean answer
    /// is parsed as before. A missing one — the deadline passed, the relay
    /// refused, the Mac went silent — is not the end: the same body, same
    /// `command_token`, goes again up to `prepareReplayAttempts` times, and
    /// the Mac's ledger answers with the draft it already wrote. A 202 is
    /// the Mac still writing, so that one is asked again too; a 409 is a
    /// real refusal and is shown. Cancellation (the composer went away)
    /// stops the loop between hops, never mid-request.
    private func recoverPrepare(_ first: RelayChannel.Answer,
                                body: [String: String],
                                over channel: RelayChannel) async -> PhonePrepareResult {
        if first.failure.isEmpty, first.status != 202 {
            return PhonePrepareResult.parse(data: first.body, code: first.status)
        }
        var lastFailure = first.failure
        // The last 202's own words, kept so a Mac that was still writing
        // when the attempts ran out is reported as busy, never as silent.
        var stillWriting: PhonePrepareResult? =
            first.failure.isEmpty ? PhonePrepareResult.parse(data: first.body, code: first.status) : nil
        for _ in 0..<Self.prepareReplayAttempts {
            try? await Task.sleep(nanoseconds: UInt64(Self.prepareReplayGap * 1_000_000_000))
            if Task.isCancelled { break }
            let again = await channel.request(kind: "action", body: body,
                                              timeout: Self.prepareReplayTimeout)
            if !again.failure.isEmpty { lastFailure = again.failure; continue }
            let parsed = PhonePrepareResult.parse(data: again.body, code: again.status)
            if again.status == 202 { stillWriting = parsed; continue }
            return parsed
        }
        if let busy = stillWriting, !busy.detail.isEmpty { return busy }
        return PhonePrepareResult(ok: false,
                                  detail: lastFailure.isEmpty ? RelayChannel.Trouble.macSilent : lastFailure,
                                  prompt: "", workflow: "")
    }

    /// One check-in, and never two at once. A pull-to-refresh **joins** the
    /// poll already running rather than starting a second: two polls mean
    /// two waiters on the same `to-phone` mailbox, where a pop is a removal
    /// and the loser of the race has already thrown the winner's answer
    /// away. It also bounds the spinner — a refresh that queued behind a
    /// running poll's relay leg and then ran its own waited both deadlines
    /// end to end, which is what "it refreshes for ever" was.
    private func poll(_ record: PairingRecord, probeHome: Bool = true) async {
        if let running = polling {
            await running.value
            return
        }
        let work = Task { [weak self] in
            guard let self else { return }
            await self.pollOnce(record, probeHome: probeHome)
        }
        pollsStarted += 1
        polling = work
        pollBeganAt = world.now()
        opening.attempt()
        await work.value
        pollsCompleted += 1
        if polling == work, status == .unreachable {
            setIfChanged(\.doorRefuses, doorRefusalMet)
        }
        // A check-in that finished in the seconds after `.background`
        // bumped a counter after `suspend()`'s flush; landing it again
        // keeps the Keychain current if iOS then kills the app.
        if departedAt != nil {
            flushCounters()
            flushHomeCounters()
        }
        // Between check-ins there is no rung to name — but a check-in that
        // `stop()` cancelled finishes late, and must not blank the sentence
        // its replacement just stamped.
        if polling == work {
            notePhase("")
            polling = nil
        }
    }

    private func pollOnce(_ record: PairingRecord, probeHome: Bool = true) async {
        let waking = wakeCheckIn
        wakeCheckIn = false
        doorRefusalMet = false
        let candidates = hostCandidates(record)
        let route = CheckInRoute.decide(
            live: status == .live, away: knowsItIsAway, waitedOn: waking,
            hasChannel: channel != nil, probeHome: probeHome)
        switch route {
        case .liveAway(let homeFirst):
            guard let channel else { return }
            // Home first, briefly. A relay round is several mailbox trips
            // (state, log, terminal, conversation), each up to the Mac's
            // pickup time, so a probe that waited behind it left a phone on
            // its own sofa reading AWAY for a minute or more. A refresh a
            // person is waiting on stays relay-only.
            if let homeFirst {
                notePhase(Phase.homeProbe)
                if await pollDirect(record, candidates: [record.host],
                                    patientFirst: true,
                                    firstTimeout: homeFirst),
                   via == .lan {
                    return
                }
                await relayBesideWalk(channel, record: record, candidates: candidates)
                return
            }
            await pollViaRelay(channel, record: record)
        case .seek:
            // Not live: the address on file for `wakeProbe`, then away
            // access, the other home addresses walked beside the question.
            // At home the Mac answers in milliseconds; away the address is
            // silent.
            guard let channel else { return }
            if await pollDirect(record, candidates: [record.host],
                                patientFirst: true,
                                firstTimeout: Self.wakeProbe) {
                if via == .lan { channel.socket?.wanted = false }
                return
            }
            // The look missed: the line comes up now, and the request below
            // waits the moment it takes (`RelaySocket.comingUp`).
            if departedAt == nil { channel.socket?.wanted = true }
            await relayBesideWalk(channel, record: record, candidates: candidates,
                                  notLive: true)
        case .walkHome:
            // At home and live, or nothing to fall back to: the address on
            // file first with its patient timeout, then whatever else the
            // Mac offered, then the relay.
            if await pollDirect(record, candidates: candidates,
                                patientFirst: true) {
                // Home answered: a line opened for this has no work here.
                if via == .lan { channel?.socket?.wanted = false }
                return
            }
            // The home walk found nothing. One relay rung before giving up:
            // the same request, sealed, through the mailbox — never
            // plaintext, never with the device header, never dressed up as
            // home.
            if let channel {
                await pollViaRelay(channel, record: record)
                return
            }
            // Nothing answered anywhere. Only now is the Mac unreachable.
            let attempted = candidates.contains {
                if case .ok = PhoneActions.homeURL(host: $0, port: record.port) {
                    return true
                }
                return false
            }
            if status != .unpaired {
                setIfChanged(\.status, .unreachable)
                setIfChanged(\.lastError, doorRefusalMet ? DoorRefusal.words
                             : attempted ? "Could not reach the Mac." : "Bad address.")
            }
        }
    }

    /// The relay question, with the walk of the home addresses beside it and
    /// not in front of it.
    private func relayBesideWalk(_ channel: RelayChannel, record: PairingRecord,
                                 candidates: [String], notLive: Bool = false) async {
        guard !Task.isCancelled else { return }
        let ask = Task { [weak self] () -> Bool in
            guard let self else { return false }
            return await self.pollViaRelay(channel, record: record, hedge: notLive)
        }
        relayLegTask = ask
        startHomeWalk(record, candidates: candidates)
        _ = await withTaskCancellationHandler {
            await ask.value
        } onCancel: {
            ask.cancel()
        }
    }

    /// Every home address, at most once per `homeRediscoveryInterval`, one
    /// walk at a time, in case the Mac's address changed. If home answers
    /// first the waiting relay check-in is dropped, so AWAY cannot appear at
    /// home; a 200 from it sets `via = .lan` and the badge goes out.
    private func startHomeWalk(_ record: PairingRecord, candidates: [String]) {
        guard homeWalk == nil, !candidates.isEmpty,
              world.now().timeIntervalSince(lastFullDirectWalk)
                >= Self.homeRediscoveryInterval else { return }
        lastFullDirectWalk = world.now()
        let before = homeLandings
        homeWalk = Task { [weak self] in
            guard let self, !Task.isCancelled else { return }
            _ = await self.pollDirect(record, candidates: candidates,
                                      patientFirst: false)
            guard !Task.isCancelled else { return }
            if self.homeLandings != before {
                self.relayLegTask?.cancel()
                self.channel?.socket?.wanted = false
            }
            self.homeWalk = nil
        }
    }

    /// What a sealed state read asks for: nothing when this phone holds no
    /// picture (or its picture is older than `fullStateFloor`), and otherwise
    /// the digest of what it is holding, so a quiet Mac may answer "keep what
    /// you have". An older Mac ignores the key and sends the whole thing.
    private func stateRequestBody() -> [String: Any] {
        // `"done": "review"` rides **unconditionally**, including on the full
        // poll that quotes no digest: the Mac builds the board it is about to
        // send *before* fingerprinting it, so a phone that asked on one poll
        // and not the next would quote a digest of a picture it never got.
        // An older Mac ignores the key and sends the whole finished column,
        // which the splice then finds already present and leaves alone.
        // `with_usage` asks the Mac to fold the usage bars into this
        // answer (`_state_with_usage`), so an away check-in is one mailbox
        // trip rather than two in series. An older Mac ignores the key,
        // sends no `usage`, and `pollUsage` / `pollUsageViaRelay` make the
        // second trip as before (`usageRodeState`).
        // The per-section quotes ride only beside `digest`, so the floor
        // bounds them exactly as it bounds the whole one: once a
        // minute the phone asks for everything from scratch.
        guard !heldStateDigest.isEmpty, let last = lastFullState,
              Date().timeIntervalSince(last) < Self.fullStateFloor else {
            return ["done": "review", "with_usage": true]
        }
        // `"cards": "delta"` rides only beside `sections`: it is the opt-in to
        // a board that is just the changed cards plus their order, and the
        // Mac can only diff against a board digest this phone quotes. An
        // older Mac ignores the key and sends the whole board.
        return ["digest": heldStateDigest, "done": "review", "with_usage": true]
            .merging(heldSectionDigests.isEmpty ? [:]
                     : ["sections": heldSectionDigests, "cards": "delta"]) { held, _ in held }
    }

    /// Whether the last state answer carried the usage bars — set by
    /// `takeUsage(from:record:)`, read by the two usage legs to skip
    /// their trip. Never persisted.
    private var usageRodeState = false

    /// Take the bars, publishing only what differs: the unchanged short line
    /// carries usage every poll and a quiet check-in must publish nothing.
    private func setUsage(_ report: UsageReport, token: String) {
        if usage != report.bars { usage = report.bars }
        usageToken = token
        let attributed = report.attribution ?? UsageAttribution()
        if attribution != attributed { attribution = attributed }
    }

    /// The bars off a state answer's `usage` key, applied exactly as the
    /// separate `usage` read applies them. Returns whether any rode.
    @discardableResult
    private func takeUsage(from body: Data, record: PairingRecord,
                           frame: StateFrame? = nil) -> Bool {
        // A poll leg hands in the carrier it already read off the main
        // actor (`StateFrame`); the socket's push still reads it here.
        guard record.token == self.record?.token,
              let carried = frame.map({ $0.usage })
                ?? (try? JSONDecoder().decode(StateUsageCarrier.self, from: body)),
              let report = carried.usage else {
            usageRodeState = false
            return false
        }
        setUsage(report, token: record.token)
        usageRodeState = true
        return true
    }

    /// The finished column, fetched once and held.
    ///
    /// The board that arrives on the poll carries only the finished cards that
    /// still want a person; this is the rest. Held in memory only — a restart
    /// refetches — and spliced back into every snapshot before anything else
    /// sees it, so `Receipts.landed`, `Outbox.alreadyLanded` and
    /// `CardCacheStore.remember(board:)` keep reading a complete Done column.
    private(set) var heldDoneArchive: [BoardCard] = []
    private var doneArchiveClearStamp = ""
    private var doneArchiveViewStamp = ""
    /// What a screen may say about the finished column while it is short.
    /// Never "there is nothing here": an empty page under a non-zero count is
    /// the one thing this must not draw.
    enum DoneArchiveState { case loading, ready, failed }
    @Published private(set) var doneArchiveState: DoneArchiveState = .loading
    private var doneArchiveInFlight = false
    private var doneArchiveAskedAt: Date?
    /// A bulk review moves the view token once per card. Thirty-eight fetches
    /// for one gesture is what this trailing floor exists to prevent.
    static let doneArchiveCoalesce: TimeInterval = 2
    static let pagedRetryFloor: TimeInterval = 20
    /// How many pages the last read of Done took, and whether the Mac left
    /// older cards out at its end.
    private var doneArchivePages = 0
    private var doneArchiveShort = false

    /// The open cards a check-in had no room for, fetched and held the same
    /// way (`ShortRow.swift`). Memory only.
    private var heldLeftOut: [BoardCard] = []
    private var heldLeftOutToken = ""
    /// Where each of them stands, from the last board that said so.
    private var leftOutPlaces: [String: Int] = [:]
    @Published private(set) var leftOutState: DoneArchiveState = .loading
    private var leftOutInFlight = false
    private var leftOutAskedAt: Date?

    /// Fold the held finished cards into a card list. The snapshot's own copy
    /// always wins on an id collision — it is the one the Mac decorated
    /// against this frame — and everything else is appended. Idempotent.
    ///
    /// Byte-for-byte the panel's `DoneArchive.splice`; two surfaces, one rule.
    static func spliceDone(_ cards: [BoardCard],
                           archive: [BoardCard]) -> [BoardCard] {
        guard !archive.isEmpty else { return cards }
        var seen = Set(cards.map(\.id))
        var out = cards
        for card in archive where !seen.contains(card.id) {
            seen.insert(card.id)
            out.append(card)
        }
        return out
    }

    /// What a fresh pair of tokens says about the copy being held.
    enum DoneArchiveAction { case keep, refresh, dropAndRefresh }

    /// The panel's `DoneArchive.decide`, spelled the same way. An empty pair
    /// is `.keep`: an older Mac withholds nothing, and dropping a held column
    /// because a field went missing would blank a page for no reason.
    static func decideDone(clear: String, view: String,
                           heldClear: String, heldView: String)
        -> DoneArchiveAction {
        if clear.isEmpty && view.isEmpty { return .keep }
        if heldClear.isEmpty && heldView.isEmpty { return .refresh }
        if clear != heldClear { return .dropAndRefresh }
        if view != heldView { return .refresh }
        return .keep
    }

    /// Splice the held archive into a snapshot, and decide whether to refetch.
    /// Called from `applyState` on **both** its exits, before `snapshot` is
    /// assigned or left standing.
    @discardableResult
    private func mergeDoneArchive(into board: inout Board) -> Bool {
        let before = board.cards.count
        defer { board.doneReadEnded = doneReadEnded(for: board) }
        board.cards = Self.spliceDone(board.cards, archive: heldDoneArchive)
        // Whether the assignment is worth making. On the `unchanged` branch
        // the board on screen already holds the spliced cards, so re-assigning
        // it every four seconds would publish a change on exactly the quiet
        // poll the conditional read exists to make free.
        let changed = board.cards.count != before
        switch Self.decideDone(clear: board.doneClearToken,
                               view: board.doneViewToken,
                               heldClear: doneArchiveClearStamp,
                               heldView: doneArchiveViewStamp) {
        case .keep:
            return changed
        case .dropAndRefresh where doneArchivePages > 1
            && board.doneCount >= heldDoneArchive.count:
            // Cards came and none went: a long column stays on screen until
            // it has been read again.
            askForDoneArchive()
        case .dropAndRefresh:
            heldDoneArchive = []
            doneArchiveClearStamp = ""
            doneArchiveViewStamp = ""
            doneArchiveState = .loading
            askForDoneArchive()
        case .refresh:
            askForDoneArchive()
        }
        return changed
    }

    private func askForDoneArchive() {
        guard !doneArchiveInFlight, !backgroundRun else { return }
        // The trailing floor, with one exception: a **cold** archive is
        // fetched at once. The floor exists so a bulk review does not become
        // thirty-eight fetches; making the first fill wait two seconds would
        // leave the page saying it is reading when it could already have read.
        let cold = heldDoneArchive.isEmpty && doneArchiveClearStamp.isEmpty
        // A read that stopped half way is a poor link, and a long column is
        // many pages: both are given time. The stamps still differ, so a
        // later check-in asks and the last change is read.
        let floor = doneArchiveState == .failed || doneArchivePages > 1
            ? Self.pagedRetryFloor : Self.doneArchiveCoalesce
        if !cold, let asked = doneArchiveAskedAt,
           Date().timeIntervalSince(asked) < floor { return }
        doneArchiveAskedAt = Date()
        doneArchiveInFlight = true
        Task { [weak self] in
            await self?.loadDoneArchive()
            self?.doneArchiveInFlight = false
        }
    }

    /// The finished column read whole, page by page, for History's names.
    /// Nothing is held or spliced: the board draws what it drew. `complete`
    /// only when the last page left nothing out; nil when nothing was read.
    func finishedCards() async -> (cards: [BoardCard], complete: Bool)? {
        guard let read = await readFinished() else { return nil }
        return (read.cards, read.end == .whole)
    }

    private struct FinishedRead {
        var cards: [BoardCard] = []
        /// The first page's stamps: a column that moved between two pages is
        /// then held as older than it is, and read again.
        var clear = ""
        var view = ""
        var end = End.stopped
        var pages = 0
        /// `short`: the Mac left cards out and names no way on. `stopped`: a
        /// page was refused, never came, or nobody is waiting any more.
        enum End { case whole, short, stopped }
    }

    /// Every page of the `done` read. `first` is handed the first page while
    /// the rest are still on their way.
    private func readFinished(
        first: (@MainActor (DoneArchivePage) -> Void)? = nil) async -> FinishedRead? {
        guard let record, !backgroundRun, canReadDone else { return nil }
        var read = FinishedRead()
        var offset = 0
        var pages = 0
        while true {
            let answer = await pageAnswer(kind: "done", offset: offset, record: record)
            guard record.token == self.record?.token else { return nil }
            guard let answer, let page = Self.donePage(answer) else {
                return pages == 0 ? nil : read
            }
            read.cards += page.cards
            pages += 1
            read.pages = pages
            if pages == 1 {
                read.clear = page.doneClearToken
                read.view = page.doneViewToken
                first?(page)
            }
            switch HistoryRules.finishedStep(offset: offset, next: page.nextOffset,
                                             more: page.more, pages: pages) {
            case .fetch(let next): offset = next
            case .whole: read.end = .whole; return read
            case .short: read.end = .short; return read
            }
            // Nobody is looking any more: what was read is enough.
            if Task.isCancelled || backgroundRun || departedAt != nil { return read }
        }
    }

    private var canReadDone: Bool {
        (knowsItIsAway && channel != nil) || homeChannel != nil
    }

    /// One page of a sealed card read (`done`, `open_cards`), `fetchCard`'s
    /// ladder.
    private func pageAnswer(kind: String, offset: Int,
                            record: PairingRecord) async -> RelayChannel.Answer? {
        let body: [String: Any] = ["offset": offset]
        if knowsItIsAway, let channel {
            return await channel.request(kind: kind, body: body,
                                         timeout: Self.relayLegCap)
        }
        return await homeChannel?.request(
            kind: kind, body: body, host: record.host,
            port: record.port, timeout: 8)
    }

    private static func donePage(_ answer: RelayChannel.Answer) -> DoneArchivePage? {
        guard answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(DoneArchivePage.self, from: answer.body),
              page.available else { return nil }
        return page
    }

    /// Fetch the finished column, every page of it, and put it on screen.
    ///
    /// The first page is drawn at once where nothing is held, so Done is not
    /// blank while a long column is read. `fetchCard`'s rule about failure: a
    /// fetch that misses leaves whatever is held standing rather than
    /// blanking a page.
    func loadDoneArchive() async {
        guard record != nil, !backgroundRun, canReadDone else { return }
        let token = record?.token
        let read = await readFinished { [weak self] page in
            guard let self, self.heldDoneArchive.isEmpty else { return }
            self.heldDoneArchive = page.cards
            self.showDoneArchive()
        }
        guard token == self.record?.token else { return }
        guard let read else {
            if heldDoneArchive.isEmpty { doneArchiveState = .failed }
            return
        }
        if read.end == .stopped {
            // Unstamped, so the next check-ins ask again; what was held of
            // the pages that did not come stays.
            heldDoneArchive = Self.spliceDone(read.cards, archive: heldDoneArchive)
            doneArchiveState = .failed
        } else {
            heldDoneArchive = read.cards
            doneArchiveClearStamp = read.clear
            doneArchiveViewStamp = read.view
            doneArchivePages = read.pages
            doneArchiveShort = read.end == .short
            doneArchiveState = .ready
        }
        showDoneArchive()
    }

    private func showDoneArchive() {
        var board = snapshot.board
        board.cards = Self.spliceDone(board.cards, archive: heldDoneArchive)
        board.doneReadEnded = doneReadEnded(for: board)
        snapshot.board = board
    }

    /// Whether a finished card still missing is one that will not come: the
    /// Mac left older ones out, or the read is of this very column.
    private func doneReadEnded(for board: Board) -> Bool {
        doneArchiveState == .ready && (doneArchiveShort
            || (board.doneClearToken == doneArchiveClearStamp
                && board.doneViewToken == doneArchiveViewStamp))
    }

    /// Ask again after a failed fetch — the Retry button's whole action.
    func retryDoneArchive() {
        if heldDoneArchive.isEmpty { doneArchiveState = .loading }
        doneArchiveAskedAt = nil
        askForDoneArchive()
    }

    /// Fold the held left-out cards into a board and ask for them again when
    /// the Mac's token moved. A held copy that is a little old still beats a
    /// card that vanishes from the list, and the board's own row wins.
    /// Beside `mergeDoneArchive`, on both exits of `applyState`.
    @discardableResult
    private func mergeLeftOut(into board: inout Board) -> Bool {
        guard !board.leftOut.token.isEmpty else {
            heldLeftOut = []
            heldLeftOutToken = ""
            leftOutPlaces = [:]
            return false
        }
        if board.leftOut.token != heldLeftOutToken {
            askForLeftOut()
        } else if board.leftOut.places.count == heldLeftOut.count {
            leftOutPlaces = Dictionary(zip(heldLeftOut.map(\.id), board.leftOut.places),
                                       uniquingKeysWith: { first, _ in first })
        }
        guard board.leftOutHere.isEmpty, !heldLeftOut.isEmpty else { return false }
        let carried = Set(board.cards.map(\.id))
        let rows = heldLeftOut.filter { !carried.contains($0.id) }
        board.leftOutHere = CardsLeftOut.tally(rows)
        board.cards = CardsLeftOut.placed(rows, among: board.cards, places: leftOutPlaces)
        return !rows.isEmpty
    }

    /// Summary and stages for the short rows, from the phone's own copy of
    /// the same revision. The prompt stays empty: the row is still short, and
    /// Save still waits for the full card.
    private func fillShortRows(_ board: inout Board) {
        for index in board.cards.indices where ShortRow.isShort(board.cards[index]) {
            let row = board.cards[index]
            guard row.summary.isEmpty, let held = cardCache.card(row.id),
                  held.revision == row.revision else { continue }
            board.cards[index].summary = held.summary
            board.cards[index].workflow = held.workflow
        }
    }

    private func askForLeftOut() {
        guard !leftOutInFlight, !backgroundRun else { return }
        if let asked = leftOutAskedAt,
           Date().timeIntervalSince(asked) < Self.pagedRetryFloor { return }
        leftOutAskedAt = Date()
        leftOutInFlight = true
        Task { [weak self] in
            await self?.loadLeftOut()
            self?.leftOutInFlight = false
        }
    }

    /// Every page of the `open_cards` read, then on screen. A set that moved
    /// between two pages is read once more from the start.
    func loadLeftOut() async {
        guard let record, !backgroundRun, canReadDone else { return }
        for _ in 0..<2 {
            guard let read = await readLeftOut(record) else {
                guard record.token == self.record?.token else { return }
                setIfChanged(\.leftOutState, .failed)
                return
            }
            guard !read.moved else { continue }
            heldLeftOut = read.cards
            heldLeftOutToken = read.token
            setIfChanged(\.leftOutState, .ready)
            // The board as it came, so a card that was held and is gone goes.
            guard heldWire.generatedAt != 0 else { return }
            var board = snapshot.board
            board.cards = Self.spliceDone(heldWire.board.cards, archive: heldDoneArchive)
            board.leftOutHere = [:]
            mergeLeftOut(into: &board)
            fillShortRows(&board)
            snapshot.board = board
            return
        }
        setIfChanged(\.leftOutState, .failed)
    }

    private func readLeftOut(_ record: PairingRecord) async
        -> (cards: [BoardCard], token: String, moved: Bool)? {
        var cards: [BoardCard] = []
        var token = ""
        var offset = 0
        for page in 0..<HistoryRules.finishedPageLimit {
            let answer = await pageAnswer(kind: "open_cards", offset: offset, record: record)
            guard record.token == self.record?.token, let answer,
                  answer.failure.isEmpty, answer.status == 200,
                  let read = try? JSONDecoder().decode(OpenCardsPage.self, from: answer.body),
                  read.available else { return nil }
            if page == 0 { token = read.token }
            guard read.token == token else { return ([], "", true) }
            cards += read.cards
            guard let next = read.nextOffset, next > offset else {
                return (cards, token, false)
            }
            offset = next
        }
        return nil
    }

    /// Try again, for the cards that are not here yet.
    func retryLeftOut() {
        leftOutState = .loading
        leftOutAskedAt = nil
        askForLeftOut()
    }

    /// Whether cards a check-in left out are still on their way, so a link
    /// to one waits.
    var cardsStillLoading: Bool {
        let board = snapshot.board
        return PhoneRouter.cardsPending(
            doneWithheld: !board.doneViewToken.isEmpty && !board.doneReadEnded,
            doneFailed: doneArchiveState == .failed,
            leftOutOwed: !board.leftOut.token.isEmpty
                && board.leftOut.token != heldLeftOutToken,
            leftOutFailed: leftOutState == .failed)
    }

    /// Write a published value only when it differs: Combine publishes an
    /// equal assignment too, and a quiet check-in must publish nothing.
    ///
    /// A key path, not `inout`: passing a published property `inout` writes it
    /// back on return whether or not it changed, which publishes.
    private func setIfChanged<T: Equatable>(
        _ target: ReferenceWritableKeyPath<PhoneClient, T>, _ value: T) {
        if self[keyPath: target] != value { self[keyPath: target] = value }
    }

    /// The test seam for the state applier, which stays private: a thin
    /// forward, so the pins that anchor on its signature keep their anchor.
    func applyStateForTests(_ body: Data, record: PairingRecord,
                            route: Via, quotedBoard: String? = nil,
                            asked: PictureOrder.Ask? = nil) -> StateOutcome {
        applyState(body, record: record, route: route, quotedBoard: quotedBoard,
                   asked: asked)
    }

    /// One whole check-in's synchronous work after the answer lands, in the
    /// order `pollDirect` runs it (rung, state, usage, widget note) plus the
    /// rung cleared when the poll ends - the nearest seam to a real pass,
    /// which needs a sealed transport. `noteAttempt` is the loop's alone and
    /// is not called here (its writes are guarded and pinned as text).
    func checkInForTests(_ body: Data, record: PairingRecord,
                         route: Via) -> StateOutcome {
        self.record = record  // the pairing a running loop would hold
        notePhase(Phase.homeOnFile)
        let outcome = applyState(body, record: record, route: route)
        _ = takeUsage(from: body, record: record)
        publishWidgetSummary()
        notePhase("")
        return outcome
    }

    /// A test's killed app: nothing flushed, nothing said goodbye to.
    func killForTests() {
        channel?.onCounters = nil
        homeChannel?.onCounters = nil
        // A dead process holds no line.
        channel?.socket?.wanted = false
        task?.cancel()
        polling?.cancel()
        relayLegTask?.cancel()
        homeWalk?.cancel()
        openingTimer?.cancel()
    }

    /// The same seam for the request body, so a test can see what the next
    /// check-in quotes; the builder itself stays private.
    func stateRequestBodyForTests() -> [String: Any] { stateRequestBody() }

    /// What happened to a `state` 200.
    enum StateOutcome { case applied, unchanged, unreadable }

    /// The one place a state body becomes the screen — both legs route their
    /// 200 through here, so the snapshot is assigned in exactly one place.
    ///
    /// `StateAnswer` is decoded **first**, and that ordering is the whole
    /// defence: `Snapshot` decodes every key tolerantly, so reading it first
    /// would turn an unchanged body into a valid *empty* snapshot and blank
    /// the fleet, the board and the needs-you count on every quiet poll.
    private func applyState(_ body: Data, record: PairingRecord,
                            route: Via, frame: StateFrame? = nil,
                            quotedBoard: String? = nil,
                            asked: PictureOrder.Ask? = nil) -> StateOutcome {
        // A picture held past its day goes on the next state, opened or not.
        if imageMemo.count > 0 { imageMemo.prune() }
        // Decoded once and read twice: the `unchanged` marker here, the
        // `sections_unchanged` list after the `Snapshot` decode below.
        // A poll leg hands in `frame`, read off the main actor in the same
        // order (`StateFrame`); the socket's push decodes here.
        let answer = frame?.answer
            ?? (try? JSONDecoder().decode(StateAnswer.self, from: body))
            ?? StateAnswer()
        if answer.unchanged {
            guard answer.stateDigest == heldStateDigest else {
                // Overtaken by a newer picture: what is held stands.
                if PictureOrder.isLate(stamp: answer.generatedAt, token: record.token,
                                       held: heldOrder, ask: asked) {
                    return .unchanged
                }
                // Only reachable through a bug on either side. Apply nothing
                // and drop the digest: the next poll asks for the whole
                // picture.
                heldStateDigest = ""
                lastFullState = nil
                return .unchanged
            }
            // A matching answer moves the held time on, unless it is late.
            if !PictureOrder.isLate(stamp: answer.generatedAt, token: record.token,
                                    held: heldOrder, ask: asked) {
                holdStamp(answer.generatedAt, token: record.token)
            }
            // The keep branch. `snapshot`, `leaseExpiresAt` and the digest
            // can only change when the digest changes, so all three stand;
            // everything else runs exactly as after a full answer, because
            // an unchanged reply suppresses the state payload and nothing
            // else.
            // The held finished cards go back before anything reads the
            // snapshot: `Receipts.landed`, `Outbox.alreadyLanded` and
            // `CardCacheStore.remember(board:)` all resolve against
            // `snapshot.board.cards`, and a card a person dragged to Done
            // writes no `closed_by` — so it is withheld the instant it
            // lands, and its receipt would never confirm.
            var keptBoard = snapshot.board
            let finished = mergeDoneArchive(into: &keptBoard)
            if mergeLeftOut(into: &keptBoard) || finished {
                snapshot.board = keptBoard
            }
            pruneSettling()
            pruneSettlingAnswers()
            pruneSettlingCards()
            prunePreferenceSettling()
            // A poll went through: the transport is back, and a `.sent`
            // press's backoff ends so a fresh press behind it on the same
            // scope is not held up to `backoffCap` for trouble that is over.
            receipts.releaseHolds()
            receipts.settled(against: snapshot, askedAt: asked?.at ?? 0)
            noteMagpieAnswer(record)
            pruneAnswerDrafts()
            setIfChanged(\.status, .live)
            setIfChanged(\.lastError, "")
            clock.lastHeard = Date()
            clock.pictureAsOf = Date()
            setIfChanged(\.via, route)
            // A check-in that lands while departed (in flight at
            // `.background`, finishing in the seconds before iOS suspends
            // the process) still applies the picture, the digest, the
            // counters and `lastHeard` — but fires no `onLive`: the outbox
            // drain and the receipt replay it kicks ask for Face ID from
            // away, and `LAContext` cannot present behind the lock with
            // nobody in front of the phone. They wait for `wake()`'s own
            // check-in, which runs after the person unlocked.
            noteLanded(route)
            if departedAt == nil { onLive?() }
            flushUsageNotesIfDue()
            return .unchanged
        }
        // `frame` present means the picture was already read (nil there is
        // unreadable, never a second try); absent, it is read here.
        guard var decoded = frame.map({ $0.snapshot }) ?? (try? JSONDecoder().decode(
            Snapshot.self, from: body)) else { return .unreadable }
        // A picture older than the one on screen applies nothing and drops
        // nothing: what is held is newer. Before the merges, or a late delta
        // would read as a mismatch and drop good digests.
        if PictureOrder.isLate(stamp: decoded.generatedAt, token: record.token,
                               held: heldOrder, ask: asked) {
            return .unchanged
        }
        // A delta answer: the sections the Mac left out are named, never
        // silently absent, and each is taken from `heldWire` — the last
        // answer as it came off the wire, never the screen, whose board has
        // the Done archive spliced in — **before** the assignment below — `decoded` holds an empty default
        // for every one of them, and the board blanking for one frame is
        // what `Receipts.landed`, `Outbox.alreadyLanded` and
        // `CardCacheStore.remember(board:)` would read. A section is kept
        // only on a digest that matches the one this phone quoted; anything
        // else applies nothing (the unchanged branch's mismatch rule) and
        // the next poll asks for the whole picture.
        for name in answer.sectionsUnchanged {
            guard let mine = heldSectionDigests[name], !mine.isEmpty,
                  answer.sectionDigests[name] == mine,
                  heldWire.generatedAt != 0 else {
                heldStateDigest = ""
                heldSectionDigests = [:]
                heldWire = Snapshot()
                lastFullState = nil
                return .unchanged
            }
            _ = decoded.carry(name, from: heldWire)
        }
        // A board that came as a per-card delta is rebuilt here, from the
        // wire copy and **before** `heldWire = decoded` and the assignment
        // (the empty-snapshot trap, a third time: a partial board on screen
        // is `Receipts.landed`, `Outbox.alreadyLanded` and
        // `CardCacheStore.remember(board:)` reading a list with only the
        // changed cards). An id the order names that the wire copy does not
        // hold, or no wire copy at all, is the mismatch rule: apply nothing,
        // drop the digests, and the next poll asks for the whole picture.
        var wasDelta = false
        if decoded.board.cardsDelta && !answer.sectionsUnchanged.contains("board") {
            let merged = BoardCardDelta.merge(order: decoded.board.cardOrder,
                                              changed: decoded.board.cards,
                                              held: heldWire.board.cards)
            // A delta is relative to the board digest the request quoted. A
            // push that landed while the request was in flight moved the wire
            // copy on, and merging against it would build a wrong board that
            // every later delta then builds on: the mismatch rule instead.
            let base = quotedBoard.map { $0 == (heldSectionDigests["board"] ?? "") } ?? true
            guard base, merged.missing.isEmpty, heldWire.generatedAt != 0 else {
                heldStateDigest = ""
                heldSectionDigests = [:]
                heldWire = Snapshot()
                lastFullState = nil
                return .unchanged
            }
            decoded.board.cards = merged.cards
            wasDelta = true
        }
        decoded.board.cardsDelta = false
        decoded.board.cardOrder = []
        // The wire copy is taken before the Done archive is spliced in, so
        // the next delta carries the Mac's own section and not ours.
        heldWire = decoded
        // Before the assignment, for the reason stated on the keep branch.
        var freshBoard = decoded.board
        mergeDoneArchive(into: &freshBoard)
        mergeLeftOut(into: &freshBoard)
        fillShortRows(&freshBoard)
        decoded.board = freshBoard
        snapshot = decoded
        // Before `settled`, which stamps what this picture confirms.
        holdStamp(decoded.generatedAt, token: record.token)
        pruneSettling()
        pruneSettlingAnswers()
        pruneSettlingCards()
        prunePreferenceSettling()
        // The transport is back (the keep branch's rule, above).
        receipts.releaseHolds()
        // The honest half: a press is *done* when something a person can see
        // says so, and `stuck` when nothing ever did. `settlingTimeout`
        // still decides only whether a control stops dimming.
        receipts.settled(against: snapshot, askedAt: asked?.at ?? 0)
        // Every live answer, a delta too, reaches Recent's saved copy.
        noteMagpieAnswer(record)
        pruneAnswerDrafts()
        setIfChanged(\.status, .live)
        setIfChanged(\.lastError, "")
        clock.lastHeard = Date()
        setIfChanged(\.via, route)
        leaseExpiresAt = decoded.devices.leaseExpiresAt(
            deviceId: record.deviceId)
        heldStateDigest = decoded.stateDigest
        heldSectionDigests = answer.sectionDigests
        // A delta is not a whole picture: the floor keeps counting from the
        // last whole one, so a minute of deltas still ends in a full read.
        if answer.sectionsUnchanged.isEmpty && !wasDelta {
            lastFullState = Date()
        }
        clock.pictureAsOf = Date()
        noteOfferedHosts(decoded.devices.hosts, record: record)
        // A banner about a row the desk has dealt with is a stale alert;
        // the Mac's own count is the reading that retires it.
        if !backgroundRun {
            // A new Needs you arrival while the app is open: one warning
            // tap, on a rise only. The first live reading is a baseline.
            if NeedsYouHaptic.rises(previous: liveNeedsYouCount,
                                    current: snapshot.needsYouCount) {
                Haptics.warning()
            }
            liveNeedsYouCount = snapshot.needsYouCount
            PushRegistrar.shared.clearDeliveredIfQuiet(
                needsYou: snapshot.needsYouCount)
            // The Lock Screen card follows the same list: started, updated
            // or ended here, and handed to the Mac to carry on with the
            // app closed. Foreground only, `Activity.request`'s own rule.
            LiveActivityController.shared.reconcile(snapshot: snapshot,
                                                    client: self)
            // The bytes just decoded are the picture a cold launch will
            // draw. Not under a background run: `.completeFileProtection`
            // files are unwritable with the screen locked.
            // A delta answer is never remembered: the held picture is
            // always a whole one.
            if answer.sectionsUnchanged.isEmpty && !wasDelta {
                heldPicture.remember(body: body, digest: decoded.stateDigest,
                                     token: record.token)
            }
        }
        // Departed: no `onLive` — the keep branch's reason, above.
        noteLanded(route)
        if departedAt == nil { onLive?() }
        flushUsageNotesIfDue()
        return .applied
    }

    /// Remember the newest applied picture's time. A time behind the held one
    /// is the Mac's clock stepping back, which voids the stamps taken on it.
    private func holdStamp(_ stamp: Double, token: String) {
        guard stamp > 0 else { return }
        if token == heldOrder.token, stamp < heldOrder.stamp {
            receipts.forgetLandedStamps()
        }
        heldOrder = PictureOrder.Held(token: token, stamp: stamp)
    }

    /// A live answer was applied: Recent may trust the Mac's list, and its
    /// saved copy follows. A background refresh writes nothing.
    private func noteMagpieAnswer(_ record: PairingRecord) {
        guard !backgroundRun else { return }
        magpieAnsweredAt = magpieClock()
        setIfChanged(\.magpieLive, true)
        keepMagpieRecent(token: record.token)
    }

    /// Draw the held picture, once, on a launch that has decoded nothing
    /// yet. The second permitted assignment of `snapshot`, and deliberately
    /// nothing else: no `status`, no `lastHeard`, no `heldStateDigest` (the
    /// first poll asks for the whole picture), no `onLive`, no receipts, no
    /// widget — a restored picture is not evidence of anything.
    private func restoreHeldPicture(_ token: String) {
        guard snapshot.generatedAt == 0,
              let (body, savedAt) = heldPicture.restore(for: token),
              let held = try? JSONDecoder().decode(Snapshot.self, from: body),
              held.generatedAt != 0 else { return }
        snapshot = held
        clock.pictureAsOf = savedAt
    }

    /// The home walk, on the addresses handed in. True when one of them gave
    /// an HTTP answer at all — whatever the verdict was — which is also when
    /// it has already applied the snapshot, set `via = .lan`, promoted the
    /// winning address and fetched the usage bars. False means nothing
    /// connected, and the caller decides what that is worth.
    ///
    /// `patientFirst` is the home rule: the address on file gets the full 8s
    /// there, because it is the one that ought to answer. Away it is just
    /// another probe, and `Self.directProbe` is what a silent host may cost.
    private func pollDirect(_ record: PairingRecord, candidates: [String],
                            patientFirst: Bool,
                            firstTimeout: TimeInterval? = nil) async -> Bool {
        guard let home = homeChannel else { return false }
        // A failure is written only if nothing landed since this began.
        let began = landings
        for (index, host) in candidates.enumerated() {
            guard case .ok = PhoneActions.homeURL(host: host, port: record.port)
            else { continue }
            // The home walk says which address it is on; the away probe
            // behind a relay answer was already worded by `pollOnce`.
            if patientFirst {
                notePhase(index == 0
                    ? Phase.homeOnFile
                    : Phase.homeOther(index + 1, of: candidates.count))
            }
            // The address on file keeps the patient timeout; the probes
            // behind it are short, since the whole walk runs inside one poll.
            let timeout: TimeInterval = (patientFirst && index == 0)
                ? (firstTimeout ?? 8) : Self.directProbe
            // nil is a transport error: nothing there. Only a failure to
            // *connect* moves the walk on — everything below is this Mac
            // answering.
            // The board digest this request quotes (see `pollViaRelay`): a
            // home probe while away can race a socket push.
            let quotedBoard = heldSectionDigests["board"] ?? ""
            let asked = PictureOrder.Ask(at: Date().timeIntervalSince1970,
                                         held: heldOrder)
            guard let answer = await home.request(
                kind: "state", body: stateRequestBody(), host: host,
                port: record.port, timeout: timeout) else { continue }
            // Read off the main actor, straight after the transport's own
            // await (`StateFrame`): a whole picture parsed here stalled the
            // screen mid-scroll.
            let frame = await world.unpack(answer.body)
            // The pairing is read again after both awaits, as the relay
            // path does: an unpair or re-pair while this answer was on the
            // wire or being read must not be drawn over.
            guard record.token == self.record?.token else { return true }
            if answer.failure == RelayChannel.Trouble.cutShort { return true }
            takeRelayPass(answer.relayPass, record: record)
            takeSocketAddress(answer.socketAddress, record: record)
            // One exception first: a 421 is the Mac saying this address is
            // a tunnel it does not serve — skip it, keep the pairing, and
            // never promote it over the address that works.
            if answer.misdirected { continue }
            // Something answered that did not prove it is the Mac (a hotel
            // page, or its "forbidden"): the walk moves on, and away access
            // is still asked.
            if answer.unverified {
                switch answer.status {
                case 403:
                    doorRefusalMet = true
                    opening.note(trouble: .homeRefused)
                default:
                    opening.note(trouble: .foreignHome)
                }
                continue
            }
            // This is the Mac, so the walk stops here and the address is
            // worth keeping. A removal the Mac cannot prove does look like a
            // Mac that cannot be reached, on purpose: the screen then offers
            // Connect again as the person's press.
            // An earlier address's unproven refusal says nothing now.
            doorRefusalMet = false
            if index > 0 { onPromote?(host) }
            if forgetOnProof(answer.goodbye) { return true }
            // A sealed refusal (a skewed clock, a replay the Mac could not
            // fast-forward) is worded, not acted on: the pairing stands.
            guard answer.failure.isEmpty else {
                if landings == began {
                    status = .unreachable
                    lastError = answer.failure
                }
                return true
            }
            guard answer.status == 200 else {
                if landings == began {
                    status = .unreachable
                    lastError = answer.detail.isEmpty
                        ? "The Mac refused (HTTP \(answer.status))."
                        : answer.detail
                }
                return true
            }
            guard applyState(answer.body, record: record,
                             route: .lan, frame: frame,
                             quotedBoard: quotedBoard,
                             asked: asked) != .unreadable else {
                status = .unreachable
                lastError = "The Mac sent something this app could not read."
                return true
            }
            if !takeUsage(from: answer.body, record: record, frame: frame) {
                await pollUsage(host: host, record: record, timeout: timeout)
            }
            // After both the snapshot and the usage landed (or the usage
            // kept its last bars) — the tile's note is one check-in, whole.
            publishWidgetSummary()
            await fetchLog(host: host)
            await fetchConversation(host: host)
            return true
        }
        return false
    }

    /// One state poll through the mailbox. Every failure is worded —
    /// "Could not reach the relay.", "An envelope failed verification." —
    /// and a failed poll never leaves a stale screen drawn live.
    ///
    /// `deadline` is the whole check-in's, not one leg's: `nil` is the
    /// foreground, where each leg simply gets the channel's 45s: and a date
    /// is `backgroundRefresh`'s budget, from which each leg takes what is
    /// **left at the moment it starts** rather than a slice reserved up
    /// front. A fixed slice is how the state leg came to be handed less
    /// time than the Mac's own idle wake-up, so it was abandoned every run
    /// — and an abandoned relay leg is not free. True when a snapshot
    /// landed.
    @discardableResult
    private func pollViaRelay(_ channel: RelayChannel,
                              record: PairingRecord,
                              hedge: Bool = false,
                              deadline: Date? = nil) async -> Bool {
        // A background run divides its budget; a check-in on screen waits
        // less for a Mac the mailbox heard lately (`AwayRules.checkInLimit`).
        let stateLeg = deadline == nil
            ? AwayRules.checkInLimit(lastAnswered: channel.lastAnswered,
                                     now: world.now(), lastFailed: link.failures > 0)
            : Self.relayLeg(deadline)
        guard stateLeg > 0 else { return false }
        channel.hedgeCheckIn = hedge
        let began = landings
        let beganHome = homeLandings
        notePhase(Phase.relayAsking)
        // The board digest this request quotes: a socket push may replace the
        // held board before the answer comes back (`applyState`'s `base`).
        let quotedBoard = heldSectionDigests["board"] ?? ""
        let asked = PictureOrder.Ask(at: Date().timeIntervalSince1970,
                                     held: heldOrder)
        if channel.socket?.isOpen == true, channel.socket?.peerPresent == true {
            opening.note(step: .line)
        }
        let answer = await channel.request(kind: "state",
                                           body: stateRequestBody(),
                                           timeout: stateLeg)
        // Off the main actor, and before the pairing check below, so the
        // check still reads the moment the answer is applied (`StateFrame`).
        let frame = await world.unpack(answer.body)
        guard record.token == self.record?.token else { return false }
        // Home answered while this was out: nothing of it may draw AWAY.
        guard homeLandings == beganHome else { return false }
        guard answer.failure.isEmpty else {
            // A check-in the phone itself abandoned says nothing about the
            // Mac: the screen keeps what it had, as the home walk does.
            if answer.failure == RelayChannel.Trouble.cutShort { return false }
            noteTrouble(answer.failure)
            if status != .unpaired, landings == began {
                status = .unreachable
                lastError = answer.failure
            }
            return false
        }
        landedViaLine = answer.viaLine
        guard answer.status == 200,
              applyState(answer.body, record: record,
                         route: .relay, frame: frame,
                         quotedBoard: quotedBoard,
                         asked: asked) != .unreadable else {
            status = .unreachable
            lastError = answer.detail.isEmpty
                ? "The Mac sent something this app could not read."
                : answer.detail
            return false
        }
        // The bars are the leg worth dropping when a budget runs thin: a
        // miss keeps the last ones, and the tile's counts have landed.
        let usageLeg = Self.relayLeg(deadline)
        if !takeUsage(from: answer.body, record: record, frame: frame),
           usageLeg >= Self.usageLegFloor {
            await pollUsageViaRelay(channel, record: record, timeout: usageLeg)
        }
        // The relay path feeds the tile too: away from home is exactly when
        // the home-screen numbers are the ones being read.
        publishWidgetSummary()
        await fetchLog()
        // While the faster away loop runs it owns the terminal leg, so the
        // two together stay inside the relay's frames-per-minute budget.
        if terminalFollowTask == nil { await fetchTerminalBytes() }
        await fetchConversation()
        return true
    }

    /// What one relay leg may spend: everything left before `deadline`,
    /// never more than the channel's own default. `nil` is the foreground,
    /// which has no budget to divide.
    private static func relayLeg(_ deadline: Date?) -> TimeInterval {
        guard let deadline else { return relayLegCap }
        return min(relayLegCap, deadline.timeIntervalSinceNow)
    }
    private static let relayLegCap: TimeInterval = 45
    /// Under this, the bars are not worth the round trip.
    private static let usageLegFloor: TimeInterval = 4

    /// The usage report, same rules as `pollUsage`: a miss keeps the last
    /// bars and never marks the Mac unreachable.
    private func pollUsageViaRelay(_ channel: RelayChannel,
                                   record: PairingRecord,
                                   timeout: TimeInterval = 45) async {
        let answer = await channel.request(kind: "usage", body: ["query": ""],
                                           timeout: timeout)
        guard record.token == self.record?.token else { return }
        guard answer.failure.isEmpty, answer.status == 200 else { return }
        guard let report = try? JSONDecoder().decode(
            UsageReport.self, from: answer.body) else { return }
        setUsage(report, token: record.token)
    }

    /// Same host, key and timeout as the state 200 that just landed — a
    /// sealed `usage` frame, never a POST. 404 / 5xx / timeout / decode fail
    /// keep the last bars. Only the sealed goodbye un-pairs.
    private func pollUsage(host: String, record: PairingRecord,
                           timeout: TimeInterval) async {
        guard let home = homeChannel else { return }
        guard let answer = await home.request(
            kind: "usage", body: ["query": ""], host: host, port: record.port,
            timeout: timeout) else { return }
        // The walk that started this fetch may have been replaced by a
        // new pairing while we awaited. Do not publish Mac A's bars
        // under Mac B's token.
        guard record.token == self.record?.token else { return }
        if forgetOnProof(answer.goodbye) { return }
        guard answer.failure.isEmpty, answer.status == 200 else { return }
        guard let report = try? JSONDecoder().decode(
            UsageReport.self, from: answer.body) else { return }
        setUsage(report, token: record.token)
    }

    /// How often the diary is asked for behind the regular poll; the away
    /// poll is every 8 s and one mailbox round trip per fetch is the cost.
    static let logInterval: TimeInterval = 30
    static let logRetention: TimeInterval = 86400
    static let logCap = 500

    /// The diary, on the leg the last state poll used — relay when the phone
    /// knows it is away, else the home address just answered (`host`), else
    /// the one on file. `since=` the newest entry held keeps the delta small;
    /// the page is merged by id, sorted newest first and pruned. Only the
    /// sealed goodbye un-pairs, as in `pollUsage`; every failure keeps the
    /// last list. Never called from `backgroundRefresh`.
    /// False when the Mac did not answer with a diary.
    @discardableResult
    func fetchLog(force: Bool = false, host: String? = nil) async -> Bool {
        guard let record, !backgroundRun else { return false }
        guard force || Date().timeIntervalSince(lastLogFetch) >= Self.logInterval
        else { return true }
        lastLogFetch = Date()
        let since = log.first?.ts ?? 0
        let body: [String: Any] = ["query": since > 0 ? "since=\(since)" : ""]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "log", body: body,
                                           timeout: AwayRules.followLimit)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "log", body: body, host: host ?? record.host,
                port: record.port, timeout: 8)
        } else {
            return false
        }
        guard record.token == self.record?.token else { return false }
        guard let answer else { return false }
        if forgetOnProof(answer.goodbye) {
            return false
        }
        guard answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(LogPage.self, from: answer.body)
        else { return false }
        mergeLog(page.events)
        return true
    }

    /// The agent screen saying which Dark Army-owned terminal it is showing, or
    /// none. A change resets the away feed's cursor, so the first frame for
    /// a new session is a whole paint under its own name.
    func watchTerminal(_ sessionId: String?) {
        let next = (sessionId?.isEmpty ?? true) ? nil : sessionId
        guard next != terminalWatching else { return }
        terminalWatching = next
        terminalCursor = -1
        restartTerminalFollow()
    }

    /// Away, the open terminal is fed by the sealed `terminal` read. A
    /// held-open stream cannot ride the relay (`docs/transport-contract.md`,
    /// *Away, the same emulator is fed by the poll*: iOS suspends background
    /// sockets, and the relay carries sealed request and answer pairs, not a
    /// held-open route), so while the pane is up the phone asks on its own
    /// faster loop (`PhoneLiveRefresh.awayTerminalSeconds`) instead of waiting
    /// for the 8 s check-in. One hop per ask, never a `more` loop; the same
    /// read, so no action tuple and no relay frame kind changes. Stops when
    /// nothing is watched; asks only while the pane listens, the phone is
    /// away and the app is in front.
    private func restartTerminalFollow() {
        terminalFollowTask?.cancel()
        terminalFollowTask = nil
        guard terminalWatching != nil else { return }
        terminalFollowTask = Task { [weak self] in
            while !Task.isCancelled {
                let nanos = UInt64(PhoneLiveRefresh.awayTerminalSeconds * 1_000_000_000)
                try? await Task.sleep(nanoseconds: nanos)
                guard !Task.isCancelled, let self else { return }
                guard PhoneLiveRefresh.awayTerminalAsks(
                    watching: self.terminalWatching != nil,
                    listening: self.onTerminalBytes != nil,
                    away: self.knowsItIsAway,
                    foreground: self.departedAt == nil && !self.backgroundRun)
                else { continue }
                await self.fetchTerminalBytes()
            }
        }
    }

    /// The conversation screen saying which session it is showing, or none.
    /// The cache holds the cursor; this only names the watched id.
    func watchConversation(_ sessionId: String?) {
        let next = (sessionId?.isEmpty ?? true) ? nil : sessionId
        guard next != conversationWatching else { return }
        conversationWatching = next
        // A screen opened afresh starts with no old failure to show.
        if let next, conversationMisses[next] != nil { conversationMisses[next] = nil }
    }

    /// Try again on a chat: ask now. An empty chat forgets what was said
    /// about it and reads as loading until the reply; one that holds messages
    /// keeps the line under them, which only a page that lands removes.
    func askConversationAgain(_ sessionId: String) async {
        let wasAgain = conversationMisses[sessionId]?.again ?? false
        let holdsMessages = conversationCache.conversations[sessionId]?.turns.isEmpty == false
        if !holdsMessages, conversationMisses[sessionId] != nil {
            conversationMisses[sessionId] = nil
        }
        if conversationUnavailable[sessionId] != nil { conversationUnavailable[sessionId] = nil }
        watchConversation(sessionId)
        await catchUpConversation(sessionId)
        // A failed Try again is still a failure in a row: the line under the
        // last message must not go away as though the chat were up to date.
        if wasAgain, var miss = conversationMisses[sessionId], !miss.again {
            miss.again = true
            conversationMisses[sessionId] = miss
        }
    }

    /// One failed read of the watched chat, written only on a change. A trip
    /// that never came back is counted, without a word from it.
    private func noteConversationMiss(_ sessionId: String, status: Int, words: String,
                                      away: Bool) {
        noteUnanswered("conversation", status: status, away: away)
        guard conversationWatching == sessionId else { return }
        let miss = ReadMiss.next(after: conversationMisses[sessionId], reason: words)
        if conversationMisses[sessionId] != miss { conversationMisses[sessionId] = miss }
    }

    /// The same, from a screen that may no longer be the watched one: a
    /// sheet closing over another agent's screen, whose `onDisappear` can
    /// land after the screen underneath re-asserted its own watch.
    func watchConversation(_ sessionId: String?, ifWatching own: String) {
        guard conversationWatching == own else { return }
        watchConversation(sessionId)
    }

    /// One page of the watched conversation, home or away. Returns the
    /// page's `more`. The sealed goodbye un-pairs; a 404 latches
    /// `conversationUnsupported`.
    @discardableResult
    func fetchConversation(host: String? = nil) async -> Bool {
        guard let record, !backgroundRun, !conversationUnsupported,
              let sid = conversationWatching, !sid.isEmpty else { return false }
        let since = conversationCache.nextSeq(sid)
        let key = conversationCache.key(sid)
        var body: [String: Any] = [:]
        // A helper's key (`<session>#<agent>`) adds `agent`; a session's
        // query is unchanged (`ConversationSubject.query`).
        body["query"] = ConversationSubject.query(key: sid, since: since, cursorKey: key,
                                                  work: workReadings[sid]?.rev ?? "0")
        let answer: RelayChannel.Answer?
        let away = knowsItIsAway
        if away, let channel {
            answer = await channel.request(kind: "conversation", body: body,
                                           timeout: AwayRules.followLimit)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "conversation", body: body, host: host ?? record.host,
                port: record.port, timeout: 8)
        } else {
            return false
        }
        guard record.token == self.record?.token else { return false }
        guard let answer else {
            noteConversationMiss(sid, status: 0, words: ReadTrouble.noAnswer, away: away)
            return false
        }
        if forgetOnProof(answer.goodbye) {
            return false
        }
        // An unsealed home answer could be anybody's, a 421 included: none of
        // its words are drawn, and it latches nothing.
        if answer.unverified || answer.misdirected {
            noteConversationMiss(sid, status: answer.status,
                                 words: ReadTrouble.noAnswer, away: away)
            return false
        }
        if answer.status == 404 {
            // The Mac answered: an older failed read no longer stands.
            if conversationMisses[sid] != nil { conversationMisses[sid] = nil }
            // Two Macs say 404 here. One that has never heard of the
            // `conversation` kind — the snapshot carries no
            // `conversation_supported` — is an older Mac, and the latch
            // is right. One that carries the marker knows the kind and is
            // saying it is not watching *this* session (finished,
            // restarted, evicted): that is this session's own reason,
            // never a reason to stop asking for every other agent until
            // the next pairing. Latching here on a per-session 404 blanked
            // the Conversation screen for the whole fleet.
            if !snapshot.board.conversationSupported {
                conversationUnsupported = true
                return false
            }
            let reason = answer.detail.isEmpty
                ? "Dark Army is not watching that session" : answer.detail
            if conversationUnavailable[sid] != reason {
                conversationUnavailable[sid] = reason
            }
            return false
        }
        guard answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(ConversationPage.self,
                                                   from: answer.body)
        else {
            // Leaving is not failing: a cut-short read says nothing.
            if answer.failure != RelayChannel.Trouble.cutShort {
                noteConversationMiss(sid, status: answer.status,
                                     words: ReadTrouble.words(
                                        failure: answer.failure, status: answer.status,
                                        detail: answer.detail, readable: false),
                                     away: away)
            }
            return false
        }
        guard conversationWatching == sid else { return false }
        if conversationMisses[sid] != nil { conversationMisses[sid] = nil }
        if page.available {
            // Written only on a change: a check-in that brought nothing
            // must not publish a screen of thousands of rows.
            if conversationUnavailable[sid] != nil { conversationUnavailable[sid] = nil }
            let restarted = page.reset || (!key.isEmpty && page.key != key)
            let held = restarted ? nil : workReadings[sid]
            // Written only on a change: a new revision or a new minute.
            let reading = WorkInHand.merged(page.work, into: held)
            if workReadings[sid] != reading { workReadings[sid] = reading }
            conversationCache.apply(page, session: sid)
        } else if conversationUnavailable[sid] != page.reason {
            conversationUnavailable[sid] = page.reason
        }
        return page.more
    }

    /// The Conversation screen saying whether it wants the quick follow.
    func followConversation(_ on: Bool) {
        conversationFollowing = on
    }

    /// One follow ask for the watched conversation: a page, and at most
    /// two more while the Mac says there is more. Skipped while another
    /// follow ask is out, in the background run, or with nothing watched.
    /// `fetchConversation` itself is untouched; its pages dedupe in the
    /// cache, so a check-in's page landing beside this one is harmless.
    func followConversationOnce() async {
        guard !conversationFollowInFlight, !backgroundRun, departedAt == nil,
              conversationWatching != nil else { return }
        conversationFollowInFlight = true
        defer { conversationFollowInFlight = false }
        for _ in 0..<3 {
            let more = await fetchConversation()
            if !more { break }
        }
    }

    /// Page until `more` is false, bounded by the hop caps, stopping when
    /// the watch moves. Tail-first: after a page (it carries `total`), a
    /// present further off than the hops left can reach makes the cursor
    /// jump to the last page (`ConversationCatchUp.jump`). Whatever stops
    /// the loop, the cache writes what it holds once, not per page.
    func catchUpConversation(_ sessionId: String) async {
        let hops = knowsItIsAway ? Self.awayCatchUpHops : Self.homeCatchUpHops
        for hop in 1...hops {
            guard conversationWatching == sessionId else { break }
            let more = await fetchConversation()
            if !more { break }
            if let held = conversationCache.conversations[sessionId],
               let jump = ConversationCatchUp.jump(
                   nextSeq: held.nextSeq, total: held.total, hopsLeft: hops - hop) {
                conversationCache.skipAhead(to: jump, session: sessionId)
            }
        }
        conversationCache.flush()
    }

    /// The pane asking for a fresh paint on the next check-in — a
    /// re-attach away (the scene came back, or the route changed).
    func restartTerminalFeed() {
        terminalCursor = -1
    }

    /// The away pane's own grid, quoted on every check-in so the Mac sizes
    /// the pty to the phone's screen (`terminal_phone_resize`, which yields
    /// to the Mac's own pane). Nil until the pane has laid out; the poll
    /// then asks with no size and the Mac leaves the width alone. Set by
    /// the pane alone, and only while it polls — at home the size rides
    /// the stream's own frame.
    var terminalPhoneSize: (cols: Int, rows: Int)?

    /// The held-open home stream for a hosted session, or nil where this
    /// phone has no sealed home channel. `HomeTransport.swift` seals the
    /// opening frame and builds the address; this only asks.
    func terminalStream(session: String) -> SealedTerminalStream? {
        guard let record, let home = homeChannel else { return nil }
        return home.openTerminalStream(session: session, host: record.host,
                                       port: record.port)
    }

    /// The stream's plain 403 carried the Mac's goodbye: the same rule
    /// every other route asks.
    func noteTerminalGoodbye(_ proof: PairingGoodbye.Proof) {
        forgetOnProof(proof)
    }

    /// The away feed: the bytes the watched terminal printed since the
    /// cursor, on the relay leg only — at home the pane holds its own
    /// stream. `fetchLog`'s shape, and for `fetchLog`'s reason: a **read**
    /// on the sealed door, so it widens no action tuple and checks no away
    /// lease. `grid=0` because the phone feeds an emulator and wants no
    /// rows; **one hop per poll, never a `more` loop** — a cursor that
    /// falls behind self-heals into a paint on the Mac's side. A 404 is an
    /// older Mac that has never heard of the kind: latched, so it is asked
    /// once.
    func fetchTerminalBytes() async {
        // One ask at a time: the check-in's, the pane's after a keystroke and
        // the faster away loop's all quote the same cursor, and two in the
        // air would feed the same bytes twice.
        guard !terminalFetchInFlight else { return }
        terminalFetchInFlight = true
        defer { terminalFetchInFlight = false }
        // A latched 404 asks no more, but a second terminal is told at once.
        if terminalUnsupported, !backgroundRun, knowsItIsAway, terminalWatching != nil {
            onTerminalTrouble?(PhoneTerminalPane.olderMacSentence)
        }
        guard let record, !backgroundRun, !terminalUnsupported, knowsItIsAway,
              let sessionId = terminalWatching, onTerminalBytes != nil,
              snapshot.board.terminalStreamSupported, let channel else { return }
        var query = "session=\(sessionId)&grid=0&since_bytes=\(terminalCursor)"
        // The phone's own screen, so the Mac lays the output out for it
        // rather than for the Mac's window — a `painted` frame comes back
        // when the size took, and the emulator starts over at that width.
        if let size = terminalPhoneSize, size.cols > 0, size.rows > 0 {
            query += "&cols=\(size.cols)&rows=\(size.rows)"
        }
        let body: [String: Any] = ["query": query]
        let answer = await channel.request(kind: "terminal", body: body,
                                           timeout: AwayRules.followLimit)
        guard record.token == self.record?.token else { return }
        if forgetOnProof(answer.goodbye) {
            return
        }
        if answer.status == 404 { terminalUnsupported = true }
        guard answer.failure.isEmpty, answer.status == 200,
              let frame = try? JSONDecoder().decode(TerminalBytesFrame.self,
                                                    from: answer.body)
        else {
            // Leaving is not failing: a cut-short read says nothing, and a
            // pane re-aimed meanwhile is not told about another's read.
            if answer.failure != RelayChannel.Trouble.cutShort {
                noteUnanswered("terminal", status: answer.status, away: true)
                if terminalWatching == sessionId {
                    // An unsealed answer's words are never drawn.
                    onTerminalTrouble?(answer.unverified ? ReadTrouble.noAnswer
                        : answer.status == 404 ? PhoneTerminalPane.olderMacSentence
                        : ReadTrouble.words(failure: answer.failure, status: answer.status,
                                            detail: answer.detail, readable: false))
                }
            }
            return
        }
        guard terminalWatching == sessionId else { return }
        if frame.available, frame.bytesRead >= 0 { terminalCursor = frame.bytesRead }
        onTerminalBytes?(frame)
    }

    /// Try again on the away terminal: ask now, whatever an earlier answer
    /// latched. While a read is already out nothing more is sent; its result
    /// answers the press.
    func askTerminalAgain(_ session: String) async {
        terminalUnsupported = false
        if terminalWatching != session { watchTerminal(session) }
        await self.fetchTerminalBytes()
    }

    /// One card, in full, with the plan document it points at.
    ///
    /// `fetchLog`'s shape exactly, and for `fetchLog`'s reason: a read on the
    /// sealed doors, so it widens no action tuple and checks no away lease.
    /// Called from the card screen's own `.task` and from the agent sheet's
    /// journey rail (`loadJourney`, only when its card has moved on since
    /// the held report) and from **nowhere else** — never from `poll`, never from
    /// `backgroundRefresh` — because a screen nobody is looking at has no
    /// card to read.
    ///
    /// A 404 is an older Mac that has never heard of the `card` kind: nil,
    /// and not an error. The card screen falls back to the snapshot's preview
    /// and holds Save.
    func fetchCard(_ cardId: String, thread: Bool = false) async -> CardFull? {
        guard let record, !backgroundRun, !cardId.isEmpty else { return nil }
        let body: [String: Any] = [
            "query": "card=\(cardId)" + (thread ? "&thread=1" : "")]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "card", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "card", body: body, host: record.host,
                port: record.port, timeout: 8)
        } else {
            return nil
        }
        guard record.token == self.record?.token else { return nil }
        guard let answer else { return nil }
        if forgetOnProof(answer.goodbye) {
            return nil
        }
        guard answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(CardFull.self, from: answer.body)
        else { return nil }
        return page
    }

    /// Fills in the merge state and line, and the review verdict, that
    /// `ReceiptLedger.effect(for:)` cannot see: the card as the snapshot
    /// holds it at the press. Pure.
    static func reviewAndMergeBaseline(_ effect: ReceiptEffect,
                                       in snapshot: Snapshot) -> ReceiptEffect {
        switch effect {
        case .cardMergeState(let cardId, _, _):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return effect }
            return .cardMergeState(cardId: cardId, before: card.mergeState,
                                   line: card.mergeLine)
        case .cardReviewRunning(let cardId, _):
            guard let card = snapshot.board.cards.first(where: { $0.id == cardId })
            else { return effect }
            return .cardReviewRunning(cardId: cardId, verdict: card.reviewVerdict)
        default:
            return effect
        }
    }

    /// A Done card's branch against the main line (`card_changes`), or one
    /// file's changes when `file` and `tip` are given.
    ///
    /// `fetchCard`'s shape exactly, and for its reason: a read on the sealed
    /// doors, so it widens no action tuple and checks no away lease. Called
    /// from the card screen when its CHANGES row opens and from **nowhere
    /// else** — never from `poll`, never from `backgroundRefresh`, never the
    /// widget — because a screen nobody is looking at has no branch to read.
    /// `card`, `file` and `tip` ride the sealed body, never a query string.
    ///
    /// A 404 is an older Mac that has never heard of the kind: nil.
    func fetchCardChanges(_ cardId: String) async -> CardChangesReport? {
        guard let data = await cardChangesAnswer(["card": cardId]) else {
            return nil
        }
        return try? JSONDecoder().decode(CardChangesReport.self, from: data)
    }

    /// Every card's side folder with a plain status (`worktrees`): the
    /// sealed read, `fetchCardChanges`' shape, relay first when away. Called
    /// from a project's screen when it appears and on pull, and from
    /// **nowhere else** — never `poll`,
    /// `backgroundRefresh` or the widget. A 404 is an older Mac: nil.
    func fetchWorktrees() async -> WorktreesPage? {
        guard let record, !backgroundRun else { return nil }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "worktrees", body: [:],
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "worktrees", body: [:], host: record.host,
                port: record.port, timeout: 30)
        } else {
            return nil
        }
        guard record.token == self.record?.token else { return nil }
        guard let answer else { return nil }
        if forgetOnProof(answer.goodbye) {
            return nil
        }
        guard answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(WorktreesPage.self, from: answer.body)
    }

    /// One project's own git state (`project_git`): the sealed read,
    /// `fetchWorktrees`' shape, relay first when away. Called from the Files
    /// screen when it appears, on pull and on a project change, never from a
    /// poll. `root` and `file` ride the sealed body. A 404 is an older Mac.
    func fetchProjectGit(root: String) async -> ProjectGitPage? {
        guard let data = await projectGitAnswer(["root": root]) else { return nil }
        return try? JSONDecoder().decode(ProjectGitPage.self, from: data)
    }

    /// One changed file's diff, by its index in the page.
    func fetchProjectGitDiff(root: String, file: Int) async -> ProjectGitDiff? {
        guard let data = await projectGitAnswer(["root": root, "file": file]) else {
            return nil
        }
        return try? JSONDecoder().decode(ProjectGitDiff.self, from: data)
    }

    private func projectGitAnswer(_ body: [String: Any]) async -> Data? {
        guard let record, !backgroundRun, !(body["root"] as? String ?? "").isEmpty
        else { return nil }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "project_git", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "project_git", body: body, host: record.host,
                port: record.port, timeout: 30)
        } else {
            return nil
        }
        guard record.token == self.record?.token else { return nil }
        guard let answer else { return nil }
        if forgetOnProof(answer.goodbye) {
            return nil
        }
        guard answer.failure.isEmpty, answer.status == 200 else { return nil }
        return answer.body
    }

    /// One file's changes, by its index in the page and the tip it was read
    /// at (a moved branch is refused by the Mac, not drawn).
    func fetchCardChangeDiff(_ cardId: String, file: Int,
                             tip: String) async -> CardChangeDiff? {
        guard let data = await cardChangesAnswer(
            ["card": cardId, "file": file, "tip": tip]) else { return nil }
        return try? JSONDecoder().decode(CardChangeDiff.self, from: data)
    }

    private func cardChangesAnswer(_ body: [String: Any]) async -> Data? {
        guard let record, !backgroundRun, !(body["card"] as? String ?? "").isEmpty
        else { return nil }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "card_changes", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "card_changes", body: body, host: record.host,
                port: record.port, timeout: 15)
        } else {
            return nil
        }
        guard record.token == self.record?.token else { return nil }
        guard let answer else { return nil }
        if forgetOnProof(answer.goodbye) {
            return nil
        }
        guard answer.failure.isEmpty, answer.status == 200 else { return nil }
        return answer.body
    }

    /// Many cards in full, plus the plan documents that moved — the delta
    /// read `CardCacheStore.sync` is the only caller of.
    ///
    /// `fetchLog`'s shape exactly, and for `fetchLog`'s reason: a read on the
    /// sealed doors, so it widens no action tuple and checks no away lease.
    /// **Never from `poll` and never under `backgroundRun`** — a 24 s
    /// background budget must not be spent filling a cache nobody is
    /// looking at.
    ///
    /// A 404 is an older Mac that has never heard of the `card_sync` kind:
    /// nil, and not an error. The cache simply stays exactly as it is.
    func fetchCardSync(ids: [String], plans: [String: String]) async -> CardSyncPage? {
        guard let record, !backgroundRun else { return nil }
        guard !ids.isEmpty || !plans.isEmpty else { return nil }
        var query = ""
        if !ids.isEmpty { query += "ids=\(ids.joined(separator: ","))" }
        if !plans.isEmpty {
            if !query.isEmpty { query += "&" }
            let stamps = plans.map { "\($0.key):\($0.value)" }.sorted()
            query += "plans=\(stamps.joined(separator: ","))"
        }
        let body: [String: Any] = ["query": query]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "card_sync", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(
                kind: "card_sync", body: body, host: record.host,
                port: record.port, timeout: 8)
        } else {
            return nil
        }
        guard record.token == self.record?.token else { return nil }
        guard let answer else { return nil }
        if forgetOnProof(answer.goodbye) {
            return nil
        }
        // A 404 is a Mac that has never heard of this kind, and it will keep
        // saying so. Remember it: nothing lands in the cache, so every later
        // pass would find the whole board stale and ask again, for ever.
        if answer.status == 404 { cardSyncUnsupported = true }
        guard answer.failure.isEmpty, answer.status == 200,
              let page = try? JSONDecoder().decode(CardSyncPage.self,
                                                   from: answer.body)
        else { return nil }
        return page
    }

    /// **The single ordered sender.** Every queued press and every press
    /// still in `sent` goes from here, in creation order, one scope's
    /// presses one behind the other (`ReceiptLedger.nextSendable`), each
    /// under its original token — which is what the Mac's own ledger and,
    /// for `board_create`, `create_token` make safe. Receipts in `accepted`
    /// are never re-sent: the Mac already answered, and what they wait on
    /// is the effect. Kicked by a press (`enqueue`) and by the same `onLive`
    /// the outbox sweep rides — that second trigger is the retry tick for a
    /// held-off receipt, at poll cadence, with no new timer.
    func flushReceipts() async {
        guard let record, !backgroundRun else { return }
        if senderRunning {
            senderKicked = true
            return
        }
        senderRunning = true
        defer { senderRunning = false }
        receipts.rebase(to: record.token)
        // Presses that have run out of tries stop being sent and say so,
        // rather than being replayed on every poll until somebody notices.
        for spent in receipts.exhausted(pairingToken: record.token) {
            receipts.gaveUp(spent.id)
        }
        repeat {
            senderKicked = false
            // A scope whose synchronous press (`post`'s own lock: a Save)
            // is out waits this sweep: no attempt spent, no backoff doubled.
            var holding = Set<String>()
            while let receipt = ReceiptLedger.nextSendable(
                in: receipts.receipts, pairingToken: record.token,
                now: Date().timeIntervalSince1970, holding: holding) {
                guard self.record?.token == record.token else { return }
                if writesInFlight[receipt.scope] != nil {
                    // Taken on the next `onLive`; never a spin on the lock.
                    holding.insert(receipt.scope)
                    continue
                }
                // Never replayed: a second rebuild (`neverReplayed`).
                if ReceiptLedger.neverReplays(receipt) {
                    receipts.gaveUp(receipt.id, why: ReceiptLedger.notReplayedLine); continue
                }
                // **Never resend what you can check.** The Mac's own ledger is
                // memory-only and TTL'd (`RECEIPT_SECONDS`), so past that window
                // — or across a daemon restart — a replay would *execute again*.
                // `OutboxStore.alreadyLanded`'s check, one rung on.
                if ReceiptLedger.evidenceBeforeSending(receipt.effect,
                                                       in: snapshot) {
                    receipts.remove(receipt.id)
                    continue
                }
                // What cannot be checked is bounded by the clock instead:
                // one rule, `ReceiptLedger.staleStop`.
                if let why = ReceiptLedger.staleStop(for: receipt,
                                                     now: Date().timeIntervalSince1970) {
                    receipts.gaveUp(receipt.id, why: why)
                    continue
                }
                if let why = ReceiptLedger.approvalStop(for: receipt,
                                                        in: receipts.receipts) {
                    receipts.gaveUp(receipt.id, why: why)
                    continue
                }
                // A queue group is read afresh and checked first.
                if receipt.action == PhoneActions.chiefQueueAnswer,
                   !(receipt.fields["group"] ?? "").isEmpty {
                    let ready = await readyQueueGroup(receipt, pairing: record.token)
                    guard self.record?.token == record.token else { return }
                    // No fresh picture: the next tick.
                    if ready == nil { holding.insert(receipt.scope) }
                    if ready != true { continue }
                }
                // Counts the attempt; `post` closes the record — `accept`,
                // `refuse(surfaced: false)` or `holdOff` — exactly as a
                // replay always has, so a queued press's refusal is `.stuck`
                // carrying the Mac's words, which the row reads as REFUSED.
                receipts.markSending(receipt.id)
                _ = await post(action: receipt.action, fields: receipt.fields,
                               scope: receipt.scope, token: receipt.id,
                               refreshAfter: false,
                               authorised: receipt.authorised)
                // `post` answered without touching the record — its own
                // per-scope lock was held by a synchronous press, or the
                // pairing went — so the transmit never happened: back to
                // `sent`, behind the backoff, for the next tick.
                let after = receipts.receipts.first(where: { $0.id == receipt.id })?.state
                if after == .sending {
                    receipts.holdOff(receipt.id)
                }
                // A dial press the Mac refused: the held value ends now,
                // and the Mac's words are the note, not the backstop's.
                if after == .stuck || after == .refused {
                    endSettlingPreference(receipt.scope)
                }
            }
        } while senderKicked
    }

    /// A queue group is sent on a picture read now, and only if it holds no
    /// question the person did not press for. True to send, false when this
    /// press is finished with, nil when no fresh picture could be read.
    private func readyQueueGroup(_ receipt: Receipt, pairing: String) async -> Bool? {
        let seen = clock.pictureAsOf
        await refreshAfterWrite()
        guard record?.token == pairing else { return false }
        // Discarded or closed while that read was out: not sent.
        guard let still = receipts.receipts.first(where: { $0.id == receipt.id }),
              still.state == .queued || still.state == .sent else { return false }
        if clock.pictureAsOf == seen { return nil }
        if ReceiptLedger.queueGroupGrew(still, in: snapshot) {
            receipts.gaveUp(receipt.id,
                            why: ReceiptLedger.groupGrewWords(attempts: still.attempts))
            return false
        }
        return true
    }

    /// A person's RETRY on the profile screen: a fresh token, the backoff
    /// reset, and one send now.
    func retryReceipt(_ id: String) async {
        if let moved = wordsForTheNewChief(id) {
            _ = await resendElsewhere(id, fields: moved.fields, to: moved.session)
            return
        }
        receipts.retry(id)
        await flushReceipts()
    }

    /// Words refused by a Chief Agent session that has since ended go to the
    /// one he runs in now, as his chat's own Try again does. Nil for any other
    /// press, and while he is not running.
    private func wordsForTheNewChief(
        _ id: String) -> (fields: [String: String], session: String)? {
        guard let receipt = receipts.receipts.first(where: { $0.id == id }),
              receipt.action == PhoneActions.terminalInput, receipt.holdsUnsentWords,
              let old = receipt.fields["session_id"],
              CommView.pageHomes[old] == ChatDrafts.chiefKey,
              let session = snapshot.mission.tabs
                  .first(where: { $0.chief && $0.alive })?.sessionId,
              !session.isEmpty, session != old else { return nil }
        var fields = ["session_id": session, "text": receipt.fields["text"] ?? ""]
        if let paths = receipt.fields["attachments"] { fields["attachments"] = paths }
        return (fields, session)
    }

    func fetchCatchUp(query: String) async -> CatchUpPage? {
        await catchUpRequests.run { [weak self] in
            await self?.fetchCatchUpPage(query: query)
        }
    }

    private func fetchCatchUpPage(query: String) async -> CatchUpPage? {
        guard let record, !backgroundRun else { return nil }
        let generation = historyGeneration
        var answer: RelayChannel.Answer?
        let body: [String: Any] = ["query": query]
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "catch_up", body: body, timeout: Self.relayLegCap)
        } else {
            if let home = homeChannel {
                for (index, host) in hostCandidates(record).enumerated() {
                    guard !Task.isCancelled, historyGeneration == generation else { return nil }
                    answer = await home.request(kind: "catch_up", body: body, host: host, port: record.port,
                                                timeout: index == 0 ? 8 : Self.directProbe)
                    // A stranger's answer does not end the walk.
                    if let answer, !answer.unverified { break }
                }
            }
            if answer?.unverified != false, !Task.isCancelled, historyGeneration == generation, let channel {
                answer = await channel.request(kind: "catch_up", body: body, timeout: Self.relayLegCap)
            }
        }
        guard !Task.isCancelled, historyGeneration == generation, record.token == self.record?.token,
              let answer else { return nil }
        if forgetOnProof(answer.goodbye) || answer.unverified { return nil }
        if answer.status == 404 {
            var page = CatchUpPage()
            page.reason = "This Mac needs an update before decision history can be opened."
            return page
        }
        guard answer.failure.isEmpty, answer.status == 200 else { return nil }
        let page = try? JSONDecoder().decode(CatchUpPage.self, from: answer.body)
        // A receipt's page names the buzz in the Mac's own words: fill the
        // log entry's kind, title and ids where the payload left them empty.
        let receiptPrefix = "receipt_id="
        if let page, query.hasPrefix(receiptPrefix) {
            notificationLog.enrich(receiptId: String(query.dropFirst(receiptPrefix.count)), page: page)
        }
        return page
    }

    /// Drain what the push delegate and the tray reads banked before the
    /// gate into the protected log, under the pairing handed in. Called from
    /// the unlock block after `PhoneRouter.pair(token:)` with that same
    /// token — the Keychain record's, not `self.record`'s, which a cold
    /// launch has not set yet at that point; with no pairing the banked
    /// entries stay banked.
    func absorbBankedNotifications(token: String) {
        guard !token.isEmpty else { return }
        notificationLog.absorb(PushRegistrar.shared.takeBanked(), token: token)
    }

    /// The same drain from a bank made while the gate is already open — a
    /// buzz that arrived on screen (`willPresent`) or one the Mac's quiet
    /// word cleared. Refused until `start(record:)` has run (the record is
    /// set there and nowhere else, behind the unlock) **and** the log has
    /// been read, so the file is never written before the process's first
    /// unlock and a bank never lands over the entries the file already
    /// holds. (After a re-lock — `.inactive`, or a `.background` inside
    /// `BackgroundGrace` — the record and the poller survive, so a bank
    /// made with the Face ID sheet up does write: the footing
    /// `heldPicture.remember` already stands on.)
    func absorbBankedNotificationsIfOpen() {
        guard let record, notificationLog.loaded else { return }
        absorbBankedNotifications(token: record.token)
    }

    private func mergeLog(_ fresh: [LogEntry]) {
        var byId: [String: LogEntry] = [:]
        for entry in log where !entry.id.isEmpty { byId[entry.id] = entry }
        for entry in fresh where !entry.id.isEmpty { byId[entry.id] = entry }
        let floor = Date().timeIntervalSince1970 - Self.logRetention
        let merged = Array(byId.values
            .filter { $0.ts >= floor }
            .sorted { $0.ts > $1.ts }
            .prefix(Self.logCap))
        // Only a change: `log` is published and a quiet fetch finds nothing new.
        if merged != log { log = merged }
    }

    /// The explicit un-pair press, from the profile screen. The sealed
    /// goodbye's path below is the *involuntary* one and does the same work; this is the
    /// deliberate one, and both have to drop the two pairing-scoped stores
    /// or a re-pair against another Mac reads its cards and replays its
    /// presses. Public because `ContentView.forget()` is outside this class.
    func forgetPairedState() {
        liveNeedsYouCount = nil
        forgetPairing()
    }

    /// The only way a pairing ends without the person's press: the Mac's
    /// sealed goodbye, for the pairing held now. A late answer from an
    /// earlier pairing names another channel and ends nothing.
    @discardableResult
    func forgetOnProof(_ proof: PairingGoodbye.Proof?) -> Bool {
        guard let proof, proof.channelId == homeChannel?.channelId else { return false }
        forgetPairing()
        return true
    }

    /// Un-pair: the fleet *and* the bars. A forget that blanks only the
    /// snapshot leaves Mac A's percentages on the Usage tab.
    private func forgetPairing() {
        catchUpRequests.cancel()
        historyGeneration += 1
        PhoneRouter.shared.forget()
        PhonePlaceStore.shared.forget()
        status = .unpaired
        lastError = "no longer paired"
        doorRefusalMet = false
        doorRefuses = false
        snapshot = Snapshot()
        // The digest outlives nothing: a stale one is never dangerous (it
        // simply fails to match), but one outliving its Mac is confusing.
        heldStateDigest = ""
        heldSectionDigests = [:]
        heldWire = Snapshot()
        lastFullState = nil
        heldOrder = PictureOrder.Held()
        log = []
        lastLogFetch = .distantPast
        answerDrafts.prune(keeping: [])
        // Pictures belong to the Mac they came from.
        imageMemo = ImageMemo()
        // Both new stores are pairing-scoped and go with it: a cache filled
        // from another Mac must never be read as this one's, and a press
        // made against it must never be replayed here.
        cardCache.forget()
        conversationCache.forget()
        workReadings = [:]
        readMemo.forget()
        receipts.forget()
        heldPicture.forget()
        heldLeftOut = []
        heldLeftOutToken = ""
        leftOutPlaces = [:]
        doneArchivePages = 0
        doneArchiveShort = false
        // The finished cards too, stamped or half read.
        heldDoneArchive = []
        doneArchiveClearStamp = ""
        doneArchiveViewStamp = ""
        doneArchiveState = .loading
        magpieStore.forget()
        magpieToken = ""
        magpieLive = false
        magpieAnsweredAt = 0
        notificationLog.forget()
        // The buzzes banked in memory and not yet filed go with the log:
        // left there, the next unlock would file the old Mac's under the
        // new pairing's token.
        PushRegistrar.shared.forgetBanked()
        chatDrafts.drop()
        wordsMoved = []
        // A merge's result is about this Mac's cards.
        UserDefaults.standard.removeObject(forKey: MergeRunRule.key)
        UserDefaults.standard.removeObject(forKey: MergeRunRule.notesKey)
        // A press held for this pairing is never sent to the next.
        LookPresses.shared.undo()
        AgentPresses.shared.forget()
        VerdictHold.answers.drop(prefix: SettingsRules.alertScope(""))
        linkTiming.forget()
        PhoneAnalytics.shared.forget()
        clock.pictureAsOf = nil
        // No pairing, no Lock Screen card (the deliberate path unregistered).
        LiveActivityController.shared.endAll(unregistering: false)
        // No pairing, no window, no reminder about one.
        leaseExpiresAt = 0
        forgetUsage()
        clearWidgets()
    }

    /// The old Mac's names leave the tiles too. A second un-pair with no note
    /// on disk does nothing, so repeated refusals cause no reload storm.
    private func clearWidgets() {
        if !pairedToken.isEmpty { Self.widgetForgotten.insert(pairedToken) }
        // The stored reload facts describe the old note, whatever the delete
        // below manages.
        let defaults = UserDefaults.standard
        defaults.removeObject(forKey: WidgetReloadBudget.lastReloadAtKey)
        defaults.removeObject(forKey: WidgetReloadBudget.lastReloadNoteKey)
        guard FleetSummary.clear() else { return }
        lastReloadFigures = nil
        lastWidgetReload = .distantPast
        // In the background it is counted whatever the ledger says: the old
        // names must go.
        if backgroundRun || departedAt != nil {
            let stamps = defaults.array(forKey: WidgetReloadBudget.stampsKey) as? [Double] ?? []
            defaults.set(WidgetReloadBudget.spend(stamps: stamps, now: Date()),
                         forKey: WidgetReloadBudget.stampsKey)
        }
        reloadWidgets()
    }

    // MARK: The phone's own usage notes (`PhoneAnalytics`)

    private var usageNotesAllowed: Bool { !backgroundRun && departedAt == nil }

    /// A read that never came back (status 0) on a chat or terminal. Trips
    /// that came back are counted by `noteTripForUsage`.
    private func noteUnanswered(_ kind: String, status: Int, away: Bool) {
        guard status == 0, usageNotesAllowed else { return }
        PhoneAnalytics.shared.requestFailed(
            kind: kind, door: away ? LinkTimingRoute.away : LinkTimingRoute.home,
            status: status)
    }

    /// `.live` ⇄ `.unreachable` is the one pair the Mac's absence and return
    /// are noted by. A background run or a departed phone records nothing,
    /// or a closed app would fake connection losses.
    private func noteStatusForUsage(from old: Status) {
        guard usageNotesAllowed, old != status else { return }
        let door = via == .relay ? LinkTimingRoute.away : LinkTimingRoute.home
        if old == .live, status == .unreachable {
            PhoneAnalytics.shared.connectionLost(door: door)
        } else if old == .unreachable, status == .live {
            PhoneAnalytics.shared.connectionRestored(door: door, attempts: link.failures)
        }
    }

    /// A failed trip: a request the Mac turned down or that came back empty
    /// (404 and the usage request itself excepted; `state` rides the lost /
    /// restored pair).
    private func noteTripForUsage(_ sample: LinkTimingSample) {
        guard usageNotesAllowed else { return }
        let door = sample.route == LinkTimingRoute.away ? LinkTimingRoute.away : LinkTimingRoute.home
        PhoneAnalytics.shared.requestFailed(kind: sample.kind, door: door,
                                            status: sample.status, refusal: sample.refusal)
    }

    /// After a live check-in: tell `PhoneAnalytics` what the Mac wants, and
    /// hand over a bundle when one is due, on the channel the poll last used.
    /// Its own `Task`, one in flight, never awaited by the poll — the poll's
    /// cadence is not this clock's.
    private func flushUsageNotesIfDue() {
        guard usageNotesAllowed, let record else { return }
        let notes = PhoneAnalytics.shared
        notes.noteCollecting(snapshot.devices.phoneAnalytics)
        guard let batch = notes.nextBatch() else { return }
        let away = knowsItIsAway
        let awayChannel = channel
        let home = homeChannel
        Task { [weak self] in
            let answer: RelayChannel.Answer?
            if away, let awayChannel {
                answer = await awayChannel.request(kind: "analytics", body: batch.body,
                                                   timeout: Self.relayLegCap)
            } else if let home {
                answer = await home.request(kind: "analytics", body: batch.body,
                                            host: record.host, port: record.port,
                                            timeout: 10)
            } else { answer = nil }
            guard let self, self.record?.token == record.token else {
                notes.abandon()
                return
            }
            let status = (answer?.failure.isEmpty ?? false) ? (answer?.status ?? 0) : 0
            notes.settle(batch, status: status, body: answer?.body)
        }
    }

    /// Drop bars that belong to another pairing. Same-token `start` after
    /// a background `stop` keeps them, so the tab does not flash empty.
    private func forgetUsage() {
        usage = []
        attribution = UsageAttribution()
        usageToken = ""
    }

    /// One check-in with nobody watching — `BackgroundRefresh`'s whole use
    /// of this class. No timer, no outbox, and the whole thing inside
    /// `budget` seconds: the direction is whichever way the last poll went
    /// (`lastKnownAwayKey`), so an away phone asks the relay first and a
    /// home phone probes two addresses and only then the relay. Every leg
    /// that lands runs `publishWidgetSummary` on the way through, which is
    /// the point. True when a snapshot landed by any route.
    func backgroundRefresh(record: PairingRecord, budget: TimeInterval) async -> Bool {
        stop()
        backgroundRun = true
        defer { backgroundRun = false }
        self.record = record
        homeChannel = buildHomeChannel(record)
        homeChannel?.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteHomeCounters(token: token, send: send, recv: recv)
        }
        channel = buildChannel(record)
        channel?.onCounters = { [weak self, token = record.token] send, recv in
            self?.noteCounters(token: token, send: send, recv: recv)
        }
        defer { stop() }
        let away = UserDefaults.standard.bool(forKey: Self.lastKnownAwayKey)
        // One deadline for the whole run, and every leg reads the clock
        // itself. The Mac's connector backs off to a 30-second gap once a
        // channel has been quiet for ten minutes — and a background floor of
        // fifteen minutes means this run always meets the quiet one — so the
        // state leg is handed everything the budget has bar one home probe.
        // It may still time out; that is a tile keeping last time's numbers,
        // which is the design, and the abandoned request now stops rather
        // than outliving the run.
        let deadline = Date().addingTimeInterval(budget)
        // A budget run out is the one end that cancels the GET still out
        // (run before `stop()`: defers run last first).
        defer { if Date() >= deadline { channel?.expire() } }
        if away, let channel {
            if await pollViaRelay(
                channel, record: record,
                deadline: deadline.addingTimeInterval(-Self.directProbe)) {
                return true
            }
            return await pollDirect(record, candidates: [record.host],
                                    patientFirst: false) && status == .live
        }
        let probes = Array(hostCandidates(record).prefix(2))
        if await pollDirect(record, candidates: probes, patientFirst: false) {
            return status == .live
        }
        guard let channel else { return false }
        return await pollViaRelay(channel, record: record, deadline: deadline)
    }

    /// Who the tile draws, in the order the daemon published them.
    ///
    /// **Waiting alone, never waiting-then-working**: with one blocked agent
    /// among five busy ones a merged list would show the person who needs you
    /// for one hour in six, which is the opposite of what the tile is for. So
    /// the buckets are a ladder, not a concatenation — and where neither has
    /// anybody, the whole cast stands by, which is the one place a face with
    /// no session behind it is the honest thing to draw.
    ///
    /// No sort here: the daemon's order is the order, the same doctrine the
    /// bars follow. Identity is `Cast.character(for:)` — the app's one table
    /// — because the widget target compiles no cast list and must not grow a
    /// fourth copy of the roster.
    /// The top Needs-you item for the tile's hero and buttons: the Live
    /// Activity's own subject rule, so the card and the tile always name and
    /// offer the same thing. The name, the portrait slug, the kind and the
    /// ask's class — never the ask's words; nil when nobody waits.
    private func widgetTop() -> FleetSummary.Top? {
        guard let subject = NeedsYouActivityRule.subject(from: snapshot) else { return nil }
        return FleetSummary.Top(kind: subject.kind, sessionId: subject.sessionId,
                                requestId: subject.requestId,
                                name: String(subject.nickname.prefix(FleetSummary.maxNameChars)),
                                slug: subject.slug, toolClass: subject.toolClass,
                                since: subject.since)
    }

    private func widgetFaces() -> [FleetSummary.Face] {
        func faces(_ agents: [Agent], doing: String,
                   bucket: String) -> [FleetSummary.Face] {
            let rule = Cast.state(forBucket: bucket).rawValue
            return agents.map { agent in
                FleetSummary.Face(
                    slug: Cast.character(for: agent),
                    name: String(agent.nickname.prefix(FleetSummary.maxNameChars)),
                    doing: doing,
                    rule: rule,
                    sessionId: agent.sessionId)
            }
        }
        if !snapshot.agents.waiting.isEmpty {
            return Array(faces(snapshot.agents.waiting, doing: "needs you",
                               bucket: "waiting")
                .prefix(FleetSummary.maxFaces))
        }
        if !snapshot.agents.running.isEmpty {
            return Array(faces(snapshot.agents.running, doing: "working",
                               bucket: "running")
                .prefix(FleetSummary.maxFaces))
        }
        // Nothing running: the cast stands by. `Cast.artOnly` is included
        // **here and only here** — `overwatch` is art-only precisely because no
        // session wears it, so it can never arrive through the two branches
        // above, and the planner's face is the right one for a quiet machine.
        let idle = Cast.names.map { $0.lowercased() } + Cast.artOnly
        return Array(idle.map { slug in
            FleetSummary.Face(slug: slug,
                              name: String(slug.prefix(1).uppercased()
                                           + slug.dropFirst()),
                              doing: "standing by",
                              rule: Cast.State.sleep.rawValue)
        }.prefix(FleetSummary.maxFaces))
    }

    /// The tile's live-fleet list: the waiting agents, then the working
    /// ones, in the daemon's order within each bucket — the dashboard's
    /// live-fleet rows, cut to `FleetSummary.maxFleet`. Each line is the
    /// project and what the agent is on (its card, else its title, else
    /// its tool), the dashboard's own `doing` ladder. Never the idle cast.
    /// With nobody needing you the running ones come first and no row is
    /// marked as waiting, so no row argues with "Nobody needs you".
    private func widgetFleet() -> [FleetSummary.Face] {
        func line(_ agent: Agent) -> String {
            let doing: String
            if !agent.cardTitle.isEmpty { doing = agent.cardTitle }
            else if !agent.name.isEmpty && !agent.unnamed { doing = agent.name }
            else { doing = agent.currentTool }
            if agent.project.isEmpty { return doing }
            return doing.isEmpty ? agent.project : agent.project + " \u{00B7} " + doing
        }
        let asks = snapshot.glanceNeedsYou > 0
        func rows(_ agents: [Agent], bucket: String) -> [FleetSummary.Face] {
            let rule = Cast.state(forBucket: bucket).rawValue
            return agents.map { agent in
                FleetSummary.Face(
                    slug: Cast.character(for: agent),
                    // An unnamed agent shows no made-up name.
                    name: String(agent.nickname.prefix(FleetSummary.maxNameChars)),
                    doing: line(agent),
                    rule: rule,
                    sessionId: agent.sessionId,
                    project: agent.project)
            }
        }
        let waiting = rows(snapshot.agents.waiting, bucket: asks ? "waiting" : "idle")
        let running = rows(snapshot.agents.running, bucket: "running")
        return Array((asks ? waiting + running : running + waiting)
            .prefix(FleetSummary.maxFleet))
    }

    /// The tile's pipeline strip: the dashboard's `DashboardRules.stages`
    /// over the whole board (the tile has no project choice), each stage's
    /// name shortened to fit a fifth of a tile.
    private func widgetStages() -> [FleetSummary.Stage] {
        let board = snapshot.board
        let counts = board.counts.isEmpty
            ? DashboardRules.columnCounts(board.cards.map(\.column)) : board.counts
        let deploy = board.deploy.projects.reduce(0) { $0 + $1.cards.count }
        let short = ["in_progress": "Run", "backlog": "Backlog"]
        let queued = board.cards.filter { $0.isQueued && $0.column == "backlog" }.count
        return DashboardRules.stages(counts: counts, working: snapshot.counts.working,
                                     deploy: deploy, queued: queued)
            .map { FleetSummary.Stage(column: $0.column, name: short[$0.column] ?? $0.name,
                                      count: $0.count, warn: $0.warn) }
    }

    /// One bar per provider, the headline first: the limit of the Claude
    /// account most agents run on (`WidgetUsageRule`), then each other
    /// provider's first listed window. A chosen window, never the highest
    /// number; a stale one stays stale and the tile says it was not read.
    private func widgetBars() -> [FleetSummary.Bar] {
        let accounts = snapshot.accounts.accounts.map {
            WidgetUsageRule.Account(id: $0.id, label: $0.label, sessions: $0.sessions,
                                    next: $0.next, main: $0.main)
        }
        return WidgetUsageRule.picks(bars: usage, accounts: accounts).map { pick in
            FleetSummary.Bar(
                provider: pick.provider,
                // The Usage tab's own shortener, not a second rule.
                label: pick.bar.map {
                    UsageChipText.label(kind: $0.kind, shortLabel: $0.shortLabel,
                                        title: $0.title)
                } ?? "",
                percent: pick.percent,
                stale: pick.stale,
                account: pick.name,
                window: pick.window)
        }
    }

    /// The home-screen tile's note, composed from the picture held. Counts are
    /// the daemon's own — `glanceNeedsYou` / `counts.workingWithHelpers` straight
    /// off the snapshot, to-do as Prep + Backlog each read on its own (the menu bar's
    /// recipe; one junk value must not zero the other), to review and what
    /// comes next off the road.
    func widgetNote() -> FleetSummary {
        let counts = snapshot.board.counts
        let road = WorkRoad.joined(snapshot.workRoad, selected: [])
        var next: [FleetSummary.Next] = []
        if let road {
            let cards = road.merge.cards.map { ($0, false) } + road.queue.cards.map { ($0, true) }
            for (row, queued) in cards where next.count < 3 {
                if row.id.isEmpty || next.contains(where: { $0.id == row.id }) { continue }
                next.append(FleetSummary.Next(id: row.id, title: row.title, queued: queued))
            }
        }
        return FleetSummary(
            needsYou: snapshot.glanceNeedsYou,
            working: snapshot.counts.workingWithHelpers,
            todo: (counts["prep"] ?? 0) + (counts["backlog"] ?? 0),
            generatedAt: Date().timeIntervalSince1970,
            dimAfter: BackgroundRefresh.dimAfterSeconds,
            bars: widgetBars(),
            faces: widgetFaces(),
            top: widgetTop(),
            fleet: widgetFleet(),
            stages: widgetStages(),
            chiefWaiting: snapshot.board.liveActivityQueue
                ? ChiefQueuePane.awakeCount(snapshot.mission.chiefAsks) : nil,
            toReview: road?.merge.count,
            nextUp: next)
    }

    /// The home-screen tile's note: written after every check-in (LAN and
    /// relay alike), read by the widget's provider, which does no network.
    /// Nothing is written once the pairing is gone, so a late answer cannot
    /// put the old Mac's names back.
    func publishWidgetSummary() {
        guard let record, !Self.widgetForgotten.contains(record.token) else { return }
        let summary = widgetNote()
        let writeError = summary.store()
        let report = writeError.isEmpty
            ? "ok \(Int(summary.generatedAt))" : writeError
        if clock.widgetWriteReport != report { clock.widgetWriteReport = report }
        loadReloadSlots()
        let changed = lastReloadFigures.map {
            $0.figures != summary.figures || $0.actionTop != summary.actionTop
        } ?? true
        let since = Date().timeIntervalSince(lastWidgetReload)
        let due = changed ? Self.reloadMinSeconds
                          : Self.reloadFreshnessSeconds
        guard since >= due else { return }
        // With nobody in front of the app the reload counts against
        // WidgetKit's daily budget (`WidgetReloadBudget`): it is asked for
        // only when it would change the tile, and only while the ledger
        // has room. The foreground's reloads are exempt and unchanged.
        let counted = backgroundRun || departedAt != nil
        if counted {
            guard WidgetReloadBudget.worthIt(
                changed: changed,
                noteAge: lastReloadFigures.map {
                    Date().timeIntervalSince1970 - $0.generatedAt
                },
                dimAfter: summary.dimAfter) else { return }
            guard spendCountedReload() else { return }
        }
        recordReload(of: summary)
        reloadWidgets()
    }

    /// Both tiles and the control, reloaded together.
    private func reloadWidgets() {
        WidgetCenter.shared.reloadTimelines(ofKind: "BobFleetTile")
        // The Chief's tile rides every such reload: it dates its count from the
        // same note.
        WidgetCenter.shared.reloadTimelines(ofKind: "BobChiefTalkWidget")
        // The Control Center "Needs you" button shows the same count.
        if #available(iOS 18.0, *) {
            ControlCenter.shared.reloadControls(ofKind: FleetLinks.needsYouControlKind)
        }
    }

    /// The last reload's note and time, read once per process from
    /// `UserDefaults`, where every reload of any kind records them.
    private func loadReloadSlots() {
        guard !reloadSlotsLoaded else { return }
        reloadSlotsLoaded = true
        let defaults = UserDefaults.standard
        let at = defaults.double(forKey: WidgetReloadBudget.lastReloadAtKey)
        guard at > 0 else { return }
        lastWidgetReload = max(lastWidgetReload,
                               Date(timeIntervalSince1970: at))
        if lastReloadFigures == nil,
           let data = defaults.data(forKey: WidgetReloadBudget.lastReloadNoteKey),
           let note = try? JSONDecoder().decode(FleetSummary.self, from: data) {
            lastReloadFigures = note
        }
    }

    private func recordReload(of summary: FleetSummary) {
        lastReloadFigures = summary
        lastWidgetReload = Date()
        let defaults = UserDefaults.standard
        defaults.set(lastWidgetReload.timeIntervalSince1970,
                     forKey: WidgetReloadBudget.lastReloadAtKey)
        if let data = try? JSONEncoder().encode(summary) {
            defaults.set(data, forKey: WidgetReloadBudget.lastReloadNoteKey)
        }
    }

    /// One counted reload off the ledger, or false when the window is
    /// spent.
    private func spendCountedReload() -> Bool {
        let defaults = UserDefaults.standard
        let stamps = defaults.array(forKey: WidgetReloadBudget.stampsKey)
            as? [Double] ?? []
        let now = Date()
        guard WidgetReloadBudget.allows(stamps: stamps, now: now) else {
            return false
        }
        defaults.set(WidgetReloadBudget.spend(stamps: stamps, now: now),
                     forKey: WidgetReloadBudget.stampsKey)
        return true
    }

    /// The app is leaving (`.background`). One unthrottled reload after the
    /// final summary publish, so the widget's timeline — and its
    /// +10-minute dim entry — restarts from the last note written rather
    /// than from whenever the throttle last let a reload through.
    func flushWidgetReload() {
        // Never heard from a Mac this session: nothing new on disk, and a
        // reload would only re-draw whatever an earlier session left.
        guard snapshot.generatedAt != 0 else { return }
        // A departure's reload counts against WidgetKit's budget, so it is
        // asked for only when the tile is behind — the throttle held back
        // a changed note, or the note the tile holds is about to dim —
        // and only while the ledger has room; the tile's dim clock counts
        // from its note's own `generatedAt`, so an up-to-date tile needs
        // nothing here.
        loadReloadSlots()
        guard let note = FleetSummary.load() else { return }
        let changed = lastReloadFigures.map { $0.figures != note.figures }
            ?? true
        guard WidgetReloadBudget.worthIt(
            changed: changed,
            noteAge: lastReloadFigures.map {
                Date().timeIntervalSince1970 - $0.generatedAt
            },
            dimAfter: note.dimAfter) else { return }
        guard spendCountedReload() else { return }
        recordReload(of: note)
        WidgetCenter.shared.reloadTimelines(ofKind: "BobFleetTile")
        WidgetCenter.shared.reloadTimelines(ofKind: "BobChiefTalkWidget")
    }
}

extension PhoneClient {
    /// What Dark Army observed one card's last run do — the whole record, or one
    /// file's changes.
    ///
    /// `outcomeReport`'s body: relay leg when the phone already knows it is
    /// away, else the home channel, guarded on `record.token` and never run
    /// from a background check-in. A **read** on the sealed route, so no
    /// lease is spent and nothing is written.
    ///
    /// A 404 means **this Mac's Dark Army is too old to keep work records** and is
    /// returned as that state (`.unsupported`) rather than as "no record" —
    /// an empty record would tell somebody the run changed nothing.
    enum WorkRecordAnswer {
        case ok(WorkRecordReport)
        case unsupported
        case unreachable
    }

    func workRecord(cardId: String, file: Int? = nil) async -> WorkRecordAnswer {
        guard let record, !backgroundRun else { return .unreachable }
        let value = cardId.addingPercentEncoding(
            withAllowedCharacters: .alphanumerics) ?? ""
        var query = "card=\(value)"
        if let file { query += "&file=\(file)" }
        let body: [String: Any] = ["query": query]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "work_record", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "work_record", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return .unreachable }
        guard self.record?.token == record.token, let answer,
              answer.failure.isEmpty else { return .unreachable }
        if answer.status == 404 { return .unsupported }
        guard answer.status == 200,
              let report = try? JSONDecoder().decode(WorkRecordReport.self,
                                                     from: answer.body)
        else { return .unreachable }
        return .ok(report)
    }

    /// One file's changes, by its index in the record's own list. The phone
    /// never supplies a path.
    func workRecordDiff(cardId: String, file: Int) async -> WorkRecordDiff? {
        guard let record, !backgroundRun else { return nil }
        let value = cardId.addingPercentEncoding(
            withAllowedCharacters: .alphanumerics) ?? ""
        let body: [String: Any] = ["query": "card=\(value)&file=\(file)"]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "work_record", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "work_record", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard self.record?.token == record.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(WorkRecordDiff.self, from: answer.body)
    }

    /// Read-only report on the existing sealed home/away route. No new action.
    func outcomeReport(cardId: String? = nil, root: String? = nil, offset: Int = 0) async -> OutcomeReport? {
        guard let record, !backgroundRun else { return nil }
        let value = (cardId ?? root ?? "").addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
        let body: [String: Any] = ["query": "\(cardId == nil ? "root" : "card")=\(value)&offset=\(offset)"]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "outcomes", body: body, timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "outcomes", body: body, host: record.host,
                                        port: record.port, timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(OutcomeReport.self, from: answer.body)
    }

    /// One enrolled project's notes. `log`'s rule: a **read** on the existing
    /// sealed home/away route. `root` in the JSON body, never a query string.
    func knowledgeReport(root: String) async -> KnowledgeReport? {
        guard let record, !backgroundRun else { return nil }
        let body: [String: Any] = ["root": root]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "knowledge", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "knowledge", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(KnowledgeReport.self, from: answer.body)
        else { return nil }
        readMemo.hold(decoded, for: ReadMemo.key("knowledge", ["root": root]))
        return decoded
    }

    /// The Mac's Checks section — every enrolled project's manual checks,
    /// open first then newest first — on `knowledgeReport(root:)`'s shape:
    /// a sealed **read** on both doors, relay first when away, never on the
    /// poll or `backgroundRefresh`. Asked when the screen appears and after
    /// a press. `q` and `status` ride the JSON body.
    func manualChecks(root: String = "", query: String = "",
                      status: String = "") async -> ManualChecksReport? {
        guard let record, !backgroundRun else { return nil }
        var body: [String: Any] = [:]
        if !root.isEmpty { body["root"] = root }
        if !query.isEmpty { body["q"] = query }
        if !status.isEmpty { body["status"] = status }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "manual_checks", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "manual_checks", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(ManualChecksReport.self, from: answer.body)
    }

    /// One check file's text, fetched when it is opened. The path rides the
    /// sealed JSON body, never a query string, and the Mac re-checks it.
    func manualCheckText(path: String) async -> ManualCheckDocument? {
        guard let record, !backgroundRun, !path.isEmpty else { return nil }
        let body: [String: Any] = ["path": path]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "manual_checks", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "manual_checks", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(ManualCheckDocument.self, from: answer.body)
    }

    /// The Mac's scout-report list, newest first, no bodies — on
    /// `knowledgeReport(root:)`'s shape and `log`'s rule: a **read** on
    /// both doors, relay first when away, never on the poll or
    /// `backgroundRefresh`. Asked when the Scouting screen appears — and,
    /// with a `query`, after a pause in its search line, for the reports
    /// whose text holds it (`q` in the sealed body, `manualChecks`' shape;
    /// only against a Mac publishing `scout_reports_body_search_supported`).
    func scoutReportsIndex(query: String = "") async -> ScoutReportIndex? {
        guard let record, !backgroundRun else { return nil }
        var body: [String: Any] = [:]
        if !query.isEmpty { body["q"] = query }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "scout_reports", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "scout_reports", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(ScoutReportIndex.self, from: answer.body)
        else { return nil }
        readMemo.hold(decoded, for: ReadMemo.key("scout_reports", ["q": query]))
        return decoded
    }

    /// Every goal the Mac's Autopilot ran or runs, newest first, or with a
    /// `goal` that one goal's page — words composed on the Mac
    /// (`autopilot_view.py`). `scoutReportsIndex`' route and rule: a
    /// **read** on the sealed home/away door (relay first when away), asked
    /// when the Autopilot screen appears and while it shows, never on the
    /// poll or `backgroundRefresh`. The goal id rides the sealed JSON body.
    private func autopilotAnswer(goal: String) async -> Data? {
        guard let record, !backgroundRun else { return nil }
        var body: [String: Any] = [:]
        if !goal.isEmpty { body["goal"] = goal }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "autopilot", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "autopilot", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return answer.body
    }

    /// The Scouting page's ideas and pending pages — words composed on the
    /// Mac (`scouting.py`). `autopilotAnswer`'s route and rule: a **read** on
    /// the sealed home/away door (relay first when away), asked when the
    /// Ideas tab appears and after the screen's own writes, never on the
    /// poll or `backgroundRefresh`.
    func scoutingList() async -> ScoutingList? {
        guard let record, !backgroundRun else { return nil }
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "scouting", body: [:],
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "scouting", body: [:],
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(ScoutingList.self, from: answer.body)
    }

    func autopilotList() async -> AutopilotList? {
        guard let data = await autopilotAnswer(goal: "") else { return nil }
        return try? JSONDecoder().decode(AutopilotList.self, from: data)
    }

    func autopilotPage(goal: String) async -> AutopilotPage? {
        guard !goal.isEmpty, let data = await autopilotAnswer(goal: goal) else { return nil }
        return try? JSONDecoder().decode(AutopilotPage.self, from: data)
    }

    /// One scout report's text, fetched when it is opened and at no other
    /// time. The path rides the sealed JSON body — a path on the relay's
    /// logs is the thing this avoids — and the Mac re-checks it against the
    /// set it lists.
    func scoutReportBody(path: String) async -> ScoutReportBody? {
        guard let record, !backgroundRun, !path.isEmpty else { return nil }
        let body: [String: Any] = ["path": path]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "scout_report", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "scout_report", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(ScoutReportBody.self, from: answer.body)
    }

    /// Every watched project's plans, newest first, no bodies —
    /// `scoutReportsIndex`' shape and rule: a **read** on the sealed
    /// home/away route (relay first when away), asked only when the Plans
    /// screen appears, never on the poll, the background refresh or the
    /// widget.
    func heldKnowledgeReport(root: String) -> KnowledgeReport? {
        readMemo.held(ReadMemo.key("knowledge", ["root": root]))
    }
    func heldScoutReportsIndex(query: String = "") -> ScoutReportIndex? {
        readMemo.held(ReadMemo.key("scout_reports", ["q": query]))
    }
    func heldPlansIndex(root: String = "") -> PlanIndex? {
        readMemo.held(Self.plansKey(root))
    }
    /// One project's list is held apart from the all-projects one.
    private static func plansKey(_ root: String) -> String {
        root.isEmpty ? ReadMemo.key("plans") : ReadMemo.key("plans", ["root": root])
    }
    func heldHistoryWeek() -> HistoryWeekReport? {
        readMemo.held(ReadMemo.key("history_week"))
    }
    func heldCosts(range: String) -> CostReport? {
        readMemo.held(ReadMemo.key("costs", ["range": range]))
    }
    func heldHistoryInsights(range: String) -> Insights.Report? {
        readMemo.held(ReadMemo.key("history_insights", ["range": range]))
    }

    func plansIndex(root: String = "") async -> PlanIndex? {
        guard let record, !backgroundRun else { return nil }
        // One enrolled project's list is bounded apart, so its old plans are
        // not cut by every other project's newer ones.
        let body: [String: Any] = root.isEmpty ? [:] : ["root": root]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "plans", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "plans", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(PlanIndex.self, from: answer.body)
        else { return nil }
        readMemo.hold(decoded, for: Self.plansKey(root))
        return decoded
    }

    /// The Mac's last seven days for the History screen — `plansIndex`'
    /// shape and rule: a **read** on the sealed home/away route (relay first
    /// when away), asked only when the History screen appears or is pulled,
    /// never on the poll, the background refresh or the widget. No body: the
    /// week is fixed on the Mac.
    func historyWeek() async -> HistoryWeekReport? {
        guard let record, !backgroundRun else { return nil }
        let body: [String: Any] = [:]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "history_week", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "history_week", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(HistoryWeekReport.self, from: answer.body)
        else { return nil }
        readMemo.hold(decoded, for: ReadMemo.key("history_week"))
        return decoded
    }

    /// Where the money went — `historyWeek`'s shape and rule: a **read** on
    /// the sealed home/away route, asked only when the Costs page appears,
    /// changes range or is pulled, never on the poll, the background refresh
    /// or a widget.
    func costs(range: String) async -> CostReport? {
        guard let record, !backgroundRun else { return nil }
        let body: [String: Any] = ["range": range]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "costs", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "costs", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 15)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(CostReport.self, from: answer.body)
        else { return nil }
        if decoded.available {
            readMemo.hold(decoded, for: ReadMemo.key("costs", ["range": range]))
        }
        return decoded
    }

    /// History's insights for a range — `historyWeek`'s shape and rule: a
    /// **read** on the sealed home/away route (relay first when away), asked
    /// only when the History screen appears or is pulled or its range is
    /// changed, never on the poll, the background refresh or the widget. The
    /// body is `{"range": "7d" | "30d" | "90d"}`; the Mac answers for every
    /// project and cuts the answer to words and numbers (no card names).
    func historyInsights(range: String) async -> Insights.Report? {
        guard let record, !backgroundRun else { return nil }
        let range = Insights.normalizedRange(range)
        let body: [String: Any] = ["range": range]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "history_insights", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "history_insights", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 15)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        guard let decoded = try? JSONDecoder().decode(Insights.Report.self, from: answer.body),
              decoded.available
        else { return nil }
        readMemo.hold(decoded, for: ReadMemo.key("history_insights", ["range": range]))
        return decoded
    }

    /// One plan's text, fetched when it is opened and at no other time.
    /// The path rides the sealed JSON body, never a query string, and the
    /// Mac re-checks it against the set it lists.
    func planBody(path: String) async -> PlanBody? {
        guard let record, !backgroundRun, !path.isEmpty else { return nil }
        let body: [String: Any] = ["path": path]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "plan", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "plan", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(PlanBody.self, from: answer.body)
    }

    func cachedImage(session: String, path: String) -> ImagePreview? {
        imageMemo.get(session: session, path: path)
    }

    /// One picture from a session's project, asked when the picture sheet
    /// shows it and at no other time. `planBody`'s route and rule: a
    /// **read** on the sealed home/away route; the session and the path
    /// ride the sealed JSON body, never a query string, and the Mac
    /// confines the path to that session's project.
    func imagePreview(session: String, path: String) async -> ImagePreview? {
        guard let record, !backgroundRun, !session.isEmpty, !path.isEmpty else { return nil }
        let body: [String: Any] = ["session": session, "path": path]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "image", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "image", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 15)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200,
              let preview = try? JSONDecoder().decode(ImagePreview.self, from: answer.body)
        else { return nil }
        imageMemo.put(preview, session: session, path: path)
        return preview
    }

    /// The Mac's access log — every refused knock on the phone doors — on
    /// `knowledgeReport(root:)`'s shape and `log`'s rule: a **read** on the
    /// sealed home/away route, so it adds no action, takes no lease check
    /// and writes no `remote_activity` record on the Mac.
    func accessLogReport(since: Double? = nil, limit: Int = 500) async -> AccessLogReport? {
        guard let record, !backgroundRun else { return nil }
        var query = "limit=\(max(1, limit))"
        if let since, since >= 0 { query += "&since=\(since)" }
        // The Mac's ten-minute link-timing rollups are an opt-in, asked
        // for only where the Mac states the marker: an older Mac would
        // 400 the unknown key and the whole screen would go blank.
        if snapshot.board.linkTimingSupported { query += "&timing=1" }
        let body: [String: Any] = ["query": query]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "access_log", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "access_log", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(AccessLogReport.self, from: answer.body)
    }

    /// The agent efficiency report: what each kind of helper cost, and — for
    /// a named project — whether its work was accepted.
    ///
    /// `outcomeReport`'s shape verbatim, and `log`'s rule: a **read** on the
    /// existing sealed home/away route, so it adds no action, takes no lease
    /// check and writes no `remote_activity` record on the Mac.
    func agentReport(range: String = "30d", root: String = "") async -> AgentReport? {
        guard let record, !backgroundRun else { return nil }
        let encoded = root.addingPercentEncoding(
            withAllowedCharacters: .alphanumerics) ?? ""
        let body: [String: Any] = [
            "query": "range=\(range)" + (encoded.isEmpty ? "" : "&root=\(encoded)"),
        ]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "agent_report", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "agent_report", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(AgentReport.self, from: answer.body)
    }

    /// Sealed `lifecycle` read: no lease, not on either action tuple.
    func lifecycleReport(root: String? = nil, cardId: String? = nil,
                         from: Double, to: Double, sort: String = "queue",
                         offset: Int = 0, generation: String = "",
                         allProjects: Bool = false) async -> LifecycleReport? {
        guard let record, !backgroundRun else { return nil }
        var parts = ["from=\(from)", "to=\(to)", "sort=\(sort)", "offset=\(offset)", "limit=25"]
        if let cardId, !cardId.isEmpty {
            let value = cardId.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
            parts.append("card=\(value)")
        } else if allProjects {
            parts.append("all=1")
        } else if let root {
            let value = root.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
            parts.append("root=\(value)")
        } else { return nil }
        if !generation.isEmpty {
            parts.append("generation=\(generation.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? generation)")
        }
        let body: [String: Any] = ["query": parts.joined(separator: "&")]
        let answer: RelayChannel.Answer?
        if knowsItIsAway, let channel {
            answer = await channel.request(kind: "lifecycle", body: body,
                                           timeout: Self.relayLegCap)
        } else if let home = homeChannel {
            answer = await home.request(kind: "lifecycle", body: body,
                                        host: record.host, port: record.port,
                                        timeout: 10)
        } else { return nil }
        guard record.token == self.record?.token, let answer,
              answer.failure.isEmpty, answer.status == 200 else { return nil }
        return try? JSONDecoder().decode(LifecycleReport.self, from: answer.body)
    }
}

/// Who holds the away terminal feed's one sink (`PhoneClient.onTerminalBytes`
/// and `terminalPhoneSize`). Pure and Foundation only. The last pane to open
/// owns it; a release by anyone else is refused, so two panes (Comm's and an
/// agent's cover) cannot wipe each other's sink as they mount and unmount.
struct TerminalSinkOwnership: Equatable {
    private(set) var owner: UUID?

    /// `owner` now holds the sink, whoever held it before.
    mutating func claim(_ owner: UUID) { self.owner = owner }

    /// Whether `owner` still holds it. True and cleared only then.
    mutating func release(_ owner: UUID) -> Bool {
        guard self.owner == owner else { return false }
        self.owner = nil
        return true
    }

    func holds(_ owner: UUID) -> Bool { self.owner == owner }
}
