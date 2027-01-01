import Foundation
import CryptoKit
import UIKit

/// The queue file: what the phone has noted and not yet handed to the Mac.
/// New and disposable — a torn, missing or foreign file reads as empty, and
/// unknown keys are ignored. Stamped with the SHA-256 of the pairing token
/// (`PhonePlace`'s rule, never the token) so another Mac's notes are never
/// sent to this one.
struct PhoneAnalyticsQueueFile: Codable, Equatable {
    var identity = ""
    var collecting = false
    var events: [PhoneAnalyticsEvent] = []

    enum CodingKeys: String, CodingKey { case identity, collecting, events }

    init() {}

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        identity = (try? c.decodeIfPresent(String.self, forKey: .identity)) ?? ""
        collecting = (try? c.decodeIfPresent(Bool.self, forKey: .collecting)) ?? false
        events = (try? c.decodeIfPresent([PhoneAnalyticsEvent].self, forKey: .events)) ?? []
    }
}

/// The persisted queue. Main-actor use only; the file is written atomically
/// with complete protection (a locked phone cannot write it, and the next
/// write retries).
final class PhoneAnalyticsStore {
    static let fileName = "analytics-queue.json"

    private(set) var file = PhoneAnalyticsQueueFile()
    private let url: URL?
    private var loaded = false
    private var identity = ""

    init(url: URL? = nil) {
        self.url = url ?? (try? FileManager.default.url(
            for: .applicationSupportDirectory, in: .userDomainMask,
            appropriateFor: nil, create: true))?.appendingPathComponent(Self.fileName)
    }

    static func identity(of token: String) -> String {
        SHA256.hash(data: Data(token.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Read the file once. A missing file is an empty queue; a protected
    /// read that fails (the phone is locked) is retried at the next call.
    func load() {
        guard !loaded else { return }
        guard let url else { loaded = true; return }
        do {
            let data = try Data(contentsOf: url)
            loaded = true
            guard let decoded = try? JSONDecoder().decode(PhoneAnalyticsQueueFile.self, from: data) else { return }
            if !identity.isEmpty, decoded.identity != identity { removeFile(); return }
            if identity.isEmpty { identity = decoded.identity }
            file = decoded
            file.events = PhoneAnalyticsRules.trim(file.events)
        } catch let error as CocoaError where error.code == .fileReadNoSuchFile || error.code == .fileNoSuchFile {
            loaded = true
        } catch {
            // Protected data may be unavailable until the next unlock.
        }
    }

    /// A pairing became the current one: a queue stamped with another
    /// Mac's identity goes, file and all, before its first note is kept.
    func adopt(token: String) {
        guard !token.isEmpty else { return }
        let mine = Self.identity(of: token)
        load()
        if !identity.isEmpty, identity != mine { clear(keepingConsent: false) }
        if !file.identity.isEmpty, file.identity != mine { clear(keepingConsent: false) }
        identity = mine
        file.identity = mine
    }

    /// The pairing is gone: the notes go with it, file and all.
    func forget() {
        identity = ""
        clear(keepingConsent: false)
    }

    private func clear(keepingConsent: Bool) {
        file.events = []
        if !keepingConsent { file.collecting = false; file.identity = "" }
        loaded = true
        removeFile()
    }

    private func removeFile() {
        if let url { try? FileManager.default.removeItem(at: url) }
    }

    func setCollecting(_ on: Bool) {
        load()
        guard file.collecting != on else { return }
        file.collecting = on
        if !on { file.events = [] }
    }

    @discardableResult
    func append(_ event: PhoneAnalyticsEvent) -> Bool {
        load()
        guard file.collecting else { return false }
        file.events.append(event)
        file.events = PhoneAnalyticsRules.trim(file.events)
        return true
    }

    func remove(ids: Set<String>) {
        file.events.removeAll { ids.contains($0.id) }
    }

    func clearEvents() { file.events = [] }

    /// Write the file now. A failure (a locked phone) is retried by the
    /// next write.
    func save() {
        guard let url, loaded, !identity.isEmpty || !file.events.isEmpty || file.collecting,
              let data = try? JSONEncoder().encode(file) else { return }
        do {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(),
                                                    withIntermediateDirectories: true)
            try data.write(to: url, options: [.atomic, .completeFileProtection])
        } catch { /* A locked protected file is retried after unlock. */ }
    }
}

/// One send: at most `PhoneAnalyticsRules.maxBatch` notes and the request
/// body that carries them.
struct PhoneAnalyticsBatch {
    let id: String
    let ids: Set<String>
    let body: [String: Any]
}

/// The phone's own usage notes (`docs/phone-contract.md`, *The phone counts
/// its own use, and the Mac decides*). The phone never talks to an outside
/// service and holds no key: it keeps short anonymous notes — a screen, how
/// long, how the app was opened, where a request failed — and hands them to
/// the Mac in a bundle over the paired door, and the Mac decides whether to
/// pass them on. Nothing is kept while the Mac says it is not collecting.
/// No title, project, session, address or typed word is ever a property.
@MainActor
final class PhoneAnalytics {
    static let shared = PhoneAnalytics()

    let store: PhoneAnalyticsStore
    private let now: () -> Date
    private var writeTask: Task<Void, Never>?

    // Sending.
    private var inFlight = false
    private var lastAttempt: Date?
    private var failures = 0
    /// The bundle sent and not settled: its id and its notes' ids in order,
    /// so a retry after no answer carries the same id (the Mac's dedupe).
    private var unsettled: (id: String, ids: [String])?

    // How the app was opened.
    private var notedEntry: FleetLinks.Entry?
    private var routerArrival: PhoneArrival?
    private var wantsOpenNote = true
    private var openedBefore = false

    // Where the person is.
    private(set) var foreground = false
    private var frontSince: Date?
    private var tab = PhoneScreen.dashboard.rawValue
    private var menu: String?
    private var sheet: String?
    private var overlays: [String] = []
    private(set) var current: PhoneScreen = .dashboard
    private var previous: PhoneScreen = .other
    private var segmentStart: Date?
    private var segmentArrival: PhoneArrival = .tap
    private var nextArrival: (PhoneArrival, Date)?

    // Sheets and the composer.
    private var pressCount = 0
    private var sheetOpenedAt: Date?
    private var sheetPressMark = 0
    /// How long the open trail's sheet took to first appear; nil until it has.
    private var sheetWait: String?
    private var sheetKind: String?
    private var composerOpenedAt: Date?

    // Failures.
    private var throttle = PhoneAnalyticsRules.FailureThrottle()
    private var lostAt: Date?

    init(url: URL? = nil, now: @escaping () -> Date = Date.init) {
        store = PhoneAnalyticsStore(url: url)
        self.now = now
    }

    // MARK: Consent and the queue

    /// Whether notes are being kept: the Mac's last answer.
    var collecting: Bool { store.file.collecting }
    var queued: Int { store.file.events.count }

    /// The Mac's word, from the snapshot or a reply. Off empties the queue.
    func noteCollecting(_ on: Bool) {
        let before = store.file.collecting
        store.setCollecting(on)
        if before != on { scheduleWrite() }
    }

    /// A pairing became the current one.
    func adopt(_ token: String) {
        store.adopt(token: token)
        unsettled = nil
        inFlight = false
        failures = 0
    }

    /// Un-pair: the queue and its file go.
    func forget() {
        writeTask?.cancel()
        writeTask = nil
        store.forget()
        unsettled = nil
        inFlight = false
        lastAttempt = nil
        failures = 0
        lostAt = nil
    }

    private func track(_ name: String, _ props: [String: PhoneAnalyticsValue]) {
        guard store.append(PhoneAnalyticsEvent(name: name, props: props,
                                               at: now().timeIntervalSince1970)) else { return }
        scheduleWrite()
    }

    private func scheduleWrite() {
        guard writeTask == nil else { return }
        writeTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            guard !Task.isCancelled, let self else { return }
            self.writeTask = nil
            self.store.save()
        }
    }

    /// Write now (`.inactive` / `.background`, before the lock).
    func flushNow() {
        writeTask?.cancel()
        writeTask = nil
        store.save()
    }

    // MARK: Sending

    /// The next bundle, when one is due: the oldest notes first, at most
    /// 50, with ages rather than clock readings. Marks the attempt.
    func nextBatch() -> PhoneAnalyticsBatch? {
        guard collecting else { return nil }
        let at = now()
        guard PhoneAnalyticsRules.flushDue(queued: queued, inFlight: inFlight,
                                           lastAttempt: lastAttempt, failures: failures,
                                           now: at) else { return nil }
        var events = Array(store.file.events.prefix(PhoneAnalyticsRules.maxBatch))
        guard !events.isEmpty else { return nil }
        var id = UUID().uuidString.lowercased()
        if let pending = unsettled {
            // Resend exactly what the Mac may already have seen, under the
            // same id, while those notes still lead the queue.
            let lead = Array(events.prefix(pending.ids.count)).map(\.id)
            if lead == pending.ids { events = Array(events.prefix(pending.ids.count)); id = pending.id }
        }
        unsettled = (id, events.map(\.id))
        let rows: [[String: Any]] = events.map { event in
            [
                "event": event.name,
                "props": event.props.mapValues(\.json),
                "age_ms": max(0, Int((at.timeIntervalSince1970 - event.at) * 1000)),
            ]
        }
        inFlight = true
        lastAttempt = at
        return PhoneAnalyticsBatch(id: id, ids: Set(events.map(\.id)),
                                   body: ["batch": id, "events": rows])
    }

    /// The Mac's answer to a bundle (status 0: no answer). 200 removes what
    /// was sent and adopts the reply's `collecting`; 413 drops the bundle;
    /// 404 (an older Mac), 429 and silence keep it and slow the next try.
    func settle(_ batch: PhoneAnalyticsBatch, status: Int, body: Data?) {
        inFlight = false
        if status == 200 || status == 413, unsettled?.id == batch.id { unsettled = nil }
        switch status {
        case 200:
            failures = 0
            store.remove(ids: batch.ids)
            if let body,
               let reply = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any],
               let collecting = reply["collecting"] as? Bool {
                noteCollecting(collecting)
            }
            scheduleWrite()
        case 413:
            failures = 0
            store.remove(ids: batch.ids)
            scheduleWrite()
        default:
            failures += 1
        }
    }

    /// A send that never got an answer because the pairing changed.
    func abandon() { inFlight = false }

    // MARK: How the app was opened

    /// Whether the Board's stage was changed since the app opened.
    private var stageChanged = false

    /// A link carried a label (`FleetLinks.entry(of:)`), or a notification
    /// was tapped. Read by the next `appOpened()` and by the arrival of the
    /// screen it asked for.
    func noteEntry(_ entry: FleetLinks.Entry) {
        notedEntry = entry
        routerArrival = entry == .notification ? .notification : .link
    }

    /// The app is in front and unlocked. One note per opening from the
    /// background (or a cold start), never per glance.
    func appOpened() {
        stageChanged = false
        guard wantsOpenNote else { return }
        wantsOpenNote = false
        track("phone_app_opened", [
            "entry": .word((notedEntry ?? .direct).rawValue),
            "cold": .flag(!openedBefore),
            "ui_look": .word(Self.uiLook),
        ])
        openedBefore = true
        notedEntry = nil
    }

    /// `glass` or `classic` (an older system, Reduce Transparency or the
    /// *Solid bars* switch under Look): the one enum word the opening carries.
    static var uiLook: String {
        Glass.isOn(allowed: !UserDefaults.standard.bool(forKey: "look.classic"),
                   reduceTransparency: UIAccessibility.isReduceTransparencyEnabled)
            ? "glass" : "classic"
    }

    // MARK: Screens

    /// In front and unlocked, or not. Leaving closes the open screen; the
    /// unlock reopens it.
    func setForeground(_ on: Bool) {
        if on {
            guard !foreground else { return }
            foreground = true
            frontSince = now()
            segmentStart = now()
        } else {
            closeSegment()
            foreground = false
            flushNow()
        }
    }

    /// The app went to the background: the next unlock is a new opening, and
    /// a label noted before it is stale.
    func backgrounded() {
        wantsOpenNote = true
        notedEntry = nil
        routerArrival = nil
    }

    /// `ContentView` mounted afresh (an unlock rebuilds it): its own tab,
    /// menu and sheets start over, silently. Overlays keep their own
    /// appear / disappear bookkeeping.
    func resetContext(tab: String) {
        self.tab = tab
        menu = nil
        sheet = nil
        sheetOpenedAt = nil
        sheetKind = nil
        sheetWait = nil
        refresh()
    }

    /// How the next screen change was reached, for a change that lands
    /// within a moment: a restore, a link, a notification.
    func arrive(_ how: PhoneArrival) { nextArrival = (how, now()) }

    /// The arrival a link or notification asked for, once.
    func takeRouterArrival() -> PhoneArrival? {
        defer { routerArrival = nil }
        return routerArrival
    }

    func setTab(_ raw: String) { tab = raw; refresh() }
    func setMenu(_ raw: String?) { menu = raw; refresh() }

    func pushOverlay(_ word: String) {
        if word == "composer" { composerOpenedAt = now() }
        overlays.append(word)
        refresh()
    }

    func popOverlay(_ word: String) {
        if let index = overlays.lastIndex(of: word) { overlays.remove(at: index) }
        if word == "composer" { composerOpenedAt = nil }
        refresh()
    }

    private func refresh() {
        let next = PhoneAnalyticsRules.derive(sheet: sheet, overlay: overlays.last,
                                              menu: menu, tab: tab)
        guard next != current else { return }
        closeSegment()
        previous = current
        current = next
        var how = PhoneArrival.tap
        if let (arrival, at) = nextArrival, now().timeIntervalSince(at) < 2 { how = arrival }
        nextArrival = nil
        segmentArrival = how
        if foreground { segmentStart = now() }
    }

    private func closeSegment() {
        guard foreground, let start = segmentStart else { return }
        segmentStart = nil
        let via: String
        switch segmentArrival {
        case .link: via = "link"
        case .notification: via = "notification"
        case .restore: via = "restore"
        case .tap, .swipe: via = "tap"
        }
        track("phone_screen_viewed", [
            "screen": .word(current.rawValue),
            "previous": .word(previous.rawValue),
            "via": .word(via),
            "duration_seconds": .number(PhoneAnalyticsRules.clampSeconds(
                now().timeIntervalSince(start))),
        ])
    }

    // MARK: Sheets and cards

    /// A card sheet opened.
    func cardOpened(column: String?, how: PhoneArrival) {
        guard foreground || how == .restore else { return }
        let known: Set<String> = ["prep", "backlog", "queue", "in_progress", "done"]
        let word = column.flatMap { known.contains($0) ? $0 : nil } ?? "other"
        let via: String
        switch how {
        case .swipe: via = "swipe"
        case .restore: via = "restore"
        case .notification: via = "notification"
        case .tap, .link: via = "tap"
        }
        track("phone_card_opened", ["column": .word(word), "via": .word(via)])
    }

    /// A goal card's GOAL THREAD block came on screen: how many posts it drew
    /// and whether earlier ones stayed on the Mac. Counts only, never words.
    func goalThreadViewed(posts: Int, more: Bool) {
        guard foreground else { return }
        track("phone_goal_thread_viewed", [
            "posts": .number(posts), "more": .flag(more)])
    }

    /// The sheet stack's top changed (nil: the stack is empty). An empty
    /// stack while the app is in front and unlocked is a close; a lock's
    /// teardown is not.
    func sheetTop(_ kind: PhoneSheetKind?) {
        sheet = kind?.rawValue
        if let kind {
            if sheetOpenedAt == nil {
                sheetOpenedAt = now()
                sheetPressMark = pressCount
            }
            sheetKind = PhoneAnalyticsRules.snake(kind.rawValue)
        } else if let opened = sheetOpenedAt {
            if foreground, let kind = sheetKind {
                var props: [String: PhoneAnalyticsValue] = [
                    "kind": .word(kind),
                    "acted": .flag(pressCount > sheetPressMark),
                    "duration_seconds": .number(PhoneAnalyticsRules.clampSeconds(
                        now().timeIntervalSince(opened))),
                    "low_power": .flag(ProcessInfo.processInfo.isLowPowerModeEnabled),
                ]
                if let wait = sheetWait { props["open_wait"] = .word(wait) }
                track("phone_sheet_closed", props)
            }
            sheetOpenedAt = nil
            sheetKind = nil
            sheetWait = nil
        }
        refresh()
    }

    /// The sheet is on screen: how long since the press that opened it. Only
    /// the first appearance of a trail counts.
    func sheetDrawn() {
        guard let opened = sheetOpenedAt, sheetWait == nil else { return }
        let ms = now().timeIntervalSince(opened) * 1000
        sheetWait = ms < 100 ? "lt_100" : ms < 300 ? "lt_300"
            : ms < 1000 ? "lt_1000" : "gte_1000"
    }

    /// A press that reaches the Mac (`post` / `enqueue`): the sheet it was
    /// made in was acted on.
    func notePress() { pressCount += 1 }

    // MARK: The composer

    /// How the new-card composer ended.
    func composerClosed(_ outcome: String, prepared: Bool, step: String = "idea") {
        guard foreground else { return }
        let seconds = composerOpenedAt.map { now().timeIntervalSince($0) } ?? 0
        track("phone_composer_closed", [
            "outcome": .word(outcome),
            "prepared": .flag(prepared),
            "step": .word(step),
            "duration_seconds": .number(PhoneAnalyticsRules.clampSeconds(seconds)),
        ])
    }

    // MARK: Openings

    /// One note per opening, from a cold start or a return: how long it took,
    /// by which way, and where it got stuck. Never an address or a network
    /// name. It waits in the queue until the Mac is next reached.
    func openingEnded(_ ended: OpeningRecord.Ended) {
        track("phone_opening_ended", [
            "outcome": .word(ended.outcome.rawValue),
            "route": .word(ended.route),
            "cold": .flag(ended.cold),
            "seconds": .number(Int(ended.seconds)),
            "attempts": .number(ended.attempts),
            "last_step": .word(ended.step.rawValue),
            "trouble": .word(ended.trouble.rawValue),
            "network_changed": .flag(ended.networkChanged),
            "line_held": .flag(ended.lineHeld),
        ])
    }

    // MARK: Pulls, retries and failures

    func pulled() {
        guard foreground else { return }
        track("phone_refreshed", ["screen": .word(current.rawValue)])
    }

    /// The not-sent list was cleared: `one`, `all` or `undo`, and how many.
    /// Never what was in them.
    func pressesDiscarded(_ how: String, count: Int) {
        guard foreground else { return }
        track("phone_presses_discarded",
              ["how": .word(how), "count": .number(min(count, 500))])
    }

    /// `refusal` empty (the connectivity bar's Retry now) leaves the property
    /// off, today's note unchanged; a Retry under a refusal names its kind.
    func retryPressed(refusal: String = "") {
        guard foreground else { return }
        var props: [String: PhoneAnalyticsValue] = ["screen": .word(current.rawValue)]
        if !refusal.isEmpty { props["refusal"] = .word(RefusalRecovery.code(refusal)) }
        track("phone_retry_pressed", props)
    }

    /// A filter on Agents changed: `project`, `terminal` or `cleared`.
    /// Never a name.
    func agentsFilterChanged(kind: String, on: Bool) {
        guard foreground else { return }
        track("phone_agents_filter_changed", ["kind": .word(kind), "on": .flag(on)])
    }

    /// The "I am caught up" mark was written. It lands after the hold, which
    /// may outlive the foreground.
    func caughtUp(items: Int, loadedRest: Bool) {
        track("phone_caught_up", ["items": .number(items),
                                  "loaded_rest": .flag(loadedRest)])
    }

    /// Undo stopped a held press: `allow`, `deny`, `answer`, `dismiss`, `merge`,
    /// `hide`, `low_priority`, `access_alert`, or a card's verb.
    func undoPressed(_ action: String) {
        guard foreground else { return }
        track("phone_undo_pressed", ["action": .word(action)])
    }

    func connectionLost(door: String) {
        lostAt = now()
        track("phone_connection_lost", ["door": .word(door)])
    }

    func connectionRestored(door: String, attempts: Int) {
        let seconds = lostAt.map { now().timeIntervalSince($0) } ?? 0
        lostAt = nil
        track("phone_connection_restored", [
            "door": .word(door),
            "duration_seconds": .number(PhoneAnalyticsRules.clampSeconds(seconds, upTo: 86400)),
            "attempts": .number(max(0, min(10000, attempts))),
        ])
    }

    /// Another stage of the Board pressed. `first` is the first change
    /// since the app opened, so a visit that needed no change is countable.
    func boardStageChosen(_ stage: BoardStage, previous: BoardStage) {
        track("phone_board_stage_chosen", [
            "stage": .word(stage.rawValue), "previous": .word(previous.rawValue),
            "first": .flag(!stageChanged),
        ])
        stageChanged = true
    }

    /// A verb behind a swipe was pressed. Never a card's name or title.
    func boardCardSwiped(stage: BoardStage, side: String, verb: String) {
        track("phone_board_card_swiped", [
            "stage": .word(stage.rawValue), "side": .word(side), "verb": .word(verb),
        ])
    }

    /// A chip tap on the Board changed the project. `scope` is `one` or
    /// `all`, never a project name; `scrolled` says the list was off its top.
    func boardProjectChosen(scope: String, scrolled: Bool) {
        track("phone_board_project_chosen", [
            "scope": .word(scope), "scrolled": .flag(scrolled),
            "where": .word("board"),
        ])
    }

    /// A row, a range or a way out pressed on the Costs pages. Words from
    /// closed lists only, never an amount or a name.
    func costsPressed(verb: String, level: String?, role: String?, range: String) {
        var props: [String: PhoneAnalyticsValue] = ["verb": .word(verb), "range": .word(range)]
        if let level { props["level"] = .word(level) }
        if let role { props["role"] = .word(role) }
        track("phone_costs_pressed", props)
    }

    /// The same choice made on the Dashboard's strip.
    func dashboardProjectChosen(scope: String) {
        track("phone_board_project_chosen", [
            "scope": .word(scope), "where": .word("dashboard"),
        ])
    }

    /// A range chip was pressed on the History screen's insights. `range` is
    /// `7d`, `30d` or `90d`, never anything typed.
    func historyRangeChanged(range: String) {
        track("phone_history_range_changed", ["range": .word(range)])
    }

    /// The one to-do button the phone has (Open the board) was pressed.
    /// `kind` is the finding's closed kind (`unmerged` today).
    func historyFindingPressed(kind: String) {
        track("phone_history_finding_pressed", ["kind": .word(kind)])
    }

    /// A Siri phrase ended (`VoiceIntents.swift`). `kind` is `needs` or
    /// `ask`, `outcome` one of `VoiceAskRules.Outcome`'s words, and the
    /// duration whole seconds. Never the question, the reply or a name.
    func voiceAsked(kind: String, outcome: String, durationSeconds: Int) {
        track("phone_voice_asked", [
            "kind": .word(kind), "outcome": .word(outcome),
            "duration_seconds": .number(max(0, min(60, durationSeconds))),
        ])
    }

    /// The button over a chat scrolled up: `plain`, `new` or `needs_ok`.
    func newestPressed(kind: String, distance: String) {
        track("comm_newest_pressed", ["surface": .word("phone"), "kind": .word(kind),
                                      "distance": .word(distance)])
    }

    /// **Load more** over a chat: which press since its first window.
    func earlierPressed(page: Int) {
        track("comm_earlier_pressed", ["surface": .word("phone"),
                                       "page": .number(min(20, max(1, page)))])
    }

    /// The message field was taken to full height, by its button or a pull.
    func fieldFullHeight(surface: String) {
        track("phone_field_full_height", ["surface": .word(surface)])
    }

    /// A message that was not sent was tried again or edited, or a waiting
    /// one went by itself. Never a word of it.
    func messageRescued(action: String, reason: String) {
        track("phone_message_rescued", ["action": .word(action), "reason": .word(reason)])
    }

    /// A folded line of Dark Army's own was opened in a chat. `kind` is
    /// `CommChat.FoldKind`'s raw value. Never the line's words.
    func chatFoldExpanded(kind: String) {
        track("phone_comm_fold_expanded", ["kind": .word(kind)])
    }

    /// A picture in a chat opened full screen. `from` is `person` or `agent`.
    func chatPictureOpened(from: String) {
        track("phone_comm_picture_opened", ["from": .word(from)])
    }

    /// A press on a chat card: `kind` is the card's, `action` the press.
    /// `option` counts when the answer is sent. Never words or ids.
    func chatCardAction(kind: String, action: String) {
        track("phone_comm_card_action", ["kind": .word(kind), "action": .word(action)])
    }

    /// A spoken line ended in the Chief Agent's chat. `entry` is `chat`,
    /// `control` or `widget`, `mode` `hold`, `tap` or `armed`, `outcome` `sent`,
    /// `picked`, `kept`, `empty` or `refused`. Never the words.
    func chiefTalked(entry: String, mode: String, outcome: String) {
        track("phone_chief_talk_used", [
            "entry": .word(entry), "mode": .word(mode), "outcome": .word(outcome),
        ])
    }

    /// A request the Mac turned down or that came back empty; throttled.
    func requestFailed(kind: String, door: String, status: Int, refusal: String = "") {
        guard PhoneAnalyticsRules.noteworthy(kind: kind, status: status) else { return }
        let reason = PhoneAnalyticsRules.reason(forStatus: status)
        let word = PhoneAnalyticsRules.requestKind(kind)
        // The kind of refusal the Mac named on a 409 (`refusals.CODES`);
        // `none` for any other status. `reason: conflict` keeps its meaning.
        let split = status == 409 ? RefusalRecovery.code(refusal) : "none"
        guard throttle.allows(kind: word, reason: reason, refusal: split, now: now()) else { return }
        track("phone_request_failed", [
            "kind": .word(word), "door": .word(door), "reason": .word(reason),
            "refusal": .word(split),
        ])
    }

    /// A chat found a keyboard's room kept with nobody typing: which chat,
    /// whether it was typed in on this visit, and the seconds since the app
    /// came to the front.
    func chatRoomKept(surface: String, after: String) {
        guard foreground, let since = frontSince else { return }
        track("phone_chat_room_kept", [
            "surface": .word(surface), "after": .word(after),
            "seconds": .number(PhoneAnalyticsRules.clampSeconds(
                now().timeIntervalSince(since)))])
    }

    /// A card verb pressed: which one, from where, and what the card was
    /// doing. Closed words only, never a title.
    func cardVerbPressed(_ verb: CardVerb, from: String, state: CardStateKind) {
        guard foreground else { return }
        track("phone_card_verb_pressed", [
            "verb": .word(verb.rawValue), "from": .word(from),
            "state": .word(state.rawValue)])
    }

    /// The *What should change?* box opened on a finished card: from the
    /// page's button or a menu row, and the card's state word. Never words.
    func reopenBoxOpened(from: String, state: CardStateKind) {
        guard foreground else { return }
        track("phone_reopen_box_opened", [
            "from": .word(from), "state": .word(state.rawValue)])
    }

    /// A walk through Quick decisions closed: counts and its length, never
    /// which cards.
    func decisionsClosed(merged: Int, fixed: Int, started: Int, skipped: Int,
                         left: Int, seconds: Double) {
        guard foreground else { return }
        func count(_ n: Int) -> PhoneAnalyticsValue { .number(min(100, max(0, n))) }
        track("phone_decisions_closed", [
            "merged": count(merged), "fixed": count(fixed), "started": count(started),
            "skipped": count(skipped), "left": count(left),
            "duration_seconds": .number(PhoneAnalyticsRules.clampSeconds(seconds))])
    }

    func undoPressed(_ verb: CardVerb?) {
        undoPressed(verb?.rawValue ?? "other")
    }

    /// A guarded Save met a concurrent change and the phone tried to merge it:
    /// `merged`, `collided` or `refused_again`.
    func saveMerged(_ outcome: String) {
        track("phone_save_merged", ["outcome": .word(outcome)])
    }
}
