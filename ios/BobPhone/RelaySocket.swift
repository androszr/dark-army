import Foundation

/// The phone's live line to the socket relay — the away link's fast lane
/// beside the mailbox (`docs/relay-socket-contract.md`;
/// `docs/phone-contract.md`, *The phone goes relay-first*).
///
/// A `URLSessionWebSocketTask` held open while `wanted` — the app on screen
/// and the phone knowing it is away — with a receive loop, a ping every
/// `pingSeconds`, and a reconnect ladder (1, 2, 4, 8, 16, then `maxBackoff`)
/// that resets only after the line has been open `stableSeconds`. Every
/// failure closes the line and climbs the ladder; `wanted = false` closes it
/// and forgets the ladder.
///
/// **Nothing here seals or opens a frame or holds a key.** The socket carries
/// text it never reads; `RelayChannel` seals, opens and counts on both sides
/// of it. This is also the **only** phone file that builds a socket address,
/// and it builds `wss://` alone — a base with any other scheme is refused
/// with nil and no line is opened.
@MainActor
final class RelaySocket {
    enum State: Equatable {
        case off, connecting, open

        /// The word the profile draws; empty for a line nobody wants.
        var word: String {
            switch self {
            case .off: return ""
            case .connecting: return "connecting"
            case .open: return "open"
            }
        }
    }

    enum SocketError: Error {
        case closed
    }

    static let pingSeconds: TimeInterval = 20
    static let firstBackoff: TimeInterval = 1
    static let maxBackoff: TimeInterval = 30
    static let stableSeconds: TimeInterval = 30
    /// Not open within this is a failed line.
    static let openLimit = AwayRules.openLimit
    /// A question's ping unanswered this long moves the questions.
    static let pongLimit = AwayRules.pongLimit

    let base: String
    let channel: String
    /// The relay's pass for this channel (`RelayPass.swift`), 32 bytes, empty
    /// when none is held yet. The relay turns an upgrade without a fresh tag
    /// away, so with none the line stays `.off` rather than knock; a pass
    /// learned later (a home check-in) brings a wanted line up at once.
    var pass: Data {
        didSet {
            if wanted, task == nil, !pass.isEmpty, oldValue != pass { connect() }
        }
    }

    private(set) var state: State = .off {
        didSet { if state != oldValue { onState?(state) } }
    }
    var isOpen: Bool { state == .open }
    /// Whether the Mac is on the other side of the line right now — the
    /// relay's own `peer:1` / `peer:0` words (plaintext, never sealed),
    /// read here and never handed to `onText`. False on open, reset on
    /// close: a request down a line with no peer would only sit out its
    /// deadline, so the channel takes the socket lane only while this is
    /// true.
    private(set) var peerPresent = false {
        didSet { if peerPresent != oldValue { onPeer?(peerPresent) } }
    }
    /// Every text frame the line carries, in arrival order, on the main
    /// actor — the relay's `peer:` words excepted.
    var onText: ((String) -> Void)?
    /// Every change of `peerPresent`, on the main actor.
    var onPeer: ((Bool) -> Void)?
    /// Every transition, on the main actor.
    var onState: ((State) -> Void)?
    /// Whether the line should be up. Setting it connects or closes.
    var wanted = false {
        didSet {
            guard wanted != oldValue else { return }
            if wanted { connect() } else { close() }
        }
    }

    /// A question's ping went unanswered `pongLimit`: what waits on the line
    /// is asked in the mailbox. The line itself stays.
    var onSilent: (() -> Void)?
    private let world: LinkWorld
    private var task: LinkLine?
    /// Stepped on every connect and teardown so a late callback from a
    /// dead line is ignored.
    private var generation = 0
    private var backoff: TimeInterval = RelaySocket.firstBackoff
    private var openedAt: Date?
    /// Whether this line has read the relay's `peer:` word yet.
    private var heardPeer = false
    private var reconnect: Task<Void, Never>?
    private var pinger: Task<Void, Never>?
    private var opening: Task<Void, Never>?
    /// The oldest ping still unanswered, and when anything was last heard.
    private var pingSent: Date?
    private var lastHeard = Date.distantPast
    private var pongWatch: Task<Void, Never>?
    private var silenceWatch: Task<Void, Never>?

    init(base: String, channel: String, pass: Data = Data(), world: LinkWorld? = nil) {
        self.base = base
        self.channel = channel
        self.pass = pass
        self.world = world ?? .live
    }

    /// The addresses a home answer may hand this phone: `wss`, a host that is
    /// not this device, no user name or password, at most 512 characters.
    static func accepts(_ address: String) -> Bool {
        // `url(base:channel:)` holds the one scheme rule.
        guard address.count <= 512,
              !address.contains(where: \.isWhitespace),
              url(base: address, channel: "") != nil,
              let parts = URLComponents(string: address),
              parts.user == nil, parts.password == nil,
              let host = parts.host?.lowercased(), !host.isEmpty else { return false }
        let bare = host.trimmingCharacters(in: CharacterSet(charactersIn: "[]."))
        return !(bare == "localhost" || bare.hasSuffix(".localhost")
                 || bare.hasPrefix("127.") || bare == "::1" || bare == "::"
                 || bare == "0.0.0.0")
    }

    /// The network moved: this line is on the old one. Closed, the ladder
    /// forgotten, and reopened if wanted.
    func networkChanged() {
        reconnect?.cancel()
        reconnect = nil
        teardown()
        backoff = Self.firstBackoff
        state = .off
        if wanted { connect() }
    }

    /// Sent with every question. No pong within `pongLimit` moves the
    /// questions; nothing heard at all for `socketDeadline` with a ping
    /// unanswered closes the line. A large picture can hold a pong back, so
    /// one missed pong alone never closes it.
    func probe() {
        guard let task, state == .open else { return }
        let gen = generation
        let sent = world.now()
        if pingSent == nil { pingSent = sent }
        task.ping { [weak self] ok in
            guard let self, gen == self.generation else { return }
            if ok {
                self.pingSent = nil
                self.lastHeard = self.world.now()
                self.stopWatching()
            } else {
                self.failed(gen)
            }
        }
        // One watch each: a later question never pushes a running limit
        // back, and one asked after it fired gets the whole limit.
        let world = self.world
        if pongWatch == nil {
            pongWatch = Task { [weak self] in
                try? await world.sleep(Self.pongLimit)
                guard !Task.isCancelled, let self, gen == self.generation,
                      self.pingSent != nil else { return }
                self.pongWatch = nil
                self.onSilent?()
            }
        }
        if silenceWatch == nil {
            silenceWatch = Task { [weak self] in
                while !Task.isCancelled {
                    try? await world.sleep(1)
                    guard !Task.isCancelled, let self, gen == self.generation,
                          let asked = self.pingSent else { return }
                    let quiet = world.now().timeIntervalSince(max(asked, self.lastHeard))
                    if quiet >= RelayChannel.socketDeadline {
                        self.failed(gen)
                        return
                    }
                }
            }
        }
    }

    private func stopWatching() {
        pongWatch?.cancel()
        pongWatch = nil
        silenceWatch?.cancel()
        silenceWatch = nil
    }

    /// The upgrade request, signed afresh for this attempt: the URL plus
    /// `X-Dark-Army-Pass`. Nil for a bad base or no pass.
    static func request(base: String, channel: String, pass: Data,
                        now: Date = Date()) -> URLRequest? {
        guard !pass.isEmpty, let url = url(base: base, channel: channel) else { return nil }
        var request = URLRequest(url: url)
        request.setValue(
            RelayPass.header(pass: pass, lane: "ws", verb: "GET",
                             channel: channel, target: "phone", now: now),
            forHTTPHeaderField: RelayPass.headerName)
        return request
    }

    /// The one socket address this app builds: `wss://<host>[/path]/ws?ch=…&side=phone`.
    /// Any other scheme, or a base with no host, is nil.
    static func url(base: String, channel: String) -> URL? {
        let trimmed = base.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: trimmed),
              components.scheme == "wss",
              let host = components.host, !host.isEmpty else { return nil }
        var path = components.path
        while path.hasSuffix("/") { path.removeLast() }
        components.path = path.hasSuffix("/ws") ? path : path + "/ws"
        components.queryItems = [
            URLQueryItem(name: "ch", value: channel),
            URLQueryItem(name: "side", value: "phone"),
        ]
        return components.url
    }

    /// The relay's control word, or nil for anything else: `peer:1` is the
    /// other side arriving (true), `peer:0` leaving (false). Whitespace
    /// around the word is tolerated; any other `peer:` text is neither.
    static func peerWord(_ text: String) -> Bool? {
        switch text.trimmingCharacters(in: .whitespacesAndNewlines) {
        case "peer:1": return true
        case "peer:0": return false
        default: return nil
        }
    }

    /// How long a request made while the line is still coming up waits for
    /// it (open **and** the Mac on it) before going the mailbox way. A wake
    /// opens the socket and fires its first request in the same breath; the
    /// socket answers in tens of milliseconds once up, the mailbox in
    /// seconds, so a short wait here is the faster road.
    static let readyGrace: TimeInterval = 1.5
    /// A line that opened without the Mac's `peer:1` is given this long for
    /// the word to arrive: the relay sends it to an arriving side straight
    /// after the upgrade when the Mac is already on.
    static let peerGrace: TimeInterval = 0.4

    /// Whether the line is worth waiting for right now: a connect actually
    /// in flight, or just opened with no `peer:` word read yet. The reconnect
    /// ladder's sleep is `.connecting` too but holds no task — nothing is
    /// coming, so nothing waits on it; and a `peer:0` read on arrival ends
    /// the grace at once (bug audit, 25 Sep 2026).
    var comingUp: Bool {
        guard wanted else { return false }
        if state == .connecting { return task != nil }
        if state == .open, !peerPresent, !heardPeer, let openedAt,
           world.now().timeIntervalSince(openedAt) < RelaySocket.peerGrace { return true }
        return false
    }

    /// Wait, up to `within`, for the line to be open with the Mac on it.
    /// True the moment it is; false once it cannot be (closed, off, open
    /// with nobody there) or the time is up.
    func ready(within: TimeInterval) async -> Bool {
        let deadline = world.now().addingTimeInterval(within)
        while true {
            if isOpen && peerPresent { return true }
            guard comingUp, world.now() < deadline else { return false }
            try? await world.sleep(0.025)
            if Task.isCancelled { return false }
        }
    }

    /// The wait after `current`: doubled, capped at `maxBackoff`.
    static func nextBackoff(after current: TimeInterval) -> TimeInterval {
        min(maxBackoff, max(firstBackoff, current) * 2)
    }

    /// The ladder's first `steps` waits, for the table: 1, 2, 4, 8, 16, 30, 30, …
    static func ladder(steps: Int) -> [TimeInterval] {
        var out: [TimeInterval] = []
        var wait = firstBackoff
        for _ in 0..<max(0, steps) {
            out.append(wait)
            wait = nextBackoff(after: wait)
        }
        return out
    }

    /// One text frame down the line. Throws when the line is not open.
    func send(_ text: String) async throws {
        guard let task, state == .open else { throw SocketError.closed }
        try await task.send(text)
    }

    // MARK: - The line

    private func connect() {
        reconnect?.cancel()
        reconnect = nil
        guard wanted, task == nil else { return }
        // A base that is not `wss://` never opens, and neither does a line
        // with no pass (the relay would only refuse it): off, and it stays
        // off until the base is fixed or a pass arrives.
        guard let request = Self.request(base: base, channel: channel, pass: pass) else {
            state = .off
            return
        }
        generation += 1
        let gen = generation
        state = .connecting
        openedAt = nil
        let socket = world.line(request)
        task = socket
        socket.resume()
        receiveLoop(socket, generation: gen)
        socket.ping { [weak self] ok in
            guard let self, gen == self.generation else { return }
            if ok { self.markOpen(gen) } else { self.failed(gen) }
        }
        let world = self.world
        opening?.cancel()
        opening = Task { [weak self] in
            try? await world.sleep(Self.openLimit)
            guard !Task.isCancelled, let self, gen == self.generation,
                  self.state != .open else { return }
            self.failed(gen)
        }
    }

    private func receiveLoop(_ socket: LinkLine, generation gen: Int) {
        socket.receive { [weak self] result in
            guard let self, gen == self.generation else { return }
            switch result {
            case .success(let message):
                self.markOpen(gen)
                self.lastHeard = self.world.now()
                if let text = message {
                    if let present = Self.peerWord(text) {
                        self.heardPeer = true
                        self.peerPresent = present
                    } else if !text.hasPrefix("peer:") {
                        self.onText?(text)
                    }
                }
                self.receiveLoop(socket, generation: gen)
            case .failure:
                self.failed(gen)
            }
        }
    }

    private func markOpen(_ gen: Int) {
        guard gen == generation, state != .open else { return }
        openedAt = world.now()
        opening?.cancel()
        state = .open
        startPinger(gen)
    }

    private func startPinger(_ gen: Int) {
        pinger?.cancel()
        let world = self.world
        pinger = Task { [weak self] in
            while !Task.isCancelled {
                try? await world.sleep(Self.pingSeconds)
                guard !Task.isCancelled, let self, gen == self.generation,
                      let task = self.task else { return }
                task.ping { [weak self] ok in
                    guard !ok else { return }
                    self?.failed(gen)
                }
            }
        }
    }

    /// A failure on the live line: closed, and reopened on the ladder while
    /// still wanted. A line that was up `stableSeconds` starts the ladder
    /// over; one that dropped sooner climbs it.
    private func failed(_ gen: Int) {
        guard gen == generation else { return }
        let stable = openedAt.map {
            world.now().timeIntervalSince($0) >= Self.stableSeconds
        } ?? false
        teardown()
        if stable { backoff = Self.firstBackoff }
        guard wanted else {
            state = .off
            return
        }
        state = .connecting
        let wait = backoff
        backoff = Self.nextBackoff(after: backoff)
        let world = self.world
        reconnect = Task { [weak self] in
            try? await world.sleep(wait)
            guard !Task.isCancelled else { return }
            self?.connect()
        }
    }

    private func close() {
        reconnect?.cancel()
        reconnect = nil
        teardown()
        backoff = Self.firstBackoff
        state = .off
    }

    private func teardown() {
        generation += 1
        pinger?.cancel()
        pinger = nil
        opening?.cancel()
        stopWatching()
        pingSent = nil
        task?.cancel()
        task = nil
        openedAt = nil
        heardPeer = false
        peerPresent = false
    }
}
