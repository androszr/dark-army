import Foundation

/// Every away limit, and the pure rules the away path decides by
/// (`docs/phone-contract.md`, *The phone goes relay-first*). Foundation only,
/// so `swiftc` runs this file alone from the host suite.
enum AwayRules {
    /// Opening to picture with the live line up.
    static let pictureLive: TimeInterval = 5
    /// Through the mailbox, the Mac in quick mode.
    static let pictureAwake: TimeInterval = 8
    /// Through the mailbox, the Mac at its slowest pace: 1 s home look,
    /// 30.5 s worst measured pickup, 0.6 s answer, 2 s mailbox tick.
    static let pictureResting: TimeInterval = 35
    /// The most a held live line that fails may add to the two above.
    static let liveFailureCost: TimeInterval = 3
    /// The address on file, on any check-in that is not live yet.
    static let homeLook: TimeInterval = 1
    /// The same address first on a live away check-in: milliseconds at home,
    /// the whole cost of asking when away.
    static let awayHomeFirstProbe: TimeInterval = 2
    /// A waited-on check-in unanswered on the line is asked in the mailbox too.
    static let lineHedge: TimeInterval = 2
    /// After a failed attempt.
    static let retryPause: TimeInterval = 2
    /// One mailbox attempt, until the answer begins to arrive.
    static let checkInLimitCold: TimeInterval = 40
    static let checkInLimitAwake: TimeInterval = 15
    /// How recently the mailbox must have answered for the Mac to count as awake.
    static let awakeWindow: TimeInterval = 540
    /// An answer that has begun to arrive is never cut before this.
    static let bodyLimit: TimeInterval = 60
    /// The log, terminal and conversation reads behind a landed picture.
    static let followLimit: TimeInterval = 15
    /// The live line.
    static let openLimit: TimeInterval = 4
    static let pongLimit: TimeInterval = 5
    /// Message numbers set aside at a time.
    static let ctrReserve = 64
    /// A mark this young says a mailbox GET was out when the app was killed.
    static let killMarkWindow: TimeInterval = 20
    /// Network changes settle this long and act at most this often.
    static let pathSettle: TimeInterval = 0.7
    static let pathSpacing: TimeInterval = 3
    /// Failures answered with the short pause before the ordinary away one.
    static let quickRetries = 10
    /// An opening with no picture is given up on after this.
    static let openingLimit: TimeInterval = 60
    /// An away terminal that has had no frame since it opened says so.
    static let terminalStall: TimeInterval = 20
    /// The same, since the last frame. Above the worst case of one read
    /// (about 40 s with the loop's pause), so one slow read never flips it.
    static let terminalLiveStall: TimeInterval = 45

    static func rested(lastAnswered: Date?, now: Date) -> Bool {
        guard let lastAnswered else { return true }
        return now.timeIntervalSince(lastAnswered) >= awakeWindow
    }

    static func checkInLimit(lastAnswered: Date?, now: Date, lastFailed: Bool) -> TimeInterval {
        rested(lastAnswered: lastAnswered, now: now) || lastFailed
            ? checkInLimitCold : checkInLimitAwake
    }
}

/// Which waiting question is sent next: a check-in, a press, a read, a note.
enum QuestionTurn: Int, Comparable {
    case checkIn, press, read, note

    static func of(kind: String, action: String = "") -> QuestionTurn {
        switch kind {
        case "state": return .checkIn
        case "action":
            return action == "register_push_token" || action == "register_activity_token"
                ? .note : .press
        case "analytics", "register_push_token", "register_activity_token": return .note
        default: return .read
        }
    }

    static func < (a: QuestionTurn, b: QuestionTurn) -> Bool { a.rawValue < b.rawValue }
}

/// The pause after one check-in.
enum RetryPause {
    static func pause(live: Bool, away: Bool, hasChannel: Bool,
                      failures: Int, throttled: Bool) -> TimeInterval {
        let ordinary: TimeInterval = away ? 8 : 4
        if live { return ordinary }
        guard hasChannel else { return 4 }
        if throttled || failures > AwayRules.quickRetries { return 8 }
        return AwayRules.retryPause
    }
}

/// Which road one check-in takes.
enum CheckInRoute: Equatable {
    /// Home addresses first, the mailbox behind them.
    case walkHome
    /// Live and away: the relay, with a home look first where asked for.
    case liveAway(homeFirst: TimeInterval?)
    /// Not live: the address on file briefly, then away access, with the
    /// other home addresses walked beside it.
    case seek

    static func decide(live: Bool, away: Bool, waitedOn: Bool,
                       hasChannel: Bool, probeHome: Bool) -> CheckInRoute {
        guard hasChannel else { return .walkHome }
        guard live, !waitedOn else { return .seek }
        guard away else { return .walkHome }
        return .liveAway(homeFirst: probeHome ? AwayRules.awayHomeFirstProbe : nil)
    }
}

/// The network as this app compares it; held in memory, never written.
struct PathState: Equatable {
    enum Link: Equatable { case wifi, cellular, wired, other }
    var usable: Bool
    var link: Link
    var gateway: String
}

/// The first report is the standing and not a change; changes are settled
/// by the caller (`pathSettle`) and spaced by `pathSpacing`.
struct PathChange {
    enum Outcome: Equatable { case none, changed, wait(TimeInterval) }

    private(set) var standing: PathState?
    private var pending: PathState?
    private var lastActed: Date?

    /// True when a settle is due.
    mutating func report(_ state: PathState) -> Bool {
        guard standing != nil else { standing = state; return false }
        if state == standing { pending = nil; return false }
        pending = state
        return true
    }

    mutating func settle(now: Date) -> Outcome {
        guard let pending, pending != standing else { return .none }
        if let lastActed {
            let left = AwayRules.pathSpacing - now.timeIntervalSince(lastActed)
            if left > 0 { return .wait(left) }
        }
        standing = pending
        self.pending = nil
        lastActed = now
        return .changed
    }
}

/// The phone's twin of `relay.next_send_ctr`: the stored number runs ahead of
/// the used one, so a killed app never sends a number twice.
enum CounterReserve {
    /// The new ceiling to write before `next` is sealed, or nil while the
    /// stored one still covers it.
    static func ceiling(for next: Int, stored: Int) -> Int? {
        next >= stored ? next + AwayRules.ctrReserve : nil
    }
}

/// One opening, from a cold start or a return to the first picture.
struct OpeningRecord {
    enum Outcome: String { case connected, left, gaveUp = "gave_up" }
    enum Step: String { case home, asking, waiting, line, none }
    enum Trouble: String {
        case none, noNetwork = "no_network", relay, macSilent = "mac_silent", pass
        case foreignHome = "foreign_home", homeRefused = "home_refused", other
    }

    struct Ended: Equatable {
        var outcome: Outcome
        var route: String
        var cold: Bool
        var seconds: Double
        var attempts: Int
        var step: Step
        var trouble: Trouble
        var networkChanged: Bool
        var lineHeld: Bool
    }

    private(set) var startedAt: Date?
    private var cold = false
    private var attempts = 0
    private var step = Step.none
    private var trouble = Trouble.none
    private var changed = false

    var isOpen: Bool { startedAt != nil }

    /// A second start of the same opening keeps the first one's clock.
    mutating func begin(now: Date, cold: Bool) {
        guard startedAt == nil else { return }
        self = OpeningRecord()
        startedAt = now
        self.cold = cold
    }

    mutating func attempt() { if isOpen { attempts += 1 } }
    mutating func note(step: Step) { if isOpen { self.step = step } }
    mutating func note(trouble: Trouble) { if isOpen { self.trouble = trouble } }
    mutating func noteNetworkChange() { if isOpen { changed = true } }

    func gaveUp(now: Date) -> Bool {
        guard let startedAt else { return false }
        return now.timeIntervalSince(startedAt) >= AwayRules.openingLimit
    }

    mutating func end(_ outcome: Outcome, route: String, now: Date, lineHeld: Bool) -> Ended? {
        guard let startedAt else { return nil }
        let ended = Ended(outcome: outcome, route: route, cold: cold,
                          seconds: min(600, max(0, now.timeIntervalSince(startedAt))),
                          attempts: min(100, attempts), step: step,
                          trouble: outcome == .connected ? .none : trouble,
                          networkChanged: changed, lineHeld: lineHeld)
        self.startedAt = nil
        return ended
    }
}

/// A "forbidden" at the Mac's address that nobody can prove is the Mac's:
/// the words, and the press behind them.
enum DoorRefusal {
    static let words = "Something at your Mac's address refuses this phone. "
        + "If you removed this phone on the Mac, connect it again there. "
        + "If not, nothing is lost and this phone keeps trying."
    static let confirmTitle = "Connect this phone again?"
    static let confirmMessage = "Only do this at your Mac, after removing this phone there. "
        + "This phone forgets your Mac, and presses that were not sent are gone."
    static let keepTrying = "Keep trying"
}

/// Why a chat or terminal read did not land, in words a person can read.
enum ReadTrouble {
    static let notYet = "Your Mac has not answered yet."
    static let noAnswer = "Your Mac did not answer."
    static let unreadable = "The Mac sent something this app could not read."

    /// `""` for a landed read; else the transport's failure, else the Mac's
    /// own detail, else what the status says.
    static func words(failure: String, status: Int, detail: String, readable: Bool) -> String {
        if failure.isEmpty, status == 200, readable { return "" }
        if !failure.isEmpty { return failure }
        if !detail.isEmpty { return detail }
        if status == 0 { return noAnswer }
        if status != 200 { return "The Mac refused (HTTP \(status))." }
        return unreadable
    }

    /// The transport's sentences nobody can read, said again. Everything
    /// else passes through.
    static func plain(_ words: String) -> String {
        switch words {
        case "The relay refused the request (rate-limited).":
            return "Too many requests in a short time. It works again within a minute."
        case "The relay's storage is unavailable.":
            return "The away connection has a fault of its own right now."
        case "An envelope failed verification.":
            return "An answer arrived that this phone could not open."
        case "Could not seal the request.":
            return "This phone could not prepare the request."
        default:
            return words
        }
    }
}

/// A chat read that failed: why, and whether the one before it failed too.
struct ReadMiss: Equatable {
    var reason: String
    /// The second failure in a row, or later.
    var again: Bool

    static func next(after previous: ReadMiss?, reason: String) -> ReadMiss {
        ReadMiss(reason: reason, again: previous != nil)
    }
}

/// What the away terminal can honestly say about its feed, with `now` handed
/// in: nothing is `live` before a frame has arrived.
struct AwayTerminalFeed {
    enum State: Equatable { case connecting, live, lost(reason: String) }

    private let openedAt: Date
    private var lastFrameAt: Date?
    private var failures = 0
    private var reason = ""
    private var refusal: String?

    init(now: Date) { openedAt = now }

    mutating func landed(at now: Date) {
        lastFrameAt = now
        failures = 0
        reason = ""
        refusal = nil
    }

    mutating func failed(_ words: String, at now: Date) {
        failures += 1
        reason = words
    }

    /// The Mac answered that there is nothing to show.
    mutating func refused(_ words: String, at now: Date) {
        refusal = words
    }

    func state(at now: Date) -> State {
        if let refusal { return .lost(reason: refusal) }
        let why = reason.isEmpty ? ReadTrouble.notYet : reason
        guard let lastFrameAt else {
            if failures > 0 || now.timeIntervalSince(openedAt) >= AwayRules.terminalStall {
                return .lost(reason: why)
            }
            return .connecting
        }
        if failures >= 2 || now.timeIntervalSince(lastFrameAt) >= AwayRules.terminalLiveStall {
            return .lost(reason: why)
        }
        return .live
    }

    /// When time alone may next change the state, or nil when it cannot.
    func nextLook(at now: Date) -> Date? {
        guard refusal == nil else { return nil }
        let due = lastFrameAt?.addingTimeInterval(AwayRules.terminalLiveStall)
            ?? openedAt.addingTimeInterval(AwayRules.terminalStall)
        return due > now ? due : nil
    }
}

/// A Mac that has not answered lately: a try that failed, or an answer that
/// is only slow. Decided by the status, never by a `lastError` left over.
enum MacSilence: Equatable {
    case slow
    case failed(reason: String)

    static func of(unreachable: Bool, lastError: String) -> MacSilence {
        guard unreachable else { return .slow }
        return .failed(reason: lastError.isEmpty ? ReadTrouble.noAnswer : lastError)
    }

    var sentence: String {
        switch self {
        case .slow: return "The answer is taking longer than usual. Nothing has failed so far."
        case .failed(let reason): return ReadTrouble.plain(reason)
        }
    }
}
