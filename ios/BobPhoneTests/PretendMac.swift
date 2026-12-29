import XCTest
@testable import BobPhone

/// A pretend Mac, mailbox, home address, live line and clock: the rules the
/// real ones keep (`relay_client._next_gap`, `relay/api/box.js`, the sealed
/// envelope), with time moved by hand so a slow opening is repeated and
/// measured without a phone in hand. The clock moves only to the next
/// waiting sleep, once the main actor has been idle and no answer is still
/// being unpacked off it.
@MainActor
final class PretendMac {
    enum Home { case silent, reachable, foreign, down, refusing }
    enum Line { case up, neverOpens, noMac, silent }

    /// The connector's slowest pace, `relay_client.IDLE_GAP_MAX`.
    static let restingGap: TimeInterval = 30
    static let activeWindow: TimeInterval = 600
    static let holdSeconds: TimeInterval = 20
    static let tick: TimeInterval = 2
    static let socketAddress = "wss://sock.test"
    static let pass = String(repeating: "ab", count: 32)

    let relayKey: Data
    let homeKey: Data
    let token = "pretend-" + UUID().uuidString

    var now = Date()
    var home: Home = .silent
    var line: Line = .up
    var lineDelay: TimeInterval = 0.3
    var linesMade = 0
    /// Seconds the Mac takes over one frame, after picking it up.
    var work: TimeInterval = 0.5
    var internet = true
    var asleep = false
    /// The Mac's address for the live line, handed out on a home `state`.
    var offersSocket = false
    /// The next this-many mailbox GETs fail; an orphaned one also keeps
    /// popping and drops the answer it takes.
    var cutGets = 0
    var cutLeavesOrphan = false
    /// Answers popped and thrown away.
    var dropAnswers = 0
    var slowBody: TimeInterval = 0
    /// Seconds a mailbox POST takes to be taken.
    var postDelay: TimeInterval = 0
    /// The next this-many mailbox POSTs are answered `failStatus`.
    var failPosts = 0
    var failStatus = 429
    /// When each mailbox POST left the phone.
    private(set) var postTimes: [Date] = []
    /// One read kind made to answer as set: nothing at all, or this status
    /// and body. A kind not named answers as usual.
    enum Read { case silent, answer(status: Int, body: String) }
    var reads: [String: Read] = [:]
    /// One read kind answered at the home address by a plain, unsealed
    /// HTTP answer: anybody's, not the Mac's.
    var homePlain: [String: (status: Int, body: String)] = [:]
    /// What `.refusing` answers every home knock with: a plain 403, as
    /// anybody on a network may, and this body.
    var refusalBody = #"{"error": "forbidden", "detail": "call this number"}"#
    /// The status inside a sealed home answer: a verb's own refusal.
    var homeStatus = 200
    /// Addresses that refuse whatever `home` says.
    var refusingHosts: Set<String> = []
    /// The board's markers on the `state` picture, as a JSON object's words.
    var board = ""

    /// Answer a press's frame but never deliver it.
    var losePressAnswers = false
    var reverseAnswers = false

    private(set) var lastFrameAt: Date?
    private(set) var macCtrFloor = 0
    private(set) var macSendCtr = 0
    private var homeCtrFloor = 0
    private var homeSendCtr = 0

    // Records.
    private(set) var framesSeen: [(at: Date, kind: String, road: String, ctr: Int)] = []
    private(set) var presses: [String: Int] = [:]
    private(set) var refusals = 0
    private(set) var posts = 0
    private(set) var gets = 0
    private(set) var getsOut = 0
    private(set) var mostGetsOut = 0
    private(set) var homeAsked = 0

    private var toPhone: [String] = []
    private var toMac: [String] = []
    private var pickupDue = false

    let defaults: UserDefaults
    var path = PathState(usable: true, link: .wifi, gateway: "gw-home")
    private var pathHandler: (@MainActor (PathState) -> Void)?

    init() {
        relayKey = Data((0..<32).map { _ in UInt8.random(in: 0...255) })
        homeKey = Data((0..<32).map { _ in UInt8.random(in: 0...255) })
        defaults = UserDefaults(suiteName: "pretend-" + UUID().uuidString)!
        MailboxLine.resetAll()
    }

    var mailbox: String { RelayTransport.channelId(key: relayKey) }

    var record: PairingRecord {
        PairingRecord(token: token, host: "10.0.0.2", hosts: ["10.0.0.2"], port: 19875,
                      deviceId: "dev", relayKey: relayKey.base64EncodedString(),
                      relayURL: "https://relay.test", relayWSURL: "", relayPass: Self.pass,
                      homeKey: homeKey.base64EncodedString())
    }

    var world: LinkWorld {
        LinkWorld(
            now: { [self] in self.now },
            sleep: { [self] in try await self.sleep($0) },
            mailbox: { [self] request, began in try await self.box(request, began) },
            home: { [self] in try await self.homeFetch($0) },
            line: { [self] _ in PretendLine(mac: self) },
            watchPath: { [self] handler in
                self.pathHandler = handler
                handler(self.path)
                return { [weak self] in self?.pathHandler = nil }
            },
            defaults: defaults,
            unpack: { [self] in await self.unpack($0) })
    }

    func changeNetwork(_ next: PathState) {
        path = next
        pathHandler?(next)
    }

    /// A channel of its own on this mailbox, as `backgroundRefresh` builds.
    func channel(sendCtr: Int = 0) -> RelayChannel {
        RelayChannel(key: relayKey, base: "https://relay.test", sendCtr: sendCtr,
                     recvCtr: 0, pass: RelayPass.bytes(fromHex: Self.pass), world: world)
    }

    // MARK: - The clock

    private var sleepers: [Int: (at: Date, resume: CheckedContinuation<Void, Error>)] = [:]
    private var nextSleeper = 0
    private(set) var activity = 0

    func sleep(_ seconds: TimeInterval) async throws {
        try Task.checkCancellation()
        nextSleeper += 1
        let id = nextSleeper
        try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
                activity += 1
                sleepers[id] = (now.addingTimeInterval(max(0, seconds)), c)
            }
        } onCancel: {
            Task { @MainActor [weak self] in
                self?.sleepers.removeValue(forKey: id)?.resume.resume(throwing: CancellationError())
            }
        }
    }

    /// Pictures being unpacked off the main actor: work the main actor's
    /// own quiet does not show.
    private var unpacking = 0
    /// Real seconds one picture takes to unpack, as on a busy Mac.
    var slowUnpack: TimeInterval = 0

    private func unpack(_ body: Data) async -> StateFrame {
        unpacking += 1
        activity += 1
        defer {
            unpacking -= 1
            activity += 1
        }
        let slow = slowUnpack
        if slow > 0 {
            await Task.detached { Thread.sleep(forTimeInterval: slow) }.value
        }
        return await StateFrame.offMain(body)
    }

    private func settle() async {
        var last = -1
        for _ in 0..<60 {
            for _ in 0..<20 { await Task.yield() }
            try? await Task.sleep(nanoseconds: 3_000_000)
            // Never move the clock past a picture still being unpacked.
            let giveUp = Date().addingTimeInterval(10)
            while unpacking > 0, Date() < giveUp {
                try? await Task.sleep(nanoseconds: 1_000_000)
            }
            if activity == last { return }
            last = activity
        }
    }

    /// Move the clock until `done`, at most `limit` seconds. The seconds it
    /// took, or nil when the limit passed.
    @discardableResult
    func run(_ limit: TimeInterval, until done: @MainActor () -> Bool = { false }) async -> TimeInterval? {
        let start = now
        let end = start.addingTimeInterval(limit)
        while true {
            await settle()
            if done() { return now.timeIntervalSince(start) }
            guard let next = sleepers.values.map(\.at).min(), next <= end else {
                now = end
                return nil
            }
            now = max(now, next)
            for (id, s) in sleepers.filter({ $0.value.at <= now }).sorted(by: { $0.key < $1.key }) {
                sleepers[id] = nil
                activity += 1
                s.resume.resume()
            }
        }
    }

    // MARK: - The mailbox

    private var waiters: [Int: CheckedContinuation<(Data, URLResponse), Error>] = [:]
    private var nextWaiter = 0

    private func response(_ url: URL, _ code: Int) -> URLResponse {
        HTTPURLResponse(url: url, statusCode: code, httpVersion: "HTTP/1.1", headerFields: [:])!
    }

    private func box(_ request: URLRequest,
                     _ began: @escaping @MainActor () -> Void) async throws -> (Data, URLResponse) {
        activity += 1
        let url = request.url!
        guard internet else { throw URLError(.notConnectedToInternet) }
        if request.httpMethod == "POST" {
            postTimes.append(now)
            if failPosts > 0 {
                failPosts -= 1
                return (Data(), response(url, failStatus))
            }
            if postDelay > 0 { try await sleep(postDelay) }
            posts += 1
            toMac.append(String(data: request.httpBody ?? Data(), encoding: .utf8) ?? "")
            schedulePickup()
            return (Data(), response(url, 200))
        }
        gets += 1
        getsOut += 1
        mostGetsOut = max(mostGetsOut, getsOut)
        defer { getsOut -= 1 }
        if cutGets > 0 {
            cutGets -= 1
            if cutLeavesOrphan { hold(url, waiter: nil, began: {}) }
            try await sleep(1)
            throw URLError(.networkConnectionLost)
        }
        nextWaiter += 1
        let id = nextWaiter
        return try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { c in
                waiters[id] = c
                hold(url, waiter: id, began: began)
            }
        } onCancel: {
            Task { @MainActor [weak self] in
                self?.waiters.removeValue(forKey: id)?.resume(throwing: URLError(.cancelled))
            }
        }
    }

    /// `box.js`: a held GET ticks and pops, whether or not its caller is
    /// still there.
    private func hold(_ url: URL, waiter: Int?, began: @escaping @MainActor () -> Void) {
        Task { @MainActor in
            var waited: TimeInterval = 0
            while waited < Self.holdSeconds {
                if !toPhone.isEmpty {
                    let wire = toPhone.removeFirst()
                    guard let waiter, let c = waiters.removeValue(forKey: waiter) else { return }
                    if dropAnswers > 0 {
                        dropAnswers -= 1
                        c.resume(returning: (Data(), response(url, 204)))
                        return
                    }
                    began()
                    if slowBody > 0 { try? await sleep(slowBody) }
                    c.resume(returning: (Data(wire.utf8), response(url, 200)))
                    return
                }
                try? await sleep(Self.tick)
                waited += Self.tick
            }
            if let waiter, let c = waiters.removeValue(forKey: waiter) {
                c.resume(returning: (Data(), response(url, 204)))
            }
        }
    }

    // MARK: - The Mac

    var quick: Bool { lastFrameAt.map { now.timeIntervalSince($0) <= Self.activeWindow } ?? false }

    /// Another of this phone's frames took the Mac's number far ahead.
    func raiseFloor(to number: Int) { macCtrFloor = number }

    /// The Mac has been left alone.
    func forget() { lastFrameAt = nil }

    /// The Mac heard from this phone lately.
    func heard(secondsAgo: TimeInterval = 5) { lastFrameAt = now.addingTimeInterval(-secondsAgo) }

    private func schedulePickup() {
        guard !pickupDue else { return }
        pickupDue = true
        let gap = quick ? Self.tick : Self.restingGap
        Task { @MainActor in
            try? await sleep(gap)
            while asleep { try? await sleep(1) }
            pickupDue = false
            let taken = toMac
            toMac = []
            var replies: [@MainActor () -> String?] = []
            for wire in taken {
                try? await sleep(work)
                guard let reply = answer(wire, road: "box") else { continue }
                // Sealed as each is ready, unless the Mac finishes them in
                // the other order: the numbering follows the sending.
                if reverseAnswers { replies.append(reply) } else { deliver(reply) }
            }
            replies.reversed().forEach(deliver)
        }
    }

    private func deliver(_ reply: @MainActor () -> String?) {
        if let wire = reply() { toPhone.append(wire) }
    }

    /// The sealed answer to one frame, or nil when there is nothing to say.
    private func answer(_ wire: String, road: String) -> (@MainActor () -> String?)? {
        let (frame, _) = RelayTransport.open(key: relayKey, direction: .phoneToMac,
                                             wire: wire, lastCtr: -1)
        guard let frame else { return nil }
        let ctr = frame["ctr"] as? Int ?? 0
        let id = frame["id"] as? String ?? ""
        let kind = frame["kind"] as? String ?? ""
        let body = frame["body"] as? [String: Any] ?? [:]
        framesSeen.append((now, kind, road, ctr))
        guard ctr > macCtrFloor else {
            refusals += 1
            let expected = macCtrFloor + 1
            return { [self] in
                self.seal(kind: "err", body: ["re": "", "ctr_expected": expected,
                                              "error": "stale counter", "status": 409])
            }
        }
        macCtrFloor = ctr
        lastFrameAt = now
        if kind == "action" {
            let mark = body["command_token"] as? String ?? id
            presses[mark, default: 0] += 1
            if losePressAnswers { return nil }
        }
        if let read = reads[kind] {
            guard case .answer(let status, let body) = read else { return nil }
            return { [self] in
                self.seal(kind: "reply", body: ["re": id, "status": status,
                                                "content_type": "application/json",
                                                "body": body])
            }
        }
        return { [self] in
            self.seal(kind: "reply", body: ["re": id, "status": 200,
                                            "content_type": "application/json",
                                            "body": self.answerBody(kind)])
        }
    }

    private func seal(kind: String, body: [String: Any]) -> String? {
        macSendCtr += 1
        return RelayTransport.seal(key: relayKey, direction: .macToPhone, ctr: macSendCtr,
                                   kind: kind, body: body)
    }

    private var generation = 0
    private func answerBody(_ kind: String) -> String {
        guard kind == "state" else { return #"{"events": []}"# }
        generation += 1
        let marks = board.isEmpty ? "" : #", "board": \#(board)"#
        return #"{"generated_at": \#(Int(now.timeIntervalSince1970) + generation), "state_digest": "d\#(generation)", "usage": {"limits": {"bars": []}}\#(marks)}"#
    }

    // MARK: - The home address

    private func homeFetch(_ request: URLRequest) async throws -> (Data, URLResponse) {
        activity += 1
        homeAsked += 1
        let url = request.url!
        switch refusingHosts.contains(url.host ?? "") ? .refusing : home {
        case .silent:
            try await sleep(request.timeoutInterval)
            throw URLError(.timedOut)
        case .down:
            throw URLError(.cannotConnectToHost)
        case .foreign:
            return (Data("<html>Welcome to the hotel</html>".utf8), response(url, 200))
        case .refusing:
            try await sleep(0.05)
            return (Data(refusalBody.utf8), response(url, 403))
        case .reachable:
            try await sleep(0.05)
            let wire = String(data: request.httpBody ?? Data(), encoding: .utf8) ?? ""
            let (frame, _) = RelayTransport.open(key: homeKey, direction: .phoneToMac,
                                                 wire: wire, lastCtr: -1, ns: .home)
            guard let frame else { return (Data(), response(url, 403)) }
            let ctr = frame["ctr"] as? Int ?? 0
            let kind = frame["kind"] as? String ?? ""
            framesSeen.append((now, kind, "home", ctr))
            homeCtrFloor = max(homeCtrFloor, ctr)
            if let plain = homePlain[kind] {
                return (Data(plain.body.utf8), response(url, plain.status))
            }
            var envelope: [String: Any] = ["re": frame["id"] as? String ?? "",
                                           "status": homeStatus,
                                           "content_type": "application/json",
                                           "body": answerBody(kind)]
            if kind == "state", offersSocket { envelope["relay_ws_url"] = Self.socketAddress }
            homeSendCtr += 1
            let reply = RelayTransport.seal(key: homeKey, direction: .macToPhone,
                                            ctr: homeSendCtr, kind: "reply",
                                            body: envelope, ns: .home) ?? ""
            return (Data(reply.utf8), response(url, 200))
        }
    }

    // MARK: - The live line

    fileprivate func lineFrame(_ wire: String, _ deliver: @escaping @MainActor (String) -> Void) {
        Task { @MainActor in
            try? await sleep(lineDelay)
            guard line == .up, !asleep, let reply = answer(wire, road: "line")?() else { return }
            deliver(reply)
        }
    }
}

/// One held line.
@MainActor
final class PretendLine: LinkLine {
    private let mac: PretendMac
    private var handler: (@MainActor (Result<String?, Error>) -> Void)?
    private var queued: [String] = []
    private var pings: [@MainActor (Bool) -> Void] = []
    private var open = false
    private var closed = false

    init(mac: PretendMac) {
        self.mac = mac
        mac.linesMade += 1
    }

    func resume() {
        guard mac.line != .neverOpens else { return }
        Task { @MainActor in
            try? await mac.sleep(0.3)
            guard !closed, mac.internet else { return }
            open = true
            // The relay's `peer:` word wakes the Mac's mailbox too.
            if mac.line == .up { mac.heard() }
            pings.forEach { $0(true) }
            pings = []
            deliver(mac.line == .noMac ? "peer:0" : "peer:1")
        }
    }

    func send(_ text: String) async throws {
        guard open, !closed else { throw URLError(.networkConnectionLost) }
        mac.lineFrame(text) { [weak self] reply in self?.deliver(reply) }
    }

    func receive(_ done: @escaping @MainActor (Result<String?, Error>) -> Void) {
        if queued.isEmpty { handler = done } else { done(.success(queued.removeFirst())) }
    }

    func ping(_ done: @escaping @MainActor (Bool) -> Void) {
        guard open else { pings.append(done); return }
        if mac.line == .silent { return }
        Task { @MainActor in
            try? await mac.sleep(0.1)
            if !closed, mac.internet { done(true) }
        }
    }

    func cancel() {
        closed = true
        handler = nil
    }

    private func deliver(_ text: String) {
        guard !closed else { return }
        if let handler {
            self.handler = nil
            handler(.success(text))
        } else {
            queued.append(text)
        }
    }
}
