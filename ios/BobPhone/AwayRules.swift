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
        case foreignHome = "foreign_home", other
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
