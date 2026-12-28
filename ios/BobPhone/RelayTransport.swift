import Compression
import CryptoKit
import Foundation

/// The phone's half of the sealed-envelope protocol — the byte-for-byte
/// mirror of the Mac's `relay.py`, pinned by `test_phone_remote.py`.
///
/// Frames are ChaCha20-Poly1305 over raw-DEFLATE JSON; the AAD binds
/// version, channel and direction; a per-direction monotonic counter refuses
/// replays; the wire is `base64(nonce ‖ ciphertext‖tag)` — CryptoKit's own
/// combined-box layout. The relay never holds anything this file did not
/// seal first, and only `https` addresses are ever built here.
enum RelayDirection: String {
    case phoneToMac = "p2m"
    case macToPhone = "m2p"
}

/// The four byte strings one sealed path is derived and bound with —
/// `relay.Namespace` on the Mac. Two exist and they must never be merged:
/// a home frame sealed under the relay's strings would open on the mailbox
/// path, and the other way round. `.relay` is built from the four pinned
/// literals below; `.home` is the home door's own family.
struct SealNamespace {
    let infoChannelId: Data
    let infoPhoneToMac: Data
    let infoMacToPhone: Data
    let aadPrefix: Data

    static let relay = SealNamespace(
        infoChannelId: RelayTransport.infoChannelId,
        infoPhoneToMac: RelayTransport.infoPhoneToMac,
        infoMacToPhone: RelayTransport.infoMacToPhone,
        aadPrefix: RelayTransport.aadPrefix)

    static let home = SealNamespace(
        infoChannelId: Data("bob-home v1 channel-id".utf8),
        infoPhoneToMac: Data("bob-home v1 p2m".utf8),
        infoMacToPhone: Data("bob-home v1 m2p".utf8),
        aadPrefix: Data("bob-home v1|".utf8))
}

enum RelayTransport {
    /// The cross-platform contract. `relay.py` carries the same bytes.
    static let infoChannelId = Data("bob-relay v1 channel-id".utf8)
    static let infoPhoneToMac = Data("bob-relay v1 p2m".utf8)
    static let infoMacToPhone = Data("bob-relay v1 m2p".utf8)
    static let aadPrefix = Data("bob-relay v1|".utf8)

    static let skewSeconds: TimeInterval = 300
    static let frameMaxBytes = 900_000

    /// HKDF-SHA256 with an **empty salt** — the RFC 5869 default, matching
    /// `cryptography`'s `salt=None` on the Mac.
    private static func derive(_ key: Data, info: Data) -> SymmetricKey {
        HKDF<SHA256>.deriveKey(
            inputKeyMaterial: SymmetricKey(data: key),
            salt: Data(),
            info: info,
            outputByteCount: 32)
    }

    /// The mailbox address for this key: 16 derived bytes as 32 hex chars.
    /// Deliberately not a credential — it buys ciphertext and DoS only.
    static func channelId(key: Data, ns: SealNamespace = .relay) -> String {
        let derived = derive(key, info: ns.infoChannelId)
            .withUnsafeBytes { Data($0) }
        return derived.prefix(16).map { String(format: "%02x", $0) }.joined()
    }

    static func directionKey(key: Data, direction: RelayDirection,
                             ns: SealNamespace = .relay) -> SymmetricKey {
        derive(key, info: direction == .phoneToMac
            ? ns.infoPhoneToMac : ns.infoMacToPhone)
    }

    private static func aad(key: Data, direction: RelayDirection,
                            ns: SealNamespace) -> Data {
        ns.aadPrefix + Data(channelId(key: key, ns: ns).utf8) + Data("|".utf8)
            + Data(direction.rawValue.utf8)
    }

    /// The blob AAD: the frame AAD plus `|blob|<frame id>`, so a sealed
    /// upload body is bound to exactly one header frame.
    private static func blobAAD(key: Data, direction: RelayDirection,
                                frameId: String, ns: SealNamespace) -> Data {
        aad(key: key, direction: direction, ns: ns) + Data("|blob|".utf8)
            + Data(frameId.utf8)
    }

    // MARK: - Seal / open

    static func seal(key: Data, direction: RelayDirection, ctr: Int,
                     kind: String, body: [String: Any],
                     frameId: String = UUID().uuidString,
                     ns: SealNamespace = .relay) -> String? {
        let frame: [String: Any] = [
            "v": 1,
            "ctr": ctr,
            "ts": Date().timeIntervalSince1970,
            "id": frameId,
            "kind": kind,
            "body": body,
        ]
        guard let json = try? JSONSerialization.data(withJSONObject: frame),
              let squeezed = deflate(json) else { return nil }
        guard let box = try? ChaChaPoly.seal(
            squeezed,
            using: directionKey(key: key, direction: direction, ns: ns),
            authenticating: aad(key: key, direction: direction, ns: ns)) else {
            return nil
        }
        return box.combined.base64EncodedString()
    }

    /// A raw sealed body — `nonce ‖ ciphertext ‖ tag`, no base64 and no
    /// deflate — for the one route whose payload is a file rather than
    /// JSON. `relay.seal_blob` on the Mac; the AAD carries the header
    /// frame's id, so two uploads in flight cannot swap bodies.
    static func sealBlob(key: Data, direction: RelayDirection, frameId: String,
                         data: Data, ns: SealNamespace = .home) -> Data? {
        guard let box = try? ChaChaPoly.seal(
            data,
            using: directionKey(key: key, direction: direction, ns: ns),
            authenticating: blobAAD(key: key, direction: direction,
                                    frameId: frameId, ns: ns)) else {
            return nil
        }
        return box.combined
    }

    /// The plaintext of a `sealBlob` body, or nil on any refusal — wrong
    /// key, wrong direction, wrong frame id, or bytes that are not a blob at
    /// all. `relay.open_blob`'s mirror; there is no counter here, the id
    /// carries the position (the terminal stream binds `stream|dir|n`).
    static func openBlob(key: Data, direction: RelayDirection, frameId: String,
                         raw: Data, ns: SealNamespace = .home) -> Data? {
        guard raw.count >= 28,
              let box = try? ChaChaPoly.SealedBox(combined: raw),
              let plain = try? ChaChaPoly.open(
                box,
                using: directionKey(key: key, direction: direction, ns: ns),
                authenticating: blobAAD(key: key, direction: direction,
                                        frameId: frameId, ns: ns)) else {
            return nil
        }
        return plain
    }

    /// `(frame, refusal)` — the frame dict and `""`, or nil and a code. The
    /// codes match `relay.py`'s: oversize, seal, shape, ctr, ts.
    static func open(key: Data, direction: RelayDirection, wire: String,
                     lastCtr: Int,
                     ns: SealNamespace = .relay) -> ([String: Any]?, String) {
        guard wire.count <= frameMaxBytes else { return (nil, "oversize") }
        guard let raw = Data(base64Encoded: wire), raw.count >= 28 else {
            return (nil, "seal")
        }
        guard let box = try? ChaChaPoly.SealedBox(combined: raw),
              let squeezed = try? ChaChaPoly.open(
                box,
                using: directionKey(key: key, direction: direction, ns: ns),
                authenticating: aad(key: key, direction: direction, ns: ns)) else {
            return (nil, "seal")
        }
        guard let json = inflate(squeezed, cap: frameMaxBytes) else {
            return (nil, "oversize")
        }
        guard let frame = (try? JSONSerialization.jsonObject(with: json))
                as? [String: Any],
              (frame["v"] as? Int) == 1,
              let ctr = frame["ctr"] as? Int,
              let ts = (frame["ts"] as? Double)
                ?? (frame["ts"] as? NSNumber)?.doubleValue else {
            return (nil, "shape")
        }
        guard ctr > lastCtr else { return (nil, "ctr") }
        guard abs(ts - Date().timeIntervalSince1970) <= skewSeconds else {
            return (nil, "ts")
        }
        return (frame, "")
    }

    // MARK: - Raw DEFLATE

    /// `COMPRESSION_ZLIB` is raw DEFLATE despite its name — no zlib header,
    /// no adler32 — which is exactly the dialect the Mac's `relay.py` speaks
    /// (`wbits=-15`). Do not "fix" either side alone.
    static func deflate(_ data: Data) -> Data? {
        code(data, cap: data.count + 1024, encode: true)
    }

    static func inflate(_ data: Data, cap: Int) -> Data? {
        code(data, cap: cap, encode: false)
    }

    private static func code(_ data: Data, cap: Int, encode: Bool) -> Data? {
        guard !data.isEmpty else { return encode ? Data() : nil }
        let destination = UnsafeMutablePointer<UInt8>.allocate(capacity: cap)
        defer { destination.deallocate() }
        let written = data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) -> Int in
            guard let source = raw.bindMemory(to: UInt8.self).baseAddress else {
                return 0
            }
            if encode {
                return compression_encode_buffer(
                    destination, cap, source, data.count, nil, COMPRESSION_ZLIB)
            }
            return compression_decode_buffer(
                destination, cap, source, data.count, nil, COMPRESSION_ZLIB)
        }
        guard written > 0 else { return nil }
        // A decode that filled the whole cap may have been truncated — the
        // bounded-inflate refusal, matching the Mac's.
        if !encode && written >= cap { return nil }
        return Data(bytes: destination, count: written)
    }

    // MARK: - The mailbox

    /// Builds only `https` box URLs. A base with any other scheme is refused
    /// with nil — there is no plaintext remote path to fall back to.
    static func boxURL(base: String, channel: String, direction: String,
                       wait: Bool) -> URL? {
        let trimmed = base.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: trimmed),
              components.scheme == "https" else { return nil }
        components.path = components.path.hasSuffix("/api/box")
            ? components.path : components.path + "/api/box"
        components.queryItems = [
            URLQueryItem(name: "ch", value: channel),
            URLQueryItem(name: "dir", value: direction),
        ] + (wait ? [URLQueryItem(name: "wait", value: "1")] : [])
        return components.url
    }
}

/// One device's live channel: the key, the address, and both counters.
/// `PhoneClient` owns exactly one and persists the counters back into the
/// Keychain record (throttled there, not here). Its mailbox questions are
/// asked through `MailboxLine`; its live line is `RelaySocket`.
@MainActor
final class RelayChannel {
    let key: Data
    let base: String
    let world: LinkWorld
    /// The relay's pass for this channel (`RelayPass.swift`): 32 bytes, empty
    /// when none is held. Every mailbox request carries a fresh tag made from
    /// it; with none, a request returns `Trouble.noPass` and builds nothing.
    /// Set by the owner when a home check-in delivers it.
    var pass = Data() {
        didSet { socket?.pass = pass }
    }
    private(set) var sendCtr: Int
    private(set) var recvCtr: Int
    /// The stored number: `CounterReserve` keeps it ahead of `sendCtr`.
    private(set) var sendCeiling: Int
    /// Told the stored ceiling and the received number whenever either
    /// moves, so the owner can persist. A moved ceiling is told **before**
    /// the frame that needs it is sealed. Throttling the rest is the
    /// owner's job.
    var onCounters: ((Int, Int) -> Void)?
    /// Told once per check-in, after the mailbox has accepted the sealed
    /// frame — the moment "asking the relay" becomes "waiting for the Mac".
    /// The owner words it.
    var onSent: (() -> Void)?
    /// Told once per completed request — a `reply` or an `err` frame taken
    /// as this request's answer — with the trip's legs (`LinkTiming.swift`).
    /// A `ctr_expected` retry reports once, timed from the first POST; a
    /// cancelled or never-answered request reports nothing.
    var onTiming: ((LinkTimingSample) -> Void)?
    /// The socket lane (`RelaySocket.swift`), attached by `PhoneClient`
    /// when an address is held and nil otherwise. Every frame it carries is
    /// opened here, under the same key and the same counters as the
    /// mailbox's; the socket itself reads nothing.
    var socket: RelaySocket? {
        didSet {
            oldValue?.onText = nil
            oldValue?.onState = nil
            oldValue?.onSilent = nil
            oldValue?.wanted = false
            oldValue?.onPeer = nil
            if oldValue != nil { failEveryWaiter() }
            if let socket, !pass.isEmpty { socket.pass = pass }
            socket?.onText = { [weak self] text in self?.tookSocketFrame(text) }
            socket?.onState = { [weak self] state in self?.socketStateChanged(state) }
            socket?.onPeer = { [weak self] present in self?.socketPeerChanged(present) }
            socket?.onSilent = { [weak self] in self?.failEveryWaiter() }
        }
    }
    /// A `push` frame the Mac sent down the socket unasked: the reply
    /// envelope's `{status, content_type, body}` plus the frame's own `ts`,
    /// so the owner can say how old the picture was on arrival.
    var onPush: (([String: Any]) -> Void)?
    /// The socket's transitions, forwarded for the profile's word.
    var onSocketState: ((RelaySocket.State) -> Void)?
    /// A check-in that is not live yet: unanswered on the line after
    /// `AwayRules.lineHedge`, it is asked in the mailbox too.
    var hedgeCheckIn = false
    /// How long a request waits for its answer down the socket before the
    /// same request goes the mailbox way instead.
    static let socketDeadline: TimeInterval = 10
    /// Requests down the socket waiting for their `re`, by frame id.
    private var pendingSocket: [String: (ctr: Int, press: Bool,
                                         resume: CheckedContinuation<[String: Any]?, Never>)] = [:]
    /// Line frames whose question has since gone to the mailbox as well.
    private var onBothRoads: Set<String> = []
    /// Numbers this line carried that nobody waits on any more, yet whose
    /// refusal can still arrive.
    private var looseOnLine: Set<Int> = []
    /// Numbers being sent down the line, with no waiter registered yet.
    private var sendingOnLine: Set<Int> = []

    struct Answer {
        var status = 0
        var body = Data()
        var detail = ""
        /// Empty on success; otherwise the failure in words.
        var failure = ""
        /// A pass the Mac sent beside `timing` on a home `state` reply
        /// (64 hex, shape-checked, else empty): the one way an already-paired
        /// phone collects it. Set by `HomeChannel` alone.
        var relayPass = ""
        /// The live line's address, off the same sealed home envelope. Set
        /// by `HomeChannel` alone.
        var socketAddress = ""
        /// The Mac's own legs off the reply envelope's `timing` — `dwell`,
        /// `hold`, `open`, `run` away; `open`, `run` at home. Read
        /// tolerantly: an older Mac sends none and this stays empty.
        var macTiming: [String: Double] = [:]
        /// The phone's own stamps for the same trip.
        var legs = LinkLegs()
        /// Set by `HomeChannel` alone: something at the home address answered
        /// with a plain HTTP status rather than a sealed frame. It says
        /// nothing about who answered: anybody on the network can.
        var refusedAtTheDoor = false
        /// Set by `HomeChannel` alone: what answered at the home address did
        /// not prove it is the Mac — a 200 that does not open, or a plain
        /// status other than 421, a 403 with no goodbye included (a hotel
        /// proxy says "forbidden" too). The walk moves on and nothing is
        /// forgotten.
        var unverified = false
        /// Set by `HomeChannel` alone: the plain 403 carried the Mac's sealed
        /// goodbye. The one thing that ends a pairing without a press
        /// (`PhoneClient.forgetOnProof`).
        var goodbye: PairingGoodbye.Proof?
        /// The answer came down the live line.
        var viaLine = false
        /// The door answered **421 Misdirected Request**: this address is
        /// one of the Mac's VPN / tunnel addresses and the door does not
        /// serve there. The Mac is fine and so is the pairing — the walk
        /// skips this host, forgets nothing and never promotes it. Today's
        /// Mac closes such a knock silently (a transport error, which every
        /// walk already moves past); this rule is belt and braces for a
        /// daemon that one day answers with the status.
        var misdirected: Bool { refusedAtTheDoor && status == 421 }
    }

    /// The four away failures, told apart. One generic sentence for all of
    /// them is what made the last outage undiagnosable from the phone: it
    /// could not distinguish "this phone has no signal" from "the mailbox is
    /// rate-limited" from "the mailbox's storage is down" from "the mailbox
    /// is fine and the Mac has not picked up" — which is the one that
    /// actually happened. The Mac's own sealed refusals (the lease refusal
    /// among them) are never reworded here; they arrive inside an `err`
    /// frame and are shown verbatim.
    enum Trouble {
        static let noConnection =
            "Could not reach away access. Check this phone's internet."
        static let rateLimited =
            "The relay refused the request (rate-limited)."
        static let storageDown = "The relay's storage is unavailable."
        static let macSilent =
            "Your Mac did not answer through away access. "
            + "It may be asleep, shut or offline."
        /// The caller walked away — a background check-in that ran out of
        /// budget, or leaving. Nothing is wrong with the link, and nothing on
        /// screen is waiting on this sentence; it exists so an abandoned
        /// request returns a *failure* rather than a blank success.
        static let cutShort = "The check-in was cut short."
        /// The relay asks every request for a pass; these four say why one
        /// is not there or not taken.
        static let noPass =
            "This phone has no relay pass yet — open Dark Army once on home Wi-Fi."
        static let passRefused =
            "The relay refused this phone's pass — open Dark Army once on home Wi-Fi to refresh it."
        static let clockRefused =
            "The relay refused this phone's clock — check Date & Time in Settings."
        static let relayUnconfigured =
            "The relay has no push password set, so away access is off — see Relay address on your Mac."

        /// A 401 or 503 from the mailbox, worded by its body (`unauthorized`,
        /// `clock`, `unconfigured`); nil for anything else.
        static func forPassRefusal(code: Int, body: Data) -> String? {
            let word = String(data: body, encoding: .utf8)?
                .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            if code == 401 { return word == "clock" ? clockRefused : passRefused }
            if code == 503, word == "unconfigured" { return relayUnconfigured }
            return nil
        }

        static func unexpected(_ code: Int) -> String {
            "The relay answered unexpectedly (code \(code))."
        }

        /// What a non-200 from the mailbox means, in the person's words.
        static func forStatus(_ code: Int) -> String {
            switch code {
            case 429: return rateLimited
            case 503: return storageDown
            default: return unexpected(code)
            }
        }

        /// A fetch that threw: cancelled (either shape) is leaving, not a
        /// broken network.
        static func words(for error: Error) -> String {
            error is CancellationError || (error as? URLError)?.code == .cancelled
                ? cutShort : noConnection
        }
    }

    init(key: Data, base: String, sendCtr: Int, recvCtr: Int, pass: Data = Data(),
         world: LinkWorld? = nil) {
        self.key = key
        self.base = base
        self.pass = pass
        self.sendCtr = sendCtr
        self.sendCeiling = sendCtr
        self.recvCtr = recvCtr
        self.world = world ?? .live
    }

    private var mailboxLine: MailboxLine {
        MailboxLine.line(for: RelayTransport.channelId(key: key))
    }

    /// When the mailbox last answered this process.
    var lastAnswered: Date? { mailboxLine.lastAnswered }

    /// `number` is about to be sealed: the stored ceiling moves first.
    func took(_ number: Int) {
        sendCtr = number
        if let ceiling = CounterReserve.ceiling(for: number, stored: sendCeiling) {
            sendCeiling = ceiling
            onCounters?(sendCeiling, recvCtr)
        }
    }

    /// The Mac's `ctr_expected`.
    func raise(to number: Int) {
        sendCtr = max(sendCtr, number)
    }

    func noteReceived(_ ctr: Int) {
        guard ctr > recvCtr else { return }
        recvCtr = ctr
        onCounters?(sendCeiling, recvCtr)
    }

    func tookFrame() { onSent?() }

    /// One request: down the live line while it is open **and the Mac is on
    /// the other side of it**, else through the mailbox. A line with no peer,
    /// a closed socket, a send that failed, a ping nobody answered or no
    /// answer inside `socketDeadline` sends the **same** request to the
    /// mailbox under a new number — a press keeps its token, so the Mac runs
    /// it once. The default deadline covers the Mac's slowest idle pickup
    /// (a 30-second gap); action routes pass their own, longer, values.
    func request(kind: String, body: [String: Any],
                 timeout: TimeInterval = 45) async -> Answer {
        if Task.isCancelled { return Answer(failure: Trouble.cutShort) }
        // No pass, no request: the relay would refuse it before it looked.
        if pass.isEmpty { return Answer(failure: Trouble.noPass) }
        // A wake opens the socket and asks in the same breath: a line still
        // coming up is worth `readyGrace` of waiting.
        if let socket, socket.comingUp {
            _ = await socket.ready(within: RelaySocket.readyGrace)
        }
        guard let socket, socket.isOpen, socket.peerPresent else {
            return await mailbox(kind: kind, body: body, timeout: timeout)
        }
        if hedgeCheckIn,
           QuestionTurn.of(kind: kind, action: body["action"] as? String ?? "") == .checkIn {
            return await hedged(kind: kind, body: body, timeout: timeout)
        }
        if let answer = await sendViaSocket(kind: kind, body: body,
                                            retried: false, carried: nil) {
            return answer
        }
        return await mailbox(kind: kind, body: body, timeout: timeout)
    }

    private func mailbox(kind: String, body: [String: Any], timeout: TimeInterval,
                         bothRoads: Bool = false) async -> Answer {
        if Task.isCancelled { return Answer(failure: Trouble.cutShort) }
        return await mailboxLine.ask(kind: kind, body: body, channel: self,
                                     timeout: timeout, bothRoads: bothRoads)
    }

    /// The line first, the mailbox after `lineHedge` (or at once when the
    /// line gives up); the first answer wins and the other is left.
    private func hedged(kind: String, body: [String: Any],
                        timeout: TimeInterval) async -> Answer {
        let race = Race()
        race.line = Task {
            if let answer = await self.sendViaSocket(kind: kind, body: body, retried: false,
                                                     carried: nil, race: race) {
                race.finish(answer)
            } else {
                race.lineOver = true
                if let failed = race.mailboxFailed {
                    race.finish(failed)
                } else {
                    race.askMailbox?()
                }
            }
        }
        race.askMailbox = { [weak self, weak race] in
            guard let self, let race, !race.done, race.mailbox == nil else { return }
            self.onBothRoads.formUnion(race.frames)
            race.mailbox = Task {
                let answer = await self.mailbox(kind: kind, body: body, timeout: timeout,
                                                bothRoads: true)
                if answer.failure.isEmpty || race.lineOver {
                    race.finish(answer)
                } else {
                    race.mailboxFailed = answer
                }
            }
        }
        let world = self.world
        race.hedge = Task {
            try? await world.sleep(AwayRules.lineHedge)
            if !Task.isCancelled { race.askMailbox?() }
        }
        return await withTaskCancellationHandler {
            await withCheckedContinuation { continuation in
                if let answer = race.answer {
                    continuation.resume(returning: answer)
                } else {
                    race.waiter = continuation
                }
            }
        } onCancel: {
            Task { @MainActor in race.finish(Answer(failure: Trouble.cutShort)) }
        }
    }

    /// One hedged check-in's two roads.
    @MainActor
    private final class Race {
        var line: Task<Void, Never>?
        var hedge: Task<Void, Never>?
        var mailbox: Task<Void, Never>?
        var askMailbox: (() -> Void)?
        var waiter: CheckedContinuation<Answer, Never>?
        var answer: Answer?
        var mailboxFailed: Answer?
        var lineOver = false
        var frames: Set<String> = []
        var done: Bool { answer != nil }

        func finish(_ value: Answer) {
            guard answer == nil else { return }
            answer = value
            hedge?.cancel()
            line?.cancel()
            mailbox?.cancel()
            askMailbox = nil
            waiter?.resume(returning: value)
            waiter = nil
        }
    }

    /// The session is over: this channel stops waiting. An unsent press
    /// stays queued in the line.
    func leave() {
        failEveryWaiter()
        mailboxLine.leave(self)
    }

    /// The background run's end.
    func expire() { mailboxLine.expire(self) }

    /// The phone's network moved under both roads.
    func networkChanged() {
        socket?.networkChanged()
        mailboxLine.networkChanged()
    }

    /// The `reply` frame's answer.
    static func reply(_ payload: [String: Any], legs: LinkLegs, now: Date) -> Answer {
        let bodyText = payload["body"] as? String ?? ""
        var out = Answer(status: payload["status"] as? Int ?? 0,
                         body: Data(bodyText.utf8))
        if out.status != 200,
           let obj = try? JSONSerialization.jsonObject(with: out.body)
            as? [String: Any] {
            out.detail = (obj["detail"] as? String)
                ?? (obj["error"] as? String) ?? ""
        }
        // The Mac's legs ride beside `body`, never inside it; an older Mac
        // sends none and the dictionary stays empty.
        out.macTiming = payload["timing"] as? [String: Double] ?? [:]
        out.legs = completed(legs, now: now)
        return out
    }

    /// The `err` frame's answer: the Mac's own words, verbatim.
    static func refusal(_ payload: [String: Any], legs: LinkLegs, now: Date) -> Answer {
        var refused = Answer(
            status: payload["status"] as? Int ?? 0,
            detail: payload["error"] as? String ?? "",
            failure: payload["error"] as? String
                ?? "The Mac refused the request.")
        refused.legs = completed(legs, now: now)
        return refused
    }

    private static func completed(_ legs: LinkLegs, now: Date) -> LinkLegs {
        var done = legs
        if let sentAt = legs.sentAt { done.totalSeconds = now.timeIntervalSince(sentAt) }
        return done
    }

    /// One completed trip, handed to the owner as a sample.
    func report(kind: String, answer: Answer,
                route: String = LinkTimingRoute.away) {
        guard let onTiming, let sentAt = answer.legs.sentAt else { return }
        onTiming(LinkTimingSample(
            at: sentAt.timeIntervalSince1970, route: route,
            kind: kind, status: answer.status,
            totalSeconds: answer.legs.totalSeconds,
            postSeconds: answer.legs.postSeconds,
            macTiming: answer.macTiming,
            refusal: answer.status == 409 ? RefusalRecovery.code(in: answer.body) : ""))
    }

    // MARK: - The socket lane

    /// One request down the socket, or nil meaning "go the mailbox way":
    /// no open socket, a send that failed, the socket closing under the
    /// request, a ping nobody answered, or no answer within
    /// `socketDeadline`. The number spent here is spent for good (the Mac
    /// checks `>`). Sealed with the same key and namespace as the mailbox's,
    /// opened by `tookSocketFrame`, timed under `LinkTimingRoute.socket`. A
    /// stale-counter refusal fast-forwards once — never for a question that
    /// has also gone to the mailbox.
    private func sendViaSocket(kind: String, body: [String: Any], retried: Bool,
                               carried: LinkLegs?, race: Race? = nil) async -> Answer? {
        guard let socket, socket.isOpen, socket.peerPresent else { return nil }
        if Task.isCancelled { return nil }
        let t0 = carried?.sentAt ?? world.now()
        var legs = carried ?? LinkLegs(sentAt: t0)
        let ctr = mailboxLine.takeCounter(for: self)
        let frameId = UUID().uuidString
        race?.frames.insert(frameId)
        guard let wire = RelayTransport.seal(
            key: key, direction: .phoneToMac, ctr: ctr, kind: kind,
            body: body, frameId: frameId) else { return nil }
        sendingOnLine.insert(ctr)
        defer { sendingOnLine.remove(ctr) }
        do {
            try await socket.send(wire)
        } catch {
            return nil
        }
        if carried == nil { legs.postSeconds = world.now().timeIntervalSince(t0) }
        // No `onSent` here: that word is the mailbox's.
        let press = QuestionTurn.of(kind: kind,
                                    action: body["action"] as? String ?? "") == .press
        guard let taken = await awaitSocketAnswer(frameId: frameId, ctr: ctr, press: press,
                                                  probe: socket) else { return nil }
        let kindName = taken["kind"] as? String ?? ""
        let payload = taken["body"] as? [String: Any] ?? [:]
        var out: Answer
        if kindName == "err" {
            if let expected = payload["ctr_expected"] as? Int {
                mailboxLine.fastForward(to: expected, for: self)
                if onBothRoads.contains(frameId) { return nil }
                if !retried {
                    return await sendViaSocket(kind: kind, body: body, retried: true,
                                               carried: legs, race: race)
                }
            }
            out = Self.refusal(payload, legs: legs, now: world.now())
        } else {
            out = Self.reply(payload, legs: legs, now: world.now())
        }
        out.viaLine = true
        report(kind: kind, answer: out, route: LinkTimingRoute.socket)
        return out
    }

    /// The answer frame naming `frameId` (`["kind", "body"]`), or nil once
    /// `socketDeadline` has passed or the socket closed under it.
    private func awaitSocketAnswer(frameId: String, ctr: Int, press: Bool,
                                   probe: RelaySocket) async -> [String: Any]? {
        let world = self.world
        let deadline = Task { [weak self] in
            try? await world.sleep(Self.socketDeadline)
            guard !Task.isCancelled else { return }
            self?.resolveSocket(frameId, with: nil)
        }
        let answer = await withTaskCancellationHandler {
            await withCheckedContinuation {
                (continuation: CheckedContinuation<[String: Any]?, Never>) in
                if Task.isCancelled {
                    continuation.resume(returning: nil)
                } else {
                    sendingOnLine.remove(ctr)
                    pendingSocket[frameId] = (ctr, press, continuation)
                    probe.probe()
                }
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.resolveSocket(frameId, with: nil) }
        }
        deadline.cancel()
        return answer
    }

    private func resolveSocket(_ frameId: String, with value: [String: Any]?) {
        guard let waiting = pendingSocket.removeValue(forKey: frameId) else { return }
        if value == nil { looseOnLine.insert(waiting.ctr) }
        waiting.resume.resume(returning: value)
    }

    private func socketStateChanged(_ state: RelaySocket.State) {
        if state != .open {
            failEveryWaiter()
            // A new line carries none of the old one's refusals.
            looseOnLine = []
        }
        onSocketState?(state)
    }

    /// The Mac left the line (`peer:0`) — or arrived. A waiter on a line
    /// whose peer has gone falls through to the mailbox at once.
    private func socketPeerChanged(_ present: Bool) {
        if !present { failEveryWaiter() }
    }

    /// Every waiter falls through to the mailbox at once rather than
    /// sitting out the deadline on a line that is gone, peerless or silent.
    private func failEveryWaiter() {
        for frameId in Array(pendingSocket.keys) {
            resolveSocket(frameId, with: nil)
        }
    }

    /// A ctr refusal carries an empty `re`: the oldest waiting frame below
    /// the Mac's number. Nil when it can be an abandoned frame's, and never
    /// a press unless it is the only frame that low.
    private func unnamedTarget(expected: Int?) -> String? {
        let limit = expected ?? Int.max
        if let expected, let abandoned = looseOnLine.filter({ $0 < expected }).min() {
            looseOnLine.remove(abandoned)
            mailboxLine.fastForward(to: expected, for: self)
            return nil
        }
        let below = pendingSocket.filter { $0.value.ctr < limit }
        let sole = below.count == 1 && !sendingOnLine.contains { $0 < limit }
        return below.filter { !$0.value.press || sole }
            .min { $0.value.ctr < $1.value.ctr }?.key
    }

    /// Every frame the socket carried: opened under the key with the shared
    /// `recvCtr` (a frame that does not open — foreign, stale, tampered —
    /// is skipped), then routed by kind: a `reply` or `err` to the request
    /// it names, a `push` to `onPush`.
    func tookSocketFrame(_ text: String) {
        let (frame, _) = RelayTransport.open(
            key: key, direction: .macToPhone,
            wire: text.trimmingCharacters(in: .whitespacesAndNewlines),
            lastCtr: max(recvCtr, mailboxLine.received))
        guard let frame else { return }
        let ctr = frame["ctr"] as? Int ?? recvCtr
        mailboxLine.noteReceived(ctr)
        noteReceived(ctr)
        let kindName = frame["kind"] as? String ?? ""
        let payload = frame["body"] as? [String: Any] ?? [:]
        switch kindName {
        case "push":
            var pushed = payload
            pushed["ts"] = frame["ts"]
            onPush?(pushed)
        case "reply", "err":
            let re = payload["re"] as? String ?? ""
            var target: String? = re.isEmpty ? nil : re
            if target == nil { target = unnamedTarget(expected: payload["ctr_expected"] as? Int) }
            guard let target else { return }
            if let named = pendingSocket[target]?.ctr, kindName == "reply" {
                looseOnLine = looseOnLine.filter { $0 > named }
            }
            resolveSocket(target, with: ["kind": kindName, "body": payload])
        default:
            break
        }
    }
}

/// The Mac's sealed goodbye: the one proof, from a door anybody can imitate,
/// that the Mac removed this phone. It rides a plain 403 as a blob under the
/// pairing's own home key, bound to a name no other message uses. It has no
/// counter and no time, so one kept for weeks still opens, and one from an
/// earlier pairing opens under no later key (`devices.py`, `GOODBYE_NAME`).
enum PairingGoodbye {
    static let name = "pairing-ended|v1"
    static let maxChars = 512

    /// What `open` found. Nothing outside this file can make one.
    struct Proof: Equatable {
        let channelId: String
        fileprivate init(channelId: String) { self.channelId = channelId }
    }

    /// The proof in a plain refusal's JSON body, or nil.
    static func open(key: Data, body: Data) -> Proof? {
        guard let refusal = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let text = refusal["goodbye"] as? String, text.count <= maxChars,
              let raw = Data(base64Encoded: text),
              let plain = RelayTransport.openBlob(key: key, direction: .macToPhone,
                                                  frameId: name, raw: raw, ns: .home),
              let message = try? JSONSerialization.jsonObject(with: plain) as? [String: Any],
              message["v"] as? Int == 1, message["kind"] as? String == "goodbye"
        else { return nil }
        return Proof(channelId: RelayTransport.channelId(key: key, ns: .home))
    }
}
